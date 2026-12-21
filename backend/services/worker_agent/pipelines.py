"""Running a pipeline (UC-06-01) and saving its result as a table (UC-06-02).

A pipeline is a list of SQL steps over its input datasets. The first step reads the inputs by
their table names; every later step reads the step before it as the relation `t` (the convention
the authoring screen and the api tests use). The steps run as one read-only SELECT, each a CTE,
on the source of the inputs (the Data Space workspace for uploaded and loaded tables), through
the query executor (caller_kind "pipeline", BR-22: nothing is written to a source).

pipeline_run.requested (preview or full): for each step the row count, and for every money
column, a numeric column of the output that the first step already has, its total. A filter or dedupe step may
lower a total (its drop goes to rows_dropped with the condition it names, BR-23); any other step
must keep every total (UC-06-01 E2), else totals_check says which column moved and the api will
not save the result. A preview runs on the first `sample_rows` rows of the first input, or on
the whole input when sample_rows is null (a test run: measured like a save, nothing written).

pipeline.materialize_requested: the full result (up to MATERIALIZE_ROWS) is written to
workspace.{table_name} through public.da_materialize_upload (svc_ingest), registered as a derived
dataset (svc_catalog), linked to its inputs in lineage (svc_pipeline, via "pipeline") and the
pipeline becomes active with that table as its target.
"""

from __future__ import annotations

import datetime
import decimal
import json
import logging
import os
import re
import uuid
from typing import Any

from sqlalchemy import func, select, text, update
from sqlglot import exp

from libs import tabular
from libs.dataagent_db import scoped_session, uuid7, versioning
from libs.dataagent_db.models import catalog, notify
from libs.dataagent_db.models import pipeline as pl
from libs.dataagent_db.outbox_relay import Event, Handler
from libs.sql_guard import dialect_of
from services.worker_agent import column_edges
from services.worker_agent.query.executor import run_query

logger = logging.getLogger(__name__)

ROLE = "svc_pipeline"
RUN = "pipeline_run.requested"
MATERIALIZE = "pipeline.materialize_requested"
MATERIALIZE_ROWS = 200_000
# AC-06-03-03: retry_then_notify runs a failed scheduled run again after these pauses.
RETRY_MINUTES = (5, 15, 60)
# The rows a test run's Python steps read (the SQL steps' result, as `t`).
PYTHON_ROWS = 10_000
DROPPING = ("filter", "dedupe")
_PREVIOUS = re.compile(r"\b(from|join)\s+t\b(?!\s*\.)", re.IGNORECASE)
_NUMERIC = {"numeric", "int2", "int4", "int8", "float4", "float8", "decimal", "money"}
_TYPES = {"bool": "boolean", "date": "date"} | {t: "numeric" for t in _NUMERIC}


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def chain(steps: list[dict[str, Any]], upto: int, sample: str | None = None) -> str:
    """One SELECT returning step `upto`'s result: each step a CTE, `t` the step before it.

    `sample` replaces the first input's name by a sampled subquery (a preview)."""
    ctes = []
    for i, step in enumerate(steps[: upto + 1]):
        code = str(step["code"]).strip().rstrip(";")
        if i == 0 and sample is not None:
            name, sampled = sample.split("|", 1)
            code = re.sub(
                rf"\b(from|join)\s+{re.escape(name)}\b",
                rf"\1 ({sampled}) AS {name}",
                code,
                flags=re.IGNORECASE,
            )
        if i > 0:
            code = _PREVIOUS.sub(rf"\1 s{i - 1} AS t", code)
        ctes.append(f"s{i} AS ({code})")
    return "WITH " + ", ".join(ctes) + f" SELECT * FROM s{upto}"


_INNER = "da_inner_query"


# The last SELECT of chain(): what is left after its CTEs.
_CHAIN_TAIL = re.compile(r" SELECT \* FROM s\d+$")


def over(inner: str, dialect: str, *columns: exp.Expr, limit: int | None = None) -> str:
    """A SELECT over `inner` (the steps' query, in the source's own dialect and kept verbatim),
    written in `dialect`: quoting, the cast of a total and LIMIT/TOP are the source's. Written as
    PostgreSQL, `sum("amount")` is the sum of a string literal on MySQL, 0 at every step, and the
    money totals check matched whatever the steps did (GEN-12).

    The steps' CTEs (chain) lead the statement and `inner`'s last SELECT becomes one more CTE the
    outer SELECT reads: SQL Server refuses a WITH inside a subquery, and every engine with CTEs
    takes them at the top."""
    statement = exp.select(*(columns or [exp.Star()])).from_(exp.table_(_INNER).as_("q"))
    if limit is not None:
        statement = statement.limit(limit)
    outer = statement.sql(dialect=dialect)
    tail = _CHAIN_TAIL.search(inner)
    if inner.startswith("WITH ") and tail is not None:
        ctes, last = inner[: tail.start()], inner[tail.start() + 1 :]
        return f"{ctes}, {_INNER} AS ({last}) {outer}"
    return outer.replace(_INNER, f"({inner})", 1)


def total(column: str, dialect: str) -> exp.Expr:
    """SUM(column) as an exact decimal: PostgreSQL's unbounded NUMERIC; elsewhere 38 digits with
    10 after the point (a bare DECIMAL is DECIMAL(10, 0) on MySQL and would round the total)."""
    kind = "NUMERIC" if dialect == "postgres" else "DECIMAL(38, 10)"
    return exp.alias_(
        exp.cast(exp.Sum(this=exp.column(column, quoted=True)), kind), column, quoted=True
    )


def sample_of(schema: str, table: str, rows: int, dialect: str) -> str:
    return (
        exp.select(exp.Star())
        .from_(exp.table_(table, db=schema, quoted=True))
        .limit(rows)
        .sql(dialect=dialect)
    )


def physical_name(name: str, dataset_id: uuid.UUID) -> str:
    """The workspace table of a saved pipeline: the chosen name, cut to fit, and the dataset's
    own id, so no two Data Spaces (or organisations) ever share one."""
    # All 32 hex digits: a uuid7's first ones are its timestamp, shared by ids made together.
    stem = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")[:28] or "bang"
    return f"p_{stem}_{dataset_id.hex}"


async def _context(event: Event, *, need_run: bool = True) -> dict[str, Any] | None:
    """The pipeline, its running run (unless `need_run` is off), its inputs and their source."""
    from services.worker_agent.questions import _internal_workspace_source

    p = event.payload
    async with scoped_session(ROLE, event.org_id) as session:
        run = (
            await session.get(pl.PipelineRun, uuid.UUID(str(p["pipeline_run_id"])))
            if need_run
            else None
        )
        row = await session.get(pl.Pipeline, uuid.UUID(str(p["pipeline_id"])))
        if row is None or (need_run and (run is None or run.status != "running")):
            return None
        steps = list(row.steps or [])
        inputs = list(row.input_dataset_ids or [])
        space = row.data_space_id
    async with scoped_session("svc_catalog", event.org_id) as session:
        datasets = list(
            (
                await session.scalars(select(catalog.Dataset).where(catalog.Dataset.id.in_(inputs)))
            ).all()
        )
        sources = {d.source_id for d in datasets}
        source = None
        if len(sources) == 1:
            sid = next(iter(sources))
            source = (
                _internal_workspace_source(space, event.org_id)
                if sid is None
                else await session.get(catalog.Source, sid)
            )
    return {
        "run": run,
        "pipeline": row,
        "steps": steps,
        "datasets": datasets,
        "source": source,
        "space": space,
        "actor": uuid.UUID(str(p["requested_by"])),
    }


async def _fail(event: Event, run_id: uuid.UUID, message: str) -> None:
    async with scoped_session(ROLE, event.org_id) as session:
        mode = await session.scalar(
            update(pl.PipelineRun)
            .where(pl.PipelineRun.id == run_id, pl.PipelineRun.status == "running")
            .values(status="failed", error=message[:2000], finished_at=_now())
            .returning(pl.PipelineRun.mode)
        )
    if mode == "scheduled":
        await _after_failure(event, run_id, message)


async def _after_failure(event: Event, run_id: uuid.UUID, message: str) -> None:
    """UC-06-03 E1, AC-06-03-03: a scheduled run that failed, by the pipeline's on_failure.
    retry_then_notify runs again after RETRY_MINUTES (a new scheduled run, its event held by
    next_attempt_at); notify, or retries spent, tells the owner; skip tells no one. The table is
    never touched by a failed run: it keeps the last successful one's data, and an answer reading
    it says so (agentic/signals.stale_pipeline_tables)."""
    p = event.payload
    attempt = int(p.get("attempt") or 0)
    pipeline_id = uuid.UUID(str(p["pipeline_id"]))
    async with scoped_session(ROLE, event.org_id) as session:
        row = await session.get(pl.Pipeline, pipeline_id)
        if row is None or row.deleted_at is not None or row.on_failure == "skip":
            return
        if row.on_failure == "retry_then_notify" and attempt < len(RETRY_MINUTES):
            retry = pl.PipelineRun(
                id=uuid7(), org_id=event.org_id, pipeline_id=row.id, mode="scheduled"
            )
            session.add(retry)
            await session.flush()
            session.add(
                pl.Outbox(
                    id=uuid7(),
                    org_id=event.org_id,
                    aggregate_type="pipeline_run",
                    aggregate_id=retry.id,
                    event_type=event.event_type,
                    payload={**p, "pipeline_run_id": str(retry.id), "attempt": attempt + 1},
                    next_attempt_at=_now() + datetime.timedelta(minutes=RETRY_MINUTES[attempt]),
                )
            )
            return
        owner, name, target, space = (
            row.owner_id,
            row.name,
            row.target_dataset_id,
            row.data_space_id,
        )
        last_ok = await session.scalar(
            select(func.max(pl.PipelineRun.finished_at)).where(
                pl.PipelineRun.pipeline_id == row.id,
                pl.PipelineRun.mode != "preview",
                pl.PipelineRun.status == "succeeded",
            )
        )
    table = None
    if target is not None:
        async with scoped_session("svc_catalog", event.org_id) as session:
            dataset = await session.get(catalog.Dataset, target)
            table = (dataset.display_name or dataset.table_name) if dataset else None
    what = (
        f"Pipeline “{name}” lỗi sau {attempt} lần thử lại"
        if attempt
        else f"Pipeline “{name}” chạy theo lịch bị lỗi"
    )
    kept = (
        f" Bảng {table} giữ dữ liệu lần chạy thành công cuối"
        + (f" lúc {last_ok:%H:%M %d/%m/%Y} (UTC)" if last_ok else "")
        + "; câu trả lời dùng bảng này ghi là dữ liệu cũ."
        if table
        else ""
    )
    async with scoped_session("svc_notify", event.org_id) as session:
        told = await session.scalar(
            select(notify.Notification.id).where(
                notify.Notification.source_ref == run_id, notify.Notification.user_id == owner
            )
        )
        if told is None:
            session.add(
                notify.Notification(
                    id=uuid7(),
                    org_id=event.org_id,
                    user_id=owner,
                    data_space_id=space,
                    kind="alert",
                    priority="high",
                    title=what,
                    body=f"Lỗi: {message[:300]}.{kept}",
                    link=f"/data/pipeline/{pipeline_id}",
                    source_ref=run_id,
                )
            )
    logger.info("worker-agent | pipeline %s failed (attempt %d): owner told", pipeline_id, attempt)


async def _query(ctx: dict[str, Any], event: Event, sql: str, limit: int) -> Any:
    from services.worker_agent.questions import secrets

    return await run_query(
        org_id=event.org_id,
        data_space_id=ctx["space"],
        principal_id=ctx["actor"],
        caller_kind="pipeline",
        caller_id=ctx["run"].id,
        source=ctx["source"],
        sql=sql,
        secrets=secrets(),
        limit=limit,
    )


async def _measure(ctx: dict[str, Any], event: Event, sample: str | None) -> dict[str, Any] | str:
    """Row counts per step, rows dropped, the money totals check; or why it could not run."""
    steps = ctx["steps"]
    dialect = dialect_of(ctx["source"].kind)
    shapes = []
    for i in range(len(steps)):
        out = await _query(ctx, event, over(chain(steps, i, sample), dialect, limit=0), 1)
        if not out.ok:
            return f"step {i + 1}: {out.error or out.status}"
        shapes.append({c["name"]: c["type"] for c in out.columns})
    unknown = [name for name, kind in shapes[-1].items() if kind == "unknown"]
    if unknown:
        # Fail closed: a column whose type the source did not say could be money.
        return {
            "rows_in": None,
            "rows_out": None,
            "rows_dropped": [],
            "totals_check": {
                "matched": False,
                "columns": [
                    {"column": name, "matched": False, "reason": "type unknown"} for name in unknown
                ],
            },
        }
    money = [
        name
        for name, kind in shapes[-1].items()
        if kind in _NUMERIC and all(name in s for s in shapes[:1])
    ]
    counts: list[int] = []
    totals: list[dict[str, decimal.Decimal | None]] = []
    for i in range(len(steps)):
        cols = [m for m in money if shapes[i].get(m) in _NUMERIC]
        counted = [exp.alias_(exp.Count(this=exp.Star()), "n"), *(total(m, dialect) for m in cols)]
        out = await _query(ctx, event, over(chain(steps, i, sample), dialect, *counted), 1)
        if not out.ok:
            return f"step {i + 1}: {out.error or out.status}"
        names = [c["name"] for c in out.columns]
        values = dict(zip(names, out.rows[0], strict=True))
        counts.append(int(values["n"]))
        totals.append(
            {m: None if values.get(m) is None else decimal.Decimal(str(values[m])) for m in cols}
        )
    first = ctx["datasets"][0] if ctx["datasets"] else None
    rows_in = counts[0]
    if first is not None and sample is None:
        out = await _query(
            ctx, event, f'SELECT count(*) FROM "{first.schema_name}"."{first.table_name}"', 1
        )
        if out.ok:
            rows_in = int(out.rows[0][0])
    dropped = []
    checks: dict[str, dict[str, Any]] = {m: {"column": m, "matched": True} for m in money}
    for i in range(1, len(steps)):
        kind = steps[i].get("kind")
        # Only a step that keeps the columns as they are and does not add rows is a filter;
        # a step labelled filter that does anything else is held to the totals like any other.
        if kind in DROPPING and shapes[i] == shapes[i - 1] and counts[i] <= counts[i - 1]:
            # What the rows it drops held, per money column: AC-06-01-02 accounts for it.
            dropped_totals: dict[str, str] = {}
            for m in money:
                held, kept = totals[i - 1].get(m), totals[i].get(m)
                if held is not None and kept is not None:
                    dropped_totals[m] = str(held - kept)
            dropped.append(
                {
                    "step": i + 1,
                    "kind": kind,
                    "rows": counts[i - 1] - counts[i],
                    "condition": steps[i].get("drop_condition"),
                    "totals": dropped_totals,
                }
            )
            continue
        for m in money:
            before, after = totals[i - 1].get(m), totals[i].get(m)
            if m in totals[i - 1] and m in totals[i] and before != after:
                checks[m] = {
                    "column": m,
                    "matched": False,
                    "step": i + 1,
                    "before": str(before),
                    "after": str(after),
                }
    # AC-06-01-02: each money column's total out is its total in less what the filters dropped
    # on purpose; anything else moved it, and the result is not saved.
    for m in money:
        first_total, last_total = totals[0].get(m), totals[-1].get(m)
        if first_total is None or last_total is None:
            continue
        removed = sum(
            (decimal.Decimal(d["totals"][m]) for d in dropped if m in d["totals"]),
            decimal.Decimal(0),
        )
        checks[m].update(
            total_in=str(first_total), total_dropped=str(removed), total_out=str(last_total)
        )
        if first_total - removed != last_total:
            checks[m]["matched"] = False
    columns = list(checks.values())
    return {
        "rows_in": rows_in,
        "rows_out": counts[-1],
        "rows_dropped": dropped,
        # step_rows: the rows after each step, counted here anyway; kept with the run (no column
        # of its own) so the pipeline page shows each step's in and out instead of 0 → 0.
        "totals_check": {
            "matched": all(c["matched"] for c in columns),
            "columns": columns,
            "step_rows": counts,
        },
    }


async def step_preview_sql(
    org_id: uuid.UUID, principal_id: uuid.UUID, p: dict[str, Any]
) -> tuple[catalog.Source, str]:
    """One step previewed (a query run of mode pipeline_step, UC-06-01 step 3), as SQL on the
    pipeline's source: the rows a filter or dedupe drops (the step before EXCEPT the step), any
    other step's output. The rows go through the run's policy like any query's."""
    from services.worker_agent.query_runs import Unbuildable

    ctx = await _context(
        Event(
            event_id=uuid7(),
            org_id=org_id,
            event_type="query_run.requested",
            aggregate_type="pipeline",
            aggregate_id=uuid.UUID(str(p["pipeline_id"])),
            payload={"pipeline_id": str(p["pipeline_id"]), "requested_by": str(principal_id)},
        ),
        need_run=False,
    )
    if ctx is None:
        raise Unbuildable("Pipeline không còn.")
    if ctx["source"] is None:
        raise Unbuildable("Các bảng đầu vào không cùng một nguồn.")
    steps, seq = ctx["steps"], int(p["seq"])
    if not 1 <= seq <= len(steps):
        raise Unbuildable("Bước không còn trong pipeline.")
    if any(s.get("language", "sql") != "sql" for s in steps[:seq]):
        raise Unbuildable("Chưa xem trước được bước Python.")
    if steps[seq - 1].get("kind") in DROPPING and seq > 1:
        sql = f"({chain(steps, seq - 2)}) EXCEPT ({chain(steps, seq - 1)})"
        return ctx["source"], f"SELECT * FROM ({sql}) q"
    return ctx["source"], chain(steps, seq - 1)


def _is_python(step: dict[str, Any]) -> bool:
    return str(step.get("language", "sql")) == "python"


def _python_refused(steps: list[dict[str, Any]], python_at: list[int], mode: str) -> str | None:
    """Why the Python steps cannot run here, or None. They run in a test run, after the SQL steps
    that read the data in (their result is the DataFrame `t`); a saved or scheduled run is SQL."""
    if not python_at:
        return None
    if mode != "preview":
        return "Bước Python chỉ chạy trong chạy thử; viết lại bằng SQL để lưu hoặc chạy theo lịch."
    if python_at[0] == 0:
        return "Bước đầu tiên phải là SQL đọc dữ liệu vào; bước Python đọc kết quả của nó là t."
    if any(not _is_python(s) for s in steps[python_at[0] :]):
        return "Một bước SQL sau bước Python chưa chạy được; đặt các bước Python ở cuối."
    return None


def _over_limits(error: str | None) -> bool:
    """A sandbox stop for its time, memory or CPU (libs/code_sandbox/local.run), not the code's
    own error: a wall-clock stop says "quá N giây", memory raises MemoryError (numpy's
    _ArrayMemoryError too), a CPU or memory kill ends the child with nothing on stderr."""
    text = error or ""
    return (
        text.startswith("quá ") or "MemoryError" in text or text in ("lỗi không rõ", "Killed", "")
    )


async def _python_steps(
    sql_ctx: dict[str, Any],
    event: Event,
    sample: str | None,
    steps: list[dict[str, Any]],
    python_at: list[int],
    result: dict[str, Any],
) -> str | None:
    """AC-06-01-05: each Python step over the rows before it as `t`, in the sandbox (the skill
    steps' own, never the network, its default limits). Past those limits it stops and says what
    to do instead: write it in SQL, which runs on the source, or test it on a smaller sample."""
    from libs.code_sandbox import client, local
    from services.worker_agent.agentic.tools import analyze

    # A pipeline's steps may be the agent's (UC-06-01 by conversation): its code runs only where
    # the install turned a sandbox on, never in the worker by default.
    if analyze.mode() == "off":
        return (
            "Bước Python cần sandbox Python của nền tảng (AGENT_PYTHON_SANDBOX), đang tắt;"
            " viết bước này bằng SQL."
        )
    sql_steps = sql_ctx["steps"]
    out = await _query(sql_ctx, event, chain(sql_steps, len(sql_steps) - 1, sample), PYTHON_ROWS)
    if not out.ok:
        return f"step {len(sql_steps)}: {out.error or out.status}"
    columns: list[str] = [str(c["name"]) for c in out.columns]
    rows: list[list[Any]] = [list(row) for row in out.rows]
    limits = local.Limits()
    for index in python_at:
        n = index + 1
        code = str(steps[index].get("code") or "")
        try:
            if analyze.mode() == "service":
                done = await client.run(
                    os.environ["AGENT_SANDBOX_URL"],
                    code,
                    {"t": {"columns": columns, "rows": rows}},
                    limits.view(),
                )
            else:
                done = await local.run(code, {"t": {"columns": columns, "rows": rows}}, limits)
        except local.CodeRejected as exc:
            return f"Bước {n} (Python) bị chặn: {exc}"
        if not done.ok:
            if _over_limits(done.error):
                return (
                    f"Bước {n} (Python) dừng vì vượt giới hạn sandbox"
                    f" ({done.error or 'hết bộ nhớ hoặc CPU'}; {limits.timeout_s} giây,"
                    f" {limits.memory_bytes // 1024**2} MiB). Gợi ý: viết bước này bằng SQL để chạy"
                    " trên nguồn, hoặc chạy thử trên mẫu nhỏ hơn."
                )
            return f"Bước {n} (Python) dừng: {done.error}"
        columns, rows = list(done.columns), list(done.rows)
        result["totals_check"].setdefault("step_rows", []).append(len(rows))
    result["rows_out"] = len(rows)
    return None


async def run_requested(event: Event) -> None:
    ctx = await _context(event)
    if ctx is None:
        return
    run = ctx["run"]
    if ctx["source"] is None:
        await _fail(event, run.id, "The inputs are not on one queryable source.")
        return
    if not ctx["steps"]:
        await _fail(event, run.id, "The pipeline has no step.")
        return
    python_at = [i for i, s in enumerate(ctx["steps"]) if _is_python(s)]
    refused = _python_refused(ctx["steps"], python_at, run.mode)
    if refused:
        await _fail(event, run.id, refused)
        return
    sample = None
    if run.mode == "preview" and ctx["datasets"] and run.sample_rows is not None:
        first = ctx["datasets"][0]
        limit = int(run.sample_rows)
        rows = sample_of(first.schema_name, first.table_name, limit, dialect_of(ctx["source"].kind))
        sample = f"{first.table_name}|{rows}"
    sql_ctx = {**ctx, "steps": ctx["steps"][: python_at[0]]} if python_at else ctx
    result = await _measure(sql_ctx, event, sample)
    if isinstance(result, str):
        await _fail(event, run.id, result)
        return
    if python_at:
        stopped = await _python_steps(sql_ctx, event, sample, ctx["steps"], python_at, result)
        if stopped:
            await _fail(event, run.id, stopped)
            return
    async with scoped_session(ROLE, event.org_id) as session:
        await session.execute(
            update(pl.PipelineRun)
            .where(pl.PipelineRun.id == run.id, pl.PipelineRun.status == "running")
            .values(status="succeeded", finished_at=_now(), **result)
        )
    logger.info(
        "worker-agent | pipeline run %s: %s → %s rows",
        run.id,
        result["rows_in"],
        result["rows_out"],
    )


async def materialize_requested(event: Event) -> None:
    ctx = await _context(event)
    if ctx is None:
        return
    run, p = ctx["run"], event.payload
    if ctx["source"] is None or not ctx["steps"]:
        await _fail(event, run.id, "The pipeline cannot run: no step or no single source.")
        return
    refused = _python_refused(
        ctx["steps"], [i for i, s in enumerate(ctx["steps"]) if _is_python(s)], "full"
    )
    if refused:
        await _fail(event, run.id, refused)
        return
    result = await _measure(ctx, event, None)
    if isinstance(result, str):
        await _fail(event, run.id, result)
        return
    if not result["totals_check"]["matched"]:
        await _fail(
            event, run.id, "Money column totals moved in a step that is not a filter (UC-06-01 E2)."
        )
        return
    out = await _query(ctx, event, chain(ctx["steps"], len(ctx["steps"]) - 1), MATERIALIZE_ROWS)
    if not out.ok:
        await _fail(event, run.id, out.error or out.status)
        return
    if out.truncated:
        await _fail(event, run.id, f"More than {MATERIALIZE_ROWS} rows: not saved as a table yet.")
        return
    columns = [
        # A result column may be "Doanh thu" or "Order Date": the table takes physical names.
        {"name": name, "type": _TYPES.get(c["type"], "text")}
        for name, c in zip(
            tabular.physical_names([c["name"] for c in out.columns]), out.columns, strict=True
        )
    ]
    rows = [[None if v is None else str(v) for v in row] for row in out.rows]
    actor = ctx["actor"]
    dataset_id = (
        uuid.UUID(str(p["overwrite_dataset_id"])) if p.get("overwrite_dataset_id") else uuid7()
    )
    async with scoped_session("svc_catalog", event.org_id, actor) as session:
        target = await session.get(catalog.Dataset, dataset_id)
        if target is not None and (
            target.data_space_id != ctx["space"] or target.schema_name != "workspace"
        ):
            target = None
    # The workspace schema is shared by every organisation: the physical name is the server's,
    # unique to this dataset, and the name the author chose is its display name. Replacing a
    # table only ever replaces this pipeline's own target.
    table = (
        target.table_name if target is not None else physical_name(str(p["table_name"]), dataset_id)
    )
    # DF-03: saving again writes the table's next version and points its view at it; the version
    # before stays as it was, never dropped.
    start: versioning.Current | None = None
    version: int | None = None
    write_to, legacy = table, None
    async with scoped_session("svc_ingest", event.org_id, actor) as session:
        if versioning.ENABLED:
            start = await versioning.current(session, dataset_id)
            version = await versioning.next_version(session, table, start)
            write_to = versioning.physical_name(table, version)
        await session.execute(
            text(
                "SELECT public.da_materialize_upload(:t, CAST(:c AS jsonb), CAST(:r AS jsonb), true)"
            ),
            {"t": write_to, "c": json.dumps(columns), "r": json.dumps(rows)},
        )
        if start is not None:
            legacy = await versioning.publish(session, table, write_to, start)
    async with scoped_session("svc_catalog", event.org_id, actor) as session:
        existing = await session.get(catalog.Dataset, dataset_id)
        if existing is None:
            session.add(
                catalog.Dataset(
                    id=dataset_id,
                    org_id=event.org_id,
                    source_id=None,
                    data_space_id=ctx["space"],
                    origin="derived",
                    schema_name="workspace",
                    table_name=table,
                    display_name=str(p["table_name"]),
                    row_estimate=len(rows),
                    enabled=True,
                    scope=str(p.get("scope") or "data_space"),
                    current_version=version or 1,
                    created_by=actor,
                    updated_by=actor,
                )
            )
            await session.flush()
        else:
            existing.row_estimate, existing.updated_by, existing.updated_at = (
                len(rows),
                actor,
                _now(),
            )
            if version is None:
                existing.current_version = existing.current_version + 1
        if version is not None and start is not None:
            await versioning.record(
                session,
                org_id=event.org_id,
                dataset_id=dataset_id,
                version=version,
                physical=write_to,
                columns=columns,
                start=start,
                legacy=legacy,
                actor=actor,
                kind="pipeline_run",
                run_id=run.id,
            )
    # DF-16: each column of the table linked to the source columns it was computed from.
    try:
        await column_edges.record(
            org_id=event.org_id,
            data_space_id=ctx["space"],
            actor=actor,
            source=ctx["source"],
            sql=chain(ctx["steps"], len(ctx["steps"]) - 1),
            inputs=[d.id for d in ctx["datasets"]],
            target_id=dataset_id,
            result_names=[str(c["name"]) for c in out.columns],
            columns=columns,
            via="pipeline",
            via_ref=ctx["pipeline"].id,
        )
    except Exception:
        logger.exception("column lineage of pipeline %s not recorded", ctx["pipeline"].id)
    async with scoped_session(ROLE, event.org_id, actor) as session:
        for d in ctx["datasets"]:
            known = await session.scalar(
                select(pl.LineageEdge.id).where(
                    pl.LineageEdge.from_id == d.id,
                    pl.LineageEdge.to_id == dataset_id,
                    pl.LineageEdge.valid_to.is_(None),
                )
            )
            if known is None:
                session.add(
                    pl.LineageEdge(
                        id=uuid7(),
                        org_id=event.org_id,
                        data_space_id=ctx["space"],
                        from_kind="dataset",
                        from_id=d.id,
                        to_kind="dataset",
                        to_id=dataset_id,
                        via="pipeline",
                        via_ref=ctx["pipeline"].id,
                    )
                )
        await session.execute(
            update(pl.Pipeline)
            .where(pl.Pipeline.id == ctx["pipeline"].id)
            .values(
                target_dataset_id=dataset_id, status="active", updated_by=actor, updated_at=_now()
            )
        )
        await session.execute(
            update(pl.PipelineRun)
            .where(pl.PipelineRun.id == run.id, pl.PipelineRun.status == "running")
            .values(status="succeeded", finished_at=_now(), **result)
        )
    # The table's quality rules run on what was just written (UC-06-07, run_kind pipeline_run).
    from services.worker_agent import quality

    await quality.evaluate_dataset(
        event.org_id, dataset_id, run_kind="pipeline_run", run_ref=run.id
    )
    logger.info(
        "worker-agent | pipeline %s saved as workspace.%s (%d rows)",
        ctx["pipeline"].id,
        table,
        len(rows),
    )


HANDLERS: dict[str, Handler] = {RUN: run_requested, MATERIALIZE: materialize_requested}

"""Running a workspace's tiles (UC-02-02): the `tile.run_requested` and
`workspace.refresh_requested` handlers.

The api sends the tiles in dependency order, roots first (services/api/modules/workspace/
routes.py). Each runnable tile gets a new workspace.tile_snapshot and becomes its
latest_snapshot_id, no longer stale. Queries run with the rights of whoever asked (BR-07),
through the executor's checks (Data Space tables only, no unapplied access policy).

What a tile's spec holds decides how it runs:
- `sql` {sql}: the caller's read-only SQL, on the source whose datasets hold its tables;
- `table` {dataset_id, filters}: a dataset's rows under column filters;
- `question` {question}: asked of the agent as a person's question, in the session;
- `chart` {sql} runs like `sql`; a chart without SQL draws its first dependency's data, so its
  snapshot reuses that tile's query runs;
- `text`, `skill_run`, `agent_result` have nothing to query here (a skill run is the skill
  worker's) and are left as they are.

A snapshot is the tile's latest for every member of the workspace, while its queries ran with
one person's rights, so it holds no data: the runs, and a summary of shape only (columns, row
count, figure count). The values are read through GET /v1/query-runs/{id}/rows, which serves them
to whoever ran the query and no one else.

AL-12, what makes a tile reproducible without putting its values in the snapshot (the snapshot is
every member's, the values the asker's): the snapshot records the datasets its query read at their
versions (DF-05, as a receipt records them). A run by the same person, of the same SQL, at the same
versions as the tile's previous snapshot is a replay of it: the two runs' result hashes, compared
here on the server, give `reproduced` (true or false) in the summary; a run that is not comparable
says nothing. A chart tile's data goes through chart_check (AL-03) before it is drawn: its
findings and whether it can be drawn are in the summary (`chart`), a blocked chart is drawn as its
table.

A tile whose dependency failed is not run: its snapshot is `failed` and says why (UC-02-02 step
2). A knowledge time before today needs the history route, so such a refresh fails each tile
saying so instead of running live. A redelivered event writes one more snapshot, which becomes
the latest; nothing else changes.
"""

from __future__ import annotations

import datetime
import decimal
import logging
import math
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog, context
from libs.dataagent_db.models import query as q
from libs.dataagent_db.models import workspace as w
from libs.sql_guard import SqlRejected
from services.worker_agent import asking, lineage
from services.worker_agent.agentic.blocks import time_order
from services.worker_agent.answer import chart_check
from services.worker_agent.events import Event, Handler
from services.worker_agent.query.executor import ROLE as QUERY_ROLE
from services.worker_agent.query.executor import QueryOutcome, run_query
from services.worker_agent.query_runs import (
    HISTORY,
    Unbuildable,
    dataset_sql,
    datasets_read,
    sql_source,
)
from services.worker_agent.questions import secrets

logger = logging.getLogger(__name__)

ROLE = "svc_workspace"
TILE_RUN = "tile.run_requested"
REFRESH = "workspace.refresh_requested"
NOT_QUERIED = frozenset({"text", "skill_run", "agent_result"})
DEPENDENCY_FAILED = "Ô phụ thuộc chạy lỗi nên ô này không chạy."
NOT_ANSWERED = "Agent chưa trả lời được câu hỏi của ô."
UNCLEAR = "Câu hỏi của ô chưa rõ; hãy viết lại cho rõ chỉ số, chiều và kỳ."
TABLE_ROWS = 1_000


@dataclass
class Snapshot:
    status: str  # ok, failed
    query_run_ids: list[uuid.UUID] = field(default_factory=list)
    summary: dict[str, Any] | None = None
    error: str | None = None
    # The rows the run returned, for a chart drawn from them in this pass; never recorded.
    rows: list[list[Any]] = field(default_factory=list, repr=False)


def _of_query(outcome: QueryOutcome, versions: list[dict[str, Any]]) -> Snapshot:
    if not outcome.ok:
        return Snapshot("failed", [outcome.query_run_id], error=outcome.error)
    return Snapshot(
        "ok",
        [outcome.query_run_id],
        summary={
            "columns": [c["name"] for c in outcome.columns],
            "row_count": len(outcome.rows),
            "truncated": outcome.truncated,
            "dataset_versions": versions,
        },
        rows=outcome.rows,
    )


async def _query(
    tile: w.Tile, org: uuid.UUID, space: uuid.UUID, asker: uuid.UUID, as_of: datetime.date | None
) -> Snapshot:
    spec = tile.spec if isinstance(tile.spec, dict) else {}
    try:
        async with scoped_session(QUERY_ROLE, org, asker) as session:
            if tile.kind == "table":
                source, sql = await dataset_sql(session, space, spec)
            else:
                sql = str(spec.get("sql") or "")
                if not sql:
                    raise Unbuildable("Ô chưa có câu SQL.")
                source = await sql_source(session, space, sql)
            versions = await datasets_read(session, space, source, sql)
    except (Unbuildable, SqlRejected, KeyError, ValueError) as exc:
        return Snapshot("failed", error=str(exc))
    outcome = await run_query(
        org_id=org,
        data_space_id=space,
        principal_id=asker,
        caller_kind="tile",
        caller_id=tile.id,
        source=source,
        sql=sql,
        secrets=secrets(),
        as_of=as_of,
        limit=int(spec.get("limit") or TABLE_ROWS),
        # DF-08: a tile does not show a table its quality rules or contract hold back.
        quality_gate=True,
    )
    return _of_query(outcome, versions)


def session_period(params: Any) -> str | None:
    """The workspace's period parameter (UC-02-01 step 4), ISO as the api checked it."""
    value = params.get("period") if isinstance(params, dict) else None
    return str(value) if value else None


async def _question(
    tile: w.Tile,
    org: uuid.UUID,
    space: uuid.UUID,
    asker: uuid.UUID,
    as_of: datetime.date | None,
    period: str | None = None,
) -> Snapshot:
    """The tile's question asked of the agent, as the person would ask it, in a conversation of
    the session's; the snapshot keeps the runs its figures were read from."""
    spec = tile.spec if isinstance(tile.spec, dict) else {}
    text = str(spec.get("question") or "").strip()
    if not text:
        return Snapshot("failed", error="Ô chưa có câu hỏi.")
    if period:
        # The session's period stands in for the one the question names (UC-02-01 step 4).
        text = f"{text} (tính cho kỳ {period}, thay cho kỳ câu hỏi nêu)"
    conversation = await asking.open_conversation(
        org, space, asker, title=text, workspace_id=tile.workspace_id
    )
    question = await asking.ask(org, conversation, asker, 1, text, as_of=as_of)
    answer = await asking.answer_of(org, asker, question)
    runs = (
        sorted({uuid.UUID(r) for r in asking.figure_runs(answer.figures)}, key=str)
        if answer is not None and answer.kind not in ("refusal", "clarification")
        else []
    )
    if answer is None or not runs:
        # The snapshot is every member's and the answer the asker's: a fixed reason, its code.
        return Snapshot("failed", error=_not_answered(answer))
    async with scoped_session(QUERY_ROLE, org, asker) as session:
        read = {
            r.id: r
            for r in (await session.scalars(select(q.QueryRun).where(q.QueryRun.id.in_(runs))))
        }
        versions: dict[str, dict[str, Any]] = {}
        for run in read.values():
            source = await session.get(catalog.Source, run.source_id) if run.source_id else None
            if source is not None and run.sql_generated:
                for v in await datasets_read(session, space, source, run.sql_generated):
                    versions[v["dataset_id"]] = v
    metric_versions = [str(v) for r in runs if r in read for v in read[r].metric_version_ids or []]
    # No text or value: the snapshot is the tile's for every member, the figures are the asker's.
    # The parameters it ran under are kept, so each tile's history says what changed it.
    summary: dict[str, Any] = {
        "figure_count": len(answer.figures or []),
        "metric_version_id": metric_versions[0] if metric_versions else None,
        "dataset_versions": sorted(versions.values(), key=lambda v: v["dataset_id"]),
        "question_id": str(question),
    }
    if period:
        summary["params"] = {"period": period}
    return Snapshot("ok", runs, summary=summary)


def _not_answered(answer: Any) -> str:
    if answer is not None and answer.kind == "clarification":
        return UNCLEAR
    refusal = ((answer.number_check or {}) if answer is not None else {}).get("refusal")
    code = refusal.get("code") if isinstance(refusal, dict) else None
    return f"{NOT_ANSWERED} ({code})" if code else NOT_ANSWERED


async def run_tiles(
    org: uuid.UUID,
    workspace_id: uuid.UUID,
    tile_ids: list[uuid.UUID],
    asker: uuid.UUID,
    as_of: datetime.date | None,
) -> dict[uuid.UUID, Snapshot]:
    async with scoped_session(ROLE, org, asker) as session:
        item = await session.get(w.Workspace, workspace_id)
        rows = {
            t.id: t
            for t in (
                await session.scalars(
                    select(w.Tile).where(
                        w.Tile.workspace_id == workspace_id,
                        w.Tile.id.in_(tile_ids),
                        w.Tile.deleted_at.is_(None),
                    )
                )
            ).all()
        }
    if item is None or item.deleted_at is not None:
        return {}
    space = item.data_space_id
    history = as_of is not None and as_of < datetime.date.today()

    done: dict[uuid.UUID, Snapshot] = {}
    for tile_id in tile_ids:
        tile = rows.get(tile_id)
        if tile is None or tile.kind in NOT_QUERIED:
            continue
        upstream = [done[d] for d in tile.depends_on or [] if d in done]
        if any(s.status == "failed" for s in upstream):
            snap = Snapshot("failed", error=DEPENDENCY_FAILED)
        elif history:
            snap = Snapshot("failed", error=HISTORY)
        elif tile.kind == "question":
            snap = await _question(tile, org, space, asker, as_of, session_period(item.params))
        elif tile.kind == "chart" and not (isinstance(tile.spec, dict) and tile.spec.get("sql")):
            snap = await _drawn_from(tile, done, org, asker)
        else:
            snap = await _query(tile, org, space, asker, as_of)
        if tile.kind == "chart":
            _check_chart(tile, snap)
        await _against_previous_definition(tile, snap, org, asker)
        await _freshness(snap, org, asker)
        await _compare_with_previous(tile, snap, org, asker)
        done[tile_id] = snap
        await _record(tile, snap, org, asker, as_of)
    return done


async def _latest_ok(tile: w.Tile, org: uuid.UUID, asker: uuid.UUID) -> w.TileSnapshot | None:
    if tile.latest_snapshot_id is None:
        return None
    async with scoped_session(ROLE, org, asker) as session:
        latest = await session.get(w.TileSnapshot, tile.latest_snapshot_id)
    return latest if latest is not None and latest.status == "ok" else None


async def _against_previous_definition(
    tile: w.Tile, snap: Snapshot, org: uuid.UUID, asker: uuid.UUID
) -> None:
    """AC-02-02-02: a metric tile read on another version of its metric than its last result is
    marked, both versions named, so the change of definition is seen beside the new figures."""
    now = (snap.summary or {}).get("metric_version_id")
    if snap.status != "ok" or not now:
        return
    previous = await _latest_ok(tile, org, asker)
    before = (previous.summary or {}).get("metric_version_id") if previous is not None else None
    if before and before != now:
        assert snap.summary is not None
        snap.summary["definition_changed"] = {"from": before, "to": now}


async def _freshness(snap: Snapshot, org: uuid.UUID, asker: uuid.UUID) -> None:
    """AC-02-02-05: a tile read from a table its data product has overdue or missing still runs,
    and is labelled as old data (data_product_member.freshness_state, as BR-178 reads it)."""
    summary = snap.summary or {}
    ids = {str(i) for i in summary.get("dataset_ids") or []} | {
        str(v.get("dataset_id")) for v in summary.get("dataset_versions") or [] if v
    }
    if snap.status != "ok" or not ids:
        return
    async with scoped_session(ROLE, org, asker) as session:
        late = await session.scalar(
            select(context.DataProductMember.id).where(
                context.DataProductMember.member_kind == "dataset",
                context.DataProductMember.member_ref.in_([uuid.UUID(i) for i in ids]),
                context.DataProductMember.freshness_state.in_(("overdue", "missing")),
            )
        )
    if late is not None:
        assert snap.summary is not None
        snap.summary["stale_data"] = True


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(decimal.Decimal(str(value)))
    except (decimal.InvalidOperation, ValueError):
        return None
    return number if math.isfinite(number) else None


def _check_chart(tile: w.Tile, snap: Snapshot) -> None:
    """chart_check on the rows a chart tile draws (its own query's, or its dependency's run in this
    pass): x is the spec's `x` or the first column, the measures the spec's `y` or every other
    column whose values are all numbers. A dependency drawn from an earlier pass has no rows here
    and is not checked."""
    if snap.status != "ok" or not snap.rows or snap.summary is None or not chart_check.enabled():
        return
    spec = tile.spec if isinstance(tile.spec, dict) else {}
    columns = [str(c) for c in snap.summary.get("columns") or []]
    if not columns:
        return
    x = str(spec["x"]) if spec.get("x") in columns else columns[0]
    at = columns.index(x)
    wanted = spec.get("y") if isinstance(spec.get("y"), list) else None
    measures = [
        i
        for i, c in enumerate(columns)
        if i != at
        and (c in wanted if wanted else True)
        and all(r[i] is None or _number(r[i]) is not None for r in snap.rows)
        and any(r[i] is not None for r in snap.rows)
    ]
    if not measures:
        return
    x_values = [r[at] for r in snap.rows]
    issues = chart_check.check(
        chart_check.Chart(
            chart_type=str(spec.get("type") or "bar"),
            x_label=x,
            x_kind="time" if chart_check.time_grain(x_values) else "category",
            x_values=x_values,
            series=[
                chart_check.Series(
                    key=columns[i], label=columns[i], values=[_number(r[i]) for r in snap.rows]
                )
                for i in measures
            ],
            stack=spec.get("stack") if spec.get("stack") in ("normal", "percent") else None,
        ),
        time_order=time_order,
    )
    found = [i.as_dict() for i in issues]
    chart_check.record(found)
    snap.summary = {
        **snap.summary,
        "chart": {
            "drawable": not chart_check.blocking(issues),
            "issues": found,
            "note": chart_check.reason(issues) if issues else None,
        },
    }


async def _compare_with_previous(
    tile: w.Tile, snap: Snapshot, org: uuid.UUID, asker: uuid.UUID
) -> None:
    """`reproduced` when this run replays the tile's previous snapshot: same person, same SQL,
    every dataset at a known version and the same ones. The result hashes stay on the query runs,
    which only their runner reads; the snapshot says only whether they matched."""
    versions = (snap.summary or {}).get("dataset_versions")
    if (
        snap.status != "ok"
        or not snap.query_run_ids
        or tile.latest_snapshot_id is None
        or not versions
        or any(v.get("version") is None for v in versions)
    ):
        return
    async with scoped_session(ROLE, org, asker) as session:
        previous = await session.get(w.TileSnapshot, tile.latest_snapshot_id)
    if (
        previous is None
        or previous.status != "ok"
        or (previous.summary or {}).get("dataset_versions") != versions
        or len(previous.query_run_ids or []) != len(snap.query_run_ids)
    ):
        return
    async with scoped_session(QUERY_ROLE, org, asker) as session:
        runs = {
            r.id: r
            for r in (
                await session.execute(
                    select(
                        q.QueryRun.id,
                        q.QueryRun.principal_id,
                        q.QueryRun.sql_generated,
                        q.QueryRun.result_hash,
                    ).where(q.QueryRun.id.in_([*previous.query_run_ids, *snap.query_run_ids]))
                )
            ).all()
        }
    pairs = [
        (runs.get(a), runs.get(b))
        for a, b in zip(previous.query_run_ids, snap.query_run_ids, strict=True)
    ]
    if not all(
        a is not None
        and b is not None
        and a.principal_id == b.principal_id == asker
        and a.sql_generated == b.sql_generated
        and a.result_hash
        and b.result_hash
        for a, b in pairs
    ):
        return
    snap.summary = {
        **(snap.summary or {}),
        "reproduced": all(a.result_hash == b.result_hash for a, b in pairs if a and b),
        "replay_of": str(previous.id),
    }


async def _drawn_from(
    tile: w.Tile, done: dict[uuid.UUID, Snapshot], org: uuid.UUID, asker: uuid.UUID
) -> Snapshot:
    if not tile.depends_on:
        return Snapshot("failed", error="Biểu đồ chưa có SQL và không phụ thuộc ô nào.")
    source_id = tile.depends_on[0]
    if source_id in done:
        upstream = done[source_id]
        return Snapshot(
            upstream.status,
            upstream.query_run_ids,
            _data_of(upstream.summary),
            upstream.error,
            rows=upstream.rows,
        )
    async with scoped_session(ROLE, org, asker) as session:
        latest = await session.scalar(
            select(w.TileSnapshot)
            .join(w.Tile, w.Tile.latest_snapshot_id == w.TileSnapshot.id)
            .where(w.Tile.id == source_id)
        )
    if latest is None or latest.status == "failed":
        return Snapshot("failed", error=DEPENDENCY_FAILED)
    return Snapshot("ok", list(latest.query_run_ids), _data_of(latest.summary))


def _data_of(summary: dict[str, Any] | None) -> dict[str, Any] | None:
    """What a chart takes of the tile it draws from: the data's shape and versions, not that
    tile's own verdicts."""
    if summary is None:
        return None
    return {k: v for k, v in summary.items() if k not in ("chart", "reproduced", "replay_of")}


async def _record(
    tile: w.Tile, snap: Snapshot, org: uuid.UUID, asker: uuid.UUID, as_of: datetime.date | None
) -> None:
    async with scoped_session(ROLE, org, asker) as session:
        row = w.TileSnapshot(
            org_id=org,
            tile_id=tile.id,
            query_run_ids=snap.query_run_ids,
            as_of=as_of,
            summary=snap.summary,
            status=snap.status,
            error=snap.error,
        )
        session.add(row)
        await session.flush()
        current = await session.get(w.Tile, tile.id, with_for_update=True)
        if current is None or current.deleted_at is not None:
            return
        kept = (
            await session.get(w.TileSnapshot, current.latest_snapshot_id)
            if snap.status == "failed" and current.latest_snapshot_id is not None
            else None
        )
        if kept is not None and kept.status == "ok":
            # AC-02-02-04: a tile that failed (or whose dependency did) keeps showing its last
            # result; the failed run is in its history with its time and reason, and the tile
            # stays up for a rerun.
            current.stale = True
            return
        current.latest_snapshot_id = row.id
        current.stale = False
        snapshot_id = row.id
        space = await session.scalar(
            select(w.Workspace.data_space_id).where(w.Workspace.id == current.workspace_id)
        )
    # AC-06-05-04: the tile's edges to the metrics and tables its runs read.
    if snap.status == "ok" and space is not None:
        await lineage.tile_refreshed(org, asker, space, tile.id, snapshot_id, snap.query_run_ids)


def _ids(payload: dict[str, Any]) -> list[uuid.UUID]:
    return [uuid.UUID(str(t)) for t in payload.get("tile_ids") or []]


async def tile_run_requested(event: Event) -> None:
    p = event.payload
    await run_tiles(
        event.org_id,
        uuid.UUID(str(p["workspace_id"])),
        _ids(p),
        uuid.UUID(str(p["requested_by"])),
        None,
    )


async def refresh_requested(event: Event) -> None:
    p = event.payload
    workspace_id = uuid.UUID(str(p["workspace_id"]))
    asker = uuid.UUID(str(p["requested_by"]))
    as_of = datetime.date.fromisoformat(str(p["as_of"])) if p.get("as_of") else None
    done = await run_tiles(event.org_id, workspace_id, _ids(p), asker, as_of)
    async with scoped_session(ROLE, event.org_id, asker) as session:
        item = await session.get(w.Workspace, workspace_id, with_for_update=True)
        if item is not None:
            item.last_refreshed_at = datetime.datetime.now(datetime.UTC)
    failed = sum(1 for s in done.values() if s.status == "failed")
    logger.info("workspace %s refreshed: %d tiles, %d failed", workspace_id, len(done), failed)


HANDLERS: dict[str, Handler] = {TILE_RUN: tile_run_requested, REFRESH: refresh_requested}

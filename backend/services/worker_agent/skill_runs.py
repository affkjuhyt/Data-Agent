"""Running a skill (UC-03-01): the `skill_run.requested` handler.

The api records the run `queued` and emits the event (modules/skill/routes.py); this moves it to
`running`, runs its steps, and ends it `succeeded` with a result or `failed` with why. AC-03-01-01
puts skill runs on Temporal (ADR-37, R3). Until then this outbox handler stands in, the way
runs.py does for agent runs: each step is written as it ends, and a redelivered event finds the
run past `queued` and leaves it alone.

First slice: the step kind `decompose` (skill category `decomposition`, "Phân rã biến động",
skills/decomposition.py) with the params {metric, dimension, period, base_period?}, periods as
months "YYYY-MM" or quarters "YYYY-Qn" (base_period defaults to the period before, same grain). Every number comes from a semantic
query run through the Query engine as caller_kind skill_run (AC-03-01-06): no connection of its
own and no sandbox. A step kind this worker does not run (python, external factors, …) fails the
run saying so, rather than producing something it did not compute.

AL-14: the step kind `anomaly` (skill category `quality`, "Phát hiện bất thường",
skills/anomaly.py) with the params {metric, dimension, period}: the metric cut by one dimension
over the period, one query, and the members whose robust z-score (MAD) passes 3.5, with at least
five members. A statistical observation, never a cause.
"""

from __future__ import annotations

import dataclasses
import datetime
import decimal
import logging
import os
import re
import time
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.code_sandbox import client, local
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog, notify, skill
from libs.sql_guard import SqlRejected
from services.worker_agent.agentic.tools import analyze
from services.worker_agent.events import Event, Handler
from services.worker_agent.query.executor import run_query
from services.worker_agent.questions import (
    QUERYABLE,
    _internal_workspace_source,
    dialect_for_source,
    secrets,
)
from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic.analysis import additive_measures
from services.worker_agent.semantic.loader import SpaceLayer, load
from services.worker_agent.skills import anomaly, external_factors
from services.worker_agent.skills.decomposition import (
    NO_VALUE,
    RECONCILE_TOLERANCE,
    Decomposed,
    NotDecomposable,
    Shape,
    Values,
    decompose,
    drivers_of,
    result_of,
    shape_of,
)

logger = logging.getLogger(__name__)

EVENT_TYPE = "skill_run.requested"
ROLE = "svc_skill"
# The semantic layer and the catalogue are read as the Hỏi đáp block reads them.
LAYER_ROLE = "svc_qa"
NOTIFY_ROLE = "svc_notify"
# AC-03-01-02: a run longer than this is background work; its owner is told when it ends.
NOTIFY_AFTER = datetime.timedelta(seconds=30)
_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
_QUARTER = re.compile(r"^(\d{4})-Q([1-4])$")


class RunFailed(Exception):
    """Ends the run `failed` with this message, in Vietnamese, for the person who ran it."""


# How a run that found no data in any period it was asked for begins its error: the periods are
# not in the source (any more), which an eval case reads as "cannot run", not "failed"
# (AC-03-04-03, skill_evals.score).
NO_DATA = "Không có dữ liệu"


def _shift(day: datetime.date, months: int) -> datetime.date:
    index = day.year * 12 + day.month - 1 + months
    return datetime.date(index // 12, index % 12 + 1, 1)


@dataclasses.dataclass
class Period:
    """A month (`months` 1) or a quarter (3), from its first day."""

    start: datetime.date
    months: int = 1

    @property
    def end(self) -> datetime.date:
        return _shift(self.start, self.months)

    @property
    def label(self) -> str:
        if self.months == 3:
            return f"Q{(self.start.month - 1) // 3 + 1}/{self.start.year}"
        return f"{self.start.month:02d}/{self.start.year}"

    def before(self) -> Period:
        return Period(_shift(self.start, -self.months), self.months)


def period_of(raw: object, name: str) -> Period:
    text = str(raw or "")
    month = _MONTH.match(text)
    if month and 1 <= int(month.group(2)) <= 12:
        return Period(datetime.date(int(month.group(1)), int(month.group(2)), 1))
    quarter = _QUARTER.match(text)
    if quarter:
        first = (int(quarter.group(2)) - 1) * 3 + 1
        return Period(datetime.date(int(quarter.group(1)), first, 1), 3)
    raise RunFailed(f"Tham số {name} phải là tháng YYYY-MM hoặc quý YYYY-Qn, nhận được “{raw}”.")


async def run_skill(event: Event) -> None:
    run_id = uuid.UUID(str(event.payload["skill_run_id"]))
    async with scoped_session(ROLE, event.org_id) as session:
        run = await session.get(skill.SkillRun, run_id, with_for_update=True)
        if run is None or run.status != "queued":
            return
        version = await session.get(skill.SkillVersion, run.skill_version_id)
        row = await session.get(skill.Skill, version.skill_id) if version else None
        if version is None or row is None:
            run.status, run.error = "failed", "Không còn phiên bản kỹ năng này."
            run.finished_at = datetime.datetime.now(datetime.UTC)
            return
        run.status = "running"
        run.started_at = datetime.datetime.now(datetime.UTC)
        steps = list(version.steps or [])
        sandbox = dict(version.sandbox_limits or {})
        category = row.category
        about = _About(row.id, row.name, run.started_at)
        principal, space, params = run.principal_id, run.data_space_id, dict(run.params or {})
        as_of = run.as_of
    try:
        cannot = unrunnable(category, steps)
        if cannot is not None:
            raise RunFailed(cannot)
        first = _kinds(steps)[0]
        if first == EXTERNAL:
            result = await _external(
                event.org_id, run_id, principal, space, params, steps[0], as_of
            )
        else:
            run_steps = _anomaly if first == "anomaly" else _decompose
            result = await run_steps(
                event.org_id, run_id, principal, space, with_step_defaults(steps, params)
            )
        stopped = await _python_steps(event.org_id, run_id, steps, sandbox, result)
        if stopped is not None:
            # AC-03-01-03: a Python step stopped (memory, time, a refused call); the run ends
            # failed and keeps what the steps before it produced.
            await _finish(
                event.org_id, run_id, about, status="failed", result=result, error=stopped
            )
            return
    except RunFailed as exc:
        await _finish(event.org_id, run_id, about, status="failed", error=str(exc))
        return
    except Exception:
        # The run is past `queued`, so a redelivery would skip it: end it here, never leave it
        # `running` with nobody working on it.
        logger.exception("skill run %s failed", run_id)
        await _finish(event.org_id, run_id, about, status="failed", error="Lỗi khi chạy kỹ năng.")
        return
    await _finish(event.org_id, run_id, about, status="succeeded", result=result)


# What this worker runs: a skill category and the one step kind it holds.
RUNNABLE = {
    ("decomposition", "decompose"),
    ("quality", "anomaly"),
    ("causal", "external_factors"),
}
EXTERNAL = "external_factors"
# A Python step's seq in skill_run_step, after any data step's (those count from 1).
PYTHON_SEQ = 1000


def _kinds(steps: list[Any]) -> list[str]:
    return [str(s.get("kind")) for s in steps if isinstance(s, dict)]


PYTHON = "python"
# What a data step may fix for every run of its skill; the caller's params still win.
STEP_DEFAULTS = ("metric", "dimension", "base_period")


def with_step_defaults(steps: list[Any], params: dict[str, Any]) -> dict[str, Any]:
    """The run's params over what the skill's first step fixes. A skill written for one metric
    ("Giải thích biên gộp Internet") names it in its step; asked only for a period, the run
    looked for a metric called "" and failed (DS-AW, 12/12/2026)."""
    first = steps[0] if steps and isinstance(steps[0], dict) else {}
    fixed = {k: first[k] for k in STEP_DEFAULTS if first.get(k) not in (None, "")}
    return {**fixed, **{k: v for k, v in params.items() if v not in (None, "")}}


def unrunnable(category: str, steps: list[Any]) -> str | None:
    """Why this worker cannot run a version with these steps, or None when it can. The eval of a
    version (skill_evals.py) asks before it runs any case, so it fails once, saying so. A data
    step may be followed by Python steps over its result (UC-03-01), run in the sandbox."""
    kinds = _kinds(steps)
    if kinds and (category, kinds[0]) in RUNNABLE and all(k == PYTHON for k in kinds[1:]):
        if len(kinds) > 1 and analyze.mode() == "off":
            return "Kỹ năng có bước Python nhưng sandbox chưa được bật (AGENT_PYTHON_SANDBOX)."
        return None
    return (
        "Kỹ năng có bước mà worker chưa chạy được ("
        + ", ".join(kinds or ["không có bước"])
        + "); hiện chỉ chạy được bước decompose (phân rã), anomaly (bất thường)"
        + " và external_factors (yếu tố bên ngoài)."
    )


@dataclasses.dataclass(frozen=True)
class _About:
    skill_id: uuid.UUID
    name: str
    started: datetime.datetime


def _table(result: dict[str, Any]) -> dict[str, Any]:
    """What a Python step reads as `d1`: the data step's figures as rows (a decomposition's
    contributions, an anomaly's outliers), else the figures themselves as one row."""
    figures = result.get("figures") if isinstance(result.get("figures"), dict) else {}
    rows = (
        figures.get("contributions") or figures.get("factors")
        if isinstance(figures, dict)
        else None
    )
    if not rows:
        anomaly = result.get("anomaly") if isinstance(result.get("anomaly"), dict) else {}
        rows = anomaly.get("outliers") if isinstance(anomaly, dict) else None
    if rows and isinstance(rows, list) and isinstance(rows[0], dict):
        columns = list(rows[0])
        return {"columns": columns, "rows": [[r.get(c) for c in columns] for r in rows]}
    flat = {k: v for k, v in (figures or {}).items() if not isinstance(v, list | dict)}
    return {"columns": list(flat), "rows": [list(flat.values())]}


async def _python_steps(
    org_id: uuid.UUID,
    run_id: uuid.UUID,
    steps: list[Any],
    sandbox: dict[str, Any],
    result: dict[str, Any],
) -> str | None:
    """The version's Python steps, each over the data step's result as `d1`, in the sandbox with
    the version's limits (BR-94: at most 2 vCPU, 4 GiB, 120 s; never the network; files and
    processes refused by its checks). Their tables go in result["python"]. Why one stopped, or
    None when all ran."""
    code_steps = [s for s in steps if isinstance(s, dict) and s.get("kind") == PYTHON]
    if not code_steps:
        return None
    limits = local.limits_of(sandbox, local.SKILL_LIMITS)
    data = {"d1": _table(result)}
    for n, step in enumerate(code_steps, 1):
        seq = PYTHON_SEQ + n
        name = str(step.get("name") or f"Bước Python {n}")
        started = time.monotonic()
        code = str(step.get("code") or "")
        try:
            if analyze.mode() == "service":
                done = await client.run(os.environ["AGENT_SANDBOX_URL"], code, data, limits.view())
            else:
                done = await local.run(code, data, limits)
        except local.CodeRejected as exc:
            await _step(org_id, run_id, seq, name, status="error", started=started)
            return f"{name} bị chặn: {exc}"
        if not done.ok:
            await _step(org_id, run_id, seq, name, status="error", started=started)
            return f"{name} dừng: {done.error}"
        await _step(
            org_id,
            run_id,
            seq,
            name,
            status="ok",
            started=started,
            output={"rows": len(done.rows)},
        )
        result.setdefault("python", []).append(
            {"name": name, "columns": done.columns, "rows": done.rows, "truncated": done.truncated}
        )
    return None


async def _finish(
    org_id: uuid.UUID,
    run_id: uuid.UUID,
    about: _About,
    *,
    status: str,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    async with scoped_session(ROLE, org_id) as session:
        run = await session.get(skill.SkillRun, run_id, with_for_update=True)
        # Cancelled meanwhile: the api's status stands.
        if run is None or run.status != "running":
            return
        run.status, run.result, run.error = status, result, error
        run.finished_at = datetime.datetime.now(datetime.UTC)
        principal, space, caller = run.principal_id, run.data_space_id, run.caller_kind
    logger.info("skill run %s: %s", run_id, status if error is None else f"{status}: {error}")
    # A case of a version's eval is told once, with the eval's result (skill_evals.py).
    if caller == "eval" or run.finished_at - about.started < NOTIFY_AFTER:
        return
    # The person has left the screen by now: tell them in the app, without the figures (the
    # notification body holds no data, notify.notification.body).
    async with scoped_session(NOTIFY_ROLE, org_id, principal) as session:
        session.add(
            notify.Notification(
                id=uuid7(),
                org_id=org_id,
                user_id=principal,
                data_space_id=space,
                kind="task_done",
                title=f"{about.name}: "
                + ("đã chạy xong" if status == "succeeded" else "chạy không thành công"),
                body=None if status == "succeeded" else error,
                link=f"/skill_run/{about.skill_id}",
                source_ref=run_id,
            )
        )


async def _step(
    org_id: uuid.UUID,
    run_id: uuid.UUID,
    seq: int,
    name: str,
    *,
    status: str,
    started: float,
    query_run_id: uuid.UUID | None = None,
    output: dict[str, Any] | None = None,
) -> None:
    async with scoped_session(ROLE, org_id) as session:
        # A redelivery replays the steps already written; the first one stands.
        exists = await session.scalar(
            select(skill.SkillRunStep.id).where(
                skill.SkillRunStep.skill_run_id == run_id, skill.SkillRunStep.seq == seq
            )
        )
        if exists is None:
            session.add(
                skill.SkillRunStep(
                    id=uuid7(),
                    org_id=org_id,
                    skill_run_id=run_id,
                    seq=seq,
                    name=name,
                    query_run_id=query_run_id,
                    output=output,
                    status=status,
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
            )


async def _decompose(
    org_id: uuid.UUID,
    run_id: uuid.UUID,
    principal: uuid.UUID,
    space: uuid.UUID,
    params: dict[str, Any],
) -> dict[str, Any]:
    current = period_of(params.get("period"), "period")
    base = period_of(params["base_period"], "base_period") if params.get("base_period") else None
    base = base or current.before()
    if base.months != current.months:
        raise RunFailed("Kỳ so sánh và kỳ phân tích phải cùng là tháng hoặc cùng là quý.")
    if base.start >= current.start:
        raise RunFailed("Kỳ so sánh phải trước kỳ phân tích.")
    async with scoped_session(LAYER_ROLE, org_id, principal) as session:
        layer = await load(session, space)
        version, metric_name, shape, dimensions = _plan(layer, params)
        source = await _source(session, layer, version, dimensions[0], space=space, org_id=org_id)
    measures = [shape.numerator] + ([shape.denominator] if shape.denominator else [])
    seq = 0
    skipped: list[str] = []
    # AC-03-01-04: the first dimension that has data in either period is decomposed; one with
    # none (no rows, or only empty members) is skipped and the result says so. With `rank` (the
    # question named no cut), every dimension is decomposed and the most concentrated change wins.
    rank = bool(params.get("rank")) and len(dimensions) > 1
    found: list[tuple[c.Dimension, Decomposed, dict[str, Values]]] = []
    for dimension in dimensions:
        values: dict[str, Values] = {}
        for period in (base, current):
            rows_by: dict[str, list[decimal.Decimal | None]] = {}
            for i, measure in enumerate(measures):
                seq += 1
                rows = await _query(
                    org_id,
                    run_id,
                    seq,
                    principal,
                    space,
                    layer,
                    source,
                    dataclasses.replace(version, expression=measure),
                    dimension,
                    period,
                    name=f"Truy vấn {measure} theo {dimension.name} kỳ {period.label}",
                )
                for member, value in rows:
                    rows_by.setdefault(member, [None, None])[i] = value
            values[period.label] = {
                m: (num or decimal.Decimal(0), den) for m, (num, den) in rows_by.items()
            }
        members = set(values[base.label]) | set(values[current.label])
        if members <= {NO_VALUE}:
            skipped.append(f"chiều {dimension.name}")
            continue
        seq += 1
        started = time.monotonic()
        try:
            decomposed = decompose(shape, values[base.label], values[current.label])
        except NotDecomposable as exc:
            await _step(org_id, run_id, seq, "Phân rã", status="error", started=started)
            raise RunFailed(f"Không phân rã được: {exc}.") from exc
        await _step(
            org_id,
            run_id,
            seq,
            f"Phân rã theo {dimension.name}",
            status="ok",
            started=started,
            output={
                "reconciled": abs(decomposed.residual) <= RECONCILE_TOLERANCE,
                "members": len(decomposed.contributions),
            },
        )
        found.append((dimension, decomposed, values))
        if not rank:
            break
    if found:
        drivers = drivers_of(
            [(dim.code, dim.name, d) for dim, d, _ in found],
            decimals=version.decimals,
            unit=version.unit,
        )
        dimension, decomposed, values = next(
            entry for entry in found if entry[0].code == drivers[0]["dimension"]
        )
        missing = [p.label for p in (base, current) if not values[p.label]]
        skipped += [f"kỳ {label}" for label in missing]
        result = result_of(
            decomposed,
            shape,
            metric_name=metric_name,
            dimension_name=dimension.name,
            unit=version.unit,
            decimals=version.decimals,
            base_label=base.label,
            current_label=current.label,
            skipped=skipped,
        )
        result["dimension"] = dimension.code
        if missing:
            # A period the source no longer holds: said in the summary, and named here for an
            # eval case to tell from a wrong figure (AC-03-04-03).
            result["missing_periods"] = missing
        if rank:
            top = drivers[0]
            result["drivers"] = drivers
            result["summary"] += (
                f" Trong {len(drivers)} chiều đã thử, thay đổi tập trung nhất theo "
                f"{dimension.name.lower()}: {top['top_member']} chiếm {top['top_share_text']}"
                " mức thay đổi."
            )
        return result
    raise RunFailed(
        f"{NO_DATA} {metric_name} theo {', '.join(d.name for d in dimensions)} trong hai kỳ."
    )


async def _anomaly(
    org_id: uuid.UUID,
    run_id: uuid.UUID,
    principal: uuid.UUID,
    space: uuid.UUID,
    params: dict[str, Any],
) -> dict[str, Any]:
    period = period_of(params.get("period"), "period")
    async with scoped_session(LAYER_ROLE, org_id, principal) as session:
        layer = await load(session, space)
        version, metric_name, dimensions = _metric_and_dimensions(layer, params)
        if len(dimensions) != 1:
            raise RunFailed("Tìm bất thường theo đúng một chiều.")
        dimension = dimensions[0]
        source = await _source(session, layer, version, dimension, space=space, org_id=org_id)
    rows = await _query(
        org_id,
        run_id,
        1,
        principal,
        space,
        layer,
        source,
        version,
        dimension,
        period,
        name=f"Truy vấn {metric_name} theo {dimension.name} kỳ {period.label}",
    )
    # A row without a member or a value is not a group to compare.
    points = [anomaly.Point(m, v) for m, v in rows if v is not None and m != NO_VALUE]
    started = time.monotonic()
    try:
        result = anomaly.result_of(
            points,
            metric_name=metric_name,
            dimension_name=dimension.name,
            unit=version.unit,
            decimals=version.decimals,
        )
    except anomaly.NotEnough as exc:
        await _step(org_id, run_id, 2, "Tìm nhóm lệch hẳn", status="error", started=started)
        raise RunFailed(f"Không đủ nhóm để tìm bất thường: {exc}") from exc
    found = result["anomaly"]
    await _step(
        org_id,
        run_id,
        2,
        "Tìm nhóm lệch hẳn",
        status="ok",
        started=started,
        output={"members": found["n_members"], "outliers": len(found["outliers"])},
    )
    return {**result, "dimension": dimension.code, "period": period.label}


# A skill's window: 36 months unless its parameters ask otherwise, never more than five years.
EXTERNAL_PERIODS = 36
EXTERNAL_MAX_PERIODS = 60


async def _external(
    org_id: uuid.UUID,
    run_id: uuid.UUID,
    principal: uuid.UUID,
    space: uuid.UUID,
    params: dict[str, Any],
    step: dict[str, Any],
    as_of: datetime.date | None,
) -> dict[str, Any]:
    """UC-03-02: the metric month by month over the window ending at `period`, through the Query
    engine as the person who runs it, against the org's external series as published by as_of
    (skills/external_factors.py). The threshold is the step's `alpha` (BR-93: the skill's own
    configuration, changed by a new version)."""
    period = period_of(params.get("period"), "period")
    if period.months != 1:
        raise RunFailed("Tìm yếu tố bên ngoài theo tháng: tham số period là YYYY-MM.")
    try:
        periods = int(params.get("periods") or EXTERNAL_PERIODS)
    except (TypeError, ValueError) as exc:
        raise RunFailed("Tham số periods là số tháng.") from exc
    if not external_factors.MIN_POINTS <= periods <= EXTERNAL_MAX_PERIODS:
        raise RunFailed(
            f"Cửa sổ từ {external_factors.MIN_POINTS} đến {EXTERNAL_MAX_PERIODS} tháng."
        )
    raw_alpha = step.get("alpha", external_factors.DEFAULT_ALPHA)
    alpha = float(raw_alpha) if isinstance(raw_alpha, int | float) else -1.0
    if not 0 < alpha < 1:
        raise RunFailed("Ngưỡng alpha của kỹ năng phải nằm giữa 0 và 1.")
    end = f"{period.start.year:04d}-{period.start.month:02d}"
    labels = external_factors.window(end, periods)
    first = period_of(labels[0], "period")
    cutoff = (
        datetime.datetime.combine(as_of, datetime.time.max, datetime.UTC)
        if as_of is not None
        else datetime.datetime.now(datetime.UTC)
    )
    async with scoped_session(LAYER_ROLE, org_id, principal) as session:
        layer = await load(session, space)
        version, metric_name = _metric_of(layer, params)
        when = c.time_dimension_of(version, layer.layer)
        if when is None:
            raise RunFailed(f"{metric_name} không có chiều thời gian để đọc theo tháng.")
        source = await _source(session, layer, version, when, space=space, org_id=org_id)
    started = time.monotonic()
    request = c.Request(
        version, group_by=[when.code], period=c.Period(first.start, period.end), grain="month"
    )
    name = f"Truy vấn {metric_name} theo tháng, {periods} kỳ đến {period.label}"
    try:
        compiled = c.compile_metric(request, layer.layer, dialect=dialect_for_source(source.kind))
    except (c.CompileError, SqlRejected) as exc:
        await _step(org_id, run_id, 1, name, status="error", started=started)
        raise RunFailed(str(exc)) from exc
    outcome = await run_query(
        org_id=org_id,
        data_space_id=space,
        principal_id=principal,
        caller_kind="skill_run",
        caller_id=run_id,
        source=source,
        sql=compiled.sql,
        secrets=secrets(),
        metric_version_ids=[version.id],
    )
    await _step(
        org_id,
        run_id,
        1,
        name,
        status="ok" if outcome.ok else "error",
        started=started,
        query_run_id=outcome.query_run_id,
        output={"rows": len(outcome.rows)},
    )
    if not outcome.ok:
        raise RunFailed(f"Truy vấn {metric_name} theo tháng không chạy được: {outcome.error}")
    cols = [col["name"] for col in outcome.columns]
    key, val = cols.index(when.code), cols.index("value")
    metric = {
        str(r[key])[:7]: float(r[val])
        for r in outcome.rows
        if r[key] is not None and r[val] is not None
    }
    if not metric:
        raise RunFailed(f"{NO_DATA} của {metric_name} trong {periods} tháng đến {period.label}.")
    started = time.monotonic()
    series, last_published = await _external_series(org_id, step, labels[0], labels[-1], cutoff)
    result = external_factors.result_of(
        metric_name=metric_name,
        metric=metric,
        labels=labels,
        series=series,
        alpha=alpha,
        as_of=cutoff,
        last_published=last_published,
    )
    await _step(
        org_id,
        run_id,
        2,
        "So với các chuỗi bên ngoài",
        status="ok",
        started=started,
        output={
            "series": len(series),
            "excluded": len(result["excluded"]),
            "factors": len(result["external"]["factors"]),
        },
    )
    return {**result, "metric": version.metric_code, "period": period.label}


async def _external_series(
    org_id: uuid.UUID,
    step: dict[str, Any],
    first: str,
    last: str,
    cutoff: datetime.datetime,
) -> tuple[list[external_factors.Series], datetime.datetime | None]:
    """The org's monthly external series (those the step names, else all), each month's value as
    published by `cutoff`: the latest revision published before it, never a later one (BR-11).
    Also when the catalogue last published anything before `cutoff`."""
    wanted = step.get("series")
    codes = [str(x) for x in wanted] if isinstance(wanted, list) and wanted else None
    start = datetime.date(int(first[:4]), int(first[5:7]), 1) - datetime.timedelta(
        days=31 * external_factors.MAX_LAG
    )
    end = _shift(datetime.date(int(last[:4]), int(last[5:7]), 1), 1)
    xs, xo = skill.ExternalSeries, skill.ExternalObservation
    async with scoped_session(ROLE, org_id) as session:
        rows = (
            await session.scalars(
                select(xs)
                .where(
                    xs.org_id == org_id,
                    xs.frequency == "monthly",
                    *([xs.code.in_(codes)] if codes else []),
                )
                .order_by(xs.code)
            )
        ).all()
        observed = (
            (
                await session.execute(
                    select(xo.series_id, xo.observation_date, xo.value)
                    .distinct(xo.series_id, xo.observation_date)
                    .where(
                        xo.org_id == org_id,
                        xo.series_id.in_([r.id for r in rows]),
                        xo.observation_date >= start,
                        xo.observation_date < end,
                        xo.published_at <= cutoff,
                    )
                    .order_by(
                        xo.series_id,
                        xo.observation_date,
                        xo.revision.desc(),
                        xo.published_at.desc(),
                    )
                )
            ).all()
            if rows
            else []
        )
        last_published = await session.scalar(
            select(func.max(xo.published_at)).where(xo.org_id == org_id, xo.published_at <= cutoff)
        )
    values: dict[uuid.UUID, dict[str, float]] = {}
    for series_id, day, value in observed:
        values.setdefault(series_id, {})[f"{day.year:04d}-{day.month:02d}"] = float(value)
    return [
        external_factors.Series(
            id=str(r.id),
            code=r.code,
            name=r.name,
            provider=r.provider,
            values=values.get(r.id, {}),
        )
        for r in rows
    ], last_published


async def _query(
    org_id: uuid.UUID,
    run_id: uuid.UUID,
    seq: int,
    principal: uuid.UUID,
    space: uuid.UUID,
    layer: SpaceLayer,
    source: catalog.Source,
    version: c.MetricVersion,
    dimension: c.Dimension,
    period: Period,
    *,
    name: str,
) -> list[tuple[str, decimal.Decimal | None]]:
    """One measure cut by one dimension over one period, through the Query engine, recorded as
    the run's step `seq`: (member, value) per row."""
    started = time.monotonic()
    request = c.Request(
        version, group_by=[dimension.code], period=c.Period(period.start, period.end)
    )
    try:
        compiled = c.compile_metric(request, layer.layer, dialect=dialect_for_source(source.kind))
    except (c.CompileError, SqlRejected) as exc:
        await _step(org_id, run_id, seq, name, status="error", started=started)
        raise RunFailed(str(exc)) from exc
    outcome = await run_query(
        org_id=org_id,
        data_space_id=space,
        principal_id=principal,
        caller_kind="skill_run",
        caller_id=run_id,
        source=source,
        sql=compiled.sql,
        secrets=secrets(),
        metric_version_ids=[version.id],
    )
    await _step(
        org_id,
        run_id,
        seq,
        name,
        status="ok" if outcome.ok else "error",
        started=started,
        query_run_id=outcome.query_run_id,
        output={"rows": len(outcome.rows), "truncated": outcome.truncated},
    )
    if not outcome.ok:
        raise RunFailed(f"Truy vấn kỳ {period.label} không chạy được: {outcome.error}")
    if outcome.truncated:
        raise RunFailed(f"{dimension.name} có quá nhiều giá trị để phân rã (hơn 10.000 dòng).")
    cols = [col["name"] for col in outcome.columns]
    key, val = cols.index(dimension.code), cols.index("value")
    return [
        (
            NO_VALUE if r[key] is None else str(r[key]),
            None if r[val] is None else decimal.Decimal(str(r[val])),
        )
        for r in outcome.rows
    ]


MAX_DIMENSIONS = 5


def _plan(
    layer: SpaceLayer, params: dict[str, Any]
) -> tuple[c.MetricVersion, str, Shape, list[c.Dimension]]:
    version, name, dimensions = _metric_and_dimensions(layer, params)
    try:
        shape = shape_of(version.expression, additive_measures(layer.layer))
    except NotDecomposable as exc:
        raise RunFailed(
            f"{name} không phải tổng hay tỷ lệ của hai tổng nên không phân rã chính xác được."
        ) from exc
    return version, name, shape, dimensions


def _metric_of(layer: SpaceLayer, params: dict[str, Any]) -> tuple[c.MetricVersion, str]:
    code = str(params.get("metric") or "")
    entry = next((m for m in layer.vocabulary.metrics if m.code == code), None)
    if entry is None or entry.metric_id not in layer.versions:
        raise RunFailed(f"Data Space không có chỉ số “{code}” đang hiệu lực.")
    return layer.versions[entry.metric_id], entry.name


def _metric_and_dimensions(
    layer: SpaceLayer, params: dict[str, Any]
) -> tuple[c.MetricVersion, str, list[c.Dimension]]:
    version, metric_name = _metric_of(layer, params)
    # One dimension, or several in order of preference ("san_pham,vung" or a list).
    asked = params.get("dimension")
    codes = (
        [str(a) for a in asked]
        if isinstance(asked, list)
        else [a.strip() for a in str(asked or "").split(",") if a.strip()]
    )
    # Each cut costs two to four queries on the customer's source: the list is capped here, where
    # every caller's parameters arrive, not only in questions.py's plan.
    codes = list(dict.fromkeys(codes))
    if len(codes) > MAX_DIMENSIONS:
        raise RunFailed(f"Phân rã thử tối đa {MAX_DIMENSIONS} chiều, nhận được {len(codes)}.")
    if not codes:
        # Which cut explains a metric is the skill author's choice, not this worker's: say what
        # may be asked instead of looking for a dimension called "" (DS-AW, 12/12/2026).
        allowed = sorted(
            d.code
            for d in layer.layer.dimensions.values()
            if d.id in version.allowed_dimension_ids and not d.is_time
        )
        raise RunFailed(
            f"Kỹ năng chưa nói chia {metric_name} theo chiều nào: truyền tham số dimension"
            f" (được phép: {', '.join(allowed) or 'không chiều nào'})."
        )
    dimensions: list[c.Dimension] = []
    for code in codes:
        dimension = layer.layer.dimensions.get(code)
        if dimension is None or dimension.id not in version.allowed_dimension_ids:
            raise RunFailed(f"{metric_name} không được phép chia theo “{code}”.")
        if dimension.is_time:
            raise RunFailed("Chia theo một chiều không phải thời gian; kỳ đã là tham số riêng.")
        dimensions.append(dimension)
    return version, metric_name, dimensions


async def _source(
    session: AsyncSession,
    layer: SpaceLayer,
    version: c.MetricVersion,
    dimension: c.Dimension,
    *,
    space: uuid.UUID,
    org_id: uuid.UUID,
) -> catalog.Source:
    try:
        probe = c.compile_metric(
            c.Request(version, group_by=[dimension.code]), layer.layer, dialect="postgres"
        )
    except (c.CompileError, SqlRejected) as exc:
        raise RunFailed(str(exc)) from exc
    dataset = layer.datasets[probe.dataset_ids[0]]
    # A table materialised in the Data Space's workspace schema is queried in place on the
    # platform database, as questions.py does (the credit demo's loan snapshot is one).
    if dataset.schema_name == "workspace" and dataset.source_id is None:
        return _internal_workspace_source(space, org_id)
    source = await session.get(catalog.Source, dataset.source_id) if dataset.source_id else None
    if source is None or source.mode != "federated" or source.status not in QUERYABLE:
        raise RunFailed("Bảng của chỉ số này nằm trên một nguồn chưa được phép truy vấn tại chỗ.")
    return source


async def periods_present(
    org_id: uuid.UUID, space: uuid.UUID, principal: uuid.UUID, params: dict[str, Any]
) -> set[str] | None:
    """Which of a case's periods the source holds data of for its metric, read straight from the
    semantic layer, whatever skill version is under test: an eval case is only "not runnable"
    when the source itself lacks the period (AC-03-04-03), never because the version tested
    found nothing. None when it cannot be told (the case is then scored as failed)."""
    try:
        current = period_of(params.get("period"), "period")
        base = (
            period_of(params["base_period"], "base_period")
            if params.get("base_period")
            else current.before()
        )
        async with scoped_session(LAYER_ROLE, org_id, principal) as session:
            layer = await load(session, space)
            version, _, dimensions = _metric_and_dimensions(layer, params)
            source = await _source(
                session, layer, version, dimensions[0], space=space, org_id=org_id
            )
    except (RunFailed, KeyError, ValueError):
        return None
    present: set[str] = set()
    for period in (base, current):
        try:
            compiled = c.compile_metric(
                c.Request(version, period=c.Period(period.start, period.end)),
                layer.layer,
                dialect=dialect_for_source(source.kind),
            )
        except (c.CompileError, SqlRejected):
            return None
        outcome = await run_query(
            org_id=org_id,
            data_space_id=space,
            principal_id=principal,
            caller_kind="ad_hoc",
            caller_id=principal,
            source=source,
            sql=compiled.sql,
            secrets=secrets(),
            metric_version_ids=[version.id],
        )
        if not outcome.ok:
            return None
        if any(v is not None for row in outcome.rows for v in row):
            present.add(period.label)
    return present


HANDLERS: dict[str, Handler] = {EVENT_TYPE: run_skill}

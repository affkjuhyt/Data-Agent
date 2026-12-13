"""A closed period's filed figures, as query_metric reads them (C4, UC-10-01).

A question asked as filed (knowledge_mode period_close) is answered from period.published_result
of the period close whose business date ends the period asked: the figures computed on the
period's snapshot when it was closed, insert-only (BR-42), under the definition in force then
(any version of the metric). They are recorded as a query run with route period_snapshot. Nothing
is read from the source, and no current figure stands in for a filed one: a period not closed,
a metric not filed or a cut not filed is said as such.

A filed figure is the period's total as it was computed, so no row scope or access policy of the
asker can be applied to it: an asker held to some rows, or one a policy applies to, is refused it
(the security review of filed answers, kept from the governed path deleted in wave 2).

A question about the data as it is now, naming a period that has filed figures for the same
reading, is answered with both (BR-39, AC-10-01-02/05): `beside` finds them.
"""

from __future__ import annotations

import datetime
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, update

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import context, period, qa
from libs.sql_guard import SqlRejected
from services.worker_agent.agentic.tools.base import ToolContext
from services.worker_agent.query.executor import record_period_snapshot
from services.worker_agent.query.scope import OutOfScope, active_policies, active_row_scopes
from services.worker_agent.semantic import compiler as c

ROLE = "svc_qa"
# A period close whose figures stand as filed: closed, filed, or filed and later found changed
# (retro_detected keeps the filed figures; a re-filed version is a newer close).
FILED = ("closed", "filed", "retro_detected")


@dataclass(frozen=True)
class Filed:
    close_id: uuid.UUID
    label: str
    business_date: datetime.date
    version: int
    # One row per filed figure of the cut asked: the cut's members in group_by order, the value.
    rows: list[list[Any]]
    metric_version_ids: list[uuid.UUID]
    # Some figure is the report's own, entered by hand and approved (BR-133), not the computed one.
    overridden: bool = False


async def read_by(ctx: ToolContext, filed: Filed, current: c.Compiled) -> set[uuid.UUID] | None:
    """The tables the filed figures were computed from: those of each metric version that was
    filed, which may be an older one than the version in force (`current`). None when a filed
    version cannot be read or no longer compiles on this Data Space: its tables are unknown."""
    tables: set[uuid.UUID] = set()
    older = {v for v in filed.metric_version_ids if v != current.metric_version_id}
    if current.metric_version_id in filed.metric_version_ids:
        tables |= set(current.dataset_ids)
    if not older:
        return tables
    async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
        rows = (
            await session.scalars(
                select(context.MetricVersion).where(context.MetricVersion.id.in_(older))
            )
        ).all()
    if len(rows) != len(older):
        return None
    for row in rows:
        version = c.MetricVersion(
            id=row.id,
            metric_code="",
            display_name=row.display_name,
            expression=row.expression,
            filters=tuple(row.filters or ()),
            unit=row.unit,
            decimals=row.decimals,
            period_semantics=row.period_semantics,
            allowed_dimension_ids=frozenset(row.allowed_dimensions or ()),
            certified=row.status == "certified",
            time_grain=row.time_grain,
            time_dimension_id=row.time_dimension_id,
        )
        try:
            tables |= set(
                c.compile_metric(
                    c.Request(version), ctx.layer.layer, dialect="postgres"
                ).dataset_ids
            )
        except (c.CompileError, SqlRejected):
            return None
    return tables


async def restricted(ctx: ToolContext, tables: set[uuid.UUID] | None) -> bool:
    """Whether the asker may see less than the whole of what the filed figures were computed
    from: a scoped member, a policy that applies to them on any of those tables, or no ask grant
    at all. Tables that cannot be named, or that this asker's layer does not hold, are taken as
    restricted: a filed total is given only when every table behind it is known to be whole."""
    if tables is None or any(t not in ctx.layer.datasets for t in tables):
        return True
    async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
        try:
            if (
                await active_row_scopes(
                    session, data_space_id=ctx.space_id, principal_id=ctx.user_id
                )
                is not None
            ):
                return True
            policies = await active_policies(
                session,
                principal_id=ctx.user_id,
                datasets=[ctx.layer.datasets[t] for t in tables],
                caller_kind="question",
            )
        except OutOfScope:
            return True
    return bool(policies)


async def find(
    ctx: ToolContext, metric_id: uuid.UUID, asked: c.Period, group_by: list[str]
) -> Filed | str | None:
    """The filed figures of `metric_id` for the period `asked`, cut as `group_by`. None when no
    close of this Data Space ends on the period's last day; a sentence when there is one but it
    did not file this metric, or not this cut."""
    last_day = asked.end - datetime.timedelta(days=1)
    async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
        close = await session.scalar(
            select(period.PeriodClose)
            .where(
                period.PeriodClose.org_id == ctx.org_id,
                period.PeriodClose.data_space_id == ctx.space_id,
                period.PeriodClose.business_date == last_day,
                period.PeriodClose.status.in_(FILED),
            )
            .order_by(period.PeriodClose.version.desc())
            .limit(1)
        )
        if close is None:
            return None
        published = (
            await session.scalars(
                select(period.PublishedResult)
                .where(
                    period.PublishedResult.org_id == ctx.org_id,
                    period.PublishedResult.period_close_id == close.id,
                    period.PublishedResult.metric_version_id.in_(
                        select(context.MetricVersion.id).where(
                            context.MetricVersion.metric_id == metric_id
                        )
                    ),
                )
                .order_by(period.PublishedResult.id)
            )
        ).all()
    if not published:
        return f"kỳ {close.period_label} đã chốt nhưng không nộp chỉ số này"
    cut = [r for r in published if set(r.dimension_key or {}) == set(group_by)]
    if not cut:
        filed_cuts = sorted({", ".join(sorted(r.dimension_key or {})) or "tổng" for r in published})
        return (
            f"kỳ {close.period_label} không nộp chỉ số này theo lát cắt đã hỏi; các lát cắt đã"
            f" nộp: {'; '.join(filed_cuts)}"
        )
    return Filed(
        close_id=close.id,
        label=close.period_label,
        business_date=close.business_date,
        version=close.version,
        rows=[[*((r.dimension_key or {}).get(g) for g in group_by), _as_filed(r)] for r in cut],
        metric_version_ids=list(dict.fromkeys(r.metric_version_id for r in cut)),
        overridden=any(_reported(r) for r in cut),
    )


def _reported(result: period.PublishedResult) -> bool:
    """Whether the report's own value was filed: entered by hand, which the table admits only
    with its reason and the controller's approval (BR-133)."""
    return bool(result.manual_override and result.reported_value is not None)


def _as_filed(result: period.PublishedResult) -> Any:
    """The figure as filed: the report's own value when it was, else the one computed on the
    snapshot."""
    return result.reported_value if _reported(result) else result.value


async def record(ctx: ToolContext, filed: Filed, columns: list[str]) -> uuid.UUID:
    """The filed rows as a query run (route period_snapshot): the run the figures point at."""
    outcome = await record_period_snapshot(
        org_id=ctx.org_id,
        data_space_id=ctx.space_id,
        principal_id=ctx.user_id,
        caller_id=ctx.question_id,
        period_close_id=filed.close_id,
        metric_version_ids=filed.metric_version_ids,
        columns=[
            {"name": name, "type": "numeric" if i == len(columns) - 1 else "text"}
            for i, name in enumerate(columns)
        ],
        rows=[[*row[:-1], str(row[-1])] for row in filed.rows],
    )
    return outcome.query_run_id


async def date_question(ctx: ToolContext, filed: Filed) -> None:
    """AC-10-01-01: a question answered as filed is dated by the period's business date, when it
    named no date of its own."""
    async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
        await session.execute(
            update(qa.Question)
            .where(qa.Question.id == ctx.question_id, qa.Question.as_of.is_(None))
            .values(as_of=filed.business_date)
        )


def said(filed: Filed) -> str:
    """Where a filed figure comes from, in the caveats the answer keeps."""
    how = (
        "số trên báo cáo đã nộp, nhập tay và đã duyệt"
        if filed.overridden
        else "tính trên bản chụp lúc chốt"
    )
    return (
        f"Số đã nộp của kỳ {filed.label} (chốt ngày {filed.business_date:%d/%m/%Y}, lần chốt"
        f" {filed.version}), {how}; không phải số trên dữ liệu hiện tại."
    )

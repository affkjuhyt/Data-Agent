"""Verified queries (R1-08, UC-07-02): an SQL a steward approved for a question, which the agent's
run_verified_query runs when the planner judges the question is that one; the answer is VERIFIED
(invariant 14: Đã kiểm > Có quản trị > Khám phá).

An approved example is context.example_query with status active. Its SQL may name the period it
reads with two placeholders, `:period_start` (inclusive) and `:period_end` (exclusive), so one
approved query answers "Doanh thu theo kênh tháng 9/2026" and "… tháng này" alike: the period bound
is the one the planner names, else the example's own. The design has no column for parameters, so
the placeholders are the whole of the binding.
"""

from __future__ import annotations

import datetime
import re
import uuid
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db import space_schema
from libs.dataagent_db.models import catalog, context
from libs.sql_guard import SqlRejected, check_read_only, tables_of
from services.worker_agent.understand.text import FoundPeriod

_PLACEHOLDER = re.compile(r":(period_start|period_end)\b")


def has_placeholders(sql: str) -> bool:
    return bool(_PLACEHOLDER.search(sql))


def period_refusal(sql: str, own: FoundPeriod | None, asked: FoundPeriod | None) -> str | None:
    """Why an approved query cannot answer the asked period: with no placeholders its dates are
    written in its SQL, so it would answer its own period under the asked one's name."""
    if asked is None or has_placeholders(sql):
        return None
    if own is not None and (own.start, own.end) == (asked.start, asked.end):
        return None
    # Neutral on purpose: naming its fixed period ("FY2013") led the replanner to title its next
    # step by that fiscal year, and the args checker to read it as one (DS-AW, 20/12/2026).
    return (
        f"truy vấn đã duyệt này không đổi được kỳ, không chạy được cho kỳ {asked.label};"
        " dùng query_metric cho kỳ được hỏi"
    )


def bind(sql: str, period: FoundPeriod | None, today: datetime.date) -> str:
    """The SQL with its period placeholders as date literals: the given period, else the month of
    `today` (what the checker runs an example with when its question names none)."""
    if period is None:
        start = today.replace(day=1)
        end = (start + datetime.timedelta(days=32)).replace(day=1)
    else:
        start, end = period.start, period.end
    dates = {"period_start": start.isoformat(), "period_end": end.isoformat()}
    return _PLACEHOLDER.sub(lambda m: f"'{dates[m.group(1)]}'", sql)


async def active_examples(
    session: AsyncSession, space_id: uuid.UUID
) -> list[tuple[uuid.UUID, str, str]]:
    rows = (
        await session.execute(
            select(context.ExampleQuery.id, context.ExampleQuery.question, context.ExampleQuery.sql)
            .where(
                context.ExampleQuery.data_space_id == space_id,
                context.ExampleQuery.status == "active",
            )
            .order_by(context.ExampleQuery.updated_at.desc(), context.ExampleQuery.id)
        )
    ).all()
    return [(i, str(q), str(s)) for i, q, s in rows]


@dataclass(frozen=True)
class Origin:
    """Where an approved SQL runs: one source (`source_id`), or the Data Space's workspace tables
    (None); `ok` False when its tables are of no dataset, or of several sources."""

    ok: bool
    source_id: uuid.UUID | None = None
    # The datasets it reads, for the guards a run adds (the question's purpose, an agent's scope).
    dataset_ids: tuple[uuid.UUID, ...] = ()


async def origin_of(
    session: AsyncSession, space_id: uuid.UUID, sql: str, principal_id: uuid.UUID
) -> Origin:
    """The datasets are those `principal_id` may read as query/scope.datasets_read sees them:
    enabled, and no one else's personal table (BR-111); run_query checks it again."""
    try:
        tables = tables_of(check_read_only(sql, "postgres"), "postgres")
    except SqlRejected:
        return Origin(False)
    if not tables:
        return Origin(False)
    datasets = (
        await session.scalars(
            select(catalog.Dataset).where(
                catalog.Dataset.data_space_id == space_id,
                catalog.Dataset.deleted_at.is_(None),
                catalog.Dataset.enabled.is_(True),
                or_(
                    catalog.Dataset.scope != "personal",
                    catalog.Dataset.created_by == principal_id,
                ),
            )
        )
    ).all()
    sources: set[uuid.UUID | None] = set()
    read: list[uuid.UUID] = []
    for schema, name in tables:
        found = [
            d
            for d in datasets
            if d.table_name.lower() == name.lower()
            and (schema is None or d.schema_name.lower() == schema.lower())
        ]
        if not found:
            return Origin(False)
        # A loaded copy runs where it was loaded, on the platform (AC-04-06-05).
        sources |= {None if space_schema.platform_dataset(d) else d.source_id for d in found}
        read += [d.id for d in found]
    return Origin(True, sources.pop(), tuple(read)) if len(sources) == 1 else Origin(False)

"""What other api modules may ask the period module.

ADR-28: the MCP tool get_published_result (integration/mcp.py) reads a metric's filed figures
here, not period.published_result itself. The metric's versions come from the context module
(context.metric_version_ids): a figure was filed with the version in force then, which may not
be today's.
"""

from __future__ import annotations

import datetime
import decimal
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import literal, select
from sqlalchemy.dialects.postgresql import JSONB

from libs.dataagent_db.models import period
from services.api.kernel.auth import Principal
from services.api.kernel.db import transaction

ROLE = "svc_period"
# A period whose figures are frozen (BR-41, BR-42): the only ones a figure was filed in.
FILED = ("closed", "filed", "retro_detected")


@dataclass(frozen=True)
class Filed:
    period_label: str
    close_version: int
    status: str
    value: decimal.Decimal
    reported_value: decimal.Decimal | None
    report_ref: str
    filed_at: datetime.date | None
    sha256: str
    metric_version_id: uuid.UUID


async def published_results(
    principal: Principal,
    data_space: uuid.UUID,
    metric_version_ids: Sequence[uuid.UUID],
    period_label: str | None = None,
) -> list[Filed]:
    """The whole-metric figures filed for these versions in this space's frozen periods, newest
    period first and, within one, the newest close (a retro change files it again, BR-43)."""
    if not metric_version_ids:
        return []
    pr, pc = period.PublishedResult, period.PeriodClose
    query = (
        select(pr, pc)
        .join(pc, pc.id == pr.period_close_id)
        .where(
            pc.org_id == principal.org_id,
            pc.data_space_id == data_space,
            pc.status.in_(FILED),
            pr.metric_version_id.in_(list(metric_version_ids)),
            pr.dimension_key == literal({}, type_=JSONB),
        )
        .order_by(pc.period_label.desc(), pc.version.desc())
    )
    if period_label:
        query = query.where(pc.period_label == period_label)
    async with transaction(ROLE, principal) as session:
        rows = (await session.execute(query)).all()
    return [
        Filed(
            period_label=close.period_label,
            close_version=close.version,
            status=close.status,
            value=result.value,
            reported_value=result.reported_value,
            report_ref=result.report_ref,
            filed_at=close.filed_at,
            sha256=result.sha256,
            metric_version_id=result.metric_version_id,
        )
        for result, close in rows
    ]

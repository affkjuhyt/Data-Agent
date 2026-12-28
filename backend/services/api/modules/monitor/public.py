"""What other api modules may ask the monitor module (ADR-28: through this, not its tables).

An investigation opened from an alert (docs/design/analytics.md §9.6) is a workspace the
workspace module creates; it asks here what the alert is about: its metric, its period and the
dimension its monitor is split by, from the caller's Data Space only.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select

from libs.contracts.v1.alert import without_figures
from libs.dataagent_db.models import context, monitor
from services.api.kernel.auth import Principal
from services.api.kernel.db import transaction
from services.api.modules.monitor.support import ROLE, bare, reader_limits


@dataclass(frozen=True)
class AlertSubject:
    alert_id: uuid.UUID
    monitor_id: uuid.UUID
    metric_code: str
    metric_name: str
    period: str | None
    split: str | None
    summary: str


async def alert_subject(
    principal: Principal, data_space: uuid.UUID, alert_id: uuid.UUID
) -> AlertSubject | None:
    """The alert's subject, or None when it is not an alert of this Data Space or not one the
    caller may see; its summary as they may see it (support.reader_limits)."""
    async with transaction(ROLE, principal) as session:
        found = (
            await session.execute(
                select(
                    monitor.Alert,
                    monitor.Monitor,
                    context.Metric.code,
                    context.Metric.current_version,
                )
                .join(monitor.Monitor, monitor.Monitor.id == monitor.Alert.monitor_id)
                .join(context.Metric, context.Metric.id == monitor.Monitor.metric_id)
                .where(
                    monitor.Alert.id == alert_id,
                    monitor.Alert.org_id == principal.org_id,
                    monitor.Monitor.data_space_id == data_space,
                )
            )
        ).first()
        if found is None:
            return None
        alert, row, code, current = found
        blocked, narrowed = await reader_limits(principal, data_space, {row.metric_id})
        if row.metric_id in blocked:
            return None
        summary = (
            without_figures(alert.summary, alert.period_label)
            if bare(principal, alert.kind, row.metric_id, row.owner_id, narrowed)
            else alert.summary
        )
        # The name of the version in force; a metric without one is named by its code.
        name = await session.scalar(
            select(context.MetricVersion.display_name).where(
                context.MetricVersion.metric_id == row.metric_id,
                context.MetricVersion.version == current,
            )
        )
        scope = row.scope_filter if isinstance(row.scope_filter, dict) else {}
        split = scope.get("split")
        return AlertSubject(
            alert_id=alert.id,
            monitor_id=row.id,
            metric_code=code,
            metric_name=name or code,
            period=alert.period_label,
            split=split if isinstance(split, str) and split and split != "none" else None,
            summary=summary,
        )


async def schedules_on_workspaces(
    principal: Principal, workspace_ids: set[uuid.UUID]
) -> list[tuple[uuid.UUID, str, uuid.UUID]]:
    """(schedule, title, owner) of the report schedules rendering one of these sessions
    (UC-03-06: a skill used in a session reaches the reports made from it)."""
    if not workspace_ids:
        return []
    r = monitor.ReportSchedule
    async with transaction(ROLE, principal) as session:
        rows = (
            await session.execute(
                select(r.id, r.title, r.owner_id).where(
                    r.org_id == principal.org_id,
                    r.workspace_id.in_(workspace_ids),
                    r.deleted_at.is_(None),
                )
            )
        ).all()
    return [(row[0], row[1], row[2]) for row in rows]

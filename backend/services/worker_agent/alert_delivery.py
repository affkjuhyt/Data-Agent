"""A monitor's alert told to the people who watch it (UC-08-02, AC-08-02-01).

`alert.fired` (monitor.outbox, monitor_runs.py) is written with the alert. Here:
* The monitor's owner and its recipients each get a notification of kind alert, if they may see
  the alert (alert_readers.py). Its body is the alert's three lines (what changed, the rule, what
  to do), without the figures for a reader who may see less, with a link to the alert. Each person
  gets it on the external channels their preference for alerts names (channels/gateway.deliver).
  The external card carries the title and the link only, never a figure (BR-68).
* A monitor set to `with_analysis` also has its investigation opened (AL-11). This is the
  workspace the alert's "Mở điều tra" makes, created_from the alert, holding the plan that splits
  the change by dimension. The owner gets the session, and the notification links to it.

A person already told of this alert is not told again: a member joining the period's alert fires
the event once more, and the alert they were told of is the same.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select

from libs.contracts.v1.investigation import investigation
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import context, monitor, notify
from libs.dataagent_db.models import workspace as ws
from libs.dataagent_db.outbox_relay import Event, Handler
from services.worker_agent import alert_readers, report_runs
from services.worker_agent.channels import gateway, quiet
from services.worker_agent.channels.cards import alert_card

logger = logging.getLogger(__name__)

FIRED = "alert.fired"
MONITOR_ROLE = "svc_monitor"
NOTIFY_ROLE = "svc_notify"
WORKSPACE_ROLE = "svc_workspace"


def _recipient(item: Any) -> uuid.UUID | None:
    """A person named in monitor.recipients: {"user_id"} as written before, or the screen's
    {"principal_type": "user", "principal_id"}. A group is nobody here: it is never expanded."""
    if isinstance(item, dict):
        if item.get("principal_type", "user") != "user":
            return None
        raw = item.get("user_id", item.get("principal_id"))
    else:
        raw = item
    try:
        return uuid.UUID(str(raw))
    except ValueError:
        return None


def _recipients(row: monitor.Monitor) -> list[uuid.UUID]:
    out = [row.owner_id]
    for item in row.recipients if isinstance(row.recipients, list) else []:
        user = _recipient(item)
        if user is not None and user not in out:
            out.append(user)
    return out


async def _seated(row: monitor.Monitor, users: list[uuid.UUID]) -> list[uuid.UUID]:
    """Those of `users` who may still open the monitor's Data Space: a current seat, in their own
    name or through a group, or its stewardship. The alert's lines carry the space's figures, so a
    recipient never seated, or whose seat has ended, is not told (report_runs.outside_the_space)."""
    outside = await report_runs.outside_the_space(row.org_id, row.data_space_id, set(users))
    return [u for u in users if u not in outside]


async def _investigation(
    org_id: uuid.UUID,
    row: monitor.Monitor,
    alert: monitor.Alert,
    code: str,
    name: str,
) -> uuid.UUID | None:
    """The alert's investigation session, opened once, for the monitor's owner."""
    if not alert.period_label:
        return None
    async with scoped_session(WORKSPACE_ROLE, org_id, row.owner_id) as session:
        found = await session.scalar(
            select(ws.Workspace.id).where(
                ws.Workspace.created_from == "alert", ws.Workspace.created_from_ref == alert.id
            )
        )
        if found is not None:
            return found
        scope = row.scope_filter if isinstance(row.scope_filter, dict) else {}
        split = scope.get("split")
        made = ws.Workspace(
            id=uuid7(),
            org_id=org_id,
            data_space_id=row.data_space_id,
            owner_id=row.owner_id,
            title=f"Điều tra {name} kỳ {alert.period_label}",
            description=alert.summary,
            created_from="alert",
            created_from_ref=alert.id,
            params={
                "alert_id": str(alert.id),
                "monitor_id": str(row.id),
                "metric": code,
                "period": alert.period_label,
                "investigation": investigation(
                    metric_code=code,
                    metric_name=name,
                    period=alert.period_label,
                    split=split if isinstance(split, str) and split and split != "none" else None,
                ),
            },
            created_by=row.owner_id,
            updated_by=row.owner_id,
        )
        session.add(made)
        await session.flush()
        session.add(
            ws.WsParticipant(
                id=uuid7(),
                org_id=org_id,
                workspace_id=made.id,
                principal_type="user",
                principal_id=row.owner_id,
                role="owner",
            )
        )
        return made.id


async def fired(event: Event) -> None:
    alert_id = uuid.UUID(str(event.payload["alert_id"]))
    async with scoped_session(MONITOR_ROLE, event.org_id) as session:
        found = (
            await session.execute(
                select(monitor.Alert, monitor.Monitor)
                .join(monitor.Monitor, monitor.Monitor.id == monitor.Alert.monitor_id)
                .where(monitor.Alert.id == alert_id)
            )
        ).first()
        if found is None:
            return
        alert, row = found
        session.expunge_all()
    async with scoped_session("svc_context", event.org_id) as session:
        metric = (
            await session.execute(
                select(context.Metric.code, context.MetricVersion.display_name)
                .outerjoin(
                    context.MetricVersion,
                    (context.MetricVersion.metric_id == context.Metric.id)
                    & (context.MetricVersion.version == context.Metric.current_version),
                )
                .where(context.Metric.id == row.metric_id)
            )
        ).first()
    code = metric[0] if metric else str(row.metric_id)
    name = (metric[1] if metric else None) or code
    stale = alert.kind == "data_stale"
    # Data not updated is the owner's to chase (AC-08-02-04); a metric alert is every watcher's.
    readers = []
    for user in await _seated(row, [row.owner_id] if stale else _recipients(row)):
        seen = await alert_readers.reading(event.org_id, row.data_space_id, user)
        if seen is not None and row.metric_id in seen.readable:
            readers.append(seen)
    session_id = (
        await _investigation(event.org_id, row, alert, code, name)
        if row.notify_mode == "with_analysis"
        and alert.kind == "metric"
        and any(seen.reader == row.owner_id for seen in readers)
        else None
    )
    title = (
        f"dữ liệu chưa cập nhật cho {name}"
        if stale
        else f"{name} kỳ {alert.period_label or ''}".strip()
    )
    link = f"/analysis/alerts/{alert.id}"
    opened = f"\nPhiên điều tra đã mở: /analysis/sessions/{session_id}" if session_id else ""
    for seen in readers:
        body = seen.shown(alert.summary, alert.kind, alert.period_label, row.owner_id) + opened
        await _tell(event.org_id, row, alert, seen.reader, title, body, link)
    logger.info("worker-agent | alert %s told to %d people", alert.id, len(readers))


async def _tell(
    org_id: uuid.UUID,
    row: monitor.Monitor,
    alert: monitor.Alert,
    user: uuid.UUID,
    title: str,
    body: str,
    link: str,
) -> None:
    async with scoped_session(NOTIFY_ROLE, org_id, user) as session:
        if await session.scalar(
            select(notify.Notification.id).where(
                notify.Notification.source_ref == alert.id,
                notify.Notification.user_id == user,
                notify.Notification.kind == "alert",
            )
        ):
            return
        notification_id = uuid7()
        session.add(
            notify.Notification(
                id=notification_id,
                org_id=org_id,
                user_id=user,
                data_space_id=row.data_space_id,
                kind="alert",
                title=f"Cảnh báo: {title}",
                body=body,
                link=link,
                source_ref=alert.id,
                priority="high",
            )
        )
        pref = await session.scalar(
            select(notify.NotificationPref).where(
                notify.NotificationPref.user_id == user, notify.NotificationPref.kind == "alert"
            )
        )
        wanted: list[Any] = list(pref.channels) if pref else ["in_app"]
        quiet_hours = pref.quiet_hours if pref else None
    card = alert_card(title=f"Cảnh báo: {title}", link=f"{gateway.app_url().rstrip('/')}{link}")
    # AC-08-07-04: an alert inside the person's quiet hours goes out when they end.
    until = await quiet.held_until(org_id, quiet_hours, "alert")
    if until is not None:
        await quiet.hold(
            org_id, user, wanted, card, until, notification_id=notification_id, hitl_request_id=None
        )
        return
    await gateway.deliver(
        org_id,
        user,
        wanted,
        await gateway.bindings(org_id, user),
        card,
        notification_id=notification_id,
        hitl_request_id=None,
    )


HANDLERS: dict[str, Handler] = {FIRED: fired}

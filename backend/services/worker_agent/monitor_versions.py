"""A watched metric changes its definition (UC-08-01, AC-08-01-03).

A monitor reads the metric version in force. When a new version is certified in place of an earlier
one (`metric_version.certified`, version 2 on), each active monitor of the metric is paused. Its
paused_reason names the new version, and its owner is asked in the inbox whether to switch to it.
* "Chuyển sang phiên bản mới": the monitor is active again and judges on the new definition.
* "Giữ tạm dừng": it stays paused until its owner turns it on.

A version that would break a monitor (a dimension it splits or filters on gone, a unit changed) is
never certified in the first place (metric_changes.py). This covers the ones that keep it working,
whose figures may still move under the same name.
"""

from __future__ import annotations

import datetime
import logging
import uuid

from sqlalchemy import select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import context, monitor
from libs.dataagent_db.outbox_relay import Event, Handler

logger = logging.getLogger(__name__)

ROLE = "svc_monitor"
CERTIFIED = "metric_version.certified"
SWITCH = "switch"
KEEP = "keep_paused"
KIND = "clarification"
SOURCE = "monitor"


def reason(code: str, version: int) -> str:
    return f"Chỉ số {code} có phiên bản mới v{version}: chọn chuyển sang hay giữ tạm dừng"


async def certified(event: Event) -> None:
    p = event.payload
    version = int(p.get("version") or 0)
    if version <= 1:
        return
    metric_id = uuid.UUID(str(p["metric_id"]))
    async with scoped_session("svc_context", event.org_id) as session:
        code = await session.scalar(
            select(context.Metric.code).where(context.Metric.id == metric_id)
        )
    why = reason(code or str(metric_id), version)
    async with scoped_session(ROLE, event.org_id) as session:
        watching = (
            await session.scalars(
                select(monitor.Monitor)
                .where(
                    monitor.Monitor.metric_id == metric_id,
                    monitor.Monitor.status == "active",
                    monitor.Monitor.deleted_at.is_(None),
                )
                .with_for_update()
            )
        ).all()
        now = datetime.datetime.now(datetime.UTC)
        for row in watching:
            row.status, row.paused_reason, row.updated_at = "paused", why, now
            request_id = uuid.uuid5(event.event_id, str(row.id))
            session.add(
                monitor.Outbox(
                    id=uuid7(),
                    org_id=event.org_id,
                    aggregate_type="monitor",
                    aggregate_id=row.id,
                    event_type="hitl.requested",
                    payload={
                        "hitl_request_id": str(request_id),
                        "data_space_id": str(row.data_space_id),
                        "kind": KIND,
                        "risk": "low",
                        "title": f"Theo dõi {code}: chỉ số đổi định nghĩa (v{version})",
                        "context": {
                            "monitor_id": str(row.id),
                            "metric_id": str(metric_id),
                            "version_id": p.get("version_id"),
                            "version": version,
                            "subtitle": "Theo dõi đang tạm dừng. Chuyển sang phiên bản mới thì"
                            " cảnh báo tính theo định nghĩa mới; giữ tạm dừng thì không đánh giá"
                            " cho tới khi bạn bật lại.",
                        },
                        "options": [
                            {"id": SWITCH, "label": f"Chuyển sang phiên bản v{version}"},
                            {"id": KEEP, "label": "Giữ tạm dừng"},
                        ],
                        "source_service": SOURCE,
                        "source_ref": str(row.id),
                        "created_by": None,
                        "assignee_id": str(row.owner_id),
                        "assignee_group": None,
                        "assignee_capability": None,
                        "approval_steps": [],
                        "excluded_approver_ids": [],
                        "due_at": None,
                        "parent_run_label": None,
                    },
                )
            )
    if watching:
        logger.info(
            "worker-agent | %d monitors of %s paused for v%d", len(watching), metric_id, version
        )


async def decided(event: Event) -> None:
    """The owner's answer: switched, the monitor is active again; kept, it stays paused."""
    p = event.payload
    if p.get("option") != SWITCH or not p.get("source_ref"):
        return
    monitor_id = uuid.UUID(str(p["source_ref"]))
    async with scoped_session(ROLE, event.org_id) as session:
        row = await session.scalar(
            select(monitor.Monitor)
            .where(monitor.Monitor.id == monitor_id, monitor.Monitor.deleted_at.is_(None))
            .with_for_update()
        )
        # Only a monitor still paused for a new version: one its owner changed since is theirs.
        if (
            row is None
            or row.status != "paused"
            or "phiên bản mới" not in (row.paused_reason or "")
        ):
            return
        row.status, row.paused_reason = "active", None
        row.updated_at = datetime.datetime.now(datetime.UTC)


HANDLERS: dict[str, Handler] = {CERTIFIED: certified}

"""Background tasks handed to an agent in words (UC-08-05), the worker side of POST /v1/tasks.

* `task.created`: the requester is asked in the inbox to confirm what the agent will do (which
  agent, what, where the result goes). Confirmed, an agent_run starts as the requester
  (trigger_kind manual, trigger_ref `task:<id>`), the task is running and names its run, and the
  run's steps are its progress (SCR-21). Declined, the task is cancelled.
* The run reads its goal from the task's description, not from the agent's configuration. It
  runs as the requester, inside the agent's data scope (runs.py): every query is within both.
* The run ended (runs.Run.end calls `finished`): done or failed. The result goes into the task's
  session as a text tile when it named one, and the requester is told.
* AC-08-05-05: the requester removed from the Data Space (`data_space_member.removed`), or no
  longer allowed to ask there when the run checks at a step boundary: their tasks there are
  cancelled with their runs. Nothing runs on rights its requester lost.
"""

from __future__ import annotations

import datetime
import logging
import uuid
from typing import Any

from sqlalchemy import select, update

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import agent, notify
from libs.dataagent_db.models import workspace as ws
from libs.dataagent_db.outbox_relay import Event, Handler

logger = logging.getLogger(__name__)

ROLE = "svc_agent"
CREATED = "task.created"
MEMBER_REMOVED = "data_space_member.removed"
SOURCE = "task"
KIND = "clarification"
CONFIRM, DECLINE = "confirm", "decline"
PREFIX = "task:"
OPEN = ("pending_confirmation", "running")
RUN_LIVE = ("queued", "planning", "running", "waiting_human", "paused")


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def task_of(trigger_ref: str | None) -> uuid.UUID | None:
    if not trigger_ref or not trigger_ref.startswith(PREFIX):
        return None
    try:
        return uuid.UUID(trigger_ref[len(PREFIX) :])
    except ValueError:
        return None


async def goal_of(session: Any, run: agent.AgentRun) -> str | None:
    """The description of the task the run was started for; None for any other run."""
    task_id = task_of(run.trigger_ref)
    if task_id is None:
        return None
    description: str | None = await session.scalar(
        select(agent.BackgroundTask.description).where(agent.BackgroundTask.id == task_id)
    )
    return description


async def created(event: Event) -> None:
    task_id = uuid.UUID(str(event.payload.get("task_id") or event.aggregate_id))
    async with scoped_session(ROLE, event.org_id) as session:
        task = await session.get(agent.BackgroundTask, task_id)
        if task is None or task.status != "pending_confirmation":
            return
        owner = await session.get(agent.AgentDef, task.agent_id)
        if owner is None:
            return
        where = (
            "kết quả vào phiên làm việc đã chọn"
            if task.workspace_id
            else "kết quả gửi bạn khi xong"
        )
        request_id = uuid.uuid5(event.event_id, "task-confirm")
        session.add(
            agent.Outbox(
                id=uuid7(),
                org_id=event.org_id,
                aggregate_type="background_task",
                aggregate_id=task.id,
                event_type="hitl.requested",
                payload={
                    "hitl_request_id": str(request_id),
                    "data_space_id": str(owner.data_space_id),
                    "kind": KIND,
                    "risk": "low",
                    "title": f"Xác nhận giao việc cho {owner.name}",
                    "context": {
                        "task_id": str(task.id),
                        "agent_id": str(owner.id),
                        "subtitle": f"{owner.name} sẽ làm: {task.description[:300]}; {where}.",
                    },
                    "options": [
                        {"id": CONFIRM, "label": "Giao việc"},
                        {"id": DECLINE, "label": "Huỷ"},
                    ],
                    "source_service": SOURCE,
                    "source_ref": str(task.id),
                    "subject": {"kind": "agent", "id": str(owner.id)},
                    "created_by": str(task.requested_by),
                    "assignee_id": str(task.requested_by),
                    "assignee_group": None,
                    "assignee_capability": None,
                    "approval_steps": [],
                    "excluded_approver_ids": [],
                    "due_at": None,
                    "parent_run_label": None,
                },
            )
        )


async def decided(event: Event) -> None:
    """The requester's answer: confirmed, the run starts; declined, the task is cancelled."""
    p = event.payload
    task_id = uuid.UUID(str(p["source_ref"]))
    async with scoped_session(ROLE, event.org_id) as session:
        task = await session.get(agent.BackgroundTask, task_id, with_for_update=True)
        if task is None or task.status != "pending_confirmation":
            return
        if p.get("option") != CONFIRM:
            task.status, task.updated_at = "cancelled", _now()
            return
        owner = await session.get(agent.AgentDef, task.agent_id)
        if owner is None or owner.status != "running":
            task.status, task.updated_at = "failed", _now()
            return
        run = agent.AgentRun(
            id=uuid7(),
            org_id=event.org_id,
            agent_id=owner.id,
            config_version=owner.current_config_version,
            data_space_id=owner.data_space_id,
            trigger_kind="manual",
            trigger_ref=f"{PREFIX}{task.id}",
            initiated_by=task.requested_by,
            is_test=False,
            status="queued",
        )
        session.add(run)
        await session.flush()
        task.status, task.run_id, task.updated_at = "running", run.id, _now()
        session.add(
            agent.Outbox(
                id=uuid7(),
                org_id=event.org_id,
                aggregate_type="agent_run",
                aggregate_id=run.id,
                event_type="run.status_changed",
                payload={
                    "run_id": str(run.id),
                    "agent_id": str(owner.id),
                    "is_test": False,
                    "previous_status": None,
                    "status": "queued",
                },
            )
        )


async def finished(org_id: uuid.UUID, run_id: uuid.UUID) -> None:
    """The task's run ended: the task follows it, its result lands where it was asked to, and
    the requester is told."""
    async with scoped_session(ROLE, org_id) as session:
        run = await session.get(agent.AgentRun, run_id)
        task_id = task_of(run.trigger_ref) if run is not None else None
        if run is None or task_id is None:
            return
        task = await session.get(agent.BackgroundTask, task_id, with_for_update=True)
        if task is None or task.status != "running":
            return
        done = run.status == "succeeded"
        task.status, task.updated_at = ("done" if done else "failed"), _now()
        answer = next(
            (
                n.get("text")
                for n in reversed(run.narrative or [])
                if isinstance(n, dict) and n.get("text")
            ),
            None,
        )
        requester, workspace_id, space = task.requested_by, task.workspace_id, run.data_space_id
        description = task.description
    if done and workspace_id and answer:
        await _into_session(org_id, requester, workspace_id, description, str(answer))
    async with scoped_session("svc_notify", org_id, requester) as session:
        session.add(
            notify.Notification(
                id=uuid7(),
                org_id=org_id,
                user_id=requester,
                data_space_id=space,
                kind="task_done",
                title=(
                    f"Việc nền đã xong: {description[:80]}"
                    if done
                    else f"Việc nền không hoàn thành: {description[:80]}"
                ),
                body=(str(answer)[:1000] if answer else run.error),
                link=f"/agents/run/{run_id}",
                source_ref=task_id,
            )
        )


async def _into_session(
    org_id: uuid.UUID, requester: uuid.UUID, workspace_id: uuid.UUID, title: str, text: str
) -> None:
    async with scoped_session("svc_workspace", org_id, requester) as session:
        last = await session.scalar(
            select(ws.Tile.position)
            .where(ws.Tile.workspace_id == workspace_id, ws.Tile.deleted_at.is_(None))
            .order_by(ws.Tile.position.desc())
            .limit(1)
        )
        session.add(
            ws.Tile(
                id=uuid7(),
                org_id=org_id,
                workspace_id=workspace_id,
                position=(last or 0) + 1,
                kind="text",
                title=f"Kết quả việc nền: {title[:120]}",
                spec={"md": text},
                created_by=requester,
                updated_by=requester,
            )
        )


async def cancel_for(org_id: uuid.UUID, requester: uuid.UUID, space_id: uuid.UUID, why: str) -> int:
    """Cancels the requester's open tasks in the Data Space and their runs; how many."""
    async with scoped_session(ROLE, org_id) as session:
        tasks = (
            await session.scalars(
                select(agent.BackgroundTask)
                .join(agent.AgentDef, agent.AgentDef.id == agent.BackgroundTask.agent_id)
                .where(
                    agent.BackgroundTask.requested_by == requester,
                    agent.AgentDef.data_space_id == space_id,
                    agent.BackgroundTask.status.in_(OPEN),
                )
                .with_for_update(of=agent.BackgroundTask)
            )
        ).all()
        now = _now()
        for task in tasks:
            task.status, task.updated_at = "cancelled", now
            if task.run_id is None:
                continue
            # The executor re-reads its run at every step boundary and stops at a cancelled one.
            await session.execute(
                update(agent.AgentRun)
                .where(agent.AgentRun.id == task.run_id, agent.AgentRun.status.in_(RUN_LIVE))
                .values(
                    status="cancelled",
                    stop_reason="error",
                    error=why,
                    finished_at=now,
                )
            )
    if tasks:
        logger.info("worker-agent | %d tasks of %s cancelled: %s", len(tasks), requester, why)
    return len(tasks)


async def member_removed(event: Event) -> None:
    p = event.payload
    if p.get("principal_type") != "user":
        return
    await cancel_for(
        event.org_id,
        uuid.UUID(str(p["principal_id"])),
        uuid.UUID(str(p["data_space_id"])),
        "Người giao việc không còn thuộc Data Space.",
    )


AGENT_EVENTS = (CREATED,)
ORG_EVENTS = (MEMBER_REMOVED,)
HANDLERS: dict[str, Handler] = {CREATED: created, MEMBER_REMOVED: member_removed}

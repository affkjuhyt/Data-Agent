"""Opening HITL requests: the `hitl.requested` handler.

Any module asks a person to decide by adding `hitl.requested` to its own outbox, in the
transaction that needs the decision (the payload is built by services/api/modules/inbox/public.py;
the keys below are that contract). This worker holds svc_inbox (docs/ARCHITECTURE.md §1) and
writes the request and its approval steps under the id the module chose, so a redelivered event
finds the row and does nothing.
"""

from __future__ import annotations

import datetime
import logging
import uuid
from typing import Any

from sqlalchemy import select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import inbox
from libs.dataagent_db.outbox_relay import Event, Handler
from services.worker_agent import behavior_rules

logger = logging.getLogger(__name__)

ROLE = "svc_inbox"
EVENT_TYPE = "hitl.requested"


def _uuid(value: Any) -> uuid.UUID | None:
    return uuid.UUID(str(value)) if value else None


# AC-07-07-09: what a request of a kind is when its producer did not say otherwise. A
# clarification is low and due in 2 hours; a write to a filed period's data is high and due in
# one working day, whatever its producer said.
CLARIFICATION_DUE = datetime.timedelta(hours=2)
FILED_WRITE_KINDS = frozenset({"retro_change"})
WEEKEND = frozenset({6, 7})


def _filed_write(p: dict[str, Any]) -> bool:
    raw = p.get("context")
    context: dict[str, Any] = raw if isinstance(raw, dict) else {}
    return p["kind"] in FILED_WRITE_KINDS or (
        p["kind"] == "writeback" and bool(context.get("filed_period"))
    )


def one_working_day(now: datetime.datetime) -> datetime.datetime:
    """The same time on the next working day (Saturday and Sunday off)."""
    due = now + datetime.timedelta(days=1)
    while due.isoweekday() in WEEKEND:
        due += datetime.timedelta(days=1)
    return due


def defaults(p: dict[str, Any], now: datetime.datetime) -> tuple[str, datetime.datetime | None]:
    """The request's risk and due time, by its kind (AC-07-07-09)."""
    due = datetime.datetime.fromisoformat(p["due_at"]) if p.get("due_at") else None
    if _filed_write(p):
        return "high", due or one_working_day(now)
    if p["kind"] == "clarification":
        return p.get("risk") or "low", due or now + CLARIFICATION_DUE
    return p.get("risk") or "medium", due


async def _agent_owner(org_id: uuid.UUID, p: dict[str, Any]) -> uuid.UUID | None:
    """The owner of the agent a request comes from, when it comes from one."""
    from libs.dataagent_db.models import agent

    raw = p.get("context")
    context: dict[str, Any] = raw if isinstance(raw, dict) else {}
    agent_id = _uuid(context.get("agent_id"))
    if p.get("source_service") != "agent" or agent_id is None:
        return None
    async with scoped_session("svc_agent", org_id) as session:
        found: uuid.UUID | None = await session.scalar(
            select(agent.AgentDef.owner_user_id).where(agent.AgentDef.id == agent_id)
        )
    return found


async def open_request(event: Event) -> None:
    p = event.payload
    request_id = uuid.UUID(str(p["hitl_request_id"]))
    created_by = _uuid(p.get("created_by"))
    risk, due_at = defaults(p, datetime.datetime.now(datetime.UTC))
    excluded = [str(x) for x in p.get("excluded_approver_ids") or []]
    assignee_id = _uuid(p.get("assignee_id"))
    assignee_capability = p.get("assignee_capability")
    if risk == "high":
        # AC-07-07-08: a high-risk request an agent made is not its owner's to approve: the owner
        # is excluded, and a request assigned to them goes to whoever holds approve instead.
        owner = await _agent_owner(event.org_id, p)
        if owner is not None:
            if str(owner) not in excluded:
                excluded.append(str(owner))
            if assignee_id == owner:
                assignee_id, assignee_capability = None, assignee_capability or "approve"
    # UC-07-08: an active rule may answer the situation (auto_handle), unless a require_approval
    # rule matches it too; the rules that matched travel with the request either way.
    context: dict[str, Any] = dict(p.get("context") or {})
    seen = behavior_rules.situation(p["kind"], p["source_service"], context)
    verdict = behavior_rules.judge(
        await behavior_rules.active_rules(
            event.org_id, _uuid(p.get("data_space_id")), context.get("agent_id")
        ),
        seen,
    )
    shown = behavior_rules.rules_shown(verdict)
    if shown:
        context["rules"] = shown
    by_rule = (
        verdict.auto
        if behavior_rules.answerable({**p, "excluded_approver_ids": excluded}, risk)
        else None
    )
    answer = behavior_rules.option_of(by_rule, p.get("options") or []) if by_rule else None
    if by_rule is not None and answer is not None:
        context["answered_by_rule"] = {"id": str(by_rule.id), "description": by_rule.description}
    subject = p.get("subject") or {}
    async with scoped_session(ROLE, event.org_id, created_by) as session:
        if await session.scalar(
            select(inbox.HitlRequest.id).where(inbox.HitlRequest.id == request_id)
        ):
            return
        session.add(
            inbox.HitlRequest(
                id=request_id,
                org_id=event.org_id,
                data_space_id=_uuid(p.get("data_space_id")),
                kind=p["kind"],
                risk=risk,
                title=p["title"],
                # Who may not decide travels with the request; inbox's :resolve enforces it.
                context={**context, "excluded_approver_ids": excluded},
                options=p.get("options") or [],
                source_service=p["source_service"],
                source_ref=_uuid(p.get("source_ref")),
                subject_kind=subject.get("kind"),
                subject_id=_uuid(subject.get("id")),
                parent_run_label=p.get("parent_run_label"),
                assignee_id=assignee_id,
                assignee_group=p.get("assignee_group"),
                assignee_capability=assignee_capability,
                due_at=due_at,
                created_by=created_by,
                updated_by=created_by,
                **(
                    {
                        "status": "answered",
                        "response": {
                            "decision": "answer",
                            "option": answer,
                            "by_rule": str(by_rule.id),
                        },
                        "resolved_at": datetime.datetime.now(datetime.UTC),
                    }
                    if by_rule is not None and answer is not None
                    else {}
                ),
            )
        )
        await session.flush()
        for step, capability in enumerate(p.get("approval_steps") or [], start=1):
            session.add(
                inbox.HitlApprovalStep(
                    id=uuid7(),
                    org_id=event.org_id,
                    hitl_request_id=request_id,
                    step=step,
                    approver_role=capability,
                )
            )
        if by_rule is not None and answer is not None:
            # Answered by the rule: the module that asked acts on it as on a person's answer.
            session.add(
                inbox.Outbox(
                    id=uuid7(),
                    org_id=event.org_id,
                    aggregate_type="hitl_request",
                    aggregate_id=request_id,
                    event_type="hitl.resolved",
                    payload={
                        "hitl_request_id": str(request_id),
                        "data_space_id": p.get("data_space_id"),
                        "kind": p["kind"],
                        "status": "answered",
                        "decision": "answer",
                        "option": answer,
                        "remember_as_rule": False,
                        "source_service": p["source_service"],
                        "source_ref": p.get("source_ref"),
                        "resolved_by": None,
                        "by_rule": str(by_rule.id),
                    },
                )
            )
            logger.info(
                "worker-agent | hitl_request %s answered by rule %s", request_id, by_rule.id
            )
            return
        session.add(
            inbox.Outbox(
                id=uuid7(),
                org_id=event.org_id,
                aggregate_type="hitl_request",
                aggregate_id=request_id,
                event_type="hitl.opened",
                # What notify needs to tell the assignees; the request itself is read by id.
                payload={
                    "hitl_request_id": str(request_id),
                    "data_space_id": p.get("data_space_id"),
                    "kind": p["kind"],
                    "risk": risk,
                    "source_service": p["source_service"],
                },
            )
        )
    logger.info("worker-agent | opened hitl_request %s (%s)", request_id, p["kind"])


HANDLERS: dict[str, Handler] = {EVENT_TYPE: open_request}

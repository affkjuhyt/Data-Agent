"""Behaviour rules at work (UC-07-08): a person's decision remembered as a rule, the rule handling
the same situation without asking, and the rule's limits.

- A request about to open in the inbox is a situation (situation()). An active auto_handle rule
  matching it answers it with the rule's option, so no one is asked. A require_approval rule
  matching it wins over any auto_handle one (BR-65): it is asked, and both rules travel with the
  request so the screen shows them (AC-07-08-03).
- A decision taken with "Ghi nhớ thành quy tắc" (remember_as_rule) drafts an auto_handle rule
  of origin hitl from that situation and its option. Its 30-day backtest counts how many requests
  it would have answered, how many a require_approval rule would still have asked, and the agents
  they came from. The Data Space's steward is told to review it; only they activate it
  (AC-07-08-01).
- A rule from a decision lives 90 days (review_at): its owner is reminded 7 days before, and on
  the day it expires (AC-07-08-04).
- A person correcting what a rule answered (resolving its request again, another option) counts
  against the rule; the second correction disables it, and the next such situation asks a
  person again (AC-07-08-05).

A condition is equality on the situation's keys; `max_<key>` bounds a number from above. A key
the situation does not have, or a condition naming nothing, never matches: a rule applies only
when it is understood.
"""

from __future__ import annotations

import datetime
import decimal
import logging
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import or_, select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import governance, inbox, notify, org

logger = logging.getLogger(__name__)

ROLE = "svc_governance"
READ_ROLE = "svc_agent"
LIFETIME = datetime.timedelta(days=90)
REMIND_BEFORE = datetime.timedelta(days=7)
BACKTEST_DAYS = 30
DISABLE_AFTER = 2
# What a situation is read from: the request's own kind and origin, and these context keys.
CONTEXT_KEYS = ("checkpoint", "data_kind", "attribute", "subject_key", "agent_id", "tool")
REMEMBERED_KEYS = ("kind", "source_service", "checkpoint", "data_kind", "attribute", "tool")
REMIND = uuid.UUID("9a2e47c1-5b3d-4c8a-a1f0-7e6d5c4b3a29")


def situation(kind: str, source_service: str, context: Mapping[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": kind, "source_service": source_service}
    for key in (*CONTEXT_KEYS, "delta_pct"):
        if isinstance(context, Mapping) and context.get(key) is not None:
            out[key] = context[key]
    return out


def matches(condition: Any, seen: Mapping[str, Any]) -> bool:
    if not isinstance(condition, Mapping) or not condition:
        return False
    for key, wanted in condition.items():
        if key.startswith("max_"):
            have = seen.get(key.removeprefix("max_"))
            try:
                if have is None or decimal.Decimal(str(have)) > decimal.Decimal(str(wanted)):
                    return False
            except decimal.InvalidOperation:
                return False
        elif seen.get(key) != wanted:
            return False
    return True


@dataclass
class Verdict:
    """What the active rules say of a situation."""

    auto: governance.BehaviorPolicy | None = None
    ask: list[governance.BehaviorPolicy] = field(default_factory=list)
    overridden: list[governance.BehaviorPolicy] = field(default_factory=list)


def judge(rules: Sequence[governance.BehaviorPolicy], seen: Mapping[str, Any]) -> Verdict:
    requires = [r for r in rules if r.kind == "require_approval" and matches(r.condition, seen)]
    autos = [r for r in rules if r.kind == "auto_handle" and matches(r.condition, seen)]
    if requires:
        return Verdict(None, requires, autos)
    return Verdict(autos[0] if autos else None)


async def active_rules(
    org_id: uuid.UUID, space: uuid.UUID | None, agent_id: Any
) -> list[governance.BehaviorPolicy]:
    p = governance.BehaviorPolicy
    scopes = [p.scope == "org"]
    if space is not None:
        scopes.append((p.scope == "data_space") & (p.data_space_id == space))
    if agent_id:
        scopes.append((p.scope == "agent") & (p.subject_id == uuid.UUID(str(agent_id))))
    async with scoped_session(READ_ROLE, org_id) as session:
        rows = (
            await session.scalars(
                select(p)
                .where(
                    p.org_id == org_id,
                    p.status == "active",
                    p.kind.in_(("auto_handle", "require_approval")),
                    or_(*scopes),
                )
                .order_by(p.created_at)
            )
        ).all()
        session.expunge_all()
    return list(rows)


# What a rule may answer in a person's place: a choice between readings or sources, never an
# approval. A request that is high risk, goes through approval steps or names people who may not
# decide it is always asked, whatever rule matches (security review of d33183c0): an auto_handle
# rule is not a way past four eyes.
ANSWERABLE_KINDS = frozenset({"conflict", "clarification", "entity_match"})


def answerable(p: Mapping[str, Any], risk: str) -> bool:
    return (
        p.get("kind") in ANSWERABLE_KINDS
        and risk != "high"
        and not p.get("approval_steps")
        and not p.get("excluded_approver_ids")
    )


def option_of(rule: governance.BehaviorPolicy, options: Sequence[Any]) -> str | None:
    """The option the rule answers with, when the request offers it."""
    wanted = str((rule.action or {}).get("option") or "")
    offered = {
        str(o.get("id") or o.get("key") or o.get("code")) if isinstance(o, Mapping) else str(o)
        for o in options or []
    }
    return wanted if wanted and wanted in offered else None


def rules_shown(verdict: Verdict) -> dict[str, Any] | None:
    """What the request's screen says of the rules that matched (AC-07-08-03)."""
    if not verdict.ask:
        return None
    return {
        "applied": [
            {"id": str(r.id), "kind": r.kind, "description": r.description} for r in verdict.ask
        ],
        "overridden": [
            {"id": str(r.id), "kind": r.kind, "description": r.description}
            for r in verdict.overridden
        ],
    }


async def _tell(
    org_id: uuid.UUID,
    user: uuid.UUID,
    space: uuid.UUID | None,
    ref: uuid.UUID,
    title: str,
    body: str,
) -> bool:
    async with scoped_session("svc_notify", org_id, user) as session:
        told = await session.scalar(
            select(notify.Notification.id).where(
                notify.Notification.source_ref == ref, notify.Notification.user_id == user
            )
        )
        if told is not None:
            return False
        session.add(
            notify.Notification(
                id=uuid7(),
                org_id=org_id,
                user_id=user,
                data_space_id=space,
                kind="system",
                title=title,
                body=body,
                source_ref=ref,
                link="/admin/access/policies",
            )
        )
    return True


async def _steward(org_id: uuid.UUID, space: uuid.UUID | None) -> uuid.UUID | None:
    if space is None:
        return None
    async with scoped_session("svc_context", org_id) as session:
        found: uuid.UUID | None = await session.scalar(
            select(org.DataSpace.steward_id).where(org.DataSpace.id == space)
        )
    return found


async def remember(org_id: uuid.UUID, payload: Mapping[str, Any]) -> uuid.UUID | None:
    """AC-07-08-01: the decision of a request answered with remember_as_rule, drafted as a rule
    from its situation and option, backtested on 30 days, and put to the steward."""
    request_id = uuid.UUID(str(payload["hitl_request_id"]))
    option = payload.get("option")
    resolver = uuid.UUID(str(payload["resolved_by"])) if payload.get("resolved_by") else None
    if not option or resolver is None:
        return None
    async with scoped_session("svc_inbox", org_id) as session:
        request = await session.get(inbox.HitlRequest, request_id)
        if request is None or request.kind not in ANSWERABLE_KINDS:
            # Only a kind a rule may answer is remembered as one.
            return None
        seen = situation(request.kind, request.source_service, request.context)
        space, title, options = request.data_space_id, request.title, list(request.options or [])
    condition = {k: seen[k] for k in REMEMBERED_KEYS if k in seen}
    label = next(
        (
            str(o.get("label") or option)
            for o in options
            if isinstance(o, Mapping) and str(o.get("id") or o.get("key")) == str(option)
        ),
        str(option),
    )
    now = datetime.datetime.now(datetime.UTC)
    rule_id = uuid7()
    async with scoped_session(ROLE, org_id, resolver) as session:
        if await session.scalar(
            select(governance.BehaviorPolicy.id).where(
                governance.BehaviorPolicy.origin == "hitl",
                governance.BehaviorPolicy.origin_ref == request_id,
            )
        ):
            return None
        session.add(
            governance.BehaviorPolicy(
                id=rule_id,
                org_id=org_id,
                scope="data_space" if space is not None else "org",
                data_space_id=space,
                kind="auto_handle",
                description=f"Tự xử lý “{title}”: chọn {label}",
                condition=condition,
                action={"option": str(option)},
                origin="hitl",
                origin_ref=request_id,
                status="draft",
                review_at=(now + LIFETIME).date(),
                created_by=resolver,
                updated_by=resolver,
            )
        )
        await session.flush()
        result = await backtest(session, org_id, rule_id, space, condition, now)
    steward = await _steward(org_id, space)
    if steward is not None:
        await _tell(
            org_id,
            steward,
            space,
            rule_id,
            f"Quy tắc mới chờ bạn duyệt: tự xử lý “{title}”",
            f"Chạy thử 30 ngày: {result['auto_handled']} lần tự xử lý, {result['blocked']} lần"
            f" vẫn hỏi người, {len(result['agents'])} agent bị ảnh hưởng.",
        )
    return rule_id


async def backtest(
    session: Any,
    org_id: uuid.UUID,
    rule_id: uuid.UUID,
    space: uuid.UUID | None,
    condition: Mapping[str, Any],
    now: datetime.datetime,
) -> dict[str, Any]:
    """The rule over the requests of the last 30 days: how many it would have answered, how many
    a require_approval rule would still have asked, and the agents they came from."""
    since = now - datetime.timedelta(days=BACKTEST_DAYS)
    async with scoped_session("svc_inbox", org_id) as reader:
        past = (
            await reader.execute(
                select(
                    inbox.HitlRequest.kind,
                    inbox.HitlRequest.source_service,
                    inbox.HitlRequest.context,
                ).where(
                    inbox.HitlRequest.org_id == org_id,
                    inbox.HitlRequest.created_at >= since,
                    inbox.HitlRequest.data_space_id == space
                    if space is not None
                    else inbox.HitlRequest.data_space_id.is_(None),
                )
            )
        ).all()
    requires = [r for r in await active_rules(org_id, space, None) if r.kind == "require_approval"]
    matched = auto = blocked = 0
    agents: set[str] = set()
    for kind, source_service, context in past:
        seen = situation(kind, source_service, context)
        if not matches(condition, seen):
            continue
        matched += 1
        if seen.get("agent_id"):
            agents.add(str(seen["agent_id"]))
        if any(matches(r.condition, seen) for r in requires):
            blocked += 1
        else:
            auto += 1
    session.add(
        governance.PolicyBacktest(
            id=uuid7(),
            org_id=org_id,
            policy_kind="behavior",
            policy_id=rule_id,
            window_from=since,
            window_to=now,
            matched_count=matched,
            auto_handled_count=auto,
            blocked_count=blocked,
            affected_agent_ids=[uuid.UUID(a) for a in sorted(agents)],
        )
    )
    return {"matched": matched, "auto_handled": auto, "blocked": blocked, "agents": sorted(agents)}


async def corrected(org_id: uuid.UUID, rule_id: uuid.UUID) -> str:
    """AC-07-08-05: a person corrected what the rule answered; the second time it is disabled."""
    async with scoped_session(ROLE, org_id) as session:
        rule = await session.get(governance.BehaviorPolicy, rule_id, with_for_update=True)
        if rule is None:
            return "gone"
        rule.override_count = int(rule.override_count or 0) + 1
        rule.updated_at = datetime.datetime.now(datetime.UTC)
        if rule.override_count >= DISABLE_AFTER and rule.status == "active":
            rule.status = "disabled"
            logger.info(
                "behaviour rule %s disabled after %d corrections", rule_id, rule.override_count
            )
        return str(rule.status)


async def expire(org_id: uuid.UUID, now: datetime.datetime) -> dict[str, int]:
    """AC-07-08-04: rules from decisions reminded 7 days before review_at, expired on it."""
    today = now.date()
    p = governance.BehaviorPolicy
    async with scoped_session(ROLE, org_id) as session:
        rows = (
            await session.scalars(
                select(p)
                .where(
                    p.org_id == org_id,
                    p.origin == "hitl",
                    p.status == "active",
                    p.review_at <= today + REMIND_BEFORE,
                )
                .with_for_update()
            )
        ).all()
        due = []
        expired = 0
        for row in rows:
            assert row.review_at is not None  # the query asked for one
            if today >= row.review_at:
                row.status, row.updated_at = "expired", now
                expired += 1
            else:
                due.append(
                    (row.id, row.description, row.data_space_id, row.review_at, row.created_by)
                )
    reminded = 0
    for rule_id, description, space, review_at, creator in due:
        owner = await _steward(org_id, space) or creator
        if owner is not None and await _tell(
            org_id,
            owner,
            space,
            uuid.uuid5(REMIND, str(rule_id)),
            f"Quy tắc “{description}” hết hiệu lực ngày {review_at:%d/%m/%Y}",
            "Quy tắc từ một quyết định chỉ sống 90 ngày; xem lại và tạo lại nếu vẫn cần.",
        ):
            reminded += 1
    return {"rules_reminded": reminded, "rules_expired": expired}

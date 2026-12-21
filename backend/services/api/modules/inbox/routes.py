"""API-04 "Hộp duyệt": HITL requests and proposal decisions (UC-07-03, UC-07-07, UC-07-08).

A request goes to a person, a user group, or a capability (assignee_capability, decided
12/10/2026): whoever holds it in the request's Data Space, or at the organisation level when the
request belongs to no space (an audit export, an emergency grant). The caller's inbox shows the
requests of the space they named plus the org-wide ones. Each step of an approval chain names the
capability its approver must hold, and no one decides two steps (BR-132).

Every status change writes its event to inbox.outbox in the same transaction (D1 rule 8);
the agent runtime, channel gateway and the service that owns a proposal's object act on
hitl.resolved and proposal.decided. A forecast model is published in that same transaction,
by the approve and reject rules of POST /v1/forecast-model-versions/{id}:approve
(libs.forecast_release): a refused publish rolls the decision back. The worker applies the
same event afterwards, and that second call changes nothing. The gate admits approve or
steward; only approve decides every kind, and steward only the forecast_model proposal
assigned to them (the metric owner, UC-15-04).
"""

from __future__ import annotations

import datetime
import uuid
from collections.abc import Collection
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request
from sqlalchemy import Select, and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from libs import forecast_release as release
from libs.contracts.hitl_subject import SubjectKind
from libs.dataagent_db import uuid7
from libs.dataagent_db.models import eval as evaluation
from libs.dataagent_db.models import inbox, org
from services.api.catalogue import endpoint
from services.api.kernel.approval import two_people
from services.api.kernel.auth import CurrentDataSpace, CurrentPrincipal, Principal
from services.api.kernel.db import transaction
from services.api.kernel.pagination import (
    Order,
    Page,
    PageRequest,
    keyset,
    next_page,
    order_by,
    page_request,
)
from services.api.kernel.problems import Problem
from services.api.modules.audit import record_self_approval
from services.api.modules.context import data_product_awaiting
from services.api.modules.inbox.describe import describe
from services.api.modules.inbox.schemas import (
    ApprovalStepView,
    ChangedResult,
    EvalRunSummary,
    HitlDetail,
    HitlResolve,
    HitlView,
    ProposalDecision,
    ProposalDetail,
    ProposalReviewView,
    ProposalView,
)

router = APIRouter()
ROLE = "svc_inbox"

# hitl_request states that still wait for a person; "reassigned" waits for the new assignee.
PENDING = ("open", "reassigned")
# A proposal's approve_proposal request once the proposal is decided for good: it leaves the inbox.
REQUEST_STATUS = {"accepted": "approved", "rejected": "rejected", "open": "changes_requested"}
HITL_STATUS = {
    "answer": "answered",
    "approve": "approved",
    "reject": "rejected",
    "request_changes": "changes_requested",
    "reassign": "reassigned",
}
DECIDABLE_PROPOSAL = ("open", "pending_review")
ACCEPT = ("accept", "accept_with_edit")
PROPOSAL_STATUS = {
    "accept": "accepted",
    "accept_with_edit": "accepted",
    "reject": "rejected",
    # Back to the proposer, who revises and resubmits.
    "request_changes": "open",
}


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _event(
    principal: Principal,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    event_type: str,
    **payload: Any,
) -> inbox.Outbox:
    return inbox.Outbox(
        id=uuid7(),
        org_id=principal.org_id,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        event_type=event_type,
        payload={k: str(v) if isinstance(v, uuid.UUID) else v for k, v in payload.items()},
    )


def _my_groups(principal: Principal) -> Select[tuple[str]]:
    return (
        select(org.UserGroup.name)
        .join(org.UserGroupMember, org.UserGroupMember.group_id == org.UserGroup.id)
        .where(org.UserGroupMember.user_id == principal.user_id)
    )


async def org_capabilities(request: Request, principal: CurrentPrincipal) -> frozenset[str]:
    """The caller's capabilities at the organisation level, without the space roles that the
    X-Data-Space header adds: an org-wide request is decided on these alone."""
    identity = await request.app.state.identity_resolver.resolve(
        org_id=principal.org_id, external_id=principal.external_id, data_space=None
    )
    return frozenset(identity.capabilities) if identity is not None else frozenset()


OrgCapabilities = Annotated[frozenset[str], Depends(org_capabilities)]


def _in_scope(data_space: uuid.UUID) -> Any:
    """Requests of the named space, and the org-wide ones."""
    return or_(
        inbox.HitlRequest.data_space_id == data_space, inbox.HitlRequest.data_space_id.is_(None)
    )


def _assigned_to(principal: Principal, org_caps: frozenset[str]) -> Any:
    """The caller is the assignee, belongs to the assigned group, or holds the assigned capability
    where the request lives (its space, or the organisation for an org-wide one)."""
    hitl = inbox.HitlRequest
    return or_(
        hitl.assignee_id == principal.user_id,
        and_(hitl.assignee_id.is_(None), hitl.assignee_group.in_(_my_groups(principal))),
        and_(
            hitl.assignee_id.is_(None),
            hitl.assignee_group.is_(None),
            or_(
                and_(
                    hitl.data_space_id.is_not(None),
                    hitl.assignee_capability.in_(sorted(principal.capabilities)),
                ),
                and_(
                    hitl.data_space_id.is_(None),
                    hitl.assignee_capability.in_(sorted(org_caps)),
                ),
            ),
        ),
    )


def _capabilities_for(
    row: inbox.HitlRequest, principal: Principal, org_caps: frozenset[str]
) -> frozenset[str]:
    return principal.capabilities if row.data_space_id is not None else org_caps


def _holds(
    row: inbox.HitlRequest, principal: Principal, org_caps: frozenset[str], groups: Collection[str]
) -> bool:
    """`_assigned_to` for one loaded row, given the caller's group names."""
    if row.assignee_id is not None:
        return row.assignee_id == principal.user_id
    if row.assignee_group is not None:
        return row.assignee_group in groups
    return row.assignee_capability in _capabilities_for(row, principal, org_caps)


def _excluded(row: inbox.HitlRequest, principal: Principal) -> bool:
    return str(principal.user_id) in ((row.context or {}).get("excluded_approver_ids") or [])


async def _group_names(session: AsyncSession, principal: Principal) -> set[str]:
    return set((await session.scalars(_my_groups(principal))).all())


def _by_rule(row: inbox.HitlRequest) -> Any:
    return (row.response or {}).get("by_rule") if row.status == "answered" else None


def _hitl_gate(
    row: inbox.HitlRequest,
    steps: list[inbox.HitlApprovalStep],
    principal: Principal,
    org_caps: frozenset[str],
    groups: Collection[str],
    self_steps: list[str],
) -> None:
    """Raises the Problem :resolve answers whatever the body; the listing's can_decide is this."""
    # AC-07-08-05: what a behaviour rule answered a person may correct, with another option.
    if row.status not in PENDING and not _by_rule(row):
        raise Problem(409, "invalid_state", f"The request is already {row.status}.")
    if row.kind == "approve_proposal":
        # Resolving it here would close it with the proposal still undecided, hidden from
        # every reviewer: the proposal's own decision closes it.
        raise Problem(
            409,
            "invalid_state",
            f"Decide the proposal instead: POST /v1/proposals/{row.source_ref}:decide.",
        )
    current = next((s for s in steps if s.decision is None), None)
    # In a chain the step's named approver may decide even when the request names another assignee.
    step_approver = current is not None and current.approver_id == principal.user_id
    if not step_approver and not _holds(row, principal, org_caps, groups):
        raise Problem(403, "forbidden", "Only the assignee can resolve this request.")
    if _excluded(row, principal):
        # Named by the module that asked (the filer, the closer of the period). Not even a
        # reassign: they would pick who approves their own request. The org's switch lifts it.
        if not principal.self_approval:
            raise Problem(403, "forbidden", "You may not decide this request.")
        self_steps.append("hitl.excluded_approver")


@router.get(
    "/v1/inbox",
    response_model=Page[HitlView],
    **endpoint("GET", "/v1/inbox", operation_id="listInbox"),
)
async def list_inbox(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    org_caps: OrgCapabilities,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(
            order_by(
                "created_at", "updated_at", "title", "kind", "status", default="created_at desc"
            )
        ),
    ],
    kind: str | None = None,
    risk: str | None = None,
    status: Annotated[
        str | None, Query(description="A status, 'any', or (default) those still waiting")
    ] = None,
    assignee: Annotated[
        str | None,
        Query(
            description="'me' (default without a subject or source_ref: assigned to the caller or a"
            " group of theirs) or a user id"
        ),
    ] = None,
    subject_kind: Annotated[
        SubjectKind | None, Query(description="With subject_id: the requests on that object")
    ] = None,
    subject_id: uuid.UUID | None = None,
    source_ref: uuid.UUID | None = None,
) -> Page[HitlView]:
    if (subject_kind is None) != (subject_id is None):
        raise Problem(422, "validation_failed", "subject_kind and subject_id are given together.")
    hitl = inbox.HitlRequest
    query = select(hitl).where(hitl.org_id == principal.org_id, _in_scope(data_space))
    if status is None:
        query = query.where(hitl.status.in_(PENDING))
    elif status != "any":
        query = query.where(hitl.status == status)
    if subject_kind is not None:
        # An object's page lists what waits on it in its space, whoever decides it.
        query = query.where(
            hitl.subject_kind == subject_kind,
            hitl.subject_id == subject_id,
            hitl.data_space_id.is_not(None),
        )
    if source_ref is not None:
        query = query.where(hitl.source_ref == source_ref)
    if kind:
        query = query.where(hitl.kind == kind)
    if risk:
        query = query.where(hitl.risk == risk)
    # An org-wide request (an audit export with its filters, an emergency grant) is shown only to
    # those it concerns, whatever `assignee` asks for; a space's requests follow the space.
    query = query.where(
        or_(
            hitl.data_space_id.is_not(None),
            _assigned_to(principal, org_caps),
            hitl.created_by == principal.user_id,
        )
    )
    if assignee is None and subject_kind is None and source_ref is None:
        assignee = "me"
    # Without one, an object's page or a link lists every request on it the rule above shows.
    if assignee == "me":
        query = query.where(_assigned_to(principal, org_caps))
    elif assignee is not None:
        try:
            query = query.where(hitl.assignee_id == uuid.UUID(assignee))
        except ValueError as exc:
            raise Problem(422, "validation_failed", "assignee is 'me' or a user id.") from exc
    query = keyset(
        query,
        columns={
            "created_at": hitl.created_at,
            "updated_at": hitl.updated_at,
            "title": hitl.title,
            "kind": hitl.kind,
            "status": hitl.status,
        },
        tiebreak=hitl.id,
        order=order,
        page=page,
    )
    async with transaction(ROLE, principal) as session:
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
        decidable = await _decidable(session, rows, principal, org_caps, data_space)
    return Page(
        items=[
            HitlView.model_validate(row, from_attributes=True).model_copy(
                update={"can_decide": row.id in decidable}
            )
            for row in rows
        ],
        next_page_token=token,
    )


async def _hitl(
    session: AsyncSession,
    request_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    org_caps: frozenset[str],
    *,
    lock: bool = False,
) -> inbox.HitlRequest:
    query = select(inbox.HitlRequest).where(
        inbox.HitlRequest.id == request_id,
        inbox.HitlRequest.org_id == principal.org_id,
        _in_scope(data_space),
    )
    if lock:
        # E2 of UC-07-07: two answers at once, only the first is recorded.
        query = query.with_for_update()
    row = await session.scalar(query)
    if row is None or not await _may_see(session, row, principal, org_caps):
        # The same answer for one that exists but is not the caller's to see.
        raise Problem(404, "not_found", "HITL request not found.")
    return row


async def _may_see(
    session: AsyncSession,
    row: inbox.HitlRequest,
    principal: Principal,
    org_caps: frozenset[str],
) -> bool:
    """A space's request is visible to the space; an org-wide one only to whom it concerns: its
    requester, its assignee, and whoever holds or held a step of its chain."""
    if row.data_space_id is not None or row.created_by == principal.user_id:
        return True
    if await _is_assignee(session, row, principal, org_caps):
        return True
    return any(
        s.approver_id == principal.user_id
        or (s.approver_id is None and s.approver_role in org_caps)
        for s in await _steps(session, row.id)
    )


async def _steps(session: AsyncSession, request_id: uuid.UUID) -> list[inbox.HitlApprovalStep]:
    return list(
        (
            await session.scalars(
                select(inbox.HitlApprovalStep)
                .where(inbox.HitlApprovalStep.hitl_request_id == request_id)
                .order_by(inbox.HitlApprovalStep.step)
            )
        ).all()
    )


def _detail(
    row: inbox.HitlRequest, steps: list[inbox.HitlApprovalStep], *, can_decide: bool = False
) -> HitlDetail:
    return HitlDetail(
        **HitlView.model_validate(row, from_attributes=True).model_dump(exclude={"can_decide"}),
        can_decide=can_decide,
        approval_steps=[ApprovalStepView.model_validate(s, from_attributes=True) for s in steps],
    )


@router.get(
    "/v1/hitl-requests/{id}",
    response_model=HitlDetail,
    **endpoint("GET", "/v1/hitl-requests/{id}", operation_id="getHitlRequest"),
)
async def get_hitl(
    request_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    org_caps: OrgCapabilities,
) -> HitlDetail:
    async with transaction(ROLE, principal) as session:
        row = await _hitl(session, request_id, principal, data_space, org_caps)
        steps = await _steps(session, row.id)
        decidable = await _decidable(session, [row], principal, org_caps, data_space)
    return _detail(row, steps, can_decide=row.id in decidable)


async def _is_assignee(
    session: AsyncSession,
    row: inbox.HitlRequest,
    principal: Principal,
    org_caps: frozenset[str],
) -> bool:
    by_group = row.assignee_id is None and row.assignee_group is not None
    groups = await _group_names(session, principal) if by_group else ()
    return _holds(row, principal, org_caps, groups)


def _check_option(row: inbox.HitlRequest, option: str | None) -> None:
    """The chosen option must be one the request offered (options: strings or {id|key|code})."""
    if option is None or not row.options:
        return
    offered: set[str] = set()
    for item in row.options:
        if isinstance(item, dict):
            offered.update(str(item[k]) for k in ("id", "key", "code") if k in item)
        else:
            offered.add(str(item))
    if option not in offered:
        raise Problem(422, "validation_failed", "option is not one of the request's options.")


async def _decide_step(
    session: AsyncSession,
    row: inbox.HitlRequest,
    steps: list[inbox.HitlApprovalStep],
    body: HitlResolve,
    principal: Principal,
    org_caps: frozenset[str],
    self_steps: list[str],
) -> bool:
    """Records the caller's decision on the current step of a chain; True when the chain is done.
    A step the caller decides after deciding an earlier one, allowed by the org's switch, is
    added to `self_steps` for the caller to log (whatever the decision)."""
    if body.decision not in ("approve", "reject"):
        raise Problem(
            422, "validation_failed", "A step of an approval chain is approved or rejected."
        )
    current = next(s for s in steps if s.decision is None)
    if current.approver_id is not None and current.approver_id != principal.user_id:
        raise Problem(403, "forbidden", "This approval step is assigned to someone else.")
    again = any(s.approver_id == principal.user_id for s in steps if s.decision is not None)
    if again and not principal.self_approval:
        # BR-132 / BR-62: each step of a chain is a different person, unless the org allows it.
        raise Problem(
            422,
            "business_rule_violated",
            "Each approval step must be decided by a different person (BR-132).",
        )
    if current.approver_id is None and current.approver_role not in _capabilities_for(
        row, principal, org_caps
    ):
        raise Problem(
            403, "forbidden", f"This step is decided by someone holding {current.approver_role}."
        )
    if again:
        # Logged once every check has passed, so a refused step leaves no row.
        self_steps.append("hitl.chain_step")
    current.approver_id = principal.user_id
    current.decision = body.decision
    current.note = body.note
    current.decided_at = _now()
    remaining = [s for s in steps if s.decision is None]
    if body.decision == "approve" and remaining:
        # The next step opens now (UC-07-07 5a); its approver, when named, becomes the assignee.
        if remaining[0].approver_id is not None:
            row.assignee_id = remaining[0].approver_id
        elif row.assignee_capability is not None:
            # A chain routed by capability moves to the next step's holders.
            row.assignee_capability = remaining[0].approver_role
        session.add(
            _event(
                principal,
                "hitl_request",
                row.id,
                "hitl.step_decided",
                hitl_request_id=row.id,
                data_space_id=row.data_space_id,
                step=current.step,
                decision=body.decision,
                next_step=remaining[0].step,
                next_approver_id=remaining[0].approver_id,
            )
        )
        return False
    return True


async def _record_self_steps(principal: Principal, request_id: uuid.UUID, steps: list[str]) -> None:
    for step in steps:
        await record_self_approval(
            principal, step=step, object_kind="hitl_request", object_id=request_id
        )


@router.post(
    "/v1/hitl-requests/{id}:resolve",
    response_model=HitlDetail,
    **endpoint("POST", "/v1/hitl-requests/{id}:resolve", operation_id="resolveHitlRequest"),
)
async def resolve_hitl(
    body: HitlResolve,
    request_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    org_caps: OrgCapabilities,
) -> HitlDetail:
    note = (body.note or "").strip() or None
    async with transaction(ROLE, principal) as session:
        row = await _hitl(session, request_id, principal, data_space, org_caps, lock=True)
        steps = await _steps(session, row.id)
        by_group = row.assignee_id is None and row.assignee_group is not None
        groups = await _group_names(session, principal) if by_group else ()
        self_steps: list[str] = []
        _hitl_gate(row, steps, principal, org_caps, groups, self_steps)
        # The correction of a rule's answer counts against the rule (worker behavior_rules.corrected).
        by_rule = _by_rule(row)
        if by_rule and (
            body.decision != "answer"
            or body.option is None
            or body.option == (row.response or {}).get("option")
        ):
            raise Problem(
                409,
                "invalid_state",
                "A rule answered this request: correct it by answering another option.",
            )
        chained = any(s.decision is None for s in steps)
        if body.decision == "approve" and two_people(
            principal,
            row.created_by,
            # BR-62: whoever raised the change does not approve it, unless the org allows it.
            message="The requester cannot approve their own request.",
        ):
            self_steps.append("hitl.approve")
        _check_option(row, body.option)
        now = _now()
        row.updated_by = principal.user_id
        row.updated_at = now
        if body.decision == "reassign":
            target = await session.scalar(
                select(org.AppUser.id).where(
                    org.AppUser.id == body.reassign_to,
                    org.AppUser.org_id == principal.org_id,
                    org.AppUser.status == "active",
                )
            )
            if target is None:
                raise Problem(422, "validation_failed", "reassign_to is not an active user.")
            row.status, row.assignee_id = "reassigned", target
            row.response = {"note": note} if note else row.response
            session.add(
                _event(
                    principal,
                    "hitl_request",
                    row.id,
                    "hitl.reassigned",
                    hitl_request_id=row.id,
                    data_space_id=row.data_space_id,
                    status=row.status,
                    assignee_id=target,
                )
            )
            await session.flush()
            await _record_self_steps(principal, row.id, self_steps)
            return _detail(row, steps)
        if chained and not await _decide_step(
            session, row, steps, body, principal, org_caps, self_steps
        ):
            await session.flush()
            await _record_self_steps(principal, row.id, self_steps)
            return _detail(row, steps)
        row.status = HITL_STATUS[body.decision]
        row.response = {
            "decision": body.decision,
            "option": body.option,
            "note": note,
            **({"corrects_rule": by_rule} if by_rule else {}),
        }
        row.remember_as_rule = body.remember_as_rule
        row.resolved_by, row.resolved_at = principal.user_id, now
        # The agent runtime resumes the run; with remember_as_rule the governance service drafts
        # the HITL-origin policy (UC-07-08) from this request.
        session.add(
            _event(
                principal,
                "hitl_request",
                row.id,
                "hitl.resolved",
                hitl_request_id=row.id,
                data_space_id=row.data_space_id,
                kind=row.kind,
                status=row.status,
                decision=body.decision,
                option=body.option,
                remember_as_rule=body.remember_as_rule,
                source_service=row.source_service,
                source_ref=row.source_ref,
                resolved_by=principal.user_id,
                **({"corrects_rule": by_rule} if by_rule else {}),
            )
        )
        await session.flush()
        await _record_self_steps(principal, row.id, self_steps)
        return _detail(row, steps)


async def _proposal(
    session: AsyncSession,
    proposal_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    lock: bool = False,
) -> inbox.Proposal:
    query = select(inbox.Proposal).where(
        inbox.Proposal.id == proposal_id,
        inbox.Proposal.org_id == principal.org_id,
        inbox.Proposal.data_space_id == data_space,
    )
    if lock:
        query = query.with_for_update()
    row = await session.scalar(query)
    if row is None:
        raise Problem(404, "not_found", "Proposal not found.")
    return row


async def _proposal_detail(
    session: AsyncSession, row: inbox.Proposal, principal: Principal
) -> ProposalDetail:
    run = changed = None
    if row.eval_run_id is not None:
        run = await session.scalar(
            select(evaluation.EvalRun).where(evaluation.EvalRun.id == row.eval_run_id)
        )
        changed = (
            await session.scalars(
                select(evaluation.EvalResult).where(
                    evaluation.EvalResult.eval_run_id == row.eval_run_id,
                    evaluation.EvalResult.changed_from_baseline.is_(True),
                )
            )
        ).all()
    reviews = (
        await session.scalars(
            select(inbox.ProposalReview)
            .where(inbox.ProposalReview.proposal_id == row.id)
            .order_by(inbox.ProposalReview.step, inbox.ProposalReview.decided_at)
        )
    ).all()
    newer = await _changed_since(session, row)
    return ProposalDetail(
        **ProposalView.model_validate(row, from_attributes=True).model_dump(),
        diff_stale=newer is not None,
        stale_reason=_stale_reason(newer),
        summary=await describe(
            session, row, principal, run=run, changed=None if changed is None else len(changed)
        ),
        eval_run=EvalRunSummary.model_validate(run, from_attributes=True) if run else None,
        changed_results=[
            ChangedResult.model_validate(r, from_attributes=True) for r in changed or []
        ],
        reviews=[ProposalReviewView.model_validate(r, from_attributes=True) for r in reviews],
    )


def _object_key(row: inbox.Proposal) -> str | None:
    """What a proposal changes: its target, or for a metric version the metric (two versions of one
    metric change the same thing)."""
    diff = row.diff if isinstance(row.diff, dict) else {}
    if row.kind == "metric_change" and diff.get("metric_id"):
        return f"metric:{diff['metric_id']}"
    return f"{row.target_service}:{row.target_ref}" if row.target_ref else None


async def _changed_since(session: AsyncSession, row: inbox.Proposal) -> inbox.Proposal | None:
    """Another proposal on the same object applied after this one was made (AC-07-03-05)."""
    key = _object_key(row)
    if key is None or row.status not in DECIDABLE_PROPOSAL:
        return None
    p = inbox.Proposal
    query = select(p).where(
        p.org_id == row.org_id,
        p.id != row.id,
        p.status == "applied",
        p.applied_at > row.created_at,
    )
    if key.startswith("metric:"):
        query = query.where(
            p.kind == "metric_change", p.diff["metric_id"].astext == key.removeprefix("metric:")
        )
    else:
        query = query.where(p.target_service == row.target_service, p.target_ref == row.target_ref)
    found: inbox.Proposal | None = await session.scalar(
        query.order_by(p.applied_at.desc()).limit(1)
    )
    return found


def _stale_reason(newer: inbox.Proposal | None) -> str | None:
    if newer is None:
        return None
    return (
        f"Đối tượng đã được đổi bởi đề xuất “{newer.title}” sau khi đề xuất này được tạo:"
        " tính lại diff (gửi xem trước lại) trước khi chấp nhận."
    )


@router.get(
    "/v1/proposals/{id}",
    response_model=ProposalDetail,
    **endpoint("GET", "/v1/proposals/{id}", operation_id="getProposal"),
)
async def get_proposal(
    proposal_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> ProposalDetail:
    async with transaction(ROLE, principal) as session:
        row = await _proposal(session, proposal_id, principal, data_space)
        return await _proposal_detail(session, row, principal)


@router.post(
    "/v1/proposals/{id}:decide",
    response_model=ProposalDetail,
    **endpoint("POST", "/v1/proposals/{id}:decide", operation_id="decideProposal"),
)
async def decide_proposal(
    body: ProposalDecision,
    proposal_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> ProposalDetail:
    # A blank note is no note: the CHECK on proposal_review then refuses a reject without one (4b).
    note = (body.note or "").strip() or None
    accepting = body.decision in ACCEPT
    async with transaction(ROLE, principal) as session:
        row = await _proposal(session, proposal_id, principal, data_space, lock=True)
        # Each step the caller takes on their own work writes its own audit row.
        self_steps: list[str] = []
        reviews = (await _reviews(session, [row.id])).get(row.id, [])
        chain_step = _proposal_gate(principal, row, reviews, self_steps)
        if accepting and (newer := await _changed_since(session, row)) is not None:
            raise Problem(409, "conflict", _stale_reason(newer))
        if accepting and row.kind == "data_product" and row.target_service == "context":
            # The activation is approved by the owner, who is not the creator (BR-175). The
            # proposer is whoever submitted, maybe an editor, so the creator accepting is their
            # own approval only the creator's row shows.
            creator = await data_product_awaiting(principal, row.id)
            if two_people(
                principal,
                creator,
                message="The creator of the data product does not accept its activation"
                " unless the organisation allows self-approval.",
            ):
                self_steps.append("data_product.activate")
        if accepting and row.eval_run_id is not None and not body.reviewed_regressions:
            run = await session.scalar(
                select(evaluation.EvalRun).where(evaluation.EvalRun.id == row.eval_run_id)
            )
            if run is not None and run.regressions > 0:
                raise Problem(
                    422,
                    "business_rule_violated",
                    f"{run.regressions} evaluation item(s) changed result; review each before accepting (BR-28).",
                )
        if (
            row.kind == "forecast_model"
            and body.decision in ("accept", "reject")
            and row.target_ref is not None
            and await _forecast_built_by_caller(principal, row)
        ):
            self_steps.append("forecast_model.decide")
        session.add(
            inbox.ProposalReview(
                id=uuid7(),
                org_id=principal.org_id,
                proposal_id=row.id,
                # Numbered over every review, so a reviewer who asked for changes can decide the
                # resubmitted proposal without hitting UNIQUE (proposal_id, step, reviewer_id).
                step=len(reviews) + 1,
                reviewer_id=principal.user_id,
                decision=body.decision,
                note=note,
                reviewed_regressions=body.reviewed_regressions,
            )
        )
        if body.edited_diff is not None:
            # 4a: the owning service re-runs the evaluation on the edited diff before it publishes.
            row.diff = body.edited_diff
        row.updated_by, row.updated_at = principal.user_id, _now()
        if body.decision == "accept_with_edit":
            # The edited diff waits for another reviewer; nothing is published on an edit.
            row.status = "pending_review"
            event_type = "proposal.step_decided"
        elif accepting and row.requires_compliance and chain_step == 1:
            # BR-119: the change waits for the controller's step; nothing is published yet.
            row.status = "pending_review"
            event_type = "proposal.step_decided"
            # Its request moves to the controller, so compliance finds it in the inbox.
            await session.execute(
                update(inbox.HitlRequest)
                .where(
                    inbox.HitlRequest.kind == "approve_proposal",
                    inbox.HitlRequest.source_ref == row.id,
                    inbox.HitlRequest.status.in_(PENDING),
                )
                .values(
                    assignee_capability=_second_step(row),
                    updated_by=principal.user_id,
                    updated_at=_now(),
                )
            )
        else:
            row.status = PROPOSAL_STATUS[body.decision]
            event_type = "proposal.decided"
            # The request that put it in its reviewers' inbox (worker_agent/proposals.py).
            await session.execute(
                update(inbox.HitlRequest)
                .where(
                    inbox.HitlRequest.kind == "approve_proposal",
                    inbox.HitlRequest.source_ref == row.id,
                    inbox.HitlRequest.status.in_(PENDING),
                )
                .values(
                    status=REQUEST_STATUS[row.status],
                    resolved_by=principal.user_id,
                    resolved_at=_now(),
                    updated_by=principal.user_id,
                    updated_at=_now(),
                )
            )
        session.add(
            _event(
                principal,
                "proposal",
                row.id,
                event_type,
                proposal_id=row.id,
                data_space_id=row.data_space_id,
                kind=row.kind,
                target_service=row.target_service,
                target_ref=row.target_ref,
                status=row.status,
                decision=body.decision,
                step=chain_step,
                edited=body.edited_diff is not None,
                reviewer_id=principal.user_id,
                **({"note": note} if row.kind == "forecast_model" else {}),
            )
        )
        await session.flush()
        detail = await _proposal_detail(session, row, principal)
        # Before this transaction commits, so a refused publish leaves the proposal pending.
        if (
            row.kind == "forecast_model"
            and row.status in ("accepted", "rejected")
            and row.target_ref is not None
        ):
            await _publish_forecast(principal, row.target_ref, row.data_space_id, row.status, note)
        for step in self_steps:
            await record_self_approval(
                principal, step=step, object_kind="proposal", object_id=row.id
            )
    return detail


def _requested(row: inbox.Proposal) -> dict[str, Any]:
    """What the module asked when it opened the proposal (evidence[0]), which no decision edits."""
    first = row.evidence[0] if isinstance(row.evidence, list) and row.evidence else {}
    return first if isinstance(first, dict) else {}


def _second_step(row: inbox.Proposal) -> str:
    """The capability of a two-step proposal's second step: compliance (BR-119) unless the module
    named another (an org-wide skill: the system administrator, BR-96)."""
    return str(_requested(row).get("second_step") or "compliance")


# What the author of a proposal (evidence[0].authored_by) wrote, by kind.
_AUTHORED = {"skill_publish": "skill version", "entity": "entity"}


def _authored_by(row: inbox.Proposal) -> uuid.UUID | None:
    raw = _requested(row).get("authored_by")
    try:
        return uuid.UUID(str(raw)) if raw else None
    except ValueError:
        return None


def _proposal_gate(
    principal: Principal,
    row: inbox.Proposal,
    reviews: list[inbox.ProposalReview],
    self_steps: list[str],
) -> int:
    """Raises the Problem :decide answers whatever the decision (the listing's can_decide is
    this); returns the approval step the caller's decision would take."""
    if row.status not in DECIDABLE_PROPOSAL or row.expires_at <= _now():
        raise Problem(409, "invalid_state", f"The proposal is {row.status} and cannot be decided.")
    _require_decider(principal, row)
    if two_people(
        principal, row.proposed_by, message="The proposer cannot review their own proposal."
    ):
        self_steps.append("proposal.review")
    author = _authored_by(row)
    # AC-03-05-06: whoever wrote the version, or declared the entity, does not approve it (BR-62).
    if author is not None and two_people(
        principal,
        author,
        message=f"The author of the {_AUTHORED.get(row.kind, row.kind)} cannot approve it.",
    ):
        self_steps.append(f"{row.kind}.author")
    # The chain so far: the plain accepts since the last request_changes or edit. An edit
    # (accept_with_edit) is new content nobody else has seen, so it restarts the chain, and the
    # person who wrote it may not accept it: they are its author now (BR-62, BR-119).
    accepted_before: list[inbox.ProposalReview] = []
    editors: set[uuid.UUID] = set()
    for review in reviews:
        if review.decision == "accept":
            accepted_before = [*accepted_before, review]
        else:
            accepted_before = []
            if review.decision == "accept_with_edit":
                editors.add(review.reviewer_id)
            elif review.decision == "request_changes":
                editors = set()
    if two_people(
        principal, *editors, message="Whoever edited the proposal cannot also accept the edit."
    ):
        self_steps.append("proposal.accept_edit")
    chain_step = len(accepted_before) + 1
    if chain_step > 1:
        # BR-119 second step: the controller (AC06), another person than the first reviewer;
        # BR-96: an org-wide skill's is the system administrator's (AC05).
        second = _second_step(row)
        if second not in principal.capabilities:
            raise Problem(
                403, "forbidden", f"The second approval step needs the {second} capability."
            )
        if two_people(
            principal,
            *(r.reviewer_id for r in accepted_before),
            message="The second approval step must be another person than the first (BR-119).",
            status=422,
            code="business_rule_violated",
        ):
            self_steps.append("proposal.second_step")
    return chain_step


async def _reviews(
    session: AsyncSession, proposal_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[inbox.ProposalReview]]:
    by_proposal: dict[uuid.UUID, list[inbox.ProposalReview]] = {}
    for review in await session.scalars(
        select(inbox.ProposalReview)
        .where(inbox.ProposalReview.proposal_id.in_(list(proposal_ids)))
        .order_by(inbox.ProposalReview.decided_at, inbox.ProposalReview.step)
    ):
        by_proposal.setdefault(review.proposal_id, []).append(review)
    return by_proposal


def _passes(gate: Any, *args: Any) -> bool:
    try:
        gate(*args, [])
    except Problem:
        return False
    return True


async def _decidable(
    session: AsyncSession,
    rows: list[inbox.HitlRequest],
    principal: Principal,
    org_caps: frozenset[str],
    data_space: uuid.UUID,
) -> set[uuid.UUID]:
    """The requests whose decide route (:resolve, or :decide for a proposal's) would take a
    decision of the caller's: the routes' own gates, read in a few queries for the page."""
    by_proposal = [r for r in rows if r.kind == "approve_proposal" and r.source_ref is not None]
    others = [r for r in rows if r.kind != "approve_proposal"]
    decidable: set[uuid.UUID] = set()
    if by_proposal:
        proposals = {
            p.id: p
            for p in await session.scalars(
                select(inbox.Proposal).where(
                    inbox.Proposal.id.in_([r.source_ref for r in by_proposal]),
                    inbox.Proposal.org_id == principal.org_id,
                    inbox.Proposal.data_space_id == data_space,
                )
            )
        }
        reviews = await _reviews(session, list(proposals))
        decidable |= {
            r.id
            for r in by_proposal
            if r.status in PENDING
            and r.source_ref in proposals
            and _passes(
                _proposal_gate, principal, proposals[r.source_ref], reviews.get(r.source_ref, [])
            )
        }
    if others:
        steps: dict[uuid.UUID, list[inbox.HitlApprovalStep]] = {}
        for step in await session.scalars(
            select(inbox.HitlApprovalStep)
            .where(inbox.HitlApprovalStep.hitl_request_id.in_([r.id for r in others]))
            .order_by(inbox.HitlApprovalStep.step)
        ):
            steps.setdefault(step.hitl_request_id, []).append(step)
        groups = await _group_names(session, principal)
        decidable |= {
            r.id
            for r in others
            if _passes(_hitl_gate, r, steps.get(r.id, []), principal, org_caps, groups)
        }
    return decidable


def _require_decider(principal: Principal, row: inbox.Proposal) -> None:
    """approve decides every kind. steward decides only the forecast model assigned to them."""
    if "approve" in principal.capabilities:
        return
    if (
        row.kind == "forecast_model"
        and row.assignee_id == principal.user_id
        and "steward" in principal.capabilities
    ):
        return
    raise Problem(403, "forbidden", "Missing capability: approve.")


async def _forecast_built_by_caller(principal: Principal, row: inbox.Proposal) -> bool:
    """True when the caller built the version. A refusal leaves the proposal pending (BR-158)."""
    assert row.target_ref is not None
    try:
        async with transaction("svc_forecast", principal) as session:
            version, model = await release.locked(
                session, row.target_ref, principal.org_id, row.data_space_id
            )
            return release.may_decide(
                version, model, by=principal.user_id, allow_self=principal.self_approval
            )
    except release.ApproveRefused as exc:
        raise Problem(exc.status, exc.code, str(exc)) from exc


async def _publish_forecast(
    principal: Principal,
    version_id: uuid.UUID,
    data_space_id: uuid.UUID,
    status: str,
    note: str | None,
) -> None:
    """The decision is already recorded. Publish or reject the version by the shared rule."""
    try:
        async with transaction("svc_forecast", principal) as session:
            version, model = await release.locked(
                session, version_id, principal.org_id, data_space_id
            )
            if status == "accepted":
                await release.approve(
                    session,
                    version,
                    model,
                    by=principal.user_id,
                    note=note,
                    allow_self=principal.self_approval,
                    idempotent=True,
                )
            else:
                await release.reject(
                    session,
                    version,
                    model,
                    by=principal.user_id,
                    reason=note,
                    allow_self=principal.self_approval,
                    idempotent=True,
                )
    except release.ApproveRefused as exc:
        raise Problem(exc.status, exc.code, str(exc)) from exc

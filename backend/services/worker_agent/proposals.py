"""Proposals that a module asks the inbox to open, and the decisions that come back.

Opening (svc_inbox): `skill_version.publish_requested` (UC-03-05) and `skill.share_requested`
(UC-03-07) each open one inbox.proposal whose target is the object waiting for it. The proposal's id is derived from the event's, so a
redelivered event opens nothing twice.

Applying: `proposal.decided` (inbox.outbox) is routed by kind to the role that owns the object:
- skill_publish, accepted: the version is published (the one before it retired, as the api does
  for a personal skill), or, for a share, the skill's scope widens; `request_changes` or a
  rejection sends the version back to draft (AC-03-05-02);
- knowledge_page (UC-07-10 step 6, opened from `knowledge_page_version.submitted` with the id the
  api reserved): accepted, the version becomes `reviewed` and the database's trigger serves it
  (the one served before becomes superseded, BR-164); rejected, the version is rejected;
  changes asked for, it is a draft again.
The proposal then ends `applied` (or `apply_failed` with the object gone or moved on). A
proposal the worker does not apply yet is left as the inbox wrote it.

A reviewer may rewrite a proposal's `diff` (accept_with_edit). What is applied is never read from
it: the request is kept in `evidence`, which no decision changes, and a share is checked again
at apply time (it widens, it is not org-wide, it is this skill's).

BR-96 wants an org-wide skill approved by the steward and then the system administrator: such a
proposal is opened as a two-step one (requires_compliance) whose second step is the `admin`
capability's, named in its evidence (the inbox reads it there; BR-119's other two-step proposals
keep compliance). The version's author is named there too, and may not approve it.
"""

from __future__ import annotations

import datetime
import logging
import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from libs.contracts.hitl_subject import SubjectKind
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import context, inbox, pipeline, skill
from libs.dataagent_db.outbox_relay import Event, Handler

logger = logging.getLogger(__name__)

PUBLISH = "skill_version.publish_requested"
SHARE = "skill.share_requested"
WRITEBACK = "writeback.submitted"
DECIDED = "proposal.decided"
KNOWLEDGE_SUBMITTED = "knowledge_page_version.submitted"
NAMESPACE = uuid.UUID("6b1f0c55-5f5e-4c49-9a39-2f4f5c1f1d7e")
TRANSITION = datetime.timedelta(days=30)  # BR-97, as services/api/modules/skill/routes.py
RUNNABLE = ("published", "needs_review")
SCOPE_RANK = {"personal": 0, "data_space": 1, "org": 2}  # as services/api/modules/skill/rules.py


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _uuid(value: Any) -> uuid.UUID | None:
    return uuid.UUID(str(value)) if value else None


def proposal_id(event: Event) -> uuid.UUID:
    if event.payload.get("proposal_id"):
        return uuid.UUID(str(event.payload["proposal_id"]))
    return uuid.uuid5(NAMESPACE, str(event.event_id))


def _plain(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        k: str(v)
        if isinstance(v, uuid.UUID)
        else v.isoformat()
        if isinstance(v, datetime.date)
        else v
        for k, v in payload.items()
    }


# proposal kind -> (subject kind, key of the object's id in `diff`; None = the proposal's target_ref).
# Kinds absent here (synonym, relationship, example, glossary, source_authority, writeback,
# feedback_fix) have no page of their own.
SUBJECT_OF_PROPOSAL: dict[str, tuple[SubjectKind, str | None]] = {
    "metric_change": ("metric", "metric_id"),
    "data_dictionary": ("dataset", None),
    "schema_change": ("dataset", None),
    "data_product": ("data_product", None),
    "document_validity": ("document", None),
    "knowledge_page": ("knowledge_page", "page_id"),
    "skill_publish": ("skill", "skill_id"),
    "pipeline_steps": ("pipeline", None),
    "forecast_model": ("forecast_model", "model_id"),
    "entity": ("entity", None),
}


def subject_of(
    kind: str, target_ref: uuid.UUID | None, diff: dict[str, Any]
) -> tuple[SubjectKind, uuid.UUID] | None:
    """The object a proposal of this kind is about, as the page that lists its requests names it."""
    found = SUBJECT_OF_PROPOSAL.get(kind)
    if found is None:
        return None
    subject_kind, key = found
    raw = target_ref if key is None else diff.get(key)
    try:
        return (subject_kind, uuid.UUID(str(raw))) if raw else None
    except ValueError:
        return None


async def _open(
    event: Event,
    *,
    data_space_id: uuid.UUID,
    kind: str,
    target_service: str,
    target_ref: uuid.UUID,
    title: str,
    diff: dict[str, Any],
    proposed_by: uuid.UUID,
    eval_run_id: uuid.UUID | None,
    impact: dict[str, Any] | None = None,
    impact_level: str = "low",
    assignee_id: uuid.UUID | None = None,
    second_step: str | None = None,
    authored_by: uuid.UUID | None = None,
) -> uuid.UUID:
    pid = proposal_id(event)
    async with scoped_session("svc_inbox", event.org_id, proposed_by) as session:
        opened = await session.execute(
            insert(inbox.Proposal)
            .values(
                id=pid,
                org_id=event.org_id,
                data_space_id=data_space_id,
                kind=kind,
                target_service=target_service,
                target_ref=target_ref,
                title=title,
                diff=_plain(diff),
                # A reviewer can replace `diff` (accept_with_edit) but not `evidence`: the request as
                # the module made it is kept here, and only this is ever applied.
                evidence=[
                    {
                        "requested": _plain(diff),
                        # Who decides the second step, and who may not decide at all (the
                        # inbox reads both from here, which no decision edits).
                        **({"second_step": second_step} if second_step else {}),
                        **({"authored_by": str(authored_by)} if authored_by else {}),
                    }
                ],
                requires_compliance=second_step is not None,
                proposed_by=proposed_by,
                eval_run_id=eval_run_id,
                # Every caller has run its checks and the standard set before it opens the proposal,
                # so it waits for a reviewer. Left at the column's default 'open', the review page
                # (ProposalPage.tsx), which decides only pending_review, offered no decision at all.
                status="pending_review",
                # What the change reaches, counted when it is proposed (metric_changes.py).
                impact=_plain(impact or {}),
                impact_level=impact_level,
                assignee_id=assignee_id,
                created_by=proposed_by,
            )
            .on_conflict_do_nothing(index_elements=["id"])
            .returning(inbox.Proposal.id)
        )
        if opened.scalar() is not None:
            _review_request(
                event,
                pid,
                data_space_id,
                kind,
                title,
                proposed_by,
                impact_level,
                session,
                assignee_id,
                subject_of(kind, target_ref, diff),
            )
    return pid


def _review_request(
    event: Event,
    pid: uuid.UUID,
    data_space_id: uuid.UUID,
    kind: str,
    title: str,
    proposed_by: uuid.UUID,
    impact_level: str,
    session: Any,
    assignee_id: uuid.UUID | None = None,
    subject: tuple[SubjectKind, uuid.UUID] | None = None,
) -> None:
    """The approve_proposal request that puts the proposal in its reviewers' inbox.

    the inbox lists HITL requests (GET /v1/inbox), and a proposal reaches it only through one whose
    source_ref is the proposal (frontend decision.ts opens the proposal from it). Without it no
    reviewer ever saw a metric draft or a relationship. Anyone of the space holding `approve`
    decides, except the proposer, as :decide already refuses; deciding closes it (inbox routes)."""
    request_id = uuid7()
    session.add(
        inbox.HitlRequest(
            id=request_id,
            org_id=event.org_id,
            data_space_id=data_space_id,
            kind="approve_proposal",
            risk=impact_level,
            title=title,
            context={"proposal_kind": kind, "excluded_approver_ids": [str(proposed_by)]},
            options=[],
            source_service="inbox",
            source_ref=pid,
            subject_kind=subject[0] if subject else None,
            subject_id=subject[1] if subject else None,
            # A named assignee is that person (the metric owner). Otherwise anyone holding approve.
            assignee_id=assignee_id,
            assignee_capability=None if assignee_id is not None else "approve",
            created_by=proposed_by,
            updated_by=proposed_by,
        )
    )
    session.add(
        inbox.Outbox(
            id=uuid7(),
            org_id=event.org_id,
            aggregate_type="hitl_request",
            aggregate_id=request_id,
            event_type="hitl.opened",
            payload={
                "hitl_request_id": str(request_id),
                "data_space_id": str(data_space_id),
                "kind": "approve_proposal",
                "risk": impact_level,
                "source_service": "inbox",
            },
        )
    )


def compatible(old: Any, new: Any) -> bool:
    """As services/api/modules/skill/rules.params_compatible: every parameter `new` requires was
    one of `old`'s, so a run made for `old` is a run of `new`."""
    old_props = set((old or {}).get("properties", {}) or {}) if isinstance(old, dict) else set()
    required = set((new or {}).get("required", []) or []) if isinstance(new, dict) else set()
    return required <= old_props


async def publish_requested(event: Event) -> None:
    p = event.payload
    version_id = uuid.UUID(str(p["skill_version_id"]))
    actor = uuid.UUID(str(p["requested_by"]))
    # BR-96 (AC-03-05-05): an org-wide skill is published once the steward and then the system
    # administrator have accepted it; the inbox holds it after the first step.
    two_steps = int(p.get("approval_steps") or 1) > 1
    await _open(
        event,
        data_space_id=uuid.UUID(str(p["data_space_id"])),
        kind="skill_publish",
        target_service="skill",
        target_ref=version_id,
        title=f"Phát hành kỹ năng phiên bản {p.get('version')}",
        diff={
            "action": "publish",
            "skill_id": p["skill_id"],
            "version": p.get("version"),
            "scope": p.get("scope"),
        },
        proposed_by=actor,
        eval_run_id=_uuid(p.get("eval_run_id")),
        second_step="admin" if two_steps else None,
        authored_by=_uuid(p.get("authored_by")),
    )


async def share_requested(event: Event) -> None:
    p = event.payload
    # BR-96: sharing to the whole organisation takes the steward's then the administrator's step.
    two_steps = int(p.get("approval_steps") or 1) > 1
    await _open(
        event,
        data_space_id=uuid.UUID(str(p["data_space_id"])),
        kind="skill_publish",
        target_service="skill",
        target_ref=uuid.UUID(str(p["skill_version_id"])),
        title=f"Chia sẻ kỹ năng ra phạm vi {p['scope']}",
        diff={
            "action": "share",
            "skill_id": p["skill_id"],
            "previous_scope": p.get("previous_scope"),
            "scope": p["scope"],
        },
        proposed_by=uuid.UUID(str(p["requested_by"])),
        eval_run_id=_uuid(p.get("eval_run_id")),
        second_step="admin" if two_steps else None,
    )


async def writeback_submitted(event: Event) -> None:
    """Open the real inbox proposal after the pipeline transaction submits a writeback."""
    p = event.payload
    writeback_id = uuid.UUID(str(p["writeback_request_id"]))
    actor = uuid.UUID(str(p["requested_by"]))
    await _open(
        event,
        data_space_id=uuid.UUID(str(p["data_space_id"])),
        kind="writeback",
        target_service="pipeline",
        target_ref=writeback_id,
        title=f"Duyệt ghi ngược vào {p.get('target_table') or 'bảng đích'}",
        diff={
            "source_id": p.get("source_id"),
            "target_table": p.get("target_table"),
            "from_dataset_id": p.get("from_dataset_id"),
            "diff_summary": p.get("diff_summary") or {},
        },
        proposed_by=actor,
        eval_run_id=None,
    )


# ---------------------------------------------------------------- decisions


def _skill_event(
    org: uuid.UUID, row_id: uuid.UUID, event_type: str, **payload: Any
) -> skill.Outbox:
    return skill.Outbox(
        id=uuid7(),
        org_id=org,
        aggregate_type="skill_version" if "skill_version_id" in payload else "skill",
        aggregate_id=row_id,
        event_type=event_type,
        payload=_plain(payload),
    )


def _requested(proposal: dict[str, Any]) -> dict[str, Any]:
    """The request the module made, from `evidence`; never the editable `diff`."""
    for item in proposal.get("evidence") or []:
        if isinstance(item, dict) and isinstance(item.get("requested"), dict):
            return dict(item["requested"])
    return {}


async def _apply_skill(event: Event, proposal: dict[str, Any]) -> bool:
    """True when the decision changed the skill, False when its object had moved on. A version
    it published is linked to the metrics it names (AC-06-05-04)."""
    changed = await _change_skill(event, proposal)
    if changed:
        from services.worker_agent import lineage

        await lineage.skill_published(
            event.org_id,
            uuid.UUID(str(event.payload["reviewer_id"])),
            uuid.UUID(str(proposal["target_ref"])),
        )
    return changed


async def _change_skill(event: Event, proposal: dict[str, Any]) -> bool:
    org, reviewer = event.org_id, uuid.UUID(str(event.payload["reviewer_id"]))
    version_id = uuid.UUID(str(proposal["target_ref"]))
    diff = _requested(proposal)
    accepted = event.payload.get("status") == "accepted"
    async with scoped_session("svc_skill", org, reviewer) as session:
        version = await session.get(skill.SkillVersion, version_id, with_for_update=True)
        if version is None:
            return False
        row = await session.get(skill.Skill, version.skill_id, with_for_update=True)
        if row is None:
            return False
        if diff.get("action") == "share":
            if not accepted:
                return True  # the scope simply stays as it is
            scope = str(diff.get("scope") or "")
            if (
                version.status not in RUNNABLE
                or str(diff.get("skill_id")) != str(row.id)
                or SCOPE_RANK.get(scope, -1) <= SCOPE_RANK.get(row.scope, 99)
                # BR-96: org-wide needs a second, administrator step this proposal never had.
                or scope == "org"
            ):
                return False
            previous, row.scope = row.scope, scope
            row.updated_by, row.updated_at = reviewer, _now()
            session.add(
                _skill_event(
                    org,
                    row.id,
                    "skill.shared",
                    skill_id=row.id,
                    previous_scope=previous,
                    scope=row.scope,
                    data_space_id=row.data_space_id,
                )
            )
            return True
        if version.status != "pending_review" or diff.get("action") != "publish":
            return False
        if not accepted:
            # Rejected, or changes asked for: back to the author as a draft (AC-03-05-02).
            version.status = "draft"
            session.add(
                _skill_event(
                    org,
                    version.id,
                    "skill_version.returned",
                    skill_version_id=version.id,
                    skill_id=row.id,
                    decision=event.payload.get("decision"),
                )
            )
            return True
        now = _now()
        old = (
            await session.scalars(
                select(skill.SkillVersion)
                .where(
                    skill.SkillVersion.skill_id == row.id,
                    skill.SkillVersion.status.in_(RUNNABLE),
                    skill.SkillVersion.id != version.id,
                )
                .with_for_update()
            )
        ).all()
        for before in old:
            before.status, before.retire_at = "retired", now + TRANSITION
            session.add(
                _skill_event(
                    org,
                    before.id,
                    "skill_version.retired",
                    skill_version_id=before.id,
                    skill_id=row.id,
                    version=before.version,
                    # UC-03-06: the sessions on it move to the version published in its place
                    # when that one takes the same parameters (skill_retire.py).
                    replaced_by_version_id=version.id
                    if compatible(before.params_schema, version.params_schema)
                    else None,
                    replaced_by_version=version.version,
                    skill_name=row.name,
                    retired_by=reviewer,
                    retire_at=before.retire_at,
                    status="retired",
                )
            )
        # The one-published-version index must see the old rows retired first.
        await session.flush()
        version.status = "published"
        version.approved_by, version.approved_at = reviewer, now
        row.current_version = version.version
        row.updated_by, row.updated_at = reviewer, now
        session.add(
            _skill_event(
                org,
                version.id,
                "skill.published",
                skill_version_id=version.id,
                skill_id=row.id,
                version=version.version,
                scope=row.scope,
                data_space_id=row.data_space_id,
                status="published",
            )
        )
        return True


async def _apply_writeback(event: Event, proposal: dict[str, Any]) -> bool:
    """Reflect the inbox decision back into the pipeline aggregate."""
    reviewer = uuid.UUID(str(event.payload["reviewer_id"]))
    status = event.payload.get("status")
    next_status = (
        "approved" if status == "accepted" else "rejected" if status == "rejected" else "previewed"
    )
    async with scoped_session("svc_pipeline", event.org_id, reviewer) as session:
        row = await session.get(
            pipeline.WritebackRequest,
            uuid.UUID(str(proposal["target_ref"])),
            with_for_update=True,
        )
        if row is None or row.status != "submitted":
            return False
        row.status = next_status
        row.approved_by = reviewer if next_status == "approved" else None
        row.updated_by, row.updated_at = reviewer, _now()
        if next_status == "approved":
            # Approved, it is scheduled for its write window (writeback_exec.py).
            from services.worker_agent import writeback_exec

            writeback_exec.schedule(row, session)
        return True


async def knowledge_page_submitted(event: Event) -> None:
    """Opens the knowledge_page proposal for the page owner (UC-07-10 step 6)."""
    payload = event.payload
    version_id = uuid.UUID(str(payload["version_id"]))
    await _open(
        event,
        data_space_id=uuid.UUID(str(payload["data_space_id"])),
        kind="knowledge_page",
        target_service="context",
        target_ref=version_id,
        title=f"Trang tri thức · phiên bản {payload.get('version')}",
        diff={
            "page_id": payload.get("page_id"),
            "version_id": version_id,
            "version": payload.get("version"),
            "origin": payload.get("origin"),
            "change_size": payload.get("change_size"),
            # An ingest run's version (knowledge_composer.py): what changed in its source, and
            # the policy the page takes once it is served (AC-07-10-01).
            **{
                key: payload[key]
                for key in ("structure", "policy", "change_note", "knowledge_run_id")
                if payload.get(key) is not None
            },
        },
        proposed_by=uuid.UUID(str(payload["created_by"])),
        eval_run_id=None,
    )


async def _apply_knowledge(event: Event, proposal: dict[str, Any]) -> bool:
    reviewer = uuid.UUID(str(event.payload["reviewer_id"]))
    decision = event.payload.get("status")
    version_id = uuid.UUID(str(proposal["target_ref"]))
    if decision == "accepted":
        # The trigger serves the version, supersedes the one before and recomputes the page's
        # policy in this same transaction (routines/context.sql); BR-164 refuses a self-review.
        values: dict[str, Any] = {
            "status": "reviewed",
            "reviewed_by": reviewer,
            "reviewed_at": _now(),
        }
    elif decision == "rejected":
        values = {"status": "rejected"}
    else:
        values = {"status": "draft"}
    async with scoped_session("svc_context", event.org_id, reviewer) as session:
        result = await session.execute(
            update(context.KnowledgePageVersion)
            .where(
                context.KnowledgePageVersion.id == version_id,
                context.KnowledgePageVersion.status == "pending_review",
            )
            .values(**values)
        )
        return result.rowcount == 1


async def _proposal(event: Event) -> dict[str, Any] | None:
    async with scoped_session("svc_inbox", event.org_id) as session:
        row = await session.get(inbox.Proposal, uuid.UUID(str(event.payload["proposal_id"])))
        if row is None:
            return None
        return {
            "id": row.id,
            "kind": row.kind,
            "status": row.status,
            "target_ref": row.target_ref,
            "evidence": row.evidence,
            "diff": row.diff,
            "data_space_id": row.data_space_id,
            "eval_run_id": row.eval_run_id,
            "title": row.title,
        }


async def _finish(event: Event, pid: uuid.UUID, status: str) -> None:
    async with scoped_session("svc_inbox", event.org_id) as session:
        await session.execute(
            update(inbox.Proposal)
            .where(
                inbox.Proposal.id == pid,
                inbox.Proposal.status.in_(("accepted", "open", "rejected")),
            )
            .values(
                status=status, applied_at=_now() if status == "applied" else None, updated_at=_now()
            )
        )


async def decided(event: Event) -> None:
    from services.worker_agent import reviews, semantic_review

    proposal = await _proposal(event)
    applied_here = (
        "skill_publish",
        "writeback",
        "metric_change",
        "knowledge_page",
        "schema_change",
        # OP-7: steward ack of a repeated Ask correction; apply changes nothing semantic.
        "feedback_fix",
        "forecast_model",
        # AN-07: a table's descriptions drafted after a scan (dictionary.py).
        "data_dictionary",
        *semantic_review.KINDS,
        *reviews.KINDS,
    )
    if proposal is None or proposal["kind"] not in applied_here:
        return
    if proposal["status"] not in ("accepted", "open", "rejected"):
        return  # already applied, or no longer waiting
    try:
        outcome = await _apply(event, proposal)
    except Exception:
        # AC-07-03-04: the owning service failing is an apply that failed, never a proposal left
        # accepted for good.
        logger.exception("proposal %s: its owning service failed to apply it", proposal["id"])
        outcome = False
        await semantic_review.release(event, proposal)
    accepted = event.payload.get("status") == "accepted"
    if accepted:
        await _finish(event, proposal["id"], "applied" if outcome else "apply_failed")
        if not outcome:
            await _tell_apply_failed(event, proposal)
    elif proposal["status"] == "open" and outcome:
        # Changes asked for: the version is a draft again and a resubmission opens a new proposal.
        await _finish(event, proposal["id"], "withdrawn")


async def _apply(event: Event, proposal: dict[str, Any]) -> bool:
    """The decision handed to the service that owns the proposal's object."""
    from services.worker_agent import reviews, semantic_review

    if proposal["kind"] == "metric_change":
        # metric_changes checks again what the version would break before it certifies it;
        # imported here because it opens its proposals through this module.
        from services.worker_agent import metric_changes

        return await metric_changes.apply(event, proposal)
    elif proposal["kind"] in semantic_review.KINDS:
        return await semantic_review.apply(event, proposal)
    elif proposal["kind"] in reviews.KINDS:
        return await reviews.apply(event, proposal)
    elif proposal["kind"] == "skill_publish":
        return await _apply_skill(event, proposal)
    elif proposal["kind"] == "knowledge_page":
        return await _apply_knowledge(event, proposal)
    elif proposal["kind"] == "schema_change":
        from services.worker_agent import schema_changes

        return await schema_changes.apply(event, proposal)
    elif proposal["kind"] == "feedback_fix":
        # Memory stays personal recall; synonym/metric/example stay for a separate proposal.
        return True
    elif proposal["kind"] == "forecast_model":
        from services.worker_agent import forecasting

        return await forecasting.apply(event, proposal)
    elif proposal["kind"] == "data_dictionary":
        from services.worker_agent import dictionary

        return await dictionary.apply(event, proposal)
    else:
        return await _apply_writeback(event, proposal)


async def _tell_apply_failed(event: Event, proposal: dict[str, Any]) -> None:
    """AC-07-03-04: the reviewer who accepted is told the change did not take effect."""
    from libs.dataagent_db.models import notify

    reviewer = event.payload.get("reviewer_id")
    if not reviewer:
        return
    reviewer_id = uuid.UUID(str(reviewer))
    async with scoped_session("svc_notify", event.org_id, reviewer_id) as session:
        told = await session.scalar(
            select(notify.Notification.id).where(
                notify.Notification.source_ref == proposal["id"],
                notify.Notification.user_id == reviewer_id,
            )
        )
        if told is not None:
            return
        session.add(
            notify.Notification(
                id=uuid7(),
                org_id=event.org_id,
                user_id=reviewer_id,
                data_space_id=proposal.get("data_space_id"),
                kind="alert",
                priority="high",
                title=f"Đề xuất “{proposal.get('title') or proposal['kind']}” không áp dụng được",
                body="Bạn đã chấp nhận nhưng dịch vụ sở hữu không áp dụng được thay đổi; đề xuất"
                " chuyển Lỗi áp dụng. Xem lại đối tượng rồi tạo đề xuất mới nếu cần.",
                link=f"/home/request/{proposal['id']}",
                source_ref=proposal["id"],
            )
        )


HANDLERS: dict[str, Handler] = {
    PUBLISH: publish_requested,
    SHARE: share_requested,
    WRITEBACK: writeback_submitted,
    DECIDED: decided,
    KNOWLEDGE_SUBMITTED: knowledge_page_submitted,
}

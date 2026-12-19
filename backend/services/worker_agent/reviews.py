"""Reviews that end in another module's object: data products (UC-07-13), source authorities
(UC-07-05) and document validity (UC-05-05). Same shape as semantic_review: the module's event
opens one inbox proposal, proposal.decided applies it with the owning role.

- data_product.submitted: the product's sample questions become the items of its eval set (made
  on first submit), the set is run as a job on Temporal (eval_jobs/), and only a closed run at the bar (BR-175: at least `min_items` items,
  pass rate at least `min_pass_rate`) opens a data_product proposal for the owner; the product is
  pending_review meanwhile. Below the bar it stays a draft and the run says why. Accepted, the
  product is active, activated by the reviewer (who may not be its author, a CHECK).
- source_authority.drafted: a source_authority proposal; accepted, the draft is approved and the
  database supersedes the ranking it replaces (routines/conflict.sql).
- document.validity_proposed: a document_validity proposal with the change and, when the worker
  found it, the passage that says so; accepted, the document takes the validity, and the
  document it supersedes ends the day before the new one starts (AC-05-05-01). When another
  document already claims to replace the same one (its proposal still open, or accepted), no
  second proposal is opened: the open one is withdrawn and a single `validity` conflict asks the
  Data Space's steward in the inbox which of them replaces it, if either; supersedes_id is written
  only by that answer (AC-05-05-03).
"""

from __future__ import annotations

import datetime
import decimal
import logging
import uuid
from dataclasses import replace
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog, conflict, context, document, inbox, org
from libs.dataagent_db.models import eval as ev
from libs.dataagent_db.models import pipeline as pl
from services.worker_agent import prep, proposals, quality_gate, self_approval
from services.worker_agent.documents import extracted_dataset
from services.worker_agent.eval_jobs import launch
from services.worker_agent.eval_jobs.done import Done
from services.worker_agent.events import Event, Handler

logger = logging.getLogger(__name__)

PRODUCT = "data_product.submitted"
PRODUCT_EVALUATED = "data_product"
AUTHORITY = "source_authority.drafted"
VALIDITY = "document.validity_proposed"
KINDS = (
    "data_product",
    "source_authority",
    "document_validity",
    "pipeline_steps",
    "measure_additivity",
)


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


async def _open(event: Event, **kwargs: Any) -> uuid.UUID:
    return await proposals._open(event, **kwargs)


def _expected(raw: Any) -> dict[str, Any]:
    """A sample question's expected answer as an eval item expects it."""
    if isinstance(raw, dict):
        return raw
    return {"value": raw}


async def _product_set(
    event: Event, product: context.DataProduct, questions: list[dict[str, Any]], actor: uuid.UUID
) -> uuid.UUID:
    """The product's eval set, made on first submit; its items are the sample questions now."""
    async with scoped_session(launch.ROLE, event.org_id, actor) as session:
        set_id = product.eval_set_id
        if set_id is None:
            set_id = uuid7()
            session.add(
                ev.EvalSet(
                    id=set_id,
                    org_id=event.org_id,
                    data_space_id=product.data_space_id,
                    subject_type="context",
                    name=f"Data product {product.code}",
                    min_items=len(questions),
                    created_by=actor,
                )
            )
            await session.flush()
        await session.execute(
            update(ev.EvalItem)
            .where(ev.EvalItem.eval_set_id == set_id, ev.EvalItem.status == "active")
            .values(status="retired")
        )
        for q in questions:
            session.add(
                ev.EvalItem(
                    id=uuid7(),
                    org_id=event.org_id,
                    eval_set_id=set_id,
                    input={"question": str(q.get("text") or q.get("question") or "")},
                    expected=_expected(q.get("expected")),
                    origin="manual",
                    created_by=actor,
                )
            )
    return set_id


async def product_submitted(event: Event) -> None:
    p = event.payload
    product_id = uuid.UUID(str(p["data_product_id"]))
    async with scoped_session("svc_context", event.org_id) as session:
        product = await session.get(context.DataProduct, product_id)
        if product is None or product.status != "draft":
            return
        actor = product.updated_by or product.created_by
        questions = [q for q in (product.sample_questions or []) if q.get("expected") is not None]
    if actor is None:
        return
    set_id = await _product_set(event, product, questions, actor)
    run_id = await launch.start_run(
        org_id=event.org_id,
        space_id=product.data_space_id,
        user_id=actor,
        trigger="proposal",
        trigger_ref=product_id,
        subject_version=f"data_product:{product_id}:v{product.version}",
        run_id=uuid.UUID(str(p["eval_run_id"])) if p.get("eval_run_id") else None,
        eval_set_id=set_id,
    )
    assert run_id is not None  # the set exists: it was just made or kept
    await launch.launch(
        launch.job(
            run_id,
            event.org_id,
            actor=actor,
            asker=actor,
            then=PRODUCT_EVALUATED,
            context={
                "data_product_id": product_id,
                "eval_set_id": set_id,
                "min_pass_rate": p.get("min_pass_rate") or "0.95",
                "min_items": p.get("min_items") or 10,
                "assignee_id": p.get("assignee_id"),
                "proposal_id": proposals.proposal_id(event),
            },
        )
    )


async def product_evaluated(event: Event, run: Done) -> None:
    """The closed run of a submitted product: at its bar a data_product proposal opens for the
    owner; below it the product stays a draft, its set kept."""
    product_id, set_id, actor = run.ref("data_product_id"), run.ref("eval_set_id"), run.actor
    async with scoped_session("svc_context", event.org_id) as session:
        product = await session.get(context.DataProduct, product_id)
        # A product submitted again while its first run went on: the first run to close decides.
        if product is None or product.status != "draft" or product.proposal_id is not None:
            return
    bar = decimal.Decimal(str(run.context["min_pass_rate"]))
    enough = run.item_count >= int(run.context["min_items"])
    if not enough or run.pass_rate is None or run.pass_rate < bar:
        async with scoped_session("svc_context", event.org_id, actor) as session:
            await session.execute(
                update(context.DataProduct)
                .where(context.DataProduct.id == product_id)
                .values(eval_set_id=set_id, updated_at=_now())
            )
        logger.info(
            "worker-agent | data product %s below the bar: %s/%s passed",
            product_id,
            run.passed,
            run.item_count,
        )
        return
    pid = await _open(
        replace(event, payload={"proposal_id": run.context["proposal_id"]}),
        data_space_id=product.data_space_id,
        kind="data_product",
        target_service="context",
        target_ref=product_id,
        title=f"Kích hoạt data product {product.name}",
        diff={
            "data_product_id": str(product_id),
            "code": product.code,
            "version": product.version,
            "eval": {
                "items": run.item_count,
                "passed": run.passed,
                "pass_rate": str(run.pass_rate),
            },
            "assignee_id": str(run.context["assignee_id"] or product.owner_id),
        },
        proposed_by=actor,
        eval_run_id=run.run_id,
    )
    async with scoped_session("svc_context", event.org_id, actor) as session:
        await session.execute(
            update(context.DataProduct)
            .where(context.DataProduct.id == product_id, context.DataProduct.status == "draft")
            .values(eval_set_id=set_id, status="pending_review", proposal_id=pid, updated_at=_now())
        )


async def authority_drafted(event: Event) -> None:
    p = event.payload
    row_id = uuid.UUID(str(p["source_authority_id"]))
    actor = uuid.UUID(str(p["drafted_by"]))
    async with scoped_session("svc_conflict", event.org_id, actor) as session:
        row = await session.get(conflict.SourceAuthority, row_id)
        if row is None or row.status != "draft":
            return
        ranking, kind, space = [str(x) for x in row.ranking], row.data_kind, row.data_space_id
        # The ranking it replaces: a draft that drops a source still changes how that source's
        # figures are chosen (security review of a591735e).
        in_force = await session.scalar(
            select(conflict.SourceAuthority.ranking).where(
                conflict.SourceAuthority.data_space_id == space,
                conflict.SourceAuthority.data_kind == kind,
                conflict.SourceAuthority.status == "active",
            )
        )
        touched = {*row.ranking, *(in_force or [])}
    # AC-07-05-03: a ranking over sources a filed report read from, or one replacing such a
    # ranking, changes how filed figures would be chosen; it takes effect only once the
    # controller (AC06) approves it too.
    filed = await _read_for_a_filed_report(event.org_id, actor, space, list(touched))
    await _open(
        event,
        data_space_id=space,
        kind="source_authority",
        target_service="conflict",
        target_ref=row_id,
        title=f"Thứ tự thẩm quyền nguồn cho {kind}",
        diff={
            "data_kind": kind,
            "ranking": ranking,
            "active_id": p.get("active_id"),
            "used_in_filed_report": filed,
        },
        proposed_by=actor,
        eval_run_id=None,
        second_step="compliance" if filed else None,
    )


async def _read_for_a_filed_report(
    org_id: uuid.UUID, actor: uuid.UUID, space: uuid.UUID, sources: list[uuid.UUID]
) -> bool:
    """Whether a figure of a filed period close of the Data Space was read from one of `sources`
    (a query run on that close's snapshot)."""
    from libs.dataagent_db.models import period
    from libs.dataagent_db.models import query as q
    from services.worker_agent.metric_changes import FILED

    if not sources:
        return False
    async with scoped_session("svc_query", org_id, actor) as session:
        found = await session.scalar(
            select(q.QueryRun.id)
            .join(period.PeriodClose, period.PeriodClose.id == q.QueryRun.period_close_id)
            .where(
                q.QueryRun.org_id == org_id,
                q.QueryRun.source_id.in_(list(sources)),
                period.PeriodClose.data_space_id == space,
                period.PeriodClose.status.in_(FILED),
            )
            .limit(1)
        )
    return found is not None


async def validity_proposed(event: Event) -> None:
    p = event.payload
    document_id = uuid.UUID(str(p["document_id"]))
    actor = uuid.UUID(str(p["proposed_by"]))
    space = uuid.UUID(str(p["data_space_id"]))
    change = {k: p.get(k) for k in ("effective_from", "effective_to", "supersedes_id") if k in p}
    async with scoped_session("svc_document", event.org_id, actor) as session:
        row = await session.get(document.Document, document_id)
        if row is None or row.deleted_at is not None:
            return
        title = row.title or row.file_name
        replaced = None
        if change.get("supersedes_id"):
            old = await session.get(document.Document, uuid.UUID(str(change["supersedes_id"])))
            replaced = (old.title or old.file_name) if old else None
    if change.get("supersedes_id") and await _rival_claim(
        event, space, document_id, uuid.UUID(str(change["supersedes_id"])), actor
    ):
        return
    await _open(
        event,
        data_space_id=space,
        kind="document_validity",
        target_service="document",
        target_ref=document_id,
        title=(f"{title} thay thế {replaced}" if replaced else f"Hiệu lực của {title}"),
        diff={**change, "excerpt": p.get("excerpt"), "detected": bool(p.get("detected"))},
        proposed_by=actor,
        eval_run_id=None,
    )


# AC-05-05-03: the conflict two documents replacing one open; its subject is the replaced one.
SUPERSEDES = "supersedes"
NO_REPLACEMENT = "none"


def _subject(old_id: uuid.UUID) -> str:
    return f"document:{old_id}"


async def _rival_claim(
    event: Event,
    space: uuid.UUID,
    document_id: uuid.UUID,
    old_id: uuid.UUID,
    actor: uuid.UUID,
) -> bool:
    """True when another document already claims to replace old_id: then the open proposal of
    that claim is withdrawn and one conflict between the claims is opened instead, so nobody can
    accept either alone. While that conflict is open, every later claim joins it (and is offered
    in its request) instead of opening a proposal of its own, which would bypass it."""
    p = event.payload
    said = {"effective_from": p.get("effective_from"), "excerpt": p.get("excerpt")}
    if await _join_open_conflict(event, space, document_id, old_id, said, actor):
        return True
    async with scoped_session("svc_inbox", event.org_id) as session:
        pending = (
            await session.execute(
                select(inbox.Proposal.id, inbox.Proposal.target_ref, inbox.Proposal.diff).where(
                    inbox.Proposal.org_id == event.org_id,
                    inbox.Proposal.data_space_id == space,
                    inbox.Proposal.kind == "document_validity",
                    inbox.Proposal.status.in_(("open", "evaluating", "pending_review")),
                    inbox.Proposal.target_ref != document_id,
                    inbox.Proposal.diff["supersedes_id"].astext == str(old_id),
                )
            )
        ).all()
    async with scoped_session("svc_document", event.org_id, actor) as session:
        accepted = (
            await session.scalars(
                select(document.Document.id).where(
                    document.Document.supersedes_id == old_id,
                    document.Document.id != document_id,
                    document.Document.deleted_at.is_(None),
                )
            )
        ).all()
        rivals = {r.target_ref: dict(r.diff or {}) for r in pending if r.target_ref}
        for doc_id in accepted:
            rivals.setdefault(doc_id, {})
        if not rivals:
            return False
        claimants = {document_id: said, **rivals}
        rows = {
            d.id: d
            for d in (
                await session.scalars(
                    select(document.Document).where(document.Document.id.in_([old_id, *claimants]))
                )
            ).all()
        }
    old_row = rows.get(old_id)
    if old_row is None:
        return False
    if pending:
        async with scoped_session("svc_inbox", event.org_id) as session:
            await session.execute(
                update(inbox.Proposal)
                .where(inbox.Proposal.id.in_([r.id for r in pending]))
                .values(status="withdrawn", updated_at=_now())
            )
    async with scoped_session("svc_context", event.org_id) as session:
        steward = await session.scalar(
            select(org.DataSpace.steward_id).where(org.DataSpace.id == space)
        )
    await _open_validity_conflict(event, space, old_row, claimants, rows, actor, steward)
    return True


def _claim(
    org_id: uuid.UUID,
    space: uuid.UUID,
    old_id: uuid.UUID,
    doc_id: uuid.UUID,
    row: document.Document | None,
    said: dict[str, Any],
) -> conflict.Claim:
    start = said.get("effective_from")
    return conflict.Claim(
        id=uuid7(),
        org_id=org_id,
        data_space_id=space,
        subject_key=_subject(old_id),
        attribute=SUPERSEDES,
        value_text=_name(row),
        valid_from=(
            datetime.date.fromisoformat(str(start))
            if start
            else getattr(row, "effective_from", None)
        ),
        source_kind="document",
        source_ref=doc_id,
    )


def _source_card(
    row: document.Document | None, old_name: str, said: dict[str, Any]
) -> dict[str, Any]:
    return {
        "name": _name(row),
        "authority": "Văn bản",
        "authority_tone": "info",
        "detail": " · ".join(
            x
            for x in (
                getattr(row, "doc_no", None),
                f"hiệu lực từ {said['effective_from']}" if said.get("effective_from") else None,
            )
            if x
        ),
        "value": f"Thay thế {old_name}",
        "value_label": "theo văn bản" if said.get("excerpt") else "",
        "query": str(said.get("excerpt") or ""),
    }


async def _join_open_conflict(
    event: Event,
    space: uuid.UUID,
    document_id: uuid.UUID,
    old_id: uuid.UUID,
    said: dict[str, Any],
    actor: uuid.UUID,
) -> bool:
    """A claim on a document whose validity conflict is open joins that conflict: its claim is
    added and its request offers it, still open. True when such a conflict exists, whatever was
    added (a redelivered claim is already there)."""
    async with scoped_session("svc_document", event.org_id, actor) as session:
        rows = {
            d.id: d
            for d in (
                await session.scalars(
                    select(document.Document).where(document.Document.id.in_([old_id, document_id]))
                )
            ).all()
        }
    async with scoped_session("svc_conflict", event.org_id, actor) as session:
        row = await session.scalar(
            select(conflict.Conflict)
            .where(
                conflict.Conflict.org_id == event.org_id,
                conflict.Conflict.data_space_id == space,
                conflict.Conflict.kind == "validity",
                conflict.Conflict.subject_key == _subject(old_id),
                conflict.Conflict.status == "open",
            )
            .with_for_update()
        )
        if row is None:
            return False
        already = await session.scalar(
            select(conflict.Claim.id)
            .join(conflict.ConflictClaim, conflict.ConflictClaim.claim_id == conflict.Claim.id)
            .where(
                conflict.ConflictClaim.conflict_id == row.id,
                conflict.Claim.source_ref == document_id,
            )
        )
        if already is not None:
            return True
        claim = _claim(event.org_id, space, old_id, document_id, rows.get(document_id), said)
        session.add(claim)
        await session.flush()
        session.add(
            conflict.ConflictClaim(
                id=uuid7(),
                org_id=event.org_id,
                conflict_id=row.id,
                claim_id=claim.id,
                role="competing",
            )
        )
        request_id = row.hitl_request_id
    if request_id is None:
        return True
    old_name = _name(rows.get(old_id))
    async with scoped_session("svc_inbox", event.org_id) as session:
        request = await session.get(inbox.HitlRequest, request_id, with_for_update=True)
        # Not opened yet (its event not relayed) or already answered: the claim is on the
        # conflict either way, and nothing is written for it unless a person picks it.
        if request is None or request.status not in ("open", "reassigned"):
            return True
        options = [o for o in (request.options or []) if isinstance(o, dict)]
        choice = {
            "id": str(document_id),
            "label": f"{_name(rows.get(document_id))} thay thế {old_name}",
        }
        cut = next(
            (i for i, o in enumerate(options) if o.get("id") == NO_REPLACEMENT), len(options)
        )
        request.options = [*options[:cut], choice, *options[cut:]]
        context_now = dict(request.context or {})
        context_now["sources"] = [
            *(context_now.get("sources") or []),
            _source_card(rows.get(document_id), old_name, said),
        ]
        request.context = context_now
        request.title = f"{len(request.options) - 1} văn bản cùng thay thế {old_name}"
        request.updated_at = _now()
    return True


def _name(row: document.Document | None) -> str:
    if row is None:
        return "văn bản đã xoá"
    return row.title or row.doc_no or row.file_name


async def _open_validity_conflict(
    event: Event,
    space: uuid.UUID,
    old_row: document.Document,
    claimants: dict[uuid.UUID, dict[str, Any]],
    rows: dict[uuid.UUID, document.Document],
    actor: uuid.UUID,
    steward: uuid.UUID | None,
) -> None:
    subject = _subject(old_row.id)
    async with scoped_session("svc_conflict", event.org_id, actor) as session:
        # One conflict per replaced document: a third claim, or a redelivered event, finds it.
        if await session.scalar(
            select(conflict.Conflict.id).where(
                conflict.Conflict.org_id == event.org_id,
                conflict.Conflict.data_space_id == space,
                conflict.Conflict.kind == "validity",
                conflict.Conflict.subject_key == subject,
                conflict.Conflict.status == "open",
            )
        ):
            logger.info("worker-agent | %s: its validity conflict is already open", subject)
            return
        request_id = uuid.uuid5(event.event_id, "validity-conflict")
        row = conflict.Conflict(
            id=uuid7(),
            org_id=event.org_id,
            data_space_id=space,
            kind="validity",
            detected_at_stage="ingest",
            subject_key=subject,
            attribute=SUPERSEDES,
            material=True,
            affected_answer_ids=[],
            status="open",
            hitl_request_id=request_id,
            created_by=actor,
        )
        session.add(row)
        await session.flush()
        claim_ids: list[str] = []
        for i, (doc_id, said) in enumerate(claimants.items()):
            claim = _claim(event.org_id, space, old_row.id, doc_id, rows.get(doc_id), said)
            session.add(claim)
            await session.flush()
            claim_ids.append(str(claim.id))
            session.add(
                conflict.ConflictClaim(
                    id=uuid7(),
                    org_id=event.org_id,
                    conflict_id=row.id,
                    claim_id=claim.id,
                    role="primary" if i == 0 else "competing",
                )
            )
        old_name = _name(old_row)
        sources = [
            _source_card(rows.get(doc_id), old_name, said) for doc_id, said in claimants.items()
        ]
        options = [
            {"id": str(doc_id), "label": f"{_name(rows.get(doc_id))} thay thế {old_name}"}
            for doc_id in claimants
        ] + [{"id": NO_REPLACEMENT, "label": f"Không văn bản nào thay thế {old_name}"}]
        session.add_all(
            [
                conflict.Outbox(
                    id=uuid7(),
                    org_id=event.org_id,
                    aggregate_type="conflict",
                    aggregate_id=row.id,
                    event_type="conflict.detected",
                    payload={
                        "conflict_id": str(row.id),
                        "data_space_id": str(space),
                        "kind": "validity",
                        "stage": "ingest",
                        "subject_key": subject,
                        "attribute": SUPERSEDES,
                        "claim_ids": claim_ids,
                    },
                ),
                conflict.Outbox(
                    id=uuid7(),
                    org_id=event.org_id,
                    aggregate_type="conflict",
                    aggregate_id=row.id,
                    event_type="hitl.requested",
                    payload={
                        "hitl_request_id": str(request_id),
                        "data_space_id": str(space),
                        "kind": "conflict",
                        "risk": "high",
                        "title": f"{len(claimants)} văn bản cùng thay thế {old_name}",
                        "context": {
                            "conflict_id": str(row.id),
                            "subtitle": "Chọn văn bản thay thế; chưa văn bản nào được ghi là"
                            " thay thế cho tới khi bạn chọn.",
                            "sources": sources,
                        },
                        "options": options,
                        "source_service": "document",
                        "source_ref": str(row.id),
                        "created_by": str(actor),
                        "assignee_id": str(steward) if steward else None,
                        "assignee_group": None,
                        "assignee_capability": None,
                        "approval_steps": [],
                        "excluded_approver_ids": [],
                        "due_at": None,
                        "parent_run_label": None,
                    },
                ),
            ]
        )


async def validity_conflict_decided(event: Event) -> None:
    """hitl.resolved of a validity conflict (resolutions.ROUTES): the chosen document replaces the
    old one as an accepted proposal would; the others, and every one when none is chosen, do not.
    The old document's own effective_to is left as it is when none is chosen."""
    p = event.payload
    conflict_id = uuid.UUID(str(p["source_ref"]))
    reviewer = uuid.UUID(str(p["resolved_by"])) if p.get("resolved_by") else None
    option = str(p.get("option") or "")
    answered = p.get("status") in ("answered", "approved")
    now = _now()
    async with scoped_session("svc_conflict", event.org_id, reviewer) as session:
        row = await session.get(conflict.Conflict, conflict_id, with_for_update=True)
        if row is None or row.kind != "validity" or row.status != "open":
            return
        claims = (
            await session.scalars(
                select(conflict.Claim)
                .join(conflict.ConflictClaim, conflict.ConflictClaim.claim_id == conflict.Claim.id)
                .where(conflict.ConflictClaim.conflict_id == conflict_id)
            )
        ).all()
        chosen = next((c for c in claims if answered and str(c.source_ref) == option), None)
        old_id = uuid.UUID(row.subject_key.split(":", 1)[1])
        row.status, row.outcome = "resolved", "resolved_by_human"
        row.chosen_claim_id = chosen.id if chosen else None
        row.decision_note = None if chosen else "Không văn bản nào được ghi là thay thế."
        row.updated_by, row.updated_at = reviewer, now
    async with scoped_session("svc_document", event.org_id, reviewer) as session:
        for claim in claims:
            doc_row = await session.get(document.Document, claim.source_ref, with_for_update=True)
            if doc_row is None or doc_row.deleted_at is not None:
                continue
            if chosen is not None and claim.id == chosen.id:
                if doc_row.effective_from is None and claim.valid_from is not None:
                    doc_row.effective_from = claim.valid_from
                await _supersede(session, doc_row, old_id, reviewer, now, reset=True)
            elif doc_row.supersedes_id == old_id:
                doc_row.supersedes_id = None
                doc_row.updated_by, doc_row.updated_at = reviewer, now


async def _supersede(
    session: Any,
    doc_row: document.Document,
    old_id: uuid.UUID,
    reviewer: uuid.UUID | None,
    now: datetime.datetime,
    *,
    reset: bool = False,
) -> None:
    """doc_row replaces old_id: the old document ends the day before doc_row starts (kept when it
    already ends, unless reset: a conflict's answer moves it to the chosen document's start)."""
    doc_row.supersedes_id = old_id
    old = await session.get(document.Document, old_id, with_for_update=True)
    if (
        old is not None
        and (old.effective_to is None or reset)
        and doc_row.effective_from is not None
    ):
        old.effective_to = doc_row.effective_from - datetime.timedelta(days=1)
        old.updated_by, old.updated_at = reviewer, now
    doc_row.updated_by, doc_row.updated_at = reviewer, now
    # DI-17: a replaced or expired document's row leaves the extracted dataset.
    session.add(
        extracted_dataset.outbox(
            doc_row.org_id, doc_row.id, doc_row.collection_id, extracted_dataset.LOAD_REQUESTED
        )
    )


async def apply(event: Event, proposal: dict[str, Any]) -> bool:
    """Apply a decided proposal; False when its object is gone, has moved on, or the database
    refuses the change (a rule such as BR-175): the proposal then ends apply_failed instead of
    the event coming back for ever."""
    try:
        return await _apply(event, proposal)
    except IntegrityError as exc:
        logger.info("worker-agent | proposal %s not applied: %s", proposal["id"], exc.orig)
        return False


async def _still_at_the_bar(
    event: Event, proposal: dict[str, Any], reviewer: uuid.UUID, product_id: uuid.UUID
) -> bool:
    async with scoped_session(launch.ROLE, event.org_id, reviewer) as session:
        found = await session.execute(
            select(ev.EvalRun, ev.EvalSet)
            .join(ev.EvalSet, ev.EvalSet.id == ev.EvalRun.eval_set_id)
            .where(ev.EvalRun.id == proposal["eval_run_id"])
        )
        run, eval_set = found.one_or_none() or (None, None)
        if (
            run is None
            or eval_set is None
            or run.status != "completed"
            or run.item_count < eval_set.min_items
            or float(run.pass_rate or 0) < float(eval_set.pass_threshold)
        ):
            return False
    async with scoped_session("svc_context", event.org_id, reviewer) as session:
        member = context.DataProductMember
        certified = await session.scalar(
            select(func.count())
            .select_from(member)
            .join(context.Metric, context.Metric.id == member.member_ref)
            .join(
                context.MetricVersion,
                (context.MetricVersion.metric_id == context.Metric.id)
                & (context.MetricVersion.version == context.Metric.current_version)
                & (context.MetricVersion.status == "certified"),
            )
            .where(member.data_product_id == product_id, member.member_kind == "metric")
        )
        committed = await session.scalar(
            select(func.count())
            .select_from(member)
            .where(
                member.data_product_id == product_id,
                member.member_kind == "dataset",
                member.role == "primary",
                member.sla_kind != "none",
            )
        )
        datasets = (
            await session.scalars(
                select(member.member_ref).where(
                    member.data_product_id == product_id, member.member_kind == "dataset"
                )
            )
        ).all()
        # DF-09: every dataset of an active product is under an active contract.
        contracted = await session.scalar(
            select(func.count())
            .select_from(catalog.DatasetContract)
            .where(
                catalog.DatasetContract.dataset_id.in_(list(datasets)),
                catalog.DatasetContract.status == "active",
            )
        )
    if not (certified and committed) or contracted != len(set(datasets)):
        return False
    # DF-08: a product does not go active over a dataset its quality rules or contract hold back.
    held = await quality_gate.check(event.org_id, list(datasets), reviewer)
    return not held.blocked


async def _apply_additivity(
    event: Event,
    accepted: bool,
    reviewer: uuid.UUID,
    ref: Any,
    requested: dict[str, Any],
) -> bool:
    """AL-03: a measure the chart validator found declared additive while its SQL is not is
    declared as the steward accepts. The declaration it was proposed against must still hold:
    one the steward changed meanwhile is not overwritten (OCC)."""
    if not accepted:
        return True
    async with scoped_session("svc_context", event.org_id, reviewer) as session:
        measure = await session.get(
            context.SemanticMeasure, uuid.UUID(str(ref)), with_for_update=True
        )
        if measure is None or measure.additivity != requested.get("from"):
            return False
        if requested.get("to") not in ("full", "semi", "none"):
            return False
        measure.additivity = str(requested["to"])
    return True


async def _apply(event: Event, proposal: dict[str, Any]) -> bool:
    accepted = event.payload.get("status") == "accepted"
    reviewer = uuid.UUID(str(event.payload["reviewer_id"]))
    ref = proposal["target_ref"]
    requested: dict[str, Any] = next(
        (e["requested"] for e in proposal.get("evidence") or [] if "requested" in e), {}
    )
    now = _now()
    if proposal["kind"] == "data_product":
        async with scoped_session("svc_context", event.org_id, reviewer) as session:
            row = await session.get(context.DataProduct, ref, with_for_update=True)
            if row is None or row.status != "pending_review":
                return False
            if not accepted:
                row.status, row.proposal_id = "draft", None
                return True
            # The author activates their own product only under the org's switch: the
            # org.two_people trigger refuses it otherwise.
            if row.created_by == reviewer and not await self_approval.allowed(
                session, event.org_id
            ):
                return False
            # What the submit checked may have changed while the proposal waited: the run must
            # still be at its set's bar, and a member metric certified, the primary dataset
            # committed to a freshness (BR-175).
            if not await _still_at_the_bar(event, proposal, reviewer, ref):
                return False
            row.status, row.activated_by, row.activated_at = "active", reviewer, now
            row.updated_by, row.updated_at = reviewer, now
            return True
    if proposal["kind"] == "pipeline_steps":
        return await _apply_steps(event, accepted, reviewer, ref, requested)
    if proposal["kind"] == "measure_additivity":
        return await _apply_additivity(event, accepted, reviewer, ref, requested)
    if proposal["kind"] == "source_authority":
        async with scoped_session("svc_conflict", event.org_id, reviewer) as session:
            authority = await session.get(conflict.SourceAuthority, ref, with_for_update=True)
            if authority is None or authority.status != "draft":
                return False
            if accepted:
                authority.status, authority.approved_by, authority.approved_at = (
                    "active",
                    reviewer,
                    now,
                )
                authority.updated_by, authority.updated_at = reviewer, now
            return True
    # document_validity
    if not accepted:
        return True
    async with scoped_session("svc_document", event.org_id, reviewer) as session:
        doc_row = await session.get(document.Document, ref, with_for_update=True)
        if doc_row is None or doc_row.deleted_at is not None:
            return False
        for name in ("effective_from", "effective_to"):
            if requested.get(name):
                setattr(doc_row, name, datetime.date.fromisoformat(str(requested[name])))
        if requested.get("supersedes_id"):
            await _supersede(
                session, doc_row, uuid.UUID(str(requested["supersedes_id"])), reviewer, now
            )
            return True
        doc_row.updated_by, doc_row.updated_at = reviewer, now
        # DI-17: a replaced or expired document's row leaves the extracted dataset.
        session.add(
            extracted_dataset.outbox(
                doc_row.org_id,
                doc_row.id,
                doc_row.collection_id,
                extracted_dataset.LOAD_REQUESTED,
            )
        )
        return True


async def _apply_steps(
    event: Event,
    accepted: bool,
    reviewer: uuid.UUID,
    pipeline_id: uuid.UUID,
    requested: dict[str, Any],
) -> bool:
    """DF-17: the agent's steps, accepted, replace the steps they were proposed against; if the
    pipeline's steps moved meanwhile (OCC, invariant 10) the proposal ends apply_failed."""
    if not accepted:
        return True
    async with scoped_session("svc_pipeline", event.org_id, reviewer) as session:
        row = await session.get(pl.Pipeline, pipeline_id, with_for_update=True)
        if row is None or row.deleted_at is not None:
            return False
        base = list(requested.get("base_steps") or [])
        now_steps = [s for s in row.steps or [] if isinstance(s, dict)]
        if len(now_steps) != len(base) or not all(
            prep.same_step(a, b) for a, b in zip(now_steps, base, strict=True)
        ):
            return False
        row.steps = list(requested.get("steps") or [])
        row.updated_by, row.updated_at = reviewer, _now()
        return True


HANDLERS: dict[str, Handler] = {
    PRODUCT: product_submitted,
    AUTHORITY: authority_drafted,
    VALIDITY: validity_proposed,
}

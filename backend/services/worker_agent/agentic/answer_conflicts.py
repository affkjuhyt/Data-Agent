"""Conflicts found while answering (UC-07-04, detected_at_stage `answer`), from the turn's own
comparison of a document's figure with the data's (reconciled.py).

Decided 13/12/2026 for AC-07-04-04: the comparison that already runs records what it finds. It
does not read a second data source.
* No authority between the two and a difference past the tolerance (verdict conflict): an open
  conflict with both claims, the answer among the affected, and a Cần bạn card of kind conflict
  for the Data Space's steward to choose a source (UC-07-04 steps 5 and 6).
* The certified metric outranks the document (verdict authority): the conflict is recorded
  resolved, auto_resolved, the metric's claim chosen (BR-30).
* The data side lost while comparing, its source down or not answering (AC-07-04-04): the
  document's figure stands alone. The conflict is open, waiting for data (outcome waiting_data),
  and nothing is chosen.

One open conflict per subject: an answer that meets an open one adds itself to its affected
answers. A waiting one met by a real comparison is replaced by it, so the comparison still asks or
resolves. The source figures themselves are never changed (BR-31).

Only what everyone of the Data Space may read is recorded: a data reading an access policy shaped
for the asker, or documents opened by the turn's purpose, keep their warning on the answer and
no conflict.
"""

from __future__ import annotations

import datetime
import decimal
import logging
import uuid
from typing import Any

from sqlalchemy import func, select

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import conflict, org
from libs.dataagent_db.models import query as q
from services.worker_agent.documents import reconcile as r

logger = logging.getLogger(__name__)

ROLE = "svc_conflict"
ATTRIBUTE = "value"


def subject_of(f: r.SourceFigure) -> str:
    """What the two figures are both about: the figure's name, period and members."""
    period = f.period.label if f.period is not None else ""
    return " | ".join(p for p in (f.label, period, *f.members) if p)[:500]


def _claim(
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    subject: str,
    f: r.SourceFigure,
    source_kind: str,
    source_ref: uuid.UUID,
) -> conflict.Claim:
    period = f.period
    return conflict.Claim(
        id=uuid7(),
        org_id=org_id,
        data_space_id=space_id,
        subject_key=subject,
        attribute=ATTRIBUTE,
        value_num=f.value,
        unit=f.unit,
        valid_from=period.start if period is not None else None,
        valid_to=period.end - datetime.timedelta(days=1) if period is not None else None,
        source_kind=source_kind,
        source_ref=source_ref,
    )


async def record(
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    answer_id: uuid.UUID,
    *,
    found: r.Reconciliation | None,
    data_ref: uuid.UUID | None,
    document_ref: uuid.UUID | None,
    waiting: r.SourceFigure | None = None,
    lost: str | None = None,
    run_ids: list[uuid.UUID] | None = None,
    purpose: str | None = None,
) -> uuid.UUID | None:
    """The conflict this answer found, recorded; its id, or None when there was nothing to record.

    `data_ref` is what the data figure was read from (its query run), `document_ref` the document
    the cell is in."""
    if waiting is not None and document_ref is not None:
        figure, verdict = waiting, "waiting"
    elif found is not None and found.verdict in ("conflict", "authority") and document_ref:
        # The document's figure names the subject: it is there whether the data answered or not,
        # so a waiting conflict and the comparison that follows are about the same thing.
        figure, verdict = found.document, found.verdict
    else:
        return None
    if purpose or await _restricted(org_id, user_id, run_ids or []):
        # A conflict is read by the Data Space's stewards and analysts: one found through the
        # asker's own rights (a row or mask policy on the data, a purpose that opened the
        # documents) would show them what they may not read. The answer keeps its warning.
        logger.info("worker-agent | answer %s: a restricted reading, no conflict kept", answer_id)
        return None
    subject = subject_of(figure)
    async with scoped_session("svc_context", org_id) as session:
        steward: uuid.UUID | None = await session.scalar(
            select(org.DataSpace.steward_id).where(org.DataSpace.id == space_id)
        )
    async with scoped_session(ROLE, org_id, user_id) as session:
        same = await session.scalar(
            select(conflict.Conflict)
            .where(
                conflict.Conflict.org_id == org_id,
                conflict.Conflict.data_space_id == space_id,
                conflict.Conflict.kind == "value",
                conflict.Conflict.subject_key == subject,
                conflict.Conflict.status == "open",
            )
            .with_for_update()
        )
        if same is not None and not (same.outcome == "waiting_data" and verdict != "waiting"):
            if answer_id not in (same.affected_answer_ids or []):
                same.affected_answer_ids = [*(same.affected_answer_ids or []), answer_id]
            return same.id
        claims: list[tuple[conflict.Claim, str]] = []
        kept: conflict.Claim | None = None
        if same is not None:
            # The data is back and the two now differ: the waiting conflict becomes this one, its
            # document claim the competing one, so the comparison still asks or resolves.
            row = same
            row.outcome, row.decision_note, row.material = None, None, True
            row.affected_answer_ids = list(
                dict.fromkeys([*(row.affected_answer_ids or []), answer_id])
            )
            link = await session.scalar(
                select(conflict.ConflictClaim).where(conflict.ConflictClaim.conflict_id == row.id)
            )
            if link is not None:
                link.role = "competing"
                kept = await session.get(conflict.Claim, link.claim_id)
        else:
            row = conflict.Conflict(
                id=uuid7(),
                org_id=org_id,
                data_space_id=space_id,
                kind="value",
                detected_at_stage="answer",
                subject_key=subject,
                attribute=ATTRIBUTE,
                material=verdict != "waiting",
                affected_answer_ids=[answer_id],
                status="open",
                created_by=user_id,
            )
            session.add(row)
        if verdict == "waiting":
            # AC-07-04-04: compared with nothing, so nothing is chosen until the data is back.
            row.outcome = "waiting_data"
            row.decision_note = f"Nguồn dữ liệu không trả lời khi đang so: {lost or 'mất kết nối'}"
        else:
            assert found is not None
            row.delta = found.residual_abs
            row.delta_pct = (
                decimal.Decimal(str(found.residual_pct)) if found.residual_pct is not None else None
            )
        await session.flush()
        added: list[tuple[conflict.Claim, str]] = []
        if verdict == "waiting":
            assert waiting is not None and document_ref is not None
            alone = _claim(org_id, space_id, subject, waiting, "document", document_ref)
            added.append((alone, "primary"))
        else:
            assert found is not None and document_ref is not None
            data_claim = _claim(
                org_id, space_id, subject, found.data, "dataset", data_ref or answer_id
            )
            added.append((data_claim, "primary"))
            if kept is None:
                doc = _claim(org_id, space_id, subject, found.document, "document", document_ref)
                added.append((doc, "competing"))
        for claim, role in added:
            session.add(claim)
            await session.flush()
            session.add(
                conflict.ConflictClaim(
                    id=uuid7(),
                    org_id=org_id,
                    conflict_id=row.id,
                    claim_id=claim.id,
                    role=role,
                )
            )
        claims = added + ([(kept, "competing")] if kept is not None else [])
        if verdict == "authority":
            # BR-30: the certified metric outranks the document; recorded, nobody asked.
            row.status, row.outcome = "resolved", "auto_resolved"
            row.chosen_claim_id = claims[0][0].id
        elif verdict == "conflict":
            assert found is not None
            _ask(session, org_id, space_id, user_id, steward, row, found, claims)
        await session.flush()
        logger.info(
            "worker-agent | answer %s: conflict %s (%s) on %s", answer_id, row.id, verdict, subject
        )
        return row.id


async def _restricted(org_id: uuid.UUID, user_id: uuid.UUID, run_ids: list[uuid.UUID]) -> bool:
    """Whether a query run of the data side applied an access policy (rows filtered, columns
    masked) for the asker: its figure is theirs, not the Data Space's."""
    if not run_ids:
        return False
    async with scoped_session("svc_query", org_id, user_id) as session:
        applied = (
            await session.scalars(
                select(func.cardinality(q.QueryRun.policies_applied)).where(
                    q.QueryRun.id.in_(run_ids)
                )
            )
        ).all()
    return any(n for n in applied)


def _ask(
    session: Any,
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    steward: uuid.UUID | None,
    row: conflict.Conflict,
    found: r.Reconciliation,
    claims: list[tuple[conflict.Claim, str]],
) -> None:
    """A Cần bạn card for the Data Space's steward to choose a source (UC-07-04 step 5)."""
    request_id = uuid7()
    row.hitl_request_id = request_id
    data_claim, doc_claim = claims[0][0], claims[1][0]
    session.add(
        conflict.Outbox(
            id=uuid7(),
            org_id=org_id,
            aggregate_type="conflict",
            aggregate_id=row.id,
            event_type="hitl.requested",
            payload={
                "hitl_request_id": str(request_id),
                "data_space_id": str(space_id),
                "kind": "conflict",
                "risk": "medium",
                "title": f"Hai nguồn lệch: {found.data.label}",
                "context": {
                    "conflict_id": str(row.id),
                    "subtitle": "Tài liệu và dữ liệu ghi hai số khác nhau, không có luật thẩm"
                    " quyền chọn số nào; câu trả lời nêu cả hai cho tới khi bạn chọn.",
                    "delta_pct": found.residual_pct,
                },
                "options": [
                    {"id": str(data_claim.id), "label": f"Dùng số dữ liệu ({found.data.basis})"},
                    {
                        "id": str(doc_claim.id),
                        "label": f"Dùng số tài liệu ({found.document.basis})",
                    },
                ],
                "source_service": "conflict",
                "source_ref": str(row.id),
                "created_by": str(user_id),
                "assignee_id": str(steward) if steward else None,
                "assignee_group": None,
                "assignee_capability": None if steward else "steward",
                "approval_steps": [],
                "excluded_approver_ids": [],
                "due_at": None,
                "parent_run_label": None,
            },
        )
    )

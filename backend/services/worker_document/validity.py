"""Finding "thay thế Quyết định số …" in a processed document (UC-05-05 step 1, AC-05-05-01).

A sentence that says the new document replaces another names it by number. When a ready document
of the same Data Space carries that number, the worker proposes the link: a
document.validity_proposed event with the replaced document, the new one's start date and the
sentence that says so. worker-agent turns it into a Cần bạn proposal; nothing is written to either
document until a person accepts it, and two documents claiming to replace the same one are left to
that person (AC-05-05-03), never resolved here.
"""

from __future__ import annotations

import datetime
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import func, select

from libs.dataagent_db import uuid7
from libs.dataagent_db.models import document

# "thay thế Quyết định số 123/QĐ-NH", "thay thế cho Thông tư 39/2016/TT-NHNN".
_REPLACES = re.compile(
    r"thay\s+thế(?:\s+cho)?\s+(?:các\s+)?(?:quyết\s+định|thông\s+tư|nghị\s+định|công\s+văn|văn\s+bản|quy\s+định)?"
    r"\s*(?:số\s*)?(?P<no>\d+(?:/\d{4})?/[A-ZĐa-zđ0-9][A-ZĐa-zđ0-9\-]*)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Replacement:
    doc_no: str
    excerpt: str


def _norm(doc_no: str) -> str:
    return re.sub(r"\s+", "", doc_no).upper().rstrip(".,;:")


ClaimDecision = Literal["propose", "conflict", "skip"]


def decide_claim(
    *,
    document_id: uuid.UUID,
    other_claimants: Sequence[uuid.UUID],
    conflict_open: bool,
) -> ClaimDecision:
    """Two documents claiming the same one are one Needs-you conflict, not two proposals.

    A proposal is what a person accepts before supersedes_id is written (AC-05-05-01). A second
    claimant must not open another one: nothing here writes supersedes_id, and while a conflict
    is already open a further claimant adds nothing (AC-05-05-03).
    """
    others = [claimant for claimant in other_claimants if claimant != document_id]
    if not others:
        return "propose"
    return "skip" if conflict_open else "conflict"


def claim_events(
    *,
    document_id: uuid.UUID,
    data_space_id: uuid.UUID,
    supersedes_id: uuid.UUID,
    other_claimants: Sequence[uuid.UUID],
    conflict_open: bool,
    proposed_by: uuid.UUID,
    effective_from: datetime.date | None,
    excerpt: str,
    hitl_request_id: uuid.UUID,
) -> list[tuple[str, dict[str, Any]]]:
    """Outbox events for one replacement. Never an instruction to set supersedes_id.

    `document.validity_proposed` is the single-claimant proposal. `hitl.requested` with kind
    `conflict` is the one Cần bạn item when another document already claims the same target.
    """
    decision = decide_claim(
        document_id=document_id,
        other_claimants=other_claimants,
        conflict_open=conflict_open,
    )
    if decision == "skip":
        return []
    if decision == "conflict":
        others = [str(claimant) for claimant in other_claimants if claimant != document_id]
        return [
            (
                "hitl.requested",
                {
                    "hitl_request_id": str(hitl_request_id),
                    "data_space_id": str(data_space_id),
                    "kind": "conflict",
                    "risk": "medium",
                    "title": "Xung đột hiệu lực: hai văn bản cùng nhận thay thế một văn bản",
                    "context": {
                        "supersedes_id": str(supersedes_id),
                        "document_ids": [str(document_id), *others],
                        "excerpt": excerpt,
                        # The column stays unset until a person decides. This event does not set it.
                        "apply_supersedes": False,
                    },
                    "options": [{"id": "hold", "label": "Chưa ghi văn bản thay thế"}],
                    "source_service": "document",
                    "source_ref": str(supersedes_id),
                    "created_by": str(proposed_by),
                    "assignee_id": None,
                    "assignee_group": None,
                    "assignee_capability": "steward",
                    "approval_steps": [],
                    "excluded_approver_ids": [],
                    "due_at": None,
                    "parent_run_label": None,
                },
            )
        ]
    return [
        (
            "document.validity_proposed",
            {
                "document_id": str(document_id),
                "data_space_id": str(data_space_id),
                "supersedes_id": str(supersedes_id),
                "effective_from": effective_from.isoformat() if effective_from else None,
                "proposed_by": str(proposed_by),
                "detected": True,
                "excerpt": excerpt,
            },
        )
    ]


def find_replacements(texts: list[str]) -> list[Replacement]:
    seen: dict[str, Replacement] = {}
    for text in texts:
        for m in _REPLACES.finditer(text):
            number = _norm(m.group("no"))
            start = max(0, m.start() - 120)
            excerpt = " ".join(text[start : m.end() + 60].split())
            seen.setdefault(number, Replacement(number, excerpt))
    return list(seen.values())


async def propose(
    session: Any,
    *,
    org_id: uuid.UUID,
    data_space_id: uuid.UUID,
    document_id: uuid.UUID,
    own_doc_no: str | None,
    effective_from: datetime.date | None,
    proposed_by: uuid.UUID | None,
    texts: list[str],
) -> int:
    """Queue one validity proposal per replaced document found; returns how many."""
    if proposed_by is None:
        return 0
    found = [r for r in find_replacements(texts) if r.doc_no != _norm(own_doc_no or "")]
    queued = 0
    for r in found:
        old = await session.scalar(
            select(document.Document.id)
            .join(document.Collection, document.Collection.id == document.Document.collection_id)
            .where(
                document.Collection.data_space_id == data_space_id,
                func.upper(func.replace(document.Document.doc_no, " ", "")) == r.doc_no,
                document.Document.id != document_id,
                document.Document.deleted_at.is_(None),
                document.Document.status == "ready",
            )
            .limit(1)
        )
        if old is None:
            continue
        # Other documents that already proposed replacing this one. A second claimant opens one
        # conflict in Cần bạn and does not write supersedes_id (AC-05-05-03).
        other_claimants = list(
            (
                await session.scalars(
                    select(document.Outbox.aggregate_id).where(
                        document.Outbox.event_type == "document.validity_proposed",
                        document.Outbox.payload["supersedes_id"].astext == str(old),
                    )
                )
            ).all()
        )
        conflict_open = (
            await session.scalar(
                select(document.Outbox.id)
                .where(
                    document.Outbox.event_type == "hitl.requested",
                    document.Outbox.payload["kind"].astext == "conflict",
                    document.Outbox.payload["context"]["supersedes_id"].astext == str(old),
                )
                .limit(1)
            )
            is not None
        )
        events = claim_events(
            document_id=document_id,
            data_space_id=data_space_id,
            supersedes_id=old,
            other_claimants=other_claimants,
            conflict_open=conflict_open,
            proposed_by=proposed_by,
            effective_from=effective_from,
            excerpt=r.excerpt,
            hitl_request_id=uuid7(),
        )
        for event_type, payload in events:
            session.add(
                document.Outbox(
                    id=uuid7(),
                    org_id=org_id,
                    aggregate_type="document",
                    aggregate_id=document_id,
                    event_type=event_type,
                    payload=payload,
                )
            )
        queued += sum(name == "document.validity_proposed" for name, _ in events)
    return queued

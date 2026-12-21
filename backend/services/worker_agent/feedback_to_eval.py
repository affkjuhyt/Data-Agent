"""A confirmed report a reviewer sends to an eval set becomes its item.

POST /v1/feedback/{id}:to-eval reserves the item's id on the feedback and emits
feedback.sent_to_eval (BR-83). The item asks the question with the conversation's earlier turns
as its history, masked (BR-74), and is active at once so the set's next run scores it; one person
confirmed it, so it stays `draft` rather than `human_verified`.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select

from libs import pii
from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import eval as evaluation
from libs.dataagent_db.models import qa
from libs.dataagent_db.outbox_relay import Event, Handler
from services.worker_agent import eval_runs

HANDLER = "feedback.sent_to_eval"
READ_ROLE = "svc_qa"
# The user turns before the question an item keeps: the context a follow-up needs, not a long
# conversation's whole past.
HISTORY_TURNS = 6


class EvalSetClosed(RuntimeError):
    """The set was archived after :to-eval: retried, then dead-lettered (outbox_relay)."""


def _expected(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {"value": value}


async def to_eval(event: Event) -> None:
    payload = event.payload
    item_id = uuid.UUID(str(payload["eval_item_id"]))
    set_id = uuid.UUID(str(payload["eval_set_id"]))
    question_id = uuid.UUID(str(payload["question_id"]))
    steward = uuid.UUID(str(payload["requested_by"]))
    async with scoped_session(READ_ROLE, event.org_id, steward) as session:
        question = await session.get(qa.Question, question_id)
        if question is None:
            raise LookupError(f"question {question_id} not found")
        earlier = (
            await session.scalars(
                select(qa.Question.text)
                .where(
                    qa.Question.conversation_id == question.conversation_id,
                    qa.Question.seq < question.seq,
                )
                .order_by(qa.Question.seq)
            )
        ).all()[-HISTORY_TURNS:]
        text = question.text
    asked, _ = pii.mask_deep(
        {"question": text, "history": [{"role": "user", "text": turn} for turn in earlier]}
    )
    async with scoped_session(eval_runs.ROLE, event.org_id, steward) as session:
        if await session.get(evaluation.EvalItem, item_id) is not None:
            return
        eval_set = await session.get(evaluation.EvalSet, set_id)
        if eval_set is None or eval_set.status != "active":
            raise EvalSetClosed(f"eval set {set_id} is not open")
        session.add(
            evaluation.EvalItem(
                id=item_id,
                org_id=event.org_id,
                eval_set_id=set_id,
                input=asked,
                expected=pii.mask_deep(_expected(payload.get("expected")))[0],
                expected_action=payload.get("expected_action") or "answer",
                origin="feedback",
                origin_ref=uuid.UUID(str(payload["feedback_id"])),
                status="active",
                verification_status="draft",
                created_by=steward,
                updated_by=steward,
            )
        )


HANDLERS: dict[str, Handler] = {HANDLER: to_eval}

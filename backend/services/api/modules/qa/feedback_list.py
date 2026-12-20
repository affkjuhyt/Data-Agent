"""A2 group Hỏi đáp: the steward's list of a Data Space's feedback."""

from __future__ import annotations

import datetime
import re
import uuid
from collections.abc import Sequence
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Select, exists, func

from libs.dataagent_db.models import org, qa
from services.api.catalogue import endpoint
from services.api.kernel.auth import CurrentDataSpace, CurrentPrincipal
from services.api.kernel.db import transaction
from services.api.kernel.pagination import Order, PageRequest, keyset, next_page, page_request
from services.api.modules.qa import review, scope
from services.api.modules.qa.schemas import (
    ErrorKind,
    FeedbackCounts,
    FeedbackPage,
    FeedbackRow,
    FeedbackView,
)

router = APIRouter()
ROLE = "svc_qa"

NEWEST_FIRST = Order(field="created_at", descending=True)
SUMMARY_CHARS = 280
# Invariant 13: the api cannot re-mask a figure for a reader other than the asker (that is the
# query worker's job, qa/query.py), so a reader an access policy aims at reads no number at all.
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
HIDDEN_NUMBER = "…"


def _shown(text: str | None, hide_numbers: bool) -> str | None:
    return _NUMBER.sub(HIDDEN_NUMBER, text) if text and hide_numbers else text


def _filtered(
    stmt: Select[tuple[qa.Feedback]],
    feedback_id: uuid.UUID | None,
    status: Sequence[str],
    error_kind: str | None,
    from_: datetime.datetime | None,
    to: datetime.datetime | None,
) -> Select[tuple[qa.Feedback]]:
    stmt = stmt.where(
        qa.Feedback.status.in_(status) if status else qa.Feedback.status != "superseded"
    )
    if feedback_id is not None:
        stmt = stmt.where(qa.Feedback.id == feedback_id)
    if error_kind is not None:
        stmt = stmt.where(qa.Feedback.error_kind == error_kind)
    if from_ is not None:
        stmt = stmt.where(qa.Feedback.created_at >= from_)
    if to is not None:
        stmt = stmt.where(qa.Feedback.created_at < to)
    return stmt


@router.get(
    "/v1/feedback",
    response_model=FeedbackPage,
    **endpoint("GET", "/v1/feedback", operation_id="listFeedback"),
)
async def list_feedback(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    # One feedback, whatever its age: the inbox's link to it opens its panel.
    feedback_id: Annotated[uuid.UUID | None, Query(alias="id")] = None,
    rating: Annotated[Literal["up", "down", "wrong"] | None, Query()] = None,
    status: Annotated[
        list[Literal["open", "in_review", "confirmed", "rejected"]] | None, Query()
    ] = None,
    error_kind: Annotated[ErrorKind | None, Query()] = None,
    from_: Annotated[datetime.datetime | None, Query(alias="from")] = None,
    to: Annotated[datetime.datetime | None, Query()] = None,
) -> FeedbackPage:
    filtered = _filtered(
        scope.feedback_in(principal, data_space), feedback_id, status or [], error_kind, from_, to
    )
    listed = filtered.where(qa.Feedback.rating == rating) if rating else filtered
    rows_stmt = keyset(
        listed.add_columns(
            qa.Question.text,
            qa.Answer.text,
            qa.Conversation.deleted_at.is_not(None),
            org.AppUser.display_name,
            # BR-176: GET /v1/answers/{id}/receipt shows only a sealed one.
            exists().where(
                qa.AnswerReceipt.answer_id == qa.Feedback.answer_id,
                qa.AnswerReceipt.sealed_at.is_not(None),
            ),
        ).outerjoin(org.AppUser, org.AppUser.id == qa.Feedback.user_id),
        columns={"created_at": qa.Feedback.created_at},
        tiebreak=qa.Feedback.id,
        order=NEWEST_FIRST,
        page=page,
    )
    counts_stmt = filtered.with_only_columns(qa.Feedback.rating, func.count()).group_by(
        qa.Feedback.rating
    )
    async with transaction(ROLE, principal) as session:
        rows = (await session.execute(rows_stmt)).all()
        counts = dict((await session.execute(counts_stmt)).tuples().all())
        hide_numbers = await review.restricted(session, data_space, principal.user_id)
    feedback, token = next_page([row[0] for row in rows], order=NEWEST_FIRST, page=page)
    items = []
    for item, (_, question, answer_text, deleted, name, receipt) in zip(
        feedback, rows, strict=False
    ):
        view = FeedbackView.model_validate(item).model_dump()
        # The reporter or a reviewer may have typed the hidden figure in their own words too.
        for field in ("expected_value", "comment", "reason"):
            view[field] = _shown(view[field], hide_numbers)
        summary = _shown(answer_text, hide_numbers)
        items.append(
            FeedbackRow(
                **view,
                question=_shown(question, hide_numbers) or "",
                answer_summary=summary[:SUMMARY_CHARS] if summary else None,
                conversation_deleted=deleted,
                reporter_name=name,
                numbers_hidden=hide_numbers,
                has_receipt=receipt,
            )
        )
    return FeedbackPage(items=items, next_page_token=token, counts=FeedbackCounts(**counts))

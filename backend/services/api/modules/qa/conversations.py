"""A2 group Hỏi đáp: the caller's conversations, listed and reopened (UC-01-04, UI-16)."""

from __future__ import annotations

import datetime
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Response
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db.models import qa
from services.api.catalogue import endpoint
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
from services.api.kernel.problems import FieldError, Problem
from services.api.modules.qa import progress, scope
from services.api.modules.qa.schemas import (
    ConversationDetail,
    ConversationPatch,
    ConversationTurnView,
    ConversationView,
)

router = APIRouter()
ROLE = "svc_qa"

IdPath = Annotated[uuid.UUID, Path(alias="id")]

RUNNING_STATUSES = ("received", "planning", "running")
RUNNING_WINDOW = datetime.timedelta(hours=1)
TITLE_MAX = 200


async def _own(
    session: AsyncSession,
    conversation_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    lock: bool = False,
) -> qa.Conversation:
    """The caller's conversation, deleted or not; another person's or Data Space's is a 404."""
    stmt = select(qa.Conversation).where(
        qa.Conversation.id == conversation_id,
        qa.Conversation.org_id == principal.org_id,
        qa.Conversation.user_id == principal.user_id,
        qa.Conversation.data_space_id == data_space,
    )
    conversation: qa.Conversation | None = await session.scalar(
        stmt.with_for_update() if lock else stmt
    )
    if conversation is None:
        raise Problem(404, "not_found", "Conversation not found.")
    return conversation


def _gone() -> Problem:
    return Problem(410, "gone", "The conversation was deleted.")


def _invalid_title(message: str) -> Problem:
    return Problem(
        422,
        "validation_failed",
        message,
        errors=[FieldError(field="title", code="invalid", message=message)],
    )


async def conversation_views(
    session: AsyncSession, rows: list[qa.Conversation]
) -> list[ConversationView]:
    """The rows as views, with each one's question count and whether a question is in flight."""
    in_flight = and_(
        qa.Question.status.in_(RUNNING_STATUSES),
        qa.Question.received_at > func.now() - RUNNING_WINDOW,
    )
    totals = {
        conversation_id: (count, bool(running))
        for conversation_id, count, running in (
            await session.execute(
                select(
                    qa.Question.conversation_id,
                    func.count(),
                    func.bool_or(in_flight),
                )
                .where(qa.Question.conversation_id.in_([row.id for row in rows]))
                .group_by(qa.Question.conversation_id)
            )
        ).all()
    }
    views = []
    for row in rows:
        count, running = totals.get(row.id, (0, False))
        view = ConversationView.model_validate(row)
        views.append(view.model_copy(update={"question_count": count, "running": running}))
    return views


@router.get(
    "/v1/conversations",
    response_model=Page[ConversationView],
    **endpoint("GET", "/v1/conversations", operation_id="listConversations"),
)
async def list_conversations(
    principal: CurrentPrincipal,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order, Depends(order_by("last_question_at", "created_at", default="last_question_at desc"))
    ],
    data_space: CurrentDataSpace,
    q: Annotated[str | None, Query(max_length=200)] = None,
    from_: Annotated[datetime.datetime | None, Query(alias="from")] = None,
    to: Annotated[datetime.datetime | None, Query()] = None,
    pinned: Annotated[bool | None, Query()] = None,
    state: Annotated[Literal["active", "deleted"], Query()] = "active",
    channel: Annotated[list[str] | None, Query()] = None,
) -> Page[ConversationView]:
    stmt = select(qa.Conversation).where(
        qa.Conversation.org_id == principal.org_id,
        qa.Conversation.user_id == principal.user_id,
        qa.Conversation.data_space_id == data_space,
        qa.Conversation.deleted_at.is_not(None)
        if state == "deleted"
        else qa.Conversation.deleted_at.is_(None),
        qa.Conversation.channel.in_(channel) if channel else qa.Conversation.channel != "api",
    )
    if pinned is not None:
        stmt = stmt.where(
            qa.Conversation.pinned_at.is_not(None)
            if pinned
            else qa.Conversation.pinned_at.is_(None)
        )
    if q:
        stmt = stmt.where(
            or_(
                qa.Conversation.title.icontains(q, autoescape=True),
                exists(
                    select(1).where(
                        qa.Question.conversation_id == qa.Conversation.id,
                        qa.Question.text.icontains(q, autoescape=True),
                    )
                ),
            )
        )
    if from_ is not None:
        stmt = stmt.where(qa.Conversation.last_question_at >= from_)
    if to is not None:
        stmt = stmt.where(qa.Conversation.last_question_at < to)
    stmt = keyset(
        stmt,
        columns={
            "last_question_at": qa.Conversation.last_question_at,
            "created_at": qa.Conversation.created_at,
        },
        tiebreak=qa.Conversation.id,
        order=order,
        page=page,
    )
    async with transaction(ROLE, principal) as session:
        rows, token = next_page(list((await session.scalars(stmt)).all()), order=order, page=page)
        items = await conversation_views(session, rows)
    return Page(items=items, next_page_token=token)


@router.get(
    "/v1/conversations/{id}",
    response_model=ConversationDetail,
    **endpoint("GET", "/v1/conversations/{id}", operation_id="getConversation"),
)
async def get_conversation(
    conversation_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> ConversationDetail:
    """Reopen an Ask thread: ordered turns with answer_id when answered (R1-13)."""
    async with transaction(ROLE, principal) as session:
        conversation = await _own(session, conversation_id, principal, data_space)
        if conversation.deleted_at is not None:
            raise _gone()
        questions = list(
            (
                await session.scalars(
                    select(qa.Question)
                    .where(qa.Question.conversation_id == conversation.id)
                    .order_by(qa.Question.seq.asc(), qa.Question.id.asc())
                )
            ).all()
        )
        answer_by_question: dict[uuid.UUID, uuid.UUID] = {}
        if questions:
            qids = [q.id for q in questions]
            # Latest answer per question (same rule as get_question).
            rows = (
                await session.execute(
                    select(qa.Answer.question_id, qa.Answer.id, qa.Answer.created_at)
                    .where(qa.Answer.question_id.in_(qids))
                    .order_by(
                        qa.Answer.question_id.asc(),
                        qa.Answer.created_at.desc(),
                        qa.Answer.id.desc(),
                    )
                )
            ).all()
            for question_id, answer_id, _created in rows:
                if question_id not in answer_by_question:
                    answer_by_question[question_id] = answer_id
        turns = [
            ConversationTurnView(
                question_id=q.id,
                seq=q.seq,
                text=q.text,
                status=q.status,
                answer_id=answer_by_question.get(q.id),
                received_at=q.received_at,
                answered_at=q.answered_at,
                answer_depth=q.answer_depth,
                knowledge_mode=q.knowledge_mode,
                knowledge_at=q.knowledge_at,
            )
            for q in questions
        ]
        detail = ConversationDetail.model_validate(conversation)
        detail.turns = turns
        return detail


@router.patch(
    "/v1/conversations/{id}",
    response_model=ConversationView,
    **endpoint("PATCH", "/v1/conversations/{id}", operation_id="updateConversation"),
)
async def update_conversation(
    conversation_id: IdPath,
    body: ConversationPatch,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> ConversationView:
    title = " ".join(body.title.split()) if body.title is not None else None
    if title is None and body.pinned is None:
        raise _invalid_title("Send a title or pinned.")
    if title is not None and not 1 <= len(title) <= TITLE_MAX:
        raise _invalid_title(f"A title is 1 to {TITLE_MAX} characters.")
    async with transaction(ROLE, principal) as session:
        conversation = await _own(session, conversation_id, principal, data_space, lock=True)
        if conversation.deleted_at is not None:
            raise _gone()
        if title is not None:
            conversation.title = title
        if body.pinned is False:
            conversation.pinned_at = None
        elif body.pinned and conversation.pinned_at is None:
            conversation.pinned_at = func.now()
        conversation.updated_by = principal.user_id
        conversation.updated_at = func.now()
        await session.flush()
        await session.refresh(conversation)
        return (await conversation_views(session, [conversation]))[0]


@router.delete(
    "/v1/conversations/{id}",
    status_code=204,
    response_class=Response,
    **endpoint("DELETE", "/v1/conversations/{id}", operation_id="deleteConversation"),
)
async def delete_conversation(
    conversation_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> Response:
    """Hide the conversation after asking what still runs in it to stop; its answers stay."""
    async with transaction(ROLE, principal) as session:
        conversation = await _own(session, conversation_id, principal, data_space, lock=True)
        if conversation.deleted_at is None:
            unfinished = (
                await session.scalars(
                    select(qa.Question.id).where(
                        qa.Question.conversation_id == conversation.id,
                        qa.Question.status.not_in(scope.QUESTION_DONE),
                    )
                )
            ).all()
            for question_id in unfinished:
                if not await progress.request_cancel(str(question_id)):
                    raise Problem(
                        503,
                        "service_unavailable",
                        "Question cancellation is temporarily unavailable.",
                    )
            conversation.deleted_at = func.now()
            conversation.updated_by = principal.user_id
            conversation.updated_at = func.now()
    return Response(status_code=204)


@router.post(
    "/v1/conversations/{id}:restore",
    response_model=ConversationView,
    **endpoint("POST", "/v1/conversations/{id}:restore", operation_id="restoreConversation"),
)
async def restore_conversation(
    conversation_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> ConversationView:
    async with transaction(ROLE, principal) as session:
        conversation = await _own(session, conversation_id, principal, data_space, lock=True)
        if conversation.deleted_at is not None:
            conversation.deleted_at = None
            conversation.updated_by = principal.user_id
            conversation.updated_at = func.now()
            await session.flush()
            await session.refresh(conversation)
        return (await conversation_views(session, [conversation]))[0]

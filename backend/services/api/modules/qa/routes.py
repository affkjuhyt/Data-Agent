"""A2 group Hỏi đáp (schema qa): questions, plans, conversations, answers, feedback,
exports, receipts and their replays (UC-01-01 … UC-01-07).

The api records requests; it runs nothing. Answering a question, re-running an
edited plan, building an export file and replaying a receipt are worker jobs:
the route writes the row and the outbox event the worker consumes in one
transaction, and answers 202 with a Location to poll (A1.6).
"""

from __future__ import annotations

import datetime
import json
import re
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any, cast

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import Select, func, or_, select, text, update

from libs.dataagent_db import uuid7
from libs.dataagent_db.models import context, qa
from libs.dataagent_db.models import org as org_models
from libs.dataagent_db.models import period as period_models
from libs.dataagent_db.models import query as query_models
from services.api.catalogue import endpoint
from services.api.kernel.approval import two_people
from services.api.kernel.auth import CurrentDataSpace, CurrentPrincipal, Principal
from services.api.kernel.db import transaction
from services.api.kernel.export_files import file_response, open_in_org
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
from services.api.kernel.ratelimit import questions_per_minute, within_quota
from services.api.kernel.sse import Event, event_stream
from services.api.kernel.sse import last_event_id as get_last_event_id
from services.api.modules.agent import turn_steps
from services.api.modules.agent.public import agent_names, asked_agent
from services.api.modules.audit import record_self_approval
from services.api.modules.eval.public import eval_set_accepts_items
from services.api.modules.inbox.public import EVENT_TYPE as HITL_REQUESTED
from services.api.modules.inbox.public import hitl_requested
from services.api.modules.qa import progress, review, scope
from services.api.modules.qa.answer_trust import answer_view
from services.api.modules.qa.questions import insert_question
from services.api.modules.qa.schemas import (
    AnswerView,
    EvalItemAccepted,
    ExportCreate,
    ExportList,
    ExportView,
    FeedbackCreate,
    FeedbackPatch,
    FeedbackToEval,
    FeedbackView,
    FiledPeriodView,
    JobAccepted,
    LineageFigure,
    LineageView,
    MemoryFactView,
    MetricVersionRef,
    MyFeedback,
    PlanAccepted,
    PlanPatch,
    PlanView,
    QueryRunRef,
    QuestionAccepted,
    QuestionAgent,
    QuestionCreate,
    QuestionStepsView,
    QuestionView,
    ReceiptFigureView,
    ReceiptView,
    ReplayCreate,
    ReplayView,
    TurnStepView,
)
from services.api.modules.workspace.public import session_readable

router = APIRouter()
ROLE = "svc_qa"
QUERY_ROLE = "svc_query"

IdPath = Annotated[uuid.UUID, Path(alias="id")]

# UC-01-03: a plan is edited once the question was understood and nothing runs on it.
PLAN_EDITABLE = frozenset({"clarifying", "answered", "refused", "failed"})
# UC-01-05: an open down or report is decided here; one in review opened an inbox request, which
# decides it (worker_agent/feedback_reviews.py); a decision is final.
FEEDBACK_DECISIONS = frozenset({"confirmed", "rejected"})
FEEDBACK_EVENTS = {
    "confirmed": "feedback.confirmed",
    "rejected": "feedback.rejected",
}
# The cause worker_agent/replay.py gives a replay the asker's rights refused (POLICY_DENIED).
REPLAY_DENIED = "policy_denied"
# UC-01-05 1a: three thumbs-down from different people in 7 days open a review.
DOWN_VOTES_FOR_REVIEW = review.DOWN_VOTES_FOR_REVIEW
DOWN_VOTE_WINDOW = review.DOWN_VOTE_WINDOW
# UC-01-06: above 10,000 rows an export waits for approval; above 1,000,000 it is refused (E1).
EXPORT_APPROVAL_ROWS = 10_000
EXPORT_MAX_ROWS = 1_000_000

# The SHA-256 the seal trigger takes (routines/qa.sql, qa.answer_receipt_guard), recomputed over
# the stored rows: same object, same key order, same text.
# The same digest the seal trigger stores (routines/qa.sql), computed with TimeZone pinned to UTC.
RECEIPT_HASH_SQL = text("SELECT qa.receipt_digest(r) FROM qa.answer_receipt r WHERE r.id = :id")


def _invalid(field: str, message: str) -> Problem:
    return Problem(
        422,
        "validation_failed",
        message,
        errors=[FieldError(field=field, code="invalid", message=message)],
    )


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


# ─── questions ───


async def _current_plan(session: Any, question_id: uuid.UUID) -> qa.Plan | None:
    plan: qa.Plan | None = await session.scalar(
        select(qa.Plan)
        .where(qa.Plan.question_id == question_id)
        .order_by(qa.Plan.version.desc())
        .limit(1)
    )
    return plan


async def _question_view(session: Any, question: qa.Question) -> QuestionView:
    plan = await _current_plan(session, question.id)
    answer_id = await session.scalar(
        select(qa.Answer.id)
        .where(qa.Answer.question_id == question.id)
        .order_by(qa.Answer.created_at.desc(), qa.Answer.id.desc())
        .limit(1)
    )
    view = QuestionView.model_validate(question)
    view.plan = PlanView.model_validate(plan) if plan else None
    view.answer_id = answer_id
    return view


async def _question(
    session: Any, question_id: uuid.UUID, principal: Principal, space: uuid.UUID
) -> qa.Question:
    question: qa.Question | None = await session.scalar(
        scope.questions_in(principal, space).where(qa.Question.id == question_id)
    )
    if question is None:
        raise Problem(404, "not_found", "Question not found.")
    return question


@router.post(
    "/v1/questions",
    status_code=202,
    response_model=QuestionAccepted,
    **endpoint("POST", "/v1/questions", operation_id="createQuestion"),
)
async def create_question(
    body: QuestionCreate,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    request: Request,
    response: Response,
) -> QuestionAccepted:
    await within_quota(
        request, "questions", f"{principal.org_id}:{principal.user_id}", questions_per_minute()
    )
    if body.workspace_id is not None:
        # A session holds a conversation from its first question: a follow-up stays where its
        # conversation is.
        if body.conversation_id is not None or body.parent_question_id is not None:
            raise _invalid("workspace_id", "A session takes a new conversation only.")
        if not await session_readable(principal, data_space, body.workspace_id):
            raise _invalid("workspace_id", "No such session in this Data Space.")
    asked = await asked_agent(principal, data_space, body.agent_id) if body.agent_id else None
    async with transaction(ROLE, principal) as session:
        conversation_id = body.conversation_id
        if body.parent_question_id is not None:
            # UC-01-04: a follow-up inherits from a question of one of the caller's conversations.
            parent = await session.scalar(
                scope.questions_in(principal, data_space).where(
                    qa.Question.id == body.parent_question_id,
                    qa.Conversation.user_id == principal.user_id,
                    qa.Conversation.deleted_at.is_(None),
                )
            )
            if parent is None:
                raise _invalid("parent_question_id", "No such question in this Data Space.")
            if conversation_id is not None and parent.conversation_id != conversation_id:
                raise _invalid(
                    "parent_question_id", "The parent question belongs to another conversation."
                )
            conversation_id = parent.conversation_id
        if conversation_id is not None:
            # FOR UPDATE: two questions sent at once into one conversation get distinct seq.
            conversation = await session.scalar(
                select(qa.Conversation)
                .where(
                    qa.Conversation.id == conversation_id,
                    qa.Conversation.org_id == principal.org_id,
                    qa.Conversation.user_id == principal.user_id,
                    qa.Conversation.data_space_id == data_space,
                    qa.Conversation.deleted_at.is_(None),
                )
                .with_for_update()
            )
            if conversation is None:
                raise _invalid("conversation_id", "No such conversation in this Data Space.")
        else:
            conversation = None
        question, conversation = await insert_question(
            session,
            principal,
            data_space,
            text=body.text,
            conversation=conversation,
            parent_question_id=body.parent_question_id,
            as_of=body.as_of,
            knowledge_mode=body.knowledge_mode,
            knowledge_at=body.knowledge_at,
            purpose=body.purpose,
            answer_depth=body.answer_depth,
            workspace_id=body.workspace_id,
            agent=asked,
        )
    response.headers["Location"] = f"/v1/questions/{question.id}"
    return QuestionAccepted(
        id=question.id,
        status="received",
        poll_after_ms=250,
        question_id=question.id,
        conversation_id=conversation.id,
        stream_url=f"/v1/questions/{question.id}/stream" if body.stream else None,
    )


@router.get(
    "/v1/questions/{id}",
    response_model=QuestionView,
    **endpoint("GET", "/v1/questions/{id}", operation_id="getQuestion"),
)
async def get_question(
    question_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> QuestionView:
    async with transaction(ROLE, principal) as session:
        question = await _question(session, question_id, principal, data_space)
        view = await _question_view(session, question)
    if question.agent_id is not None and question.agent_config_version is not None:
        names = await agent_names(principal, {question.agent_id})
        view.agent = QuestionAgent(
            id=question.agent_id,
            name=names.get(question.agent_id),
            config_version=question.agent_config_version,
        )
    return view


@router.post(
    "/v1/questions/{id}:cancel",
    status_code=202,
    response_model=JobAccepted,
    **endpoint("POST", "/v1/questions/{id}:cancel", operation_id="cancelQuestion"),
)
async def cancel_question(
    question_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
) -> JobAccepted:
    """Request cooperative cancellation without mutating the question from the API process."""
    async with transaction(ROLE, principal) as session:
        # Only the asker stops a turn: a member of the same Data Space can read it, not end it.
        question = await session.scalar(
            scope.questions_in(principal, data_space).where(
                qa.Question.id == question_id, qa.Conversation.user_id == principal.user_id
            )
        )
        if question is None:
            raise Problem(404, "not_found", "Question not found.")
        if question.status in scope.QUESTION_DONE:
            raise Problem(409, "invalid_state", "The question has already finished.")
    if not await progress.request_cancel(str(question_id)):
        raise Problem(
            503, "service_unavailable", "Question cancellation is temporarily unavailable."
        )
    response.headers["Location"] = f"/v1/questions/{question_id}"
    return JobAccepted(id=question_id, status="cancellation_requested", poll_after_ms=250)


def _stream_events(view: QuestionView, answer_kind: str | None) -> list[Event]:
    """The question's state as A1.6 events. Ids are plan_version * 10 + step, so they grow over
    the question's life (a plan edit starts a new decade) and Last-Event-ID resumes after the
    last one a client saw."""
    version = view.plan.version if view.plan else 0

    def event(step: int, name: str, data: dict[str, Any]) -> Event:
        return Event(str(version * 10 + step), name, scope.jsonable(data))

    events: list[Event] = []
    if view.plan is not None:
        events.append(event(1, "understood", {"plan": view.plan.model_dump()}))
    if view.status in ("received", "planning"):
        events.append(event(2, "progress", {"question_id": view.id, "status": view.status}))
    if view.status == "running":
        events.append(event(3, "progress", {"question_id": view.id, "status": view.status}))
    if view.status == "clarifying":
        events.append(
            event(4, "clarification", {"question_id": view.id, "answer_id": view.answer_id})
        )
    if view.status in ("answered", "refused") and view.answer_id is not None:
        events.append(event(5, "answer", {"answer_id": view.answer_id, "kind": answer_kind}))
    if view.status == "failed":
        events.append(event(6, "error", {"question_id": view.id, "status": view.status}))
    if view.status in scope.QUESTION_DONE:
        events.append(
            event(
                7,
                "done",
                {"question_id": view.id, "status": view.status, "answer_id": view.answer_id},
            )
        )
    return events


# Never served in a step, whatever wrote it: SQL is read at /v1/query-runs/{id}/sql, which checks
# view_detail and audits the read (worker turn_trace.WITHHELD_KEYS keeps it out at the source).
STEP_WITHHELD = frozenset({"sql", "sql_executed", "sql_generated", "compiled_sql"})


def _without_sql(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _without_sql(v) for k, v in value.items() if k not in STEP_WITHHELD}
    if isinstance(value, list):
        return [_without_sql(v) for v in value]
    return value


# agent_step.status → the timeline's status (turn_trace.STORED_STATUS, reversed).
STEP_STATUS = {"ok": "done", "error": "failed", "skipped": "skipped", "retried": "done"}


@router.get(
    "/v1/questions/{id}/steps",
    response_model=QuestionStepsView,
    **endpoint("GET", "/v1/questions/{id}/steps", operation_id="getQuestionSteps"),
)
async def get_question_steps(
    question_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> QuestionStepsView:
    """What the agent did on the question's latest turn. The steps hold its reading and the SQL it
    ran, so only the person who asked reads them (agent routes keep the same rule for the run)."""
    async with transaction(ROLE, principal) as session:
        owned = await session.scalar(
            scope.questions_in(principal, data_space).where(
                qa.Question.id == question_id, qa.Conversation.user_id == principal.user_id
            )
        )
        if owned is None:
            raise Problem(404, "not_found", "Question not found.")
    turn = await turn_steps(principal, question_id)
    if turn is None:
        return QuestionStepsView(question_id=question_id)
    duration = (
        int((turn.finished_at - turn.started_at).total_seconds() * 1000)
        if turn.finished_at and turn.started_at
        else None
    )
    steps = []
    for row in turn.steps:
        # turn_steps keeps only the steps whose output is an object with a `_view`.
        output = cast(dict[str, Any], row.output)
        view = output["_view"]
        steps.append(
            TurnStepView(
                step_id=str(view.get("step_id") or f"s{row.seq}"),
                seq=row.seq,
                action=row.name,
                title=str(view.get("title") or row.name),
                target=str(view.get("target") or ""),
                chips=list(view.get("chips") or []),
                status=STEP_STATUS.get(row.status, "done"),  # type: ignore[arg-type]
                started_at=row.started_at,
                duration_ms=row.duration_ms,
                detail=_without_sql(output.get("detail")),
                summary=row.summary,
                parent=view.get("parent"),
            )
        )
    return QuestionStepsView(
        question_id=question_id,
        run_id=turn.run_id,
        status=turn.status,
        duration_ms=duration,
        tokens=turn.tokens,
        steps=steps,
    )


@router.get(
    "/v1/questions/{id}/stream",
    **endpoint("GET", "/v1/questions/{id}/stream", operation_id="streamQuestion"),
)
async def stream_question(
    question_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    last_id: Annotated[str | None, Depends(get_last_event_id)],
) -> Response:
    redis_last_id = last_id if last_id and re.fullmatch(r"\d+-\d+", last_id) else None
    if last_id and redis_last_id is None and not last_id.isdigit():
        raise Problem(400, "invalid_request", "Last-Event-ID is not an id this stream sent.")
    try:
        after = int(last_id) if last_id and redis_last_id is None else -1
    except ValueError as exc:
        raise Problem(
            400, "invalid_request", "Last-Event-ID is not an id this stream sent."
        ) from exc
    async with transaction(ROLE, principal) as session:
        question = await _question(session, question_id, principal, data_space)
        view = await _question_view(session, question)
        kind = (
            await session.scalar(select(qa.Answer.kind).where(qa.Answer.id == view.answer_id))
            if view.answer_id
            else None
        )
        asker = await session.scalar(
            select(qa.Conversation.user_id).where(qa.Conversation.id == question.conversation_id)
        )
    # Redis is the live/replay path from worker-agent. The database snapshot remains the
    # fallback for a cold stream, Redis outage, or an older numeric Last-Event-ID.
    events = await progress.read(str(question_id), redis_last_id)
    if events and redis_last_id is None:
        # The plan is persisted in Postgres before worker progress is published. Keep
        # the A1.6 understood frame in the initial response; subsequent frames use the
        # Redis IDs so EventSource can resume directly from the worker stream.
        events = [e for e in _stream_events(view, kind) if e.event == "understood"] + events
    elif not events:
        events = [e for e in _stream_events(view, kind) if int(e.id) > after]
    if asker != principal.user_id:
        # The steps carry the question's reading and the tables it read: only the asker sees
        # them, here as at GET /v1/questions/{id}/steps; the agent's plan is a step too.
        events = [e for e in events if e.event not in ("activity", "plan")]

    async def produce() -> AsyncIterator[Event]:
        for item in events:
            yield item

    return event_stream(produce())


def _stamp_chips(
    chips: list[dict[str, Any]], previous: Any, editor: uuid.UUID
) -> list[dict[str, Any]]:
    """A3: every chip the user changed records that the user set it; unchanged chips keep
    their origin (default, own interpretation, earlier edit)."""

    def key(chip: Any) -> str:
        return json.dumps(chip, sort_keys=True, default=str)

    before = {key(c) for c in previous} if isinstance(previous, list) else set()
    return [
        chip if key(chip) in before else {**chip, "origin": "user", "edited_by": str(editor)}
        for chip in chips
    ]


# The chip kinds and fixed values the agent applies (worker_agent/agentic/edited.py read): any
# other chip would be refused there, after a new plan version had been written for nothing.
_CHIP_CHOICES = {
    "compare": {"previous_period", "same_period_last_year"},
    "grain": {"day", "week", "month", "quarter", "year"},
    "analysis": {"share_of_total", "running_total"},
}
_CHIP_KINDS = {"metric", "dimension", "filter", "period", *_CHIP_CHOICES}
# A period as the agent reads one (understand/packs/base.iso_answer): 2026, 2026-Q3, 2026-09,
# 2026-09-30, or a range of days 2026-09-01/2026-10-01.
_ISO_PERIOD = re.compile(
    r"\d{4}(?:-[Qq][1-4]|-\d{2}(?:-\d{2})?)?|\d{4}-\d{2}-\d{2}/\d{4}-\d{2}-\d{2}"
)


async def _check_chips(session: Any, data_space: uuid.UUID, chips: list[dict[str, Any]]) -> None:
    """AC-01-03-06: every chip names what the Data Space's context layer holds (an active metric,
    a dimension, an indexed member) or a value the agent knows; a free value, SQL included, is
    refused before the plan changes."""
    metrics = set(
        (
            await session.scalars(
                select(context.Metric.code).where(
                    context.Metric.data_space_id == data_space, context.Metric.status == "active"
                )
            )
        ).all()
    )
    dims = {
        code: dim_id
        for dim_id, code in (
            await session.execute(
                select(context.SemanticDimension.id, context.SemanticDimension.code).where(
                    context.SemanticDimension.data_space_id == data_space
                )
            )
        ).all()
    }
    for n, chip in enumerate(chips):
        kind, value = str(chip.get("kind", "")), str(chip.get("value", ""))
        field = f"chips[{n}]"
        if kind not in _CHIP_KINDS:
            raise _invalid(field, f"Unknown chip kind '{kind}'.")
        if kind == "metric" and value not in metrics:
            raise _invalid(field, "The metric is not an active metric of this Data Space.")
        if kind == "dimension" and value not in dims:
            raise _invalid(field, "The dimension is not in this Data Space.")
        if kind == "period" and not _ISO_PERIOD.fullmatch(value):
            raise _invalid(field, "A period is written 2026, 2026-Q3, 2026-09 or 2026-09-30.")
        if kind in _CHIP_CHOICES and value not in _CHIP_CHOICES[kind]:
            raise _invalid(field, f"'{kind}' takes one of {sorted(_CHIP_CHOICES[kind])}.")
        if kind == "filter":
            dim, _, member = value.partition("=")
            if dim not in dims or not member:
                raise _invalid(field, "A filter is written dimension=member of this Data Space.")
            indexed = set(
                (
                    await session.scalars(
                        select(context.ValueIndex.value_code).where(
                            context.ValueIndex.data_space_id == data_space,
                            context.ValueIndex.dimension_id == dims[dim],
                        )
                    )
                ).all()
            )
            # A dimension whose members were never indexed cannot be checked here; the worker
            # still reads the filter through its own layer.
            if indexed and member not in indexed:
                raise _invalid(field, "The member is not a value of that dimension.")


@router.patch(
    "/v1/questions/{id}/plan",
    status_code=202,
    response_model=PlanAccepted,
    **endpoint("PATCH", "/v1/questions/{id}/plan", operation_id="editQuestionPlan"),
)
async def edit_question_plan(
    body: PlanPatch,
    question_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    request: Request,
    response: Response,
) -> PlanAccepted:
    # An edited plan is answered again, at the cost of a question: it counts against the same quota.
    await within_quota(
        request, "questions", f"{principal.org_id}:{principal.user_id}", questions_per_minute()
    )
    async with transaction(ROLE, principal) as session:
        question = await session.scalar(
            scope.questions_in(principal, data_space)
            .where(qa.Question.id == question_id, qa.Conversation.user_id == principal.user_id)
            .with_for_update(of=qa.Question)
        )
        if question is None:
            raise Problem(404, "not_found", "Question not found.")
        current = await _current_plan(session, question.id)
        if current is None or question.status not in PLAN_EDITABLE:
            raise Problem(
                409,
                "invalid_state",
                f"The plan cannot be edited while the question is {question.status}.",
            )
        if body.base_version is not None and body.base_version != current.version:
            # AC-01-03-04 (OCC, invariant 11): the plan was edited since the caller read it; they
            # read the latest (GET /v1/questions/{id}) and edit that.
            raise Problem(
                409,
                "conflict",
                f"The plan is at version {current.version}, not {body.base_version}; read it again.",
            )
        await _check_chips(session, data_space, body.chips)
        # A new version; the worker re-plans its steps from the edited chips (UC-01-03 step 4).
        plan = qa.Plan(
            id=uuid7(),
            org_id=principal.org_id,
            question_id=question.id,
            version=current.version + 1,
            chips=_stamp_chips(body.chips, current.chips, principal.user_id),
            steps=[],
            edited_by_user=True,
            edit_note=body.edit_note,
        )
        session.add(plan)
        question.status = "planning"
        await session.flush()
        scope.emit(
            session,
            qa.Outbox,
            principal,
            aggregate_type="plan",
            aggregate_id=plan.id,
            event_type="plan.edited",
            payload={
                "plan_id": plan.id,
                "question_id": question.id,
                "version": plan.version,
                "previous_plan_id": current.id,
                "question_status": "planning",
                "edited_by": principal.user_id,
            },
        )
    response.headers["Location"] = f"/v1/questions/{question.id}"
    return PlanAccepted(id=question.id, status="planning", plan_id=plan.id, version=plan.version)


# ─── answers and lineage ───


def _reports_pending(answer_id: uuid.UUID, user_id: uuid.UUID) -> Select[tuple[int]]:
    """How many of this person's reports on the answer no one has decided yet."""
    return select(func.count()).where(
        qa.Feedback.answer_id == answer_id,
        qa.Feedback.user_id == user_id,
        qa.Feedback.rating == "wrong",
        qa.Feedback.status.in_(("open", "in_review")),
    )


async def _answer(
    session: Any,
    answer_id: uuid.UUID,
    principal: Principal,
    space: uuid.UUID,
    *,
    lock: bool = False,
) -> qa.Answer:
    stmt = scope.answers_in(principal, space).where(qa.Answer.id == answer_id)
    if lock:
        stmt = stmt.with_for_update(of=qa.Answer)
    answer: qa.Answer | None = await session.scalar(stmt)
    if answer is None:
        raise Problem(404, "not_found", "Answer not found.")
    return answer


@router.get(
    "/v1/answers/{id}",
    response_model=AnswerView,
    **endpoint("GET", "/v1/answers/{id}", operation_id="getAnswer"),
)
async def get_answer(
    answer_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> AnswerView:
    async with transaction(ROLE, principal) as session:
        answer = await _answer(session, answer_id, principal, data_space)
        reviewed = answer.id in await review.under_review(session, [answer.id])
        mine = await session.scalar(
            select(qa.Feedback)
            .where(
                qa.Feedback.answer_id == answer.id,
                qa.Feedback.user_id == principal.user_id,
                qa.Feedback.status != "superseded",
            )
            .order_by(qa.Feedback.created_at.desc(), qa.Feedback.id.desc())
            .limit(1)
        )
        my_feedback = MyFeedback.model_validate(mine) if mine is not None else None
        report_pending = await session.scalar(_reports_pending(answer.id, principal.user_id))
    return answer_view(answer, with_blocks=True).model_copy(
        update={
            "under_review": reviewed,
            "my_feedback": my_feedback,
            "my_report_pending": bool(report_pending),
        }
    )


def _figure_key(figure: dict[str, Any]) -> str | None:
    key = figure.get("figure_key") or figure.get("key") or figure.get("id")
    return str(key) if key is not None else None


def _figure_ref(figure: dict[str, Any], name: str) -> uuid.UUID | None:
    # G5.15: a figure carries its source as {query_run_id, row, col} or {compute_run_id, expr},
    # either flat or under "source".
    nested = figure.get("source")
    source: dict[str, Any] = nested if isinstance(nested, dict) else {}
    raw = figure.get(name) or source.get(name)
    try:
        return uuid.UUID(str(raw)) if raw else None
    except ValueError:
        return None


@router.get(
    "/v1/answers/{id}/lineage",
    response_model=LineageView,
    **endpoint("GET", "/v1/answers/{id}/lineage", operation_id="getAnswerLineage"),
)
async def get_answer_lineage(
    answer_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    figure: Annotated[str | None, Query(max_length=64)] = None,
) -> LineageView:
    async with transaction(ROLE, principal) as session:
        answer = await _answer(session, answer_id, principal, data_space)
        plan = await session.scalar(select(qa.Plan).where(qa.Plan.id == answer.plan_id))
        figures = [f for f in (answer.figures or []) if isinstance(f, dict)]
        if figure is not None:
            figures = [f for f in figures if _figure_key(f) == figure]
            if not figures:
                raise Problem(404, "not_found", "The answer has no such figure.")
        version_ids = {v for f in figures if (v := _figure_ref(f, "metric_version_id"))}
        versions = (
            {
                v.id: v
                for v in (
                    await session.scalars(
                        select(context.MetricVersion).where(
                            context.MetricVersion.id.in_(version_ids)
                        )
                    )
                ).all()
            }
            if version_ids
            else {}
        )
        # The newest certified version of each metric read, against the version each figure used.
        newest: dict[uuid.UUID, int] = {}
        if versions:
            newest = dict(
                (
                    await session.execute(
                        select(
                            context.MetricVersion.metric_id,
                            func.max(context.MetricVersion.version),
                        )
                        .where(
                            context.MetricVersion.metric_id.in_(
                                {v.metric_id for v in versions.values()}
                            ),
                            context.MetricVersion.status == "certified",
                        )
                        .group_by(context.MetricVersion.metric_id)
                    )
                )
                .tuples()
                .all()
            )
        receipt_figures: dict[str, Any] = {}
        receipt = await session.scalar(
            select(qa.AnswerReceipt).where(
                qa.AnswerReceipt.answer_id == answer.id, qa.AnswerReceipt.sealed_at.is_not(None)
            )
        )
        if receipt is not None:
            for row in (
                await session.scalars(
                    select(qa.AnswerReceiptFigure).where(
                        qa.AnswerReceiptFigure.receipt_id == receipt.id
                    )
                )
            ).all():
                receipt_figures[row.figure_key] = ReceiptFigureView.model_validate(row).model_dump(
                    mode="json"
                )
        # UC-01-02 postcondition: audit_log has a view_lineage row.
        scope.audit(
            session,
            qa.Outbox,
            principal,
            action="view_lineage",
            object_kind="answer",
            object_id=answer.id,
            after={"figure": figure},
        )
    run_ids = {r for f in figures if (r := _figure_ref(f, "query_run_id"))}
    runs: dict[uuid.UUID, query_models.QueryRun] = {}
    if run_ids:
        async with transaction(QUERY_ROLE, principal) as session:
            for run in (
                await session.scalars(
                    select(query_models.QueryRun).where(
                        query_models.QueryRun.id.in_(run_ids),
                        query_models.QueryRun.org_id == principal.org_id,
                        query_models.QueryRun.data_space_id == data_space,
                    )
                )
            ).all():
                runs[run.id] = run
    items = []
    for f in figures:
        version_ref = _figure_ref(f, "metric_version_id")
        run_ref = _figure_ref(f, "query_run_id")
        version = versions.get(version_ref) if version_ref else None
        figure_run = runs.get(run_ref) if run_ref else None
        key = _figure_key(f)
        items.append(
            LineageFigure(
                figure_key=key,
                figure=f,
                metric_version=MetricVersionRef.model_validate(version, from_attributes=True)
                if version
                else None,
                query_run=QueryRunRef.model_validate(figure_run, from_attributes=True)
                if figure_run
                else None,
                compute_run_id=_figure_ref(f, "compute_run_id"),
                receipt_figure=receipt_figures.get(key) if key else None,
                newer_version=newest.get(version.metric_id)
                if version and newest.get(version.metric_id, 0) > version.version
                else None,
            )
        )
    return LineageView(
        answer_id=answer.id,
        lineage_hash=answer.lineage_hash,
        plan=PlanView.model_validate(plan) if plan else None,
        figures=items,
    )


# ─── feedback ───


@router.post(
    "/v1/answers/{id}/feedback",
    status_code=201,
    response_model=FeedbackView,
    **endpoint("POST", "/v1/answers/{id}/feedback", operation_id="createAnswerFeedback"),
)
async def create_feedback(
    body: FeedbackCreate,
    answer_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> FeedbackView:
    async with transaction(ROLE, principal) as session:
        # Locked so concurrent thumbs-down are counted one after the other (UC-01-05 1a).
        answer = await _answer(session, answer_id, principal, data_space, lock=True)
        last_decision = (
            select(func.max(qa.Feedback.decided_at))
            .where(qa.Feedback.answer_id == answer.id, qa.Feedback.rating == "down")
            .scalar_subquery()
        )
        # A round counts the undecided downs since the last one was decided: those before it were
        # the round its reviewer settled.
        downs = select(func.count()).where(
            qa.Feedback.answer_id == answer.id,
            qa.Feedback.rating == "down",
            qa.Feedback.status.in_(("open", "in_review")),
            qa.Feedback.created_at > func.now() - DOWN_VOTE_WINDOW,
            or_(last_decision.is_(None), qa.Feedback.created_at > last_decision),
        )
        already: int | None = 0
        reviewing: int | None = 0
        if body.rating == "wrong" and await session.scalar(
            _reports_pending(answer.id, principal.user_id)
        ):
            raise Problem(
                409,
                "invalid_state",
                "You already reported this answer; the report waits for its reviewer.",
            )
        if body.rating == "down":
            # Read before this vote replaces the voter's own: a repeat down is no new voter, and
            # while the vote that reached the threshold is in review no second review opens.
            already = await session.scalar(downs.where(qa.Feedback.user_id == principal.user_id))
            reviewing = await session.scalar(
                select(func.count()).where(
                    qa.Feedback.answer_id == answer.id,
                    qa.Feedback.rating == "down",
                    qa.Feedback.status == "in_review",
                )
            )
        # One open vote per person (feedback_answer_id_user_id_key), and a report replaces it too:
        # a person counts once. A vote in review or decided stays for its reviewer, as does a report.
        await session.execute(
            update(qa.Feedback)
            .where(
                qa.Feedback.answer_id == answer.id,
                qa.Feedback.user_id == principal.user_id,
                qa.Feedback.rating.in_(("up", "down")),
                qa.Feedback.status == "open",
            )
            .values(status="superseded", updated_by=principal.user_id, updated_at=func.now())
        )
        feedback = qa.Feedback(
            id=uuid7(),
            org_id=principal.org_id,
            answer_id=answer.id,
            user_id=principal.user_id,
            created_by=principal.user_id,
            updated_by=principal.user_id,
            status="open",
            **body.model_dump(),
        )
        session.add(feedback)
        await session.flush()
        trigger = None
        if body.rating == "wrong":
            trigger = "reported_wrong"
        elif body.rating == "down":
            voters = await session.scalar(
                downs.with_only_columns(func.count(func.distinct(qa.Feedback.user_id)))
            )
            # Exactly at the threshold, and only from a new voter: one review, not one per vote.
            if voters == DOWN_VOTES_FOR_REVIEW and not already and not reviewing:
                trigger = "down_votes"
        if body.rating == "up" and answer.kind == "data" and answer.plan_id is not None:
            plan = await session.get(qa.Plan, answer.plan_id)
            steps = plan.steps if plan is not None and isinstance(plan.steps, dict) else {}
            # R1-08: a liked answer from SQL the model wrote is proposed as a verified query;
            # worker-agent drafts the example, its checker runs it, the steward approves it.
            if steps.get("path") == "exploratory_sql":
                scope.emit(
                    session,
                    qa.Outbox,
                    principal,
                    aggregate_type="feedback",
                    aggregate_id=feedback.id,
                    event_type="feedback.liked",
                    payload={
                        "feedback_id": feedback.id,
                        "answer_id": answer.id,
                        "question_id": answer.question_id,
                        "data_space_id": data_space,
                        "user_id": principal.user_id,
                    },
                )
        if trigger is not None:
            # The row the review decides: in review, so a change of mind never supersedes it.
            feedback.status = "in_review"
            await session.flush()
            # §9.3: Inbox opens the review request for the Data Space's steward.
            scope.emit(
                session,
                qa.Outbox,
                principal,
                aggregate_type="feedback",
                aggregate_id=feedback.id,
                event_type="feedback.reported",
                payload={
                    "feedback_id": feedback.id,
                    "answer_id": answer.id,
                    "question_id": answer.question_id,
                    "data_space_id": data_space,
                    "reporter_id": principal.user_id,
                    "rating": body.rating,
                    "error_kind": body.error_kind,
                    "trigger": trigger,
                    "status": feedback.status,
                },
            )
            await _review_request(session, principal, data_space, feedback, trigger)
        await session.refresh(feedback)
    return FeedbackView.model_validate(feedback)


# AC-01-05-05: who reviews a reported answer when the Data Space's steward may not read all of
# its data; a holder of this capability in the Data Space, the steward excluded.
ESCALATE_TO = "admin_data"


async def _review_request(
    session: Any,
    principal: Principal,
    data_space: uuid.UUID,
    feedback: qa.Feedback,
    trigger: str,
) -> None:
    """§9.3, AC-01-05-01: the review of a reported answer opens in the inbox for the Data Space's
    steward; one who may not read all of its data passes it up (AC-01-05-05). The reporter never
    reviews their own report (BR-62)."""
    space = await session.get(org_models.DataSpace, data_space)
    steward = space.steward_id if space is not None else None
    excluded = [principal.user_id]
    assignee: dict[str, Any] = {"assignee_capability": ESCALATE_TO}
    if steward is not None and steward != principal.user_id:
        if await review.restricted(session, data_space, steward):
            excluded.append(steward)
        else:
            assignee = {"assignee_id": steward}
    scope.emit(
        session,
        qa.Outbox,
        principal,
        aggregate_type="feedback",
        aggregate_id=feedback.id,
        event_type=HITL_REQUESTED,
        payload=hitl_requested(
            hitl_request_id=uuid7(),
            data_space_id=data_space,
            kind="data_review",
            risk="medium",
            title="Câu trả lời bị báo sai"
            if trigger == "reported_wrong"
            else "Câu trả lời nhận nhiều đánh giá không tốt",
            source_service="qa",
            source_ref=feedback.id,
            subject=("feedback", feedback.id),
            created_by=principal.user_id,
            # The value the reporter thinks is right stays on the feedback, read with its rights.
            context={
                "feedback_id": str(feedback.id),
                "answer_id": str(feedback.answer_id),
                "error_kind": feedback.error_kind,
                "trigger": trigger,
            },
            excluded_approver_ids=excluded,
            **assignee,
        ),
    )


async def _feedback(
    session: Any, feedback_id: uuid.UUID, principal: Principal, space: uuid.UUID
) -> qa.Feedback:
    feedback: qa.Feedback | None = await session.scalar(
        scope.feedback_in(principal, space)
        .where(qa.Feedback.id == feedback_id)
        .with_for_update(of=qa.Feedback)
    )
    if feedback is None:
        raise Problem(404, "not_found", "Feedback not found.")
    return feedback


def _decided_by_reporter(principal: Principal, feedback: qa.Feedback) -> bool:
    """BR-62: the reporter does not decide their own feedback unless the org allows it."""
    return two_people(
        principal,
        feedback.user_id,
        message="The reporter of a feedback does not decide it"
        " unless the organisation allows self-approval.",
    )


@router.patch(
    "/v1/feedback/{id}",
    response_model=FeedbackView,
    **endpoint("PATCH", "/v1/feedback/{id}", operation_id="reviewFeedback"),
)
async def review_feedback(
    body: FeedbackPatch,
    feedback_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> FeedbackView:
    async with transaction(ROLE, principal) as session:
        feedback = await _feedback(session, feedback_id, principal, data_space)
        if feedback.status == "in_review":
            raise Problem(
                409,
                "invalid_state",
                "This feedback opened a review request: decide it there, in the inbox.",
            )
        if feedback.rating == "up":
            raise Problem(409, "invalid_state", "A thumbs-up is not reviewed.")
        if feedback.status != "open" or body.status not in FEEDBACK_DECISIONS:
            raise Problem(
                409,
                "invalid_state",
                f"Feedback in status {feedback.status} cannot become {body.status}.",
            )
        by_reporter = _decided_by_reporter(principal, feedback)
        feedback.status = body.status
        if body.reason is not None:
            feedback.reason = body.reason
        feedback.reviewer_id = principal.user_id
        feedback.decided_at = func.now()
        feedback.updated_by = principal.user_id
        feedback.updated_at = func.now()
        await session.flush()
        scope.emit(
            session,
            qa.Outbox,
            principal,
            aggregate_type="feedback",
            aggregate_id=feedback.id,
            event_type=FEEDBACK_EVENTS[body.status],
            payload={
                "feedback_id": feedback.id,
                "answer_id": feedback.answer_id,
                "data_space_id": data_space,
                "reporter_id": feedback.user_id,
                "reviewer_id": principal.user_id,
                "status": body.status,
            },
        )
        if by_reporter:
            await record_self_approval(
                principal, step="feedback.review", object_kind="feedback", object_id=feedback.id
            )
        await session.refresh(feedback)
    return FeedbackView.model_validate(feedback)


@router.post(
    "/v1/feedback/{id}:to-eval",
    status_code=202,
    response_model=EvalItemAccepted,
    **endpoint("POST", "/v1/feedback/{id}:to-eval", operation_id="sendFeedbackToEval"),
)
async def send_feedback_to_eval(
    body: FeedbackToEval,
    feedback_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> EvalItemAccepted:
    # The event makes the Eval service add an item to this set: a set of another Data Space would
    # carry this Data Space's question and answer into it.
    if not await eval_set_accepts_items(principal, data_space, body.eval_set_id):
        raise _invalid("eval_set_id", "No open eval set with this id in this Data Space.")
    async with transaction(ROLE, principal) as session:
        feedback = await _feedback(session, feedback_id, principal, data_space)
        if feedback.status != "confirmed":
            raise Problem(409, "invalid_state", "Only confirmed feedback goes into an eval set.")
        if feedback.eval_item_id is not None:
            raise Problem(409, "invalid_state", "This feedback is already in an eval set.")
        by_reporter = _decided_by_reporter(principal, feedback)
        expected = body.expected if body.expected is not None else feedback.expected_value
        if expected in (None, "") and body.expected_action == "answer":
            raise _invalid("expected", "An answer needs its expected value.")
        # The eval item lives in schema eval (D1.2): the Eval service creates it from the event,
        # with the id reserved here so the feedback points at it from now on (BR-83).
        item_id = uuid7()
        feedback.eval_item_id = item_id
        feedback.updated_by = principal.user_id
        feedback.updated_at = func.now()
        asked = (
            await session.execute(
                select(qa.Answer.question_id, qa.Answer.plan_id, qa.Question.conversation_id)
                .join(qa.Question, qa.Question.id == qa.Answer.question_id)
                .where(qa.Answer.id == feedback.answer_id)
            )
        ).one()
        scope.emit(
            session,
            qa.Outbox,
            principal,
            aggregate_type="feedback",
            aggregate_id=feedback.id,
            event_type="feedback.sent_to_eval",
            payload={
                "feedback_id": feedback.id,
                "eval_item_id": item_id,
                "eval_set_id": body.eval_set_id,
                "answer_id": feedback.answer_id,
                "question_id": asked.question_id,
                "conversation_id": asked.conversation_id,
                "plan_id": asked.plan_id,
                "expected": expected,
                "expected_action": body.expected_action,
                "data_space_id": data_space,
                "requested_by": principal.user_id,
            },
        )
        if by_reporter:
            await record_self_approval(
                principal, step="feedback.to_eval", object_kind="feedback", object_id=feedback.id
            )
    return EvalItemAccepted(
        id=item_id, status="requested", feedback_id=feedback.id, eval_set_id=body.eval_set_id
    )


# ─── exports ───


async def _answer_row_count(principal: Principal, space: uuid.UUID, figures: Any) -> int | None:
    run_ids = {
        r for f in (figures or []) if isinstance(f, dict) and (r := _figure_ref(f, "query_run_id"))
    }
    if not run_ids:
        return None
    async with transaction(QUERY_ROLE, principal) as session:
        count: int | None = await session.scalar(
            select(func.max(query_models.QueryRun.row_count)).where(
                query_models.QueryRun.id.in_(run_ids),
                query_models.QueryRun.org_id == principal.org_id,
                query_models.QueryRun.data_space_id == space,
            )
        )
    return count


@router.post(
    "/v1/answers/{id}/exports",
    status_code=202,
    response_model=JobAccepted,
    **endpoint("POST", "/v1/answers/{id}/exports", operation_id="createAnswerExport"),
)
async def create_answer_export(
    body: ExportCreate,
    answer_id: IdPath,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
) -> JobAccepted:
    async with transaction(ROLE, principal) as session:
        answer = await _answer(session, answer_id, principal, data_space)
    row_count = await _answer_row_count(principal, data_space, answer.figures)
    if row_count is not None and row_count > EXPORT_MAX_ROWS:
        raise Problem(
            422,
            "business_rule_violated",
            f"The result has {row_count} rows, more than a file export allows ({EXPORT_MAX_ROWS}); "
            "save it as a derived table instead (UC-01-06 E1).",
        )
    # UC-01-06 2a: detail rows may carry personal data and large results exceed the export
    # policy, so both wait for an approval request (Inbox creates it from the event).
    needs_approval = body.include_detail_rows or (row_count or 0) > EXPORT_APPROVAL_ROWS
    status = "waiting_approval" if needs_approval else "queued"
    async with transaction(ROLE, principal) as session:
        export = qa.ExportJob(
            id=uuid7(),
            org_id=principal.org_id,
            answer_id=answer.id,
            requested_by=principal.user_id,
            format=body.format,
            include_detail_rows=body.include_detail_rows,
            row_count=row_count,
            status=status,
        )
        session.add(export)
        await session.flush()
        scope.emit(
            session,
            qa.Outbox,
            principal,
            aggregate_type="export_job",
            aggregate_id=export.id,
            event_type="export_job.requested",
            payload={
                "export_job_id": export.id,
                "answer_id": answer.id,
                "data_space_id": data_space,
                "requested_by": principal.user_id,
                "format": body.format,
                "include_detail_rows": body.include_detail_rows,
                "row_count": row_count,
                "status": status,
            },
        )
    response.headers["Location"] = f"/v1/exports/{export.id}"
    return JobAccepted(id=export.id, status=status)


def _export_view(export: qa.ExportJob) -> ExportView:
    view = ExportView.model_validate(export)
    if export.expires_at is not None and export.expires_at <= _now():
        view.status = "expired"
    return view


# Newest first; the turn's Tệp tab shows at most this many of the caller's own exports.
EXPORT_LIST_LIMIT = 20


@router.get(
    "/v1/answers/{id}/exports",
    response_model=ExportList,
    **endpoint("GET", "/v1/answers/{id}/exports", operation_id="listAnswerExports"),
)
async def list_answer_exports(
    answer_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> ExportList:
    async with transaction(ROLE, principal) as session:
        await _answer(session, answer_id, principal, data_space)
        rows = await session.scalars(
            scope.exports_in(principal, data_space)
            .where(
                qa.ExportJob.answer_id == answer_id,
                qa.ExportJob.requested_by == principal.user_id,
            )
            .order_by(qa.ExportJob.created_at.desc(), qa.ExportJob.id.desc())
            .limit(EXPORT_LIST_LIMIT)
        )
        # The file is fetched from GET /v1/exports/{id}/file, which audits each download.
        return ExportList(items=[_export_view(row) for row in rows])


async def _own_export(
    session: Any, export_id: uuid.UUID, principal: Principal, data_space: uuid.UUID
) -> qa.ExportJob:
    # BR-86: only the person who exported sees the job or fetches the file.
    export: qa.ExportJob | None = await session.scalar(
        scope.exports_in(principal, data_space).where(
            qa.ExportJob.id == export_id, qa.ExportJob.requested_by == principal.user_id
        )
    )
    if export is None:
        raise Problem(404, "not_found", "Export not found.")
    return export


@router.get(
    "/v1/exports/{id}",
    response_model=ExportView,
    **endpoint("GET", "/v1/exports/{id}", operation_id="getExport"),
)
async def get_export(
    export_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> ExportView:
    async with transaction(ROLE, principal) as session:
        view = _export_view(await _own_export(session, export_id, principal, data_space))
    if view.status == "expired":
        raise Problem(410, "gone", "The export has expired (BR-86).")
    return view


@router.get(
    "/v1/exports/{id}/file",
    response_class=StreamingResponse,
    **endpoint("GET", "/v1/exports/{id}/file", operation_id="downloadExport"),
)
async def download_export(
    export_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace, request: Request
) -> StreamingResponse:
    async with transaction(ROLE, principal) as session:
        export = await _own_export(session, export_id, principal, data_space)
        status = _export_view(export).status
        if status == "expired":
            raise Problem(410, "gone", "The export has expired (BR-86).")
        if status != "ready":
            raise Problem(409, "conflict", f"The export is {status}, not ready.")
        # AC-01-06-05: every download is in the audit log; one whose file does not open is not.
        scope.audit(
            session,
            qa.Outbox,
            principal,
            action="export.downloaded",
            object_kind="export_job",
            object_id=export.id,
            after={"format": export.format, "row_count": export.row_count},
        )
        chunks = await open_in_org(request, principal.org_id, export.object_key)
    return file_response(chunks, str(export.object_key))


# ─── receipts and replays ───


def _receipt_lookup(principal: Principal, space: uuid.UUID, ref: str) -> Any:
    # A1.1: a resource with a business code takes the code or the id in its path.
    stmt = scope.receipts_in(principal, space)
    try:
        return stmt.where(qa.AnswerReceipt.id == uuid.UUID(ref))
    except ValueError:
        return stmt.where(qa.AnswerReceipt.receipt_no == ref)


def figure_order(key: str) -> list[Any]:
    """F2 before F10: figure keys sorted as text listed F1, F10, F11, F2 on the receipt."""
    return [(0, int(part)) if part.isdigit() else (1, part) for part in re.split(r"(\d+)", key)]


async def _receipt_view(session: Any, receipt: qa.AnswerReceipt) -> ReceiptView:
    figures = sorted(
        (
            await session.scalars(
                select(qa.AnswerReceiptFigure).where(
                    qa.AnswerReceiptFigure.receipt_id == receipt.id
                )
            )
        ).all(),
        key=lambda f: figure_order(f.figure_key),
    )
    view = ReceiptView.model_validate(receipt)
    view.figures = [ReceiptFigureView.model_validate(f) for f in figures]
    return view


async def _filed_periods(
    principal: Principal, space: uuid.UUID, figures: list[ReceiptFigureView]
) -> list[FiledPeriodView]:
    # svc_qa does not read query runs; svc_query reads them and the period closes they name.
    run_ids = {f.query_run_id for f in figures if f.query_run_id}
    if not run_ids:
        return []
    close = period_models.PeriodClose
    async with transaction(QUERY_ROLE, principal) as session:
        rows = (
            await session.execute(
                select(close.period_label, close.business_date, close.version)
                .join(query_models.QueryRun, query_models.QueryRun.period_close_id == close.id)
                .where(
                    query_models.QueryRun.id.in_(run_ids),
                    query_models.QueryRun.data_space_id == space,
                )
                .distinct()
                .order_by(close.business_date, close.version)
            )
        ).all()
    return [FiledPeriodView(period_label=r[0], business_date=r[1], version=r[2]) for r in rows]


@router.get(
    "/v1/answers/{id}/receipt",
    response_model=ReceiptView,
    **endpoint("GET", "/v1/answers/{id}/receipt", operation_id="getAnswerReceipt"),
)
async def get_answer_receipt(
    answer_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> ReceiptView:
    async with transaction(ROLE, principal) as session:
        # BR-176: a receipt is shown once sealed; an answer without numbers has none (404, A3).
        receipt = await session.scalar(
            scope.receipts_in(principal, data_space).where(
                qa.AnswerReceipt.answer_id == answer_id, qa.AnswerReceipt.sealed_at.is_not(None)
            )
        )
        if receipt is None:
            raise Problem(404, "not_found", "This answer has no receipt.")
        view = await _receipt_view(session, receipt)
    view.filed_periods = await _filed_periods(principal, data_space, view.figures)
    return view


@router.get(
    "/v1/receipts/{receipt_no}",
    response_model=ReceiptView,
    **endpoint("GET", "/v1/receipts/{receipt_no}", operation_id="getReceipt"),
)
async def get_receipt(
    receipt_no: Annotated[str, Path(max_length=64)],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    verify: bool = False,
) -> ReceiptView:
    async with transaction(ROLE, principal) as session:
        receipt = await session.scalar(
            _receipt_lookup(principal, data_space, receipt_no).where(
                qa.AnswerReceipt.sealed_at.is_not(None)
            )
        )
        if receipt is None:
            raise Problem(404, "not_found", "Receipt not found.")
        view = await _receipt_view(session, receipt)
        if verify:
            recomputed = await session.scalar(RECEIPT_HASH_SQL, {"id": receipt.id})
            view.hash_match = recomputed == receipt.receipt_sha256
            if not view.hash_match:
                # A3: a mismatch is a security event; Audit records it from this event. Written
                # before the 409 so the refusal does not roll it back.
                scope.emit(
                    session,
                    qa.Outbox,
                    principal,
                    aggregate_type="answer_receipt",
                    aggregate_id=receipt.id,
                    event_type="qa.receipt.hash_mismatch",
                    payload={
                        "receipt_id": receipt.id,
                        "receipt_no": receipt.receipt_no,
                        "answer_id": receipt.answer_id,
                        "verified_by": principal.user_id,
                    },
                )
    if view.hash_match is False:
        raise Problem(
            409, "conflict", "The receipt does not match its SHA-256 (hash_match = false)."
        )
    view.filed_periods = await _filed_periods(principal, data_space, view.figures)
    return view


@router.post(
    "/v1/receipts/{id}:replay",
    status_code=202,
    response_model=JobAccepted,
    **endpoint("POST", "/v1/receipts/{id}:replay", operation_id="createReceiptReplay"),
)
async def create_receipt_replay(
    body: ReplayCreate,
    receipt_ref: Annotated[str, Path(alias="id", max_length=64)],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
) -> JobAccepted:
    async with transaction(ROLE, principal) as session:
        receipt = await session.scalar(_receipt_lookup(principal, data_space, receipt_ref))
        if receipt is None:
            raise Problem(404, "not_found", "Receipt not found.")
        if receipt.sealed_at is None:
            raise Problem(409, "invalid_state", "The receipt is not sealed yet.")
        if receipt.retain_until < _now().date():
            raise Problem(410, "gone", "The receipt is past its retention date.")
        # The insert trigger requests the receipt.replay audit row (routines/qa.sql).
        replay = qa.ReceiptReplay(
            id=uuid7(),
            org_id=principal.org_id,
            receipt_id=receipt.id,
            requested_by=principal.user_id,
            reason=body.reason,
            mode=body.mode,
            compiler_version_used=receipt.compiler_version,
            status="running",
        )
        session.add(replay)
        await session.flush()
        # BR-177: the worker re-runs the stored plan with the caller's rights and
        # knowledge_at = answered_at.
        scope.emit(
            session,
            qa.Outbox,
            principal,
            aggregate_type="receipt_replay",
            aggregate_id=replay.id,
            event_type="receipt_replay.requested",
            payload={
                "replay_id": replay.id,
                "receipt_id": receipt.id,
                "answer_id": receipt.answer_id,
                "plan_id": receipt.plan_id,
                "data_space_id": data_space,
                "requested_by": principal.user_id,
                "mode": body.mode,
                "knowledge_mode": "at",
                "knowledge_at": receipt.answered_at,
                "compiler_version": receipt.compiler_version,
                "status": "running",
            },
        )
    response.headers["Location"] = f"/v1/receipt-replays/{replay.id}"
    return JobAccepted(id=replay.id, status="running", poll_after_ms=2000)


@router.get(
    "/v1/receipt-replays/{id}",
    response_model=ReplayView,
    **endpoint("GET", "/v1/receipt-replays/{id}", operation_id="getReceiptReplay"),
)
async def get_receipt_replay(
    replay_id: IdPath, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> ReplayView:
    async with transaction(ROLE, principal) as session:
        replay = await session.scalar(
            scope.replays_in(principal, data_space).where(qa.ReceiptReplay.id == replay_id)
        )
    if replay is None:
        raise Problem(404, "not_found", "Receipt replay not found.")
    if replay.status == "failed" and replay.cause_summary == REPLAY_DENIED:
        # AC-01-07-06: the caller may no longer read what the figures were read from; the replay
        # kept none of them (worker_agent/replay.py), and none is said here.
        raise Problem(
            403, "policy_denied", "You may no longer read the data this receipt was read from."
        )
    return ReplayView.model_validate(replay)


# ---------------------------------------------------------------- what the agent remembers (AN-07)
#
# After an answered turn the agent keeps what the person said that should last (a preference, a
# definition they use, a correction; worker_agent/agentic/memory.py) and recalls it on their next
# questions. The person sees what it kept, in this Data Space, and makes it forget any of it: a
# memory nobody can read back is one nobody can correct. Only their own rows, by construction.


@router.get(
    "/v1/me/memories",
    response_model=Page[MemoryFactView],
    **endpoint("GET", "/v1/me/memories", operation_id="listMyMemories"),
)
async def list_my_memories(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[Order, Depends(order_by("last_seen_at", default="last_seen_at desc"))],
) -> Page[MemoryFactView]:
    query = select(qa.MemoryFact).where(
        qa.MemoryFact.org_id == principal.org_id,
        qa.MemoryFact.data_space_id == data_space,
        qa.MemoryFact.user_id == principal.user_id,
        qa.MemoryFact.status == "active",
    )
    async with transaction(ROLE, principal) as session:
        query = keyset(
            query,
            columns={"last_seen_at": qa.MemoryFact.last_seen_at},
            tiebreak=qa.MemoryFact.id,
            order=order,
            page=page,
        )
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
    return Page(items=[MemoryFactView.model_validate(r) for r in rows], next_page_token=token)


@router.delete(
    "/v1/me/memories/{id}",
    status_code=204,
    response_class=Response,
    **endpoint("DELETE", "/v1/me/memories/{id}", operation_id="forgetMyMemory"),
)
async def forget_my_memory(
    memory_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> Response:
    async with transaction(ROLE, principal) as session:
        row = await session.scalar(
            select(qa.MemoryFact)
            .where(
                qa.MemoryFact.id == memory_id,
                qa.MemoryFact.org_id == principal.org_id,
                qa.MemoryFact.data_space_id == data_space,
                qa.MemoryFact.user_id == principal.user_id,
            )
            .with_for_update()
        )
        if row is None:
            raise Problem(404, "not_found", "Memory not found.")
        await session.delete(row)
    return Response(status_code=204)

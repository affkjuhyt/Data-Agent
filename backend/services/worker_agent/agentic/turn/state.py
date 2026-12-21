"""The turn's state, its limits and the replies the models give, and what any node stores:
the plan row and a turn that ends before its context is made (`_end_with`)."""

from __future__ import annotations

import datetime
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import func, select

from libs.contracts.v1 import trust as answer_trust
from libs.contracts.v1.errors import ErrorCode, Refusal
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import qa
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import (
    clarify_policy,
)
from services.worker_agent.agentic import budget as agent_budget
from services.worker_agent.agentic import data_elements as space_data_elements
from services.worker_agent.agentic import edited as edits
from services.worker_agent.agentic import glossary as space_glossary
from services.worker_agent.agentic import (
    memory,
    signals,
    stream_contract,
)
from services.worker_agent.agentic import notes as space_notes
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.tools import Clarify, ToolContext, ToolResult
from services.worker_agent.llm import Gateway
from services.worker_agent.progress import publish
from services.worker_agent.understand.slots import ConversationSlots

logger = logging.getLogger(__name__)


ROLE = "svc_qa"
AGENT_NAME = "Agent Phân tích"
MAX_REPLANS = 4
MAX_REVIEWS = 1
MAX_STEP_RUNS = 24
HISTORY_TURNS = 5
# How many of the metrics a question most likely reads are probed for their data range.
# Four, where two left the metric the question reads unprobed while another's range was shown
# (DS-AW 02/12/2026: the call centre's 05/2014 read as having no data); quality over latency.
COVERAGE_METRICS = 4
# How many times compose sends a gate's reason back to the replanner before the turn refuses. One
# was spent on a first miss (no figure yet) and a later dropped filter refused at once (DS-AW
# wave 1, "Trade Sales"); quality over latency (02/12/2026).
MAX_GATE_RETRIES = 3
# How many of the space's approved queries the planner is shown (R1-08), newest first.
MAX_VERIFIED = 20
# The timeline's action for a tool whose name the governed path already uses for another step.
ACTION_OF = {"analyze": "run_python"}


class ExecutorReply(BaseModel):
    args: dict[str, Any] = Field(default_factory=dict)


class ArgsCheck(BaseModel):
    """A step's arguments as the model checked them (_check_args)."""

    args: dict[str, Any] = Field(default_factory=dict)


class ScopeCheck(BaseModel):
    """What the model reads of the question against the catalogue (_check_scope): the metrics of
    the quantity it asks, whether it says which, the reads it does not ask."""

    measures: list[str] = Field(default_factory=list)
    scope_said: bool = True
    extra: list[str] = Field(default_factory=list)
    clarification: str | None = None
    options: list[str] = Field(default_factory=list)


class ReviewReply(BaseModel):
    enough: bool = True
    reason: str = ""
    steps: list[p.PlanStep] = Field(default_factory=list)


@dataclass
class State:
    event: Event
    question_id: uuid.UUID
    model: Gateway
    ctx: ToolContext | None = None
    conversation_id: uuid.UUID | None = None
    history: str = ""
    slots: str = ""
    # The turn before's slots, which a follow-up's read contract inherits from (read_contract).
    previous: ConversationSlots | None = None
    # The filters the plan's first metric read set, before any check rewrote them: the members
    # the read contract holds the answer to.
    declared: dict[str, list[str]] | None = None
    # The read contract sent the turn back once; after that the answer says what it read.
    contract_rechecked: bool = False
    plan: p.Plan | None = None
    replans: int = 0
    reviews: int = 0
    step_runs: int = 0
    failed: p.PlanStep | None = None
    clarify: Clarify | None = None
    refused: str | None = None
    # The code of the refusal the turn ends with (persist): NO_DATA_FOR_PERIOD when nothing was
    # found, the gate's own, TOOL_UNAVAILABLE for a model that is down, the planner's decline.
    refusal_code: ErrorCode | None = None
    # The turn could not be run (the model is down, the plan never validated): stored "failed".
    failed_turn: bool = False
    # Nothing to store: the question is gone or already handled, or a refusal was stored already.
    ended: bool = False
    composition: list[dict[str, Any]] = field(default_factory=list)
    headline: str = ""
    dropped_sentences: int = 0
    # AL-08: sentences that worded a cause outside a hypothesis, dropped before the answer was
    # stored (libs/language/causal.py).
    dropped_causes: int = 0
    # AC-05-04-04: sentences citing a document passage no quote of the reporter's was found in.
    unbacked: int = 0
    # The sentences the answer's blocks already say (verify.unsaid): one is said once.
    said: set[str] = field(default_factory=set)
    # A model call of the turn found no model (an executor, a replan, the review, the reporter):
    # an answer left with nothing to stand on is then TOOL_UNAVAILABLE, not the space's fault.
    model_lost: bool = False
    # Tools that said they are down this turn (the sandbox unreachable): a later step of one fails
    # at once with the same reason instead of calling it again (_run_step).
    down: dict[str, ToolResult] = field(default_factory=dict)
    numbers: int = 0
    started: datetime.datetime = field(default_factory=lambda: datetime.datetime.now(datetime.UTC))
    # What the person said in earlier conversations that bears on this question (memory.py).
    memories: list[memory.Memory] = field(default_factory=list)
    # The space's business notes (targets, seasons, internal rules) and the asker's own (notes.py).
    business_notes: list[space_notes.Note] = field(default_factory=list)
    # The space's business glossary (glossary.py): the terms its steward defines, for the planner.
    glossary: list[space_glossary.Term] = field(default_factory=list)
    # The space's reusable value-domains (data_elements.py, DF-36), for the planner.
    data_elements: list[space_data_elements.DataElement] = field(default_factory=list)
    # The catalogue's signals about the tables read (signals.py): caveats, tables out of time.
    signals: signals.Signals = field(default_factory=lambda: signals.Signals())
    answered: bool = False
    cancelled: bool = False
    # Where the metrics the question most likely reads have data (AGC-10), for the planner.
    coverage: str = ""
    # What the turn assumed instead of asking back (a cut the space does not model): said in the
    # answer's caveats (docs/design/agent.md §14).
    notes: list[str] = field(default_factory=list)
    # Those metrics, best matched first (analyst.search_metrics).
    likely: list[str] = field(default_factory=list)
    # What the space is about, in its owner's words (org.data_space), for every question.
    space_name: str = ""
    space_about: str = ""
    # The space's approved queries (R1-08) as (id, question), for the planner to choose from.
    verified: list[tuple[str, str]] = field(default_factory=list)
    # Why compose would hand the question over (AGC-11): sent back to the replanner once first.
    feedback: str | None = None
    gate_retries: int = 0
    # A step was refused because the asker may not read what it needed (failure "forbidden").
    denied: bool = False
    # Clarify policy (OP-1): audience budget and how many prior clarification answers this thread
    # already has, so a second ask becomes an assumption instead of another pause.
    audience: clarify_policy.Audience = clarify_policy.DEFAULT_AUDIENCE
    prior_clarify_rounds: int = 0
    # OP-6: deep analysis skill loaded into the planner when the turn asks for it.
    deep: bool = False
    # AE-02: what the turn may spend; set once the audience and depth are known (prepare).
    budget: agent_budget.Budget | None = None
    # AL-11: the plan of an investigation opened from an alert, run instead of the planner's.
    prepared: p.Plan | None = None
    # AE-13: a document's table cell checked against the data's figure (VALIDATE, before the
    # answer is written); its note goes in the answer and, on a conflict, SOURCE_CONFLICT.
    reconciliation: Any = None
    # AC-07-04-04: a data reading lost while comparing (its source down or not answering), what
    # the tool said; with a document figure and no data one, the conflict waits for data.
    lost: list[str] = field(default_factory=list)
    # UC-01-03: the plan version the person edited (PATCH /v1/questions/{id}/plan), and its chips
    # read as the arguments the turn is held to (edited.py).
    edited_plan_id: uuid.UUID | None = None
    edited: edits.EditedPlan | None = None


def _open(question: qa.Question | None, edited_plan_id: uuid.UUID | None) -> bool:
    """Whether the turn is still this worker's to answer: a question received, or, for an edited
    plan, one the api set back to planning (a redelivery finds it answered, or the plan's steps
    written, edited_plan)."""
    if question is None:
        return False
    return question.status == ("planning" if edited_plan_id is not None else "received")


async def _edited_plan(session: Any, question_id: uuid.UUID, plan_id: uuid.UUID) -> qa.Plan | None:
    """The edited plan row when it is the newest version and still has no steps: only the newest
    edit is answered, and only once."""
    row = await session.get(qa.Plan, plan_id)
    if row is None or row.question_id != question_id or row.steps:
        return None
    latest = await session.scalar(
        select(func.max(qa.Plan.version)).where(qa.Plan.question_id == question_id)
    )
    return row if row.version == latest else None


async def _plan_row(
    session: Any,
    *,
    org_id: uuid.UUID,
    question_id: uuid.UUID,
    edited_plan_id: uuid.UUID | None,
    steps: dict[str, Any],
    chips: list[dict[str, Any]] | None = None,
) -> uuid.UUID:
    """The plan the answer is stored under: the edited version, its steps written now; else a new
    version with the turn's steps."""
    if edited_plan_id is not None:
        row = await session.get(qa.Plan, edited_plan_id)
        if row is not None:
            row.steps = steps
            edited_id: uuid.UUID = row.id
            return edited_id
    version = (
        await session.scalar(
            select(func.max(qa.Plan.version)).where(qa.Plan.question_id == question_id)
        )
        or 0
    ) + 1
    plan_id = uuid7()
    session.add(
        qa.Plan(
            id=plan_id,
            org_id=org_id,
            question_id=question_id,
            version=version,
            chips=chips or [],
            steps=steps,
        )
    )
    return plan_id


def _vocab(s: State) -> Any:
    """The Data Space's words, to say codes as names on the timeline; None when there are none."""
    return getattr(getattr(s.ctx, "layer", None), "vocabulary", None)


async def _end_with(
    event: Event,
    question_id: uuid.UUID,
    refusal: Refusal,
    *,
    status: str,
    edited_plan_id: uuid.UUID | None = None,
) -> None:
    """A turn that ends before its context is made (the asker may not ask, no model, a crash
    before the plan, a chip an edited plan cannot be read by): its plan and refusal stored, the
    stream told. Nothing when the question is gone or already handled (a redelivery)."""
    async with scoped_session(ROLE, event.org_id, event.payload.get("user_id")) as session:
        question = await session.get(qa.Question, question_id, with_for_update=True)
        if not _open(question, edited_plan_id):
            return
        assert question is not None
        plan_id = await _plan_row(
            session,
            org_id=event.org_id,
            question_id=question_id,
            edited_plan_id=edited_plan_id,
            steps={"engine": "agentic", "path": "agentic", "goal": "", "steps": []},
        )
        await session.flush()
        code, envelope = answer_trust.trust("agentic", "refusal")
        answer_id = uuid7()
        session.add(
            qa.Answer(
                id=answer_id,
                org_id=event.org_id,
                question_id=question_id,
                plan_id=plan_id,
                kind="refusal",
                text=refusal.message,
                trust_code=code.value,
                envelope=envelope,
                # As every refusal keeps it: the code and what to do about it.
                number_check={
                    "refusal": {"code": str(refusal.code), "next_action": str(refusal.next_action)}
                },
                agent_name=AGENT_NAME,
                product_scope="not_applicable",
            )
        )
        question.status = status
        question.answered_at = func.now()
    logger.info("question %s %s with %s", question_id, status, refusal.code)
    payload = stream_contract.final_payload(
        question_id=str(question_id),
        answer_id=str(answer_id),
        kind="refusal",
        status=status,
        text=refusal.message,
        blocks=[],
    )
    payload["trust_code"] = code.value
    payload["code"] = str(refusal.code)
    await publish(str(question_id), "answer", payload)
    await publish(str(question_id), "done", {**payload, "status": status})


# What a person is told when the model does not answer: the question stays theirs to ask again.
MODEL_DOWN = (
    "Mô hình ngôn ngữ đang không phản hồi nên câu hỏi chưa được trả lời. Bạn có thể thử lại sau"
    " ít phút."
)

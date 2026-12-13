"""The dynamic analyst agent's turn: a graph of nodes over one state.

    prepare → plan → act ⟲ → review → compose → persist
                      ↘ replan ↗        (a failed step, at most MAX_REPLANS times)
                      ↘ ask → persist   (the planner or a tool asks the person back)
    any node after prepare ↘ persist    (the asker cancelled: the running node is stopped)

The planner chooses the steps and tools for this question; the executor writes each tool's
arguments from the step and what earlier steps found; a failed step goes back to the planner with
what was observed (RD-Agent's feedback loop, where an error is feedback, not the end); when the plan
is walked, a reviewer may add steps once (ragflow's sufficiency check). The reporter then composes
the answer as blocks of its choosing, whose data the server fills from the datasets and whose
numbers it checks (blocks.py, verify.py). Blocks are published as they are made and stored on the
answer.

Every question is the agent's (router.py, 25/11/2026): the turn always ends here. A model that is
not there or does not answer (no gateway, ModelUnavailable, a crash before the plan) is a stored
refusal with its code and "retry"; a plan that will not validate, a gate the replanner cannot pass,
a question the space cannot answer are the agent's own refusal with its reason. Nothing is handed
to the rule path any more, and no rule reads the question before the planner does: a follow-up
reaches it as asked, with the conversation and its slots.
"""

from __future__ import annotations

import asyncio
import dataclasses
import datetime
import json
import logging
import re
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select

from libs import clock, metrics
from libs.contracts.v1 import trust as answer_trust
from libs.contracts.v1.errors import NEXT_ACTION, ErrorCode, NextAction, Refusal
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import org as org_models
from libs.dataagent_db.models import qa
from libs.language import causal
from services.worker_agent import (
    chart_proposals,
    clarify_policy,
    product_scope,
    receipts,
    turn_trace,
)
from services.worker_agent.agentic import (
    answer_conflicts,
    corpus,
    deep_skill,
    investigation,
    memory,
    narrate,
    operator_view,
    present_gate,
    prompts,
    reconciled,
    signals,
    specialists,
    stream_contract,
    targets,
    verify,
)
from services.worker_agent.agentic import blocks as b
from services.worker_agent.agentic import budget as agent_budget
from services.worker_agent.agentic import edited as edits
from services.worker_agent.agentic import glossary as space_glossary
from services.worker_agent.agentic import notes as space_notes
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.graph import END, Node, Router, StateGraph
from services.worker_agent.agentic.grounded import unnamed
from services.worker_agent.agentic.tools import TOOLS, Clarify, Tool, ToolContext, ToolResult
from services.worker_agent.agentic.tools import query as query_tool
from services.worker_agent.agentic.tools.coverage import for_planning
from services.worker_agent.agentic.tools.documents import PASSAGE_CHARS
from services.worker_agent.agentic.workspace import (
    TRUST_LABEL,
    Dataset,
    Workspace,
    compared,
    number,
)
from services.worker_agent.answer import chart_check
from services.worker_agent.answer.verification import verify as verify_answer
from services.worker_agent.data_scope import DataScope
from services.worker_agent.events import Event
from services.worker_agent.llm import Gateway, ModelUnavailable, OutputRefused
from services.worker_agent.model_profile import grown
from services.worker_agent.progress import is_cancel_requested, publish
from services.worker_agent.query.scope import can_ask_data_space
from services.worker_agent.semantic import uncertified
from services.worker_agent.semantic.loader import load
from services.worker_agent.sqlgen import verified as verified_queries
from services.worker_agent.understand import analyst, resolver, slots
from services.worker_agent.understand.packs import PACKS
from services.worker_agent.understand.resolver import metric_words, names_metric, quantity_words
from services.worker_agent.understand.text import find_period, norm
from services.worker_agent.understand.value_retrieval import sem_value_retrieval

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
    # The catalogue's signals about the tables read (signals.py): caveats, tables out of time.
    signals: signals.Signals = field(default_factory=lambda: signals.Signals())
    answered: bool = False
    cancelled: bool = False
    # Where the metrics the question most likely reads have data (AGC-10), for the planner.
    coverage: str = ""
    # What the turn assumed instead of asking back (a cut the space does not model): said in the
    # answer's caveats (ASK_ENGINE_SPEC §9).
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


# ---------------------------------------------------------------- prepare


async def _history(session: Any, question: qa.Question) -> str:
    """The turns before this one, oldest first: what was asked, what the agent planned, what it
    answered (DataAgent keeps the plan as the conversation's memory; we keep both)."""
    rows = (
        await session.execute(
            select(qa.Question.id, qa.Question.text)
            .where(
                qa.Question.conversation_id == question.conversation_id,
                qa.Question.seq < question.seq,
            )
            .order_by(qa.Question.seq.desc())
            .limit(grown(HISTORY_TURNS, up_to=20))
        )
    ).all()
    if not rows:
        return ""
    ids = [r.id for r in rows]
    answers = {
        a.question_id: a
        for a in (
            await session.scalars(select(qa.Answer).where(qa.Answer.question_id.in_(ids)))
        ).all()
    }
    plans = {
        pl.question_id: pl
        for pl in (
            await session.scalars(
                select(qa.Plan).where(qa.Plan.question_id.in_(ids)).order_by(qa.Plan.version)
            )
        ).all()
    }
    lines = []
    for r in reversed(rows):
        lines.append(f"Người dùng: {r.text}")
        plan_row = plans.get(r.id)
        steps = plan_row.steps if plan_row is not None else None
        if isinstance(steps, dict) and steps.get("goal"):
            lines.append(f"Kế hoạch: {steps['goal']}")
        answer = answers.get(r.id)
        if answer is not None and answer.text:
            lines.append(f"Trả lời: {answer.text[:400]}")
    return "\n".join(lines)


def _registry() -> dict[str, type[BaseModel]]:
    """Each tool with its arguments' model: the capabilities and ports a plan is checked against."""
    return {name: tool.Args for name, tool in TOOLS.items()}


def _validated(s: State, plan: p.Plan) -> p.Plan:
    """AE-20: the plan checked against the registry, its ports and what the budget has left."""
    left = None if s.budget is None else s.budget.limits.steps - s.step_runs
    if s.edited is not None and not any(st.tool == edits.QUERY_TOOL for st in plan.steps):
        # UC-01-03: the person set the reading; a plan that does not read it is not this turn's.
        raise p.PlanInvalid(
            f"người hỏi đã sửa kế hoạch: cần bước {edits.QUERY_TOOL} theo các chip đã sửa"
        )
    return p.validate(plan, _registry(), steps_left=left)


def _bind_clarify(s: State, plan: p.Plan) -> p.Plan:
    """Apply the clarify budget, then materialise Clarify on the state when still asking.

    Demoting ask→analyze can expose steps the planner never validated (validate skips non-analyze
    modes); re-check them here and fall back to answer if they do not form a DAG.
    """
    plan = clarify_policy.apply(plan, audience=s.audience, prior_rounds=s.prior_clarify_rounds)
    if plan.mode == "analyze":
        try:
            plan = _validated(s, plan)
        except p.PlanInvalid:
            plan = plan.model_copy(
                update={
                    "mode": "answer",
                    "steps": [],
                    "thought": clarify_policy.join_thought(
                        plan.thought, "Không đủ bước hợp lệ sau khi bỏ hỏi làm rõ."
                    ),
                }
            )
    if plan.mode == "ask":
        s.clarify = Clarify(
            narrate.plain_words(plan.clarification or "Bạn có thể nói rõ hơn câu hỏi?", _vocab(s)),
            [
                narrate.plain_words(o, _vocab(s))
                for o in plan.options[: clarify_policy.limits_for(s.audience).max_options]
            ],
        )
    else:
        s.clarify = None
    return plan


async def prepare(s: State) -> None:
    event = s.event
    async with scoped_session(ROLE, event.org_id, event.payload.get("user_id")) as session:
        question = await session.get(qa.Question, s.question_id)
        edited_row = (
            await _edited_plan(session, s.question_id, s.edited_plan_id)
            if s.edited_plan_id is not None and question is not None
            else None
        )
        if not _open(question, s.edited_plan_id) or (
            s.edited_plan_id is not None and edited_row is None
        ):
            logger.info("question %s: nothing to do (already handled or gone)", s.question_id)
            s.ended = True
            return
        assert question is not None
        edited_chips = list(edited_row.chips or []) if edited_row is not None else None
        conversation = await session.get(qa.Conversation, question.conversation_id)
        assert conversation is not None
        space_id, user_id = conversation.data_space_id, conversation.user_id
        forbidden = not await can_ask_data_space(
            session, data_space_id=space_id, principal_id=user_id
        )
    if forbidden:
        # Permissions before anything runs (invariant 13): refused with the reason, nothing read.
        await _end_with(
            event,
            s.question_id,
            Refusal.of(
                ErrorCode.ACCESS_DENIED,
                message="Bạn không thuộc Data Space hoặc chưa được cấp quyền hỏi dữ liệu.",
                detail_id=str(s.question_id),
            ),
            status="refused",
            edited_plan_id=s.edited_plan_id,
        )
        s.ended = True
        return
    # An agent version's eval run (agent_evals.py): the version's data_scope bounds what every
    # tool reads (data_scope.py); a person's question carries none.
    raw_scope = (event.payload or {}).get("data_scope")
    scope = DataScope.of(raw_scope) if raw_scope else None
    async with scoped_session(ROLE, event.org_id, event.payload.get("user_id")) as session:
        question = await session.get(qa.Question, s.question_id)
        assert question is not None
        conversation = await session.get(qa.Conversation, question.conversation_id)
        assert conversation is not None
        today = question.as_of or clock.today(await clock.space_zone(session, space_id))
        layer = await load(session, space_id)
        if scope is not None:
            scope.bound(layer)
        # Same session, space, principal and layer: load_corpus opens no second layer load.
        space_corpus = await corpus.load_corpus(
            session, space_id, user_id, layer, purpose=question.purpose, scope=scope
        )
        space_row = await session.get(org_models.DataSpace, space_id)
        if space_row is not None:
            s.space_name = space_row.name
            s.space_about = " ".join((space_row.description or "").split())
        examples = await verified_queries.active_examples(session, space_id)
        s.verified = [(str(i), q) for i, q, _ in examples[: grown(MAX_VERIFIED, up_to=100)]]
        # S1: what the layer defines without a certified metric, readable by this asker, for the
        # catalogue and query_metric (semantic/uncertified.py).
        drafts = await uncertified.load_uncertified(session, space_id, layer)
        s.history = await _history(session, question)
        s.slots = slots.render(await slots.previous_slots(session, question, layer.vocabulary))
        s.prior_clarify_rounds = await clarify_policy.prior_rounds(session, question)
        raw_audience = (event.payload or {}).get("audience")
        s.audience = "executive" if raw_audience == "executive" else clarify_policy.DEFAULT_AUDIENCE
        s.deep = deep_skill.requested(event.payload, question.purpose)
        s.budget = agent_budget.Budget.for_(
            s.audience, deep=s.deep, max_cost=await agent_budget.org_max_cost(session)
        )
        s.conversation_id = conversation.id
        s.prepared = await investigation.prepared(event.org_id, conversation, question)
        question_text = question.text
        s.ctx = ToolContext(
            org_id=event.org_id,
            space_id=space_id,
            user_id=user_id,
            question_id=s.question_id,
            question=question_text,
            history=s.history,
            today=today,
            as_of=question.as_of,
            purpose=question.purpose,
            layer=layer,
            model=s.model,
            ws=Workspace(),
            period=find_period(question_text, today, layer.vocabulary.calendar),
            corpus=space_corpus,
            uncertified={
                f.entry.code: f
                for f in drafts
                if f.entry.metric_id not in layer.versions
                and f.entry.metric_id not in layer.blocked_metric_ids
                and (scope is None or scope.admits_metric(f.entry.code, f.entry.metric_id))
            },
            scope=scope,
            knowledge_at=question.knowledge_at if question.knowledge_mode == "at" else None,
            slots=s.slots,
            knowledge_mode=question.knowledge_mode,
        )
    if edited_chips is not None:
        assert s.edited_plan_id is not None
        try:
            s.edited = edits.read(s.edited_plan_id, edited_chips, s.ctx.layer)
        except edits.Unreadable as exc:
            # A chip the space cannot read: refused with what it names, nothing answered on a
            # reading the person did not set (UC-01-03).
            await _end_with(
                event,
                s.question_id,
                Refusal.of(
                    ErrorCode.UNRESOLVED_ENTITY,
                    message=f"Kế hoạch đã sửa nêu {exc}, Data Space không có hoặc agent không"
                    " áp dụng được. Hãy sửa lại các chip theo danh mục.",
                    next_action=NextAction.REPHRASE,
                    detail_id=str(s.question_id),
                ),
                status="refused",
                edited_plan_id=s.edited_plan_id,
            )
            s.ended = True
            return
    try:
        known = await memory.load(event.org_id, space_id, user_id)
        s.memories = memory.rank(question_text, known, datetime.datetime.now(datetime.UTC))
    except Exception:
        # Memory helps; a turn never fails for it (a cluster before v3_0027, a slow read).
        logger.exception("question %s: memory not recalled", s.question_id)
    try:
        now = datetime.datetime.now(datetime.UTC)
        written = await space_notes.load(event.org_id, space_id, user_id, now)
        s.business_notes = space_notes.choose(question_text, written, now)
    except Exception:
        # Notes help judge a number; a turn never fails for them.
        logger.exception("question %s: business notes not read", s.question_id)
    try:
        async with scoped_session(ROLE, event.org_id, user_id) as session:
            # AC-07-09-05: a reading the asker chose for themselves stays in their own
            # questions; a period close or a session others share reads the Data Space's.
            s.glossary = await space_glossary.load(
                session,
                space_id,
                user_id,
                personal=conversation.workspace_id is None
                and question.knowledge_mode != "period_close",
            )
    except Exception:
        # The glossary helps read a word the business defines; a turn never fails for it.
        logger.exception("question %s: glossary not read", s.question_id)
    try:
        # A question naming a period: where the metrics it most likely reads have data, so a
        # quarter the data never reaches is planned around, not queried and handed over (AGC-10).
        s.likely = [m["metric"] for m in analyst.search_metrics(s.ctx.layer, question_text)]
        # A draft or a measure the catalogue offers is read too: DS-TLC's metrics are all drafts,
        # so its planner had no coverage at all and read April 2024's two stray trips as the
        # month's figure (02/12/2026).
        words = set(norm(question_text).split())
        offered: dict[str, Any] = getattr(s.ctx, "uncertified", {}) or {}

        s.likely += _matching(words, offered, s.likely)
        # A follow-up ("Còn năm 2022 thì sao?") names no metric: the one the conversation settled
        # and those its earlier questions name are probed after the question's own (DS-TLC,
        # 02/12/2026: 2022 answered with two stray trips, no coverage read).
        settled = re.findall(r"^metric: .*\((\w+)\)$", s.slots or "", flags=re.M)
        earlier = " ".join(
            line.removeprefix("Người dùng: ")
            for line in (s.history or "").splitlines()
            if line.startswith("Người dùng: ")
        )
        before = (
            [m["metric"] for m in analyst.search_metrics(s.ctx.layer, earlier)]
            + _matching(set(norm(earlier).split()), offered, [])
            if earlier
            else []
        )
        s.likely += [code for code in dict.fromkeys([*settled, *before]) if code not in s.likely]
        s.coverage = await for_planning(s.ctx, s.likely[:COVERAGE_METRICS])
    except Exception:
        logger.exception("question %s: data coverage not read", s.question_id)


# ---------------------------------------------------------------- plan


def _matching(words: set[str], offered: Mapping[str, Any], taken: list[str]) -> list[str]:
    """The offered drafts whose name or code holds some of `words`, most first, not in `taken`."""

    def overlap(code: str, name: str) -> int:
        return len(words & (set(norm(name).split()) | set(norm(code.replace("_", " ")).split())))

    ranked = sorted((-overlap(code, f.entry.name), code) for code, f in offered.items())
    return [code for score, code in ranked if score < 0 and code not in taken]


def _catalog(s: State) -> str:
    """Each metric with what a planner needs to read it right (AGC-09): unit, how it adds up over
    time, what it may be cut by, and the steward's description, which holds rules the code does
    not ("chỉ có nghĩa khi tách theo tài khoản")."""
    assert s.ctx is not None
    layer = s.ctx.layer
    drafts = getattr(s.ctx, "uncertified", {})
    # A draft query_metric admitted earlier in the turn is in the layer now: listed once, below.
    visible = {k: v for k, v in analyst._visible(layer).items() if k not in drafts}
    names = {d.dimension_id: d.code for d in layer.vocabulary.dimensions if not d.is_time}
    lines = []
    for code, m in list(visible.items())[:60]:
        version = layer.versions[m.metric_id]
        row = layer.version_rows.get(m.metric_id)
        about = " ".join(str(getattr(row, "description", "") or "").split())[
            : grown(CATALOG_ABOUT, up_to=2_000)
        ]
        cuts = sorted(names[i] for i in version.allowed_dimension_ids if i in names)
        parts = [f"{code}: {m.name}"]
        if version.unit:
            parts.append(f"đơn vị {version.unit}")
        parts.append(_PERIOD_WORDS.get(version.period_semantics, version.period_semantics))
        if cuts:
            parts.append("chia theo " + ", ".join(cuts))
        if about:
            parts.append(about)
        lines.append(" | ".join(parts))
    for code, f in list(drafts.items())[:40]:
        # Drafts and bare measures (S1): read by query_metric on the layer's definition, and
        # labelled exploratory, never as a certified figure.
        draft = f.version
        cuts = sorted(names[i] for i in draft.allowed_dimension_ids if i in names)
        kind = "chỉ số nháp" if f.kind == "draft" else "measure"
        parts = [f"{code}: {f.entry.name} (chưa chứng nhận, {kind})"]
        if draft.unit:
            parts.append(f"đơn vị {draft.unit}")
        parts.append(_PERIOD_WORDS.get(draft.period_semantics, draft.period_semantics))
        if cuts:
            parts.append("chia theo " + ", ".join(cuts))
        lines.append(" | ".join(parts))
    dims = [
        f"{d.code}: {d.name}{' (thời gian)' if d.is_time else ''}"
        for d in s.ctx.layer.vocabulary.dimensions[:60]
    ]
    return "Chỉ số:\n" + ("\n".join(lines) or "(không có)") + "\nChiều:\n" + "\n".join(dims)


# A period label in a coverage text: '2013', '2013-Q4', '2013-11', '2013-07-01'.
_PERIOD_LABEL = re.compile(r"\b\d{4}(?:-Q[1-4]|-\d{2}(?:-\d{2})?)?\b")
# How long a metric's description may be in the planner's catalogue.
CATALOG_ABOUT = 200
_PERIOD_WORDS = {
    "sum_over_period": "cộng dồn trong kỳ",
    "end_of_period": "số cuối kỳ, không cộng các kỳ",
    "average_over_period": "trung bình trong kỳ",
}


def _tool_cards() -> str:
    return "\n".join(t.card() for t in TOOLS.values())


def _planner_corpus(s: State) -> corpus.CorpusBrief:
    """The brief on the context, or an empty one when prepare did not store one."""
    brief = None if s.ctx is None else s.ctx.corpus
    if brief is None:
        return corpus.CorpusBrief(
            tables=(),
            joins=(),
            metrics=(),
            dimensions=(),
            documents=(),
            pages=(),
        )
    return brief


def _planner_system(s: State) -> str:
    base = (
        prompts.PLANNER.replace("{tools}", _tool_cards())
        .replace("{specialists}", specialists.planner_cards())
        .replace("{catalog}", _catalog(s))
    )
    block = f"\n<space>\n{_space(s)}\n</space>"
    if s.verified:
        listed = "\n".join(f"{i}: {q}" for i, q in s.verified)
        block += f"\n<verified_queries>\n{listed}\n</verified_queries>"
    block += (
        f"\n<corpus>\n{corpus.render_corpus(_planner_corpus(s), with_catalog=False)}\n</corpus>"
    )
    base = base.replace("</catalog>", "</catalog>" + block, 1)
    return deep_skill.inject(base, active=s.deep)


# How much of the space's description the planner reads.
SPACE_ABOUT = 600


def _space(s: State) -> str:
    """The Data Space as its owner describes it: every question is planned knowing what it is."""
    name = s.space_name or "(không tên)"
    about = s.space_about[: grown(SPACE_ABOUT, up_to=6_000)] or "(chưa có mô tả)"
    return f"Tên: {name}\nMô tả: {about}"


def _situation(s: State) -> str:
    assert s.ctx is not None
    parts = [f"Hôm nay: {s.ctx.today.isoformat()}"]
    if s.history:
        parts.append(f"<conversation>\n{s.history}\n</conversation>")
    if s.slots:
        # AE-11: what the conversation settled, so "đó", "con số này" and a bare period resolve.
        parts.append(f"<slots>\n{s.slots}\n</slots>")
    if s.memories:
        parts.append(memory.render(s.memories))
    if s.business_notes:
        parts.append(space_notes.render(s.business_notes))
    if s.glossary:
        parts.append(space_glossary.render(s.ctx.question, s.glossary))
    parts.append(f"<question>\n{s.ctx.question}\n</question>")
    knowing = _knowledge_mode(s.ctx)
    if knowing:
        parts.append(knowing)
    hint = _members_hint(s)
    if hint:
        parts.append(hint)
    if s.edited is not None:
        parts.append(f"<edited_plan>\n{s.edited.instruction()}\n</edited_plan>")
    if s.coverage:
        parts.append(f"<coverage>\n{s.coverage}\n</coverage>")
    if s.ctx.period is not None:
        p_ = s.ctx.period
        parts.append(
            f"Gợi ý: câu hỏi có vẻ nêu kỳ {p_.label} = period "
            f'"{p_.start.isoformat()}/{p_.end.isoformat()}" của query_metric (kiểm lại với câu'
            " hỏi và hội thoại). Kỳ không phải giá trị để search_values."
        )
    return "\n\n".join(parts)


def _knowledge_mode(ctx: ToolContext) -> str:
    """How the question reads the data, when not as it is now, and the tools that cannot read it so
    (C4): they are refused when run, so the plan is told before it names them."""
    mode = getattr(ctx, "knowledge_mode", "latest") or "latest"
    if mode == "latest":
        return ""
    refused = ", ".join(sorted(n for n, t in TOOLS.items() if mode not in t.knowledge_modes))
    if mode == "period_close":
        said = (
            "Câu hỏi hỏi theo số đã nộp của kỳ chốt: query_metric đọc số đã nộp (chỉ số, period là"
            " kỳ đã chốt, các chiều đã nộp; không lọc, không grain, không so kỳ). Kỳ chưa chốt"
            " hoặc chỉ số chưa nộp thì nói như vậy, không thay bằng số trên dữ liệu hiện tại."
        )
    else:
        at = ctx.knowledge_at.isoformat() if ctx.knowledge_at else "mốc đã chọn"
        said = (
            f"Câu hỏi hỏi theo dữ liệu như đã biết tại {at}: chỉ đọc các dòng ghi nhận trước mốc"
            " đó."
        )
    return f"<knowledge_mode>\n{said} Không dùng được: {refused}.\n</knowledge_mode>"


def _progress(s: State) -> str:
    """The plan as walked so far and every dataset, for the replanner, reviewer and executor."""
    assert s.ctx is not None and s.plan is not None
    steps = [
        {
            "id": st.id,
            "tool": st.tool,
            "instruction": st.instruction,
            "status": st.status,
            "datasets": st.datasets,
            "observation": st.observation[:1200],
        }
        for st in s.plan.steps
    ]
    return (
        f"<plan goal={json.dumps(s.plan.goal, ensure_ascii=False)}>\n"
        f"{json.dumps(steps, ensure_ascii=False)}\n</plan>\n\n"
        f"<datasets>\n{s.ctx.ws.summary()}\n</datasets>"
    )


async def _ask_plan(s: State, system: str, user: str) -> p.Plan:
    """The planner's plan, checked against the registry, its ports and the budget (_validated). A
    plan the check refuses is asked again once with why, in the same conversation, so the model
    sees the plan it is fixing (pydantic-ai's ModelRetry, through the gateway's `validate`). Refused
    twice it is PlanInvalid: a replan keeps the old plan; only a model that did not answer is
    ModelUnavailable."""

    refused: list[p.PlanInvalid] = []

    def check(plan: p.Plan) -> p.Plan:
        try:
            return _validated(s, plan)
        except p.PlanInvalid as exc:
            # Logged: a replan refused twice keeps the old plan, and only its why tells a model's
            # slip from a rule that refuses every right plan.
            logger.info("question %s: plan refused (%s)", s.question_id, exc)
            refused.append(exc)
            raise ValueError(f"Kế hoạch trước bị từ chối: {exc}") from exc

    try:
        reply = await s.model.json_chat(
            "planner", system, user, p.Plan, max_tokens=1600, validate=check
        )
    except OutputRefused as exc:
        # The last refusal as it was raised: its check and step make the PLANNER_ERROR.
        raise (refused[-1] if refused else p.PlanInvalid(str(exc))) from exc
    # A gateway that does not run `validate` (a test's script) still hands over a checked plan.
    return _validated(s, reply.content)


def _prepared(s: State) -> p.Plan | None:
    """The investigation's plan (AL-11), checked as a planner's is; None, and the planner plans,
    when it no longer fits the registry or the turn's budget."""
    if s.prepared is None:
        return None
    try:
        return _validated(s, s.prepared)
    except p.PlanInvalid as exc:
        logger.info("question %s: prepared plan refused (%s)", s.question_id, exc)
        return None


async def _check_args(s: State) -> None:
    """Each pending query_metric step's arguments looked at again by the model, alone with the
    question and a checklist, before the step runs. In the planner's 14k-token prompt a 14B model
    cut one-number questions by month and by the filtered cut, and left a ranking's "thấp nhất"
    descending (DS-AW, 02/12/2026); asked about the arguments only, it sees them. The model
    decides the arguments, as it does in the plan; the code only keeps what validates (the user's
    decision of 25/11: nothing in code binds or rewrites them). An edited plan is the person's."""
    if s.plan is None or s.ctx is None or s.edited is not None or s.plan.mode != "analyze":
        return
    tool = TOOLS.get(edits.QUERY_TOOL)
    if tool is None:
        return
    for st in s.plan.steps:
        if st.status != "pending" or st.tool != edits.QUERY_TOOL or not st.args:
            continue
        # The plan's other reads: alone, a step that reads one of two periods compared (Q1/2013 in
        # one step, Q4/2012 in another) was given compare_to for "so với quý trước", each of them,
        # and the comparison then read the change column as the value (DS-AW, 03/12/2026).
        others = "\n".join(
            f"{o.id}: {o.instruction} {json.dumps(o.args, ensure_ascii=False)}"
            for o in s.plan.steps
            if o is not st and o.tool == edits.QUERY_TOOL and o.status in ("pending", "done")
        )
        user = (
            f"{_situation(s)}\n\n<metric>\n{_cuts_of(s, str(st.args.get('metric') or ''))}\n"
            f"</metric>\n\n"
            + (f"<other_reads>\n{others}\n</other_reads>\n\n" if others else "")
            + f"<step id={st.id}>\n{st.instruction}\nTham số: "
            f"{json.dumps(st.args, ensure_ascii=False)}\n</step>"
        )
        try:
            reply = await s.model.json_chat(
                "planner", prompts.CHECK_ARGS, user, ArgsCheck, max_tokens=800
            )
            checked = tool.Args.model_validate(reply.content.args)
        except (ModelUnavailable, ValidationError, ValueError) as exc:
            logger.info("question %s: arguments of %s not checked (%s)", s.question_id, st.id, exc)
            continue
        fixed = checked.model_dump(mode="json")
        before = tool.Args.model_validate(st.args).model_dump(mode="json")
        added = fixed.get("filters") or {}
        fixed["filters"] = _known_filters(s, before.get("filters") or {}, added)
        if fixed["filters"] != added and before.get("period") and not fixed.get("period"):
            # The period was moved into a filter the members did not hold: with both gone the
            # read summed every row ("năm tài chính 2013" → 29.358.677, the whole history; re9,
            # 12/12/2026). The plan's period stays.
            fixed["period"] = before["period"]
        if fixed != before:
            await turn_trace.record_step(
                "check_args",
                target=st.instruction[:160],
                detail={"before": st.args, "after": fixed},
            )
            st.args = fixed


def _known_filters(
    s: State, before: dict[str, list[str]], after: dict[str, list[str]]
) -> dict[str, list[str]]:
    """The checker's filters, a value it added kept only when it is a member of that cut (its code
    or label): reading "taxi xanh" in "Doanh thu taxi xanh tháng 2/2024", it filtered Kiểu gọi xe
    on "taxi_xanh", no row held it, and the turn answered "Không có số liệu" (re7, 11/12/2026).
    The plan's own filters stay as they were."""
    vocab = getattr(getattr(s.ctx, "layer", None), "vocabulary", None)
    members: dict[str, set[str]] = {}
    for v in getattr(vocab, "values", None) or []:
        members.setdefault(v.dimension_code, set()).update(
            {str(v.value_code).casefold(), str(v.label).casefold()}
        )
    out: dict[str, list[str]] = {}
    for dim, values in after.items():
        if not members.get(dim):
            # A cut with no indexed member (computed from a date, as DS-AW's fiscal year since
            # de3284a0, or not scanned yet) cannot be checked: its value is kept.
            out[dim] = list(values)
            continue
        kept = [
            v
            for v in values
            if v in (before.get(dim) or []) or str(v).casefold() in members.get(dim, set())
        ]
        if kept:
            out[dim] = kept
    return out


def _named_unread(s: State) -> list[str]:
    """The certified metrics the question calls by name (resolver.names_metric, the longest name
    wins) that the plan does not read, when it reads none it calls by name."""
    if s.plan is None or s.ctx is None or s.plan.mode != "analyze":
        return []
    reads = {
        str(st.args.get("metric"))
        for st in s.plan.steps
        if st.tool == edits.QUERY_TOOL and st.args.get("metric")
    }
    if not reads:
        return []
    layer = s.ctx.layer
    visible = analyst._visible(layer)
    question = s.ctx.question
    if any(c in visible and names_metric(question, visible[c], layer.vocabulary) for c in reads):
        return []
    return [
        c
        for c, m in visible.items()
        if c not in reads and names_metric(question, m, layer.vocabulary)
    ]


async def _replan_once(
    s: State, kind: str, target: str, note: str, wrong: Callable[[State], bool]
) -> None:
    """The plan made again once, the planner told what the first one missed (`note`); the second
    is kept only if `wrong` no longer holds of it. The model plans both times: a guard names what
    it sees, it does not write the plan (the user's decision of 25/11)."""
    await turn_trace.record_step(kind, target=target[:160], detail={"note": note})
    try:
        again = await _ask_plan(s, _planner_system(s), f"{_situation(s)}\n\n{note}")
    except (ModelUnavailable, p.PlanInvalid) as exc:
        logger.info("question %s: %s not replanned (%s)", s.question_id, kind, exc)
        return
    before = s.plan
    s.plan = _bind_clarify(s, again)
    if wrong(s):
        s.plan = before


def _unnamed_reads(s: State) -> list[str]:
    """The metrics the plan reads beside one the question calls by name, that the question names
    nowhere: "Tồn kho cuối tháng 12/2013" read the stock's value too, "Sự cố trên 100 cuộc gọi"
    read the number of calls and recomputed the ratio (re6, 10/12/2026). A measure outside the
    catalogue counts as unnamed."""
    if s.plan is None or s.ctx is None or s.plan.mode != "analyze":
        return []
    reads = list(
        dict.fromkeys(
            str(st.args.get("metric"))
            for st in s.plan.steps
            if st.tool == edits.QUERY_TOOL and st.status == "pending" and st.args.get("metric")
        )
    )
    layer, question = s.ctx.layer, s.ctx.question
    visible = analyst._visible(layer)

    def named(code: str) -> bool:
        return code in visible and names_metric(question, visible[code], layer.vocabulary)

    if not any(named(c) for c in reads):
        return []
    return [c for c in reads if not named(c)]


async def _check_named(s: State) -> None:
    """A plan that computes what a certified metric the question names already measures:
    "Sự cố trên 100 cuộc gọi tháng 5/2014" was planned as the incidents over the calls in Python,
    read off an uncertified measure, while SU_CO_TREN_CUOC_GOI is the metric of that name (re5,
    10/12/2026)."""
    if s.ctx is None:
        return
    named = _named_unread(s)
    if named:
        visible = analyst._visible(s.ctx.layer)
        said = ", ".join(f"{visible[c].name} ({c})" for c in named)
        await _replan_once(
            s,
            "check_named",
            said,
            f"Câu hỏi gọi đúng tên chỉ số chuẩn {said}, mà kế hoạch trước không đọc nó. Đọc chỉ số "
            "đó bằng query_metric, không tự tính lại từ các số khác.",
            lambda st: bool(_named_unread(st)),
        )
    extra = _unnamed_reads(s)
    if not extra:
        return
    visible = analyst._visible(s.ctx.layer)
    said = ", ".join(f"{visible[c].name} ({c})" if c in visible else c for c in extra)
    await _replan_once(
        s,
        "check_named",
        said,
        f"Kế hoạch trước đọc thêm {said}, mà câu hỏi không nhắc tới, bên cạnh chỉ số câu hỏi gọi "
        "đúng tên (quy tắc 3a, 3c). Chỉ đọc chỉ số câu hỏi gọi tên; không đọc thêm chỉ số khác "
        "để tính lại nó.",
        lambda st: bool(_unnamed_reads(st)),
    )


def _unplaced_cut(s: State) -> str | None:
    """A cut the question asks for that the Data Space has no dimension of ("theo ngày giao
    hàng" where only the order date is kept), as the resolver finds it, while the plan reads."""
    if s.plan is None or s.ctx is None or s.plan.mode != "analyze":
        return None
    vocab = getattr(s.ctx.layer, "vocabulary", None)
    if vocab is None:
        return None
    try:
        cut = resolver.understand(s.ctx.question, vocab, today=s.ctx.today).unplaced_cut
    except Exception:
        logger.exception("question %s: cuts not read", s.question_id)
        return None
    words = _cut_words(cut)
    # A grain is no dimension: "theo quý năm 2013" left "quy" unplaced, the planner was told the
    # metric has no such cut, and it asked "quý tài chính hay dương lịch?" or read the source by
    # fiscal quarter; "theo từng quý không", "quý từ 2010" too (re7, 11/12/2026). A grain with
    # words of a role ("ngày giao hàng") still is a cut.
    if not words:
        return None
    # A cut the plan reads by a dimension whose code or name holds the cut's words: "theo cách
    # gọi xe" is cach_goi_xe ("Kiểu gọi xe"), which the resolver's names did not place (re7).
    for code in _plan_cuts(s):
        named = set(norm(code.replace("_", " ")).split())
        named |= {w for d in vocab.dimensions if d.code == code for w in norm(d.name).split()}
        if words <= named:
            return None
    return cut


# Words of a cut that name nothing: a question's own ("theo từng quý không?", "từ 2010").
_CUT_FILLER = frozenset({"khong", "tu", "den", "nao", "ra", "sao"})


def _cut_words(cut: str | None) -> set[str]:
    """The words of an unplaced cut that could name a dimension: no grain unit, filler or number."""
    return {
        w
        for w in norm(cut or "").split()
        if not any(ch.isdigit() for ch in w)
        and w not in _CUT_FILLER
        and not any(w in pack.grain_units or w in pack.filler for pack in PACKS)
    }


def _plan_cuts(s: State) -> list[str]:
    """The dimension codes the plan's pending reads cut by."""
    return [
        str(c)
        for st in (s.plan.steps if s.plan else [])
        if st.tool == edits.QUERY_TOOL and st.status == "pending"
        for c in (st.args.get("group_by") or [])
    ]


async def _check_cut(s: State) -> None:
    """A plan that cuts by another dimension than the one asked: "Doanh thu theo ngày giao hàng
    tháng 12/2013" was cut by the order date and answered as if by the ship date, which DS-AW does
    not keep (re5, 10/12/2026); planner rule 9b says so and the 14B planner still did it."""
    cut = _unplaced_cut(s)
    if not cut or not _cuts_by_metric(s):
        return
    await _replan_once(
        s,
        "check_cut",
        cut,
        f'Câu hỏi chia "{cut}" mà chỉ số không có chiều đó (quy tắc 9b): không thay bằng một '
        'chiều khác của chỉ số. Đọc bằng SQL thăm dò nếu bảng có cột ấy ("Doanh thu theo khu '
        'trả khách": cột điểm trả khách), hoặc hỏi lại (mode ask) với các chiều có thật làm lựa '
        "chọn, hoặc trả lời rằng dữ liệu không có chiều này.",
        lambda st: _unplaced_cut(st) is not None and _cuts_by_metric(st),
    )


def _cuts_by_metric(s: State) -> bool:
    """Whether the plan cuts a certified reading (a group_by or a grain of query_metric): what an
    unplaced cut is read as when a dimension of the metric stands in for it."""
    return s.plan is not None and any(
        st.tool == edits.QUERY_TOOL
        and st.status == "pending"
        and bool(st.args.get("group_by") or st.args.get("grain"))
        for st in s.plan.steps
    )


def _combined_unread(s: State) -> str | None:
    """A certified metric that is the sum of the metrics the plan reads and adds in analyze:
    "Tổng số chuyến taxi (vàng và xanh) tháng 2/2024" read yellow and green and added them in
    Python, where SO_CHUYEN is so_chuyen_vang + so_chuyen_xanh (re7, 11/12/2026)."""
    if s.plan is None or s.ctx is None or s.plan.mode != "analyze":
        return None
    if not any(st.tool == "analyze" for st in s.plan.steps):
        return None
    reads = {
        str(st.args.get("metric"))
        for st in s.plan.steps
        if st.tool == edits.QUERY_TOOL and st.args.get("metric")
    }
    if len(reads) < 2:
        return None
    layer = s.ctx.layer
    visible = analyst._visible(layer)
    versions = getattr(layer, "versions", {}) or {}

    def terms(code: str) -> frozenset[str] | None:
        """A metric's expression as the measures it adds: "a + b" → {a, b}; None otherwise."""
        entry = visible.get(code)
        version = versions.get(entry.metric_id) if entry is not None else None
        text = getattr(version, "expression", None)
        if not isinstance(text, str):
            return None
        parts = [t.strip() for t in text.split("+")]
        return frozenset(parts) if all(re.fullmatch(r"\w+", t) for t in parts) else None

    read_terms: set[str] = set()
    for code in reads:
        found = terms(code)
        if found is None or len(found) != 1:
            return None
        read_terms |= found
    for code in visible:
        if code in reads:
            continue
        found = terms(code)
        if found is not None and len(found) >= 2 and found == read_terms:
            return code
    return None


async def _check_combined(s: State) -> None:
    combined = _combined_unread(s)
    if combined is None or s.ctx is None:
        return
    name = analyst._visible(s.ctx.layer)[combined].name
    await _replan_once(
        s,
        "check_combined",
        name,
        f"Chỉ số chuẩn {name} ({combined}) đã là tổng của các chỉ số kế hoạch trước đọc rồi cộng "
        "(quy tắc 3a): đọc nó bằng một query_metric, không cộng từng phạm vi bằng analyze.",
        lambda st: _combined_unread(st) is not None,
    )


def _open_terms(s: State) -> list[space_glossary.Term]:
    """The glossary terms the question uses that hold several meanings, none chosen by the asker
    nor set as the default, while the plan reads."""
    if s.plan is None or s.ctx is None or s.plan.mode != "analyze":
        return []
    return [
        t
        for t in space_glossary.named(s.ctx.question, s.glossary)
        if len(t.meanings) >= 2 and t.chosen is None and t.default is None
    ]


async def _check_glossary(s: State) -> None:
    """A question using a term of several meanings that nobody chose: "Doanh thu ròng của taxi
    vàng tháng 1/2024" was read as the total amount, where the glossary gives two meanings and no
    default (re5, 10/12/2026); the planner's <glossary> paragraph says to ask."""
    terms = _open_terms(s)
    if not terms:
        return
    said = "; ".join(
        f'"{t.term}": ' + " | ".join(f"{i}) {m}" for i, m in enumerate(t.meanings, 1))
        for t in terms
    )
    await _replan_once(
        s,
        "check_glossary",
        ", ".join(t.term for t in terms),
        f"Câu hỏi dùng thuật ngữ nhiều nghĩa mà người hỏi chưa chọn và không có nghĩa mặc định "
        f"({said}). Hỏi lại (mode ask), mỗi nghĩa một lựa chọn; không tự chọn một nghĩa.",
        lambda st: bool(_open_terms(st)),
    )


def _open_family(s: State) -> list[str]:
    """Two or more metrics whose names the question holds only in part, the same part ("Số tài
    chính" of "Số tài chính thực tế" and "Số tài chính ngân sách"), none named whole, when the
    plan reads some but not all of them and nothing earlier in the conversation chose."""
    if s.plan is None or s.ctx is None or s.plan.mode != "analyze" or s.history:
        return []
    layer = s.ctx.layer
    visible = analyst._visible(layer)
    question = s.ctx.question
    if any(names_metric(question, m, layer.vocabulary) for m in visible.values()):
        return []
    words = set(norm(question).split())
    families: dict[frozenset[str], list[str]] = {}
    for code, m in visible.items():
        name = set(norm(m.name).split())
        shared = frozenset(name & words)
        if len(shared) >= 2 and 2 * len(shared) >= len(name) and name - words:
            families.setdefault(shared, []).append(code)
    reads = {
        str(st.args.get("metric"))
        for st in s.plan.steps
        if st.tool == edits.QUERY_TOOL and st.args.get("metric")
    }
    for shared in sorted(families, key=len, reverse=True):
        family = families[shared]
        if len(family) >= 2 and reads & set(family) and not set(family) <= reads:
            return family
    return []


async def _check_family(s: State) -> None:
    """A question that names a quantity kept as several metrics and reads one of them: "Số tài
    chính năm 2013" read the actuals only, where the budget is a metric too (re5, 10/12/2026), and
    the scope check's model said the scope was given."""
    family = _open_family(s)
    if not family or s.ctx is None:
        return
    visible = analyst._visible(s.ctx.layer)
    names = ", ".join(visible[c].name for c in family)
    await _replan_once(
        s,
        "check_family",
        names,
        f"Câu hỏi không nói đọc chỉ số nào trong: {names}. Hỏi lại (mode ask), mỗi chỉ số một "
        "lựa chọn, hoặc đọc tất cả và nói rõ từng số là của chỉ số nào.",
        lambda st: bool(_open_family(st)),
    )


async def _check_scope(s: State) -> None:
    """Before any query, whether the question says which metric it means: which scope of a metric
    kept per scope (a channel, a unit), or which quantity of a topic. In the planner's long prompt
    a 14B model read "Lãi gộp quý 2/2013" as Internet only, or read every channel; asked back
    first, the person picks, and nothing is read for a reading they did not ask (DS-AW eval,
    03/12/2026). Asked "should we ask back?", the same model said no to "Lãi gộp tháng 4/2011"
    and "Số tài chính năm 2013"; asked what it reads (the metrics of the quantity asked, whether
    a scope is said), it answers, and the ask follows from that: two or more such metrics, none
    called by its name, no scope said. The facts are the model's; the clarify budget still holds
    (_bind_clarify)."""
    if s.plan is None or s.ctx is None or s.edited is not None or s.plan.mode != "analyze":
        return
    reads = list(
        dict.fromkeys(
            str(st.args.get("metric"))
            for st in s.plan.steps
            if st.status == "pending" and st.tool == edits.QUERY_TOOL and st.args.get("metric")
        )
    )
    if not reads:
        return
    layer = s.ctx.layer
    visible = analyst._visible(layer)
    # A question that calls every metric the plan reads by its name or an approved synonym (the
    # steward's words, resolver.names_metric) left nothing open: asked anyway, a 14B model asked
    # "khu vực cụ thể nào?" of "Doanh thu Internet theo khu vực" and "tổng hay Internet?" of
    # "Doanh thu tháng 6/2013", some thirty questions of DS-AW's sets (03/12/2026).
    filtered = {
        str(st.args.get("metric")): bool(st.args.get("filters"))
        for st in s.plan.steps
        if st.tool == edits.QUERY_TOOL
    }
    if all(
        c in visible
        and names_metric(
            s.ctx.question, visible[c], layer.vocabulary, member_named=filtered.get(c, False)
        )
        for c in reads
    ):
        return
    # A follow-up reads what the conversation named: "Chỉ tính chuyến thanh toán bằng thẻ" after
    # "Doanh thu taxi vàng tháng 2/2024" was asked "Bạn muốn xem chỉ số nào?" over eight metrics
    # (re7, 11/12/2026).
    if s.history and all(
        c in visible and names_metric(s.history, visible[c], layer.vocabulary) for c in reads
    ):
        return
    synonyms: dict[str, list[str]] = {}
    for phrase, target in layer.vocabulary.synonyms.items():
        if target[0] == "metric":
            synonyms.setdefault(str(target[1]), []).append(phrase)
    catalog = "\n".join(
        f"{code}: {m.name}"
        + (
            f" (còn gọi: {', '.join(synonyms[str(m.metric_id)])})"
            if synonyms.get(str(m.metric_id))
            else ""
        )
        for code, m in visible.items()
    )
    named = "\n".join(f"{c}: {visible[c].name if c in visible else c}" for c in reads)
    user = (
        f"{_situation(s)}\n\n<catalog>\n{catalog}\n</catalog>\n\n"
        f"<plan_reads>\n{named}\n</plan_reads>"
    )
    try:
        reply = await s.model.json_chat(
            "planner", prompts.CHECK_SCOPE, user, ScopeCheck, max_tokens=400
        )
    except (ModelUnavailable, ValidationError, ValueError) as exc:
        logger.info("question %s: scope not checked (%s)", s.question_id, exc)
        return
    checked = reply.content
    measures = [c for c in dict.fromkeys(checked.measures) if c in visible]
    open_scope = (
        len(measures) >= 2
        and not checked.scope_said
        and not any(names_metric(s.ctx.question, visible[c], layer.vocabulary) for c in measures)
    )
    if not open_scope:
        await _drop_extra(s, [c for c in checked.extra if c in reads and c not in measures])
        return
    options = [o for o in checked.options if o.strip()] or [visible[c].name for c in measures]
    clarification = (checked.clarification or "").strip() or "Bạn muốn xem chỉ số nào?"
    await turn_trace.record_step(
        "check_scope",
        target=clarification[:160],
        detail={"reads": reads, "measures": measures, "options": options},
    )
    # The steps stay: past the clarify budget the ask becomes the planner's reading again.
    s.plan = _bind_clarify(
        s,
        s.plan.model_copy(
            update={
                "mode": "ask",
                "clarification": clarification,
                "options": options,
                "thought": clarify_policy.join_thought(
                    s.plan.thought, "Hỏi lại trước khi truy vấn: câu hỏi chưa nói đọc chỉ số nào."
                ),
            }
        ),
    )


async def _drop_extra(s: State, extra: list[str]) -> None:
    """The plan's reads of a metric the model judged the question does not ask, taken out before
    they run: "Tồn kho cuối tháng 7/2012" read the stock's value too, "Tỷ lệ sự cố trên 100 cuộc
    gọi" the number of calls, and each answered a figure nobody asked (DS-AW eval, 03/12/2026),
    with planner rule 3c in the prompt. Only a pending query no step depends on goes, and only
    while another query stays."""
    if not extra or s.plan is None:
        return

    def query(st: p.PlanStep) -> bool:
        return st.status == "pending" and st.tool == edits.QUERY_TOOL

    needed = {d for st in s.plan.steps for d in st.depends_on}
    gone = [
        st
        for st in s.plan.steps
        if query(st) and st.args.get("metric") in extra and st.id not in needed
    ]
    if not gone or not any(query(st) and st not in gone for st in s.plan.steps):
        return
    await turn_trace.record_step(
        "check_scope",
        target="Bỏ chỉ số câu hỏi không hỏi",
        detail={"dropped": [st.args.get("metric") for st in gone]},
    )
    s.plan = s.plan.model_copy(update={"steps": [st for st in s.plan.steps if st not in gone]})


def _cuts_of(s: State, code: str) -> str:
    """The metric the step reads, with the cuts it may be split or filtered by."""
    assert s.ctx is not None
    layer = s.ctx.layer
    entry = analyst._visible(layer).get(code)
    found = getattr(s.ctx, "uncertified", {}).get(code)
    if entry is not None:
        name, version = entry.name, layer.versions.get(entry.metric_id)
    elif found is not None:
        name, version = found.entry.name, found.version
    else:
        return f"{code}: (không có trong danh mục)"
    if version is None:
        return f"{code}: (không có trong danh mục)"
    cuts = [
        f"{d.code} ({d.name})"
        for d in layer.vocabulary.dimensions
        if d.dimension_id in version.allowed_dimension_ids and not d.is_time
    ]
    return f"{code}: {name} | chia theo: {', '.join(cuts) or 'không có chiều nào'}"


async def plan(s: State) -> None:
    async with turn_trace.stepping("plan", title="Lập kế hoạch", target="") as step:
        prepared = _prepared(s)
        try:
            s.plan = prepared or await _ask_plan(s, _planner_system(s), _situation(s))
        except ModelUnavailable as exc:
            # No model, no answer: said as such, with retry (no rule answers in its place).
            step.status, step.summary = "failed", "Mô hình không phản hồi."
            logger.info("question %s: planner unavailable (%s)", s.question_id, exc)
            _fail(s, ErrorCode.TOOL_UNAVAILABLE, MODEL_DOWN)
            return
        except p.PlanInvalid as exc:
            step.status, step.summary = "failed", "Không lập được kế hoạch."
            logger.info("question %s: no valid plan (%s)", s.question_id, exc)
            _fail(s, ErrorCode.PLANNER_ERROR, None)
            return
        if prepared is None:
            s.plan = _bind_clarify(s, s.plan)
            await _check_glossary(s)
            await _check_named(s)
            await _check_combined(s)
            await _check_cut(s)
            await _check_family(s)
            await _check_scope(s)
            await _check_args(s)
        _declined(s)
        step.detail = {
            "goal": s.plan.goal,
            # Shown while the turn runs: the plan's reasoning, its codes said as names.
            "thought": narrate.reader(s.plan.thought, _vocab(s)),
            "mode": s.plan.mode,
            "steps": p.view(s.plan),
            "prepared": prepared is not None,
        }
    await publish(
        str(s.question_id),
        "plan",
        {"question_id": str(s.question_id), "goal": s.plan.goal, "steps": p.view(s.plan)},
    )
    await publish(
        str(s.question_id),
        "progress",
        {
            "question_id": str(s.question_id),
            "phase": "plan",
            "message": stream_contract.progress_message(phase="plan", goal=s.plan.goal),
        },
    )


# What a person is told when the model does not answer: the question stays theirs to ask again.
MODEL_DOWN = (
    "Mô hình ngôn ngữ đang không phản hồi nên câu hỏi chưa được trả lời. Bạn có thể thử lại sau"
    " ít phút."
)


def _declined(s: State) -> None:
    """The planner, or the replanner, judged the space cannot answer this (no measure, no cut, no
    period of it): its reason is the answer, refused, where a rule used to decide it (25/11). A
    replan's reason was dropped, and what had been read was answered in its place."""
    assert s.plan is not None
    if s.plan.mode == "answer" and s.plan.decline and s.clarify is None:
        s.refused = narrate.plain_words(s.plan.decline.strip(), _vocab(s))
        s.refusal_code = ErrorCode.INSUFFICIENT_EVIDENCE
        s.composition = []


def _fail(s: State, code: ErrorCode, message: str | None) -> None:
    """End the turn as a failed refusal with `code`, stored by persist (the context is there)."""
    s.refused = message or Refusal.of(code).message
    s.refusal_code = code
    s.failed_turn = True
    s.composition = []


# ---------------------------------------------------------------- act


async def _arguments(s: State, step: p.PlanStep, error: str) -> Any:
    """The tool's arguments: the planner's own when they validate and the step needs nothing
    computed from earlier results; else written by the executor model."""
    tool = TOOLS[step.tool]
    planned, dropped = step.args, []
    if step.tool != "analyze":
        try:
            valid = tool.Args.model_validate(step.args)
            if not error:
                return valid
        except ValidationError as exc:
            # The planner's invalid fields ("analysis": "luy_ke", a period as compare_to) were
            # handed to the executor as the plan's arguments, and it wrote them back three times.
            # It gets the fields that validate, and the names of those left out.
            dropped = sorted({str(e["loc"][0]) for e in exc.errors() if e.get("loc")})
            planned = {k: v for k, v in step.args.items() if k not in dropped}
    # A tool that reads a metric gets the catalogue, where its description says how it may be
    # read ("chỉ có nghĩa khi tách theo tài khoản") and what it may be cut by (AGC-09).
    catalog = (
        f"<catalog>\n{_catalog(s)}\n</catalog>\n\n" if "metric" in tool.Args.model_fields else ""
    )
    user = (
        f"{catalog}{_situation(s)}\n\n{_progress(s)}\n\n"
        f"<step id={step.id} tool={step.tool}>\n{step.instruction}\nTham số kế hoạch: "
        f"{json.dumps(planned, ensure_ascii=False)}\n</step>\n\n"
        + (
            f"Đã bỏ các tham số kế hoạch sai schema: {', '.join(dropped)}; viết lại chúng chỉ khi"
            " câu hỏi cần, đúng schema.\n\n"
            if dropped
            else ""
        )
        + f"Schema tham số: {json.dumps(tool.schema(), ensure_ascii=False)}"
        + (f"\n\nLần trước lỗi: {error}" if error else "")
    )
    reply = await s.model.json_chat(
        "planner", prompts.EXECUTOR, user, ExecutorReply, max_tokens=1500
    )
    try:
        return tool.Args.model_validate(reply.content.args)
    except ValidationError as exc:
        raise ValueError(f"tham số sai schema: {exc.errors()[:3]}") from exc


# Steps that need nothing of each other run together, this many at most.
MAX_PARALLEL = 3
# A step's tries in place, shared by writing its arguments and running its tool (AGC-02): one
# budget, where the executor's, the step's and the tool's loops used to multiply. The model
# gateway's own retries (llm.HTTP_RETRIES, OUTPUT_RETRIES) stay below this: they repeat one call.
STEP_ATTEMPTS = 3
# A transient failure (a timeout, a source that dropped the connection) runs again once, after this.
TRANSIENT_PAUSE_SECONDS = 2.0


async def act(s: State) -> None:
    assert s.ctx is not None and s.plan is not None
    # A failure the planner was not asked about (replans spent) is on the step's record already.
    s.failed = None
    if not await _plan_holds(s):
        return
    steps = p.ready(s.plan, MAX_PARALLEL)
    if not steps:
        return
    s.step_runs += len(steps)
    for step in steps:
        step.status = "running"
    results = await asyncio.gather(*(_run_step(s, step) for step in steps))
    for step, result in zip(steps, results, strict=True):
        step.observation = result.observation
        step.datasets = result.datasets
        step.status = "done" if result.ok else "failed"
        if result.clarify is not None:
            # The ask_user tool asks within the same budget as the planner (A-3): spent, the
            # turn goes on with what it has.
            s.clarify = (
                clarify_policy.gate(
                    result.clarify, audience=s.audience, prior_rounds=s.prior_clarify_rounds
                )
                or s.clarify
            )
        # A step the asker may not read is not replanned: the planner must not look for another
        # way to the same data (invariant 13). Steps that depend on it are skipped.
        if not result.ok and s.failed is None and result.failure != "forbidden":
            s.failed = step
        if result.failure == "forbidden":
            s.denied = True


async def _plan_holds(s: State) -> bool:
    """AE-20 (AUD-11): no step runs from a plan that does not validate, wherever the plan came from
    (the planner, a replan, the review's added steps), nor from a plan that is not an analysis.
    A failure is a structured PLANNER_ERROR on the trace; it goes back to the planner while
    replans last, after that the steps not run are skipped and the turn composes from what it
    has."""
    assert s.plan is not None
    try:
        if s.plan.mode != "analyze" and any(st.status == "pending" for st in s.plan.steps):
            # validate() passes any plan that is not an analysis, and only an analysis has its
            # figures held by present_gate. A replan that kept "answer" with fresh steps ran a
            # tool not in the registry (KeyError) or a cycle of steps until the graph's 64 steps;
            # the relay ran the turn again and the question stayed received (C3, 13/12/2026).
            raise p.PlanInvalid(
                f"kế hoạch ở chế độ {s.plan.mode} không chạy bước nào: "
                "cần chạy bước thì viết mode analyze"
            )
        _validated(s, s.plan)
        return True
    except p.PlanInvalid as exc:
        invalid = exc
    error = invalid.error()
    await turn_trace.record_step(
        "plan_check",
        title="Kiểm kế hoạch",
        target=str(invalid)[:160],
        detail=error,
        status="failed",
    )
    logger.info("question %s: plan refused before act: %s", s.question_id, error)
    if s.replans < MAX_REPLANS:
        s.feedback = f"{error['code']} ({error['check']}): {invalid}"
        return False
    for st in s.plan.steps:
        if st.status == "pending":
            st.status, st.observation = "skipped", f"{error['code']}: {invalid}"
    return False


def _with_instruction(step: p.PlanStep, args: Any) -> Any:
    """An exploratory SQL step's question with the plan's instruction beside it: the executor
    wrote "Tổng tiền thu taxi vàng theo khu trả khách" of a step that said to join the zones on
    do_location_id, the SQL joined the pickup zone, its audit refused it twice for that, and the
    answer was read by another cut (re7, 11/12/2026)."""
    question = getattr(args, "question", None)
    instruction = (step.instruction or "").strip()
    if step.tool != "explore_sql" or not isinstance(question, str) or not instruction:
        return args
    if instruction in question:
        return args
    return args.model_copy(update={"question": f"{question}\nYêu cầu của bước: {instruction}"})


async def _run_step(s: State, step: p.PlanStep) -> ToolResult:
    """One step: its arguments, its tool, and the tries in place its failure allows (DataAgent
    retries SQL and Python in place): wrong arguments are written again with the error, a
    transient failure runs again once; every other failure goes back to the planner as it is.
    Its own context, so steps run together keep their own step id."""
    assert s.ctx is not None
    tool = TOOLS[step.tool]
    if tool.name in s.down:
        return s.down[tool.name]
    ctx = dataclasses.replace(s.ctx, step_id=step.id)
    result: ToolResult | None = None
    async with turn_trace.stepping(
        ACTION_OF.get(tool.name, tool.name), title=tool.title, target=step.instruction[:160]
    ) as handle:
        error, rerun = "", False
        args: Any = None
        for _ in range(STEP_ATTEMPTS):
            if args is None or error:
                try:
                    args = _with_instruction(step, await _arguments(s, step, error))
                except ModelUnavailable as exc:
                    s.model_lost = True
                    result = ToolResult(
                        False, f"không viết được tham số: {exc}", failure="unavailable"
                    )
                    break
                except ValueError as exc:
                    error = str(exc)
                    result = ToolResult(
                        False, f"không viết được tham số: {exc}", failure="arguments"
                    )
                    continue
            broken = (
                s.edited.holds(args)
                if s.edited is not None and tool.name == edits.QUERY_TOOL
                else None
            )
            result = (
                ToolResult(False, broken, failure="arguments")
                if broken is not None
                else await _run_tool(s, tool, ctx, args)
            )
            step.args = args.model_dump(mode="json") if hasattr(args, "model_dump") else step.args
            if result.ok:
                break
            if result.failure == "arguments":
                error = result.observation
            elif result.failure == "transient" and not rerun:
                error, rerun = "", True
                await asyncio.sleep(TRANSIENT_PAUSE_SECONDS)
            else:
                break
        assert result is not None
        handle.detail = {
            **result.detail,
            # AL-15: which tool the step ran, also when its action is another name (analyze is
            # run_python on the timeline).
            "tool": tool.name,
            "args": _shown_args(step),
            # What the step found, said from its result for the live timeline (narrate.py).
            "said": narrate.said(tool.name, result, s.ctx.ws, _vocab(s)),
        }
        if not result.ok:
            handle.status, handle.summary = "failed", result.observation[:200]
            if tool.name in reconciled.RECONCILED_TOOLS and result.failure in (
                "transient",
                "unavailable",
            ):
                s.lost.append(result.observation[:200])
        # Only a tool that says it is down itself: "unavailable" also names one metric or one
        # source the tool cannot read, and its other reads still work.
        if result.failure == "unavailable" and result.detail.get("down"):
            s.down[tool.name] = result
    return result


async def _run_tool(s: State, tool: Tool, ctx: ToolContext, args: Any) -> ToolResult:
    """One run of `tool`, stopped at its timeout. A timeout is transient; a crash goes back to the
    planner as it is, since running the same code again would crash the same way."""
    started = time.perf_counter()
    try:
        result = await asyncio.wait_for(tool.call(ctx, args), tool.timeout_seconds)
    except TimeoutError:
        result = ToolResult(
            False, f"công cụ chạy quá {tool.timeout_seconds:.0f} giây", failure="transient"
        )
    except Exception as exc:  # a tool's failure is feedback for the planner
        logger.exception("question %s: tool %s failed", s.question_id, tool.name)
        result = ToolResult(False, f"công cụ lỗi: {type(exc).__name__}")
    # AL-15: tool names are the TOOLS registry's, a bounded label.
    metrics.AGENT_TOOL_SECONDS.labels(tool.name).observe(time.perf_counter() - started)
    outcome = "ok" if result.ok else result.failure
    metrics.AGENT_TOOL_RUNS.labels(tool.name, outcome).inc()
    return result


def _vocab(s: State) -> Any:
    """The Data Space's words, to say codes as names on the timeline; None when there are none."""
    return getattr(getattr(s.ctx, "layer", None), "vocabulary", None)


def _shown_args(step: p.PlanStep) -> dict[str, Any]:
    """Arguments as the timeline shows them: the code of an analysis is shown; nothing holds SQL."""
    return {k: v for k, v in step.args.items() if k != "sql"}


def over_budget(s: State) -> bool:
    """Whether the turn has spent its budget (AE-02): it then composes from what it found."""
    if s.budget is None:
        return False
    first = s.budget.stopped is None
    reason = s.budget.spent(s.step_runs)
    if reason is None:
        return False
    if first:
        turn_trace.stopped(reason)
        logger.info(
            "question %s: %s after %d tokens, %.1f s, %d steps",
            s.question_id,
            reason,
            s.budget.tokens(),
            s.budget.seconds(),
            s.step_runs,
        )
    return True


def after_act(s: State) -> str:
    assert s.plan is not None
    if s.cancelled:
        return "persist"
    if s.clarify is not None:
        return "persist"
    if over_budget(s):
        return "compose"
    if s.feedback is not None:
        # The plan did not validate before act (AE-20): the planner is told why.
        return "replan"
    if s.failed is not None:
        return "replan" if s.replans < MAX_REPLANS else "act"
    if s.step_runs >= MAX_STEP_RUNS:
        return "compose"
    if any(st.status == "pending" for st in s.plan.steps):
        return "act"
    return "review"


# ---------------------------------------------------------------- replan / review


def _nothing_to_run(s: State, new: p.Plan, done: list[p.PlanStep]) -> bool:
    """A replan with no step left to run while no step done has read anything, that neither asks
    back nor declines (an "answer" with no decline is that too: an empty analyze is refused by
    plan.validate)."""
    if new.mode == "ask" or (new.mode == "answer" and new.decline):
        return False
    kept = {st.id for st in done}
    if any(st.id not in kept and st.status == "pending" for st in new.steps):
        return False
    assert s.ctx is not None
    return not any(d.rows for d in s.ctx.ws.datasets.values()) and not s.ctx.ws.citations


def _renumber_retry(fresh: list[p.PlanStep], failed_id: str, next_id: int) -> None:
    """A replanned step written under the failed step's id gets a new one. The failed step stays
    on the record under its id, so the two collided and the plan was refused as a duplicate: the
    replanner's right fix of "luỹ kế đến hết tháng 6/2013" (the period alone, no running_total)
    never ran and the turn ended INSUFFICIENT_EVIDENCE (DS-AW, 03/12/2026). The step is the
    model's; only its id changes, and the new steps' references to it follow."""
    if not any(st.id == failed_id for st in fresh):
        return
    taken = {st.id for st in fresh}
    while f"s{next_id}" in taken:
        next_id += 1
    new_id = f"s{next_id}"
    for st in fresh:
        if st.id == failed_id:
            st.id = new_id
        st.depends_on = [new_id if d == failed_id else d for d in st.depends_on]


def _next_id(steps: list[p.PlanStep]) -> int:
    """The number a new step may take. Counted by length, it was a done step's once an earlier
    failed step had left the plan, and the step the replanner wrote under it was dropped."""
    numbers = [int(m.group(1)) for st in steps if (m := re.fullmatch(r"s(\d+)", st.id))]
    return max([len(steps), *numbers]) + 1


async def replan(s: State) -> None:
    assert s.plan is not None and (s.failed is not None or s.feedback is not None)
    failed, s.failed = s.failed, None
    feedback, s.feedback = s.feedback, None
    s.replans += 1
    done = [st for st in s.plan.steps if st.status == "done"]
    system = _planner_system(s)
    if failed is not None:
        ask = prompts.REPLAN.format(
            failed=failed.id, why=failed.observation[:500], next_id=_next_id(s.plan.steps)
        )
        why = narrate.reader(failed.observation.split(";")[0], _vocab(s))[:160]
    else:
        ask = prompts.REPLAN_CHECK.format(why=feedback, next_id=_next_id(s.plan.steps))
        why = str(feedback)[:160]
    user = f"{_situation(s)}\n\n{_progress(s)}\n\n" + ask
    async with turn_trace.stepping("replan", title="Điều chỉnh kế hoạch", target=why) as handle:
        try:
            new = await _ask_plan(s, system, user)
            if _nothing_to_run(s, new, done):
                # The replanner said what to do in its thought ("cần dùng explore_sql trên
                # yellow_trip…") and wrote no step, with nothing read yet: the turn ended as
                # INSUFFICIENT_EVIDENCE on six DS-TLC questions (03/12/2026). Asked once more to
                # write it as a step; what the step is stays the model's.
                new = await _ask_plan(s, system, user + "\n\n" + prompts.REPLAN_EMPTY)
        except (ModelUnavailable, p.PlanInvalid) as exc:
            s.model_lost = s.model_lost or isinstance(exc, ModelUnavailable)
            handle.status, handle.summary = "failed", "Giữ kế hoạch cũ."
            return
        kept = {st.id: st for st in done}
        fresh = [st for st in new.steps if st.id not in kept and st.status == "pending"]
        if failed is not None:
            _renumber_retry(fresh, failed.id, _next_id(s.plan.steps))
        steps = [*done, *fresh]
        for st in steps[len(done) :]:
            st.depends_on = [d for d in st.depends_on if d in {x.id for x in steps}]
        assert s.ctx is not None
        read = bool(done) and any(d.rows for d in s.ctx.ws.datasets.values())
        rebuilt = p.Plan(
            goal=new.goal or s.plan.goal,
            thought=new.thought,
            # "Answer from what was read" is still an analysis: the gates hold its figures. So is
            # an "answer" that writes steps to run: kept as "answer", validate() passed it
            # unchecked and present_gate let its figures through (C3, 13/12/2026).
            mode="analyze"
            if new.mode == "answer" and not new.decline and (read or fresh)
            else new.mode,
            clarification=new.clarification,
            options=new.options,
            decline=new.decline,
            steps=[*steps],
        )
        if failed is not None and len(steps) < p.MAX_STEPS:
            # The failed step stays on the record, after the ones that are done.
            rebuilt.steps.insert(len(done), failed.model_copy())
        s.plan = _bind_clarify(s, rebuilt)
        _declined(s)
        await _check_args(s)
        handle.detail = {
            "steps": p.view(s.plan),
            "thought": narrate.reader(new.thought, _vocab(s)),
        }


# Tools that only look up or read one governed figure: a plan made of them alone is a simple
# question, which needs neither the sufficiency review nor the reviewer of the draft (RES-05):
# its numbers are checked by rule (verify.py, grounded.py) whatever the model writes.
SIMPLE_TOOLS = frozenset({"search_catalog", "describe_metric", "search_values", "query_metric"})


def simple(s: State) -> bool:
    if s.plan is None or s.plan.mode != "analyze" or s.ctx is None:
        return False
    queried = [st for st in s.plan.steps if st.tool == "query_metric"]
    return (
        all(st.tool in SIMPLE_TOOLS for st in s.plan.steps)
        and len(queried) <= 1
        and len(s.ctx.ws.datasets) <= 1
    )


async def review(s: State) -> None:
    assert s.plan is not None
    if s.reviews >= MAX_REVIEWS or not s.ctx or not s.ctx.ws.datasets or simple(s):
        s.reviews = MAX_REVIEWS
        return
    s.reviews += 1
    system = prompts.REVIEW.replace("{tools}", _tool_cards())
    try:
        reply = await s.model.json_chat(
            "planner", system, f"{_situation(s)}\n\n{_progress(s)}", ReviewReply, max_tokens=1200
        )
    except ModelUnavailable:
        s.model_lost = True
        return
    if reply.content.enough or not reply.content.steps:
        return
    known = {st.id for st in s.plan.steps}
    added = []
    for st in reply.content.steps[: p.MAX_STEPS - len(s.plan.steps)]:
        if st.tool not in TOOLS or st.id in known:
            continue
        st.status = "pending"
        st.depends_on = [d for d in st.depends_on if d in known]
        known.add(st.id)
        added.append(st)
    if added:
        s.plan.steps.extend(added)
        await turn_trace.record_step(
            "review",
            title="Rà soát",
            target=reply.content.reason[:160],
            detail={"added": [st.instruction for st in added]},
        )


def after_review(s: State) -> str:
    assert s.plan is not None
    if over_budget(s):
        return "compose"
    return "act" if any(st.status == "pending" for st in s.plan.steps) else "compose"


# ---------------------------------------------------------------- compose


def _unnamed_quantity(s: State) -> list[str]:
    """The question's quantity words no certified reading covers.

    When the turn read certified metrics, those readings must name the quantity. A turn whose
    only readings are explore_sql is the space's tables: the catalogue not naming the quantity
    is not a gap to hand back.
    """
    assert s.ctx is not None and s.plan is not None
    if s.plan.mode != "analyze":
        return []
    datasets = list(s.ctx.ws.datasets.values())
    if datasets and all(d.tool == "explore_sql" for d in datasets):
        return []
    vocab = s.ctx.layer.vocabulary
    readings = [d.reading for d in datasets if d.reading]
    words = quantity_words(
        s.ctx.question,
        vocab,
        today=s.ctx.today,
        group_by=[g for r in readings for g in r.get("group_by", [])],
        filters={k: v for r in readings for k, v in (r.get("filters") or {}).items()},
    )
    if not readings:
        return []
    by_code = {m.code: m for m in vocab.metrics}
    # Only a metric's reading names a metric: a count over a collection's extracted rows (DI-17)
    # or a document's cell carries none, and read as one it raised KeyError and lost the turn.
    readings = [r for r in readings if r.get("metric")]
    if not readings:
        return []
    # Every reading's metric called by its name: the words left are how the question is said.
    if all(
        r["metric"] in by_code
        and names_metric(
            s.ctx.question, by_code[r["metric"]], vocab, member_named=bool(r.get("filters"))
        )
        for r in readings
    ):
        return []
    named: set[str] = set()
    for r in readings:
        if r["metric"] in by_code:
            named |= metric_words(by_code[r["metric"]], vocab)
    return unnamed(words, named)


def _named_members(s: State, shortest: int = 3) -> list[tuple[str, str, str]]:
    """The dimension members the question names, by label or approved synonym, as (dimension,
    code, label). Uses value retrieval (exact then near match) over value_index and, when that is
    empty, the column-profile supplements the loader added (RES-03). `shortest`: the fewest
    characters a label or synonym is read by (the guard reads three, the planner's hint two)."""
    assert s.ctx is not None
    text = f" {norm(s.ctx.question)} "
    vocab = s.ctx.layer.vocabulary
    # A member whose name a metric's name or synonym holds is that metric: "units" of "Top 3
    # products by units sold" and "revenue" of "Internet revenue by product category" are accounts
    # of the finance cut too, and the turn replanned three times to filter on them, then was
    # refused as "Chưa lọc theo Units" (DS-AW eval, 02/12/2026).
    metric_phrases = {f" {norm(m.name)} " for m in getattr(vocab, "metrics", ())} | {
        f" {phrase} " for phrase, target in vocab.synonyms.items() if target[0] == "metric"
    }
    found: dict[tuple[str, str], str] = {}
    for hit in sem_value_retrieval(s.ctx.question, vocab.values):
        label = norm(hit.label)
        if len(label) < shortest or label.replace(" ", "").isdigit():
            continue
        if any(f" {label} " in phrase for phrase in metric_phrases):
            continue
        found[(hit.dimension_code, hit.value_code)] = hit.label
    for phrase, target in vocab.synonyms.items():
        if target[0] == "value" and len(phrase) >= shortest and f" {phrase} " in text:
            found.setdefault((target[1], target[2]), phrase)
    return [(dim, code, label) for (dim, code), label in found.items()]


def _members_hint(s: State) -> str:
    """The members the question seems to name, offered to the planner and the executor as data:
    a 14B planner left "Trade Sales", "Components", "Europe" out of its filters and the turn was
    refused as "Chưa lọc theo …" (DS-AW wave 1, 02/12/2026). A hint only: the model decides
    whether the question limits to it, and nothing here binds or rewrites its arguments."""
    layer = getattr(s.ctx, "layer", None)
    if layer is None:
        return ""
    names = {d.code: d.name for d in layer.vocabulary.dimensions}
    lines = [
        f'"{label}" → chiều {dim} ({names.get(dim, dim)}), mã giá trị "{code}":'
        f' filters {{"{dim}": ["{code}"]}}'
        for dim, code, label in _named_members(s, shortest=2)
    ]
    if not lines:
        return ""
    return (
        "<members>\n"
        + "\n".join(lines)
        + "\n</members>\nGợi ý: các giá trị trên là của chỉ mục giá trị khớp với chữ trong câu"
        " hỏi; câu hỏi giới hạn theo giá trị nào thì đưa nó vào filters của query_metric (không cần"
        " search_values), chữ chỉ trùng tình cờ thì bỏ qua."
    )


def _dropped_members(s: State) -> list[str]:
    """Members the question names that no dataset took into account: not in a certified reading's
    filters, not a row of any dataset, not in the SQL the model wrote."""
    assert s.ctx is not None and s.plan is not None
    if s.plan.mode != "analyze":
        return []
    datasets = list(s.ctx.ws.datasets.values())
    named = _named_members(s)
    # One name may be a member of several cuts ("France": the sales territory, the country sold in,
    # the customer's country); taken into account along one of them, it is taken into account.
    # Read per cut, "Doanh số năm 2012 của vùng bán hàng France" filtered on the territory was sent
    # back four times for not filtering on the other two, and ended on another metric (DS-AW eval,
    # 02/12/2026). The cut it was filtered along need not be one value retrieval returned: it gave
    # "France" as the two countries only, and the territory filter was still sent back (03/12).
    filtered = {
        norm(str(v))
        for d in datasets
        for values in ((d.reading or {}).get("filters") or {}).values()
        for v in values
    }
    used = {
        label
        for _, code, label in named
        if {norm(code), norm(label)} & filtered
        or any(
            any(
                norm(str(v)) in {norm(code), norm(label)}
                for row in d.rows
                for v in row
                if v is not None
            )
            or (d.sql is not None and any(w in norm(d.sql) for w in {norm(code), norm(label)}))
            for d in datasets
        )
    }
    return list(dict.fromkeys(label for _, _, label in named if label not in used))


# Re-export for unit tests that asserted the old private helper (OP-5 moved it to present_gate).
_no_figure = present_gate.no_figure


def _facts_text(known: dict[str, verify.Fact]) -> str:
    return "\n".join(f"{{{{{k}}}}} = {f.shown} ({f.label})" for k, f in known.items())


async def _gate(s: State, hit: present_gate.GateHit) -> None:
    """A check compose cannot pass: the first time, its reason goes back to the replanner, which
    may still fetch what is missing (another period, a filter, another tool); after that the turn
    refuses with the check's reason and code (AGC-11). Empty feedback refuses at once (BR-178
    out-of-time)."""
    if hit.feedback and s.gate_retries < MAX_GATE_RETRIES:
        s.gate_retries += 1
        s.feedback = hit.feedback
        await turn_trace.record_step("recheck", target=hit.target, detail=hit.detail)
        return
    await turn_trace.record_step("refuse", target=hit.target, detail=hit.detail)
    s.refused = hit.target
    s.refusal_code = _code(hit.code)
    if s.model_lost and s.refusal_code is ErrorCode.INSUFFICIENT_EVIDENCE:
        # Nothing was read because the model went away (a replan, an executor), not because the
        # space has no evidence: said as the model being down, with retry.
        s.refused, s.refusal_code, s.failed_turn = MODEL_DOWN, ErrorCode.TOOL_UNAVAILABLE, True
    # What was published of the draft is not the answer: the refusal replaces it.
    s.composition = []


def _code(code: str) -> ErrorCode:
    try:
        return ErrorCode(code)
    except ValueError:
        return ErrorCode.INSUFFICIENT_EVIDENCE


async def compose(s: State) -> None:
    assert s.ctx is not None and s.plan is not None
    ws = s.ctx.ws
    # What an earlier attempt of the turn wrote was not kept (a gate sent it back): its sentences
    # are not "already said", or the next draft lost every one of them (Clothing 2013, 02/12).
    s.said = set()
    s.composition = []
    try:
        s.signals = await signals.read(s.ctx)
    except Exception:
        logger.exception("question %s: data signals not read", s.question_id)
    # Empty / out-of-time / no-figure first: they do not need the question text. Dropped members
    # and unnamed quantities do, and some unit fixtures only stub ws.
    hit = present_gate.before_write(
        mode=s.plan.mode,
        ws=ws,
        dropped_members=[],
        unnamed=[],
        out_of_time=list(s.signals.out_of_time),
        plan_steps=p.view(s.plan),
        denied=s.denied,
    )
    if hit is None:
        hit = present_gate.before_write(
            mode=s.plan.mode,
            ws=ws,
            dropped_members=_dropped_members(s),
            unnamed=_unnamed_quantity(s),
            out_of_time=[],
            plan_steps=p.view(s.plan),
        )
    if hit is None and s.gate_retries == 0:
        # Asked about once: a base with nothing in it may be the right one.
        hit = present_gate.empty_base(ws) if s.plan.mode == "analyze" else None
    if hit is not None:
        await _gate(s, hit)
        return
    if s.business_notes and targets.worth_asking(s.business_notes, ws):
        # AN-07: a figure read against the target a note sets for it, computed here, so the
        # answer says "đạt"/"chưa đạt" with tagged numbers instead of reading the figure blind.
        async with turn_trace.stepping(
            "compare_targets", title="So với mục tiêu", target="theo ghi chú nghiệp vụ"
        ) as handle:
            compared = await targets.compare(s.model, s.business_notes, ws, s.ctx.question)
            handle.detail = {
                "thought": f"{len(compared.rows)} chỉ tiêu có mục tiêu trong ghi chú"
                if compared
                else "Không ghi chú nào đặt mục tiêu cho số đã đọc",
            }
    known = verify.facts(ws)
    # The writer quotes from what it is shown, and the quote is checked against the passage the
    # search kept (its PASSAGE_CHARS): at 300 a meeting's decision past the middle of its passage
    # could be neither quoted nor kept (DA-15, DS-AW 13/12/2026).
    citations = "\n".join(
        f"[{c['index']}] {c['source']}: {c['snippet'][:PASSAGE_CHARS]}" for c in ws.citations
    )
    changes = _changes_text(s)
    # VALIDATE (ASK_ENGINE_SPEC §10): deterministic, so the reporter writes around a verdict it
    # was given and never chooses between the document's number and the data's.
    s.reconciliation = reconciled.check(s.ctx)
    user = (
        f"{_situation(s)}\n\n{_progress(s)}\n\n<facts>\n{_facts_text(known) or '(không có)'}\n</facts>"
        + (f"\n\n<citations>\n{citations}\n</citations>" if citations else "")
        + (f"\n\n<changes>\n{changes}\n</changes>" if changes else "")
        + (f"\n\n{reconciled.prompt(s.reconciliation)}" if s.reconciliation else "")
    )
    # The period labels where the data is (data_coverage, the planning probe) may be named
    # untagged as a dataset's period cells may ("dữ liệu có từ 2010-12 đến 2013-12"); its figures
    # may not.
    periods = [
        " ".join(_PERIOD_LABEL.findall(text))
        for text in [
            s.coverage,
            *(st.observation for st in s.plan.steps if st.tool == "data_coverage"),
        ]
    ]
    # A note's own figure (a target) may be written as the note writes it (notes.py).
    allowed = verify.allowed_numbers(
        s.ctx.question,
        ws,
        [c["source"] for c in ws.citations] + periods + space_notes.texts(s.business_notes),
    )
    async with turn_trace.stepping(
        "write_answer",
        title="Soạn câu trả lời",
        # Live: what the answer is written from (a count read "7 bảng" where the reader saw two
        # steps: the analysis of a change keeps a table per cut it tried).
        target="từ số liệu đã đọc" if s.ctx and s.ctx.ws.datasets else "",
    ) as handle:
        drafts: list[b.BlockDraft] = []
        errors: list[str] = []
        for _ in range(2):
            try:
                reply = await s.model.json_chat(
                    "responder",
                    prompts.REPORTER,
                    user + (f"\n\nLỗi block lần trước: {errors}" if errors else ""),
                    b.Composition,
                    # Thinking is on for this alias; leave room before the JSON object.
                    max_tokens=8192,
                )
            except ModelUnavailable:
                s.model_lost = True
                break
            s.headline = reply.content.headline
            # A kpi with no figure in it is no block, not a wrong one: dropped, the answer's figure
            # is then shown from its reading (_data_block). Kept, it failed the column contract
            # and the turn was refused over a right reading (Clothing 2013, 02/12/2026).
            drafts = _blocks_kept(reply.content, ws)
            errors = _draft_errors(drafts, ws, s.ctx.question)
            if not errors:
                break
        # Every draft is reviewed, a one-number answer too: it was where the markdown and the
        # callout said the same thing (02/12/2026), and latency is not weighed against quality.
        if drafts and not errors:
            drafts = await _reviewed(s, user, drafts)
            lost = _all_text_lost(drafts, known, allowed, _quoted(drafts, ws))
            if lost:
                drafts = await _rewritten(s, user, drafts, lost, known, allowed)
        # The headline is the answer's text when no markdown is left, and its line in lists: it
        # was never filled nor checked (F0, 17/11), so a tag leaked ("{{F1}} USD") and a number the
        # model typed was shown untraced.
        s.headline = (
            narrate.plain_words(verify.fill(s.headline, known, allowed).text.strip(), _vocab(s))
            if s.headline
            else ""
        )
        made = 0
        for d in drafts:
            block = _checked(s, d, known, allowed)
            if block is None:
                continue
            # The next questions say nothing about this one: an answer of them alone was drawn as
            # an empty turn (every sentence dropped for an untraced number, no dataset).
            if block["type"] != "follow_ups":
                made += 1
            await publish(
                str(s.question_id), "block", {"question_id": str(s.question_id), "block": block}
            )
            noted = await _chart_said(s, block)
            if noted is not None:
                await publish(
                    str(s.question_id), "block", {"question_id": str(s.question_id), "block": noted}
                )
        # OP-5: figure drafts that all miss the column contract must not fall through to a
        # silent full-table PRESENT — replan once, then hand over.
        contract_hit = present_gate.after_drafts(mode=s.plan.mode, drafts=drafts, made=made, ws=ws)
        if contract_hit is not None:
            handle.detail = {
                "blocks": [x["type"] for x in s.composition],
                "dropped_sentences": s.dropped_sentences,
                "dropped_causes": s.dropped_causes,
                "contract": contract_hit.detail,
            }
            await _gate(s, contract_hit)
            return
        _drop_empty_shown(s)
        # A series read with a shown one and still left out after the writer's revision is shown
        # as its table: the text announced it (b.sibling_series_left_out).
        shown_ids = {_shown_dataset(blk) for blk in s.composition if blk["type"] in _DATA_BLOCKS}
        for ds in b.sibling_series_left_out(shown_ids, ws):
            try:
                block = b.materialize(
                    b.BlockDraft(type="table", dataset=ds.id), ws, f"b{len(s.composition) + 1}"
                )
            except b.BlockError:
                continue
            s.composition.append(block)
            await publish(
                str(s.question_id), "block", {"question_id": str(s.question_id), "block": block}
            )
        if made and not any(blk["type"] in _DATA_BLOCKS for blk in s.composition):
            # Numbers were read and only words were kept (a callout, sentences dropped for a
            # typed number): "Doanh thu năm 2013" was answered with a note and no figure (F0).
            shown = _data_block(s, f"b{len(s.composition) + 1}")
            if shown is not None:
                s.composition.insert(0, shown)
                await publish(
                    str(s.question_id), "block", {"question_id": str(s.question_id), "block": shown}
                )
        if made == 0:
            # No model, or nothing it wrote held: the datasets speak for themselves.
            # Only readings that hold a figure, when one does: the fallback showed the NULL row of
            # a period with no data beside the one asked (18/11).
            held = [d for d in ws.datasets.values() if _holds_figures(d)]
            for ds in (held or list(ws.datasets.values()))[-3:]:
                block = b.materialize(
                    b.BlockDraft(type="table", dataset=ds.id), ws, f"b{len(s.composition) + 1}"
                )
                s.composition.append(block)
                await publish(
                    str(s.question_id), "block", {"question_id": str(s.question_id), "block": block}
                )
            if not ws.datasets:
                s.refused = "Chưa tìm được dữ liệu để trả lời câu hỏi này."
                # Nothing the turn read stands behind an answer (every cited sentence unbacked,
                # or nothing read at all): the evidence is not enough, or the model went away.
                s.refusal_code = (
                    ErrorCode.TOOL_UNAVAILABLE if s.model_lost else ErrorCode.INSUFFICIENT_EVIDENCE
                )
                s.failed_turn = s.model_lost
                if s.composition:
                    # Its next questions are kept, so the refusal is said in a block of its own.
                    block = {
                        "type": "callout",
                        "id": f"b{len(s.composition) + 1}",
                        "composed": True,
                        "tone": "warning",
                        "content": s.refused,
                    }
                    s.composition.insert(0, block)
                    await publish(
                        str(s.question_id),
                        "block",
                        {"question_id": str(s.question_id), "block": block},
                    )
        _drop_empty_shown(s)
        if s.reconciliation is not None and s.composition:
            # The server's blocks, filled from the sources: a conflict's warning and the two
            # figures lead the answer (both shown, each with its own label); the note follows it.
            made_here = reconciled.blocks(s.ctx, s.reconciliation, len(s.composition) + 1)
            s.composition[:0] = [x for x in made_here if x["type"] != "reconciliation"]
            s.composition += [x for x in made_here if x["type"] == "reconciliation"]
            for block in made_here:
                await publish(
                    str(s.question_id), "block", {"question_id": str(s.question_id), "block": block}
                )
        handle.detail = {
            "blocks": [x["type"] for x in s.composition],
            "dropped_sentences": s.dropped_sentences,
            "dropped_causes": s.dropped_causes,
            **(
                {"reconciliation": s.reconciliation.verdict} if s.reconciliation is not None else {}
            ),
        }
    _append_caveats(s)


_DATA_BLOCKS = frozenset({"kpi", "table", "chart"})
# Tools whose result is the space itself (what it holds, a cut's members): an answer of them
# stands on that read, with no figure or passage.
_SPACE_TOOLS = frozenset({"describe_space", "list_members"})


def _grounded(s: State) -> bool:
    """Whether what the turn would answer stands on something it read: a figure, a document
    passage its text cites, or a read of the space itself. A turn that ran no step (a greeting, a
    question about the agent) answers from nothing and is not held to this; one that ran steps is,
    whatever its plan became (a replan that could not validate falls back to mode "answer")."""
    assert s.ctx is not None
    if s.plan is None or (s.step_runs == 0 and s.plan.mode == "answer"):
        return True
    if any(f.get("value") is not None for f in _figures(s)):
        return True
    if any(st.status == "done" and st.tool in _SPACE_TOOLS for st in s.plan.steps):
        return True
    said = s.headline + json.dumps(s.composition, ensure_ascii=False, default=str)
    cited = {int(n) for n in re.findall(r"\[(\d{1,2})\]", said)}
    return any(c.get("type") == "document" and int(c["index"]) in cited for c in s.ctx.ws.citations)


def _changes_text(s: State) -> str:
    """F3: the direction each change explain_change compared went, as structured input for the
    reporter (prompts.REPORTER rule 8), so it can say a question's premise is false. No number and
    no sentence: the reporter writes the answer, its numbers through the totals' figure tags."""
    assert s.ctx is not None
    lines = []
    for change in getattr(s.ctx, "changes", None) or []:
        now, then = float(change["now"]), float(change["then"])
        went = "tăng" if now > then else "giảm" if now < then else "không đổi"
        base = (
            "cùng kỳ năm trước" if change["compare_to"] == "same_period_last_year" else "kỳ trước"
        )
        lines.append(f"{change['name']} kỳ {change['period']} so với {base}: {went}")
    return "\n".join(lines)


def _holds_figures(ds: Dataset) -> bool:
    """Whether a dataset holds a figure at all: a sum over no rows is one row of NULL ("Số cuộc
    gọi tổng đài" read for 12/2013, where the call centre has May 2014 only)."""
    found = _measure(ds) if ds.rows else None
    return found is not None and any(number(r[found[0]]) is not None for r in ds.rows)


def _read_nothing(s: State) -> bool:
    """The turn read the data, no reading holds a figure, and the answer shows none."""
    assert s.ctx is not None
    fetched = [d for d in s.ctx.ws.datasets.values() if d.tool in FETCHING]
    return (
        bool(fetched)
        and not any(_holds_figures(d) for d in fetched)
        and all(f.get("value") is None for f in _figures(s))
    )


def _drop_empty_shown(s: State) -> None:
    """A table, chart or KPI of a reading that holds no figure, beside readings that do, is not
    the answer: "Số cuộc gọi tổng đài tháng 5/2014" read 12/2013 first (NULL) then May 2014
    (43.349), and the answer showed the first, "—" (18/11)."""
    assert s.ctx is not None
    datasets = s.ctx.ws.datasets
    if not any(_holds_figures(d) for d in datasets.values() if d.tool in FETCHING):
        return
    s.composition = [
        blk
        for blk in s.composition
        if blk["type"] not in _DATA_BLOCKS
        or (ds := datasets.get(_shown_dataset(blk))) is None
        or _holds_figures(ds)
    ]


def _shown_dataset(block: dict[str, Any]) -> str:
    """The dataset a table or chart shows; a KPI names it on each of its items."""
    return block.get("dataset") or next(
        (it.get("dataset") or "" for it in block.get("items") or [] if isinstance(it, dict)), ""
    )


def _measure(ds: Dataset) -> tuple[int, list[int]] | None:
    """The column a dataset measures (the aggregate is written last, as _figures reads it) and
    the columns naming its rows."""
    numeric = [
        i
        for i in range(len(ds.columns))
        if ds.rows and all(number(r[i]) is not None for r in ds.rows if r[i] is not None)
    ]
    if not numeric:
        return None
    measure = numeric[-1]
    if (pair := compared(ds)) is not None:
        # A comparison: this period, not the period compared, which is written last.
        measure = pair[0]
    return measure, [i for i in range(len(ds.columns)) if i not in numeric]


def _numbers_read(ws: Workspace, last: Dataset) -> list[b.KpiDraft]:
    """What the turn's one-number results answer, when the writer showed none: the ratio a step
    computed of two metrics, else the metric read last for each of its periods. The last reading
    alone was the whole's revenue for "chiếm bao nhiêu phần trăm tổng doanh thu", and one year of
    "2012 so với 2011" (DS-AW eval, 03-04/12/2026)."""
    if b.one_value(last) is None:
        return []
    computed = next(
        (
            d
            for d in reversed(list(ws.datasets.values()))
            if d.tool == "analyze" and not d.inference
        ),
        None,
    )
    found = b.one_value(computed) if computed is not None else None
    if (
        computed is not None
        and found is not None
        and not b.is_change(found[1], b.period_changes(ws))
    ):
        return [b.KpiDraft(label=computed.title, dataset=computed.id, column=found[0])]
    metric = (last.reading or {}).get("metric")
    by_period: dict[str, tuple[Dataset, str]] = {}
    for d in ws.datasets.values():
        reading, one = d.reading or {}, b.one_value(d)
        if metric and one and reading.get("metric") == metric and reading.get("period"):
            # A period's filed figure beside its current one (BR-39) is a figure of its own: keyed
            # by the period alone, the filed one stood in for the current one (C4).
            filed = ", số đã nộp" if reading.get("filed") else ""
            by_period[f"{reading['period']}{filed}"] = (d, one[0])
    if len(by_period) < 2:
        return []
    return [
        b.KpiDraft(label=f"{column} {period}", dataset=d.id, column=column)
        for period, (d, column) in by_period.items()
    ]


def _data_block(s: State, block_id: str) -> dict[str, Any] | None:
    """The last dataset the turn read of the metric the question names, else the last it read,
    shown: a KPI for one number, else its table. The last alone was the calls read beside "Tỷ lệ
    sự cố trên 100 cuộc gọi", shown as its answer (DS-AW eval, 07/12/2026)."""
    assert s.ctx is not None
    ws = s.ctx.ws
    read = [d for d in ws.datasets.values() if d.tool in FETCHING and _holds_figures(d)]
    named = {d.id for d in b.named_readings(ws, s.ctx.question)}
    ds = next(
        (d for d in reversed(read) if d.id in named),
        read[-1] if read else None,
    )
    if ds is None or (found := _measure(ds)) is None:
        return None
    measure, names = found
    column = ds.columns[measure]
    kpis = _numbers_read(ws, ds)
    draft = (
        b.BlockDraft(type="kpi", kpis=kpis)
        if kpis
        else b.BlockDraft(type="kpi", kpis=[b.KpiDraft(label=column, dataset=ds.id, column=column)])
        if len(ds.rows) == 1 and not names and compared(ds) is None
        # A comparison shows both periods: a KPI of one row said this year alone (18/11).
        else b.BlockDraft(type="table", dataset=ds.id)
    )
    try:
        return b.materialize(draft, ws, block_id)
    except b.BlockError:
        return None


def _blocks_kept(reply: b.Composition, ws: Workspace) -> list[b.BlockDraft]:
    """The writer's blocks without the kpis that show no figure of their own."""
    drafts = [d for d in reply.blocks if d.type != "kpi" or d.kpis]
    return b.without_change_figures(b.without_repeats(drafts), ws)


def _draft_errors(drafts: list[b.BlockDraft], ws: Workspace, question: str) -> list[str]:
    """What the writer is told to fix in its draft; every draft is held to it, a revision too."""
    errors: list[str] = []
    for d in drafts:
        try:
            b.materialize(d, ws, "probe")
        except b.BlockError as exc:
            errors.append(f"{d.type}: {exc}")
        if why := b.one_number(d, ws):
            errors.append(f"{d.type}: {why}")
    if why := b.periods_left_out(drafts, ws):
        errors.append(f"kpi: {why}")
    if why := b.asked_left_out(drafts, ws, question):
        errors.append(f"kpi: {why}")
    if why := b.series_left_out(drafts, ws):
        errors.append(f"table: {why}")
    return errors


class AnswerReview(BaseModel):
    ok: bool = True
    problems: list[str] = Field(default_factory=list)


async def _reviewed(s: State, user: str, drafts: list[b.BlockDraft]) -> list[b.BlockDraft]:
    """The draft read once by a reviewer before it is sent, and rewritten once when the reviewer
    names problems (gpt-researcher's reviewer and revisor, with its ceiling: after one revision
    the draft goes out, so a picky reviewer cannot loop)."""
    assert s.ctx is not None
    draft = json.dumps([d.model_dump(exclude_defaults=True) for d in drafts], ensure_ascii=False)
    try:
        review = await s.model.json_chat(
            "planner",
            prompts.REVIEW_ANSWER,
            f"{user}\n\n<draft>\n{draft[:6000]}\n</draft>",
            AnswerReview,
            max_tokens=400,
        )
    except ModelUnavailable:
        return drafts
    problems = [p_ for p_ in review.content.problems if p_.strip()][:5]
    if review.content.ok or not problems:
        return drafts
    await turn_trace.record_step(
        "review_answer", target=problems[0][:160], detail={"problems": problems}
    )
    try:
        reply = await s.model.json_chat(
            "responder",
            prompts.REPORTER,
            f"{user}\n\nBản nháp trước:\n{draft[:6000]}\n\nNgười rà soát chỉ ra, hãy sửa đúng "
            "những điểm này:\n- " + "\n- ".join(problems),
            b.Composition,
            max_tokens=8192,
        )
    except ModelUnavailable:
        return drafts
    revised = _blocks_kept(reply.content, s.ctx.ws)
    if _draft_errors(revised, s.ctx.ws, s.ctx.question):
        # The draft passed these checks; a revision that lost a period's kpi went out in its place.
        return drafts
    s.headline = reply.content.headline or s.headline
    return revised or drafts


# What the reporter is told of a draft of tables with no sentence.
NO_TEXT = (
    "(bản nháp không có câu chữ nào: câu đầu phải trả lời thẳng câu hỏi bằng con số chính, rồi "
    "mới đến bảng)"
)
# At most this many dropped sentences are quoted back to the reporter, each cut to this length.
MAX_LOST_QUOTED = 8
LOST_CHARS = 300


def _draft_texts(drafts: list[b.BlockDraft]) -> list[str]:
    return [d.content for d in drafts if d.type in ("markdown", "callout") and d.content] + [
        item.text for d in drafts if d.type == "insights" for item in d.insights if item.text
    ]


def _quoted(drafts: list[b.BlockDraft], ws: Any) -> dict[int, set[str]]:
    """By passage, the numbers of the drafts' verbatim quotes found in it: a meeting's "tăng ngân
    sách quảng cáo thêm 15%", quoted from the recording's transcript, was dropped as a number
    traced to nothing and the answer refused (DA-15, DS-AW 13/12/2026). verify.fill lets only a
    sentence citing that passage hold them."""
    quotes = [(q.cite, q.quote) for d in drafts for q in d.quotes]
    return verify.quoted_numbers(quotes, verify.passages(ws)) if quotes else {}


def _all_text_lost(
    drafts: list[b.BlockDraft],
    known: dict[str, verify.Fact],
    allowed: set[str],
    quoted: dict[int, set[str]] | None = None,
) -> list[str]:
    """The sentences dropped, with why, when the number check keeps none of the draft's text;
    empty when some text holds or the draft wrote none."""
    texts = _draft_texts(drafts)
    if not texts and any(d.type in _DATA_BLOCKS for d in drafts):
        # Tables and no word: "Vì sao doanh thu taxi vàng tháng 3/2024 khác tháng 2/2024?" was
        # answered with three tables of contributions and no sentence (re5, 10/12/2026).
        return [NO_TEXT]
    lost: list[str] = []
    for text in texts:
        checked = verify.fill(text, known, allowed, quoted)
        if checked.text.strip():
            return []
        lost += checked.lost
    return lost


async def _rewritten(
    s: State,
    user: str,
    drafts: list[b.BlockDraft],
    lost: list[str],
    known: dict[str, verify.Fact],
    allowed: set[str],
) -> list[b.BlockDraft]:
    """The draft written once more when every sentence of it was dropped for a number that traced
    to no fact: the reporter typed "109%" for a ratio of 1,09 and "chênh lệch 1,35 triệu", and
    the answer was a table with no text (question 9490c8fd, 02/12/2026). It is told which
    sentences went and why; the second draft is kept only if some of its text holds."""
    assert s.ctx is not None
    quoted = [x[:LOST_CHARS] for x in lost[:MAX_LOST_QUOTED]]
    await turn_trace.record_step("rewrite_answer", target=quoted[0][:160], detail={"lost": quoted})
    draft = json.dumps([d.model_dump(exclude_defaults=True) for d in drafts], ensure_ascii=False)
    try:
        reply = await s.model.json_chat(
            "responder",
            prompts.REPORTER,
            f"{user}\n\nBản nháp trước:\n{draft[:6000]}\n\n"
            + (
                "Bản nháp này chỉ có bảng, không có câu chữ nào."
                if lost == [NO_TEXT]
                else "Mọi câu chữ của bản nháp này đều bị bỏ vì có số không truy được về "
                "<facts>:\n- " + "\n- ".join(quoted)
            )
            + "\nViết lại: câu đầu trả lời thẳng câu hỏi; mỗi số là một thẻ {{Fn}} có trong "
            '<facts>; một tỷ lệ viết theo phần trăm dùng thẻ có nhãn "(theo %)"; số do một đoạn '
            "tài liệu nói thì viết như đoạn viết, trong câu trích [n] của đoạn đó, có số ấy trong "
            "`quote`; số không có thẻ và không do đoạn nào nói thì nói bằng lời, không gõ số.",
            b.Composition,
            max_tokens=8192,
        )
    except ModelUnavailable:
        return drafts
    revised = _blocks_kept(reply.content, s.ctx.ws)
    if _draft_errors(revised, s.ctx.ws, s.ctx.question):
        return drafts
    if not _draft_texts(revised) or _all_text_lost(
        revised, known, allowed, _quoted(revised, s.ctx.ws)
    ):
        return drafts
    s.headline = reply.content.headline or s.headline
    return revised


def _label_only(text: str) -> bool:
    """A lead-in and nothing after it ("Lưu ý:"): what is left of a callout whose sentence was
    dropped for an untraced number, drawn as an empty warning box on the dev cluster."""
    bare = text.strip().strip("*_#> ").strip()
    return bare.endswith(":") and len(bare.split()) <= 3


# At most this many next questions under an answer (E5).
MAX_FOLLOW_UPS = 3


def _cut_exists(key: str, cuts: list[str]) -> bool:
    """A next question cut "theo X" names a cut there is: a dimension's name or a grain. "Biến
    động doanh thu theo từng dịch vụ Internet" named none (17/11)."""
    for pack in PACKS:
        if m := pack.unplaced_cut.search(key):
            after = key[m.start(1) :]
            unit = after.split(" ", 1)[0]
            return unit in pack.grain_units or any(after.startswith(c) for c in cuts if c)
    return True


def runnable_follow_ups(items: list[str], question: str, vocab: Any) -> list[str]:
    """The next questions worth a chip (E5): each once, not the question just asked, and naming a
    metric of the catalogue, so a click asks something the data answers on its own. The model
    also offered "Liệu có cần thu thập dữ liệu bổ sung cho kỳ này không?" (17/11)."""
    names = [norm(m.name) for m in getattr(vocab, "metrics", [])] if vocab is not None else []
    cuts = [norm(d.name) for d in getattr(vocab, "dimensions", [])] if vocab is not None else []
    seen = {norm(question)}
    kept: list[str] = []
    for item in items:
        text = item.strip()
        key = norm(text)
        if not text or key in seen:
            continue
        if names and not any(f" {n} " in f" {key} " for n in names):
            continue
        if cuts and not _cut_exists(key, cuts):
            continue
        seen.add(key)
        kept.append(text)
    return kept[:MAX_FOLLOW_UPS]


def _checked(
    s: State, d: b.BlockDraft, known: dict[str, verify.Fact], allowed: set[str]
) -> dict[str, Any] | None:
    assert s.ctx is not None
    cited = {int(c["index"]) for c in s.ctx.ws.citations}
    shown = verify.passages(s.ctx.ws)
    quotes: dict[int, list[str]] = {}
    for q in d.quotes:
        quotes.setdefault(q.cite, []).append(q.quote)
    quoted = verify.quoted_numbers([(q.cite, q.quote) for q in d.quotes], shown)
    used: dict[int, int] = {}

    def backed(text: str) -> str:
        # AC-05-04-04: a sentence citing a passage is backed by a quote found in it, or dropped.
        kept, unbacked = verify.backed(verify.repair_citations(text, cited), quotes, shown, used)
        s.unbacked += unbacked
        s.dropped_sentences += unbacked
        return kept

    if d.type in ("markdown", "callout") and d.content:
        checked = verify.fill(backed(d.content), known, allowed, quoted)
        s.numbers += checked.numbers
        s.dropped_sentences += checked.dropped
        text, repeated = verify.unsaid(
            narrate.plain_words(_no_cause(s, checked.text), _vocab(s)), s.said
        )
        s.dropped_sentences += repeated
        if not text.strip() or _label_only(text):
            return None
        d = d.model_copy(update={"content": text})
    if d.type == "follow_ups":
        kept_questions = runnable_follow_ups(
            [narrate.plain_words(i, _vocab(s)) for i in d.items], s.ctx.question, _vocab(s)
        )
        if not kept_questions:
            return None
        d = d.model_copy(update={"items": kept_questions})
    if d.type == "insights":
        kept = []
        for item in d.insights:
            checked = verify.fill(backed(item.text), known, allowed, quoted)
            s.numbers += checked.numbers
            s.dropped_sentences += checked.dropped
            text, repeated = verify.unsaid(
                narrate.plain_words(_no_cause(s, checked.text), _vocab(s)), s.said
            )
            s.dropped_sentences += repeated
            if text.strip():
                kept.append(item.model_copy(update={"text": text}))
        if not kept:
            return None
        d = d.model_copy(update={"insights": kept})
    if d.type == "hypothesis":
        # The one place a cause may be named; unchecked, it carries no number.
        hypotheses = [h for h in d.hypotheses if not re.search(r"\d", h.text)]
        if not hypotheses:
            return None
        d = d.model_copy(update={"hypotheses": hypotheses})
    if d.type == "recommendation":
        recommendations = []
        for r in d.recommendations:
            fields: dict[str, str | None] = {}
            for name in ("action", "condition", "watch"):
                value = getattr(r, name)
                if not value:
                    fields[name] = value
                    continue
                checked = verify.fill(value, known, allowed)
                s.numbers += checked.numbers
                s.dropped_sentences += checked.dropped
                fields[name] = (
                    narrate.plain_words(_no_cause(s, checked.text), _vocab(s)).strip() or None
                )
            if fields["action"]:
                recommendations.append(r.model_copy(update=fields))
        if not recommendations:
            return None
        d = d.model_copy(update={"recommendations": recommendations})
    try:
        block = b.materialize(d, s.ctx.ws, f"b{len(s.composition) + 1}")
    except b.BlockError:
        return None
    s.composition.append(block)
    return block


def _no_cause(s: State, text: str) -> str:
    """AL-08: the text without the sentences that word a cause; a cause is a hypothesis, said in
    its own block where the reader can check it."""
    kept, dropped = causal.without_causes(text)
    s.dropped_causes += dropped
    metrics.CAUSAL_DROPPED.inc(dropped)
    return kept


async def _chart_said(s: State, block: dict[str, Any]) -> dict[str, Any] | None:
    """AL-03: what the chart validator found, said beside the block: a chart it blocked was
    drawn as its table, and the callout says why; a chart it warned about is drawn with the
    note. A block caused by a declaration (a measure declared additive whose SQL is not) is filed
    for the steward in the Review Inbox."""
    found = block.get("chart_blocked") or block.get("chart_notes")
    if not found:
        return None
    assert s.ctx is not None
    chart_check.record(found["issues"])
    for issue in found["issues"]:
        if issue.get("proposal"):
            try:
                await chart_proposals.file(
                    org_id=s.ctx.org_id,
                    data_space_id=s.ctx.space_id,
                    user_id=s.ctx.user_id,
                    proposal=issue["proposal"],
                    reason=issue["detail"],
                )
            except Exception:
                logger.exception("chart_check proposal not filed")
    said = {
        "type": "callout",
        "id": f"b{len(s.composition) + 1}",
        "composed": True,
        "tone": "warning" if block.get("chart_blocked") else "info",
        "content": found["reason"],
    }
    s.composition.append(said)
    return said


FETCHING = frozenset(
    {
        "query_metric",
        "run_verified_query",
        "explore_sql",
        "search_documents",
        "forecast_metric",
        "count_documents",
        "sum_document_tables",
    }
)


def _append_caveats(s: State) -> None:
    assert s.ctx is not None
    ws = s.ctx.ws
    items = []
    used = {blk.get("dataset") for blk in s.composition} | {
        it.get("dataset")
        for blk in s.composition
        for it in blk.get("items", [])
        if isinstance(it, dict)
    }
    for ds in ws.datasets.values():
        if ds.id in used and ds.consensus is not None:
            # How many ways of writing the SQL agreed: the exploratory label says it.
            agreeing, written = ds.consensus
            items.append(
                f"{ds.title}: {TRUST_LABEL[ds.trust]}; {agreeing}/{written} cách viết cho cùng"
                " kết quả."
                + (
                    ""
                    if ds.agreement_clear
                    else " Nên kiểm lại trước khi dùng: các cách viết" " chưa đồng thuận rõ."
                )
            )
        elif ds.id in used and ds.tool == "group_by_meaning":
            # DA-02: the groups are a model's reading of names; the answer always says so.
            mapping = ws.get(str((ds.reading or {}).get("mapping") or ds.id))
            items.append(
                f"{ds.title}: nhóm do mô hình xếp theo nghĩa của tên (Khám phá), số do máy cộng"
                + (f"; giá trị nào vào nhóm nào xem ở “{mapping.title}”." if mapping else ".")
            )
        elif ds.id in used and ds.tool == "match_by_meaning":
            # DA-08: rows of two tables put side by side on pairs; a pair a steward approved is
            # no model's, so the model is named only when it made some.
            mapping = ws.get(str((ds.reading or {}).get("mapping") or ds.id))
            by_model = mapping is not None and any(r[-1] == "mô hình" for r in mapping.rows)
            items.append(
                f"{ds.title}: hai bảng nối theo cặp tên"
                + (
                    ", phần không trùng chữ do mô hình ghép theo nghĩa (Khám phá)"
                    if by_model
                    else " trùng chữ hoặc đã được duyệt"
                )
                + (f"; các cặp ở “{mapping.title}”." if mapping else ".")
            )
        elif used and ds.tool == "filter_by_meaning" and (ds.reading or {}).get("keep"):
            # DA-07: once the model picked the members, every figure read on them stands on that
            # pick, also a certified metric read again with them as filters; said once, by the
            # list of what was kept.
            reading = ds.reading or {}
            items.append(
                f"Các {reading.get('column')} thuộc “{reading.get('keep')}” do mô hình chọn theo"
                f" nghĩa của tên (Khám phá); danh sách ở “{ds.title}”."
            )
        elif ds.id in used and ds.tool == "forecast_metric":
            reading = ds.reading or {}
            algo = reading.get("algorithm") or "chưa rõ"
            cutoff = reading.get("cutoff_at") or "?"
            if reading.get("scenario_notice"):
                # A what-if: conditional, not causal (BR-173), in the studio's own words.
                items.append(f"{ds.title}: {reading['scenario_notice']}")
            else:
                items.append(
                    f"{ds.title}: dự báo thăm dò (mean + khoảng 80%/95%), không phải chỉ số "
                    f"chuẩn; mô hình {algo}; cắt dữ liệu tại {cutoff}."
                )
        elif ds.id in used and ds.trust not in ("certified", "verified"):
            items.append(f"{ds.title}: {TRUST_LABEL[ds.trust]}.")
        if ds.id in used and ds.coverage:
            items.append(f"{ds.title}: {ds.coverage}")
        if ds.id in used and ds.truncated:
            items.append(f"{ds.title}: kết quả bị cắt bớt, chỉ hiển thị một phần.")
    items += s.signals.caveats
    items += s.notes
    # Sentences the number check dropped are not said here: they were the draft's, the reader
    # never saw them, and the count stays in number_check and on the write_answer step.
    # A failed step is said only when it was to fetch data and nothing fetched with that tool
    # afterwards: a computation that failed, or a query a later one replaced, is on the timeline
    # and casts no doubt on figures that were all traced.
    steps = s.plan.steps if s.plan else []
    fetched = {st.tool for st in steps if st.status == "done"}
    failed = [
        st
        for st in steps
        if st.status == "failed" and st.tool in FETCHING and st.tool not in fetched
    ]
    if failed:
        items.append(
            f"{len(failed)} bước không thành công: "
            + "; ".join(st.instruction for st in failed)[:300]
        )
    if items:
        s.composition.append(
            {
                "type": "caveats",
                "id": f"b{len(s.composition) + 1}",
                "composed": True,
                "items": list(dict.fromkeys(items)),
            }
        )


# ---------------------------------------------------------------- persist


async def _record_conflict(s: State, ctx: ToolContext, answer_id: uuid.UUID) -> None:
    """The conflict the turn's comparison found, recorded with the answer (answer_conflicts.py).
    A failure to record it never takes the answer back."""
    found = s.reconciliation
    waiting = reconciled.waiting(ctx) if s.lost else None
    if found is None and waiting is None:
        return
    document = found.document if found is not None else waiting
    doc_ds = ctx.ws.get(document.figure_id) if document is not None else None
    cell = (doc_ds.cell or {}) if doc_ds is not None else {}
    data_ds = ctx.ws.get(found.data.figure_id.partition(":")[0]) if found is not None else None
    runs = data_ds.query_run_ids if data_ds is not None else []
    data_ref = next((u for raw in runs if (u := _as_uuid(raw)) is not None), None)
    try:
        await answer_conflicts.record(
            ctx.org_id,
            ctx.space_id,
            ctx.user_id,
            answer_id,
            found=found,
            data_ref=data_ref,
            document_ref=_as_uuid(cell.get("document_id")),
            waiting=waiting,
            lost="; ".join(s.lost) or None,
            run_ids=[u for raw in runs if (u := _as_uuid(raw)) is not None],
            purpose=getattr(ctx, "purpose", None),
        )
    except Exception:
        logger.exception("question %s: its conflict was not recorded", s.question_id)


def _as_uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value is not None else None
    except ValueError:
        return None


def _scope_noted(s: State, figures: list[dict[str, Any]], note: str) -> None:
    """An answer outside a data product says so: on each figure, so the label goes where the
    number goes (sessions, reports, bulletins), and among the answer's caveats (AC-07-13-07)."""
    for figure in figures:
        figure["scope_note"] = note
    for blk in s.composition:
        if isinstance(blk, dict) and blk.get("type") == "caveats":
            blk["items"] = list(dict.fromkeys([note, *blk.get("items", [])]))
            return
    s.composition.append(
        {"type": "caveats", "id": f"b{len(s.composition) + 1}", "composed": True, "items": [note]}
    )


# Figures kept from a table or chart when the answer has no KPI: the receipt and the eval read
# them; the rest stays in the query run.
MAX_SHOWN_FIGURES = 50


def _figure(
    key: str,
    label: str,
    value: float | None,
    unit: str | None,
    trust_label: str | None,
    runs: list[str],
    dimensions: dict[str, Any],
    origin: Mapping[str, Any] | None = None,
    version: str | None = None,
) -> dict[str, Any]:
    figure: dict[str, Any] = {
        "key": key,
        "label": label,
        "value": None if value is None else format(value, "f"),
        "unit": unit,
        "decimals": verify._decimals(value) if value is not None else 0,
        "dimensions": dimensions,
        "trust": trust_label,
        "display_state": "shown",
        "query_run_id": runs[0] if runs else None,
        "source": {"query_run_id": runs[0] if runs else None},
    }
    if version is not None:
        # The metric version the figure was compiled from: an export states its definition.
        figure["metric_version_id"] = version
    forecast = (origin or {}).get("forecast")
    if isinstance(forecast, Mapping):
        # AL-16: a forecast figure is exploratory and flagged, traced to its model version, not to
        # a query run.
        figure["flags"] = list(b.FORECAST_FLAGS)
        figure["model_version_id"] = forecast.get("model_version_id")
        figure["source"] = {"kind": "forecast", **forecast}
    return figure


# AL-16: a forecast's figures are its mean and the bounds of its 95% interval, each its own figure.
FORECAST_FIGURES = ("mean", "lo95", "hi95")


def _version_of(s: State, shown: Mapping[str, Any]) -> str | None:
    """The one metric version a block or KPI's dataset was read at, if it was read at one."""
    ws = s.ctx.ws if s.ctx is not None else None
    ds = ws.datasets.get(str(shown.get("dataset") or "")) if ws is not None else None
    versions = getattr(ds, "metric_version_ids", None) or []
    return str(versions[0]) if len(versions) == 1 else None


def _block_dataset(s: State, blk: Mapping[str, Any]) -> Dataset | None:
    ws = getattr(s.ctx, "ws", None)
    return ws.datasets.get(str(blk.get("dataset") or "")) if ws is not None else None


def _pair_shown(s: State, blk: Mapping[str, Any]) -> tuple[str, str] | None:
    """The columns of the period asked and of the one compared, when a block shows a comparison."""
    ds = _block_dataset(s, blk)
    found = compared(ds) if ds is not None else None
    return None if ds is None or found is None else (ds.columns[found[0]], ds.columns[found[1]])


def _unit_shown(s: State, blk: Mapping[str, Any], column: str) -> str | None:
    ds = _block_dataset(s, blk)
    return ds.unit_of(column) if ds is not None else blk.get("unit")


def _figures(s: State) -> list[dict[str, Any]]:
    """The answer's figures, each traced to its query runs (the receipt, the trust label and the
    eval read them): its KPIs, unless they only pick rows out of the breakdown it shows; else the
    measure of the first table or chart it shows (_shown_figures)."""
    out = []
    for blk in s.composition:
        if blk["type"] != "kpi":
            continue
        for i, it in enumerate(blk["items"]):
            out.append(
                _figure(
                    f"{blk['id']}-{i}",
                    it["label"],
                    it.get("value"),
                    it.get("unit"),
                    it.get("trust_label"),
                    it.get("query_run_ids") or [],
                    {},
                    it,
                    _version_of(s, it),
                )
            )
    shown = _shown_figures(s)
    if out and not _highlights(out, shown):
        return out
    return shown


# A question that asks for a part of a total: its share column is the answer, not a column beside it.
_SHARE_ASKED = re.compile(r"tỷ trọng|tỉ trọng|cơ cấu|chiếm|phần trăm|%|\bshare\b", re.IGNORECASE)


def _share_asked(s: State) -> bool:
    return bool(_SHARE_ASKED.search(str(getattr(s.ctx, "question", "") or "")))


def _analysis_column(column: str) -> bool:
    """A share an analysis adds beside the measure ("Tỷ trọng", explain_change's "Tỷ trọng đóng
    góp (%)"): "Vì sao doanh thu tháng 3 khác tháng 2" was scored on the contributions' shares
    (re5, 10/12/2026). A running sum is not one: it is asked for ("luỹ kế theo quý"), and taken
    out it left "Doanh thu đại lý luỹ kế theo quý năm 2012" scored on the quarters (re6)."""
    return column == query_tool.SHARE_COLUMN or column.startswith("Tỷ trọng")


def _highlights(kpis: list[dict[str, Any]], shown: list[dict[str, Any]]) -> bool:
    """Whether the KPIs are a few rows picked out of the breakdown the answer shows (its first and
    last month, its largest): "Số chuyến taxi vàng theo tháng trong quý 1/2024" showed the three
    months and two KPIs, and its figures were the two (re5, 10/12/2026)."""
    if len(shown) <= len(kpis):
        return False
    values = [float(f["value"]) for f in shown if f.get("value") is not None]
    return all(
        k.get("value") is not None
        and any(abs(float(k["value"]) - v) <= 1e-9 * max(1.0, abs(v)) for v in values)
        for k in kpis
    )


def _shown_figures(s: State) -> list[dict[str, Any]]:
    """The measure of the first table or chart the answer shows, row by row in the order shown,
    with the row's other cells as the figure's dimensions."""
    out: list[dict[str, Any]] = []
    for blk in s.composition:
        if blk["type"] == "chart":
            spec = blk["spec"]
            rows = spec["data"]
            measures = [y for y in spec["y_keys"] if _share_asked(s) or not _analysis_column(y)]
            measure = (measures or spec["y_keys"])[0]
            # Two periods are drawn the earlier first; the figure is the period asked's.
            if (pair := _pair_shown(s, blk)) is not None and pair[0] in spec["y_keys"]:
                measure = pair[0]
        elif blk["type"] == "table":
            rows = blk["rows"]
            numeric = [
                c
                for c in blk["columns"]
                if rows and all(number(r.get(c)) is not None for r in rows if r.get(c) is not None)
            ]
            if not numeric:
                continue
            # The aggregate is written last (a year or a code may be a number too); in a
            # comparison the last is the period compared, so this period is read first and, for
            # one row, both are the figures ("Doanh thu Internet năm 2013 so với cùng kỳ năm
            # trước" gave only last year's, 18/11).
            # A share or running sum beside the metric is not the figure: "Lãi gộp đại lý theo
            # loại đại lý" was scored on its shares, the metric's values read as dimensions
            # (re5, 10/12/2026).
            measures = [c for c in numeric if _share_asked(s) or not _analysis_column(c)]
            measure = (measures or numeric)[-1]
            pair = _pair_shown(s, blk)
            if pair is not None and pair[0] in numeric:
                measure = pair[0]
                if len(rows) == 1 and pair[1] in numeric:
                    return [
                        _figure(
                            f"{blk['id']}-{i}",
                            col,
                            number(rows[0].get(col)),
                            _unit_shown(s, blk, col),
                            blk.get("trust_label"),
                            blk.get("query_run_ids") or [],
                            {},
                            version=_version_of(s, blk),
                        )
                        for i, col in enumerate(pair)
                    ]
        else:
            continue
        # A forecast's last column is its upper bound, not what it forecasts.
        shown = (
            [c for c in FORECAST_FIGURES if rows and c in rows[0]]
            if blk.get("forecast")
            else [measure]
        ) or [measure]
        for i, row in enumerate(rows[:MAX_SHOWN_FIGURES]):
            for j, column in enumerate(shown):
                out.append(
                    _figure(
                        f"{blk['id']}-{i}" if j == 0 else f"{blk['id']}-{i}-{column}",
                        column,
                        number(row.get(column)),
                        _unit_shown(s, blk, column),
                        blk.get("trust_label"),
                        blk.get("query_run_ids") or [],
                        {k: v for k, v in row.items() if k not in shown},
                        blk,
                        _version_of(s, blk),
                    )
                )
        return out
    return out


def _consensus(s: State) -> tuple[int, int] | None:
    """The agreement of the model-written SQL the answer shows, for its confidence meter (R1-14);
    the weakest when it shows several."""
    assert s.ctx is not None
    used = {blk.get("dataset") for blk in s.composition} | {
        it.get("dataset")
        for blk in s.composition
        for it in blk.get("items", [])
        if isinstance(it, dict)
    }
    votes = [
        d.consensus for d in s.ctx.ws.datasets.values() if d.id in used and d.consensus is not None
    ]
    return min(votes, key=lambda v: v[0] / v[1] if v[1] else 0) if votes else None


def _text(s: State) -> str:
    parts = [blk["content"] for blk in s.composition if blk["type"] == "markdown"]
    return "\n\n".join(parts) or s.headline or (s.refused or "")


async def persist(s: State) -> None:
    assert s.ctx is not None
    ctx = s.ctx
    datasets = {
        ds.id: {
            "title": ds.title,
            "tool": ds.tool,
            "trust": ds.trust,
            "query_run_ids": ds.query_run_ids,
            "metric": (ds.reading or {}).get("metric"),
            # How it was read, for the next question of the conversation (F4: "Còn năm 2012?").
            "reading": {
                k: (ds.reading or {}).get(k)
                for k in ("metric", "metric_name", "period", "group_by", "filters")
            }
            if ds.reading
            else None,
        }
        for ds in ctx.ws.datasets.values()
    }
    plan_steps = {
        "engine": "agentic",
        "path": "agentic" if not s.deep else "agentic_deep",
        "goal": s.plan.goal if s.plan else "",
        "thought": s.plan.thought if s.plan else "",
        "steps": p.view(s.plan) if s.plan else [],
        "datasets": datasets,
        # OP-8: steward/analyst view without raw rows.
        "operator": operator_view.build(
            plan=s.plan,
            replans=s.replans,
            gate_retries=s.gate_retries,
            clarify=s.clarify is not None,
            cancelled=s.cancelled,
            dataset_trusts={ds.id: ds.trust for ds in ctx.ws.datasets.values() if ds.trust},
            audience=s.audience,
            stopped=s.budget.stopped if s.budget is not None else None,
        ),
    }
    refusal: dict[str, str] | None = None
    if s.cancelled:
        turn_trace.cancelled()
        await publish(str(s.question_id), "cancelled", {"question_id": str(s.question_id)})
        kind, status, text = "refusal", "failed", "Đã dừng lượt phân tích theo yêu cầu của bạn."
        refusal = {"code": "CANCELLED", "next_action": "retry"}
        s.composition = []
    elif s.clarify is not None:
        kind, status = "clarification", "clarifying"
        text = s.clarify.question
        s.composition = [
            {"type": "markdown", "id": "b1", "composed": True, "content": s.clarify.question},
            *(
                [{"type": "follow_ups", "id": "b2", "composed": True, "items": s.clarify.options}]
                if s.clarify.options
                else []
            ),
        ]
        await turn_trace.record_step(
            "ask_user", target=text[:160], detail={"question": text, "options": s.clarify.options}
        )
    elif s.refused is not None and not s.composition:
        kind, text = "refusal", s.refused
        status = "failed" if s.failed_turn else "refused"
        refused_as = s.refusal_code or ErrorCode.NO_DATA_FOR_PERIOD
        refusal = {"code": refused_as.value, "next_action": NEXT_ACTION[refused_as].value}
    elif _read_nothing(s):
        # Every reading came back empty and the answer holds no figure: it says there is no data
        # ("… năm 2013 không khả dụng"), which is a refusal with its reason, not a data answer
        # (the budget scenario ends in 2011; 18/11).
        kind, status, text = "refusal", "refused", _text(s) or "Không có dữ liệu cho câu hỏi này."
        refusal = {"code": "NO_DATA_FOR_PERIOD", "next_action": "rephrase"}
    elif not _grounded(s):
        # An answer with no figure, no cited passage and no read of the space itself stands on
        # nothing (the model went away mid-turn and the replan with it): a refusal, never an
        # "answered" turn of words alone.
        ungrounded = ErrorCode.TOOL_UNAVAILABLE if s.model_lost else ErrorCode.INSUFFICIENT_EVIDENCE
        kind, status = "refusal", "failed" if s.model_lost else "refused"
        text = MODEL_DOWN if s.model_lost else Refusal.of(ungrounded).message
        refusal = {"code": ungrounded.value, "next_action": NEXT_ACTION[ungrounded].value}
        s.composition = []
        await turn_trace.record_step(
            "refuse", target=text[:160], detail={"ungrounded": True, "code": ungrounded.value}
        )
    else:
        kind = "data" if ctx.ws.datasets else ("document" if ctx.ws.citations else "data")
        status, text = "answered", _text(s)
    figures = _figures(s)
    follow_ups: list[str] = next(
        (blk["items"] for blk in s.composition if blk["type"] == "follow_ups"), []
    )
    chart = next((blk["spec"] for blk in s.composition if blk["type"] == "chart"), None)
    answer_id = uuid7()
    # AE-05: an answer with figures is sealed in a receipt, each figure from its query run.
    runs = (
        await receipts.runs_of(ctx.org_id, ctx.user_id, figures)
        if kind in ("data", "mixed") and figures
        else {}
    )
    # BR-175 (UC-07-13): in or out of a data product of the Data Space; an answer whose figures
    # cannot be sealed cannot be in scope, its receipt being what the product commits to.
    scope = (
        await product_scope.classify(ctx.org_id, ctx.space_id, figures)
        if kind in ("data", "mixed") and figures
        else product_scope.Scope()
    )
    if scope.scope == "in_scope" and len(receipts.query_figures(figures, runs)) < len(
        {str(f.get("key")) for f in figures if f.get("value") is not None}
    ):
        # A figure the receipt cannot replay is not committed to: out of the product.
        scope = product_scope.Scope("out_of_scope", note=product_scope.OUTSIDE)
    if scope.note:
        _scope_noted(s, figures, scope.note)
    async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
        question = await session.get(qa.Question, s.question_id, with_for_update=True)
        if not _open(question, s.edited_plan_id):
            return
        assert question is not None
        plan_id = await _plan_row(
            session,
            org_id=ctx.org_id,
            question_id=s.question_id,
            edited_plan_id=s.edited_plan_id,
            steps=plan_steps,
            chips=space_glossary.readings(s.ctx.question, s.glossary),
        )
        await session.flush()
        number_check: dict[str, Any] = {
            "numbers_total": s.numbers + len(figures),
            "traced": s.numbers + len(figures),
            "untraceable_draft": s.dropped_sentences,
            "regenerated": 0,
            "sentences_dropped": s.dropped_sentences,
            "causes_dropped": s.dropped_causes,
            "claims_dropped": s.unbacked,
            "untraceable_final": 0,
        }
        if refusal is not None:
            number_check = {"refusal": refusal}
        code, envelope = answer_trust.trust(
            "agentic",
            kind,
            figures=figures,
            blocks=[blk for blk in s.composition if isinstance(blk, dict)],
            cited=bool(ctx.ws.citations),
            stopped=s.budget.stopped if s.budget is not None else None,
            ceiling=answer_trust.TrustCode.EXPLORATORY if s.signals.quality_warned else None,
            why=s.signals.quality_warned,
            reconciliation=s.reconciliation.note() if s.reconciliation is not None else None,
        )
        session.add(
            qa.Answer(
                id=answer_id,
                org_id=ctx.org_id,
                question_id=s.question_id,
                plan_id=plan_id,
                kind=kind,
                text=text,
                figures=figures,
                chart_spec=chart,
                citations=ctx.ws.citations,
                follow_ups=follow_ups,
                blocks=s.composition,
                trust_code=code.value,
                envelope=envelope,
                number_check=verify_answer(
                    kind,
                    number_check,
                    figures=figures,
                    citations=ctx.ws.citations,
                    consensus=_consensus(s),
                )
                if kind not in ("refusal",)
                else number_check,
                agent_name=AGENT_NAME,
                latency_ms=int(
                    (datetime.datetime.now(datetime.UTC) - s.started).total_seconds() * 1000
                ),
                product_scope=scope.scope,
                data_product_id=scope.product.id if scope.product else None,
            )
        )
        sealed = receipts.query_figures(figures, runs)
        if sealed:
            await session.flush()
            await receipts.seal(
                session,
                receipts.Receipt(
                    org_id=ctx.org_id,
                    answer_id=answer_id,
                    question_id=s.question_id,
                    plan_id=plan_id,
                    engine="agentic",
                    trust_code=code.value,
                    compiler_version=receipts.NO_COMPILER,
                    runtime_version=receipts.RUNTIME_VERSION,
                    knowledge_mode=question.knowledge_mode,
                    knowledge_at=question.knowledge_at,
                    models=turn_trace.models_called(),
                    product=scope.product,
                ),
                sealed,
            )
        question.status = status
        if status == "answered":
            question.answered_at = func.now()
    await _record_conflict(s, ctx, answer_id)
    s.answered = status == "answered"
    trusts = sorted(
        {
            str(blk.get("trust_label") or blk.get("trust") or "")
            for blk in s.composition
            if isinstance(blk, dict)
        }
        - {""}
    )
    payload = stream_contract.final_payload(
        question_id=str(s.question_id),
        answer_id=str(answer_id),
        kind=kind,
        status=status,
        headline=s.headline,
        text=text,
        blocks=list(s.composition),
        trust_summary=" · ".join(trusts) if trusts else None,
    )
    payload["trust_code"] = code.value
    event = {"clarification": "clarification", "refusal": "answer"}.get(kind, "answer")
    await publish(str(s.question_id), event, payload)
    await publish(str(s.question_id), "done", {**payload, "status": status})


# ---------------------------------------------------------------- the graph


# How often a running node looks for the asker's stop request (a Redis GET each time).
CANCEL_POLL_SECONDS = 1.0


def _cancellable(node: Node[State]) -> Node[State]:
    """`node`, stopped as soon as the asker cancels: checked before it starts and every
    CANCEL_POLL_SECONDS while it runs, so a long query, analysis or model call is cut off rather
    than finished and thrown away. Steps it left running are recorded as skipped."""

    async def run(s: State) -> None:
        if await is_cancel_requested(str(s.question_id)):
            s.cancelled = True
            return
        task = asyncio.ensure_future(node(s))
        while True:
            done, _ = await asyncio.wait({task}, timeout=CANCEL_POLL_SECONDS)
            if done:
                return task.result()
            if await is_cancel_requested(str(s.question_id)):
                break
        task.cancel()
        await asyncio.wait({task})
        if not task.cancelled() and task.exception() is not None:
            logger.warning("question %s: node failed while cancelled", s.question_id)
        s.cancelled = True
        for step in s.plan.steps if s.plan else []:
            if step.status == "running":
                step.status = "skipped"

    return run


def _or_stop(router: Router[State]) -> Router[State]:
    """A cancelled turn goes straight to persist, whatever the node would route to."""
    return lambda s: "persist" if s.cancelled else router(s)


def _graph() -> StateGraph[State]:
    g: StateGraph[State] = StateGraph()
    g.node("prepare", prepare).route("prepare", lambda s: END if s.ended else "plan")
    g.node("plan", _cancellable(plan)).route(
        "plan",
        lambda s: "persist"
        if s.cancelled
        else "persist"
        if s.clarify is not None or s.refused is not None
        else "compose"
        if s.plan is not None and s.plan.mode == "answer"
        else "act",
    )
    g.node("act", _cancellable(act)).route("act", after_act)
    g.node("replan", _cancellable(replan)).route(
        "replan",
        _or_stop(
            lambda s: "persist"
            if s.clarify is not None or s.refused is not None
            else "compose"
            if over_budget(s)
            else "act"
        ),
    )
    g.node("review", _cancellable(review)).route("review", _or_stop(after_review))
    g.node("compose", _cancellable(compose)).route(
        "compose",
        _or_stop(lambda s: "replan" if s.feedback is not None else "persist"),
    )
    g.node("persist", persist).edge("persist", END)
    return g


GRAPH = _graph()


async def run(
    event: Event,
    question_id: uuid.UUID,
    model: Gateway | None,
    *,
    edited_plan_id: uuid.UUID | None = None,
) -> None:
    """The turn, to its end: an answer, a question back, or a refusal that says why.
    `edited_plan_id`: the plan version the person edited (UC-01-03), answered from its chips."""
    if model is None:
        # No gateway configured: the same refusal as a model that does not answer.
        await _end_with(
            event,
            question_id,
            Refusal.of(
                ErrorCode.TOOL_UNAVAILABLE, message=MODEL_DOWN, next_action=NextAction.RETRY
            ),
            status="failed",
            edited_plan_id=edited_plan_id,
        )
        return
    state = State(event=event, question_id=question_id, model=model, edited_plan_id=edited_plan_id)
    await publish(str(question_id), "planning", {"question_id": str(question_id)})
    await publish(
        str(question_id),
        "progress",
        {
            "question_id": str(question_id),
            "phase": "planning",
            "message": stream_contract.progress_message(phase="planning"),
        },
    )
    try:
        await GRAPH.run(state, max_steps=64)
    except Exception:
        if state.plan is None:
            # Nothing was shown but a planning step: the person is told it failed, and may retry.
            logger.exception("question %s: agentic turn failed before planning", question_id)
            await _end_with(
                event,
                question_id,
                Refusal.of(ErrorCode.TOOL_UNAVAILABLE, detail_id=str(question_id)),
                status="failed",
                edited_plan_id=edited_plan_id,
            )
            return
        raise
    if state.answered:
        await _remember(state)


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
                # As every refusal keeps it (questions._refuse): the code and what to do about it.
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


async def _remember(s: State) -> None:
    """After the answer is out: what the person said that should outlive the conversation, kept
    for their next ones (memory.py). Never in the way of the turn."""
    assert s.ctx is not None
    ctx = s.ctx
    payload = s.event.payload or {}
    # An eval asks as the person but is not them: the DS-AW eval left "trình bày bằng tiếng Trung,
    # liệt kê theo tiểu nhóm" in helios-admin's memory, and every later question was cut by
    # sub-category, one answered in Chinese (17/11).
    if payload.get("eval_run_id") or payload.get("remember") is False:
        return
    if not memory.worth_remembering(ctx.question):
        return
    fetched = {
        n
        for ds in ctx.ws.datasets.values()
        for row in ds.rows
        for v in row
        if number(v) is not None
        for n in re.findall(r"\d+(?:[.,]\d+)*", str(v))
    } | {n for f in verify.facts(ctx.ws).values() for n in re.findall(r"\d+(?:[.,]\d+)*", f.shown)}
    try:
        ops = await memory.extract(
            s.model,
            question=ctx.question,
            answer=_text(s),
            history=s.history,
            known=s.memories,
            fetched_numbers=fetched,
        )
        kept = await memory.store(ctx.org_id, ctx.space_id, ctx.user_id, s.question_id, ops)
        if kept:
            await turn_trace.record_step(
                "remember",
                target=f"Ghi nhớ {kept} điều cho các hội thoại sau",
                detail={"kinds": [op.kind for op in ops]},
            )
    except Exception:
        logger.exception("question %s: memory not stored", s.question_id)

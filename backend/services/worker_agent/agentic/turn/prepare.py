"""The prepare node: the question, its history, scope and catalog."""

from __future__ import annotations

import datetime
import logging
import re
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select

from libs import clock
from libs.contracts.v1.errors import ErrorCode, NextAction, Refusal
from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import org as org_models
from libs.dataagent_db.models import qa
from services.worker_agent import (
    asking,
    clarify_policy,
)
from services.worker_agent.agentic import budget as agent_budget
from services.worker_agent.agentic import (
    corpus,
    deep_skill,
    investigation,
    memory,
    narrate,
)
from services.worker_agent.agentic import data_elements as space_data_elements
from services.worker_agent.agentic import edited as edits
from services.worker_agent.agentic import glossary as space_glossary
from services.worker_agent.agentic import notes as space_notes
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.tools import TOOLS, Clarify, ToolContext
from services.worker_agent.agentic.tools.coverage import for_planning
from services.worker_agent.agentic.turn.state import (
    COVERAGE_METRICS,
    HISTORY_TURNS,
    MAX_VERIFIED,
    ROLE,
    State,
    _edited_plan,
    _end_with,
    _open,
    _vocab,
)
from services.worker_agent.agentic.workspace import (
    Workspace,
)
from services.worker_agent.data_scope import DataScope
from services.worker_agent.model_profile import grown
from services.worker_agent.query.scope import can_ask_data_space
from services.worker_agent.semantic import uncertified, visible_members
from services.worker_agent.semantic.loader import Overlay, load
from services.worker_agent.sqlgen import verified as verified_queries
from services.worker_agent.understand import analyst, slots
from services.worker_agent.understand.text import find_period, norm

logger = logging.getLogger(__name__)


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


def _registry(scope: DataScope | None = None) -> dict[str, type[BaseModel]]:
    """Each tool the turn may use with its arguments' model: the capabilities and ports a plan is
    checked against."""
    return {
        name: tool.Args for name, tool in TOOLS.items() if scope is None or scope.admits_tool(name)
    }


def _validated(s: State, plan: p.Plan) -> p.Plan:
    """AE-20: the plan checked against the registry, its ports and what the budget has left."""
    left = None if s.budget is None else s.budget.limits.steps - s.step_runs
    if s.edited is not None and not any(st.tool == edits.QUERY_TOOL for st in plan.steps):
        # UC-01-03: the person set the reading; a plan that does not read it is not this turn's.
        raise p.PlanInvalid(
            f"người hỏi đã sửa kế hoạch: cần bước {edits.QUERY_TOOL} theo các chip đã sửa"
        )
    return p.validate(plan, _registry(getattr(s.ctx, "scope", None)), steps_left=left)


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
        asked_agent, asked_version = question.agent_id, question.agent_config_version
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
    # The scope bounds what every tool reads (data_scope.py): a question asked of an agent version
    # takes that version's, from its own columns (so plan.edited is held too); an eval run or a
    # notebook turn carries it in the payload; a person's question carries none.
    if asked_agent is not None and asked_version is not None:
        raw_scope = await asking.asked_scope(event.org_id, user_id, asked_agent, asked_version)
        if raw_scope is None:
            logger.error("question %s: agent_unavailable", s.question_id)
            await _end_with(
                event,
                s.question_id,
                Refusal.of(
                    ErrorCode.AGENT_CONFIG_ERROR,
                    message="Agent đã chọn không còn phiên bản này; hãy chọn lại agent.",
                    next_action=NextAction.REPHRASE,
                    detail_id=str(s.question_id),
                ),
                status="failed",
                edited_plan_id=s.edited_plan_id,
            )
            s.ended = True
            return
    else:
        raw_scope = (event.payload or {}).get("data_scope")
    scope = DataScope.of(raw_scope) if raw_scope else None
    async with scoped_session(ROLE, event.org_id, event.payload.get("user_id")) as session:
        question = await session.get(qa.Question, s.question_id)
        assert question is not None
        conversation = await session.get(qa.Conversation, question.conversation_id)
        assert conversation is not None
        today = question.as_of or clock.today(await clock.space_zone(session, space_id))
        # A proposal's evidence (an eval run, eval_jobs/): the layer as the proposal would leave it.
        layer = await load(session, space_id, Overlay.of(event.payload.get("overlay")))
        if scope is not None:
            scope.bound(layer)
        await visible_members.bound(session, layer, space_id, user_id, s.question_id, scope)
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
        s.previous = await slots.previous_slots(session, question, layer.vocabulary)
        s.slots = slots.render(s.previous)
        s.prior_clarify_rounds = await clarify_policy.prior_rounds(session, question)
        raw_audience = (event.payload or {}).get("audience")
        s.audience = "executive" if raw_audience == "executive" else clarify_policy.DEFAULT_AUDIENCE
        s.deep = deep_skill.requested(question)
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
            # DF-36: the Data Space's reusable value-domains, read by the planner alongside the glossary.
            s.data_elements = await space_data_elements.load(session, space_id)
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


def _matching(words: set[str], offered: Mapping[str, Any], taken: list[str]) -> list[str]:
    """The offered drafts whose name or code holds some of `words`, most first, not in `taken`."""

    def overlap(code: str, name: str) -> int:
        return len(words & (set(norm(name).split()) | set(norm(code.replace("_", " ")).split())))

    ranked = sorted((-overlap(code, f.entry.name), code) for code, f in offered.items())
    return [code for score, code in ranked if score < 0 and code not in taken]

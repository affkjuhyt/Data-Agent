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

Every question is the agent's (turn_mode.py, 25/11/2026): the turn always ends here. A model that is
not there or does not answer (no gateway, ModelUnavailable, a crash before the plan) is a stored
refusal with its code and "retry"; a plan that will not validate, a gate the replanner cannot pass,
a question the space cannot answer are the agent's own refusal with its reason. Nothing is handed
to the rule path any more, and no rule reads the question before the planner does: a follow-up
reaches it as asked, with the conversation and its slots.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid

from libs.contracts.v1.errors import ErrorCode, NextAction, Refusal
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import (
    turn_trace,
)
from services.worker_agent.agentic import (
    memory,
    stream_contract,
    verify,
)
from services.worker_agent.agentic.graph import END, Node, Router, StateGraph
from services.worker_agent.agentic.turn.act import (
    act,
    after_act,
    after_review,
    over_budget,
    replan,
    review,
)
from services.worker_agent.agentic.turn.compose import compose
from services.worker_agent.agentic.turn.figures import _text
from services.worker_agent.agentic.turn.persist import persist
from services.worker_agent.agentic.turn.planning import plan
from services.worker_agent.agentic.turn.prepare import prepare
from services.worker_agent.agentic.turn.state import MODEL_DOWN, State, _end_with
from services.worker_agent.agentic.workspace import (
    number,
)
from services.worker_agent.llm import Gateway
from services.worker_agent.progress import is_cancel_requested, publish

logger = logging.getLogger(__name__)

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

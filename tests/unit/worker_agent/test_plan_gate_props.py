"""C3 (13/12/2026): no step runs from a plan that did not validate as an analysis, whatever the
plan looks like. A replan that kept mode "answer" with fresh steps went past validate(), which
passes any plan that is not an analysis: a tool not in the registry raised KeyError, a cycle of
steps ran act until the graph's 64 steps, the relay ran the turn again and the question stayed
received. The property draws every plan shape the planner, a replan or the review could leave."""

from __future__ import annotations

import asyncio
import types
import uuid
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from services.worker_agent.agentic import engine
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.tools.base import ToolResult
from services.worker_agent.agentic.workspace import Workspace

pytestmark = [pytest.mark.unit, pytest.mark.req("AE-20")]

REGISTRY = sorted(engine._registry())
# Names a model wrote as tools: an argument of a real tool, and plain inventions.
NOT_TOOLS = ["compare_to", "drop_table", "khong_co"]


@st.composite
def plans(draw: st.DrawFn) -> p.Plan:
    n = draw(st.integers(0, p.MAX_STEPS + 2))
    ids = [f"s{i + 1}" for i in range(n)]
    steps = [
        p.PlanStep(
            id=sid,
            tool=draw(st.sampled_from(REGISTRY + NOT_TOOLS)),
            instruction="x",
            # Any id, earlier or later, itself, or one the plan does not hold.
            depends_on=draw(st.lists(st.sampled_from([*ids, "s99"]), max_size=3)),
            status=draw(st.sampled_from(["pending", "pending", "done"])),
        )
        for sid in ids
    ]
    mode = draw(st.sampled_from(["analyze", "answer", "ask"]))
    return p.Plan(goal="g", mode=mode, steps=steps)


def _state(plan: p.Plan, replans: int) -> engine.State:
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=Workspace(), question="Doanh thu?"),  # type: ignore[arg-type]
        plan=plan,
    )
    state.replans = replans
    return state


@settings(max_examples=300, deadline=None)
@given(plan=plans(), replans=st.sampled_from([0, engine.MAX_REPLANS]))
def test_a_step_runs_only_from_an_analysis_that_validates_and_act_always_ends(
    plan: p.Plan, replans: int
) -> None:
    ran: list[p.PlanStep] = []
    registry = engine._registry()
    original = plan.model_copy(deep=True)

    async def run_step(s: engine.State, step: p.PlanStep) -> ToolResult:
        assert s.plan is not None and s.plan.mode == "analyze"
        assert step.tool in registry
        done = {x.id for x in s.plan.steps if x.status == "done"}
        assert set(step.depends_on) <= done, f"{step.id} ran before {step.depends_on}"
        ran.append(step)
        return ToolResult(ok=True, observation="ok")

    state = _state(plan, replans)
    mp = pytest.MonkeyPatch()
    mp.setattr(engine, "_run_step", run_step)
    try:
        # act → after_act until the turn leaves act: every loop either runs a step or ends.
        for _ in range(len(plan.steps) + 2):
            asyncio.run(engine.act(state))
            if engine.after_act(state) != "act":
                break
        else:
            pytest.fail("act kept routing to act without running anything")
    finally:
        mp.undo()

    if ran:
        # Whatever ran came from a plan that validates as it was handed in.
        assert original.mode == "analyze"
        p.validate(original, registry)


def test_a_replan_that_answers_with_steps_to_run_is_an_analysis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The replanner wrote mode "answer" and a step: the step runs only as an analysis, so it is
    validated and present_gate holds its figures."""
    state = _state(
        p.Plan(
            goal="g",
            steps=[p.PlanStep(id="s1", tool="query_metric", instruction="a", status="failed")],
        ),
        replans=0,
    )
    state.failed = state.plan.steps[0]  # type: ignore[union-attr]

    async def ask_plan(s: Any, system: str, user: str) -> p.Plan:
        return p.Plan(
            goal="g",
            mode="answer",
            steps=[p.PlanStep(id="s2", tool="query_metric", instruction="b")],
        )

    async def nothing(s: Any) -> None:
        return None

    monkeypatch.setattr(engine, "_ask_plan", ask_plan)
    monkeypatch.setattr(engine, "_check_args", nothing)
    monkeypatch.setattr(engine, "_planner_system", lambda s: "")
    monkeypatch.setattr(engine, "_situation", lambda s: "")
    monkeypatch.setattr(engine, "_progress", lambda s: "")
    asyncio.run(engine.replan(state))
    assert state.plan is not None and state.plan.mode == "analyze"
    assert [st.id for st in state.plan.steps if st.status == "pending"] == ["s2"]


def test_an_answer_with_pending_steps_runs_none_of_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The gate itself: a step of a tool the registry lacks, in a plan left as "answer", is not
    looked up (it raised KeyError) and the planner is told why."""
    monkeypatch.setattr(engine, "_run_step", None)
    state = _state(
        p.Plan(
            goal="g",
            mode="answer",
            steps=[p.PlanStep(id="s1", tool="drop_table", instruction="x")],
        ),
        replans=0,
    )
    asyncio.run(engine.act(state))
    assert state.step_runs == 0
    assert state.feedback is not None and "mode analyze" in state.feedback
    assert engine.after_act(state) == "replan"

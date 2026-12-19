"""An agent run's turn uses only the tools its config's grants open (data_scope.tools): a tool not
opened is refused before it runs, and the planner neither sees it nor may plan it."""

from __future__ import annotations

import asyncio
import datetime
import types
import uuid

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import BaseModel

from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic import specialists as sp
from services.worker_agent.agentic.tools import TOOLS
from services.worker_agent.agentic.tools.base import ToolContext, ToolResult
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.data_scope import GRANTED_TOOLS, DataScope, tools_granted

from .turn_modules import turn

pytestmark = [pytest.mark.unit]

GRANTS = sorted(GRANTED_TOOLS)


class _NoArgs(BaseModel):
    """Arguments no tool reads: the gate decides before `run` sees them."""


def _ctx(scope: DataScope | None) -> ToolContext:
    return ToolContext(
        org_id=uuid.uuid4(),
        space_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        question_id=uuid.uuid4(),
        question="q",
        today=datetime.date(2026, 12, 19),
        as_of=None,
        purpose=None,
        layer=types.SimpleNamespace(),  # type: ignore[arg-type]
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ws=Workspace(),
        scope=scope,
    )


def test_every_tool_is_opened_by_some_grant() -> None:
    opened = set(tools_granted(GRANTS))
    # analyze is offered only where python runs in its sandbox; the rest always are.
    assert set(TOOLS) - {"analyze"} <= opened
    assert tools_granted([]) == ["ask_user"]
    assert tools_granted(["query"]) == tools_granted(["query.semantic"])


@settings(max_examples=200, deadline=None)
@given(
    name=st.sampled_from(sorted(TOOLS)),
    grants=st.lists(st.sampled_from([*GRANTS, "notify.internal"]), unique=True),
)
def test_a_tool_runs_only_when_a_grant_opens_it(name: str, grants: list[str]) -> None:
    tool = TOOLS[name]
    ran: list[str] = []

    async def run(ctx: ToolContext, args: BaseModel) -> ToolResult:
        ran.append(name)
        return ToolResult(True, "ran")

    opened = name in tools_granted(grants)
    scope = DataScope.of({"tools": tools_granted(grants)})
    original = tool.run
    tool.run = run  # type: ignore[method-assign]
    try:
        result = asyncio.run(tool.call(_ctx(scope), _NoArgs()))
    finally:
        tool.run = original  # type: ignore[method-assign]
    assert (ran == [name]) is opened
    if not opened:
        assert result.failure == "forbidden" and not result.ok


def test_a_person_s_question_has_every_tool() -> None:
    # No scope: nothing is narrowed (a person's question, an eval run without an agent).
    assert DataScope.of({}).admits_tool("explore_sql")
    assert set(turn._registry()) == set(TOOLS)


def test_the_planner_sees_and_may_plan_only_the_opened_tools() -> None:
    scope = DataScope.of({"tools": tools_granted(["query.semantic"])})
    cards = turn.tool_cards(scope)
    assert "- query_metric(" in cards and "- explore_sql(" not in cards
    assert "- documents (" not in sp.planner_cards(scope) and "- numbers (" in sp.planner_cards(
        scope
    )
    plan = p.Plan(
        goal="g",
        steps=[p.PlanStep(id="s1", tool="explore_sql", instruction="đọc", args={})],
    )
    with pytest.raises(p.PlanInvalid) as refused:
        p.validate(plan, turn._registry(scope))
    assert refused.value.check == "capability"

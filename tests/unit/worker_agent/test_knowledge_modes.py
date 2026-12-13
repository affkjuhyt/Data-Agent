"""C4 (13/12/2026): a tool runs only under a knowledge mode it honours. Whatever tool and mode, a
call either runs the tool or returns `unavailable` without running it; the planner is told which
tools the mode leaves out; a specialist's inner steps go through the same gate."""

from __future__ import annotations

import asyncio
import datetime
import types
import uuid
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import BaseModel

from services.worker_agent.agentic import engine
from services.worker_agent.agentic import specialists as sp
from services.worker_agent.agentic.tools import TOOLS
from services.worker_agent.agentic.tools.base import EVERY_MODE, ToolContext, ToolResult
from services.worker_agent.agentic.workspace import Workspace

pytestmark = [pytest.mark.unit, pytest.mark.req("AC-10-01-03")]

AT = datetime.datetime(2026, 7, 10, 8, tzinfo=datetime.UTC)


class _NoArgs(BaseModel):
    """Arguments no tool reads: the gate decides before `run` sees them."""


# Tools that read a source with SQL, or a model trained on today's data: none reads current data
# for a question asked as filed or as known then unless it says how it honours the mode.
CURRENT_ONLY = {
    "explore_sql",
    "run_verified_query",
    "forecast_metric",
    "sum_document_tables",
    "count_documents",
}


def _ctx(mode: str) -> ToolContext:
    return ToolContext(
        org_id=uuid.uuid4(),
        space_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        question_id=uuid.uuid4(),
        question="q",
        today=datetime.date(2026, 12, 13),
        as_of=None,
        purpose=None,
        layer=types.SimpleNamespace(),  # type: ignore[arg-type]
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ws=Workspace(),
        knowledge_at=AT if mode == "at" else None,
        knowledge_mode=mode,
    )


@settings(max_examples=200, deadline=None)
@given(name=st.sampled_from(sorted(TOOLS)), mode=st.sampled_from(sorted(EVERY_MODE)))
def test_a_tool_runs_only_under_a_mode_it_honours(name: str, mode: str) -> None:
    tool = TOOLS[name]
    ran: list[str] = []

    async def run(ctx: ToolContext, args: BaseModel) -> ToolResult:
        ran.append(name)
        return ToolResult(True, "ok")

    mp = pytest.MonkeyPatch()
    mp.setattr(tool, "run", run)
    try:
        result = asyncio.run(tool.call(_ctx(mode), _NoArgs()))
    finally:
        mp.undo()
    if mode in tool.knowledge_modes:
        assert ran == [name] and result.ok
    else:
        assert ran == [] and not result.ok and result.failure == "unavailable"
        assert result.detail.get("knowledge_mode") == mode


def test_current_data_tools_are_refused_under_any_other_mode() -> None:
    assert {n for n, t in TOOLS.items() if t.knowledge_modes == {"latest"}} == CURRENT_ONLY
    # Only query_metric reads filed figures; the documents are read as they are for either.
    reads_filed = {n for n, t in TOOLS.items() if "period_close" in t.knowledge_modes}
    assert "query_metric" in reads_filed and not reads_filed & CURRENT_ONLY


@pytest.mark.parametrize("mode", ["period_close", "at"])
def test_the_planner_is_told_the_mode_and_the_tools_it_leaves_out(mode: str) -> None:
    said = engine._knowledge_mode(_ctx(mode))
    left_out = {n for n, t in TOOLS.items() if mode not in t.knowledge_modes}
    assert left_out and all(n in said for n in left_out)
    assert engine._knowledge_mode(_ctx("latest")) == ""


def test_a_specialists_inner_step_goes_through_the_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """The numbers specialist choosing explore_sql under mode "at" gets the refusal, and the SQL
    tool never runs."""
    ran: list[str] = []

    async def run(ctx: ToolContext, args: BaseModel) -> ToolResult:
        ran.append("explore_sql")
        return ToolResult(True, "ok")

    monkeypatch.setattr(TOOLS["explore_sql"], "run", run)
    choices = iter(
        [
            {"tool": "explore_sql", "args": {"question": "q"}, "instruction": "đọc"},
            {"done": True, "summary": "xong"},
        ]
    )

    class Model:
        async def json_chat(self, role: str, system: str, user: str, output: Any, **kw: Any) -> Any:
            return types.SimpleNamespace(content=output.model_validate(next(choices)))

    ctx = _ctx("at")
    ctx.model = Model()  # type: ignore[assignment]
    result = asyncio.run(
        sp.run(sp.NUMBERS, ctx, "đọc dư nợ", {"explore_sql": TOOLS["explore_sql"]})
    )
    assert ran == []
    assert result.ok

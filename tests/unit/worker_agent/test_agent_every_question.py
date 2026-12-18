"""Every question is the agent's (25/11/2026): the planner decides, the engine keeps only guards.
What it plans with (the space, the approved queries, drafts and measures), how it declines or
fails without a rule answering instead, and the two tools that took over the rule shortcuts
(describe_space, list_members), the latter refusing an asker who may see less than the space."""

from __future__ import annotations

import asyncio
import datetime
import types
import uuid
from typing import Any

import pytest

from libs import clock
from libs.contracts.v1.errors import ErrorCode
from services.worker_agent.agentic import engine
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.corpus import CorpusBrief, CorpusMetric, CorpusTable
from services.worker_agent.agentic.tools import TOOLS, space
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.llm import ModelUnavailable
from services.worker_agent.semantic import compiler as c
from services.worker_agent.understand.resolver import DimensionEntry, ValueEntry, Vocabulary

from .turn_modules import turn

pytestmark = pytest.mark.unit

REGION = DimensionEntry(uuid.uuid4(), "vung", "Vùng")
DAY = DimensionEntry(uuid.uuid4(), "ngay", "Ngày", is_time=True)
VOCAB = Vocabulary(
    metrics=[],
    dimensions=[REGION, DAY],
    values=[ValueEntry("vung", "N", "Miền Nam"), ValueEntry("vung", "B", "Miền Bắc")],
    synonyms={},
    calendar=clock.DEFAULT,
)


def _ctx(**extra: Any) -> Any:
    ctx = types.SimpleNamespace(
        org_id=uuid.uuid4(),
        space_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        question_id=uuid.uuid4(),
        question="q",
        today=datetime.date(2026, 11, 25),
        layer=types.SimpleNamespace(vocabulary=VOCAB, datasets={}),
        ws=Workspace(),
        step_id="s1",
        corpus=None,
        uncertified={},
    )
    vars(ctx).update(extra)
    return ctx


class _Session:
    def __init__(self, row: Any = None) -> None:
        self.row = row

    async def get(self, *_a: Any) -> Any:
        return self.row

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None


def test_the_rule_shortcuts_are_tools_the_planner_chooses() -> None:
    assert {"describe_space", "list_members", "run_verified_query"} <= set(TOOLS)


def test_list_members_reads_the_value_index_and_refuses_an_asker_who_sees_less(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(space, "scoped_session", lambda *_a: _Session())
    held: list[bool] = [False]

    async def sees_less(*_a: Any) -> bool:
        return held[0]

    monkeypatch.setattr(space.describe, "sees_less", sees_less)
    ctx = _ctx()
    done = asyncio.run(space.ListMembers().run(ctx, space.ListMembersArgs(dimension="Vùng")))
    assert done.ok
    ds = ctx.ws.datasets[done.datasets[0]]
    assert ds.rows == [["Miền Bắc"], ["Miền Nam"]] and ds.title == "Vùng: 2 giá trị"
    # The value index is the whole space's: an asker held to rows is sent to the tables.
    held[0] = True
    refused = asyncio.run(space.ListMembers().run(_ctx(), space.ListMembersArgs(dimension="vung")))
    assert not refused.ok and refused.failure == "unavailable"
    assert "explore_sql" in refused.observation and "Miền" not in refused.observation
    # A time cut or a cut the space does not have names the ones there are.
    for asked in ("ngay", "kenh"):
        wrong = asyncio.run(space.ListMembers().run(_ctx(), space.ListMembersArgs(dimension=asked)))
        assert not wrong.ok and wrong.failure == "arguments" and "vung (Vùng)" in wrong.observation


def test_describe_space_says_what_the_space_is_and_counts_its_tables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = types.SimpleNamespace(name="Tín dụng", description="Dư nợ và nợ xấu theo tháng.")
    monkeypatch.setattr(space, "scoped_session", lambda *_a: _Session(row))

    async def disabled(*_a: Any) -> tuple[str, ...]:
        return ("bank.old",)

    monkeypatch.setattr(space.describe, "disabled_table_names", disabled)
    brief = CorpusBrief(
        tables=(CorpusTable("bank.loan", "Khoản vay", None, ()),),
        joins=(),
        metrics=(CorpusMetric("NPL", "Tỷ lệ nợ xấu", True),),
        dimensions=(),
        documents=(),
        pages=(),
    )
    ctx = _ctx()
    ctx.corpus = brief
    done = asyncio.run(space.DescribeSpace().run(ctx, space.DescribeSpaceArgs()))
    assert done.ok and not done.datasets
    assert "Dư nợ và nợ xấu theo tháng." in done.observation
    assert "Tỷ lệ nợ xấu" in done.observation and "bank.loan" not in done.observation
    cite = ctx.ws.citations[0]
    # The counts are in the citation's source, so a sentence that says them is traced.
    assert "1 chỉ số đã chứng nhận" in cite["source"] and "1 bảng đang tắt" in cite["source"]
    asked = _ctx()
    asked.corpus = brief
    listed = asyncio.run(space.DescribeSpace().run(asked, space.DescribeSpaceArgs(tables=True)))
    rows = asked.ws.datasets[listed.datasets[0]].rows
    assert rows == [["bank.loan", "truy vấn được"], ["bank.old", "đang tắt"]]


def _planning(model: Any) -> engine.State:
    version = c.MetricVersion(
        id=uuid.uuid4(),
        metric_code="measure:no_xau",
        display_name="Nợ xấu",
        expression="no_xau",
        filters=(),
        unit="tỷ đồng",
        decimals=2,
        period_semantics="end_of_period",
        allowed_dimension_ids=frozenset({REGION.dimension_id}),
        certified=False,
    )
    found = types.SimpleNamespace(
        entry=types.SimpleNamespace(name="Nợ xấu"), version=version, kind="measure"
    )
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=model,
        ctx=_ctx(uncertified={"measure:no_xau": found}, period=None),
        space_name="Tín dụng",
        space_about="Dư nợ và nợ xấu theo tháng.",
        verified=[("e-1", "Số khoản vay theo chi nhánh tháng 8/2026")],
    )
    state.ctx.layer = types.SimpleNamespace(  # type: ignore[union-attr]
        vocabulary=VOCAB, versions={}, version_rows={}, blocked_metric_ids=set()
    )
    return state


class _Planner:
    def __init__(self, reply: Any) -> None:
        self.reply = reply
        self.seen: list[tuple[str, str]] = []

    async def json_chat(self, role: str, system: str, user: str, output: Any, **_: Any) -> Any:
        self.seen.append((system, user))
        if isinstance(self.reply, Exception):
            raise self.reply
        return types.SimpleNamespace(content=output.model_validate(self.reply))


async def _quiet(*_a: Any, **_k: Any) -> None:
    return None


def test_the_planner_plans_with_the_space_its_approved_queries_and_its_drafts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    turn.patch(monkeypatch, "publish", _quiet)
    model = _Planner({"goal": "g", "mode": "answer"})
    state = _planning(model)
    asyncio.run(turn.plan(state))
    system, user = model.seen[0]
    assert "<space>\nTên: Tín dụng\nMô tả: Dư nợ và nợ xấu theo tháng.\n</space>" in system
    assert "e-1: Số khoản vay theo chi nhánh tháng 8/2026" in system
    assert "measure:no_xau: Nợ xấu (chưa chứng nhận, measure)" in system
    assert "chia theo vung" in system
    # The question as asked: no rule rewrote it first.
    assert "<question>\nq\n</question>" in user


def test_a_question_the_space_cannot_answer_is_declined_by_the_planner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    turn.patch(monkeypatch, "publish", _quiet)
    said = "Dữ liệu này không có giá cổ phiếu."
    state = _planning(_Planner({"goal": "g", "mode": "answer", "decline": said}))
    asyncio.run(turn.plan(state))
    assert state.refused == said and state.refusal_code == ErrorCode.INSUFFICIENT_EVIDENCE
    assert not state.failed_turn
    assert engine.GRAPH.edges["plan"](state) == "persist"


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (ModelUnavailable("down"), ErrorCode.TOOL_UNAVAILABLE),
        # Twice a plan that does not validate (a tool that is not there).
        (
            {"goal": "g", "steps": [{"id": "s1", "tool": "drop_table", "instruction": "x"}]},
            ErrorCode.PLANNER_ERROR,
        ),
    ],
)
def test_a_planner_that_fails_ends_the_turn_with_a_refusal_not_the_rule_path(
    monkeypatch: pytest.MonkeyPatch, reply: Any, code: ErrorCode
) -> None:
    turn.patch(monkeypatch, "publish", _quiet)
    state = _planning(_Planner(reply))
    asyncio.run(turn.plan(state))
    assert state.plan is None and state.refusal_code == code and state.failed_turn
    assert engine.GRAPH.edges["plan"](state) == "persist"
    if code == ErrorCode.TOOL_UNAVAILABLE:
        assert state.refused == turn.MODEL_DOWN


def test_a_plan_step_holds_its_planned_tool_whatever_the_question_words() -> None:
    # explain_change used to be skipped unless the question said "why"; the planner chooses now.
    assert not hasattr(TOOLS["explain_change"], "asked")
    assert p.Plan(goal="g", mode="answer", decline="x").decline == "x"

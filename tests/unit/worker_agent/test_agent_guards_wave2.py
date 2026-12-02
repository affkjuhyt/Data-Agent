"""Wave 2 (25/11/2026): the last uses of the rule path run through the agent, held by guards in
code. An agent version's eval run is held to its data_scope by the tools (a metric outside it is
withheld as a denied one, a table outside it is refused); an edited plan's chips bind the planner
(a plan without query_metric is invalid, a query_metric whose arguments differ fails as wrong
arguments); an approved query reading a table the question's purpose may not read is forbidden."""

from __future__ import annotations

import asyncio
import datetime
import types
import uuid
from typing import Any

import pytest

from services.worker_agent.agentic import edited as edits
from services.worker_agent.agentic import engine
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.tools import base, verified
from services.worker_agent.agentic.tools.query import QueryMetricArgs
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.data_scope import DataScope
from services.worker_agent.sqlgen.verified import Origin
from services.worker_agent.understand.resolver import DimensionEntry, MetricEntry, Vocabulary

pytestmark = pytest.mark.unit

REGION = DimensionEntry(uuid.uuid4(), "vung", "Vùng")
DU_NO = MetricEntry(uuid.uuid4(), "DU_NO", "Dư nợ", certified=True)
NPL = MetricEntry(uuid.uuid4(), "NPL_RATIO", "Tỷ lệ nợ xấu", certified=True)


def _layer() -> Any:
    return types.SimpleNamespace(
        vocabulary=Vocabulary([DU_NO, NPL], [REGION], [], {}),
        blocked_metric_ids=frozenset(),
        datasets={},
        versions={},
        version_rows={},
    )


def _ctx(**extra: Any) -> Any:
    ctx = types.SimpleNamespace(
        org_id=uuid.uuid4(),
        space_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        question_id=uuid.uuid4(),
        question="q",
        today=datetime.date(2026, 11, 25),
        as_of=None,
        purpose=None,
        layer=_layer(),
        ws=Workspace(),
        step_id="s1",
        scope=None,
        period=None,
    )
    vars(ctx).update(extra)
    return ctx


# ---------------------------------------------------------------- data_scope


def test_a_metric_outside_the_scope_is_withheld_as_a_denied_one() -> None:
    layer = _layer()
    DataScope.of({"metrics": ["DU_NO"]}).bound(layer)
    assert layer.blocked_metric_ids == {NPL.metric_id}
    # By id as well as by code; no metrics named is no narrowing.
    layer = _layer()
    DataScope.of({"metrics": [str(NPL.metric_id)]}).bound(layer)
    assert layer.blocked_metric_ids == {DU_NO.metric_id}
    layer = _layer()
    DataScope.of({"tables": ["bank.loan"]}).bound(layer)
    assert layer.blocked_metric_ids == frozenset()


def test_a_table_outside_the_scope_is_refused_by_the_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    inside, outside = uuid.uuid4(), uuid.uuid4()

    class _Scoped(DataScope):
        async def allowed(self, _session: Any, ids: Any) -> set[uuid.UUID]:
            return set(ids) & {inside}

    class _Session:
        async def __aenter__(self) -> _Session:
            return self

        async def __aexit__(self, *_: Any) -> None:
            return None

    monkeypatch.setattr(base, "scoped_session", lambda *_a: _Session())
    ctx = _ctx(scope=_Scoped(tables=frozenset({"bank.loan"})))
    assert asyncio.run(base.scope_refusal(ctx, [inside])) is None
    refused = asyncio.run(base.scope_refusal(ctx, [inside, outside]))
    assert refused is not None and not refused.ok and refused.failure == "forbidden"
    # A turn with no scope, or one narrowing only metrics, reads no session at all.
    assert asyncio.run(base.scope_refusal(_ctx(), [outside])) is None
    metrics_only = _ctx(scope=DataScope(metrics=frozenset({"DU_NO"})))
    assert asyncio.run(base.scope_refusal(metrics_only, [outside])) is None


def test_the_sql_path_shows_only_the_tables_the_scope_admits() -> None:
    from services.worker_agent.sqlgen.schema import Fk, Schema
    from services.worker_agent.sqlgen.space import Space

    a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    tables = [types.SimpleNamespace(dataset_id=i) for i in (a, b, c)]
    space = Space(
        Schema(tables, [Fk(a, ("x",), b, ("y",)), Fk(a, ("x",), c, ("z",))]),  # type: ignore[arg-type]
        {a: None, b: None, c: None},
    )

    class _Scoped(DataScope):
        async def allowed(self, _session: Any, ids: Any) -> set[uuid.UUID]:
            return set(ids) & {a, b}

    narrowed = asyncio.run(_Scoped(tables=frozenset({"x"})).narrow_space(None, space))  # type: ignore[arg-type]
    assert [t.dataset_id for t in narrowed.schema.tables] == [a, b]
    assert [(fk.from_table, fk.to_table) for fk in narrowed.schema.fks] == [(a, b)]
    assert set(narrowed.source_of) == {a, b}


# ---------------------------------------------------------------- edited plans


CHIPS = [
    {"kind": "metric", "value": "DU_NO", "label": "Dư nợ", "origin": "user"},
    {"kind": "dimension", "value": "vung", "label": "vùng", "origin": "user"},
    {"kind": "period", "value": "2026-09-01/2026-10-01", "label": "tháng 9/2026"},
]


def test_the_chips_are_read_as_the_arguments_they_bind() -> None:
    plan_id = uuid.uuid4()
    e = edits.read(plan_id, CHIPS, _layer())  # type: ignore[arg-type]
    assert (e.metric, e.group_by, e.period_text) == ("DU_NO", ("vung",), "2026-09-01/2026-10-01")
    assert "metric=DU_NO" in e.instruction() and "group_by=['vung']" in e.instruction()
    # The same reading written another way (a month for its first and last day) holds the edit.
    ok = QueryMetricArgs(metric="DU_NO", group_by=["vung"], period="2026-09")
    assert e.holds(ok) is None
    for wrong in (
        QueryMetricArgs(metric="NPL_RATIO", group_by=["vung"], period="2026-09"),
        QueryMetricArgs(metric="DU_NO", group_by=[], period="2026-09"),
        QueryMetricArgs(metric="DU_NO", group_by=["vung"], period="2026-08"),
        QueryMetricArgs(metric="DU_NO", group_by=["vung"], period="2026-09", top_n=None,
                        compare_to="previous_period"),
    ):  # fmt: skip
        assert (e.holds(wrong) or "").startswith("người hỏi đã sửa kế hoạch")


@pytest.mark.parametrize(
    "chips",
    [
        [{"kind": "metric", "value": "KHONG_CO"}],
        [{"kind": "metric", "value": "DU_NO"}, {"kind": "dimension", "value": "tinh"}],
        [{"kind": "metric", "value": "DU_NO"}, {"kind": "period", "value": "tháng này"}],
        [{"kind": "dimension", "value": "vung"}],
        [
            {"kind": "metric", "value": "DU_NO"},
            {"kind": "condition", "value": "{}", "label": "> 1"},
        ],
    ],
)
def test_a_chip_the_space_cannot_read_refuses_the_edit(chips: list[dict[str, Any]]) -> None:
    with pytest.raises(edits.Unreadable):
        edits.read(uuid.uuid4(), chips, _layer())  # type: ignore[arg-type]


def test_an_edited_turn_needs_a_query_metric_step_and_its_arguments_hold_the_chips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=_ctx(),
    )
    state.edited = edits.read(uuid.uuid4(), CHIPS, _layer())  # type: ignore[arg-type]
    with pytest.raises(p.PlanInvalid):
        engine._validated(state, p.Plan(goal="g", mode="answer"))
    with pytest.raises(p.PlanInvalid):
        engine._validated(
            state,
            p.Plan(goal="g", steps=[p.PlanStep(id="s1", tool="search_catalog", instruction="x")]),
        )
    step = p.PlanStep(
        id="s1",
        tool="query_metric",
        instruction="x",
        args={"metric": "NPL_RATIO", "group_by": ["vung"], "period": "2026-09"},
    )
    assert engine._validated(state, p.Plan(goal="g", steps=[step])) is not None

    # The tool never runs on arguments that break the edit: they are wrong arguments, which the
    # executor writes again (here a model that is away, so the step fails as unavailable).
    ran: list[Any] = []

    async def _run_tool(*_a: Any) -> Any:
        ran.append(_a)
        raise AssertionError("ran")

    class _Away:
        async def json_chat(self, *_a: Any, **_k: Any) -> Any:
            from services.worker_agent.llm import ModelUnavailable

            raise ModelUnavailable("away")

    state.plan = p.Plan(goal="g", steps=[step])
    monkeypatch.setattr(engine, "_run_tool", _run_tool)
    # The step's own context is a copy of the turn's; this one is a namespace.
    monkeypatch.setattr(engine, "dataclasses", types.SimpleNamespace(replace=lambda ctx, **_k: ctx))
    monkeypatch.setattr(engine.narrate, "said", lambda *_a: "")
    state.model = _Away()  # type: ignore[assignment]

    async def _turn() -> Any:
        return await engine._run_step(state, step)

    result = asyncio.run(_turn())
    assert not result.ok and ran == []


# ---------------------------------------------------------------- run_verified_query


def test_an_approved_query_over_a_table_of_another_purpose_is_forbidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hidden_table = uuid.uuid4()
    example = types.SimpleNamespace(question="Số hợp đồng", sql="SELECT 1 FROM workspace.hop_dong")

    class _Session:
        async def scalar(self, *_a: Any) -> Any:
            return example

        async def __aenter__(self) -> _Session:
            return self

        async def __aexit__(self, *_: Any) -> None:
            return None

    async def origin_of(*_a: Any) -> Origin:
        return Origin(True, None, (hidden_table,))

    seen: list[str | None] = []

    async def hidden(_session: Any, _space: Any, purpose: str | None) -> set[uuid.UUID]:
        seen.append(purpose)
        return {hidden_table} if purpose == "marketing" else set()

    async def run_query(**_k: Any) -> Any:
        raise AssertionError("an approved query over a hidden table must not run")

    monkeypatch.setattr(verified, "scoped_session", lambda *_a: _Session())
    monkeypatch.setattr(verified.verified, "origin_of", origin_of)
    monkeypatch.setattr(verified.extracted_dataset, "hidden", hidden)
    monkeypatch.setattr(verified, "run_query", run_query)
    ctx = _ctx(purpose="marketing")
    result = asyncio.run(
        verified.RunVerifiedQuery().run(ctx, verified.RunVerifiedQueryArgs(id=str(uuid.uuid4())))
    )
    assert not result.ok and result.failure == "forbidden"
    assert seen == ["marketing"]


# ---------------------------------------------------------------- cited claims, grounded answers

RATE = "Kỳ hạn 12 tháng: lãi suất huy động 5,8%/năm. Kỳ hạn 6 tháng: 5,2%/năm."


def _cited_state() -> engine.State:
    ws = Workspace()
    ws.citations.append(
        {"index": 1, "source": "Quyết định 123", "type": "document", "snippet": RATE}
    )
    return engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=_ctx(ws=ws),
    )


@pytest.mark.req("AC-05-04-04")
def test_a_sentence_citing_a_passage_its_quote_is_not_in_is_dropped() -> None:
    from services.worker_agent.agentic import blocks as b
    from services.worker_agent.agentic import verify

    shown = {1: RATE}
    text = "Lãi suất kỳ hạn 12 tháng theo quyết định [1]. Phí rút trước hạn là miễn phí [1]."
    # Each sentence citing [1] is held to its own quote, in order: the first quote is in the
    # passage and backs the first claim; the second claim's quote is in no passage; one good quote
    # does not back every sentence that cites the passage; a sentence citing nothing is not held.
    good, bad = "lãi suất huy động 5,8%/năm", "phí rút trước hạn miễn phí"
    first = "Lãi suất kỳ hạn 12 tháng theo quyết định [1]."
    assert verify.backed(text, {1: [good, bad]}, shown) == (first, 1)
    assert verify.backed(text, {1: [good]}, shown) == (first, 1)
    assert verify.backed(text, {1: [good, good]}, shown) == (text, 0)
    assert verify.backed(text, {}, shown) == ("", 2)
    assert verify.backed("Câu không trích gì.", {}, shown) == ("Câu không trích gì.", 0)

    # In the answer: the reporter's block keeps only what its quotes back, counted on the turn.
    state = _cited_state()
    block = engine._checked(
        state,
        b.BlockDraft(
            type="markdown",
            content="Áp dụng quyết định 123 [1]. Khách hàng doanh nghiệp được ưu đãi [1].",
            quotes=[b.QuoteDraft(cite=1, quote="Kỳ hạn 12 tháng: lãi suất huy động")],
        ),
        {},
        {"123", "12"},
    )
    assert block is not None and block["content"] == "Áp dụng quyết định 123 [1]."
    assert state.unbacked == 1
    # Every sentence unbacked: nothing of the block is shown.
    state = _cited_state()
    gone = b.BlockDraft(type="markdown", content="Ưu đãi cho doanh nghiệp [1].")
    assert engine._checked(state, gone, {}, set()) is None and state.unbacked == 1


def test_a_turn_that_read_nothing_to_stand_on_is_not_an_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(engine, "_figures", lambda _s: [])
    state = _cited_state()
    failed = p.PlanStep(id="s1", tool="query_metric", instruction="x", status="failed")
    state.plan = p.Plan(goal="g", steps=[failed])
    state.composition = [{"type": "markdown", "id": "b1", "content": "Đây là kết quả."}]
    assert not engine._grounded(state)
    # A cited passage, a read of the space, or a plan of no step (a greeting) stand on something.
    state.composition = [{"type": "markdown", "id": "b1", "content": "Theo quyết định [1]."}]
    assert engine._grounded(state)
    state.composition = []
    state.plan = p.Plan(
        goal="g", steps=[p.PlanStep(id="s1", tool="describe_space", instruction="x", status="done")]
    )
    assert engine._grounded(state)
    state.plan = p.Plan(goal="g", mode="answer")
    assert engine._grounded(state)

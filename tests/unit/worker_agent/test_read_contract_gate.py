"""The read contract in the turn: the members a plan declares, the gate before writing, and what
the answer says once the replan did not meet it (agentic/turn/compose._read_contract)."""

from __future__ import annotations

import asyncio
import datetime
import types
import uuid
from typing import Any

import pytest

from libs import clock
from services.worker_agent.agentic import engine
from services.worker_agent.agentic import plan as p
from services.worker_agent.agentic.turn import compose, planning
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.understand.resolver import MetricEntry
from services.worker_agent.understand.slots import ConversationSlots
from services.worker_agent.understand.text import find_period

pytestmark = [pytest.mark.unit]

TODAY = datetime.date(2026, 12, 20)
AW = clock.Calendar(fiscal_year_start_month=7, fiscal_year_named_by="start")


def state(question: str, ws: Workspace, *steps: dict[str, Any], **kw: Any) -> Any:
    vocab = types.SimpleNamespace(
        metrics=[],
        synonyms={},
        dimensions=[types.SimpleNamespace(code="quan_don", name="Quận đón khách")],
        values=[],
        calendar=AW,
    )
    return engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(  # type: ignore[arg-type]
            ws=ws,
            question=question,
            today=TODAY,
            period=find_period(question, TODAY, AW),
            layer=types.SimpleNamespace(vocabulary=vocab),
        ),
        plan=p.Plan(goal="g", steps=[p.PlanStep(**s) for s in steps]),
        **kw,
    )


def read(ws: Workspace, period: str | None, **reading: Any) -> None:
    ws.add(
        title="d",
        columns=["giá trị"],
        rows=[[1]],
        trust="certified",
        tool="query_metric",
        reading={"metric": "M", "period": period, "group_by": [], "filters": {}, **reading},
    )


def test_the_gate_sends_the_turn_back_once_then_the_answer_says_what_it_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: list[str] = []

    async def record(name: str, **_: Any) -> None:
        recorded.append(name)

    monkeypatch.setattr(compose.turn_trace, "record_step", record)
    ws = Workspace()
    read(ws, None, filters={"nam_tai_chinh": ["2013"]}, group_by=["quy_tai_chinh"])
    s = state("Doanh thu Internet theo quý năm 2013", ws)
    hit = asyncio.run(compose._read_contract(s))
    assert hit is not None and hit.code == "CONTRACT_MISMATCH"
    assert "không đọc theo kỳ" in hit.feedback and "chia theo quý" in hit.feedback
    assert asyncio.run(compose._read_contract(s)) is None
    assert s.notes == [
        "Số liệu không đọc theo kỳ năm 2013 như câu hỏi nêu mà theo nam_tai_chinh = 2013.",
        "Số liệu chưa chia theo quý như câu hỏi nêu.",
    ]
    assert recorded == ["read_contract"]
    # Said once, however many times compose runs.
    asyncio.run(compose._read_contract(s))
    assert len(s.notes) == 2


def test_a_reading_of_the_period_and_cut_asked_passes() -> None:
    ws = Workspace()
    read(ws, "2013", grain="quarter")
    assert (
        asyncio.run(compose._read_contract(state("Doanh thu Internet theo quý năm 2013", ws)))
        is None
    )
    assert compose._departures(state("Doanh thu Internet theo quý năm 2013", ws)) == []


def test_a_follow_up_keeps_the_cut_it_narrows() -> None:
    ws = Workspace()
    declared = {"quan_don": ["Manhattan", "Brooklyn"]}
    read(ws, "2024-02", filters=declared, metric="SO_CHUYEN_VANG")
    before = ConversationSlots(metric="SO_CHUYEN_VANG", period="2024-02", group_by=["quan_don"])
    s = state("Chỉ lấy Manhattan và Brooklyn", ws, previous=before, declared=declared)
    s.ctx.layer.vocabulary.metrics = [
        MetricEntry(uuid.uuid4(), "SO_CHUYEN_VANG", "Số chuyến taxi vàng", True)
    ]
    assert [d.term for d in compose._departures(s)] == ["cut"]


def test_the_first_metric_reads_filters_are_declared_before_any_check() -> None:
    reference = {"id": "s1", "tool": "query_metric", "instruction": "x"}
    s = state(
        "Có bao nhiêu chuyến mã 99",
        Workspace(),
        {**reference, "args": {"metric": "M", "filters": {"gia_cuoc": ["s4.result"]}}},
    )
    planning._declare(s)
    assert s.declared is None
    s.plan.steps[0].args = {"metric": "M", "filters": {"gia_cuoc": ["Null/unknown"]}}
    planning._declare(s)
    s.plan.steps[0].args = {"metric": "M", "filters": {}}
    planning._declare(s)
    assert s.declared == {"gia_cuoc": ["Null/unknown"]}

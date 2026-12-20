"""The read contract (agentic/read_contract.py) on readings as query_metric writes them; the
departures are those of DS-AW and DS-TLC's agent-eval of 20/12/2026."""

from __future__ import annotations

import datetime
from typing import Any

import pytest

from libs import clock
from services.worker_agent.agentic.read_contract import Departure, check, derive
from services.worker_agent.understand.grain import find_grain
from services.worker_agent.understand.slots import ConversationSlots
from services.worker_agent.understand.text import find_period

pytestmark = [pytest.mark.unit]

TODAY = datetime.date(2026, 12, 20)
AW = clock.Calendar(fiscal_year_start_month=7, fiscal_year_named_by="start")


def contract(question: str, declared: dict[str, list[str]] | None = None, **kw: Any) -> Any:
    found = find_grain(question)
    return derive(
        find_period(question, TODAY, AW),
        found.grain if found else None,
        declared=declared or {},
        **kw,
    )


def reading(period: str | None, **kw: Any) -> dict[str, Any]:
    return {"metric": "M", "period": period, "group_by": [], "filters": {}, "grain": None, **kw}


def test_a_calendar_quarter_read_as_a_fiscal_year_departs() -> None:
    asked = contract("Doanh thu Internet theo quý năm 2013")
    fiscal = reading(None, filters={"nam_tai_chinh": ["2013"]}, group_by=["quy_tai_chinh"])
    assert [d.term for d in check(asked, [fiscal])] == ["period", "grain"]
    assert check(asked, [reading("2013", grain="quarter")]) == []


def test_a_fiscal_question_may_be_read_through_a_fiscal_cut() -> None:
    asked = contract("Doanh thu Internet theo quý tài chính năm tài chính 2013")
    assert asked.fiscal
    fiscal = reading(None, filters={"nam_tai_chinh": ["2013"]}, group_by=["quy_tai_chinh"])
    assert check(asked, [fiscal]) == []


def test_a_declared_member_dropped_from_the_answer_departs() -> None:
    asked = contract("Có bao nhiêu chuyến mã 99 quý 1/2024", {"gia_cuoc": ["Null/unknown"]})
    unfiltered = reading("2024-01-01/2024-04-01")
    assert check(asked, [unfiltered]) == [
        Departure("member", "gia_cuoc = Null/unknown", "không lọc")
    ]
    filtered = reading("2024-Q1", filters={"gia_cuoc": ["Null/unknown"]})
    assert check(asked, [unfiltered, filtered]) == []


def test_a_follow_up_that_narrows_keeps_the_cut_and_the_period() -> None:
    before = ConversationSlots(metric="SO_CHUYEN_VANG", period="2024-02", group_by=["quan_don"])
    declared = {"quan_don": ["Manhattan", "Brooklyn"]}
    asked = contract("Chỉ lấy Manhattan và Brooklyn", declared, previous=before, follows=True)
    summed = reading("2024-02", filters=declared)
    assert check(asked, [summed]) == [Departure("cut", "quan_don", "không chia")]
    assert check(asked, [{**summed, "group_by": ["quan_don"]}]) == []
    assert check(asked, [{**summed, "period": "2024-03", "group_by": ["quan_don"]}])[0].term == (
        "period"
    )
    # One member left is no cut to keep; a new question inherits nothing.
    assert contract("Chỉ lấy Manhattan", {"quan_don": ["Manhattan"]}, previous=before).cut == ()
    assert contract("Chỉ lấy Manhattan và Brooklyn", declared, previous=before).cut == ()


def test_one_reading_meeting_the_contract_is_enough() -> None:
    # "Tỷ trọng chuyến trả thẻ": the total it divides by is read beside it.
    asked = contract("Tỷ trọng chuyến trả thẻ quý 1/2024", {"thanh_toan": ["Credit card"]})
    total = reading("2024-01-01/2024-04-01")
    card = reading("2024-01-01/2024-04-01", filters={"thanh_toan": ["Credit card"]})
    assert check(asked, [total, card]) == []
    # A comparison reads the period asked first, then its base.
    change = contract("Doanh thu tháng 3/2024 so với tháng 2/2024")
    assert check(change, [reading("2024-03 và 2024-02")]) == []


def test_a_balance_at_the_end_of_the_period_asked_meets_it() -> None:
    asked = contract("Tồn kho năm 2013")
    end = reading("2013-12", period_semantics="end_of_period")
    assert check(asked, [end]) == []
    assert check(asked, [reading("2013-12")])[0].term == "period"


def test_nothing_named_or_nothing_read_holds_nothing_to() -> None:
    assert check(contract("Doanh thu là gì"), [reading(None)]) == []
    assert check(contract("Doanh thu năm 2013"), [{"period": None}]) == []
    whole = check(contract("Doanh thu năm 2013"), [reading(None)])
    assert whole == [Departure("period", whole[0].asked, "không theo kỳ")]

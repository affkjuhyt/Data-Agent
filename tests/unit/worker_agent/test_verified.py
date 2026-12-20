"""The period an approved query binds (sqlgen/verified.py, R1-08). Which approved query a question
is, is the planner's to choose (run_verified_query) since 25/11/2026."""

from __future__ import annotations

import datetime

import pytest

from libs import clock
from services.worker_agent.sqlgen.verified import bind, period_refusal
from services.worker_agent.understand.packs.base import iso_answer
from services.worker_agent.understand.text import find_period

pytestmark = [pytest.mark.unit]

TODAY = datetime.date(2026, 10, 30)
SQL = "SELECT 1 WHERE d >= :period_start AND d < :period_end"


def test_no_period_anywhere_binds_the_current_month() -> None:
    assert bind(SQL, None, TODAY) == "SELECT 1 WHERE d >= '2026-10-01' AND d < '2026-11-01'"


def test_a_period_binds_its_own_dates() -> None:
    period = find_period("Doanh thu theo kênh tháng 9/2026", TODAY)
    assert bind(SQL, period, TODAY) == "SELECT 1 WHERE d >= '2026-09-01' AND d < '2026-10-01'"


FIXED = "SELECT 1 WHERE d >= DATE '2013-07-01' AND d < DATE '2014-07-01'"
FISCAL = clock.Calendar(fiscal_year_start_month=7, fiscal_year_named_by="start")


def test_a_fixed_query_answers_its_own_period_only() -> None:
    own = find_period("Doanh thu Internet theo quý tài chính năm tài chính 2013", TODAY, FISCAL)
    assert own is not None and (own.start, own.end) == (
        datetime.date(2013, 7, 1),
        datetime.date(2014, 7, 1),
    )
    assert period_refusal(FIXED, own, None) is None
    assert period_refusal(FIXED, own, own) is None
    refusal = period_refusal(FIXED, own, iso_answer("2013"))
    assert refusal is not None and "query_metric" in refusal


def test_a_query_without_a_period_refuses_any_period() -> None:
    assert period_refusal("SELECT 1", None, None) is None
    assert period_refusal("SELECT 1", None, iso_answer("2013")) is not None


def test_a_parametrised_query_takes_any_period() -> None:
    assert period_refusal(SQL, None, iso_answer("2013")) is None

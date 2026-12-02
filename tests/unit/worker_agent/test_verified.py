"""The period an approved query binds (sqlgen/verified.py, R1-08). Which approved query a question
is, is the planner's to choose (run_verified_query) since 25/11/2026."""

from __future__ import annotations

import datetime

import pytest

from services.worker_agent.sqlgen.verified import bind
from services.worker_agent.understand.text import find_period

pytestmark = [pytest.mark.unit]

TODAY = datetime.date(2026, 10, 30)
SQL = "SELECT 1 WHERE d >= :period_start AND d < :period_end"


def test_no_period_anywhere_binds_the_current_month() -> None:
    assert bind(SQL, None, TODAY) == "SELECT 1 WHERE d >= '2026-10-01' AND d < '2026-11-01'"


def test_a_period_binds_its_own_dates() -> None:
    period = find_period("Doanh thu theo kênh tháng 9/2026", TODAY)
    assert bind(SQL, period, TODAY) == "SELECT 1 WHERE d >= '2026-09-01' AND d < '2026-10-01'"

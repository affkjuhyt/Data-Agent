"""What query_metric says about time it cannot honour: a dated question over a metric with no time
is today's data (AC-10-01-06, BR-40), and a period the data does not reach is said with the
months it does, with no figure (AC-10-01-04)."""

from __future__ import annotations

import types

import pytest

from services.worker_agent.agentic.tools.query import current_data_note, reach_note

pytestmark = [pytest.mark.unit]


@pytest.mark.req("AC-10-01-06")
def test_a_dated_question_over_a_metric_without_time_is_said_to_be_todays_data() -> None:
    note = current_data_note(types.SimpleNamespace(label="cuối tháng 3/2026"))
    assert note is not None
    assert "dữ liệu hiện tại" in note and "không phải số của cuối tháng 3/2026" in note
    assert current_data_note(None) is None


@pytest.mark.req("AC-10-01-04")
def test_an_empty_period_names_the_months_the_data_covers() -> None:
    note = reach_note(("2024-01", "2024-03"))
    assert "2024-01" in note and "2024-03" in note and "không trả số" in note
    assert reach_note(None) == ""

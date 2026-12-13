"""A period written the way query_metric takes it reads back as the same period. The planner is
handed periods as coverage.iso writes them (a base period, a coverage line, the question's period
in its situation) and query_metric reads them with iso_answer; a day lost or gained there was the
Southwest 2013 total off by a day (17/11) and the fiscal quarters of DS-AW (de3284a0).

Whatever the period, iso_answer(iso(P)) is P, except one shape the reader cannot tell apart: a
range from a month's first day whose exclusive end is a month's last day. A model writes the
inclusive end of a whole month that way ("2013-01-01/2013-12-31"), so the reader takes it as
inclusive; the same text for "the 1st to the 30th" reads one day longer. That counterexample is
kept here as what it is, not hidden by the generator."""

from __future__ import annotations

import datetime

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic import coverage
from services.worker_agent.understand.packs.base import iso_answer

pytestmark = [pytest.mark.unit]

DAYS = st.dates(min_value=datetime.date(2000, 1, 1), max_value=datetime.date(2040, 12, 31))


def _month_start(day: datetime.date) -> datetime.date:
    return day.replace(day=1)


def _plus_months(day: datetime.date, months: int) -> datetime.date:
    total = day.year * 12 + day.month - 1 + months
    return datetime.date(total // 12, total % 12 + 1, 1)


@st.composite
def periods(draw: st.DrawFn) -> c.Period:
    """Whole months, quarters and years as the product makes them, and day ranges, half of them
    starting on a month's first day."""
    start = draw(DAYS)
    shape = draw(st.sampled_from(["month", "quarter", "year", "days", "from_first"]))
    if shape == "month":
        first = _month_start(start)
        return c.Period(first, _plus_months(first, 1))
    if shape == "quarter":
        first = datetime.date(start.year, (start.month - 1) // 3 * 3 + 1, 1)
        return c.Period(first, _plus_months(first, 3))
    if shape == "year":
        first = datetime.date(start.year, 1, 1)
        return c.Period(first, datetime.date(start.year + 1, 1, 1))
    if shape == "from_first":
        start = _month_start(start)
    return c.Period(start, start + datetime.timedelta(days=draw(st.integers(1, 800))))


def _ambiguous(p: c.Period) -> bool:
    return p.start.day == 1 and (p.end + datetime.timedelta(days=1)).day == 1


@settings(max_examples=500, deadline=None)
@given(period=periods())
@example(period=c.Period(datetime.date(2024, 2, 1), datetime.date(2024, 3, 1)))
@example(period=c.Period(datetime.date(2013, 7, 1), datetime.date(2014, 7, 1)))
def test_a_period_written_for_query_metric_reads_back_as_itself(period: c.Period) -> None:
    written = coverage.iso(period)
    read = iso_answer(written)
    assert read is not None, written
    if _ambiguous(period):
        # The one shape read as an inclusive end: a day longer, never shorter, never else.
        assert (read.start, read.end) == (period.start, period.end + datetime.timedelta(days=1))
    else:
        assert (read.start, read.end) == (period.start, period.end), written


def test_the_ambiguous_shape_is_the_first_to_the_thirtieth() -> None:
    """The counterexample, as a reader would meet it: 1-30 January is read as all of January."""
    period = c.Period(datetime.date(2024, 1, 1), datetime.date(2024, 1, 31))
    read = iso_answer(coverage.iso(period))
    assert read is not None and read.end == datetime.date(2024, 2, 1)

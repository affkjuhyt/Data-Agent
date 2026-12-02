"""Periods by grain (explore.py): what the coverage probe and data_coverage read with."""

from __future__ import annotations

import datetime

import pytest

from services.worker_agent import explore
from services.worker_agent.semantic.compiler import Period

pytestmark = [pytest.mark.unit]

D = datetime.date


@pytest.mark.parametrize(
    ("period", "grain"),
    [
        (Period(D(2026, 1, 1), D(2027, 1, 1)), "year"),
        (Period(D(2026, 4, 1), D(2026, 7, 1)), "quarter"),
        (Period(D(2026, 9, 1), D(2026, 10, 1)), "month"),
        (Period(D(2026, 9, 7), D(2026, 9, 14)), "week"),
        (Period(D(2026, 9, 7), D(2026, 9, 8)), "day"),
    ],
)
def test_the_grain_follows_the_asked_period(period: Period, grain: str) -> None:
    assert explore.grain_of(period) == grain


def test_a_bucket_is_one_grain_long() -> None:
    assert explore.bucket(D(2014, 1, 1), "year") == Period(D(2014, 1, 1), D(2015, 1, 1))
    assert explore.bucket(D(2013, 10, 1), "quarter") == Period(D(2013, 10, 1), D(2014, 1, 1))
    assert explore.bucket(D(2013, 12, 1), "month") == Period(D(2013, 12, 1), D(2014, 1, 1))
    assert explore.bucket(D(2013, 12, 30), "week") == Period(D(2013, 12, 30), D(2014, 1, 6))


def test_the_compilers_time_labels_are_read_at_every_grain() -> None:
    # semantic/compiler.py _at_grain: '2014', '2014-Q3', '2014-08', '2014-08-04'.
    rows = [["2014", 1], ["2013-Q3", 1], ["2012-08", 1], ["2011-08-04", 1], ["FY2015", 1]]
    assert [explore._as_date(r[0]) for r in rows] == [
        D(2014, 1, 1),
        D(2013, 7, 1),
        D(2012, 8, 1),
        D(2011, 8, 4),
        None,
    ]

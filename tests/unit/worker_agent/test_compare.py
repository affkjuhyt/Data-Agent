"""compare_to (R1-06): the base period a comparison reads, and the one statement that reads both."""

from __future__ import annotations

import datetime

import pytest
import sqlglot
from hypothesis import given, settings
from hypothesis import strategies as st

from services.worker_agent.semantic.compare import (
    PREVIOUS_PERIOD,
    SAME_PERIOD_LAST_YEAR,
    base_period,
    compile_comparison,
)
from services.worker_agent.semantic.compiler import CompileError, Period, Request, compile_metric

from .test_compiler import LAYER, metric

pytestmark = [pytest.mark.unit]

D = datetime.date


@pytest.mark.parametrize(
    ("period", "compare_to", "base"),
    [
        # A month, a quarter and a year: the one before, in whole months.
        (
            Period(D(2026, 3, 1), D(2026, 4, 1)),
            PREVIOUS_PERIOD,
            Period(D(2026, 2, 1), D(2026, 3, 1)),
        ),
        (
            Period(D(2026, 1, 1), D(2026, 4, 1)),
            PREVIOUS_PERIOD,
            Period(D(2025, 10, 1), D(2026, 1, 1)),
        ),
        (
            Period(D(2026, 1, 1), D(2027, 1, 1)),
            PREVIOUS_PERIOD,
            Period(D(2025, 1, 1), D(2026, 1, 1)),
        ),
        # A run of days: the same number of days before.
        (
            Period(D(2026, 10, 6), D(2026, 10, 13)),
            PREVIOUS_PERIOD,
            Period(D(2026, 9, 29), D(2026, 10, 6)),
        ),
        (
            Period(D(2026, 7, 1), D(2026, 10, 1)),
            SAME_PERIOD_LAST_YEAR,
            Period(D(2025, 7, 1), D(2025, 10, 1)),
        ),
        # 29/02 a year back is the last day of February.
        (
            Period(D(2028, 2, 29), D(2028, 3, 1)),
            SAME_PERIOD_LAST_YEAR,
            Period(D(2027, 2, 28), D(2027, 3, 1)),
        ),
    ],
)
def test_the_base_period(period: Period, compare_to: str, base: Period) -> None:
    assert base_period(period, compare_to) == base


# C5 (13/12/2026): the exclusive end moved a year back clamped 29/02 to 28/02, so 28/02/2024 was
# compared with nothing ([28/02/2023, 28/02/2023)) and 28/02/2025 with two days. Drawn plainly,
# a period ending at a February's end is too rare to be found: half the draws start there.
DAYS = st.one_of(
    st.dates(D(1990, 1, 1), D(2100, 12, 31)),
    st.builds(
        lambda year, offset: D(year, 2, 1) + datetime.timedelta(days=offset),
        st.integers(1990, 2100),
        st.integers(20, 33),
    ),
)
LENGTHS = st.one_of(st.integers(1, 3), st.integers(1, 800))


def _year_back(start: D, days: int) -> Period:
    return base_period(Period(start, start + datetime.timedelta(days=days)), SAME_PERIOD_LAST_YEAR)


def _len(period: Period) -> int:
    return (period.end - period.start).days


@settings(max_examples=1000)
@given(DAYS, LENGTHS)
def test_a_year_back_is_never_empty_and_only_a_29_february_comes_or_goes(
    start: D, days: int
) -> None:
    base = _year_back(start, days)
    assert base.start < base.end
    assert abs(_len(base) - days) <= 1


@settings(max_examples=500)
@given(DAYS, LENGTHS, st.data())
def test_a_part_of_a_period_compares_with_a_part_of_its_base(
    start: D, days: int, data: st.DataObject
) -> None:
    """Asked in two pieces, the two bases stay inside the whole base and meet within a day. Not
    exactly: a 28-day February maps onto a 29-day one (or back), and no map of days keeps every
    base non-empty and every seam exact; a base read as nothing is the failure a person sees."""
    cut = data.draw(st.integers(1, days))
    whole, first = _year_back(start, days), _year_back(start, cut)
    assert first.start == whole.start and first.end <= whole.end
    if cut < days:
        second = _year_back(start + datetime.timedelta(days=cut), days - cut)
        assert second.end == whole.end and second.start >= whole.start
        assert abs((second.start - first.end).days) <= 1


@given(st.integers(1991, 2100), st.integers(1, 12), st.integers(1, 36))
def test_whole_months_compare_with_the_same_whole_months(
    year: int, month: int, months: int
) -> None:
    start = D(year, month, 1)
    end_total = year * 12 + month - 1 + months
    period = Period(start, D(end_total // 12, end_total % 12 + 1, 1))
    assert base_period(period, SAME_PERIOD_LAST_YEAR) == Period(
        D(year - 1, month, 1), D(end_total // 12 - 1, end_total % 12 + 1, 1)
    )


@pytest.mark.parametrize(
    ("day", "back"),
    [
        (D(2024, 2, 28), D(2023, 2, 28)),
        (D(2024, 2, 29), D(2023, 2, 28)),
        (D(2025, 2, 28), D(2024, 2, 29)),
        (D(2025, 1, 31), D(2024, 1, 31)),
    ],
)
def test_one_day_compares_with_one_day(day: D, back: D) -> None:
    assert _year_back(day, 1) == Period(back, back + datetime.timedelta(days=1))


SEPTEMBER = Period(D(2026, 9, 1), D(2026, 10, 1))


def test_a_comparison_reads_both_periods_with_the_compilers_own_statements() -> None:
    request = Request(metric(), group_by=["vung"], period=SEPTEMBER)
    out, base = compile_comparison(request, LAYER, PREVIOUS_PERIOD, dialect="postgres")
    assert base == Period(D(2026, 8, 1), D(2026, 9, 1))
    assert out.columns == ("vung", "value", "base_value")
    assert "UNION ALL" in out.sql and "FULL" not in out.sql
    assert "CAST('2026-09-01' AS DATE)" in out.sql and "CAST('2026-08-01' AS DATE)" in out.sql
    # Each side is what the same question without a comparison compiles to (ordering aside).
    alone = compile_metric(request, LAYER, dialect="postgres")
    without_order = sqlglot.parse_one(alone.sql, read="postgres")
    without_order.set("order", None)
    assert without_order.sql(dialect="postgres") in out.sql
    assert out.sql_sha256 != alone.sql_sha256 and out.metric_version_id == alone.metric_version_id
    tree = sqlglot.parse_one(out.sql, read="postgres")
    assert tree.args.get("group") is not None


def test_a_comparison_without_a_cut_is_one_row() -> None:
    out, _ = compile_comparison(
        Request(metric(period_semantics="sum_over_period"), period=SEPTEMBER),
        LAYER,
        SAME_PERIOD_LAST_YEAR,
        dialect="postgres",
    )
    tree = sqlglot.parse_one(out.sql, read="postgres")
    assert tree.args.get("group") is None and out.columns == ("value", "base_value")
    assert "CAST('2025-09-01' AS DATE)" in out.sql


@pytest.mark.parametrize("dialect", ["postgres", "mysql", "tsql", "clickhouse", "oracle"])
def test_every_dialect_parses_it_back(dialect: str) -> None:
    out, _ = compile_comparison(
        Request(metric(), group_by=["vung"], period=SEPTEMBER),
        LAYER,
        PREVIOUS_PERIOD,
        dialect=dialect,
    )
    sqlglot.parse_one(out.sql, read=dialect)


@pytest.mark.parametrize(
    ("request_", "compare_to", "code"),
    [
        (Request(metric()), PREVIOUS_PERIOD, "NO_DATA_FOR_PERIOD"),
        (Request(metric(), group_by=["ngay"], period=SEPTEMBER), PREVIOUS_PERIOD, "UNSUPPORTED"),
        (Request(metric(), period=SEPTEMBER), "next_week", "CONTRACT_MISMATCH"),
    ],
)
def test_what_cannot_be_compared_says_why(request_: Request, compare_to: str, code: str) -> None:
    with pytest.raises(CompileError) as raised:
        compile_comparison(request_, LAYER, compare_to, dialect="postgres")
    assert raised.value.code == code


def test_a_ranked_comparison_ranks_the_period_asked_only() -> None:
    out, _ = compile_comparison(
        Request(metric(), group_by=["vung"], period=SEPTEMBER, top_n=2),
        LAYER,
        PREVIOUS_PERIOD,
        dialect="postgres",
    )
    assert out.sql.count("LIMIT 2") == 1
    assert 'HAVING MIN("side") = 0 ORDER BY "value" DESC' in out.sql

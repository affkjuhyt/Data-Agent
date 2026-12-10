"""A cut's empty member is said with its share and its cause (semantic/unmatched.py, AN-07)."""

from __future__ import annotations

import uuid

import pytest

from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic.unmatched import label_empty, note

pytestmark = pytest.mark.unit

TRIP, RATE = uuid.uuid4(), uuid.uuid4()
TRIP_TABLE, RATE_TABLE = uuid.uuid4(), uuid.uuid4()

# DS-TLC's shape: yellow trips, their rate code reached by ratecode_id.
LAYER = c.Layer(
    measures={
        "fare": c.Measure("fare", "SUM(total_amount)", TRIP),
        "trips": c.Measure("trips", "COUNT(*)", TRIP),
        "avg_fare": c.Measure("avg_fare", "AVG(total_amount)", TRIP),
    },
    dimensions={
        "rate_code": c.Dimension(uuid.uuid4(), "rate_code", "Loại giá cước", "name", RATE),
        "store_flag": c.Dimension(
            uuid.uuid4(), "store_flag", "Lưu rồi gửi", "store_and_fwd_flag", TRIP
        ),
        "day": c.Dimension(uuid.uuid4(), "day", "Ngày", "pickup_date", TRIP, is_time=True),
    },
    entity_tables={
        TRIP: c.Table(TRIP_TABLE, "public", "yellow_trip"),
        RATE: c.Table(RATE_TABLE, "public", "rate_code"),
    },
    joins=(c.Join(TRIP_TABLE, ("ratecode_id",), RATE_TABLE, ("code",)),),
)


def metric(expression: str, name: str = "Tiền chuyến") -> c.MetricVersion:
    return c.MetricVersion(
        id=uuid.uuid4(),
        metric_code="M",
        display_name=name,
        expression=expression,
        filters=(),
        unit="USD",
        decimals=2,
        period_semantics="sum_over_period",
        allowed_dimension_ids=frozenset(),
        certified=True,
    )


def test_a_key_that_matches_nothing_is_said_with_its_share() -> None:
    rows = [["Standard rate", 800.0], ["JFK", 130.0], [None, 70.0]]
    said = note(LAYER, metric("fare"), ["rate_code", "value"], rows)
    assert said == (
        "7,0% Tiền chuyến không gắn được Loại giá cước (khoá ratecode_id trống hoặc không khớp"
        " dòng nào ở bảng rate_code); dòng (trống) trong bảng là phần này."
    )


def test_an_empty_column_of_the_metrics_own_table() -> None:
    rows = [["N", 95], ["Y", 3], [None, 2]]
    said = note(LAYER, metric("trips", "Số chuyến"), ["store_flag", "value"], rows)
    assert said is not None
    assert said.startswith("2,0% Số chuyến không gắn được Lưu rồi gửi")
    assert "(cột của chiều trống ở bảng yellow_trip)" in said


def test_nothing_to_say() -> None:
    full = [["Standard rate", 900.0], ["JFK", 100.0]]
    assert note(LAYER, metric("fare"), ["rate_code", "value"], full) is None
    # A share of an average is no share of anything.
    assert (
        note(LAYER, metric("avg_fare"), ["rate_code", "value"], [["JFK", 70.0], [None, 30.0]])
        is None
    )
    # A day with no date is not a member left out of a cut the question made.
    assert note(LAYER, metric("fare"), ["day", "value"], [["2024-01-01", 1.0], [None, 1.0]]) is None
    # Below a tenth of a percent it is rounding, not a finding.
    tiny = [["Standard rate", 100_000.0], [None, 50.0]]
    assert note(LAYER, metric("fare"), ["rate_code", "value"], tiny) is None


def test_the_empty_member_is_named_so_the_caveat_can_point_at_it() -> None:
    """Left as None it was written "Mã 'None' (không xác định)"; a day with no date stays as it
    is, a time cut is not a member list."""
    rows = [["Standard rate", "2024-01-01", 800.0], [None, None, 70.0]]
    assert label_empty(LAYER, ["rate_code", "day", "value"], rows) == [
        ["Standard rate", "2024-01-01", 800.0],
        ["(trống)", None, 70.0],
    ]

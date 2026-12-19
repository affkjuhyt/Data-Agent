"""Catalogue look-ups of understand/analyst.py: found through names and synonyms, never a metric
the asker is denied."""

from __future__ import annotations

import uuid

import pytest

from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic.loader import SpaceLayer
from services.worker_agent.understand import analyst
from services.worker_agent.understand.resolver import (
    DimensionEntry,
    MetricEntry,
    ValueEntry,
    Vocabulary,
)

pytestmark = [pytest.mark.unit]

SALES, SALE = uuid.uuid4(), uuid.uuid4()
DAY = c.Dimension(uuid.uuid4(), "ngay", "Ngày", "order_date", SALE, is_time=True)
COUNTRY = c.Dimension(uuid.uuid4(), "quoc_gia", "Quốc gia", "country", SALE)
COLOR = c.Dimension(uuid.uuid4(), "mau", "Màu", "color", SALE)
REVENUE_ID, QUOTA_ID, SECRET_ID = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def version(code: str, name: str, allowed: set[uuid.UUID]) -> c.MetricVersion:
    return c.MetricVersion(
        id=uuid.uuid4(),
        metric_code=code,
        display_name=name,
        expression="doanh_thu",
        filters=(),
        unit="USD",
        decimals=0,
        period_semantics="sum_over_period",
        allowed_dimension_ids=frozenset(allowed),
        certified=True,
    )


LAYER = SpaceLayer(
    vocabulary=Vocabulary(
        metrics=[
            MetricEntry(REVENUE_ID, "DOANH_THU", "Doanh thu", certified=True),
            MetricEntry(QUOTA_ID, "CHI_TIEU", "Chỉ tiêu doanh số", certified=True),
            MetricEntry(SECRET_ID, "LUONG", "Quỹ lương", certified=True),
        ],
        dimensions=[DimensionEntry(d.id, d.code, d.name, d.is_time) for d in (DAY, COUNTRY, COLOR)],
        values=[ValueEntry("quoc_gia", "United States", "United States")],
        synonyms={
            "revenue": ("metric", str(REVENUE_ID)),
            "my": ("value", "quoc_gia", "United States"),
        },
    ),
    layer=c.Layer(
        measures={"doanh_thu": c.Measure("doanh_thu", "SUM(amount)", SALE)},
        dimensions={d.code: d for d in (DAY, COUNTRY, COLOR)},
        entity_tables={SALE: c.Table(SALES, None, "sales")},
    ),
    versions={
        REVENUE_ID: version("DOANH_THU", "Doanh thu", {COUNTRY.id}),
        QUOTA_ID: version("CHI_TIEU", "Chỉ tiêu doanh số", {COUNTRY.id}),
        SECRET_ID: version("LUONG", "Quỹ lương", set()),
    },
    version_rows={},
    datasets={},
    # The payroll metric is one this asker is denied.
    blocked_metric_ids=frozenset({SECRET_ID}),
)


def test_a_metric_is_found_by_its_synonym_and_described_with_its_cuts() -> None:
    assert [m["metric"] for m in analyst.search_metrics(LAYER, "revenue")] == ["DOANH_THU"]
    described = analyst.describe_metric(LAYER, "DOANH_THU")
    assert isinstance(described, dict)
    assert [d["dimension"] for d in described["dimensions"]] == ["quoc_gia"]
    assert described["time_dimension"] == "ngay"


def test_a_denied_metric_is_never_found_or_described() -> None:
    assert analyst.search_metrics(LAYER, "quỹ lương") == []
    assert (
        analyst.describe_metric(LAYER, "LUONG") == "không có chỉ số LUONG (hoặc bạn không được xem)"
    )


def test_a_value_is_found_by_its_label_or_an_approved_synonym() -> None:
    by_label = analyst.search_values(LAYER, "United States", "quoc_gia")
    by_synonym = analyst.search_values(LAYER, "Mỹ", None)
    assert [v["value"] for v in by_label] == [v["value"] for v in by_synonym] == ["United States"]

"""UC-03-02: external series against a metric (skills/external_factors.py)."""

from __future__ import annotations

import datetime
import math

import pytest

from services.worker_agent.skills import external_factors as ef

pytestmark = [pytest.mark.unit]

AS_OF = datetime.datetime(2026, 10, 1, tzinfo=datetime.UTC)
LABELS = ef.window("2026-09", 36)


def _metric() -> dict[str, float]:
    return {m: 2 + math.sin(i / 2.5) + i / 20 for i, m in enumerate(LABELS)}


def _leading(metric: dict[str, float], lag: int) -> dict[str, float]:
    """A series that is the metric `lag` months ahead: the metric follows it after `lag`."""
    return {ef.month_shift(m, -lag): 100 + 3 * v for m, v in metric.items()}


def _noise(seed: int) -> dict[str, float]:
    # Deterministic, unrelated to the metric.
    return {m: ((i * 7919 + seed * 104729) % 97) / 10 for i, m in enumerate(LABELS)}


def _run(series: list[ef.Series], alpha: float = 0.05, published: datetime.timedelta | None = None):
    return ef.result_of(
        metric_name="Tỷ lệ nợ xấu",
        metric=_metric(),
        labels=LABELS,
        series=series,
        alpha=alpha,
        as_of=AS_OF,
        last_published=AS_OF - (published or datetime.timedelta(days=3)),
    )


def test_the_window_is_the_months_up_to_the_period() -> None:
    assert len(LABELS) == 36 and LABELS[0] == "2023-10" and LABELS[-1] == "2026-09"


@pytest.mark.req("AC-03-02-01")
def test_a_leading_series_is_found_with_its_lag_coefficient_and_p_values() -> None:
    metric = _metric()
    result = _run(
        [
            ef.Series("s1", "CPI", "CPI", "Tổng cục Thống kê", _leading(metric, 2)),
            ef.Series("s2", "IBR", "Lãi suất liên ngân hàng", "NHNN", _noise(1)),
        ]
    )
    [factor] = result["external"]["factors"]
    [figure] = result["figures"]["factors"]
    assert factor["name"] == "CPI" and factor["lag_text"] == "trễ 2 tháng"
    assert figure["lag"] == 2 and figure["coefficient"] > 0.99
    assert figure["p_value"] < 1e-6 and figure["p_adjusted"] < 0.05
    assert len(factor["overlay"]["factor"]) == len(factor["overlay"]["metric"]) == 36
    assert "không phải nhân quả" in factor["overlay"]["note"]
    assert "không phải nhân quả" in result["summary"]
    # At most five factors, each lag within 0-6.
    many = _run(
        [ef.Series(f"s{n}", f"X{n}", f"X{n}", "NHNN", _leading(metric, n % 7)) for n in range(8)]
    )
    assert len(many["external"]["factors"]) == ef.TOP
    assert all(0 <= f["lag"] <= ef.MAX_LAG for f in many["figures"]["factors"])


@pytest.mark.req("AC-03-02-02")
def test_none_found_says_so_and_points_at_an_internal_decomposition() -> None:
    result = _run([ef.Series("s2", "IBR", "Lãi suất liên ngân hàng", "NHNN", _noise(1))])
    assert result["external"]["factors"] == []
    assert result["summary"].startswith(ef.NONE_FOUND)
    assert result["suggest"] == "decomposition"


@pytest.mark.req("AC-03-02-03")
def test_a_series_missing_over_a_fifth_of_the_months_is_left_out_saying_why() -> None:
    metric = _metric()

    def full() -> dict[str, float]:
        # Every month of the window has a value (the leading part ends two months early).
        return {**dict.fromkeys(LABELS, 100.0), **_leading(metric, 2)}

    cpi = full()
    # 9 of 36 months without a value: 25 %.
    for m in LABELS[3:12]:
        cpi.pop(m)
    result = _run([ef.Series("s1", "CPI", "CPI", "Tổng cục Thống kê", cpi)])
    assert result["external"]["factors"] == []
    [left] = result["excluded"]
    assert left["series"] == "CPI" and "9/36" in left["reason"] and "quá 20%" in left["reason"]
    # 7 of 36 (19 %) is kept.
    cpi = full()
    for m in LABELS[3:10]:
        cpi.pop(m)
    assert _run([ef.Series("s1", "CPI", "CPI", "Tổng cục Thống kê", cpi)])["excluded"] == []


@pytest.mark.req("AC-03-02-04")
def test_a_catalogue_last_updated_31_days_before_labels_the_result_old() -> None:
    series = [ef.Series("s1", "CPI", "CPI", "Tổng cục Thống kê", _leading(_metric(), 2))]
    assert _run(series, published=datetime.timedelta(days=31))["stale_data"] is True
    assert _run(series, published=datetime.timedelta(days=29))["stale_data"] is False


@pytest.mark.req("AC-03-02-06")
def test_benjamini_hochberg_drops_a_candidate_its_adjustment_lifts_past_the_threshold() -> None:
    assert ef.adjusted([0.04, 0.5]) == pytest.approx([0.08, 0.5])
    assert ef.adjusted([0.01, 0.02, 0.03]) == pytest.approx([0.03, 0.03, 0.03])
    series = ef.Series("s", "CPI", "CPI", "TCTK", {})

    def candidate(p_value: float) -> ef.Candidate:
        # p_raw is what one lag gave; p_value multiplies it by the seven lags tried.
        return ef.Candidate(series, 1, 0.4, p_value / (ef.MAX_LAG + 1), 30)

    pair = [candidate(0.04), candidate(0.5)]
    assert ef.rank(pair, 0.05) == []
    # A threshold raised in the skill's configuration keeps it.
    [(kept, p_adj)] = ef.rank(pair, 0.1)
    assert kept.p_value == pytest.approx(0.04) and p_adj == pytest.approx(0.08)

"""Tìm yếu tố bên ngoài (skill category `causal`, UC-03-02, BR-93): which approved external
series move with a metric, and with what delay.

Pure arithmetic over values the caller already read: the metric month by month (the Query
engine) and each series as it was published by the run's as_of (skill_runs reads only values
published before it, the latest revision among them, BR-11). For each series:

* more than MAX_MISSING of the window's months without a value: left out, saying so (E1);
* else, for each lag 0..MAX_LAG months, the Pearson correlation of the metric with the series
  that many months earlier, on the months both have; the series keeps the lag with the smallest
  p-value, which is then multiplied by the lags tried (Bonferroni: picking the best of seven is
  seven chances);
* across series, Benjamini-Hochberg: a candidate whose adjusted p-value is not below the skill's
  threshold (`alpha` of its step, DEFAULT_ALPHA when absent) is not a factor (BR-93).

At most TOP factors are named, the strongest first, each with its lag, coefficient, both
p-values, the two series on one 0..1 scale, and the reminder that moving together is not causing.
None found says so and points at a decomposition along the Data Space's own dimensions (5a). A
catalogue whose latest value was published more than STALE_AFTER before as_of labels the result
old data (E2).
"""

from __future__ import annotations

import datetime
import math
from dataclasses import dataclass
from typing import Any

from scipy import stats

MAX_LAG = 6
TOP = 5
MAX_MISSING = 0.2
MIN_POINTS = 8
DEFAULT_ALPHA = 0.05
STALE_AFTER = datetime.timedelta(days=30)
NOT_CAUSAL = (
    "Tương quan không phải nhân quả: chuỗi đi cùng chỉ số trong quá khứ chưa cho biết chuỗi đó"
    " gây ra biến động."
)
NONE_FOUND = "Không tìm thấy yếu tố bên ngoài giải thích được biến động này."


@dataclass(frozen=True)
class Series:
    id: str
    code: str
    name: str
    provider: str
    # Month ('2026-09') → the value published by as_of.
    values: dict[str, float]


def month_shift(label: str, months: int) -> str:
    year, month = int(label[:4]), int(label[5:7])
    index = year * 12 + month - 1 + months
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def window(end: str, periods: int) -> list[str]:
    """The `periods` months ending at `end`, oldest first."""
    return [month_shift(end, -n) for n in range(periods - 1, -1, -1)]


def adjusted(pvalues: list[float]) -> list[float]:
    """Benjamini-Hochberg adjusted p-values, in the order given."""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    out = [1.0] * m
    running = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        running = min(running, pvalues[i] * m / rank)
        out[i] = min(running, 1.0)
    return out


@dataclass(frozen=True)
class Candidate:
    series: Series
    lag: int
    coefficient: float
    p_raw: float
    points: int

    @property
    def p_value(self) -> float:
        # The best of MAX_LAG + 1 lags (Bonferroni over the lags tried).
        return min(1.0, self.p_raw * (MAX_LAG + 1))


def _best_lag(metric: dict[str, float], labels: list[str], series: Series) -> Candidate | None:
    best: Candidate | None = None
    for lag in range(MAX_LAG + 1):
        pairs = [
            (metric[m], series.values[month_shift(m, -lag)])
            for m in labels
            if m in metric and month_shift(m, -lag) in series.values
        ]
        if len(pairs) < MIN_POINTS:
            continue
        xs, ys = zip(*pairs, strict=True)
        if len(set(xs)) < 2 or len(set(ys)) < 2:
            continue  # a flat series correlates with nothing
        r, p = stats.pearsonr(xs, ys)
        if math.isnan(p):
            continue
        if best is None or p < best.p_raw:
            best = Candidate(series, lag, float(r), float(p), len(pairs))
    return best


def rank(candidates: list[Candidate], alpha: float) -> list[tuple[Candidate, float]]:
    """The candidates whose Benjamini-Hochberg p-value is below alpha, with it, strongest first."""
    adj = adjusted([c.p_value for c in candidates])
    kept = [(c, a) for c, a in zip(candidates, adj, strict=True) if a < alpha]
    return sorted(kept, key=lambda ca: (ca[1], -abs(ca[0].coefficient)))[:TOP]


def _scaled(values: list[float | None]) -> list[float]:
    known = [v for v in values if v is not None]
    low, high = (min(known), max(known)) if known else (0.0, 1.0)
    span = (high - low) or 1.0
    # A month without a value is drawn at the scale's middle; the overlay is a picture, not data.
    return [round((v - low) / span, 4) if v is not None else 0.5 for v in values]


def _lag_text(lag: int) -> str:
    return "cùng kỳ" if lag == 0 else f"trễ {lag} tháng"


def result_of(
    *,
    metric_name: str,
    metric: dict[str, float],
    labels: list[str],
    series: list[Series],
    alpha: float,
    as_of: datetime.datetime,
    last_published: datetime.datetime | None,
) -> dict[str, Any]:
    excluded: list[dict[str, str]] = []
    candidates: list[Candidate] = []
    for s in series:
        present = sum(1 for m in labels if m in s.values)
        missing = len(labels) - present
        if missing > MAX_MISSING * len(labels):
            excluded.append(
                {
                    "series": s.code,
                    "name": s.name,
                    "reason": f"Thiếu dữ liệu {missing}/{len(labels)} kỳ"
                    f" ({missing / len(labels):.0%}), quá 20%.",
                }
            )
            continue
        best = _best_lag(metric, labels, s)
        if best is None:
            excluded.append(
                {
                    "series": s.code,
                    "name": s.name,
                    "reason": f"Không đủ {MIN_POINTS} kỳ trùng với chỉ số để kiểm định.",
                }
            )
            continue
        candidates.append(best)
    found = rank(candidates, alpha)
    factors = []
    figures = []
    for c, p_adj in found:
        s = c.series
        factor_values = [s.values.get(month_shift(m, -c.lag)) for m in labels]
        factors.append(
            {
                "id": s.id,
                "name": s.name,
                "source_text": s.provider,
                "lag_text": _lag_text(c.lag),
                "correlation_text": f"r = {c.coefficient:.2f}",
                "test_text": f"p = {c.p_value:.3g}; sau hiệu chỉnh Benjamini-Hochberg {p_adj:.3g}",
                "significant": True,
                "verdict": "worth" if abs(c.coefficient) >= 0.5 else "weak",
                "overlay": {
                    "title": f"{metric_name} và {s.name} ({_lag_text(c.lag)})",
                    "factor_label": s.name,
                    "metric_label": metric_name,
                    "factor": _scaled(factor_values),
                    "metric": _scaled([metric.get(m) for m in labels]),
                    "note": NOT_CAUSAL,
                },
            }
        )
        figures.append(
            {
                "series": s.code,
                "lag": c.lag,
                "coefficient": round(c.coefficient, 6),
                "p_value": c.p_value,
                "p_adjusted": p_adj,
                "points": c.points,
            }
        )
    stale = last_published is None or as_of - last_published > STALE_AFTER
    if factors:
        summary = (
            f"{len(factors)} chuỗi bên ngoài đi cùng {metric_name} trong {len(labels)} tháng: "
            + ", ".join(f"{f['name']} ({f['lag_text']})" for f in factors)
            + ". "
            + NOT_CAUSAL
        )
    else:
        summary = (
            f"{NONE_FOUND} Thử phân rã {metric_name} theo các chiều nội bộ (vùng, sản phẩm, …)."
        )
    return {
        "summary": summary,
        "external": {
            "title": f"Yếu tố bên ngoài của {metric_name}",
            "scope_text": f"So {len(series)} chuỗi bên ngoài với {metric_name} trong"
            f" {len(labels)} tháng, độ trễ 0-{MAX_LAG} tháng",
            "factors": factors,
            "method_note": "Tương quan Pearson trên các tháng cả hai cùng có; mỗi chuỗi giữ độ trễ"
            f" có p nhỏ nhất (nhân với {MAX_LAG + 1} độ trễ đã thử), rồi hiệu chỉnh"
            f" Benjamini-Hochberg giữa các chuỗi, ngưỡng {alpha:g}. Chỉ dùng giá trị đã công bố"
            " trước thời điểm xét. " + NOT_CAUSAL,
        },
        "figures": {"factors": figures},
        "excluded": excluded,
        "alpha": alpha,
        "periods": len(labels),
        "suggest": None if factors else "decomposition",
        "stale_data": stale,
        "catalogue_updated_at": last_published.isoformat() if last_published else None,
    }

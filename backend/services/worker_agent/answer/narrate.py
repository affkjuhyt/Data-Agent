"""An answer's figure and how its value is written (tab 5 G5.15).

Every number in an answer is a figure F1…Fn with its source (a query run's row and column, or a
compute run's expression), written the Vietnamese way (1.234.567,89). A figure whose data product is
overdue is masked (masked_stale) and one with no data in time is "CHƯA CÓ" (not_available) (BR-178).
"""

from __future__ import annotations

import decimal
from dataclasses import dataclass, field
from typing import Any, Literal

from libs import language

DisplayState = Literal["shown", "masked_stale", "not_available"]


@dataclass
class Figure:
    key: str  # F1…
    label: str
    value: decimal.Decimal | None
    unit: str | None
    decimals: int
    row: int
    column: str
    dimensions: dict[str, str] = field(default_factory=dict)
    display_state: DisplayState = "shown"
    stale_note: str | None = None
    # A figure computed from others (answer/insights.py): its expression over their keys, and
    # whether it reads as a change (+/-).
    expr: str | None = None
    signed: bool = False
    published_result_id: str | None = None
    comparison_only: bool = False

    def as_json(
        self,
        query_run_id: str,
        metric_version_id: str,
        trust: str,
        compute_run_id: str | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # G5.15: a figure's source is {query_run_id, row, col} or {compute_run_id, expr}.
        source: dict[str, Any] = (
            {"compute_run_id": compute_run_id, "expr": self.expr}
            if self.expr
            else {
                "published_result_id": self.published_result_id,
                "row": self.row,
                "col": self.column,
            }
            if self.published_result_id
            else {"query_run_id": query_run_id, "row": self.row, "col": self.column}
        )
        return {
            "key": self.key,
            "label": self.label,
            "value": format(self.value, "f") if self.value is not None else None,
            "unit": self.unit,
            "decimals": self.decimals,
            "dimensions": self.dimensions,
            "display_state": self.display_state,
            "source": source,
            "query_run_id": None if self.expr or self.published_result_id else query_run_id,
            "metric_version_id": metric_version_id,
            "trust": trust,
            "signed": self.signed,
            "comparison_only": self.comparison_only,
            "provenance": provenance,
        }


def vn_number(value: decimal.Decimal, decimals: int, locale: str | None = None) -> str:
    """1234567.891 → "1.234.567,89" in vi-VN (A1.1 keeps the full value; this is only how it
    reads). The organisation's locale writes it its way (libs/language.number, GEN-41)."""
    return language.number(value, decimals, locale)


def shown_value(f: Figure) -> str:
    """A shown figure as the text writes it: "1.234,5 tỷ đồng", "1,84%", "+0,12 điểm %"."""
    assert f.value is not None
    unit = f" {f.unit}" if f.unit and f.unit != "%" else (f.unit or "")
    sign = "+" if f.signed and f.value > 0 else ""
    return f"{sign}{vn_number(f.value, f.decimals)}{unit}"

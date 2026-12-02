"""AE-11 (ASK_ENGINE_SPEC §8.2): what a conversation has settled, as the agent's planner reads it
(understand/slots.py, `<slots>` in the planner's situation): the reading of the turn before and
the member it put first, so "đó", "con số này" and a bare period resolve.

The thirty multi-turn cases that held the rule pass's inheritance (`follow_up`) went with the
rule path in wave 2 (25/11/2026): a follow-up reaches the planner as asked, with the
conversation and these slots."""

from __future__ import annotations

from typing import Any

import pytest

from services.worker_agent.understand import slots as sl

pytestmark = [pytest.mark.unit]


def _figures(dimension: str, values: dict[str, float]) -> list[dict[str, Any]]:
    return [
        {"key": f"F{n}", "value": str(v), "dimensions": {dimension: member}}
        for n, (member, v) in enumerate(values.items(), start=1)
    ]


BY_CATEGORY = _figures(
    "nhom_hang", {"Accessories": 700_000, "Bikes": 28_000_000, "Clothing": 1_000_000}
)
Y2013 = "2013-01-01/2014-01-01"


def test_the_subject_is_the_top_member_of_the_cut() -> None:
    s = sl.from_chips(
        [{"kind": "metric", "value": "DOANH_THU", "label": "Doanh thu"},
         {"kind": "dimension", "value": "nhom_hang", "label": "Nhóm sản phẩm"}],
        figures=BY_CATEGORY,
    )  # fmt: skip
    assert s.subject == sl.Subject("nhom_hang", "Bikes", "Bikes")
    assert s.last_figures == ["F1", "F2", "F3"] and s.source == "metrics"
    # Figures cut by two dimensions name no single top member.
    mixed = [{"key": "F1", "value": "9", "dimensions": {"nhom_hang": "Bikes", "khu_vuc": "X"}}]
    assert sl.from_chips(s.chips, figures=mixed).subject is None


def test_the_slots_are_rendered_for_the_planner() -> None:
    s = sl.from_chips(
        [{"kind": "metric", "value": "DOANH_THU", "label": "Doanh thu"},
         {"kind": "filter", "value": "khu_vuc=Europe", "label": "Europe"},
         {"kind": "period", "value": Y2013, "label": "năm 2013"}]
    )  # fmt: skip
    rendered = sl.render(s)
    assert "subject" not in rendered and "Doanh thu (DOANH_THU)" in rendered

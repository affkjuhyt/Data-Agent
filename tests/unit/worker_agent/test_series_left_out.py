"""A series read alongside a shown one is shown too (blocks.sibling_series_left_out)."""

from __future__ import annotations

import pytest

from services.worker_agent.agentic import blocks as b
from services.worker_agent.agentic.workspace import Workspace

pytestmark = pytest.mark.unit

MONTHS = [["2013-01", 1.0], ["2013-02", 2.0]]


def reading(metric: str, group_by: list[str], period: str = "2013") -> dict[str, object]:
    return {"metric": metric, "group_by": group_by, "period": period, "grain": "month"}


def test_the_series_read_with_a_shown_one_are_asked_for() -> None:
    ws = Workspace()
    revenue = ws.add(
        title="Doanh thu",
        columns=["Tháng", "v"],
        rows=MONTHS,
        trust="certified",
        tool="query_metric",
        reading=reading("DT", ["thang"]),
    )
    orders = ws.add(
        title="Số đơn",
        columns=["Tháng", "v"],
        rows=MONTHS,
        trust="certified",
        tool="query_metric",
        reading=reading("SO_DON", ["thang"]),
    )
    # Another period, another cut, one number: not the same board.
    ws.add(
        title="Năm trước",
        columns=["Tháng", "v"],
        rows=MONTHS,
        trust="certified",
        tool="query_metric",
        reading=reading("SO_DON", ["thang"], "2012"),
    )
    ws.add(
        title="Theo vùng",
        columns=["Vùng", "v"],
        rows=MONTHS,
        trust="certified",
        tool="query_metric",
        reading=reading("SO_DON", ["vung"]),
    )
    ws.add(
        title="Một số",
        columns=["v"],
        rows=[[3.0]],
        trust="certified",
        tool="query_metric",
        reading=reading("AOV", []),
    )
    drafts = [b.BlockDraft(type="table", dataset=revenue.id)]
    assert [d.id for d in b.sibling_series_left_out({revenue.id}, ws)] == [orders.id]
    why = b.series_left_out(drafts, ws)
    assert why is not None and orders.id in why
    assert b.series_left_out([*drafts, b.BlockDraft(type="table", dataset=orders.id)], ws) is None


def test_a_contribution_table_sets_no_cut() -> None:
    ws = Workspace()
    raw = ws.add(
        title="Doanh thu theo nhóm",
        columns=["Nhóm", "v"],
        rows=MONTHS,
        trust="certified",
        tool="query_metric",
        reading=reading("DT", ["nhom"]),
    )
    split = ws.add(
        title="Đóng góp theo nhóm",
        columns=["Nhóm", "v"],
        rows=MONTHS,
        trust="certified",
        tool="explain_change",
        reading=raw.reading,
    )
    assert b.sibling_series_left_out({split.id}, ws) == []

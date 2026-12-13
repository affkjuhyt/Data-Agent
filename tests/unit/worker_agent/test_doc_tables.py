"""DA-12: sum_document_tables picks rows and columns by the table's own words (a number exactly,
a word up to a typo), leaves the total rows out of a sum of details and refuses mixed units."""

from __future__ import annotations

import datetime
from typing import Any

import pytest

from services.worker_agent.agentic import specialists
from services.worker_agent.agentic.tools import TOOLS
from services.worker_agent.agentic.tools import doc_tables as dt

pytestmark = [pytest.mark.unit, pytest.mark.req("DA-12")]


def _cell(
    row: str,
    column: str,
    *,
    total: bool = False,
    unit: str | None = "USD",
    origin: str = "layout",
    table: str = "t1",
) -> dict[str, Any]:
    return {
        "table_id": table,
        "document_id": "d1",
        "document_title": "Báo cáo doanh thu Internet",
        "caption": "Bảng 1. Doanh thu theo nhóm vùng",
        "row_label": row,
        "column_label": column,
        "is_total": total,
        "unit": unit,
        "page": 1,
        "origin": origin,
    }


CELLS = [
    _cell(r, c, total=r == "Tổng cộng")
    for r in ("Europe", "North America", "Pacific", "Tổng cộng")
    for c in ("Năm 2012", "Năm 2013")
]


@pytest.mark.parametrize(
    ("label", "phrase", "expected"),
    [
        ("Năm 2013", "2013", True),
        ("Năm 2013", "nam 2013", True),
        ("Năm 2012", "Năm 2013", False),
        ("Năm 2024 > Thực hiện", "thuc hien", True),
        ("Năm 2024 > Thực hiện", "Kế hoạch", False),
        ("North America", "north americas", True),
        ("Europe", "", False),
    ],
)
def test_a_label_is_matched_by_every_word_a_number_exactly(
    label: str, phrase: str, expected: bool
) -> None:
    assert dt.matches(label, phrase) is expected


def test_the_total_row_is_left_out_unless_asked_by_name() -> None:
    chosen = dt.plan(dt.SumDocumentTablesArgs(columns=["2013"]), list(CELLS))
    assert isinstance(chosen, dict)
    assert {c["row_label"] for c in chosen["cells"]} == {"Europe", "North America", "Pacific"}
    assert chosen["columns"] == {"Năm 2013"} and chosen["left_totals"] == 1
    sql = dt.sum_sql("bang_x", dt.SumDocumentTablesArgs(), chosen, datetime.date(2026, 12, 13))
    assert "NOT is_total" in sql and "column_label\" IN ('Năm 2013')" in sql
    assert 'GROUP BY "row_label"' in sql
    named = dt.plan(dt.SumDocumentTablesArgs(rows=["tong cong"], columns=["2013"]), list(CELLS))
    assert isinstance(named, dict) and named["rows"] == {"Tổng cộng"}


def test_what_cannot_be_read_is_said_with_the_tables_words() -> None:
    missing = dt.plan(dt.SumDocumentTablesArgs(columns=["2014"]), list(CELLS))
    assert isinstance(missing, str) and "Năm 2013" in missing
    mixed = [*CELLS, _cell("Europe", "Tỷ trọng", unit="%")]
    refused = dt.plan(dt.SumDocumentTablesArgs(rows=["Europe"], group_by=["column"]), mixed)
    assert isinstance(refused, str) and "đơn vị khác nhau" in refused


def test_a_label_with_a_quote_is_written_as_sql_text() -> None:
    chosen = dt.plan(dt.SumDocumentTablesArgs(), [_cell("O'Brien", "Năm 2013")])
    assert isinstance(chosen, dict)
    sql = dt.sum_sql(
        "bang_x",
        dt.SumDocumentTablesArgs(rows=["brien"]),
        {**chosen, "rows": {"O'Brien"}},
        datetime.date(2026, 1, 1),
    )
    assert "'O''Brien'" in sql


def test_it_is_offered_to_the_documents_specialist() -> None:
    assert "sum_document_tables" in TOOLS
    assert "sum_document_tables" in specialists.DOCUMENTS.tool_names


def test_a_single_value_is_read_as_a_list() -> None:
    """The planner wrote group_by "row" and the plan was refused (DS-AW, 13/12/2026)."""
    args = dt.SumDocumentTablesArgs.model_validate({"group_by": "row", "columns": "Năm 2013"})
    assert args.group_by == ["row"] and args.columns == ["Năm 2013"]


def test_columns_are_never_added_together_unless_named() -> None:
    """A year left out of the arguments added 2012 and 2013 into one figure (DS-AW, 13/12/2026)."""
    silent = dt.plan(dt.SumDocumentTablesArgs(), list(CELLS))
    assert isinstance(silent, str) and "Năm 2012" in silent and "Năm 2013" in silent
    both = dt.plan(dt.SumDocumentTablesArgs(columns=["2012", "2013"]), list(CELLS))
    assert isinstance(both, dict) and both["columns"] == {"Năm 2012", "Năm 2013"}
    split = dt.plan(dt.SumDocumentTablesArgs(group_by=["row", "column"]), list(CELLS))
    assert isinstance(split, dict)


@pytest.mark.req("DA-16")
def test_figures_read_from_a_chart_are_said_so() -> None:
    """A chart read into a table (DA-16): the coverage says which figures came from a chart, and
    that estimates against an axis are approximate."""
    assert dt._from_charts(CELLS) == ""
    printed = [*CELLS, _cell("Europe", "Năm 2013", origin="chart_labels", table="t2")]
    assert "1 bảng là số đọc từ biểu đồ" in dt._from_charts(printed)
    assert "ước lượng" not in dt._from_charts(printed)
    estimated = [*printed, _cell("Pacific", "Năm 2013", origin="chart_axis", table="t3")]
    assert "2 bảng" in dt._from_charts(estimated) and "ước lượng theo trục" in dt._from_charts(
        estimated
    )
    rows = [("t1", "d1", "Báo cáo", None, "A", "B", False, "USD", "2", "chart_axis")]
    assert dt.cells_of(rows)[0]["origin"] == "chart_axis"

"""DA-12: a document's table parts assembled in memory into one grid (as table_query reads one),
and its total rows found by addition, not by their words."""

from __future__ import annotations

import decimal
import types
import uuid
from typing import Any

import pytest

from services.worker_agent.documents import table_dataset as td

pytestmark = [pytest.mark.unit, pytest.mark.req("DA-12")]

DOCUMENT = uuid.uuid4()


def _table(n_rows: int, continues: uuid.UUID | None = None) -> Any:
    return types.SimpleNamespace(
        id=uuid.uuid4(),
        document_id=DOCUMENT,
        caption="Bảng 1",
        header_rows=1,
        n_rows=n_rows,
        continues_table_id=continues,
    )


def _cells(table: Any, rows: list[list[Any]]) -> list[Any]:
    out = []
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            number = isinstance(v, int | float) and not isinstance(v, bool)
            out.append(
                types.SimpleNamespace(
                    table_id=table.id,
                    row_idx=r,
                    col_idx=c,
                    row_span=1,
                    col_span=1,
                    text=str(v),
                    numeric_value=decimal.Decimal(v) if number else None,
                    unit=None,
                    is_header=r == 0,
                    page_no=1,
                    bbox=None,
                )
            )
    return out


def test_a_continued_table_is_one_grid_and_its_total_is_found_by_addition() -> None:
    head = _table(3)
    tail = _table(3, continues=head.id)
    cells = _cells(head, [["Khoản", "Q1", "Q2"], ["A", 10, 20], ["B", 5, 7]]) + _cells(
        tail, [["Khoản", "Q1", "Q2"], ["C", 1, 3], ["Cộng", 16, 30]]
    )
    # The continuation listed first: it is still read from its head.
    [grid] = td.assemble([tail, head], cells)
    assert grid.table_id == head.id
    assert sorted({c.row for c in grid.cells}) == [0, 1, 2, 3, 4]
    assert td.total_rows(grid) == {4}
    document = types.SimpleNamespace(
        doc_no="BC-1", title="Báo cáo", file_name="bc.pdf", effective_from=None, effective_to=None
    )
    rows = td.rows_of(grid, 1, document)
    names = [c.name for c in td.COLUMNS]
    by = [dict(zip(names, r, strict=True)) for r in rows]
    assert (by[0]["row_no"], by[0]["row_label"], by[0]["column_label"]) == (1, "A", "Q1")
    # A figure is written as its exact decimal text, the table's numeric column reads it.
    assert [
        (r["row_no"], r["row_label"], r["column_label"], r["value"]) for r in by if r["is_total"]
    ] == [
        (4, "Cộng", "Q1", "16"),
        (4, "Cộng", "Q2", "30"),
    ]


def test_a_row_labelled_total_that_does_not_add_up_is_a_row() -> None:
    table = _table(4)
    cells = _cells(table, [["Khoản", "Q1", "Q2"], ["A", 10, 20], ["B", 5, 7], ["Tổng", 99, 1]])
    [grid] = td.assemble([table], cells)
    assert td.total_rows(grid) == set()


def test_a_table_without_body_or_figures_gives_no_rows() -> None:
    table = _table(1)
    [grid] = td.assemble([table], _cells(table, [["Khoản", "Ghi chú"]]))
    assert td.total_rows(grid) == set()
    assert (
        td.rows_of(
            grid,
            1,
            types.SimpleNamespace(
                doc_no=None, title=None, file_name="x", effective_from=None, effective_to=None
            ),
        )
        == []
    )


@pytest.mark.req("DA-16")
def test_a_chart_read_into_a_table_says_so_on_every_figure() -> None:
    table = _table(3)
    table.origin = "chart_axis"
    cells = _cells(table, [["Vùng", "2012"], ["Europe", 10], ["Pacific", 12]])
    [grid] = td.assemble([table], cells)
    document = types.SimpleNamespace(
        doc_no=None, title="Báo cáo", file_name="bc.pdf", effective_from=None, effective_to=None
    )
    names = [c.name for c in td.COLUMNS]
    origins = {dict(zip(names, r, strict=True))["origin"] for r in td.rows_of(grid, 1, document)}
    assert origins == {"chart_axis"}
    # A table read before origin existed (or by a reader that does not set it) is a grid's.
    plain = _table(2)
    [grid] = td.assemble([plain], _cells(plain, [["Vùng", "2012"], ["Europe", 10]]))
    assert grid.origin == "layout"

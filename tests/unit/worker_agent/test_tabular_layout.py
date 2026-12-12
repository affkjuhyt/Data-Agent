"""DA-06: a report sheet's layout found from its cells (libs/tabular/layout.py): title rows, a
header on two rows under merged cells, labels written once per group, totals checked by addition,
periods across the columns turned into rows; a plain table is left as it is."""

from __future__ import annotations

from typing import Any

import pytest

from libs.tabular import layout as lay

pytestmark = [pytest.mark.unit, pytest.mark.req("DA-06")]

# A sheet as openpyxl gives it (values_only): merged cells are a value and Nones.
REPORT: list[list[Any]] = [
    ["BÁO CÁO DOANH THU QUÝ 1/2024", None, None, None, None, None],
    ["Đơn vị: triệu đồng", None, None, None, None, None],
    [None, None, None, None, None, None],
    ["Vùng", "Sản phẩm", "Doanh thu", None, None, "Cả quý"],
    [None, None, "T1", "T2", "T3", None],
    ["Miền Bắc", "Xe đạp", 10, 20, 30, 60],
    [None, "Phụ kiện", 1, 2, 3, 6],
    ["Cộng Miền Bắc", None, 11, 22, 33, 66],
    ["Miền Nam", "Xe đạp", 40, 50, 60, 150],
    [None, "Phụ kiện", 4, 5, 6, 15],
    ["Cộng Miền Nam", None, 44, 55, 66, 165],
    ["TỔNG CỘNG", None, 55, 77, 99, 231],
    ["Nguồn: phòng kinh doanh", None, None, None, None, None],
]


def test_a_report_sheet_is_read_as_its_table() -> None:
    found = lay.detect(REPORT)
    assert (found.header_start, found.header_rows) == (3, 2)
    assert found.columns == [
        "Vùng",
        "Sản phẩm",
        "Doanh thu - T1",
        "Doanh thu - T2",
        "Doanh thu - T3",
        "Cả quý",
    ]
    # Two subtotals and the grand total, found by addition, not by "Cộng"/"TỔNG".
    assert [r + 1 for r in found.totals] == [8, 11, 12]
    assert found.fill_down == [0]
    assert found.periods == {"Doanh thu": [2, 3, 4]} and found.sum_columns == [5]
    described = found.describe()
    assert described["title_rows"] == 3 and described["joined_header"] is True
    assert described["periods"] == {"Doanh thu": ["T1", "T2", "T3"]}
    assert described["sum_columns"] == ["Cả quý"] and described["fill_down"] == ["Vùng"]


def test_applied_the_rows_are_filled_down_totals_dropped_and_periods_turned() -> None:
    columns, rows, _ = lay.apply(REPORT)
    assert columns == ["Vùng", "Sản phẩm", "Kỳ", "Doanh thu"]
    assert rows[:4] == [
        ["Miền Bắc", "Xe đạp", "T1", 10],
        ["Miền Bắc", "Xe đạp", "T2", 20],
        ["Miền Bắc", "Xe đạp", "T3", 30],
        ["Miền Bắc", "Phụ kiện", "T1", 1],
    ]
    assert len(rows) == 12  # 4 detail rows by 3 months; no total, no note
    # The sum is the sheet's grand total: nothing counted twice.
    assert sum(r[3] for r in rows) == 231


def test_each_operation_can_be_left_out() -> None:
    columns, rows, _ = lay.apply(REPORT, unpivot=False, drop_totals=False, fill_down=False)
    assert columns[-1] == "Cả quý" and len(rows) == 7
    assert rows[1][0] is None and rows[2][0] == "Cộng Miền Bắc"


def test_a_plain_table_is_left_as_it_is() -> None:
    plain = [["Vùng", "Doanh thu"], ["Bắc", 10], ["Nam", 20], ["Trung", 15]]
    found = lay.detect(plain)
    assert found.plain
    assert lay.apply(plain)[:2] == (
        ["Vùng", "Doanh thu"],
        [["Bắc", 10], ["Nam", 20], ["Trung", 15]],
    )


def test_a_row_that_does_not_add_up_is_a_row_not_a_total() -> None:
    sheet = [["Vùng", "Doanh thu", "Chi phí"], ["A", 1, 5], ["B", 2, 6], ["Tổng", 3, 99]]
    # "Tổng" whose costs do not add up stays a row: a label is never what decides.
    assert lay.detect(sheet).totals == []


def test_a_text_table_does_not_grow_a_second_header_row() -> None:
    sheet = [["Mã", "Tên", "Nhóm"], ["A1", "Xe", "Bikes"], ["A2", "Mũ", "Clothing"]]
    assert lay.detect(sheet).header_rows == 1


def test_periods_beside_a_figure_that_is_no_sum_are_not_turned() -> None:
    sheet = [
        ["Sản phẩm", "2022", "2023", "2024", "Giá bán"],
        ["Xe", 1, 2, 3, 100],
        ["Mũ", 4, 5, 6, 20],
    ]
    found = lay.detect(sheet)
    # The price would repeat on every year: the rows are not turned.
    assert found.periods == {} and found.columns[1:4] == ["2022", "2023", "2024"]


@pytest.mark.parametrize(
    ("label", "period"),
    [
        ("T1", True),
        ("Tháng 12", True),
        ("Q3", True),
        ("Quý IV", True),
        ("2024", True),
        ("2024-05", True),
        ("05/2024", True),
        ("Jan", True),
        ("Doanh thu", False),
        ("T13", False),
        ("Ghi chú", False),
    ],
)
def test_period_names(label: str, period: bool) -> None:
    assert bool(lay._PERIOD.match(label)) is period


def test_csv_text_figures_read_as_numbers() -> None:
    sheet = [["Vùng", "A", "B"], ["X", "1.000,5", "2"], ["Y", "2.000,5", "3"], ["Z", "3.001", "5"]]
    assert lay.detect(sheet).totals == [3]


TWO_TABLES: list[list[Any]] = [
    ["DOANH THU THEO VÙNG"],
    ["Vùng", "Doanh thu"],
    ["Bắc", 10],
    ["Nam", 20],
    [],
    ["SỐ ĐƠN THEO KÊNH"],
    ["Kênh", "Số đơn", "Ghi chú"],
    ["Online", 5, "web"],
    ["Cửa hàng", 7, "HN"],
    ["Đại lý", 9, "SG"],
]


@pytest.mark.req("DA-14")
def test_a_sheet_of_two_tables_reads_one_at_a_time() -> None:
    assert lay.blocks(TWO_TABLES) == [(0, 4), (5, 10)]
    # The largest by default, with every table listed for the screen.
    columns, rows, found = lay.apply(TWO_TABLES)
    assert columns == ["Kênh", "Số đơn", "Ghi chú"] and len(rows) == 3
    assert found.table == 1 and not found.plain
    described = found.describe()
    assert described["tables"] == [
        {"index": 0, "first_row": 1, "last_row": 4, "title": "DOANH THU THEO VÙNG"},
        {"index": 1, "first_row": 6, "last_row": 10, "title": "SỐ ĐƠN THEO KÊNH"},
    ]
    # Rows are said as the sheet numbers them: the second table's title is row 6.
    assert described["first_row"] == 6 and described["title_rows"] == 1
    columns, rows, found = lay.apply(TWO_TABLES, table=0)
    assert columns == ["Vùng", "Doanh thu"] and rows == [["Bắc", 10], ["Nam", 20]]


@pytest.mark.req("DA-14")
def test_an_empty_row_inside_a_table_does_not_split_it() -> None:
    sheet = [["Vùng", "Doanh thu"], ["Bắc", 10], [], ["Nam", 20], ["Trung", 30]]
    assert lay.blocks(sheet) == [(0, 5)]
    assert lay.apply(sheet)[1] == [["Bắc", 10], ["Nam", 20], ["Trung", 30]]
    # One table: no list of tables for the screen to choose from.
    assert lay.apply(sheet)[2].tables == []

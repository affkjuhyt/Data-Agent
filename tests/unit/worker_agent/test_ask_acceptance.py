"""Acceptance of an answer the worker already writes (UC-01-01, UC-01-06)."""

from __future__ import annotations

import datetime
import decimal
import io

import pytest
from openpyxl import load_workbook

from libs.contracts.v1.trust import TrustCode, code_of
from services.worker_agent.answer.narrate import Figure, text_of
from services.worker_agent.exports import Sheet, _footer, write_xlsx
from services.worker_agent.query.executor import MAX_ROWS
from services.worker_agent.runs import ROWS_KEPT

pytestmark = pytest.mark.unit


@pytest.mark.req("AC-01-01-07")
def test_an_uncertified_metric_is_exploratory() -> None:
    assert code_of("chưa có định nghĩa chuẩn") is TrustCode.EXPLORATORY


@pytest.mark.req("AC-01-01-08")
def test_a_long_result_keeps_ten_thousand_rows_and_says_the_data_is_the_latest() -> None:
    assert MAX_ROWS == 10_000
    assert ROWS_KEPT == 50
    text = text_of(
        [
            Figure(
                key="F1",
                label="Tỷ lệ nợ xấu",
                value=decimal.Decimal("2.32"),
                unit="%",
                decimals=2,
                row=0,
                column="npl",
            )
        ],
        metric_name="Tỷ lệ nợ xấu",
        group_by_names=[],
        period_label=None,
        filters_label=None,
        latest_note="Không nêu kỳ: số liệu là dữ liệu mới nhất có trong nguồn.",
        truncated=True,
    )
    assert "Không nêu kỳ: số liệu là dữ liệu mới nhất có trong nguồn." in text
    assert "Kết quả có hơn 10.000 dòng; bảng chỉ có 10.000 dòng đầu." in text


@pytest.mark.req("AC-01-06-01")
def test_an_export_names_who_exported_it_when_and_which_definition() -> None:
    when = datetime.datetime(2026, 10, 8, 10, 52, tzinfo=datetime.UTC)
    definition = "Tỷ lệ nợ xấu là nợ nhóm 3-5 trên tổng dư nợ."
    footer = _footer("lan.nguyen", when, "30/09/2026", [definition])
    blob = write_xlsx([Sheet(title="Du lieu", columns=["vung"], rows=[["HN"]])], footer)
    book = load_workbook(io.BytesIO(blob))
    cells = [cell.value for row in book.active.iter_rows() for cell in row if cell.value]
    assert "Người xuất" in cells and "lan.nguyen" in cells
    assert "Thời điểm xuất" in cells and "08/10/2026 10:52 UTC" in cells
    assert "Dữ liệu tính đến" in cells and "30/09/2026" in cells
    assert "Định nghĩa chỉ số" in cells and definition in cells

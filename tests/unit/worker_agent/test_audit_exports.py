"""The file of an audit export and its signature (UC-11-03 step 4, BR-138, AC-11-03-06)."""

from __future__ import annotations

import csv
import datetime
import io
import json
import uuid

import pytest
from hypothesis import given
from hypothesis import strategies as st
from openpyxl import load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from services.worker_agent import audit_exports
from services.worker_agent.audit_exports import (
    COLUMNS,
    SigningKeyMissing,
    sign,
    signing_key,
    verify,
    write_file,
)
from services.worker_agent.exports import safe

pytestmark = [pytest.mark.unit]

ORG = uuid.UUID("018f0000-0000-7000-8000-000000000001")


def _row(**over: object) -> dict[str, object]:
    row: dict[str, object] = {c: None for c in COLUMNS}
    row.update(
        id=uuid.UUID(int=1),
        seq=7,
        occurred_at=datetime.datetime(2026, 10, 1, 8, 0, tzinfo=datetime.UTC),
        actor_kind="user",
        service="api",
        action="query.executed",
        outcome="ok",
        after={"note": "=HYPERLINK(1)", "rows": 3},
        prev_hash="0" * 64,
        hash="a" * 64,
    )
    row.update(over)
    return row


def test_a_csv_has_the_log_columns_and_no_cell_a_spreadsheet_would_run() -> None:
    body = write_file("csv", [_row(action="=cmd|'/c calc'!A1")])
    text = body.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == list(COLUMNS)
    got = dict(zip(rows[0], rows[1], strict=True))
    assert got["action"].startswith("'=")
    assert got["seq"] == "7" and got["occurred_at"] == "2026-10-01T08:00:00+00:00"
    assert json.loads(got["after"]) == {"note": "=HYPERLINK(1)", "rows": 3}


def test_a_jsonl_file_is_one_object_per_row_in_column_order() -> None:
    body = write_file("jsonl", [_row(), _row(seq=8)])
    lines = body.decode().splitlines()
    assert [json.loads(line)["seq"] for line in lines] == [7, 8]
    assert list(json.loads(lines[0])) == list(COLUMNS)
    assert json.loads(lines[0])["after"] == {"note": "=HYPERLINK(1)", "rows": 3}


def _sheet(body: bytes) -> list[tuple[object, ...]]:
    return list(load_workbook(io.BytesIO(body), read_only=True).active.iter_rows(values_only=True))


def test_an_xlsx_has_the_log_columns_numbers_as_numbers_and_no_formula() -> None:
    rows = _sheet(write_file("xlsx", [_row(action="=cmd|'/c calc'!A1"), _row(seq=8)]))
    assert rows[0] == COLUMNS
    got = dict(zip(COLUMNS, rows[1], strict=True))
    assert got["seq"] == 7 and rows[2][COLUMNS.index("seq")] == 8
    assert str(got["action"]).startswith("'=")
    assert json.loads(str(got["after"])) == {"note": "=HYPERLINK(1)", "rows": 3}


def _visible(text: str) -> str:
    return ILLEGAL_CHARACTERS_RE.sub(lambda m: f"\\u{ord(m.group()):04x}", text)


@given(st.text())
def test_any_text_a_row_holds_still_makes_a_workbook_that_keeps_it(text: str) -> None:
    # openpyxl refused a whole workbook over one control character in one cell; an audit row
    # keeps it, made visible, instead of losing it.
    rows = _sheet(write_file("xlsx", [_row(action=text)]))
    kept = str(safe(_visible(text)))
    assert (rows[1][COLUMNS.index("action")] or "") == kept.replace("\r\n", "\n").replace(
        "\r", "\n"
    )


@pytest.mark.parametrize("text", ["\x01=1+1", "\x00@SUM(A1)", "\x1f+1"])
def test_a_control_character_before_a_formula_does_not_uncover_it(text: str) -> None:
    body = write_file("xlsx", [_row(action=text)])
    cell = load_workbook(io.BytesIO(body)).active.cell(row=2, column=COLUMNS.index("action") + 1)
    assert cell.data_type == "s"
    assert not str(cell.value).startswith(("=", "+", "-", "@"))


def test_a_cell_excel_would_cut_fails_rather_than_open_cut_short() -> None:
    with pytest.raises(audit_exports.exports.ExportFailed):
        write_file("xlsx", [_row(action="x" * 32_768)])


def test_an_xlsx_too_long_for_one_worksheet_fails_rather_than_open_cut_short(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(audit_exports, "XLSX_ROWS", 2)
    with pytest.raises(audit_exports.exports.ExportFailed):
        write_file("xlsx", [_row(), _row(seq=8)])
    assert len(_sheet(write_file("xlsx", [_row()]))) == 2


def test_an_empty_export_is_still_a_file_with_its_header() -> None:
    assert write_file("csv", []).decode("utf-8-sig").strip() == ",".join(COLUMNS)
    assert write_file("jsonl", []) == b""


def test_the_signature_names_the_file_digest_and_is_checked_against_it() -> None:
    body = b"seq,action\n1,a\n"
    signature = sign(ORG, body, b"master")
    assert signature.startswith("v1;alg=hmac-sha256;sha256=")
    assert verify(ORG, body, signature, b"master")
    assert not verify(ORG, body + b" ", signature, b"master")
    assert not verify(ORG, body, signature, b"another key")
    # Each organisation signs with its own key: one org's signature is not another's.
    assert not verify(uuid.UUID(int=2), body, signature, b"master")
    assert not verify(ORG, body, "garbage", b"master")


def test_the_key_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUDIT_EXPORT_SIGNING_KEY", " s3cret \n")
    assert signing_key() == b"s3cret"
    monkeypatch.setenv("AUDIT_EXPORT_SIGNING_KEY", "")
    with pytest.raises(SigningKeyMissing):
        signing_key()

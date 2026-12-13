"""An uploaded file reads back as it was written (libs/tabular). Fixed before, one case each: a
BOM reaching the first header, Windows-1258's tone marks stored as combining characters, a title
line above the header sending the sniffer to commas, a column named "2023" or "Số lượng" that no
engine takes unquoted. Whatever the text, encoding, delimiter and labels:

- a text saved with a byte order mark, in UTF-8, or in Windows-1258 decodes to what was written;
- rows written by a CSV writer with any of the four delimiters read back the same rows;
- column names are unique and each one is a name every engine takes unquoted."""

from __future__ import annotations

import csv
import io
import re
import unicodedata

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from libs import tabular

pytestmark = [pytest.mark.unit]

# A short file of Vietnamese as a sheet holds it: lines of words and figures. Detection reads
# bytes, not letters, and on two or three characters no code page is more likely than another
# ("ốố" in Windows-1258 is also two Chinese characters in GBK): decode_text's docstring says the
# organisation's language decides only between pages a file reads cleanly in. A file is lines.
WORDS = [
    "Mã", "Tên", "khách", "hàng", "Số", "lượng", "Đơn", "giá", "Thành", "tiền", "Hà", "Nội",
    "Đà", "Nẵng", "Hồ", "Chí", "Minh", "doanh", "thu", "quý", "năm", "tháng", "chi", "nhánh",
    "tổng", "cộng", "được", "những", "người", "Việt", "ưu", "đãi", "1.234,5", "2024", "12",
]  # fmt: skip
VIETNAMESE = st.lists(
    st.lists(st.sampled_from(WORDS), min_size=3, max_size=8).map(" ".join), min_size=3, max_size=8
).map("\n".join)


@settings(max_examples=300, deadline=None)
@given(text=VIETNAMESE, encoding=st.sampled_from(["utf-8", "utf-8-sig", "utf-16", "cp1258"]))
def test_a_text_file_decodes_to_what_was_written(text: str, encoding: str) -> None:
    written = unicodedata.normalize("NFC", text)
    content = (_windows(written) if encoding == "cp1258" else written).encode(encoding)
    decoded, _ = tabular.decode_text(content, language="vi")
    assert decoded == written


# The five tone marks, which Windows-1258 stores as combining characters after their letter; the
# other marks (â, ă, ê, ô, ơ, ư) it holds composed.
_TONES = {"\u0300", "\u0301", "\u0303", "\u0309", "\u0323"}


def _windows(text: str) -> str:
    """`text` as Word or Excel saves it in Windows-1258: each letter with its other marks
    composed, then its tone. NFD orders a dot below before a breve (ặ), so the tone is kept apart
    while the letter is composed."""
    out: list[str] = []
    letter, tones = "", ""
    for ch in unicodedata.normalize("NFD", text):
        if not unicodedata.combining(ch):
            out.append(letter + tones)
            letter, tones = ch, ""
        elif ch in _TONES:
            tones += ch
        else:
            letter = unicodedata.normalize("NFC", letter + ch)
    out.append(letter + tones)
    return "".join(out)


# A cell as a sheet exports it: words, figures, dates, empty; no delimiter-free guessing game
# inside a single column (a one-column file has no delimiter to find).
CELL = st.one_of(
    st.sampled_from(["", "0", "1.234,5", "2024-02-29", "Hà Nội", "TP. HCM", "Tổng cộng"]),
    st.text(alphabet="abcxyzĐđáạươ0123456789 ", min_size=1, max_size=8).map(str.strip),
)


@settings(max_examples=200, deadline=None)
@given(
    header=st.lists(
        st.text(alphabet="abcdefgh", min_size=1, max_size=6), min_size=2, max_size=5, unique=True
    ),
    body=st.data(),
    delimiter=st.sampled_from([",", ";", "\t", "|"]),
)
@example(header=["a", "b"], body=None, delimiter=";")
def test_rows_written_with_any_delimiter_read_back_the_same(
    header: list[str], body: st.DataObject | None, delimiter: str
) -> None:
    rows = (
        body.draw(st.lists(st.lists(CELL, min_size=len(header), max_size=len(header)), max_size=6))
        if body is not None
        else [["1", "x"], ["2", "y"]]
    )
    out = io.StringIO()
    writer = csv.writer(out, delimiter=delimiter, lineterminator="\n")
    writer.writerows([header, *rows])
    assert tabular.csv_rows(out.getvalue()) == [header, *rows]


NAME = re.compile(r"[a-z][a-z0-9_]{0,62}")
LABEL = st.one_of(
    st.sampled_from(["Số lượng", "so_luong", "2023", "Đơn giá (VNĐ)", "", "名前", "a" * 70]),
    st.text(max_size=80),
)


@settings(max_examples=300, deadline=None)
@given(labels=st.lists(LABEL, min_size=1, max_size=12))
@example(labels=["a" * 70, "a" * 70])
@example(labels=["Số lượng", "Số lượng", "so_luong_2"])
@example(labels=["x_3", "x", "x"])
def test_column_names_are_unique_and_every_engine_takes_them_unquoted(labels: list[str]) -> None:
    names = tabular.physical_names(labels)
    assert len(names) == len(labels)
    assert len(set(names)) == len(names), names
    assert all(NAME.fullmatch(n) for n in names), names

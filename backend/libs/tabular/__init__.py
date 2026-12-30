"""Reading the cells of an uploaded table as the values they write (GEN-02).

One reader for the api's first look at an upload and for the worker that writes the table, so a
value the review screen showed as a number is the number the table holds. A column is read as a
whole: whether "," or "." marks its decimals, and whether its dates put the day or the month
first, is settled by the values that cannot be read the other way ("1.234,5", "13/02/2024"), then
by what the column or the upload says, then by the Data Space's ingest profile (profile.py). Nothing is left for the database to guess: a date
goes in as ISO, so the server's DateStyle never decides which day "02/03/2024" is.
"""

from __future__ import annotations

import csv
import datetime
import decimal
import io
import re
import unicodedata
from collections.abc import Iterable, Sequence
from typing import Any, Literal

DateOrder = Literal["dmy", "mdy"]

TRUE_WORDS = frozenset({"true", "1", "yes", "y", "có", "co", "đúng"})
FALSE_WORDS = frozenset({"false", "0", "no", "n", "không", "khong", "sai"})

# Grouping a figure may carry besides "." and ",": spaces, no-break spaces (fr-FR's narrow one),
# and the Swiss apostrophe, typed (U+0027) or as CLDR writes it for de-CH (U+2019): with the ASCII
# one alone, a figure the answers write for a Swiss organisation was read back as text (13/12/2026).
_GROUP_SPACES = re.compile("[\\s\\u00a0\\u202f'\\u2019]")
_NUMBER = re.compile(r"[+-]?(?:\d+(?:[.,]\d+)*(?:[.,]\d*)?|[.,]\d+)")
_ISO_DATE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?")
_NUMERIC_DATE = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})")


# What a spreadsheet saved as text is written in besides UTF-8: Excel's "Unicode text" (UTF-16
# without a byte order mark too) and the Windows code page of the machine that saved it. Detection
# is held to these: over every codec it knows, charset-normalizer reads a short Vietnamese file as
# Urdu or Greek.
_CODE_PAGES = (
    "utf_16_le", "utf_16_be", "cp1258", "cp1252", "cp1250", "cp1251", "cp1253", "cp1254",
    "cp1257", "cp874", "cp932", "cp936", "cp949", "cp950",
)  # fmt: skip
# Among the code pages a file reads cleanly in, the one its organisation's language writes in.
_LANGUAGE_CODE_PAGE = {"vi": "cp1258", "th": "cp874", "ja": "cp932", "zh": "cp936", "ko": "cp949"}
_VIETNAMESE = frozenset(
    unicodedata.normalize("NFC", letter + tone)
    for vowel in "aăâeêioôơuưy"
    for letter in (vowel, vowel.upper())
    for tone in ("", "\u0300", "\u0301", "\u0303", "\u0309", "\u0323")
) | set("đĐ₫…•\u201c\u201d\u2018\u2019\u2013\u2014\u00a0")
_BOMS = (
    (b"\xef\xbb\xbf", "utf-8-sig"),
    (b"\xff\xfe\x00\x00", "utf-32"),
    (b"\x00\x00\xfe\xff", "utf-32"),
    (b"\xff\xfe", "utf-16"),
    (b"\xfe\xff", "utf-16"),
)


def decode_text(
    content: bytes, encoding: str | None = None, language: str = "vi"
) -> tuple[str, str]:
    """The text of an uploaded text file and the encoding it was read in; ValueError when it is
    not text in any of them. A stated `encoding` (the upload's, once found or chosen) is used as
    is. Otherwise: a byte order mark, then UTF-8, then the likeliest code page (charset-normalizer),
    the organisation's `language` deciding between those a short file reads cleanly in.

    UTF-8 is named utf-8-sig, as uploads always were, so a byte order mark never reaches a header.
    """
    if encoding is None:
        encoding = next((name for mark, name in _BOMS if content.startswith(mark)), None)
    if encoding is None:
        try:
            return content.decode("utf-8"), "utf-8-sig"
        except UnicodeDecodeError:
            encoding = _likely_code_page(content, language)
    try:
        text = content.decode(encoding)
    except (LookupError, UnicodeDecodeError) as exc:
        raise ValueError(f"The file is not readable as {encoding}.") from exc
    # Windows-1258 stores the tone marks as combining characters; read back composed, "Mã" is
    # the "Mã" a person types and searches for.
    return unicodedata.normalize("NFC", text) if encoding == "cp1258" else text, encoding


def _reads_as_vietnamese(content: bytes) -> bool:
    try:
        text = unicodedata.normalize("NFC", content.decode("cp1258"))
    except UnicodeDecodeError:
        return False
    return "\0" not in text and all(ch.isascii() or ch in _VIETNAMESE for ch in text)


def _likely_code_page(content: bytes, language: str) -> str:
    from charset_normalizer import from_bytes

    # Asked first: charset-normalizer takes a short file's many combining tone marks for noise,
    # and drops cp1258 from what it finds.
    if language == "vi" and _reads_as_vietnamese(content):
        return "cp1258"
    found: list[str] = [
        match.encoding for match in from_bytes(content, cp_isolation=list(_CODE_PAGES))
    ]
    if not found:
        raise ValueError("The file is not text in a known encoding.")
    preferred = _LANGUAGE_CODE_PAGE.get(language)
    return preferred if preferred is not None and preferred in found else found[0]


def csv_rows(
    text: str, header_row: int | None = None, *, from_header: bool = True
) -> list[list[str]]:
    """The rows of a CSV text, from its header row on (1-based) unless `from_header` is False.
    The delimiter is sniffed from the header row on: a title line above it ("Báo cáo doanh thu
    quý 1") has none to find, and the sniffer would fall back to commas."""
    lines = text.splitlines(keepends=True)
    body = "".join(lines[max((header_row or 1) - 1, 0) :])
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(
            body[:8192], delimiters=",;\t|"
        )
    except csv.Error:
        dialect = csv.excel
    return [list(row) for row in csv.reader(io.StringIO(body if from_header else text), dialect)]


def xls_row(worksheet: Any, index: int, datemode: int) -> list[Any]:
    """A legacy .xls row with its date cells as dates: xlrd hands them over as serial numbers,
    which would be typed and stored as figures (45123.0)."""
    import xlrd

    return [
        xlrd.xldate_as_datetime(cell.value, datemode)
        if cell.ctype == xlrd.XL_CELL_DATE
        else cell.value
        for cell in worksheet.row(index)
    ]


def physical_name(label: Any, fallback: str) -> str:
    """A column name every engine takes unquoted, [a-z][a-z0-9_]{0,62}: accents folded ("Số
    lượng" → so_luong, "đ" → d), a leading digit prefixed ("2023" → c_2023). A label with no Latin
    letter or digit left (CJK, Arabic) takes `fallback`; the label itself is kept as the column's
    display name, so nothing the reader wrote is lost (GEN-13)."""
    text = str(label or "").replace("đ", "d").replace("Đ", "D")
    folded = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    name = re.sub(r"[^a-z0-9]+", "_", folded.lower()).strip("_")
    if not name:
        return fallback
    if name[0].isdigit():
        name = f"c_{name}"
    return name[:63].rstrip("_")


def physical_names(labels: Sequence[Any]) -> list[str]:
    """`physical_name` for each label, made unique by the column's position (column_3, so_luong_4)."""
    names: list[str] = []
    for index, label in enumerate(labels):
        name = physical_name(label, f"column_{index + 1}")
        # The suffix goes on a name cut to leave it room, and another is added while the name is
        # still taken: cut after the suffix, two 70-letter labels were one 63-letter name, and a
        # label written "x_3" took the name the third "x" was given (13/12/2026).
        tries = 0
        while name in names:
            suffix = f"_{index + 1}" + (f"_{tries}" if tries else "")
            name = f"{physical_name(label, f'column_{index + 1}')[: 63 - len(suffix)]}{suffix}"
            tries += 1
        names.append(name)
    return names


def _compact(text: str) -> tuple[str, bool]:
    """The figure without grouping spaces, and whether it was written negative in parentheses."""
    s = _GROUP_SPACES.sub("", str(text).strip())
    negative = s.startswith("(") and s.endswith(")")
    return (s[1:-1] if negative else s), negative


def _settles(figure: str) -> str | None:
    """The decimal mark one figure can only have been written with, None when either fits."""
    unsigned = figure.lstrip("+-")
    if "." in unsigned and "," in unsigned:
        return unsigned[max(unsigned.rfind("."), unsigned.rfind(","))]
    for mark in (".", ","):
        if unsigned.count(mark) > 1:
            return "," if mark == "." else "."  # a repeated mark groups thousands
        if unsigned.count(mark) == 1:
            whole, fraction = unsigned.split(mark)
            # A group is exactly three digits after one to three, the first not zero.
            if len(fraction) != 3 or not whole or len(whole) > 3 or whole.startswith("0"):
                return mark
    return None


def decimal_mark(values: Iterable[Any]) -> str | None:
    """The decimal mark a column's text figures settle, None when none of them does."""
    for value in values:
        if value in (None, "") or isinstance(value, int | float | decimal.Decimal):
            continue
        figure, _ = _compact(str(value).rstrip("%").strip())
        if _NUMBER.fullmatch(figure) and (mark := _settles(figure)):
            return mark
    return None


def to_number(value: Any, mark: str) -> decimal.Decimal:
    """The figure `value` writes, with `mark` as its decimal mark. Raises ValueError."""
    if isinstance(value, bool):
        raise ValueError(f"not a number: {value!r}")
    if isinstance(value, int | decimal.Decimal):
        return decimal.Decimal(value)
    if isinstance(value, float):
        return decimal.Decimal(repr(value))
    figure, negative = _compact(str(value))
    if not _NUMBER.fullmatch(figure):
        raise ValueError(f"not a number: {value!r}")
    group = "," if mark == "." else "."
    plain = figure.replace(group, "").replace(mark, ".")
    try:
        number = decimal.Decimal(plain)
    except decimal.InvalidOperation as exc:
        raise ValueError(f"not a number: {value!r}") from exc
    return -number if negative else number


def to_percent(value: Any, mark: str) -> decimal.Decimal:
    """A percent as written ("12,5%" → 12.5): the column keeps the figure its readers saw."""
    text = value if not isinstance(value, str) else value.strip().rstrip("%").strip()
    return to_number(text, mark)


def date_order(values: Iterable[Any]) -> DateOrder | None:
    """Day or month first, from the first numeric date in the column that only fits one."""
    for value in values:
        if not isinstance(value, str):
            continue
        found = _NUMERIC_DATE.fullmatch(value.strip())
        if found is None:
            continue
        first, second = int(found.group(1)), int(found.group(2))
        if first > 12 >= second:
            return "dmy"
        if second > 12 >= first:
            return "mdy"
    return None


def to_date(value: Any, order: DateOrder) -> datetime.date:
    """The date `value` writes: a date or datetime, ISO, or numeric in `order`. Raises ValueError."""
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    text = str(value).strip()
    if found := _ISO_DATE.fullmatch(text):
        year, month, day = (int(found.group(i)) for i in (1, 2, 3))
    elif found := _NUMERIC_DATE.fullmatch(text):
        first, second, year = (int(found.group(i)) for i in (1, 2, 3))
        day, month = (first, second) if order == "dmy" else (second, first)
    else:
        raise ValueError(f"not a date: {value!r}")
    return datetime.date(year, month, day)


def to_boolean(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    word = str(value).strip().lower()
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    raise ValueError(f"not a boolean: {value!r}")

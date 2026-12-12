"""The layout of a sheet a person made for reading, turned into a table (DA-06).

The survey's semi-structured tables (arXiv 2509.23988 §3.2): a report sheet has a title above the
table, a header on two rows under merged cells ("Doanh thu" over T1, T2, T3), a label written once
for its group ("Miền Bắc" on the first of its rows), subtotal and total rows, and periods across
the columns. Read with row 1 as the header, it loads as nonsense. Auto-Tables answers with a
program of fixed operators; TabFormer has a model write the rows again, which is a model copying
figures (invariant 6) and is not done here. Everything is found from the cells, no model:

- title rows: the rows above the first one with at least two cells and two fifths of the width;
- the header: that row, and the next one or two while the row above has a gap (a merged cell) the
  row fills and they hold no figure other than a year; a column is named by its cells top down,
  a parent cell carried right over the gap it heads ("Doanh thu - T1");
- totals: a row whose every figure is the sum of the rows above it since the last total (a
  subtotal), or of the subtotals before it, or of every row before it (a grand total); checked by
  addition, never by its label;
- fill down: a label column left of the figures whose cell is empty on a row with figures, under
  a cell that is not;
- periods: three or more figure columns whose names end in a period (T1, Tháng 2, Q3, Quý 4, 2023,
  2024-05, 05/2024, Jan); grouped by what heads them, they become a "Kỳ" column and one value
  column per group.

`detect` reads a sheet's rows as values (openpyxl's values_only, CSV text) and says what it
found; `apply` turns the rows into (columns, rows) with the operations chosen, the same way for
the review screen's first read, its preview and the worker's load.
"""

from __future__ import annotations

import decimal
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from libs import tabular

# A year written as a header ("2023") is a name, not a figure.
_YEARS = range(1900, 2101)
_PERIOD = re.compile(
    r"^(?:t|th|tháng|thang|m|month)\s*\.?\s*(?:0?[1-9]|1[0-2])(?:\s*[/.-]\s*\d{2,4})?$"
    r"|^(?:q|quý|quy|quarter)\s*\.?\s*(?:[1-4]|i{1,3}|iv)(?:\s*[/.-]\s*\d{2,4})?$"
    r"|^(?:19|20)\d{2}$"
    r"|^(?:19|20)\d{2}\s*[-/.]\s*(?:0?[1-9]|1[0-2]|q[1-4])$"
    r"|^(?:0?[1-9]|1[0-2])\s*[/.-]\s*(?:19|20)\d{2}$"
    r"|^(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:\s*\d{2,4})?$",
    re.IGNORECASE,
)
MAX_HEADER_ROWS = 3
MIN_PERIODS = 3
# A sum equal to the cent on millions, and to 1e-6 of a small figure.
_REL = 1e-6
SEPARATOR = " - "
PERIOD_COLUMN = "Kỳ"
VALUE_COLUMN = "Giá trị"


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _empty(value: Any) -> bool:
    return _text(value) == ""


def number(value: Any, mark: str | None = None) -> float | None:
    """A cell's figure: a number cell, or text that reads as one ("1.234,5", "12%" is not), with
    the column's decimal `mark` when it is known (a lone "3.001" says neither)."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float | decimal.Decimal):
        figure = float(value)
        return figure if math.isfinite(figure) else None
    text = _text(value)
    if not text or not re.fullmatch(r"[+-]?[\d.,\s\u00a0]+", text) or not re.search(r"\d", text):
        return None
    try:
        return float(tabular.to_number(text, mark or tabular.decimal_mark([text]) or "."))
    except (ValueError, decimal.InvalidOperation, ArithmeticError):
        return None


Numbers = list[list[float | None]]


def _numbers(rows: list[list[Any]], start: int, width: int) -> Numbers:
    """Every cell's figure, each column's text read with the decimal mark its cells below the
    header settle on (libs/tabular.decimal_mark), as the load reads them."""
    marks = [
        tabular.decimal_mark(r[c] for r in rows[start:] if isinstance(r[c], str))
        for c in range(width)
    ]
    return [[number(r[c], marks[c]) for c in range(width)] for r in rows]


def _year(value: Any) -> bool:
    figure = number(value)
    return figure is not None and figure.is_integer() and int(figure) in _YEARS


@dataclass
class Layout:
    """What a sheet's cells say of its layout; indices are 0-based rows and columns."""

    width: int
    header_start: int = 0
    header_rows: int = 1
    columns: list[str] = field(default_factory=list)
    figures: list[int] = field(default_factory=list)  # columns holding figures
    totals: list[int] = field(default_factory=list)  # rows
    fill_down: list[int] = field(default_factory=list)  # columns
    # Period columns grouped by what heads them: {parent name or "": [column, …]}.
    periods: dict[str, list[int]] = field(default_factory=dict)
    period_labels: dict[int, str] = field(default_factory=dict)
    # Figure columns that are the sum of a period group on every row ("Cả năm"): left out when
    # the periods become rows, or they would repeat on every period.
    sum_columns: list[int] = field(default_factory=list)
    # DA-14: the 0-based row of the sheet the table starts at, when the sheet holds several.
    offset: int = 0
    tables: list[dict[str, Any]] = field(default_factory=list)
    table: int | None = None

    @property
    def data_start(self) -> int:
        return self.header_start + self.header_rows

    @property
    def plain(self) -> bool:
        """Row 1 is the header and there is nothing to do: read as before."""
        return (
            len(self.tables) <= 1
            and self.header_start == 0
            and self.header_rows == 1
            and not self.totals
            and not self.fill_down
            and not self.periods
        )

    def describe(self) -> dict[str, Any]:
        """What the review screen shows, and what `apply` needs back (header geometry)."""
        return {
            "header_start": self.header_start,
            "header_rows": self.header_rows,
            # 1-based, as the screen counts rows.
            "title_rows": self.header_start,
            # The sheet's row the table's first line is on (1-based), its title rows' first.
            "first_row": self.offset + 1,
            "header_columns": list(self.columns),
            "joined_header": self.header_rows > 1,
            "totals": [r + 1 + self.offset for r in self.totals],
            "fill_down": [self.columns[c] for c in self.fill_down],
            "periods": {
                parent: [self.period_labels[c] for c in cols]
                for parent, cols in self.periods.items()
            },
            "sum_columns": [self.columns[c] for c in self.sum_columns],
            **({"tables": self.tables, "table": self.table} if len(self.tables) > 1 else {}),
        }


def _width(rows: Sequence[Sequence[Any]]) -> int:
    width = 0
    for row in rows[:200]:
        for i in range(len(row) - 1, -1, -1):
            if not _empty(row[i]):
                width = max(width, i + 1)
                break
    return width


def _cells(row: Sequence[Any], width: int) -> list[Any]:
    return [row[i] if i < len(row) else None for i in range(width)]


def _filled(row: Sequence[Any]) -> int:
    return sum(1 for v in row if not _empty(v))


def _header(rows: list[list[Any]], width: int) -> tuple[int, int]:
    """(first header row, how many) from the top of the sheet."""
    start = next(
        (i for i, row in enumerate(rows[:50]) if _filled(row) >= max(2, math.ceil(0.4 * width))),
        0,
    )
    count = 1
    while count < MAX_HEADER_ROWS and start + count < len(rows):
        above, row = rows[start + count - 1], rows[start + count]
        if any(number(v) is not None and not _year(v) for v in row):
            break
        # A row under a merged parent fills a gap the parent leaves.
        if not any(_empty(above[c]) and not _empty(row[c]) for c in range(width)):
            break
        count += 1
    return start, count


def _names(rows: list[list[Any]], start: int, count: int, width: int) -> list[str]:
    parts: list[list[str]] = [[] for _ in range(width)]
    for k in range(count):
        row = rows[start + k]
        carried = ""
        for c in range(width):
            text = _text(row[c])
            if k < count - 1:
                # A parent cell heads the gap to its right (a merged range read as one cell).
                if text:
                    carried = text
                elif carried and any(not _empty(rows[start + j][c]) for j in range(k + 1, count)):
                    text = carried
                else:
                    carried = ""
            if text and (not parts[c] or parts[c][-1] != text):
                parts[c].append(text)
    names: list[str] = []
    for c in range(width):
        name = SEPARATOR.join(parts[c]) or f"Cột {c + 1}"
        base, n = name, 2
        while name in names:
            name, n = f"{base} ({n})", n + 1
        names.append(name)
    return names


def _data(rows: list[list[Any]], start: int) -> list[int]:
    """The rows of the table body: not empty, and not a note under it (one cell after the last
    row with figures)."""
    body = [i for i in range(start, len(rows)) if _filled(rows[i])]
    while body and _filled(rows[body[-1]]) <= 1 and all(number(v) is None for v in rows[body[-1]]):
        body.pop()
    return body


def _figures(
    rows: list[list[Any]], nums: Numbers, body: list[int], width: int, skip: int
) -> list[int]:
    out = []
    for c in range(skip, width):
        cells = [i for i in body if not _empty(rows[i][c])]
        if cells and sum(nums[i][c] is not None for i in cells) >= 0.6 * len(cells):
            out.append(c)
    return out


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.005, _REL * max(abs(a), abs(b)))


def _totals(nums: Numbers, body: list[int], figures: list[int]) -> list[int]:
    """The rows that are sums of the rows above them, by addition (module docstring)."""
    if not figures:
        return []
    need = 2 if len(figures) > 1 else 3
    totals: list[int] = []
    block: list[int] = []
    details: list[int] = []
    subtotals: list[int] = []

    def sums(of: list[int], c: int) -> float:
        return sum(nums[i][c] or 0.0 for i in of)

    for i in body:
        values = {c: nums[i][c] for c in figures}
        present = [c for c, v in values.items() if v is not None]
        matched = None
        if present:
            for of in (block, subtotals, details):
                if (
                    len(of) >= need
                    and all(_same(values[c] or 0.0, sums(of, c)) for c in present)
                    and any(sums(of, c) for c in present)
                ):
                    matched = of
                    break
        if matched is not None:
            totals.append(i)
            if matched is block:
                subtotals.append(i)
            block = []
            continue
        block.append(i)
        details.append(i)
    return totals


def totals(nums: Numbers, body: list[int], figures: list[int]) -> list[int]:
    """The rows of `body` that are sums of the rows above them, by addition: a sheet's, or a table
    read from a document (DA-12), whose total rows a sum over its cells must leave out."""
    return _totals(nums, body, figures)


def _fill_down(
    rows: list[list[Any]], nums: Numbers, body: list[int], figures: list[int], totals: list[int]
) -> list[int]:
    if not figures:
        return []
    out = []
    for c in range(min(figures)):
        seen = False
        gap = False
        for i in body:
            if i in totals:
                continue
            if not _empty(rows[i][c]):
                seen = True
            elif seen and any(nums[i][f] is not None for f in figures):
                gap = True
                break
        if gap:
            out.append(c)
    return out


def _periods(
    rows: list[list[Any]], start: int, count: int, names: list[str], figures: list[int]
) -> tuple[dict[str, list[int]], dict[int, str]]:
    leaf: dict[int, str] = {}
    for c in figures:
        label = names[c].split(SEPARATOR)[-1].strip()
        if _PERIOD.match(label):
            leaf[c] = label
    groups: dict[str, list[int]] = {}
    for c in leaf:
        parent = SEPARATOR.join(names[c].split(SEPARATOR)[:-1])
        groups.setdefault(parent, []).append(c)
    groups = {p: cols for p, cols in groups.items() if len(cols) >= MIN_PERIODS}
    # Every group the same periods, so each output row has one value per group.
    labels = {tuple(leaf[c] for c in cols) for cols in groups.values()}
    if len(labels) != 1:
        return {}, {}
    return groups, {c: leaf[c] for cols in groups.values() for c in cols}


def blocks(raw: Sequence[Sequence[Any]]) -> list[tuple[int, int]]:
    """The tables of a sheet as row ranges [start, end) (DA-14; the survey's table identification
    before a query, CoS): runs of rows split by empty rows. A run whose rows hold at most one cell
    each is a title, kept with the table under it; a run that starts with a figure is the rest of
    the table above it (an empty row inside a table), not a table of its own. One range when the
    sheet holds one table."""
    width = _width(raw)
    rows = [_cells(r, width) for r in raw]
    runs: list[list[int]] = []
    for i, row in enumerate(rows):
        if _filled(row):
            if runs and runs[-1][-1] == i - 1:
                runs[-1].append(i)
            else:
                runs.append([i])
    out: list[tuple[int, int]] = []
    pending: int | None = None  # the first row of title runs waiting for their table
    for run in runs:
        titles = all(_filled(rows[i]) <= 1 for i in run)
        if titles:
            pending = run[0] if pending is None else pending
            continue
        first = rows[run[0]]
        starts_with_figure = any(number(v) is not None and not _year(v) for v in first)
        if out and pending is None and starts_with_figure:
            out[-1] = (out[-1][0], run[-1] + 1)
            continue
        out.append((pending if pending is not None else run[0], run[-1] + 1))
        pending = None
    if not out:
        return [(0, len(rows))]
    if pending is not None:
        # A note under the last table belongs to it.
        out[-1] = (out[-1][0], len(rows))
    return out


def _title(rows: Sequence[Sequence[Any]], start: int, end: int) -> str:
    """What a table is called: its first title row, else its first header cells."""
    for row in rows[start:end]:
        cells = [_text(v) for v in row if not _empty(v)]
        if len(cells) == 1:
            return cells[0][:80]
        if cells:
            return ", ".join(cells[:3])[:80]
    return ""


def detect(raw: Sequence[Sequence[Any]]) -> Layout:
    width = _width(raw)
    rows = [_cells(r, width) for r in raw]
    layout = Layout(width=width)
    if width == 0 or not rows:
        return layout
    start, count = _header(rows, width)
    names = _names(rows, start, count, width)
    body = _data(rows, start + count)
    nums = _numbers(rows, start + count, width)
    first_figure = 1 if width > 1 else 0
    figures = _figures(rows, nums, body, width, first_figure)
    totals = _totals(nums, body, figures)
    layout.header_start, layout.header_rows, layout.columns = start, count, names
    layout.figures, layout.totals = figures, totals
    layout.fill_down = _fill_down(rows, nums, body, figures, totals)
    periods, labels = _periods(rows, start, count, names, figures)
    if periods:
        others = [c for c in figures if c not in labels]
        details = [i for i in body if i not in totals]
        sums = [c for c in others if _sums_a_group(nums, details, c, periods)]
        if len(sums) == len(others):
            # Every other figure is a sum of the periods: the rows can be turned.
            layout.periods, layout.period_labels, layout.sum_columns = periods, labels, sums
    return layout


def _sums_a_group(nums: Numbers, details: list[int], c: int, groups: dict[str, list[int]]) -> bool:
    for cols in groups.values():
        checked = 0
        for i in details:
            value = nums[i][c]
            if value is None:
                continue
            if not _same(value, sum(nums[i][p] or 0.0 for p in cols)):
                break
            checked += 1
        else:
            if checked:
                return True
    return False


def apply(
    raw: Sequence[Sequence[Any]],
    *,
    drop_totals: bool = True,
    fill_down: bool = True,
    unpivot: bool = True,
    table: int | None = None,
) -> tuple[list[str], list[list[Any]], Layout]:
    """The sheet as (columns, rows) with the operations chosen; the layout found with them. The
    detection is run again on the rows given, so a total past the first read's rows is found too.
    A sheet of several tables reads the one `table` names, the largest when it names none."""
    found = blocks(raw)
    chosen = 0
    if len(found) > 1:
        chosen = (
            table
            if table is not None and 0 <= table < len(found)
            else max(range(len(found)), key=lambda k: found[k][1] - found[k][0])
        )
    start, end = found[chosen]
    whole = raw
    raw = list(raw[start:end])
    layout = detect(raw)
    layout.offset = start
    if len(found) > 1:
        layout.table = chosen
        layout.tables = [
            {"index": k, "first_row": a + 1, "last_row": b, "title": _title(whole, a, b)}
            for k, (a, b) in enumerate(found)
        ]
    width = layout.width
    rows = [_cells(r, width) for r in raw]
    body = _data(rows, layout.data_start)
    totals = set(layout.totals)
    out: list[list[Any]] = []
    carried: dict[int, Any] = {}
    for i in body:
        if i in totals:
            if drop_totals:
                continue
        else:
            for c in layout.fill_down if fill_down else ():
                if _empty(rows[i][c]) and c in carried:
                    rows[i][c] = carried[c]
                elif not _empty(rows[i][c]):
                    carried[c] = rows[i][c]
        out.append(list(rows[i]))
    columns = list(layout.columns)
    if not (unpivot and layout.periods):
        return columns, out, layout
    groups = layout.periods
    in_groups = {c for cols in groups.values() for c in cols} | set(layout.sum_columns)
    keep = [c for c in range(width) if c not in in_groups]
    parents = list(groups)
    value_names = [p or VALUE_COLUMN for p in parents]
    long_columns = [columns[c] for c in keep] + [PERIOD_COLUMN] + value_names
    long_rows: list[list[Any]] = []
    for row in out:
        for k in range(len(groups[parents[0]])):
            label = layout.period_labels[groups[parents[0]][k]]
            long_rows.append(
                [row[c] for c in keep] + [label] + [row[groups[p][k]] for p in parents]
            )
    return long_columns, long_rows, layout

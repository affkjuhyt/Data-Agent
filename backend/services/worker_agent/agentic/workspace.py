"""The turn's blackboard: every dataset a tool produced, with where it came from and how far it
can be trusted. Blocks name datasets; the server reads figures from here, never from the model."""

from __future__ import annotations

import datetime
import decimal
import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

Trust = Literal["verified", "certified", "exploratory", "derived", "document"]

# The weakest first: a dataset derived from several inputs is as trusted as its weakest one.
TRUST_ORDER: tuple[Trust, ...] = ("exploratory", "derived", "document", "certified", "verified")

TRUST_LABEL = {
    # A query a steward approved, run by run_verified_query (sqlgen/verified.py).
    "verified": "Đã kiểm (truy vấn đã duyệt)",
    "certified": "Theo chỉ số chuẩn",
    "exploratory": "SQL thăm dò, chưa qua chỉ số chuẩn",
    "derived": "Tính thêm từ dữ liệu đã truy vấn",
    "document": "Theo tài liệu",
}
# AL-16: what a forecast's block says instead of the exploratory sentence; the same code.
FORECAST_LABEL = "Dự báo thử nghiệm, chưa phải số liệu thực"

# What the model is shown of a dataset: enough rows to reason about its shape, not to read it all.
PREVIEW_ROWS = 12
# The last rows a longer dataset shows after its first PREVIEW_ROWS (DA-04).
TAIL_ROWS = 3
# What a table block carries at most; the rest is in the query run.
MAX_BLOCK_ROWS = 200


def plain(value: Any) -> Any:
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, datetime.datetime | datetime.date | datetime.time):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def number(value: Any) -> float | None:
    """A cell as a number when it is one (amounts arrive as decimal strings, A1.1)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


# A column whose values do not add up over its rows, by its name: the model's own SQL and pandas
# results carry no declared additivity.
_NOT_SUMMED = re.compile(
    r"%|phần trăm|percent|pct|tỷ lệ|tỉ lệ|ratio|biên|trung bình|bình quân|average|\bavg\b"
    r"|tăng trưởng|growth|luỹ kế|lũy kế|cumulative|^năm$|\byear\b",
    re.IGNORECASE,
)
# A computed column that is not in its inputs' unit: a growth rate of USD is not USD.
_PERCENT_COLUMN = re.compile(r"%|phần trăm|percent|pct", re.IGNORECASE)
_UNITLESS_COLUMN = re.compile(
    r"tỷ lệ|tỉ lệ|tỷ trọng|tỉ trọng|ratio|share|(?:tăng trưởng|growth)(?!.*(?:tuyệt đối|absolute))",
    re.IGNORECASE,
)


@dataclass
class Dataset:
    id: str
    title: str
    columns: list[str]
    rows: list[list[Any]]
    trust: Trust
    # Where the rows came from: query runs, metric versions, the step and tool that made it.
    query_run_ids: list[str] = field(default_factory=list)
    metric_version_ids: list[str] = field(default_factory=list)
    step_id: str = ""
    tool: str = ""
    unit: str | None = None
    truncated: bool = False
    # For derived datasets: the code that made it, shown on the answer as a code block.
    code: str | None = None
    # For a certified metric's dataset: the reading it was queried with (metric code, group_by,
    # filters), so the turn can check the question names that metric (turn/grounding._unnamed_quantity).
    reading: dict[str, Any] | None = None
    # For SQL the model wrote (explore_sql): how many of its ways of writing gave this result, out
    # of how many, and whether that agreement is clear enough to use without checking (sqlgen vote).
    consensus: tuple[int, int] | None = None
    # The SQL the model wrote (explore_sql): never shown, read only to check that a member the
    # question names was filtered on (turn/grounding._dropped_members).
    sql: str | None = None
    # The catalogue tables a governed figure was read from (the compiled metric's datasets), for
    # the quality, freshness and structure signals (signals.py).
    sources: list[str] = field(default_factory=list)
    agreement_clear: bool = True
    # AL-06: the statistical tests the analysis code ran (pearsonr, ttest_ind…): its rows are an
    # inference, never a fact, and are shown only as an `inference` block.
    inference: list[str] = field(default_factory=list)
    # For a number read from a document's table cell (search_documents): its row and column
    # labels, the table's caption, the document and its citation. Kept apart from `reading`,
    # which is a metric's, for the reconciliation with the data (documents/reconcile.py).
    cell: dict[str, Any] | None = None
    # DI-17: a count over a collection's extracted rows says what it stands on (documents in
    # force, counted, waiting for review, not read); the answer's caveats always carry it.
    coverage: str | None = None
    # The unit of a column that is not in the dataset's own ("Tỷ trọng" of a revenue is "%").
    units: dict[str, str | None] = field(default_factory=dict)
    # False for a result computed from a metric that does not add up: its rows do not either.
    summable: bool = True

    def unit_of(self, column: str) -> str | None:
        """The unit a column's figures are shown in. A computed rate took its inputs' unit: a
        growth of 178,64% was shown as "178,64 USD" (DS-AW eval, 03/12/2026)."""
        if column in self.units:
            return self.units[column]
        if self.trust == "derived" and self.unit != "%":
            if _PERCENT_COLUMN.search(column):
                return "%"
            if _UNITLESS_COLUMN.search(column):
                return None
        return self.unit

    def adds_up(self, column: str) -> bool:
        """Whether the sum of a column over the rows means anything: not for a ratio, an average, a
        distinct count or a running total, nor for a balance read at several dates."""
        reading = self.reading or {}
        if not self.summable or reading.get("additivity") == "none" or _NOT_SUMMED.search(column):
            return False
        semantics = reading.get("period_semantics")
        if semantics == "average_over_period":
            return False
        balance = semantics == "end_of_period" or reading.get("additivity") == "semi"
        return not (balance and reading.get("time_cuts"))

    def records(self, limit: int | None = None) -> list[dict[str, Any]]:
        rows = self.rows if limit is None else self.rows[:limit]
        return [{c: plain(v) for c, v in zip(self.columns, row, strict=False)} for row in rows]

    def preview(self) -> str:
        """The dataset as the model sees it: shape, columns, a few rows, simple stats."""
        head: dict[str, Any] = {
            "dataset": self.id,
            "title": self.title,
            "trust": self.trust,
            "unit": self.unit,
            "row_count": len(self.rows),
            "truncated": self.truncated,
            "columns": self.columns,
            "rows": self.records(PREVIEW_ROWS),
        }
        longer = len(self.rows) > PREVIEW_ROWS
        # DA-04 (the survey's table compression, SheetCompressor): past the first rows the model
        # saw only min/max, not whose; a ranking of 80 products named its top in the head and
        # never its last. A longer dataset also says which member holds each extreme, how many
        # distinct values each text column has, and its last rows.
        label_at = next(
            (
                i
                for i in range(len(self.columns))
                if any(r[i] is not None for r in self.rows)
                and all(number(r[i]) is None for r in self.rows if r[i] is not None)
            ),
            None,
        )
        stats: dict[str, Any] = {}
        distinct: dict[str, int] = {}
        for i, col in enumerate(self.columns):
            nums = [n for n in (number(r[i]) for r in self.rows if i < len(r)) if n is not None]
            if nums and len(nums) == len(self.rows) and len(self.rows) > 1:
                stats[col] = {"min": min(nums), "max": max(nums)}
                if self.adds_up(col):
                    stats[col]["sum"] = round(sum(nums), 4)
                if longer and label_at is not None:
                    stats[col]["min_at"] = plain(self.rows[nums.index(min(nums))][label_at])
                    stats[col]["max_at"] = plain(self.rows[nums.index(max(nums))][label_at])
            elif longer and not nums:
                distinct[col] = len({str(plain(r[i])) for r in self.rows if r[i] is not None})
        if stats:
            head["stats"] = stats
        if distinct:
            head["distinct"] = distinct
        if longer:
            head["last_rows"] = self.records()[max(PREVIEW_ROWS, len(self.rows) - TAIL_ROWS) :]
        text = json.dumps(head, ensure_ascii=False, default=str)
        return text if len(text) <= 4000 else text[:4000] + "…"


_YEAR_END = re.compile(r"^(.*) ((?:19|20)\d{2})$")


def compared(ds: Dataset) -> tuple[int, int, list[int]] | None:
    """The column of the period asked, of the period compared, and the naming columns of a
    comparison: as query_metric recorded it ("Lãi gộp 2011-07" / "Lãi gộp 2011-03"), by its name
    ("Doanh thu (kỳ so sánh)"), or two years side by side in a computed table."""
    cols = ds.columns
    pair: list[str] = (ds.reading or {}).get("compared") or []
    if len(pair) == 2 and pair[0] != pair[1] and all(c in cols for c in pair):
        now, base = cols.index(pair[0]), cols.index(pair[1])
        return now, base, [j for j in range(len(cols)) if j not in (now, base)]
    for i, name in enumerate(cols):
        if name.endswith(" (kỳ so sánh)") and name[: -len(" (kỳ so sánh)")] in cols:
            now = cols.index(name[: -len(" (kỳ so sánh)")])
            return now, i, [j for j in range(len(cols)) if j not in (now, i)]
    years = [
        (m.group(1), int(m.group(2)), j) for j, c in enumerate(cols) if (m := _YEAR_END.match(c))
    ]
    if len(years) == 2 and years[0][0] == years[1][0]:
        (_, _, a), (_, _, b) = sorted(years, key=lambda y: -y[1])
        return a, b, [j for j in range(len(cols)) if j not in (a, b)]
    return None


@dataclass
class Workspace:
    datasets: dict[str, Dataset] = field(default_factory=dict)
    citations: list[dict[str, Any]] = field(default_factory=list)
    # Version ids of named business conditions applied this turn (DF-28), for the answer's receipt.
    business_condition_version_ids: set[uuid.UUID] = field(default_factory=set)
    _seq: int = 0

    def add(self, **kwargs: Any) -> Dataset:
        self._seq += 1
        ds = Dataset(id=f"d{self._seq}", **kwargs)
        self.datasets[ds.id] = ds
        return ds

    def get(self, dataset_id: str) -> Dataset | None:
        return self.datasets.get(dataset_id)

    def summary(self) -> str:
        if not self.datasets:
            return "(chưa có dataset nào)"
        return "\n".join(ds.preview() for ds in self.datasets.values())

    def weakest(self, ids: list[str]) -> Trust:
        trusts = [self.datasets[i].trust for i in ids if i in self.datasets]
        if not trusts:
            return "derived"
        return min(trusts, key=TRUST_ORDER.index)

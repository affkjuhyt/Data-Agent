"""The answer as the agent composes it: a list of typed blocks in the order it chose.

The reporter model writes block *drafts* (`BlockDraft`, one flat shape so constrained decoding
stays simple). The server turns each into the block the client draws (`materialize`): a chart or
table gets its data from the named dataset, a KPI its value from a dataset cell. The model
chooses what to show and how; it never writes a figure into a chart, a table or a KPI.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from libs.language import norm
from services.worker_agent.agentic.workspace import (
    FORECAST_LABEL,
    MAX_BLOCK_ROWS,
    TRUST_LABEL,
    Dataset,
    Workspace,
    number,
    plain,
)
from services.worker_agent.answer import chart_check

BlockType = Literal[
    "markdown",
    "kpi",
    "chart",
    "table",
    "insights",
    "callout",
    "code",
    "follow_ups",
    "inference",
    "hypothesis",
    "recommendation",
]
# AL-08: at most this many hypotheses in one answer.
MAX_HYPOTHESES = 3
ChartType = Literal["bar", "line", "area", "pie", "scatter", "composed"]
# Chart types the client draws; anything else falls back to bar.
CHART_TYPES = {"bar", "line", "area", "pie", "scatter", "composed", "radar", "radialBar"}
MAX_CHART_POINTS = 120
# A KPI label that says it is a total (normalised words, both languages).
_TOTAL = re.compile(r"\b(t[oổ]ng|total|overall)\b", re.IGNORECASE)
_DIGIT = re.compile(r"\d")


@dataclass(frozen=True)
class ChartRole:
    """What a chart type needs of its columns (the idea of a chart registry with
    role contracts, independently written): the kind of x, how many measures, how many rows, and whether measures must be >= 0."""

    x: Literal["time", "category", "number", "any"]
    measures: tuple[int, int]
    rows: tuple[int, int]
    non_negative: bool = False


CHART_ROLES: dict[str, ChartRole] = {
    "line": ChartRole("time", (1, 4), (2, MAX_CHART_POINTS)),
    "area": ChartRole("time", (1, 3), (2, MAX_CHART_POINTS)),
    "bar": ChartRole("any", (1, 4), (2, 50)),
    "composed": ChartRole("any", (2, 3), (2, 60)),
    # A share of a whole: few members, one measure, nothing negative.
    "pie": ChartRole("category", (1, 1), (2, 8), non_negative=True),
    "scatter": ChartRole("number", (1, 1), (3, MAX_CHART_POINTS)),
}
_TIME_WORDS = (
    "ngày",
    "tháng",
    "quý",
    "năm",
    "tuần",
    "kỳ",
    "date",
    "day",
    "month",
    "quarter",
    "year",
    "week",
    "period",
    "time",
)
_TIME_VALUE = re.compile(
    r"^\d{4}(-\d{2}(-\d{2})?|-q[1-4]|q[1-4])?$|^(q[1-4]|t?\d{1,2})[/-]\d{4}$", re.I
)


def _x_kind(column: str, values: list[Any]) -> str:
    if any(w in column.lower() for w in _TIME_WORDS) or (
        values and all(_TIME_VALUE.match(str(v).strip()) for v in values if v is not None)
    ):
        return "time"
    if values and all(number(v) is not None for v in values if v is not None):
        return "number"
    return "category"


# Years only: a ranked axis of 4-digit codes (product 1234) is not reordered.
_ISO_TIME = re.compile(r"^((?:19|20)\d{2})(?:-(\d{1,2})(?:-(\d{1,2}))?|-?q([1-4]))?$", re.I)
_LOCAL_TIME = re.compile(r"^(?:q([1-4])|t?(\d{1,2}))[/-]((?:19|20)\d{2})$", re.I)


def time_order(value: Any) -> tuple[int, int, int] | None:
    """Where a member of a time axis falls ("2013-05", "2013-Q2", "05/2013", "Q2/2013"), or None
    for one that is not a period."""
    text = str(value).strip() if value is not None else ""
    if m := _ISO_TIME.match(text):
        month = int(m.group(2) or 0) or int(m.group(4) or 0) * 3
        return int(m.group(1)), month, int(m.group(3) or 0)
    if m := _LOCAL_TIME.match(text):
        return int(m.group(3)), int(m.group(1) or 0) * 3 or int(m.group(2)), 0
    return None


def _pct(value: float) -> str:
    return f"{abs(value):,.1f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def chart_insight(
    chart_type: str, x_kind: str, x_values: list[Any], values: list[float | None]
) -> str | None:
    """One line under a chart's title (E2), computed here from the drawn rows, never by the
    model: over time the change from the first to the last point and where it peaked; a share
    chart its largest part; a bar chart its highest and lowest member. Names and percentages only,
    so no figure is written twice in two formats."""
    points = [(x, v) for x, v in zip(x_values, values, strict=False) if v is not None]
    if len(points) < 2:
        return None
    high = max(points, key=lambda p: p[1])
    low = min(points, key=lambda p: p[1])
    if x_kind == "time":
        (first_x, first), (last_x, last) = points[0], points[-1]
        line = f"Từ {first_x} đến {last_x}"
        if first > 0:
            change = (last - first) / first * 100
            line += f" {'tăng' if change >= 0 else 'giảm'} {_pct(change)}%"
        return f"{line}; cao nhất {high[0]}, thấp nhất {low[0]}."
    if chart_type == "pie":
        total = sum(v for _, v in points)
        if total > 0 and low[1] >= 0:
            return f"{high[0]} lớn nhất, chiếm {_pct(high[1] / total * 100)}% tổng."
        return None
    return f"{high[0]} cao nhất, {low[0]} thấp nhất."


def _side_name(label: str, other: str) -> str:
    """What sets a series apart from the other: "2012" of "Doanh thu 2012" beside "Doanh thu
    2013"; the whole label when they share no leading words."""
    a, b = label.split(), other.split()
    shared = 0
    while shared < min(len(a), len(b)) - 1 and a[shared] == b[shared]:
        shared += 1
    # "tháng 3/2013", not "3/2013": the word that says which kind of period stays.
    if shared and a[shared - 1].lower() in ("tháng", "quý", "năm"):
        shared -= 1
    return " ".join(a[shared:]) or label


def comparison_insight(
    x_values: list[Any],
    before: list[float | None],
    after: list[float | None],
    labels: tuple[str, str],
) -> str | None:
    """A two-series bar chart of members (2012 beside 2013 per region) read as the change from the
    first series to the second: who rose most and who fell most, or rose least. Its highest member
    of the first series alone said nothing about the comparison drawn."""
    changes = [
        (x, (a - b) / b * 100)
        for x, b, a in zip(x_values, before, after, strict=False)
        if a is not None and b is not None and b > 0
    ]
    if len(changes) < 2:
        return None
    up = max(changes, key=lambda c: c[1])
    down = min(changes, key=lambda c: c[1])

    def sign(p: float) -> str:
        # A fall is said in words ("giảm nhiều nhất (31,3%)"), so only a rise carries a sign.
        return f"{'+' if p >= 0 else ''}{_pct(p)}%"

    base = _side_name(labels[0], labels[1])
    first = f"So với {base}, {up[0]} tăng mạnh nhất ({sign(up[1])})"
    if down[1] < 0:
        return f"{first}, {down[0]} giảm nhiều nhất ({sign(down[1])})."
    return f"{first}, {down[0]} tăng ít nhất ({sign(down[1])})."


def series_insight(
    x_values: list[Any], measures: list[list[float | None]], labels: list[str]
) -> str | None:
    """Several series over time, each read from its first to its last point ("Từ 2013-01 đến
    2013-12: 2012 tăng 40,0%, 2013 tăng 118,5%."); the first series alone described only itself."""
    if len(labels) < 2 or len(labels) > 3:
        return None
    names = (
        [_side_name(labels[0], labels[1]), _side_name(labels[1], labels[0])]
        if len(labels) == 2
        else labels
    )
    parts, span = [], None
    for name, values in zip(names, measures, strict=False):
        points = [(x, v) for x, v in zip(x_values, values, strict=False) if v is not None]
        if len(points) < 2 or points[0][1] <= 0:
            continue
        change = (points[-1][1] - points[0][1]) / points[0][1] * 100
        parts.append(f"{name} {'tăng' if change >= 0 else 'giảm'} {_pct(change)}%")
        span = span or (points[0][0], points[-1][0])
    if not parts or span is None:
        return None
    return f"Từ {span[0]} đến {span[1]}: {', '.join(parts)}."


# The period a series is named by, at its end: "Doanh thu 2012", "Doanh thu 2013-05",
# "Doanh thu 2013-Q3", "Doanh thu Q3/2013", "Doanh thu tháng 3/2013", "Doanh thu quý 3/2013".
_SERIES_PERIOD = re.compile(
    r"(?:(?:Q|quý\s?)([1-4])[/ ]|(\d{1,2})/)?((?:19|20)\d{2})(?:-(?:Q([1-4])|(\d{1,2})))?\)?$",
    re.IGNORECASE,
)


def period_key(label: str) -> tuple[int, int] | None:
    """Where a series named by a period falls in time, to draw the earlier one first."""
    m = _SERIES_PERIOD.search(label.strip())
    if m is None:
        return None
    quarter = m.group(1) or m.group(4)
    month = m.group(2) or m.group(5)
    return int(m.group(3)), int(quarter) * 3 if quarter else int(month or 0)


def chart_fits(chart_type: str, x_kind: str, measures: list[list[float | None]], rows: int) -> bool:
    role = CHART_ROLES.get(chart_type)
    if role is None:
        return False
    if role.x != "any" and role.x != x_kind:
        return False
    if not role.measures[0] <= len(measures) <= role.measures[1]:
        return False
    if not role.rows[0] <= rows <= role.rows[1]:
        return False
    return not (role.non_negative and any(v is not None and v < 0 for m in measures for v in m))


def fitting_charts(x_kind: str, measures: list[list[float | None]], rows: int) -> list[str]:
    """The chart types this data fits, the most fitting first: a line along time, a bar across
    categories, a scatter of two numbers."""
    order = {
        "time": ["line", "bar", "area", "composed"],
        "category": ["bar", "pie", "composed"],
        "number": ["scatter", "bar", "line"],
    }[x_kind]
    return [t for t in order if chart_fits(t, x_kind, measures, rows)]


class KpiDraft(BaseModel):
    label: str
    dataset: str
    column: str
    # Which row: 0 for a one-row dataset; else the row whose `match_column` equals `match_value`.
    row: int = 0
    match_column: str | None = None
    match_value: str | None = None
    # A column of the same row to show as the change (previous period, delta, percent).
    compare_column: str | None = None


class InsightDraft(BaseModel):
    text: str
    tone: Literal["positive", "negative", "neutral"] = "neutral"


class HypothesisDraft(BaseModel):
    """A possible cause, the one place an answer may name one (AL-08): the sentence, and the
    question that would check it, asked as the reader would."""

    text: str
    check: str


class RecommendationDraft(BaseModel):
    """An action the numbers suggest (AL-08): what to do, when, and what to watch. It brings no
    number of its own."""

    action: str
    condition: str | None = None
    watch: str | None = None


class QuoteDraft(BaseModel):
    """A short verbatim quote of the passage [cite] a sentence of the block cites (AC-05-04-04)."""

    cite: int
    quote: str


class BlockDraft(BaseModel):
    type: BlockType
    title: str | None = None
    # markdown, callout: the text (markdown allowed); code: shown as is.
    content: str | None = None
    tone: Literal["info", "warning", "success"] | None = None
    # chart, table, kpi, code: the dataset it shows.
    dataset: str | None = None
    chart_type: ChartType | None = None
    x: str | None = None
    y: list[str] = Field(default_factory=list)
    columns: list[str] = Field(default_factory=list)
    kpis: list[KpiDraft] = Field(default_factory=list)
    insights: list[InsightDraft] = Field(default_factory=list)
    items: list[str] = Field(default_factory=list)
    hypotheses: list[HypothesisDraft] = Field(default_factory=list)
    recommendations: list[RecommendationDraft] = Field(default_factory=list)
    # markdown, callout, insights: for each sentence citing a document passage [n], in order, a
    # short quote of that passage as written there; a sentence its quote does not back is dropped.
    quotes: list[QuoteDraft] = Field(default_factory=list)


class Composition(BaseModel):
    """The reporter's answer: the blocks, a one-line headline for lists and notifications."""

    headline: str
    blocks: list[BlockDraft]


class BlockError(ValueError):
    pass


def _dataset(ws: Workspace, name: str | None) -> Dataset:
    ds = ws.get(name or "")
    if ds is None:
        raise BlockError(f"không có dataset {name}")
    return ds


def _column(ds: Dataset, name: str | None) -> str:
    if name in ds.columns:
        return name
    raise BlockError(f"dataset {ds.id} không có cột {name}; các cột: {ds.columns}")


def _row(ds: Dataset, k: KpiDraft) -> list[Any]:
    if k.match_column:
        i = ds.columns.index(_column(ds, k.match_column))
        for row in ds.rows:
            if str(plain(row[i])) == str(k.match_value):
                return row
        raise BlockError(f"không có dòng {k.match_column}={k.match_value} trong {ds.id}")
    if not 0 <= k.row < len(ds.rows):
        raise BlockError(f"dataset {ds.id} không có dòng {k.row}")
    return ds.rows[k.row]


def _explore(ds: Dataset) -> dict[str, Any] | None:
    """The reading Khám phá can open again: a certified metric's, by its id and dimension codes.
    Khám phá lists only certified metrics, so another dataset has nothing to open there."""
    r = ds.reading
    if not r or ds.trust != "certified" or not r.get("metric_id"):
        return None
    return {
        "metric_id": r["metric_id"],
        "group_by": list(r.get("group_by", [])),
        "filters": dict(r.get("filters", {})),
        "cuts": dict(r.get("cuts", {})),
        "time_cuts": list(r.get("time_cuts", [])),
        # K1: Khám phá reads a period and a grain too.
        "period": r.get("period"),
        "grain": r.get("grain"),
    }


# AL-16: a forecast is never a governed figure: exploratory, and flagged so every screen says it is
# an experimental model's.
FORECAST_FLAGS = ["experimental", "forecast"]


def _forecast(ds: Dataset) -> dict[str, Any] | None:
    if ds.tool != "forecast_metric":
        return None
    reading = ds.reading or {}
    return {
        "forecast_id": reading.get("forecast_id"),
        "model_version_id": reading.get("model_version_id"),
        "algorithm": reading.get("algorithm"),
    }


def _source(ds: Dataset) -> dict[str, Any]:
    explore = _explore(ds)
    forecast = _forecast(ds)
    return {
        "dataset": ds.id,
        "trust": ds.trust,
        "trust_label": FORECAST_LABEL if forecast else TRUST_LABEL[ds.trust],
        "query_run_ids": ds.query_run_ids,
        **({"explore": explore} if explore else {}),
        **({"forecast": forecast, "flags": list(FORECAST_FLAGS)} if forecast else {}),
    }


def _chart_issues(
    ds: Dataset,
    chart_type: str,
    x: str,
    x_kind: str,
    x_values: list[Any],
    y: list[str],
    measures: list[list[float | None]],
    right_axis: frozenset[str] = frozenset(),
) -> list[chart_check.ChartIssue]:
    """The validator's findings on a chart about to be drawn; none when it is turned off. A
    certified metric's reading says how its values add up; a dataset the model computed does not,
    so its additivity is unknown and only the data is checked."""
    if not chart_check.enabled():
        return []
    reading = ds.reading or {}
    additivity = reading.get("additivity")
    measure = (
        {
            "metric_id": reading.get("metric_id"),
            "measure_code": reading.get("measure_code"),
            "declared": reading.get("declared"),
        }
        if reading.get("measure_code")
        else None
    )
    chart = chart_check.Chart(
        chart_type=chart_type,
        x_key=x,
        x_label=x,
        x_kind=x_kind,
        x_values=x_values,
        series=[
            chart_check.Series(
                key=c,
                label=c,
                values=v,
                additivity=additivity,
                unit=ds.unit_of(c),
                measure=measure,
            )
            for c, v in zip(y, measures, strict=True)
        ],
        requested_grain=reading.get("grain"),
        right_axis=right_axis,
    )
    return chart_check.check(chart, time_order=time_order)


def _right_axis(ds: Dataset, y: list[str]) -> frozenset[str]:
    """The series a second axis on the right carries: those of the second unit, when the series
    have exactly two (a column with no unit beside one with a unit is another quantity). None when
    they share one unit, or have three, which chart_check refuses."""
    if len(y) < 2:
        return frozenset()
    units = [ds.unit_of(c) or "" for c in y]
    if len(set(units)) != 2 or not any(units):
        return frozenset()
    return frozenset(c for c, u in zip(y, units, strict=True) if u != units[0])


# AL-06: said under every inference, whatever the reporter writes.
INFERENCE_NOTE = (
    "Suy luận thống kê trên mẫu đã truy vấn, không phải số liệu: tương quan không phải nhân quả,"
    " và p-value chỉ nói khả năng kết quả này do ngẫu nhiên của mẫu."
)
_METHODS = {
    "pearsonr": "tương quan Pearson",
    "spearmanr": "tương quan Spearman",
    "ttest_ind": "kiểm định t hai mẫu độc lập",
    "mannwhitneyu": "kiểm định Mann-Whitney U",
}


def _inference(draft: BlockDraft, ds: Dataset, block_id: str) -> dict[str, Any]:
    """An inference drawn as itself: its rows, the method, the note; never a kpi or a chart."""
    columns = [c for c in draft.columns if c in ds.columns] or list(ds.columns)
    idx = [ds.columns.index(c) for c in columns]
    return {
        "type": "inference",
        "id": block_id,
        "composed": True,
        "title": draft.title or ds.title,
        "method": ", ".join(_METHODS.get(m, m) for m in ds.inference),
        "columns": columns,
        "rows": [{c: plain(r[i]) for c, i in zip(columns, idx, strict=True)} for r in ds.rows][
            :MAX_BLOCK_ROWS
        ],
        "row_count": len(ds.rows),
        "note": INFERENCE_NOTE,
        **_source(ds),
        "trust_label": "Suy luận thống kê",
    }


def one_number(draft: BlockDraft, ws: Workspace) -> str | None:
    """Why a table or chart the writer drafted is a kpi instead: its dataset is one number. Two
    periods read apart were drafted as two one-row tables, and the answer's figures kept the
    first only ("Lãi gộp đại lý tháng 7/2011 so với tháng 3/2011", DS-AW eval, 03/12/2026). The
    server still shows a one-row chart as a table (materialize): this is the writer's draft."""
    if draft.type not in ("table", "chart"):
        return None
    ds = ws.get(draft.dataset or "")
    if ds is None or len(ds.rows) != 1:
        return None
    if sum(number(v) is not None for v in ds.rows[0]) != 1:
        return None
    return f"{ds.id} là một con số: dùng kpi, không dùng {draft.type}"


def periods_left_out(drafts: list[BlockDraft], ws: Workspace) -> str | None:
    """Why the writer's kpis miss a period: another one-number reading of a metric a kpi shows,
    for another period, has no kpi. "Doanh thu Internet năm 2013 so với năm 2012" read each year
    apart and the writer drafted a kpi of 2012 only; the text stated both and the answer's figures
    kept one (DS-AW eval, 03/12/2026). Readings of other metrics are not asked for: a share of one
    metric in another shows the ratio, not its parts."""
    shown = {k.dataset for d in drafts if d.type == "kpi" for k in d.kpis}
    readings = [r for x in shown if (ds := ws.get(x)) is not None and (r := ds.reading)]
    metrics = {r.get("metric") for r in readings}
    periods = {(r.get("metric"), r.get("period")) for r in readings}
    left = [
        ds
        for ds in ws.datasets.values()
        if ds.id not in shown
        and ds.reading
        and ds.reading.get("metric") in metrics
        and (ds.reading.get("metric"), ds.reading.get("period")) not in periods
        and len(ds.rows) == 1
        and sum(number(v) is not None for v in ds.rows[0]) == 1
    ]
    if not left:
        return None
    # Told only "add a kpi for d1", the writer drafted the same kpi of 2012 again: it is given
    # the item to add.
    items = []
    for ds in left:
        column = next(
            c for c, v in zip(ds.columns, ds.rows[0], strict=False) if number(v) is not None
        )
        period = (ds.reading or {}).get("period") or ""
        items.append(
            f'{ds.id} (kỳ {period}) chưa có kpi: thêm vào block kpi item {{"label": "{ds.title}'
            f' {period}", "dataset": "{ds.id}", "column": "{column}"}}'
        )
    return "mỗi kỳ một kpi; " + "; ".join(items)


def named_readings(ws: Workspace, question: str) -> list[Dataset]:
    """The readings of the metrics the question names by their name, in the order read. "Doanh
    thu" is named in "Doanh thu Internet" too: only the longest name read counts."""
    text = f" {norm(question)} "

    def named(ds: Dataset) -> str | None:
        name = norm(str((ds.reading or {}).get("metric_name") or ""))
        return name if name and f" {name} " in text else None

    names = {n for ds in ws.datasets.values() if (n := named(ds))}
    return [
        ds
        for ds in ws.datasets.values()
        if (name := named(ds))
        and not any(name != other and f" {name} " in f" {other} " for other in names)
    ]


def asked_left_out(drafts: list[BlockDraft], ws: Workspace, question: str) -> str | None:
    """Why the writer's kpis miss the number the question asks: a one-number reading of a metric
    the question names has no block, while a kpi shows another reading. "Tỷ lệ sự cố trên 100 cuộc
    gọi tháng 5/2014" read the rate and the calls, and the writer drafted a kpi of the calls only:
    the rate was said in the text and the answer's figure was the calls (DS-AW eval, 07/12/2026).
    Not when a kpi shows a computed value: a ratio asked shows the ratio, its parts in the text."""
    kpis = [k for d in drafts if d.type == "kpi" for k in d.kpis]
    sources = [ws.get(k.dataset) for k in kpis]
    if not kpis or any(src is None or src.trust == "derived" for src in sources):
        return None
    shown = {k.dataset for k in kpis} | {d.dataset for d in drafts if d.dataset}
    left = [
        ds
        for ds in named_readings(ws, question)
        if ds.id not in shown
        and len(ds.rows) == 1
        and sum(number(v) is not None for v in ds.rows[0]) == 1
    ]
    if not left:
        return None
    items = []
    for ds in left:
        column = next(
            c for c, v in zip(ds.columns, ds.rows[0], strict=False) if number(v) is not None
        )
        items.append(
            f"{ds.id} là con số câu hỏi hỏi mà chưa có kpi: thêm vào block kpi item "
            f'{{"label": "{ds.title}", "dataset": "{ds.id}", "column": "{column}"}}'
        )
    return "; ".join(items)


def _cut_of(ds: Dataset) -> tuple[str, str, str] | None:
    """How a reading of a metric is cut: its splits, its period and its grain."""
    r = ds.reading or {}
    if not r.get("metric") or len(ds.rows) < 2:
        return None
    return (
        ",".join(sorted(map(str, r.get("group_by") or []))),
        str(r.get("period")),
        str(r.get("grain")),
    )


def sibling_series_left_out(shown: set[str], ws: Workspace) -> list[Dataset]:
    """The series read alongside a shown one, cut the same way over the same period, that no block
    shows. "Doanh thu, số đơn và giá trị đơn bình quân Internet theo tháng năm 2013" read the three
    by month and the writer drew the order value alone, while its text announced a table of all
    three (DS-AW, 12/12/2026): a board asked for in words is each of its series."""
    # Only a metric's own reading shown sets the cut: explain_change's contribution tables carry
    # the reading of the cuts it tried, and those raw cuts are not the answer's series.
    cuts = {
        c
        for x in shown
        if (ds := ws.get(x)) is not None and ds.tool == "query_metric" and (c := _cut_of(ds))
    }
    return [
        ds
        for ds in ws.datasets.values()
        if ds.id not in shown
        and ds.tool == "query_metric"
        and (c := _cut_of(ds)) is not None
        and c in cuts
        and any(number(v) is not None for row in ds.rows for v in row)
    ]


def series_left_out(drafts: list[BlockDraft], ws: Workspace) -> str | None:
    """Why the writer's tables and charts miss a series read with them (sibling_series_left_out)."""
    shown = {d.dataset for d in drafts if d.dataset} | {
        k.dataset for d in drafts if d.type == "kpi" for k in d.kpis
    }
    left = sibling_series_left_out(shown, ws)
    if not left:
        return None
    return "; ".join(
        f"{ds.id} ({ds.title}) cùng cách chia và kỳ với bảng đã có mà chưa có block: thêm block"
        f' table hoặc chart {{"dataset": "{ds.id}"}}'
        for ds in left
    )


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-4 * max(abs(a), abs(b), 1e-9)


def one_value(ds: Dataset) -> tuple[str, float] | None:
    """The column and value of a dataset that is one number, else None."""
    if len(ds.rows) != 1:
        return None
    found = [
        (c, n) for c, v in zip(ds.columns, ds.rows[0], strict=False) if (n := number(v)) is not None
    ]
    return found[0] if len(found) == 1 else None


def period_changes(ws: Workspace) -> list[tuple[float, float]]:
    """Every two values of one metric the turn read, whose change over time a step may compute."""
    read: dict[str, list[float]] = {}
    for ds in ws.datasets.values():
        metric = (ds.reading or {}).get("metric")
        if metric and len(ds.rows) == 1:
            read.setdefault(metric, []).extend(
                n for v in ds.rows[0] if (n := number(v)) is not None
            )
    return [(a, b) for values in read.values() for a in values for b in values if a != b]


def is_change(value: float, pairs: list[tuple[float, float]]) -> bool:
    return any(
        _close(value, a - b)
        or (b != 0 and (_close(value, a / b - 1) or _close(value, (a / b - 1) * 100)))
        for a, b in pairs
    )


def without_repeats(drafts: list[BlockDraft]) -> list[BlockDraft]:
    """The drafts without a kpi of a cell another kpi already shows: "Mức tăng" was drafted on the
    revenue of 2013 itself, shown twice under two names (DS-AW eval, 04/12/2026)."""
    seen: set[tuple[Any, ...]] = set()

    def first(k: KpiDraft) -> bool:
        cell = (k.dataset, k.column, k.row, k.match_column, k.match_value)
        if cell in seen:
            return False
        seen.add(cell)
        return True

    out = [
        d.model_copy(update={"kpis": [k for k in d.kpis if first(k)]}) if d.type == "kpi" else d
        for d in drafts
    ]
    return [d for d in out if d.type != "kpi" or d.kpis]


def without_change_figures(drafts: list[BlockDraft], ws: Workspace) -> list[BlockDraft]:
    """The drafts without the kpis that are only the change between two periods of one metric, both
    with their own kpi: "Doanh thu đại lý năm 2012 so với cùng kỳ" was answered with three figures,
    the third a growth rate nobody asked, and told to leave it out the 14B writer drafted it again
    (DS-AW eval, 03-04/12/2026). Only a computed value, and only a change over time: revenue less
    cost is an answer. The text still says the change."""

    def value_of(k: KpiDraft) -> float | None:
        ds = ws.get(k.dataset)
        try:
            return (
                None if ds is None else number(_row(ds, k)[ds.columns.index(_column(ds, k.column))])
            )
        except BlockError:
            return None

    shown = [v for d in drafts if d.type == "kpi" for k in d.kpis if (v := value_of(k)) is not None]
    pairs = [
        (a, b)
        for a, b in period_changes(ws)
        if any(_close(a, v) for v in shown) and any(_close(b, v) for v in shown)
    ]
    if not pairs:
        return drafts

    def kept(k: KpiDraft) -> bool:
        ds, value = ws.get(k.dataset), value_of(k)
        return not (
            ds is not None
            and ds.trust == "derived"
            and value is not None
            and is_change(value, pairs)
        )

    out = [
        d.model_copy(update={"kpis": [k for k in d.kpis if kept(k)]}) if d.type == "kpi" else d
        for d in drafts
    ]
    return [d for d in out if d.type != "kpi" or d.kpis]


def materialize(draft: BlockDraft, ws: Workspace, block_id: str) -> dict[str, Any]:
    """The block the client draws, with its data from the workspace; BlockError when the draft
    names a dataset, a column or a row that does not exist (the reporter may then fix it)."""
    t = draft.type
    if t in ("inference", "kpi", "table", "chart"):
        named = draft.dataset or next((k.dataset for k in draft.kpis), None)
        found = ws.get(named or "")
        if found is not None and found.inference:
            # AL-06: a test's statistic or p-value is never shown as a figure.
            return _inference(draft, found, block_id)
        if t == "inference":
            raise BlockError(f"dataset {named} không phải kết quả kiểm định thống kê")
    # `composed` tells the client the agent chose this block and its place (ComposedBlocks.tsx).
    base: dict[str, Any] = {"type": t, "id": block_id, "composed": True}
    if draft.title:
        base["title"] = draft.title
    if t == "markdown":
        if not (draft.content or "").strip():
            raise BlockError("markdown rỗng")
        return {**base, "content": draft.content}
    if t == "callout":
        return {**base, "tone": draft.tone or "info", "content": draft.content or ""}
    if t == "insights":
        items = [i.model_dump() for i in draft.insights] or [
            {"text": s, "tone": "neutral"} for s in draft.items
        ]
        if not items:
            raise BlockError("insights rỗng")
        return {**base, "items": items}
    if t == "follow_ups":
        return {**base, "items": [s for s in draft.items if s.strip()][:5]}
    if t == "hypothesis":
        items = [
            {"text": h.text.strip(), "check": h.check.strip(), "status": "unchecked"}
            for h in draft.hypotheses
            if h.text.strip() and h.check.strip()
        ][:MAX_HYPOTHESES]
        if not items:
            raise BlockError("hypothesis cần câu giả thuyết và câu hỏi để kiểm tra")
        if any(_DIGIT.search(i["text"]) for i in items):
            # Unchecked, a hypothesis has no number: a figure would read as found.
            raise BlockError("giả thuyết chưa kiểm tra không có số; viết lại không có con số")
        return {**base, "label": "Giả thuyết", "items": items}
    if t == "recommendation":
        items = [
            {
                "action": r.action.strip(),
                **(
                    {"condition": r.condition.strip()}
                    if r.condition and r.condition.strip()
                    else {}
                ),
                **({"watch": r.watch.strip()} if r.watch and r.watch.strip() else {}),
            }
            for r in draft.recommendations
            if r.action.strip()
        ]
        if not items:
            raise BlockError("recommendation rỗng")
        return {**base, "label": "Khuyến nghị", "items": items}
    if t == "code":
        ds = ws.get(draft.dataset or "")
        code = draft.content or (ds.code if ds else None)
        if not code:
            raise BlockError("code rỗng")
        return {**base, "language": "python", "content": code}
    if t == "kpi":
        items = []
        for k in draft.kpis:
            ds = _dataset(ws, k.dataset)
            if len(ds.rows) > 1:
                # A row of a many-row result taken by its index, or called a total, was shown as
                # "Tổng doanh thu 2013" over one month's running total: every figure was traced,
                # its name was not. A total is a reading without the cut, one row.
                if not k.match_column:
                    raise BlockError(
                        f"dataset {ds.id} có {len(ds.rows)} dòng: chỉ rõ dòng của kpi"
                        f" '{k.label}' bằng match_column và match_value"
                    )
                if _TOTAL.search(k.label):
                    raise BlockError(
                        f"kpi '{k.label}' gọi một dòng của {ds.id} là tổng; tổng là truy vấn"
                        " chỉ số không chia (một dòng), hoặc bỏ kpi này"
                    )
            row = _row(ds, k)
            value = number(row[ds.columns.index(_column(ds, k.column))])
            item: dict[str, Any] = {
                "label": k.label,
                "value": value,
                "unit": ds.unit_of(k.column),
                **_source(ds),
            }
            # A column compared with itself is a change of 0%, shown under a growth label: a
            # "Tăng trưởng năm 2013 so với 2012" kpi read 2013's revenue at +0% (DS-AW eval,
            # 03/12/2026). It is shown with no change. Refused instead, the writer drafted it so
            # again and the kpi of 2013 was dropped, leaving the answer a figure of 2012 only.
            if k.compare_column and _column(ds, k.compare_column) != _column(ds, k.column):
                previous = number(row[ds.columns.index(_column(ds, k.compare_column))])
                item["compare_label"] = k.compare_column
                item["compare_value"] = previous
                if previous not in (None, 0) and value is not None:
                    item["change_pct"] = round((value - previous) / abs(previous) * 100, 2)
            items.append(item)
        if not items:
            raise BlockError("kpi rỗng")
        return {**base, "items": items}
    if t == "table":
        ds = _dataset(ws, draft.dataset)
        columns = [_column(ds, c) for c in draft.columns] or list(ds.columns)
        idx = [ds.columns.index(c) for c in columns]
        rows = [{c: plain(r[i]) for c, i in zip(columns, idx, strict=True)} for r in ds.rows]
        return {
            **base,
            "title": draft.title or ds.title,
            "columns": columns,
            "rows": rows[:MAX_BLOCK_ROWS],
            "row_count": len(ds.rows),
            "unit": ds.unit,
            **_source(ds),
        }
    if t == "chart":
        ds = _dataset(ws, draft.dataset)
        x = _column(ds, draft.x or (ds.columns[0] if ds.columns else None))
        y = [_column(ds, c) for c in draft.y] or [
            c
            for c in ds.columns
            if c != x and ds.rows and number(ds.rows[0][ds.columns.index(c)]) is not None
        ][:3]
        if not y:
            raise BlockError(f"dataset {ds.id} không có cột số để vẽ")
        keys = [period_key(c) for c in y]
        timed = len(y) > 1 and all(keys) and len(set(keys)) == len(keys)
        if timed:
            # Series named by periods are drawn earlier first: "Doanh thu 2013" came before
            # "Doanh thu 2012" in the legend and the bars when the model listed them that way.
            y = [c for _, c in sorted(zip(keys, y, strict=True))]
        # A time axis is drawn in time order: a reading ranked by value ("top_desc") drew its
        # months 12, 6, 10… and its line read "Từ 2013-12 đến 2013-02 giảm 58,8%" (16/11).
        points = ds.rows
        order = [time_order(plain(r[ds.columns.index(x)])) for r in points]
        if points and all(k is not None for k in order):
            keyed = [(k, r) for k, r in zip(order, points, strict=True) if k is not None]
            points = [r for _, r in sorted(keyed, key=lambda p: p[0])]
        # Fitted on every row, not the first MAX_CHART_POINTS: a chart of the first 120 days of a
        # year drew a line that stopped in May with nothing saying the rest was missing.
        x_values = [plain(r[ds.columns.index(x)]) for r in points]
        measures = [[number(r[ds.columns.index(c)]) for r in points] for c in y]
        fits = fitting_charts(_x_kind(x, x_values), measures, len(points))
        if not fits:
            # No chart fits these rows (one row, too many members or points): they are shown as a
            # table, which says how many rows there are.
            return materialize(
                draft.model_copy(update={"type": "table", "columns": [x, *y]}), ws, block_id
            )
        chart_type = draft.chart_type if draft.chart_type in fits else fits[0]
        data = []
        for r in points:
            point: dict[str, Any] = {x: plain(r[ds.columns.index(x)])}
            for c in y:
                point[c] = number(r[ds.columns.index(c)])
            data.append(point)
        spec: dict[str, Any] = {
            "chart_type": chart_type,
            "title": draft.title or ds.title,
            "x_key": x,
            "y_keys": y,
            "data": data,
        }
        # Two units on one axis flatten the smaller (a margin in % beside revenue): the second
        # unit's series go on a right axis, which only a composed chart draws (DA-01).
        right = _right_axis(ds, y)
        if right and "composed" in fits and chart_type in ("bar", "line", "area", "composed"):
            first = chart_type if chart_type != "composed" else "bar"
            spec["chart_type"] = chart_type = "composed"
            spec["series"] = [
                {"key": c, "type": "line", "axis": "right"}
                if c in right
                else {"key": c, "type": first}
                for c in y
            ]
        elif chart_type == "composed":
            right = frozenset()
            spec["series"] = [
                {"key": c, "type": "bar" if i == 0 else "line"} for i, c in enumerate(y)
            ]
        else:
            right = frozenset()
        x_kind = _x_kind(x, x_values)
        insight: str | None = None
        if len(y) == 1:
            insight = chart_insight(chart_type, x_kind, x_values, measures[0])
        elif x_kind == "time":
            insight = series_insight(x_values, measures, y)
        elif len(y) == 2 and timed and chart_type == "bar":
            # Two periods of one quantity side by side; other pairs (revenue beside a margin)
            # have no change between them to read, and get no line rather than a wrong one.
            insight = comparison_insight(x_values, measures[0], measures[1], (y[0], y[1]))
        # AL-03: the chart is checked against its rows and what the metric's values do before it
        # is drawn; one that would mislead is shown as its table, with the reason beside it.
        issues = _chart_issues(ds, chart_type, x, x_kind, x_values, y, measures, right)
        if chart_check.blocking(issues):
            table = materialize(
                draft.model_copy(update={"type": "table", "columns": [x, *y]}), ws, block_id
            )
            return {
                **table,
                "chart_blocked": {
                    "reason": chart_check.reason(issues),
                    "issues": [i.as_dict() for i in issues],
                },
            }
        # The other types the same rows fit: the chart's switcher offers them (chart adjustment).
        return {
            **base,
            "spec": spec,
            # A bar, line or area of these series would put both units back on one axis.
            "alternatives": ["composed"] if right else fits,
            "unit": ds.unit_of(y[0]),
            **({"insight": insight} if insight else {}),
            **(
                {
                    "chart_notes": {
                        "reason": chart_check.reason(issues),
                        "issues": [i.as_dict() for i in issues],
                    }
                }
                if issues
                else {}
            ),
            **_source(ds),
        }
    raise BlockError(f"không biết block {t}")

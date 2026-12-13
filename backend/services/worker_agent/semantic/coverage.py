"""Where a metric has data: the periods that hold a figure, the first and the last, and whether
the last one looks cut off (AGC-10).

An analyst asked about a quarter the data never reaches looks where the data is before writing
anything, and does not compare a month the books stopped half way through with a whole one. The
probe is the metric itself cut along its time dimension with no period, through the compiler and
the executor like any governed read, so policies apply and the run is recorded. It is a plain
function over the semantic layer: the agent's data_coverage tool and its planning context use it,
and so may any other reader that needs the last period with data (forecasting).
"""

from __future__ import annotations

import datetime
import statistics
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from libs.sql_guard import SqlRejected, dialect_of
from services.worker_agent.explore import _add_months, _as_date, bucket, grain_of
from services.worker_agent.query.executor import CallerKind, run_query
from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic.loader import SpaceLayer

D = datetime.date

# A last period whose figure is under this share of the median of the ones before it is taken as
# cut off (the books of December 2013 in AdventureWorks hold 27 adjusting entries, against some
# 1,150 rows a month): its figure is shown, never compared as if it were a whole period.
PARTIAL_SHARE = 0.1
# How many periods before the last the median is taken over, and the fewest that make it a median.
PARTIAL_WINDOW = 6
PARTIAL_MIN_HISTORY = 3
# A period whose figure is under this share of the largest of them holds stray rows, not
# data: NYC TLC's yellow trips of Q1 2024 carry 4 rows dated 12/2002, 10 dated 12/2023 and 2 dated
# 04/2024 against some 3 million a month (about 3e-6), and "Số chuyến taxi vàng năm 2023" was
# answered "10" (02/12/2026). A cut-off last month stays a period: AdventureWorks' December 2013,
# 27 real adjusting entries (-3 102 against some 45 million, 7e-5), and its January 2014 (2.5 %).
STRAY_SHARE = 0.00001
# Under this share a period at the edge of a run of periods (no period just before it or just
# after it), and not the last of all, holds stray rows too: the green trips' 2 rows of 12/2022
# beside some 72 000 a month (3e-5) made "Còn năm 2022 thì sao?" read as a year with data and
# answered "2 chuyến" (re5, 10/12/2026). A sliver the data ends on is the cut-off last period
# (AdventureWorks' December 2013), and one between two months with data is a month.
EDGE_STRAY_SHARE = 0.0001
# An asked period the data covers more than this share of (in months) is answered with the part it
# covers, said to stop where it stops; a smaller part is proposed and asked back. Fiscal 2013 of
# AdventureWorks (July 2013 - June 2014, data to January 2014: 7 of 12) is answered, its gold the
# part's figure; the whole of 2024 with TLC's Q1 (3 of 12) is asked back (02/12/2026).
PART_ANSWERED = 0.5


@dataclass(frozen=True)
class Coverage:
    grain: str
    # The periods that hold a figure, oldest first: the start of each and its value.
    periods: tuple[tuple[D, float], ...] = ()
    partial_last: bool = False
    query_run_id: uuid.UUID | None = None
    notes: list[str] = field(default_factory=list)
    # The periods that hold only stray rows (STRAY_SHARE), left out of `periods`.
    stray: tuple[tuple[D, float], ...] = ()

    @property
    def first(self) -> D | None:
        return self.periods[0][0] if self.periods else None

    @property
    def last(self) -> D | None:
        return self.periods[-1][0] if self.periods else None

    @property
    def last_complete(self) -> D | None:
        """The last period that is whole: the one before a cut-off tail, else the last."""
        if self.partial_last:
            return self.periods[-2][0] if len(self.periods) >= 2 else None
        return self.last

    def covers(self, start: D, end: D) -> bool:
        """Whether any period with data begins inside [start, end)."""
        return any(start <= at < end for at, _ in self.periods)


def partial_tail(values: Sequence[float]) -> bool:
    """Whether the last value is a sliver of the ones before it (a period the data stops in)."""
    if len(values) < PARTIAL_MIN_HISTORY + 1:
        return False
    before = [abs(v) for v in values[-1 - PARTIAL_WINDOW : -1]]
    typical = statistics.median(before)
    return typical > 0 and abs(values[-1]) < PARTIAL_SHARE * typical


def from_rows(rows: Sequence[Sequence[Any]], grain: str) -> Coverage:
    """The coverage of a probe's rows (time label, value): buckets with a non-null figure."""
    found: dict[D, float] = {}
    for row in rows:
        if len(row) < 2 or row[-1] is None:
            continue
        start = _as_date(row[0])
        if start is None:
            continue
        try:
            found[start] = found.get(start, 0.0) + float(row[-1])
        except (TypeError, ValueError):
            continue
    periods, stray = split_stray(tuple(sorted(found.items())), grain)
    return Coverage(grain, periods, partial_tail([v for _, v in periods]), stray=stray)


def split_stray(
    periods: tuple[tuple[D, float], ...], grain: str = "month"
) -> tuple[tuple[tuple[D, float], ...], tuple[tuple[D, float], ...]]:
    """The periods with data, and those that hold only stray rows (STRAY_SHARE of the largest, or
    EDGE_STRAY_SHARE at the edge of a run). Against the median, five stray months of TLC's eight
    (4, 1, 4, 10 and 2 trips beside three of some 3 million) made the median 7 and nothing stray
    (03/12/2026)."""
    if len(periods) < 2:
        return periods, ()
    largest = max(abs(v) for _, v in periods)
    if largest <= 0:
        return periods, ()

    def stray(i: int) -> bool:
        share = abs(periods[i][1]) / largest
        if share < STRAY_SHARE:
            return True
        if share >= EDGE_STRAY_SHARE or i == len(periods) - 1:
            return False
        before = i > 0 and bucket(periods[i - 1][0], grain).end == periods[i][0]
        after = bucket(periods[i][0], grain).end == periods[i + 1][0]
        return not (before and after)

    flags = [stray(i) for i in range(len(periods))]
    kept = tuple(p for p, f in zip(periods, flags, strict=True) if not f)
    return kept, tuple(p for p, f in zip(periods, flags, strict=True) if f)


def time_code(layer: SpaceLayer, version: c.MetricVersion) -> str | None:
    """The time dimension a probe cuts along: the metric's own, else one it allows, else any."""
    times = [d for d in layer.vocabulary.dimensions if d.is_time]
    for d in times:
        if version.time_dimension_id is not None and d.dimension_id == version.time_dimension_id:
            return d.code
    for d in times:
        if d.dimension_id in version.allowed_dimension_ids:
            return d.code
    return times[0].code if times else None


async def probe(
    layer: SpaceLayer,
    version: c.MetricVersion,
    source: Any,
    *,
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    caller_id: uuid.UUID,
    secrets: Any,
    as_of: D | None = None,
    grain: str = "month",
    filters: Mapping[str, Sequence[str]] | None = None,
    caller_kind: CallerKind = "question",
    knowledge_at: datetime.datetime | None = None,
) -> Coverage | None:
    """The metric cut along time at `grain` over all its data (as recorded by `knowledge_at`, when
    given); None when it cannot be probed (no time dimension, a compile refused) or the source did
    not answer."""
    code = time_code(layer, version)
    if code is None:
        return None
    request = c.Request(
        version,
        group_by=[code],
        filters={k: list(v) for k, v in (filters or {}).items()},
        period=None,
        grain=grain,
        top_n=None,
        knowledge_at=knowledge_at,
    )
    try:
        compiled = c.compile_metric(request, layer.layer, dialect=dialect_of(source.kind))
    except (c.CompileError, SqlRejected):
        return None
    outcome = await run_query(
        org_id=org_id,
        data_space_id=space_id,
        principal_id=user_id,
        caller_kind=caller_kind,
        caller_id=caller_id,
        source=source,
        sql=compiled.sql,
        secrets=secrets,
        metric_version_ids=[compiled.metric_version_id],
        as_of=as_of,
    )
    if not outcome.ok:
        return None
    found = from_rows(outcome.rows or [], grain)
    return Coverage(
        found.grain, found.periods, found.partial_last, outcome.query_run_id, stray=found.stray
    )


def label(start: D, grain: str) -> str:
    """'2013-11', '2013-Q4', '2013': how the compiler labels a period, and query_metric takes it."""
    if grain == "year":
        return f"{start.year}"
    if grain == "quarter":
        return f"{start.year}-Q{(start.month - 1) // 3 + 1}"
    if grain == "month":
        return f"{start.year}-{start.month:02d}"
    return start.isoformat()


_MONTHS = {"year": 12, "quarter": 3, "month": 1}


def _whole(cov: Coverage, start: D, months: int) -> bool:
    """Whether every period of the coverage inside [start, start + months) has data and none is
    the cut-off tail: a period of that length the data fully covers."""
    end = _add_months(start, months)
    held = {at for at, _ in cov.periods if start <= at < end}
    tail = cov.periods[-1][0] if cov.partial_last else None
    if tail is not None and start <= tail < end:
        return False
    step = _MONTHS.get(cov.grain, 0)
    if not step:
        return bool(held)
    expected = {_add_months(start, k) for k in range(0, months, step)}
    return expected <= held


def suggest(cov: Coverage, asked: c.Period) -> tuple[c.Period, c.Period | None] | None:
    """For an asked period the data does not cover: the latest whole period of the same length
    before the data ends, and the same period a year earlier to compare with, when it is whole."""
    months = _MONTHS.get(grain_of(asked))
    if months is None or not cov.periods:
        return None
    last = cov.periods[-1][0]
    # Align on the asked period's own phase: quarters on quarters, years on its first month.
    phase = (asked.start.year * 12 + asked.start.month - 1) % months
    total = last.year * 12 + last.month - 1
    total -= (total - phase) % months
    start = D(total // 12, total % 12 + 1, 1)
    for _ in range(8):
        if _whole(cov, start, months):
            chosen = c.Period(start, _add_months(start, months))
            earlier = _add_months(start, -12)
            compare = (
                c.Period(earlier, _add_months(earlier, months))
                if _whole(cov, earlier, months)
                else None
            )
            return chosen, compare
        start = _add_months(start, -months)
    return None


def _months(start: D, end: D) -> int:
    """Whole months from `start` up to `end`, at least one for a non-empty span."""
    months = (end.year - start.year) * 12 + end.month - start.month
    return max(months, 1 if end > start else 0)


def iso(period: c.Period) -> str:
    """The period as query_metric takes it: '2013', '2013-Q3', '2013-09', or 'start/end'."""
    months = (period.end.year - period.start.year) * 12 + period.end.month - period.start.month
    if period.start.day == 1 and period.end.day == 1:
        if months == 12 and period.start.month == 1:
            return f"{period.start.year}"
        if months == 3 and period.start.month % 3 == 1:
            return label(period.start, "quarter")
        if months == 1:
            return label(period.start, "month")
    return f"{period.start.isoformat()}/{period.end.isoformat()}"


def describe(cov: Coverage, name: str, asked: c.Period | None = None) -> str:
    """The coverage in a few lines a planner or a reader acts on."""
    if not cov.periods:
        return f"{name}: không có dữ liệu ở kỳ nào."
    first, last = cov.periods[0][0], cov.periods[-1][0]
    lines = []
    if asked is not None:
        # The verdict on the asked period first: with several metrics' lines, a 14B planner read
        # "Giá trị tồn kho có dữ liệu đến 2014-06" and still asked 06/2014 back (02/12/2026).
        held_end = bucket(last, cov.grain).end
        if not cov.covers(asked.start, asked.end):
            verdict = "KHÔNG có dữ liệu"
        elif asked.start < first or asked.end > held_end:
            verdict = "chỉ có dữ liệu một phần"
        else:
            verdict = "CÓ dữ liệu"
        lines.append(f"[{name}, kỳ được hỏi {iso(asked)}: {verdict}]")
    lines.append(
        f"{name}: có dữ liệu từ {label(first, cov.grain)} đến {label(last, cov.grain)}"
        f" ({len(cov.periods)} kỳ {cov.grain})."
    )
    # The cut-off last period said only to a question that reaches it: the green trips' one row of
    # 04/2024 had "Số chuyến taxi xanh quý 1/2024" answered "chưa đầy đủ do dừng giữa kỳ" of a
    # quarter whose three months are whole (re5, 10/12/2026).
    if cov.partial_last and (asked is None or asked.end > last):
        complete = cov.last_complete
        lines.append(
            f"Kỳ cuối {label(last, cov.grain)} chỉ có {cov.periods[-1][1]:,.0f}, quá nhỏ so với các"
            " kỳ trước: dữ liệu dừng giữa kỳ. Hỏi đúng kỳ đó thì vẫn đọc nó và nói nó chưa đầy"
            " đủ; không dùng nó làm kỳ so sánh"
            + (f"; kỳ đầy đủ cuối là {label(complete, cov.grain)}." if complete else ".")
        )
    if cov.stray:
        spots = ", ".join(label(at, cov.grain) for at, _ in cov.stray[:6])
        rows = sum(v for _, v in cov.stray)
        lines.append(
            f"Ngoài khoảng đó chỉ có vài dòng lẻ ({spots}{'…' if len(cov.stray) > 6 else ''};"
            f" tổng {rows:,.0f}), quá nhỏ so với một kỳ: là dòng ghi sai ngày, không phải kỳ có"
            " dữ liệu; không trả lời một kỳ bằng chúng."
        )
    held_end = bucket(last, cov.grain).end
    if (
        asked is not None
        and cov.covers(asked.start, asked.end)
        and (asked.start < first or asked.end > held_end)
    ):
        part = (
            f"Kỳ được hỏi ({iso(asked)}) chỉ có dữ liệu {name} một phần (từ"
            f" {label(max(first, asked.start), cov.grain)} đến {label(last, cov.grain)})"
        )
        inside = _months(max(first, asked.start), min(held_end, asked.end))
        if inside > PART_ANSWERED * _months(asked.start, asked.end):
            # Most of it (the resellers' 2013 ends in November): the analyst's answer is the
            # figure of that part, said to stop there (DS-AW, 02/12/2026).
            # Read as the question says it: "the part's figure" was planned as a range of its
            # months cut by month, eight rows for one number (DS-AW re6, 11/12/2026).
            lines.append(
                f"{part}: đọc đúng kỳ được hỏi như câu hỏi nói, một con số (không đổi thành"
                " khoảng tháng, không chia theo tháng); số đó chỉ gồm phần có dữ liệu, nói rõ dữ"
                f" liệu dừng ở {label(last, cov.grain)}."
            )
        else:
            # A small part (the whole of 2024 when only Q1 is loaded): no figure for the period.
            lines.append(
                f"{part}: không đưa số của phần đó như số cả kỳ; nói rõ dữ liệu chỉ phủ phần đó,"
                " đề xuất đúng phần có dữ liệu và hỏi lại."
            )
    if asked is not None and not cov.covers(asked.start, asked.end):
        complete = cov.last_complete or last
        where = (
            "nằm sau dữ liệu"
            if asked.start >= bucket(complete, cov.grain).end
            else "không có dữ liệu"
        )
        # The user's decision of 02/12/2026: no other period is read in its place; there is no
        # data for it, said with what can be asked instead, and asked back when useful.
        # Named in the sentence: with two metrics' lines a 14B planner read "Doanh thu has no
        # data for 05/2014" as the call centre's, which has only that month (02/12/2026).
        lines.append(
            f"Kỳ được hỏi ({iso(asked)}) {where} của {name}: không truy vấn {name} ở kỳ đó và"
            " không đọc kỳ khác thay thế; nói không có dữ liệu cho kỳ đó và đề xuất kỳ có dữ liệu,"
            " hỏi lại người hỏi."
        )
        found = suggest(cov, asked)
        if found is not None:
            chosen, compare = found
            lines.append(
                f'Kỳ đầy đủ gần nhất cùng độ dài để đề xuất: "{iso(chosen)}"'
                + (f', cùng kỳ năm trước: "{iso(compare)}"' if compare else "")
                + "."
            )
    return " ".join(lines)

"""The read contract: the period, grain, members and cut a question names, read by code, and
whether the readings an answer stands on read them (docs/specs/2026-12-20-read-contract.md).

A reading is a certified dataset's `reading` (tools/query.py). The contract holds when one reading
the answer uses meets every term: the others may be what it was computed from or compared with
(a share's total, the period a change is measured against).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from services.worker_agent.understand.grain import GRAIN_LABELS
from services.worker_agent.understand.packs.base import FoundPeriod, iso_answer
from services.worker_agent.understand.slots import ConversationSlots

Term = Literal["period", "grain", "member", "cut"]


@dataclass(frozen=True)
class ReadContract:
    period: FoundPeriod | None = None
    # The question names a fiscal year or quarter: read through a fiscal cut, with no period.
    fiscal: bool = False
    grain: str | None = None
    members: Mapping[str, frozenset[str]] = field(default_factory=dict)
    cut: tuple[str, ...] = ()

    def empty(self) -> bool:
        return self.period is None and self.grain is None and not self.members and not self.cut


@dataclass(frozen=True)
class Departure:
    term: Term
    asked: str
    read: str
    # A reading of no period: the filters it was read through instead.
    instead: tuple[tuple[str, tuple[str, ...]], ...] = ()


def derive(
    period: FoundPeriod | None,
    grain: str | None,
    *,
    declared: Mapping[str, Sequence[str]],
    previous: ConversationSlots | None = None,
    follows: bool = False,
) -> ReadContract:
    """`period` and `grain` as find_period (on the space's calendar) and find_grain read the
    question; `declared`, the filters the plan's first metric read set; `previous`, the turn
    before's slots, which a follow-up (`follows`) inherits its period from when it names none."""
    if period is None and follows and previous is not None and previous.period:
        period = iso_answer(previous.period)
    # A follow-up that narrows the cut it was shown ("Chỉ lấy Manhattan và Brooklyn") keeps it.
    cut = tuple(
        d
        for d in (previous.group_by if previous is not None and follows else [])
        if len(declared.get(d) or []) > 1
    )
    fiscal = (period is not None and "FY" in period.label) or bool(
        grain and grain.startswith("fiscal_")
    )
    return ReadContract(
        period=period,
        fiscal=fiscal,
        grain=grain,
        members={d: frozenset(map(str, codes)) for d, codes in declared.items() if codes},
        cut=cut,
    )


def check(contract: ReadContract, readings: Sequence[Mapping[str, Any]]) -> list[Departure]:
    """[] when one metric reading meets the whole contract; else the departures of the reading
    that meets most of it (the later one on a tie)."""
    metric_readings = [r for r in readings if r.get("metric")]
    if contract.empty() or not metric_readings:
        return []
    best: list[Departure] | None = None
    for reading in metric_readings:
        missed = _departures(contract, reading)
        if not missed:
            return []
        if best is None or len(missed) <= len(best):
            best = missed
    return best or []


def _departures(contract: ReadContract, reading: Mapping[str, Any]) -> list[Departure]:
    out = []
    if contract.period is not None and (read := _period_departure(contract, reading)) is not None:
        filters = reading.get("filters") or {}
        instead = (
            tuple((str(d), tuple(map(str, v))) for d, v in filters.items()) if not read else ()
        )
        out.append(Departure("period", contract.period.label, read, instead))
    group_by = [str(g) for g in reading.get("group_by") or []]
    if contract.grain is not None and not (
        reading.get("grain") == contract.grain
        # A fiscal quarter or year is a cut of the model, not a grain query_metric names.
        or (contract.grain.startswith("fiscal_") and group_by)
    ):
        out.append(Departure("grain", contract.grain, str(reading.get("grain") or "không chia")))
    filters = {k: {str(v) for v in vs} for k, vs in (reading.get("filters") or {}).items()}
    for dim, codes in contract.members.items():
        if not codes <= filters.get(dim, set()) and dim not in group_by:
            out.append(Departure("member", f"{dim} = {', '.join(sorted(codes))}", "không lọc"))
    for dim in contract.cut:
        if dim not in group_by:
            out.append(Departure("cut", dim, "không chia"))
    return out


def _period_departure(contract: ReadContract, reading: Mapping[str, Any]) -> str | None:
    """What the reading read instead of the contract's period: its label, "" for no period; None
    when it read that period."""
    asked = contract.period
    assert asked is not None
    written = str(reading.get("period") or "")
    if not written:
        # A fiscal question may be read through a fiscal cut ("nam_tai_chinh": ["2013"]), as the
        # model holds it; any other is read with no period ("").
        return None if contract.fiscal else ""
    # A comparison reads "this và base": the period asked is the first.
    read = iso_answer(written.split(" và ")[0])
    if read is None:
        return written
    if (read.start, read.end) == (asked.start, asked.end):
        return None
    if (
        reading.get("period_semantics") == "end_of_period"
        and asked.start <= read.start
        and read.end <= asked.end
    ):
        # A balance at the end of the period asked ("tồn kho cuối tháng 12").
        return None
    return read.label


def said(departures: Sequence[Departure], names: Mapping[str, str]) -> list[str]:
    """The departures as the answer's caveats: what was read, beside what the question named."""

    def name(code: str) -> str:
        return names.get(code, code)

    out = []
    for d in departures:
        if d.term == "period" and d.read:
            out.append(f"Số liệu là của {d.read}, không phải {d.asked} như câu hỏi nêu.")
        elif d.term == "period":
            through = "; ".join(f"{name(dim)} = {', '.join(v)}" for dim, v in d.instead)
            out.append(
                f"Số liệu không đọc theo kỳ {d.asked} như câu hỏi nêu"
                + (f" mà theo {through}." if through else ".")
            )
        elif d.term == "grain":
            out.append(
                f"Số liệu chưa chia theo {GRAIN_LABELS.get(d.asked, d.asked)} như câu hỏi nêu."
            )
        elif d.term == "member":
            dim, _, codes = d.asked.partition(" = ")
            out.append(f"Số liệu chưa lọc theo {name(dim)} = {codes} như câu hỏi nêu.")
        else:
            out.append(f"Số liệu chưa chia theo {name(d.asked)} như câu hỏi nêu.")
    return out


def feedback(departures: Sequence[Departure], names: Mapping[str, str]) -> str:
    """What the replanner is told: the answer must read what the question named."""
    return (
        "câu trả lời chưa đọc đúng phạm vi câu hỏi nêu: "
        + " ".join(said(departures, names))
        + " Đọc lại chỉ số với period đúng kỳ câu hỏi (năm, quý dương lịch không thay bằng bộ lọc"
        " năm, quý tài chính khi câu hỏi không nói tài chính), grain hoặc group_by đúng cách chia,"
        " giữ các bộ lọc đã khai; giá trị đã nêu không có dữ liệu thì nói không có, không bỏ lọc"
    )

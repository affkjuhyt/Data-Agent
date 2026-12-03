"""A figure read against the target a business note sets for it (AN-07): "46%" said with "the target
is 50%, 92% of it", the figures computed here, never by the model.

The notes say targets in words ("mục tiêu doanh thu quý 4 là 2 tỷ"), as the people who run the
space write them (notes.py). Which note sets a target for which figure is a reading, so the model
proposes the pairs; everything after is checked and computed in code (invariant 5): the target must
be written in the note as the model copied it, it is parsed with its unit word (nghìn, triệu, tỷ,
%), the figure must be a number of a dataset the turn fetched, and a target more than a hundred
times off the figure is a unit the note and the data do not share, so the pair is dropped. What is
left becomes one dataset, "So với mục tiêu", whose cells are facts the reporter tags like any other.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from services.worker_agent.agentic.notes import Note
from services.worker_agent.agentic.prompts import BOUNDARY
from services.worker_agent.agentic.workspace import Dataset, Workspace, number, plain
from services.worker_agent.llm import Gateway, ModelUnavailable

logger = logging.getLogger(__name__)

TITLE = "So với mục tiêu (theo ghi chú nghiệp vụ)"
COLUMNS = ["Chỉ tiêu", "Thực tế", "Mục tiêu", "Tỷ lệ so với mục tiêu (%)", "Chênh lệch", "Đánh giá"]
MAX_PAIRS = 6
# A target this many times off the figure (either way) is in another unit than the data.
MAX_RATIO = 100.0

PAIR = f"""# Vai trò
Bạn ghép mục tiêu trong ghi chú nghiệp vụ với số liệu đã truy vấn.

{BOUNDARY}

# Việc
Với mỗi ghi chú đặt MỤC TIÊU, chỉ tiêu, KPI, ngân sách hay mức trần cho đúng đại lượng và đúng kỳ
của một ô số trong <datasets>, trả một cặp: note (số thứ tự ghi chú), dataset (mã), row (chỉ số
dòng, từ 0), column (tên cột số), target (giá trị mục tiêu CHÉP NGUYÊN VĂN từ ghi chú, kèm đơn vị
như ghi chú viết: "2 tỷ", "100.000", "15%"), direction ("at_least" khi càng cao càng tốt hoặc là
mục tiêu cần đạt; "at_most" khi là mức trần, ngân sách không được vượt).
Không ghép khi đại lượng hay kỳ khác nhau, khi ghi chú chỉ kể một sự kiện hay một con số quá khứ,
hay khi không chắc. Không có cặp nào: {{"pairs": []}}.

Trả về JSON: {{"pairs": [{{"note": 1, "dataset": "d1", "row": 0, "column": "...", "target": "...",
"direction": "at_least"}}]}}"""


class Pair(BaseModel):
    note: int
    dataset: str
    row: int = 0
    column: str
    target: str = Field(max_length=60)
    direction: Literal["at_least", "at_most"] = "at_least"


class Pairs(BaseModel):
    pairs: list[Pair] = Field(default_factory=list)


@dataclass(frozen=True)
class Target:
    label: str
    actual: float
    target: float
    direction: str


_UNIT = {
    "nghin": 1e3,
    "ngan": 1e3,
    "k": 1e3,
    "trieu": 1e6,
    "tr": 1e6,
    "m": 1e6,
    "million": 1e6,
    "ty": 1e9,
    "b": 1e9,
    "billion": 1e9,
}
_WRITTEN = re.compile(r"^\s*([\d][\d.,\s]*\d|\d)\s*(%|[a-z]+)?", re.IGNORECASE)


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return " ".join("".join(c for c in text if unicodedata.category(c) != "Mn").split())


def _digits(text: str) -> float | None:
    """A number as Vietnamese writes it: "." groups thousands, "," is the decimal mark; a lone "."
    with other than three digits after it is a decimal point (1.5)."""
    s = text.replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{3}){2,}", s) else s.replace(",", ".")
    elif "." in s and re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def parse(written: str) -> tuple[float, bool] | None:
    """The target's value and whether it is a percentage, from the note's own words."""
    m = _WRITTEN.match(_fold(written))
    if not m:
        return None
    value = _digits(m.group(1))
    if value is None:
        return None
    unit = (m.group(2) or "").lower()
    if unit == "%":
        return value, True
    return value * _UNIT.get(unit, 1.0), False


def _row_label(ds: Dataset, row: list[object], column: str) -> str:
    keys = [str(plain(v)) for v in row if v is not None and number(v) is None]
    where = ", ".join(keys)
    return " · ".join(p for p in (ds.title, where, column) if p)


def checked(pairs: Sequence[Pair], notes: Sequence[Note], ws: Workspace) -> list[Target]:
    """The model's pairs the code can stand behind, at most one per figure."""
    out: list[Target] = []
    seen: set[tuple[str, int, str]] = set()
    for p in pairs[:MAX_PAIRS]:
        if not 1 <= p.note <= len(notes) or _fold(p.target) not in _fold(notes[p.note - 1].content):
            continue
        ds = ws.get(p.dataset)
        if ds is None or p.column not in ds.columns or not 0 <= p.row < len(ds.rows):
            continue
        key = (ds.id, p.row, p.column)
        if key in seen:
            continue
        actual = number(ds.rows[p.row][ds.columns.index(p.column)])
        parsed = parse(p.target)
        if actual is None or parsed is None or parsed[0] == 0:
            continue
        value, percent = parsed
        # A rate kept as a fraction (0.46) against a target written in percent (50%).
        if percent and abs(actual) <= 1.5 < value:
            actual *= 100
        ratio = abs(actual / value) if actual else 1.0
        if not 1 / MAX_RATIO <= ratio <= MAX_RATIO:
            continue
        seen.add(key)
        out.append(Target(_row_label(ds, ds.rows[p.row], p.column), actual, value, p.direction))
    return out


def dataset(found: Sequence[Target], ws: Workspace, unit: str | None) -> Dataset | None:
    if not found:
        return None
    rows: list[list[object]] = []
    for t in found:
        share = round(t.actual / t.target * 100, 1)
        met = t.actual >= t.target if t.direction == "at_least" else t.actual <= t.target
        verdict = (
            ("Đạt mục tiêu" if met else "Chưa đạt mục tiêu")
            if t.direction == "at_least"
            else ("Trong mức trần" if met else "Vượt mức trần")
        )
        rows.append([t.label, t.actual, t.target, share, round(t.actual - t.target, 4), verdict])
    # One unit holds for a whole dataset, and the share is a percentage: the figures' unit goes in
    # their columns' names instead, or "109,0 USD" was shown for the share.
    columns = list(COLUMNS)
    if unit:
        for i in (1, 2, 4):
            columns[i] = f"{columns[i]} ({unit})"
    return ws.add(
        title=TITLE,
        columns=columns,
        rows=rows,
        trust="derived",
        tool="compare_targets",
        unit=None,
        code=(
            "Tỷ lệ so với mục tiêu = Thực tế / Mục tiêu * 100; Chênh lệch = Thực tế - Mục tiêu; "
            "mục tiêu lấy nguyên văn từ ghi chú nghiệp vụ của Data Space."
        ),
    )


def worth_asking(notes: Sequence[Note], ws: Workspace) -> bool:
    """Only notes that hold a number can set a target, and only fetched numbers can meet one."""
    return any(re.search(r"\d", n.content) for n in notes) and any(
        ds.tool != "compare_targets" and ds.rows for ds in ws.datasets.values()
    )


async def compare(
    model: Gateway, notes: Sequence[Note], ws: Workspace, question: str
) -> Dataset | None:
    """The dataset of the figures read against their targets, or None (no note sets one, the
    model is down, nothing survived the checks). Never fails the turn."""
    if not worth_asking(notes, ws):
        return None
    listed = "\n".join(f"{i}. {' '.join(n.content.split())}" for i, n in enumerate(notes, 1))
    user = f"<question>\n{question}\n</question>\n\n<business_notes>\n{listed}\n</business_notes>\n\n<datasets>\n{ws.summary()}\n</datasets>"
    try:
        reply = await model.json_chat("planner", PAIR, user, Pairs, max_tokens=600)
    except ModelUnavailable:
        return None
    except Exception:
        logger.exception("targets: the pairs were not read")
        return None
    found = checked(reply.content.pairs, notes, ws)
    units = {ws.datasets[p.dataset].unit for p in reply.content.pairs if p.dataset in ws.datasets}
    return dataset(found, ws, units.pop() if len(units) == 1 else None)

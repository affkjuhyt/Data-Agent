"""A figure read against the target a business note sets (worker_agent/agentic/targets.py): the
model only pairs a note with a figure; the code checks the pair and computes the comparison."""

from __future__ import annotations

import datetime
from typing import Any

import pytest

from services.worker_agent.agentic import targets, verify
from services.worker_agent.agentic.notes import Note
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.llm import ModelUnavailable, Reply

pytestmark = pytest.mark.unit

NOW = datetime.datetime(2026, 12, 3, tzinfo=datetime.UTC)


def _n(content: str) -> Note:
    return Note("decision", content, "data_space", NOW)


def _ws() -> Workspace:
    ws = Workspace()
    ws.add(
        title="Doanh thu theo quý",
        columns=["Quý", "Doanh thu"],
        rows=[["Q3/2026", 1_800_000_000], ["Q4/2026", 1_840_000_000]],
        trust="certified",
        tool="query_metric",
        unit="VND",
    )
    ws.add(
        title="Tỷ lệ hoàn hàng",
        columns=["Tháng", "Tỷ lệ"],
        rows=[["11/2026", 0.046]],
        trust="certified",
        tool="query_metric",
    )
    return ws


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        ("2 tỷ", (2e9, False)),
        ("2,5 tỷ", (2.5e9, False)),
        ("1.500.000.000 đ", (1.5e9, False)),
        ("100.000", (100_000.0, False)),
        ("15 triệu USD", (15e6, False)),
        ("5%", (5.0, True)),
        ("1.5", (1.5, False)),
        ("không có số", None),
    ],
)
def test_a_target_is_read_with_its_unit_word(
    written: str, expected: tuple[float, bool] | None
) -> None:
    assert targets.parse(written) == expected


def test_a_pair_stands_only_when_the_note_writes_it_and_the_units_meet() -> None:
    notes = [
        _n("Mục tiêu doanh thu quý 4/2026 là 2 tỷ"),
        _n("Tỷ lệ hoàn hàng không được vượt 5%"),
        _n("Mục tiêu doanh thu quý 3/2026 là 2 triệu"),
    ]
    pairs = [
        targets.Pair(note=1, dataset="d1", row=1, column="Doanh thu", target="2 tỷ"),
        # The model wrote a target the note does not hold.
        targets.Pair(note=1, dataset="d1", row=0, column="Doanh thu", target="1,9 tỷ"),
        # A fraction against a percentage, a ceiling.
        targets.Pair(note=2, dataset="d2", row=0, column="Tỷ lệ", target="5%", direction="at_most"),
        # 2 triệu against 1,8 tỷ: not the data's unit.
        targets.Pair(note=3, dataset="d1", row=0, column="Doanh thu", target="2 triệu"),
        # A column, a dataset or a note that does not exist.
        targets.Pair(note=9, dataset="d1", row=0, column="Doanh thu", target="2 tỷ"),
        targets.Pair(note=1, dataset="d7", row=0, column="Doanh thu", target="2 tỷ"),
    ]
    found = targets.checked(pairs, notes, _ws())
    assert [(t.actual, t.target, t.direction) for t in found] == [
        (1_840_000_000, 2e9, "at_least"),
        (pytest.approx(4.6), 5.0, "at_most"),
    ]
    assert found[0].label == "Doanh thu theo quý · Q4/2026 · Doanh thu"


def test_the_comparison_is_a_dataset_whose_cells_the_answer_may_tag() -> None:
    ws = _ws()
    found = [
        targets.Target("Doanh thu Q4", 1_840_000_000, 2e9, "at_least"),
        targets.Target("Hoàn hàng 11/2026", 4.6, 5.0, "at_most"),
    ]
    ds = targets.dataset(found, ws, "VND")
    assert ds is not None and ds.title == targets.TITLE
    assert ds.unit is None
    assert ds.columns[1:5] == [
        "Thực tế (VND)",
        "Mục tiêu (VND)",
        "Tỷ lệ so với mục tiêu (%)",
        "Chênh lệch (VND)",
    ]
    assert ds.rows[0][3:] == [92.0, -160_000_000, "Chưa đạt mục tiêu"]
    assert ds.rows[1][3:] == [92.0, pytest.approx(-0.4), "Trong mức trần"]
    tagged = {f.value for f in verify.facts(ws).values()}
    assert {2e9, 92.0} <= tagged
    assert targets.dataset([], ws, None) is None


class _Model:
    def __init__(self, pairs: list[dict[str, Any]] | Exception) -> None:
        self.pairs = pairs
        self.calls = 0

    async def json_chat(self, role: str, system: str, user: str, output: Any, **_: Any) -> Any:
        self.calls += 1
        if isinstance(self.pairs, Exception):
            raise self.pairs
        return Reply(output.model_validate({"pairs": self.pairs}), "planner", 10, 5)


async def test_compare_asks_only_when_a_note_holds_a_number_and_never_fails_the_turn() -> None:
    pair = {"note": 1, "dataset": "d1", "row": 1, "column": "Doanh thu", "target": "2 tỷ"}
    ws = _ws()
    model = _Model([pair])
    ds = await targets.compare(model, [_n("Mục tiêu quý 4/2026 là 2 tỷ")], ws, "Doanh thu Q4?")  # type: ignore[arg-type]
    assert ds is not None and ds.rows[0][5] == "Chưa đạt mục tiêu"
    # A second call does not read its own comparison as a figure to compare.
    words_only = _Model([pair])
    assert await targets.compare(words_only, [_n("Mùa cao điểm là cuối năm")], _ws(), "?") is None  # type: ignore[arg-type]
    assert words_only.calls == 0
    down = _Model(ModelUnavailable("no model"))
    assert await targets.compare(down, [_n("Mục tiêu là 2 tỷ")], _ws(), "?") is None  # type: ignore[arg-type]

"""DA-02: group_by_meaning labels the distinct values of a text column, never rows, into the groups
asked or "Khác"; code sums only what adds up; the mapping is shown; both are exploratory."""

from __future__ import annotations

import datetime
import json
import types
import uuid
from typing import Any, ClassVar

import pytest

from services.worker_agent.agentic import specialists
from services.worker_agent.agentic.tools import TOOLS
from services.worker_agent.agentic.tools.base import ToolContext
from services.worker_agent.agentic.tools.meaning import (
    MAX_VALUES,
    OTHER,
    GroupByMeaning,
    GroupByMeaningArgs,
)
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.llm import ModelUnavailable, Reply

from .turn_modules import turn

pytestmark = [pytest.mark.unit, pytest.mark.req("DA-02")]


class Model:
    """Answers each call with `labels(values)`; records the values each call was shown."""

    def __init__(self, labels: Any) -> None:
        self.labels = labels
        self.shown: list[list[str]] = []

    async def json_chat(self, role: str, system: str, user: str, output: Any, **_: Any) -> Any:
        values = json.loads(user.split("<values>\n", 1)[1].split("\n</values>", 1)[0])
        self.shown.append(values)
        return Reply(output.model_validate({"labels": self.labels(values)}), "planner", 10, 5)


def _ctx(ws: Workspace, model: Any) -> ToolContext:
    return ToolContext(
        org_id=uuid.uuid4(),
        space_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        question_id=uuid.uuid4(),
        question="Doanh thu món chay so với món có thịt",
        today=datetime.date(2026, 12, 12),
        as_of=None,
        purpose=None,
        layer=types.SimpleNamespace(),  # type: ignore[arg-type]
        model=model,
        ws=ws,
    )


MEAT = {"Phở bò tái", "Bún chả"}
VEG = {"Đậu sốt cà", "Rau muống xào"}


def _by_name(values: list[str]) -> list[dict[str, str]]:
    return [
        {"value": v, "group": "Món có thịt" if v in MEAT else "Món chay" if v in VEG else OTHER}
        for v in values
    ]


def _kept_veg(values: list[str]) -> list[dict[str, str]]:
    return [{"value": v, "group": "Giữ" if v in VEG else OTHER} for v in values]


def _menu(ws: Workspace, **kw: Any) -> str:
    return ws.add(
        title="Doanh thu và tỷ lệ huỷ theo tháng và món",
        columns=["Tháng", "Món", "Doanh thu", "Tỷ lệ huỷ"],
        rows=[
            ["2026-01", "Phở bò tái", 100, 2.0],
            ["2026-01", "Đậu sốt cà", 40, 1.0],
            ["2026-01", "Bún chả", 60, 3.0],
            ["2026-02", "Phở bò tái", 120, 2.5],
            ["2026-02", "Rau muống xào", 30, 0.5],
            ["2026-02", "Trà đá", 5, 0.0],
        ],
        trust="certified",
        unit="nghìn đồng",
        units={"Tỷ lệ huỷ": "%"},
        **kw,
    ).id


async def test_values_are_labelled_once_each_and_only_additive_columns_are_summed() -> None:
    ws = Workspace()
    d = _menu(ws)
    model = Model(_by_name)
    result = await GroupByMeaning().run(
        _ctx(ws, model),
        GroupByMeaningArgs(dataset=d, column="Món", groups=["Món chay", "Món có thịt"]),
    )
    assert result.ok, result.observation
    # The model saw each distinct name once, not the six rows.
    assert sorted(model.shown[0]) == sorted(
        {"Phở bò tái", "Đậu sốt cà", "Bún chả", "Rau muống xào", "Trà đá"}
    )
    mapping, totals = (ws.get(i) for i in result.datasets)
    assert mapping is not None and totals is not None
    assert dict(mapping.rows) == {
        "Phở bò tái": "Món có thịt",
        "Đậu sốt cà": "Món chay",
        "Bún chả": "Món có thịt",
        "Rau muống xào": "Món chay",
        "Trà đá": OTHER,
    }
    # The month cut is kept; a rate is not summed across dishes, and the observation says so.
    assert totals.columns == ["Tháng", "Nhóm", "Doanh thu"]
    assert totals.rows == [
        ["2026-01", "Món chay", 40.0],
        ["2026-01", "Món có thịt", 160.0],
        ["2026-02", "Món chay", 30.0],
        ["2026-02", "Món có thịt", 120.0],
        ["2026-02", OTHER, 5.0],
    ]
    assert "Tỷ lệ huỷ" in result.observation and "không cộng được" in result.observation
    assert {mapping.trust, totals.trust} == {"exploratory"}
    assert totals.unit_of("Doanh thu") == "nghìn đồng"


async def test_an_invented_value_a_group_not_asked_and_a_value_given_two_groups_are_other() -> None:
    ws = Workspace()
    d = _menu(ws)

    def sloppy(values: list[str]) -> list[dict[str, str]]:
        return [
            {"value": "Cơm tấm", "group": "Món có thịt"},  # not in the column
            {"value": "Phở bò tái", "group": "món có thịt"},  # case differs: still the group
            {"value": "Bún chả", "group": "Món nướng"},  # not a group asked
            {"value": "Đậu sốt cà", "group": "Món chay"},
            {"value": "Đậu sốt cà", "group": "Món có thịt"},  # two answers: none
            # "Rau muống xào" and "Trà đá" left out
        ]

    result = await GroupByMeaning().run(
        _ctx(ws, Model(sloppy)),
        GroupByMeaningArgs(dataset=d, column="Món", groups=["Món chay", "Món có thịt"]),
    )
    mapping = ws.get(result.datasets[0])
    assert mapping is not None
    assert dict(mapping.rows) == {
        "Phở bò tái": "Món có thịt",
        "Đậu sốt cà": OTHER,
        "Bún chả": OTHER,
        "Rau muống xào": OTHER,
        "Trà đá": OTHER,
    }


@pytest.mark.parametrize(
    ("args", "failure"),
    [
        ({"dataset": "d9", "column": "Món", "groups": ["a", "b"]}, "arguments"),
        ({"dataset": "d1", "column": "Doanh thu", "groups": ["a", "b"]}, "arguments"),
        ({"dataset": "d1", "column": "Món", "groups": ["a", OTHER]}, "arguments"),
    ],
)
async def test_wrong_arguments_are_said(args: dict[str, Any], failure: str) -> None:
    ws = Workspace()
    _menu(ws)
    result = await GroupByMeaning().run(_ctx(ws, Model(_by_name)), GroupByMeaningArgs(**args))
    assert not result.ok and result.failure == failure


async def test_too_many_values_are_refused_before_the_model_and_a_silent_model_is_transient() -> (
    None
):
    ws = Workspace()
    many = ws.add(
        title="t",
        columns=["Tên", "Số"],
        rows=[[f"Món {i}", i] for i in range(MAX_VALUES + 1)],
        trust="exploratory",
    ).id
    model = Model(_by_name)
    result = await GroupByMeaning().run(
        _ctx(ws, model), GroupByMeaningArgs(dataset=many, column="Tên", groups=["a", "b"])
    )
    assert not result.ok and result.failure == "logic" and model.shown == []

    class Down:
        async def json_chat(self, *_a: Any, **_k: Any) -> Any:
            raise ModelUnavailable("down")

    d = _menu(ws)
    result = await GroupByMeaning().run(
        _ctx(ws, Down()), GroupByMeaningArgs(dataset=d, column="Món", groups=["a", "b"])
    )
    assert not result.ok and result.failure == "transient"


def test_it_is_offered_to_the_planner_and_the_numbers_specialist() -> None:
    assert "group_by_meaning" in TOOLS
    assert "group_by_meaning" in specialists.NUMBERS.tool_names


async def test_an_answer_that_uses_the_groups_says_a_model_made_them() -> None:
    from services.worker_agent.agentic import engine
    from services.worker_agent.agentic import plan as p

    ws = Workspace()
    d = _menu(ws)
    result = await GroupByMeaning().run(
        _ctx(ws, Model(_by_name)),
        GroupByMeaningArgs(dataset=d, column="Món", groups=["Món chay", "Món có thịt"]),
    )
    mapping, totals = result.datasets
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=ws, question=""),  # type: ignore[arg-type]
        plan=p.Plan(
            goal="g",
            steps=[p.PlanStep(id="s1", tool="group_by_meaning", instruction="a", status="done")],
        ),
    )
    state.composition = [{"type": "chart", "id": "b1", "dataset": totals}]
    turn._append_caveats(state)
    [caveat] = state.composition[-1]["items"]
    assert "nhóm do mô hình xếp theo nghĩa" in caveat
    assert ws.get(mapping).title in caveat  # type: ignore[union-attr]


@pytest.mark.req("DA-07")
async def test_filter_by_meaning_keeps_rows_and_names_what_it_kept() -> None:
    from services.worker_agent.agentic.tools.meaning import FilterByMeaning, FilterByMeaningArgs

    ws = Workspace()
    d = _menu(ws)
    model = Model(
        lambda values: [{"value": v, "group": "giữ" if v in VEG else OTHER} for v in values]
    )
    result = await FilterByMeaning().run(
        _ctx(ws, model), FilterByMeaningArgs(dataset=d, column="Món", keep="món chay")
    )
    assert result.ok, result.observation
    chosen, filtered, _totals = (ws.get(i) for i in result.datasets)
    assert chosen is not None and filtered is not None
    # Every column kept, a rate too: the filtered rows are kept or dropped, not added up.
    assert filtered.columns == ["Tháng", "Món", "Doanh thu", "Tỷ lệ huỷ"]
    assert filtered.rows == [
        ["2026-01", "Đậu sốt cà", 40, 1.0],
        ["2026-02", "Rau muống xào", 30, 0.5],
    ]
    assert filtered.trust == "exploratory" and filtered.unit_of("Tỷ lệ huỷ") == "%"
    assert '["Đậu sốt cà", "Rau muống xào"]' in result.observation
    assert result.detail["kept"] == 2 and result.detail["values"] == 5


@pytest.mark.req("DA-07")
async def test_filter_by_meaning_with_nothing_kept_says_so_and_an_answer_names_the_pick() -> None:
    from services.worker_agent.agentic import engine
    from services.worker_agent.agentic import plan as p
    from services.worker_agent.agentic.tools.meaning import FilterByMeaning, FilterByMeaningArgs

    ws = Workspace()
    d = _menu(ws)
    none = await FilterByMeaning().run(
        _ctx(ws, Model(lambda values: [])),
        FilterByMeaningArgs(dataset=d, column="Món", keep="hải sản"),
    )
    assert none.ok and none.detail["kept"] == 0 and "Không giá trị nào" in none.observation
    kept = await FilterByMeaning().run(
        _ctx(ws, Model(_kept_veg)),
        # Written as a list of words, as the planner did on DS-AW: still one meaning to keep.
        FilterByMeaningArgs(dataset=d, column="Món", keep="Đậu, Rau, chay"),
    )
    # A certified read filtered on the kept members afterwards: the pick is still the model's.
    read = ws.add(
        title="Doanh thu theo tháng",
        columns=["Tháng", "Doanh thu"],
        rows=[["2026-01", 40]],
        trust="certified",
    )
    state = engine.State(
        event=types.SimpleNamespace(),  # type: ignore[arg-type]
        question_id=uuid.uuid4(),
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ctx=types.SimpleNamespace(ws=ws, question=""),  # type: ignore[arg-type]
        plan=p.Plan(
            goal="g", steps=[p.PlanStep(id="s1", tool="filter_by_meaning", instruction="a")]
        ),
    )
    state.composition = [{"type": "chart", "id": "b1", "dataset": read.id}]
    turn._append_caveats(state)
    caveats = state.composition[-1]["items"]
    mapping = ws.get(kept.datasets[0])
    assert mapping is not None
    assert any(
        "Đậu, Rau, chay" in c and mapping.title in c and "do mô hình chọn" in c for c in caveats
    )
    assert kept.detail["kept"] == 2
    assert "filter_by_meaning" in TOOLS and "filter_by_meaning" in specialists.NUMBERS.tool_names


@pytest.mark.req("DA-08")
async def test_match_by_meaning_joins_on_exact_and_model_pairs_and_keeps_the_unmatched() -> None:
    from services.worker_agent.agentic.tools.meaning import MatchByMeaning, MatchByMeaningArgs

    ws = Workspace()
    targets = ws.add(
        title="Chỉ tiêu",
        columns=["Vùng", "Chỉ tiêu"],
        rows=[["Miền Bắc", 100], ["miền nam ", 80], ["Tây Nguyên", 10], ["Hải ngoại", 5]],
        trust="exploratory",
        unit="tỷ đồng",
    ).id
    actual = ws.add(
        title="Doanh thu",
        columns=["Vùng", "Doanh thu"],
        rows=[["North", 90], ["Miền Nam", 85], ["Central Highlands", 12]],
        trust="certified",
        unit="tỷ đồng",
    ).id

    class Matcher:
        shown: ClassVar[list[str]] = []

        async def json_chat(self, role: str, system: str, user: str, output: Any, **_: Any) -> Any:
            left = json.loads(user.split("<left>\n", 1)[1].split("\n</left>", 1)[0])
            Matcher.shown = left
            pairs = [
                {"left": "Miền Bắc", "right": "North"},
                {"left": "Tây Nguyên", "right": "Central Highlands"},
                {"left": "Hải ngoại", "right": "Overseas"},  # not on the right: no match
            ]
            return Reply(output.model_validate({"pairs": pairs}), "planner", 10, 5)

    result = await MatchByMeaning().run(
        _ctx(ws, Matcher()),
        MatchByMeaningArgs(left=targets, left_column="Vùng", right=actual, right_column="Vùng"),
    )
    assert result.ok, result.observation
    # "miền nam " matched by code (case and spaces aside); the model saw only the rest.
    assert sorted(Matcher.shown) == ["Hải ngoại", "Miền Bắc", "Tây Nguyên"]
    mapping, joined = (ws.get(i) for i in result.datasets)
    assert mapping is not None and joined is not None
    assert mapping.rows == [
        ["Miền Bắc", "North", "mô hình"],
        ["miền nam ", "Miền Nam", "trùng chữ"],
        ["Tây Nguyên", "Central Highlands", "mô hình"],
        ["Hải ngoại", None, "không khớp"],
    ]
    assert joined.columns == ["Vùng", "Chỉ tiêu", "Doanh thu"]
    assert joined.rows == [
        ["Miền Bắc", 100, 90],
        ["miền nam ", 80, 85],
        ["Tây Nguyên", 10, 12],
        ["Hải ngoại", 5, None],
    ]
    assert joined.trust == "exploratory" and not joined.adds_up("Chỉ tiêu")
    assert (result.detail["exact"], result.detail["by_model"], result.detail["unmatched"]) == (
        1,
        2,
        1,
    )
    assert "match_by_meaning" in TOOLS and "match_by_meaning" in specialists.NUMBERS.tool_names


@pytest.mark.req("DA-07")
async def test_filter_by_meaning_sums_the_kept_members_by_the_other_cuts() -> None:
    """Revenue by month of the vegetarian dishes from one dataset cut by dish and month: no list of
    members to copy into another query (the planner invented them on DS-AW)."""
    from services.worker_agent.agentic.tools.meaning import FilterByMeaning, FilterByMeaningArgs

    ws = Workspace()
    d = _menu(ws)
    result = await FilterByMeaning().run(
        _ctx(ws, Model(_kept_veg)), FilterByMeaningArgs(dataset=d, column="Món", keep="món chay")
    )
    totals = ws.get(result.detail["dataset"])
    assert totals is not None and totals.id == result.datasets[-1]
    # The rate is not summed across dishes; the month cut is kept.
    assert totals.columns == ["Tháng", "Doanh thu"]
    assert totals.rows == [["2026-01", 40.0], ["2026-02", 30.0]]
    assert f"dùng {totals.id} để trả lời" in result.observation

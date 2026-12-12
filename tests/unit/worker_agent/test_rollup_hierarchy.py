"""DA-11: a metric added up a dimension's parent-child tree, by arithmetic: the tree's signs
(+, -, ~ left out), each node's formula, a node asked by name, and no roll-up of a metric whose
values do not add up."""

from __future__ import annotations

import datetime
import types
import uuid
from typing import Any

import pytest

from services.worker_agent.agentic import specialists
from services.worker_agent.agentic.tools import TOOLS
from services.worker_agent.agentic.tools import hierarchy as h
from services.worker_agent.agentic.tools.base import ToolContext, ToolResult
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.semantic import compiler as c

pytestmark = [pytest.mark.unit, pytest.mark.req("DA-11")]

ACCOUNTS = uuid.uuid4()
ENTITY = uuid.uuid4()
DIM = c.Dimension(uuid.uuid4(), "tai_khoan", "Tài khoản", "account_description", ENTITY)
# An income statement as AdventureWorks writes it: figures on the leaves, signs on the rows.
TREE = [
    # key, parent, label, operator
    [47, None, "Net Income", "+"],
    [48, 47, "Operating Profit", "+"],
    [49, 48, "Gross Margin", "+"],
    [50, 49, "Net Sales", "+"],
    [55, 49, "Total Cost of Sales", "-"],
    [58, 48, "Operating Expenses", "-"],
    [60, 58, "Salaries", "+"],
    [61, 58, "Travel", "+"],
    [94, 47, "Taxes", "-"],
    [95, None, "Statistical Accounts", "~"],
    [96, 95, "Headcount", "~"],
]
FIGURES = {
    "Net Sales": 1000.0,
    "Total Cost of Sales": 600.0,
    "Salaries": 150.0,
    "Travel": 50.0,
    "Taxes": 40.0,
    "Headcount": 300.0,
}


def _ctx(ws: Workspace) -> ToolContext:
    layer = types.SimpleNamespace(
        layer=types.SimpleNamespace(
            dimensions={"tai_khoan": DIM},
            entity_tables={ENTITY: c.Table(ACCOUNTS, "public", "dim_account")},
            joins=(c.Join(ACCOUNTS, ("parent_account_key",), ACCOUNTS, ("account_key",)),),
        ),
        datasets={},
        restricted_columns={},
    )
    return ToolContext(
        org_id=uuid.uuid4(),
        space_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        question_id=uuid.uuid4(),
        question="Net Income năm 2013",
        today=datetime.date(2026, 12, 13),
        as_of=None,
        purpose=None,
        layer=layer,  # type: ignore[arg-type]
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ws=ws,
    )


@pytest.fixture
def warehouse(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"reading": {"additivity": "full"}, "figures": dict(FIGURES)}

    async def read_metric(self: Any, ctx: ToolContext, args: Any) -> ToolResult:
        state["args"] = args
        ds = ctx.ws.add(
            title="Số tài chính thực tế theo Tài khoản",
            columns=["Tài khoản", "Số tài chính thực tế"],
            rows=[[k, v] for k, v in state["figures"].items()],
            trust="certified",
            unit="USD",
            reading=state["reading"],
        )
        return ToolResult(True, ds.preview(), [ds.id])

    async def read_tree(*_a: Any, **_k: Any) -> Any:
        return [list(r) for r in state.get("tree", TREE)], ["operator"]

    async def by_key(*_a: Any, **_k: Any) -> Any:
        if "own" in state:
            return state["own"], ["run-2"]
        key = {r[2]: r[0] for r in TREE}
        return {key[label]: v for label, v in state["figures"].items()}, ["run-2"]

    monkeypatch.setattr(h.QueryMetric, "run", read_metric)
    monkeypatch.setattr(h, "_read_tree", read_tree)
    monkeypatch.setattr(h, "_by_key", by_key)
    return state


def _rows(ws: Workspace, result: ToolResult) -> dict[str, list[Any]]:
    ds = ws.get(result.datasets[0])
    assert ds is not None
    return {r[1]: r for r in ds.rows}


async def test_a_node_above_the_leaves_is_added_up_with_the_trees_signs(
    warehouse: dict[str, Any],
) -> None:
    ws = Workspace()
    result = await h.RollupHierarchy().run(
        _ctx(ws),
        h.RollupArgs(
            metric="TAI_CHINH", dimension="tai_khoan", period="2013", node="Net Income", depth=3
        ),
    )
    assert result.ok, result.observation
    # Read by the dimension, as the asker, with the period asked.
    assert warehouse["args"].group_by == ["tai_khoan"] and warehouse["args"].period == "2013"
    rows = _rows(ws, result)
    # Gross Margin = 1000 - 600; Operating Expenses = 150 + 50; Operating Profit = 400 - 200;
    # Net Income = 200 - 40.
    assert rows["Gross Margin"][4] == 400
    assert rows["Operating Expenses"][4] == 200
    assert rows["Operating Profit"][4] == 200
    assert rows["Net Income"][0] == 0 and rows["Net Income"][4] == 160
    assert rows["Net Income"][5] == "Net Income = Operating Profit - Taxes"
    assert rows["Gross Margin"][5] == "Gross Margin = Net Sales - Total Cost of Sales"
    assert rows["Salaries"][3] == 150 and rows["Salaries"][5] == "số ghi trực tiếp"
    # A total at several levels does not add down its column.
    out = ws.get(result.datasets[0])
    assert out is not None and not out.adds_up("Tổng cộng dồn") and out.trust == "derived"
    # The read by label was a gate, not the answer: only the roll-up is left to draw.
    assert list(ws.datasets) == [out.id]
    assert result.detail["signed"] is True


async def test_the_roots_and_a_branch_left_out_by_tilde(warehouse: dict[str, Any]) -> None:
    ws = Workspace()
    result = await h.RollupHierarchy().run(
        _ctx(ws), h.RollupArgs(metric="TAI_CHINH", dimension="Tài khoản", depth=1)
    )
    rows = _rows(ws, result)
    assert set(rows) == {
        "Net Income",
        "Operating Profit",
        "Taxes",
        "Statistical Accounts",
        "Headcount",
    }
    # "~" (a statistic, not money) is shown with its own figure but never added to its parent.
    assert rows["Statistical Accounts"][4] == 0 and rows["Headcount"][4] == 300


async def test_wrong_asks_are_said(warehouse: dict[str, Any]) -> None:
    ws = Workspace()
    none = await h.RollupHierarchy().run(
        _ctx(ws), h.RollupArgs(metric="TAI_CHINH", dimension="vung")
    )
    assert (
        not none.ok and none.failure == "arguments" and "tai_khoan (Tài khoản)" in none.observation
    )
    missing = await h.RollupHierarchy().run(
        _ctx(ws), h.RollupArgs(metric="TAI_CHINH", dimension="tai_khoan", node="Expenses")
    )
    assert not missing.ok and "Operating Expenses" in missing.observation
    warehouse["reading"] = {"additivity": "none"}
    ratio = await h.RollupHierarchy().run(
        _ctx(ws), h.RollupArgs(metric="BIEN", dimension="tai_khoan")
    )
    assert not ratio.ok and "không cộng được" in ratio.observation


def test_signs_come_from_the_values_not_a_name() -> None:
    rows = [[1, None, "A", "+", "Ghi chú"], [2, 1, "B", "-", "x"]]
    assert h._signs(rows, ["note_one", "note_two"]) == {1: "+", 2: "-"}
    plain = [[1, None, "A", "+"], [2, 1, "B", "+"]]
    # A column of "+" alone changes nothing: no signs.
    assert h._signs(plain, ["operator"]) is None


def test_it_is_offered_to_the_planner_and_the_numbers_specialist() -> None:
    assert "rollup_hierarchy" in TOOLS and "rollup_hierarchy" in specialists.NUMBERS.tool_names


async def test_two_nodes_of_one_name_keep_their_own_figures(warehouse: dict[str, Any]) -> None:
    """AdventureWorks has "Other Assets" under the assets and under depreciation: read by name the
    two were one row and the depreciation's figure was lost from operating expenses."""
    warehouse["tree"] = [
        [1, None, "Expenses", "+"],
        [2, 1, "Depreciation", "+"],
        [3, 2, "Other Assets", "+"],
        [10, None, "Assets", "+"],
        [11, 10, "Other Assets", "+"],
    ]
    warehouse["own"] = {3: 52.5, 11: 276.0}
    ws = Workspace()
    result = await h.RollupHierarchy().run(
        _ctx(ws), h.RollupArgs(metric="TAI_CHINH", dimension="tai_khoan", node="Expenses")
    )
    rows = _rows(ws, result)
    assert rows["Expenses"][4] == 52.5 and rows["Depreciation"][4] == 52.5
    assets = await h.RollupHierarchy().run(
        _ctx(Workspace()), h.RollupArgs(metric="TAI_CHINH", dimension="tai_khoan", node="Assets")
    )
    assert assets.ok and "run-2" in (ws.get(result.datasets[0]).query_run_ids)  # type: ignore[union-attr]


def test_a_key_is_one_node_whatever_its_type() -> None:
    assert h._key(47) == h._key("47") == h._key(47.0) == 47
    assert h._key("A-1") == "A-1"

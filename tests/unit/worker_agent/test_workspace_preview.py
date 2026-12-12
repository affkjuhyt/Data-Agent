"""DA-04: what the model is shown of a dataset longer than its first rows: whose the extremes are,
how many distinct values each text column has, and its last rows."""

from __future__ import annotations

import json

import pytest

from services.worker_agent.agentic.workspace import PREVIEW_ROWS, TAIL_ROWS, Workspace

pytestmark = [pytest.mark.unit, pytest.mark.req("DA-04")]


def test_a_long_dataset_names_its_extremes_and_shows_its_last_rows() -> None:
    ws = Workspace()
    # Ranked from the top: the lowest product is the last row, past the head the model reads.
    rows = [[f"SP{i:02d}", "Xe đạp" if i % 2 else "Phụ kiện", 1000 - i * 10] for i in range(40)]
    ds = ws.add(
        title="Doanh thu theo sản phẩm",
        columns=["Sản phẩm", "Nhóm", "Doanh thu"],
        rows=rows,
        trust="certified",
    )
    seen = json.loads(ds.preview())
    assert len(seen["rows"]) == PREVIEW_ROWS and seen["row_count"] == 40
    assert seen["stats"]["Doanh thu"] == {
        "min": 610,
        "max": 1000,
        "sum": sum(r[2] for r in rows),
        "min_at": "SP39",
        "max_at": "SP00",
    }
    assert seen["distinct"] == {"Sản phẩm": 40, "Nhóm": 2}
    assert [r["Sản phẩm"] for r in seen["last_rows"]] == ["SP37", "SP38", "SP39"]
    assert len(seen["last_rows"]) == TAIL_ROWS


def test_a_short_dataset_is_shown_as_before() -> None:
    ws = Workspace()
    ds = ws.add(
        title="t",
        columns=["Vùng", "Doanh thu"],
        rows=[["Bắc", 1], ["Nam", 2]],
        trust="certified",
    )
    seen = json.loads(ds.preview())
    assert set(seen) == {
        "dataset",
        "title",
        "trust",
        "unit",
        "row_count",
        "truncated",
        "columns",
        "rows",
        "stats",
    }
    assert seen["stats"] == {"Doanh thu": {"min": 1, "max": 2, "sum": 3}}

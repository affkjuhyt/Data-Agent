"""explore_sql's tables: the ones the planner names, else the question's words, else a small space
whole (DS-TLC 02/12/2026: "Trung vị quãng đường…" linked no table and the agent gave up)."""

from __future__ import annotations

import uuid
from dataclasses import replace

import pytest

from services.worker_agent.sqlgen.schema import Col, Fk, Schema, Tbl, absent_tables, link_named

pytestmark = [pytest.mark.unit]


def _tbl(name: str, label: str, *cols: str) -> Tbl:
    return Tbl(uuid.uuid4(), "public", name, label, tuple(Col(c, c, "number") for c in cols))


YELLOW = _tbl("yellow_trip", "Chuyến taxi vàng", "trip_distance", "pu_location_id")
ZONE = _tbl("taxi_zone", "Khu vực", "location_id", "borough")
GREEN = _tbl("green_trip", "Chuyến taxi xanh", "trip_distance")
SCHEMA = Schema(
    [YELLOW, ZONE, GREEN],
    [Fk(YELLOW.dataset_id, ("pu_location_id",), ZONE.dataset_id, ("location_id",))],
)


def test_the_tables_the_planner_names_are_linked_with_their_joins() -> None:
    linked = link_named("trung vị quãng đường", SCHEMA, ["public.yellow_trip", "TAXI_ZONE"])
    assert [t.name for t in linked.tables] == ["yellow_trip", "taxi_zone"]
    assert len(linked.fks) == 1


def test_a_small_space_is_shown_whole_when_no_word_links_a_table() -> None:
    linked = link_named("Trung vị quãng đường tháng 1/2024", SCHEMA, [])
    assert {t.name for t in linked.tables} == {"yellow_trip", "taxi_zone", "green_trip"}
    # A name that is no table of the space falls back the same way, never invents one.
    assert len(link_named("x", SCHEMA, ["public.uber"]).tables) == 3


def test_a_large_space_is_not_shown_whole() -> None:
    big = Schema([_tbl(f"t{i}", f"bảng {i}", "a") for i in range(9)])
    assert link_named("Trung vị quãng đường", big, []).tables == []


def test_a_loaded_copy_is_named_as_its_source_table() -> None:
    copy = replace(_tbl("ingest_t_01a2", "Đơn hàng", "x"), loaded_from="shop.t")
    schema = Schema([_tbl("ingest_customers_01a2", "customers", "id"), copy])
    assert link_named("Đếm số dòng", schema, ["shop.t"]).tables == [copy]
    assert absent_tables("Bảng shop.t có bao nhiêu dòng?", "", ["shop.t"], schema) == []


@pytest.mark.parametrize(
    ("asked", "step", "names", "absent"),
    [
        # The planner names it, or only repeats the asker's words.
        ("Bảng shop.t có bao nhiêu dòng?", "Đếm số dòng", ["shop.t"], ["shop.t"]),
        ("Bảng Shop.T có bao nhiêu dòng?", "Đếm số dòng bảng Shop.T", [], ["shop.t"]),
        # A name only the planner came up with, and a step on another table than the absent one.
        ("Trung vị quãng đường", "Trung vị", ["public.uber"], []),
        ("So bảng shop.t với public.taxi_zone", "Đếm khu vực", ["public.taxi_zone"], []),
        ("Bảng myshop.t2 có gì?", "Đọc", ["shop.t"], ["myshop.t2"]),
        # The planner may not put another table in its place, nor the same name of another schema.
        ("Bảng shop.t có bao nhiêu dòng?", "Đếm", ["public.taxi_zone"], ["shop.t"]),
        ("Bảng hr.taxi_zone có gì?", "Đọc", ["hr.taxi_zone"], ["hr.taxi_zone"]),
        # A document's table and a file are not tables of a source.
        ("Theo bảng 2.1 và bảng gia.xlsx", "Đọc bảng 2.1", [], []),
    ],
)
def test_a_table_the_asker_named_that_is_not_here_is_absent(
    asked: str, step: str, names: list[str], absent: list[str]
) -> None:
    assert absent_tables(asked, step, names, SCHEMA) == absent

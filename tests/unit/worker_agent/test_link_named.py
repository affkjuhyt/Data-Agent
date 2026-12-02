"""explore_sql's tables: the ones the planner names, else the question's words, else a small space
whole (DS-TLC 02/12/2026: "Trung vị quãng đường…" linked no table and the agent gave up)."""

from __future__ import annotations

import uuid

import pytest

from services.worker_agent.sqlgen.schema import Col, Fk, Schema, Tbl, link_named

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

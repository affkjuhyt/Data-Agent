"""The api's dependency graphs on graphlib (13/12/2026): a workspace's tiles in dependency order,
ties by notebook position, and the cycle check the workspace and pipeline modules each kept.

Whatever the graph, the new helpers give what the hand-written ones gave (kept here as the
reference): the same order, or the same refusal of a loop; the same "would this close a loop";
the same dependents."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from services.api.modules.pipeline import rules as pipeline_rules
from services.api.modules.workspace import rules

pytestmark = [pytest.mark.unit]

IDS = [uuid.UUID(int=i) for i in range(1, 9)]


def _old_order(tiles: Sequence[tuple[uuid.UUID, int, Iterable[uuid.UUID]]]) -> list[uuid.UUID]:
    ids = {tile_id for tile_id, _, _ in tiles}
    position = {tile_id: pos for tile_id, pos, _ in tiles}
    deps = {
        tile_id: {d for d in depends_on if d in ids and d != tile_id}
        for tile_id, _, depends_on in tiles
    }
    order: list[uuid.UUID] = []
    ready = sorted((t for t, d in deps.items() if not d), key=lambda t: (position[t], t))
    remaining = {t: set(d) for t, d in deps.items() if d}
    while ready:
        current = ready.pop(0)
        order.append(current)
        freed = []
        for t, d in remaining.items():
            d.discard(current)
            if not d:
                freed.append(t)
        for t in freed:
            del remaining[t]
        ready = sorted([*ready, *freed], key=lambda t: (position[t], t))
    if remaining:
        raise rules.CycleError("cycle")
    return order


def _old_dependents(graph: Mapping[uuid.UUID, Iterable[uuid.UUID]], root: uuid.UUID) -> set:
    found: set[uuid.UUID] = set()
    frontier = [root]
    while frontier:
        current = frontier.pop()
        for tile_id, depends_on in graph.items():
            if current in depends_on and tile_id not in found and tile_id != root:
                found.add(tile_id)
                frontier.append(tile_id)
    return found


def _old_creates_cycle(graph: Mapping[uuid.UUID, Iterable[uuid.UUID]], tile_id, depends_on):
    wanted = set(depends_on)
    return tile_id in wanted or bool(wanted & _old_dependents(graph, tile_id))


@st.composite
def graphs(draw: st.DrawFn) -> dict[uuid.UUID, list[uuid.UUID]]:
    """Up to eight tiles; dependencies on any tile, itself or one deleted, loops included."""
    nodes = draw(st.lists(st.sampled_from(IDS), min_size=1, max_size=8, unique=True))
    targets = [*nodes, uuid.UUID(int=99)]
    return {n: draw(st.lists(st.sampled_from(targets), max_size=3)) for n in nodes}


@settings(max_examples=400, deadline=None)
@given(graph=graphs(), positions=st.data())
def test_tiles_are_ordered_as_before_or_refused_as_before(
    graph: dict[uuid.UUID, list[uuid.UUID]], positions: st.DataObject
) -> None:
    tiles = [(t, positions.draw(st.integers(0, 3)), deps) for t, deps in graph.items()]
    try:
        expected: list[uuid.UUID] | None = _old_order(tiles)
    except rules.CycleError:
        expected = None
    if expected is None:
        with pytest.raises(rules.CycleError):
            rules.topological_order(tiles)
    else:
        assert rules.topological_order(tiles) == expected


@settings(max_examples=400, deadline=None)
@given(
    graph=graphs(),
    node=st.sampled_from(IDS),
    wanted=st.lists(st.sampled_from(IDS), max_size=3),
)
def test_a_loop_is_found_as_before_by_both_modules(
    graph: dict[uuid.UUID, list[uuid.UUID]], node: uuid.UUID, wanted: list[uuid.UUID]
) -> None:
    expected = _old_creates_cycle(graph, node, wanted)
    assert rules.creates_cycle(graph, node, wanted) == expected
    assert pipeline_rules.creates_cycle(graph, node, wanted) == expected
    assert rules.dependents(graph, node) == _old_dependents(graph, node)

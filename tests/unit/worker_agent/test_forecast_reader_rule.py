"""libs/forecast_release/readers.may_read: a version's figures for its series' reader, a whole
reader, or a reader held by exactly its policies, none on the reader's own attributes."""

from __future__ import annotations

import uuid

import pytest
from hypothesis import given
from hypothesis import strategies as st

from libs.forecast_release import readers

pytestmark = pytest.mark.unit

OWNER, READER = uuid.uuid4(), uuid.uuid4()
TABLE = str(uuid.uuid4())
NORTH = readers.policy("p1", 1, "region = 'north'")
BRANCH = readers.policy("p2", 1, "branch = :user.branch")


def _card(*held: readers.Policy, tables: bool = True) -> dict[str, object]:
    card: dict[str, object] = {readers.POLICY_HASH: readers.policy_hash(held)}
    if tables:
        card |= {readers.SERIES_TABLES: [TABLE], readers.READ_AS: str(OWNER)}
    return card


def _may(
    card: object, *held: readers.Policy, scoped: bool = False, reader: uuid.UUID = READER
) -> bool:
    return readers.may_read(
        card, reader=reader, metric_owner=OWNER, row_scoped=scoped, policies=held
    )


def test_the_series_reader_reads_whatever_holds_for_others() -> None:
    assert _may(_card(), NORTH, scoped=True, reader=OWNER)
    # A card from before the reader was kept: the metric's current owner.
    assert _may({}, NORTH, scoped=True, reader=OWNER)


def test_a_whole_reader_reads_and_a_row_scope_never_does() -> None:
    assert _may(_card(NORTH))
    assert not _may(_card(), scoped=True)


def test_exactly_the_policies_it_was_read_under() -> None:
    assert _may(_card(NORTH), NORTH)
    assert not _may(_card(), NORTH)
    assert not _may(_card(NORTH), NORTH, readers.policy("p3", 1, None))
    assert not _may(_card(NORTH), readers.policy("p1", 2, "region = 'north'"))


def test_a_policy_on_the_readers_attributes_or_an_old_card_fails_closed() -> None:
    assert not _may(_card(BRANCH), BRANCH)
    assert not _may(_card(NORTH, tables=False), NORTH)


@given(st.lists(st.tuples(st.text(max_size=4), st.integers(1, 9)), max_size=5))
def test_the_hash_is_of_the_set_not_its_order(pairs: list[tuple[str, int]]) -> None:
    held = [readers.Policy(i, v, False) for i, v in pairs]
    assert readers.policy_hash(held) == readers.policy_hash(reversed(held))

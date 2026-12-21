"""relay(): each event acked or failed on its own, a worker that dies leaves its events leased, and
the lease is kept while a batch runs (libs/dataagent_db/outbox_relay.py)."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from libs.dataagent_db.outbox_relay import DEAD_AFTER, Event, relay

pytestmark = [pytest.mark.unit]


class Died(BaseException):
    """The process going away mid-handler: not an Exception, so nothing in the relay catches it."""


class Outbox:
    """The table as the SQL keeps it: a claim counts a try and leases, ack publishes, fail or a
    lease that ran out at DEAD_AFTER tries buries."""

    lease_seconds = 300.0

    def __init__(self, count: int) -> None:
        self.rows = {
            uuid.uuid4(): {"attempts": 0, "leased": False, "published": False, "dead": False}
            for _ in range(count)
        }
        self.deliveries: dict[uuid.UUID, int] = dict.fromkeys(self.rows, 0)
        self.extended: list[list[uuid.UUID]] = []

    def expire_leases(self) -> None:
        for row in self.rows.values():
            row["leased"] = False

    async def claim(self, batch: int) -> list[Event]:
        due = [i for i, r in self.rows.items() if not (r["leased"] or r["published"] or r["dead"])]
        taken = []
        for event_id in due:
            row = self.rows[event_id]
            if row["attempts"] >= DEAD_AFTER:
                row["dead"] = True
                continue
            if len(taken) < batch:
                row["attempts"] += 1
                row["leased"] = True
                self.deliveries[event_id] += 1
                taken.append(Event(event_id, uuid.uuid4(), "probe", "probe", uuid.uuid4(), {}))
        return taken

    async def extend(self, event_ids: list[uuid.UUID]) -> None:
        self.extended.append(event_ids)

    async def ack(self, event_id: uuid.UUID) -> None:
        self.rows[event_id]["published"] = True

    async def fail(self, event_id: uuid.UUID, error: BaseException) -> None:
        row = self.rows[event_id]
        row["leased"] = False
        row["dead"] = row["attempts"] >= DEAD_AFTER


async def _drain(outbox: Outbox, outcomes: list[str], batch: int) -> None:
    """Runs the relay until nothing is due; each handler call takes the next outcome."""
    calls = iter(outcomes)

    async def handler(event: Event) -> None:
        outcome = next(calls, "ok")
        if outcome == "raise":
            raise RuntimeError("broke")
        if outcome == "die":
            raise Died

    for _ in range(len(outcomes) + len(outbox.rows) * (DEAD_AFTER + 1)):
        try:
            if not await relay(outbox, {"probe": handler}, batch=batch):
                outbox.expire_leases()
                if not await relay(outbox, {"probe": handler}, batch=batch):
                    return
        except Died:
            outbox.expire_leases()


@settings(max_examples=200, deadline=None)
@given(
    count=st.integers(1, 5),
    batch=st.integers(1, 4),
    outcomes=st.lists(st.sampled_from(["ok", "raise", "die"]), max_size=40),
)
def test_every_event_ends_published_or_dead_within_its_tries(
    count: int, batch: int, outcomes: list[str]
) -> None:
    outbox = Outbox(count)
    asyncio.run(_drain(outbox, outcomes, batch))
    for event_id, row in outbox.rows.items():
        # Published or buried, never both, never left; never handed out past DEAD_AFTER tries,
        # and every delivery counted as a try before its handler ran.
        assert row["published"] != row["dead"]
        assert outbox.deliveries[event_id] == row["attempts"] <= DEAD_AFTER
        if row["dead"]:
            assert row["attempts"] == DEAD_AFTER


async def test_a_dead_worker_leaves_the_rest_of_its_batch_leased_not_acked() -> None:
    outbox = Outbox(3)

    async def handler(event: Event) -> None:
        raise Died

    with pytest.raises(Died):
        await relay(outbox, {"probe": handler}, batch=3)
    assert [r["published"] for r in outbox.rows.values()] == [False] * 3
    assert all(r["leased"] and r["attempts"] == 1 for r in outbox.rows.values())


async def test_the_lease_is_kept_while_a_batch_runs() -> None:
    outbox = Outbox(2)
    outbox.lease_seconds = 0.03
    first_id = next(iter(outbox.rows))

    async def slow(event: Event) -> None:
        await asyncio.sleep(0.05)

    await relay(outbox, {"probe": slow}, batch=2)
    assert outbox.extended, "no heartbeat while the handlers ran"
    # The heartbeat names only events not yet acked.
    assert first_id not in outbox.extended[-1]


async def test_an_unknown_event_type_is_failed_not_fatal() -> None:
    outbox = Outbox(1)
    assert await relay(outbox, {}, batch=1) == 1
    (row,) = outbox.rows.values()
    assert row["published"] is False and row["leased"] is False

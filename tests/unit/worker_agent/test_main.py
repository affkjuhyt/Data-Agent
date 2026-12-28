"""The worker loop acks each event on its own, and every event type runs in one lane."""

from __future__ import annotations

import uuid

import pytest

from libs.contracts import events
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent.main import run_once

pytestmark = [pytest.mark.unit]


def _event(kind: str = "question.received") -> Event:
    return Event(uuid.uuid4(), uuid.uuid4(), kind, "question", uuid.uuid4(), {})


class FakeSource:
    lease_seconds = 300.0

    def __init__(self, events: list[Event]) -> None:
        self.events = events
        self.acked: list[Event] = []
        self.failed: list[Event] = []

    async def claim(self, batch: int) -> list[Event]:
        taken, self.events = self.events[:batch], self.events[batch:]
        self._taken = {e.event_id: e for e in taken}
        return taken

    async def extend(self, event_ids: list[uuid.UUID]) -> None:
        pass

    async def ack(self, event_id: uuid.UUID) -> None:
        self.acked.append(self._taken[event_id])

    async def fail(self, event_id: uuid.UUID, error: BaseException) -> None:
        self.failed.append(self._taken[event_id])


async def test_handles_and_acknowledges_a_batch() -> None:
    events = [_event(), _event()]
    src, seen = FakeSource(events), []

    async def handle(e: Event) -> None:
        seen.append(e)

    assert await run_once(src, {"question.received": handle}, batch=10) == 2
    assert seen == events and src.acked == events


async def test_a_failing_handler_is_failed_and_the_next_one_still_runs() -> None:
    broken, fine = _event("probe.fails"), _event()
    src = FakeSource([broken, fine])

    async def boom(e: Event) -> None:
        raise RuntimeError("model down")

    async def handle(e: Event) -> None:
        pass

    assert await run_once(src, {"probe.fails": boom, "question.received": handle}) == 2
    assert src.failed == [broken] and src.acked == [fine]


async def test_empty_claim_handles_nothing() -> None:
    assert await run_once(FakeSource([]), {}) == 0


def test_every_event_type_runs_in_exactly_one_lane() -> None:
    from services.worker_agent import main

    assert {main.lane_of(t) for t in main.HANDLERS} <= set(main.LANE_BATCH)
    assert main.ASK_LANE.isdisjoint(main.HEAVY_LANE)
    assert set(main.HANDLERS) >= main.ASK_LANE | main.HEAVY_LANE
    assert main.lane_of("question.received") == "ask"
    assert main.lane_of("hitl.resolved") == "default"


def test_a_source_is_split_by_lane_and_keeps_its_schema_and_role() -> None:
    from libs.dataagent_db.outbox_relay import OutboxTableSource
    from services.worker_agent import main

    source = OutboxTableSource(
        schema="qa",
        event_types=frozenset({"question.received", "hitl.requested"}),
        role="svc_outbox_relay_audit",
    )
    lanes = main.by_lane([source])
    assert [s.event_types for s in lanes["ask"]] == [frozenset({"question.received"})]
    assert [s.event_types for s in lanes["default"]] == [frozenset({"hitl.requested"})]
    assert lanes["heavy"] == []
    assert {(s.schema, s.role) for s in lanes["ask"] + lanes["default"]} == {
        ("qa", "svc_outbox_relay_audit")
    }


def test_each_event_type_has_one_handler() -> None:
    """HANDLERS merges every module's dict, so a type two modules claim would be left, silently,
    to the last one merged (the release and main branches each wrote an eval, a data product and
    a metric preview handler)."""
    import types

    from services.worker_agent import main

    modules = [
        m
        for m in vars(main).values()
        if isinstance(m, types.ModuleType) and isinstance(getattr(m, "HANDLERS", None), dict)
    ]
    claimed: dict[str, list[str]] = {}
    for module in modules:
        for event_type in module.HANDLERS:
            claimed.setdefault(event_type, []).append(module.__name__)
    assert {t: m for t, m in claimed.items() if len(m) > 1} == {}
    assert set(claimed) | events.RECORD_ONLY == set(main.HANDLERS)
    assert set(claimed) & events.RECORD_ONLY == set()


async def test_a_record_is_claimed_and_acknowledged() -> None:
    """period.exception_requested and period.override_approval_requested are written beside the
    hitl.requested that opens the request: records, claimed so they do not sit unpublished in
    period.outbox, and acknowledged without a step (resolutions.py acts on the decision)."""
    from services.worker_agent import main

    for kind in ("period.exception_requested", "period.override_approval_requested"):
        src = FakeSource([_event(kind)])
        assert await run_once(src, main.HANDLERS) == 1
        assert len(src.acked) == 1

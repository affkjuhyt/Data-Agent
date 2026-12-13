"""make agent-eval --concurrency N: up to N items are asked at once, never more, and the report
keeps the set's order whatever finishes first, so a concurrent run reads like a serial one."""

from __future__ import annotations

import asyncio
import types
import uuid
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from services.worker_agent.agentic import evaluate

pytestmark = [pytest.mark.unit]


def _outcome(item: Any, engine: str) -> evaluate.Outcome:
    return evaluate.Outcome(
        item_id=item.id,
        question=item.id,
        engine=engine,
        path="agentic",
        kind="data",
        passed=True,
        values_any_order=True,
        cause=None,
        steps=1,
        tokens=1,
        seconds=0.0,
    )


@settings(max_examples=60, deadline=None)
@given(
    delays=st.lists(st.integers(0, 3), min_size=1, max_size=12),
    concurrency=st.integers(1, 6),
    engines=st.sampled_from([["router"], ["router", "agentic"]]),
)
def test_items_run_at_most_n_at_once_and_report_in_the_sets_order(
    delays: list[int], concurrency: int, engines: list[str]
) -> None:
    items = [types.SimpleNamespace(id=f"i{n}", delay=d) for n, d in enumerate(delays)]
    running = 0
    most = 0

    async def ask(org: Any, space: Any, user: Any, item: Any, engine: str, audience: Any) -> Any:
        nonlocal running, most
        running += 1
        most = max(most, running)
        # Later items may finish first.
        await asyncio.sleep(item.delay / 1000)
        running -= 1
        return _outcome(item, engine)

    async def who(*args: Any) -> tuple[uuid.UUID, uuid.UUID]:
        return uuid.uuid4(), uuid.uuid4()

    async def listed(*args: Any) -> list[Any]:
        return items

    mp = pytest.MonkeyPatch()
    mp.setattr(evaluate, "_ask", ask)
    mp.setattr(evaluate, "_who", who)
    mp.setattr(evaluate, "_items", listed)
    mp.setattr(evaluate.model_profile, "current", lambda: types.SimpleNamespace(names=lambda: {}))
    try:
        summaries = asyncio.run(
            evaluate.run(uuid.uuid4(), "DS", "u", "set", engines, None, 0, concurrency=concurrency)
        )
    finally:
        mp.undo()
    assert most <= concurrency
    if concurrency > 1 and len(items) * len(engines) > 1:
        assert most > 1
    for summary in summaries:
        assert [o.item_id for o in summary.outcomes] == [i.id for i in items]

"""DA-15: a passage of a recording is cited by the moment it was said, not its stored page."""

from __future__ import annotations

import types

import pytest

from services.worker_agent.agentic.tools import documents

pytestmark = [pytest.mark.unit, pytest.mark.req("DA-15")]


def _passage(start: int | None, end: int | None) -> object:
    return types.SimpleNamespace(page_from=3, time_from_ms=start, time_to_ms=end)


def test_a_recording_is_cited_by_its_moment_a_document_by_its_page() -> None:
    assert documents._where(_passage(725_000, 820_400)) == {"at": "12:05-13:40"}
    assert documents._where(_passage(3_725_000, 3_790_000)) == {"at": "1:02:05-1:03:10"}
    assert documents._where(_passage(None, None)) == {"page": 3}
    # A passage read before times existed carries none.
    assert documents._where(types.SimpleNamespace(page_from=1)) == {"page": 1}

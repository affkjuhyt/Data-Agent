"""Two documents claiming one replacement: one Needs-you conflict, no supersedes_id (AC-05-05-03)."""

from __future__ import annotations

import datetime
import uuid

import pytest

from services.worker_document.validity import claim_events, decide_claim

pytestmark = pytest.mark.unit

OLD = uuid.uuid4()
FIRST = uuid.uuid4()
SECOND = uuid.uuid4()
ACTOR = uuid.uuid4()
SPACE = uuid.uuid4()


@pytest.mark.req("AC-05-05-03")
def test_a_second_claimant_opens_one_conflict_and_writes_no_supersedes() -> None:
    assert (
        decide_claim(document_id=SECOND, other_claimants=[FIRST], conflict_open=False) == "conflict"
    )
    events = claim_events(
        document_id=SECOND,
        data_space_id=SPACE,
        supersedes_id=OLD,
        other_claimants=[FIRST],
        conflict_open=False,
        proposed_by=ACTOR,
        effective_from=datetime.date(2026, 8, 1),
        excerpt="thay thế Quyết định số 12/2024/QĐ-NH",
        hitl_request_id=uuid.uuid4(),
    )
    assert [name for name, _ in events] == ["hitl.requested"]
    payload = events[0][1]
    assert payload["kind"] == "conflict"
    assert payload["title"].startswith("Xung đột hiệu lực")
    assert payload["context"]["apply_supersedes"] is False
    assert payload["context"]["supersedes_id"] == str(OLD)
    assert payload["context"]["document_ids"] == [str(SECOND), str(FIRST)]
    # A further claimant does not open a second conflict, and still does not propose a write.
    assert decide_claim(document_id=SECOND, other_claimants=[FIRST], conflict_open=True) == "skip"
    assert (
        claim_events(
            document_id=SECOND,
            data_space_id=SPACE,
            supersedes_id=OLD,
            other_claimants=[FIRST],
            conflict_open=True,
            proposed_by=ACTOR,
            effective_from=None,
            excerpt="",
            hitl_request_id=uuid.uuid4(),
        )
        == []
    )


@pytest.mark.req("AC-05-05-01")
def test_a_single_claimant_still_proposes_the_link() -> None:
    assert decide_claim(document_id=FIRST, other_claimants=[], conflict_open=False) == "propose"
    events = claim_events(
        document_id=FIRST,
        data_space_id=SPACE,
        supersedes_id=OLD,
        other_claimants=[],
        conflict_open=False,
        proposed_by=ACTOR,
        effective_from=datetime.date(2026, 8, 1),
        excerpt="thay thế Quyết định số 12/2024/QĐ-NH",
        hitl_request_id=uuid.uuid4(),
    )
    assert [name for name, _ in events] == ["document.validity_proposed"]
    assert events[0][1]["supersedes_id"] == str(OLD)

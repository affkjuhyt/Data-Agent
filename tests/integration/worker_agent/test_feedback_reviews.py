"""UC-01-05: a reported answer's review decided in the inbox changes the report, and the reporter
is told (feedback_reviews.py)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from services.worker_agent.main import HANDLERS, run_once, sources

from .conftest import Seed
from .test_answers import Agent, build, drain, script, step
from .test_answers import warehouse as warehouse

pytestmark = [pytest.mark.integration]


async def _every_outbox() -> None:
    """Every outbox the worker claims from, with all its handlers: the decision comes on
    inbox.outbox, the reporter is told from qa.outbox."""
    for source in await sources():
        while await run_once(source, HANDLERS, batch=50):
            pass


def _report(seed: Seed, bank: Any, answer: Any) -> uuid.UUID:
    return seed.row(
        "qa.feedback",
        org_id=bank.org,
        answer_id=answer,
        user_id=bank.user,
        rating="wrong",
        error_kind="wrong_number",
        status="open",
        created_by=bank.user,
    )


def _resolve(seed: Seed, bank: Any, feedback: uuid.UUID, status: str, by: Any, note: str) -> None:
    # The request as the inbox left it once decided: the note on it, not on the event.
    hitl_id = seed.row(
        "inbox.hitl_request",
        org_id=bank.org,
        data_space_id=bank.space,
        kind="data_review",
        title="Câu trả lời bị báo sai",
        source_service="qa",
        source_ref=feedback,
        assignee_id=by,
        status=status,
        response=json.dumps(
            {"decision": "approve" if status == "approved" else "reject", "note": note}
        ),
        resolved_by=by,
        resolved_at="2026-12-11T08:00:00Z",
    )
    seed.row(
        "inbox.outbox",
        org_id=bank.org,
        aggregate_type="hitl_request",
        aggregate_id=hitl_id,
        event_type="hitl.resolved",
        payload=json.dumps(
            {
                "hitl_request_id": str(hitl_id),
                "data_space_id": str(bank.space),
                "kind": "data_review",
                "status": status,
                "decision": "approve" if status == "approved" else "reject",
                "source_service": "qa",
                "source_ref": str(feedback),
                "resolved_by": str(by),
            }
        ),
    )


@pytest.mark.req("AC-01-05-02", "AC-01-05-04")
async def test_a_review_decided_in_the_inbox_decides_the_report_and_tells_the_reporter(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    text = "Dư nợ tháng 9/2026"
    script(monkeypatch, Agent({text: step("query_metric", metric="DU_NO", period="2026-09")}))
    q = bank.ask(text)
    await drain()
    answer = seed.one("SELECT id FROM qa.answer WHERE question_id = %s", q)
    steward = seed.one("SELECT steward_id FROM org.data_space WHERE id = %s", bank.space)

    confirmed, rejected = _report(seed, bank, answer), _report(seed, bank, answer)
    _resolve(seed, bank, confirmed, "approved", steward, "")
    _resolve(seed, bank, rejected, "rejected", steward, "Số đúng theo định nghĩa đã duyệt")
    await _every_outbox()
    await _every_outbox()  # a redelivery decides nothing twice

    assert seed.one(
        "SELECT status, reviewer_id::text FROM qa.feedback WHERE id = %s", confirmed
    ) == ("confirmed", str(steward))
    assert seed.one("SELECT status, reason FROM qa.feedback WHERE id = %s", rejected) == (
        "rejected",
        "Số đúng theo định nghĩa đã duyệt",
    )
    told = seed.all(
        "SELECT source_ref::text, title FROM notify.notification WHERE user_id = %s", bank.user
    )
    assert sorted(told) == sorted(
        [
            (str(confirmed), "Báo sai của bạn đã được xác nhận"),
            (str(rejected), "Báo sai của bạn không được chấp nhận"),
        ]
    )
    # A report already decided on the feedback itself is left as it is.
    _resolve(seed, bank, confirmed, "rejected", steward, "đổi ý")
    await _every_outbox()
    assert seed.one("SELECT status FROM qa.feedback WHERE id = %s", confirmed) == "confirmed"

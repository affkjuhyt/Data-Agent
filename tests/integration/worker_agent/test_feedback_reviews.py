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


@pytest.mark.req("AC-07-06-02")
async def test_a_report_sent_to_an_eval_set_becomes_its_item(seed: Seed) -> None:
    """feedback.sent_to_eval from qa.outbox (feedback_to_eval.py): the item :to-eval reserved,
    asked with the conversation's earlier turns, once however often the event comes."""
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Thử eval")
    user = seed.row("org.app_user", org_id=org, external_id="kc-r", username="r", display_name="R")
    space = seed.row("org.data_space", org_id=org, code="DS-EV", name="Eval", steward_id=user)
    conversation = seed.row("qa.conversation", org_id=org, data_space_id=space, user_id=user)
    texts = ["Doanh thu tháng 3/2024?", "Còn tháng 4 thì sao?"]
    [_, question] = [
        seed.row("qa.question", org_id=org, conversation_id=conversation, seq=n, text=t)
        for n, t in enumerate(texts, start=1)
    ]
    plan = seed.row("qa.plan", org_id=org, question_id=question, version=1, chips="[]")
    answer = seed.row(
        "qa.answer", org_id=org, question_id=question, plan_id=plan, text="Doanh thu 9 tỷ."
    )
    item = uuid.uuid4()
    feedback = seed.row(
        "qa.feedback",
        org_id=org,
        answer_id=answer,
        user_id=user,
        rating="wrong",
        error_kind="wrong_number",
        expected_value="123",
        status="confirmed",
        reviewer_id=user,
        decided_at="2026-12-20T08:00:00Z",
        eval_item_id=item,
        created_by=user,
    )
    eval_set = seed.row(
        "eval.eval_set", org_id=org, data_space_id=space, subject_type="context", name="Bộ chuẩn"
    )
    seed.row(
        "qa.outbox",
        org_id=org,
        aggregate_type="feedback",
        aggregate_id=feedback,
        event_type="feedback.sent_to_eval",
        payload=json.dumps(
            {
                "feedback_id": str(feedback),
                "eval_item_id": str(item),
                "eval_set_id": str(eval_set),
                "answer_id": str(answer),
                "question_id": str(question),
                "conversation_id": str(conversation),
                "data_space_id": str(space),
                "requested_by": str(user),
                "expected": "123",
                "expected_action": "answer",
            }
        ),
    )
    await _every_outbox()
    await _every_outbox()
    rows = seed.all(
        "SELECT origin, origin_ref::text, status, verification_status, expected, input"
        " FROM eval.eval_item WHERE id = %s",
        item,
    )
    assert rows == [
        (
            "feedback",
            str(feedback),
            "active",
            "draft",
            {"value": "123"},
            {"question": texts[1], "history": [{"role": "user", "text": texts[0]}]},
        )
    ]

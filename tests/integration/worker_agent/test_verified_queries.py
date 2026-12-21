"""Verified queries (R1-08): only an approved example is the planner's to run (the agent's
run_verified_query, test_agent_every_question.py); a liked exploratory answer is proposed as one,
and only the checker's run sends it to the steward."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import liked, semantic_review
from services.worker_agent.main import run_once

from .conftest import Seed
from .test_answers import Bank, answer_of, build, drain
from .test_sql import GOOD, QUESTION, Script, asked, catalogue
from .test_sql import credit as credit
from .test_sql import warehouse as warehouse

pytestmark = [pytest.mark.integration]

APPROVED = (
    "SELECT branch_code AS ma_chi_nhanh, COUNT(*) AS so_khoan_vay FROM bank.loan"
    " WHERE as_of_date >= :period_start AND as_of_date < :period_end GROUP BY branch_code"
)


def example(bank: Bank, *, status: str = "active", question: str | None = None) -> uuid.UUID:
    return bank.seed.row(
        "context.example_query",
        org_id=bank.org,
        data_space_id=bank.space,
        question=question or "Số khoản vay theo mã chi nhánh tháng 8/2026",
        sql=APPROVED,
        status=status,
        created_by=bank.user,
    )


@pytest.mark.req("AC-07-02-05")
async def test_an_example_not_yet_approved_is_not_used(
    seed: Seed,
    credit: dict[str, Any],  # noqa: F811  (the fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    example(bank, status="pending_review", question=QUESTION)
    q = asked(bank, Script([GOOD[0], GOOD[1]] * 3), monkeypatch)
    await drain()
    _, kind, _, figures, _, _ = answer_of(seed, q)
    assert kind == "data"
    assert figures and all(f["trust"] == "SQL thăm dò, chưa qua chỉ số chuẩn" for f in figures)


def explored(bank: Bank) -> tuple[uuid.UUID, uuid.UUID]:
    """An exploratory answer as the rule path stored it (plan path exploratory_sql, the winning
    SQL in its sql_query step), which is what liked.py proposes. No turn writes one since wave 2
    (25/11/2026); answers already stored still carry it."""
    seed = bank.seed
    catalogue(bank)
    conv = seed.row("qa.conversation", org_id=bank.org, data_space_id=bank.space, user_id=bank.user)
    q = seed.row(
        "qa.question",
        org_id=bank.org,
        conversation_id=conv,
        seq=1,
        text=QUESTION,
        status="answered",
    )
    plan = seed.row(
        "qa.plan",
        org_id=bank.org,
        question_id=q,
        version=1,
        chips=json.dumps([]),
        steps=json.dumps(
            {
                "path": "exploratory_sql",
                "steps": [{"id": "s1", "kind": "sql_query", "args": {"sql": GOOD[0]}}],
            }
        ),
    )
    answer = seed.row(
        "qa.answer",
        org_id=bank.org,
        question_id=q,
        plan_id=plan,
        kind="data",
        text="Kết quả.",
        agent_name="Agent Hỏi đáp",
        product_scope="not_applicable",
    )
    return q, answer


async def test_a_liked_exploratory_answer_is_proposed_and_checked_before_review(
    seed: Seed,
    credit: dict[str, Any],  # noqa: F811  (the fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    q, answer = explored(bank)
    # What POST /v1/answers/{id}/feedback rating=up leaves for an exploratory answer.
    seed.row(
        "qa.outbox",
        org_id=bank.org,
        aggregate_type="feedback",
        aggregate_id=uuid.uuid4(),
        event_type=liked.HANDLER,
        payload=json.dumps(
            {
                "answer_id": str(answer),
                "question_id": str(q),
                "data_space_id": str(bank.space),
                "user_id": str(bank.user),
            }
        ),
    )
    qa_source = OutboxTableSource(schema="qa", event_types=frozenset(liked.HANDLERS))
    while await run_once(qa_source, liked.HANDLERS, batch=10):
        pass
    proposed = seed.all(
        "SELECT question, origin, status FROM context.example_query WHERE data_space_id = %s",
        bank.space,
    )
    assert proposed == [(QUESTION, "feedback", "draft")]
    # The checker runs it on the warehouse it reads, so it goes to the steward.
    context_source = OutboxTableSource(
        schema="context", event_types=frozenset({semantic_review.EXAMPLE_CREATED})
    )
    while await run_once(context_source, semantic_review.HANDLERS, batch=10):
        pass
    assert (
        seed.one("SELECT status FROM context.example_query WHERE data_space_id = %s", bank.space)
        == "pending_review"
    )
    # Liked again: the same question is not proposed twice.
    seed.row(
        "qa.outbox",
        org_id=bank.org,
        aggregate_type="feedback",
        aggregate_id=uuid.uuid4(),
        event_type=liked.HANDLER,
        payload=json.dumps(
            {
                "answer_id": str(answer),
                "question_id": str(q),
                "data_space_id": str(bank.space),
                "user_id": str(bank.user),
            }
        ),
    )
    while await run_once(qa_source, liked.HANDLERS, batch=10):
        pass
    assert (
        seed.one("SELECT count(*) FROM context.example_query WHERE data_space_id = %s", bank.space)
        == 1
    )


async def test_only_the_asker_proposes_their_question(
    seed: Seed,
    credit: dict[str, Any],  # noqa: F811  (the fixture)
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    q, answer = explored(bank)
    reader = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-r", username="r", display_name="R"
    )
    seed.row(
        "qa.outbox",
        org_id=bank.org,
        aggregate_type="feedback",
        aggregate_id=uuid.uuid4(),
        event_type=liked.HANDLER,
        payload=json.dumps(
            {
                "answer_id": str(answer),
                "question_id": str(q),
                # Whatever the payload says, the Data Space is the conversation's.
                "data_space_id": str(uuid.uuid4()),
                "user_id": str(reader),
            }
        ),
    )
    qa_source = OutboxTableSource(schema="qa", event_types=frozenset(liked.HANDLERS))
    while await run_once(qa_source, liked.HANDLERS, batch=10):
        pass
    assert seed.one("SELECT count(*) FROM context.example_query WHERE org_id = %s", bank.org) == 0

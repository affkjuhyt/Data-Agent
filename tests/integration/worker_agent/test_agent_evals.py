"""An agent version's eval run is the gate before it is deployed (agent_evals.py, R1-12): made
from agent_config.eval_requested, scored through the QA handler, and only a run at the set's bar
moves the config to `passed`."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import agent_evals
from services.worker_agent.eval_jobs import followups as eval_followups
from services.worker_agent.main import run_once

from . import test_answers
from .conftest import Seed
from .test_answers import BANK_PLANS, Agent, build, script
from .test_questions import Asked, ask

pytestmark = [pytest.mark.integration]

warehouse = test_answers.warehouse


def eval_set(
    seed: Seed, asked: Asked, *, space: uuid.UUID, expected: str, items: int = 5, **extra: Any
) -> uuid.UUID:
    """A set every item of which expects `expected`: the unknown questions are refused, so
    "refusal" passes and "data" fails."""
    found = seed.row(
        "eval.eval_set",
        org_id=asked.org,
        data_space_id=space,
        name="Bộ thử",
        pass_threshold=0.9,
        min_items=items,
        created_by=asked.users[0],
        **{"subject_type": "context", **extra},
    )
    for number in range(items):
        seed.row(
            "eval.eval_item",
            org_id=asked.org,
            eval_set_id=found,
            category="refusal",
            input=json.dumps({"question": f"Câu hỏi đánh giá {number}"}),
            expected=json.dumps({"kind": expected}),
            created_by=asked.users[0],
        )
    return found


def agent_asking_for_eval(
    seed: Seed,
    org: uuid.UUID,
    space: uuid.UUID,
    owner: uuid.UUID,
    *,
    data_scope: dict[str, Any] | None = None,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """An agent whose version 1 asks for its eval run, as POST /v1/agents/{id}/eval-runs leaves
    it: the run id reserved on the config, the config testing, the event in agent.outbox. Its
    own account (app_user kind agent) is the one the items are answered as, seated in the space
    with an ask role as POST /v1/agents leaves it (org/public.open_agent_account)."""
    account = seed.row(
        "org.app_user",
        org_id=org,
        external_id=f"agent-{uuid.uuid4().hex[:6]}",
        username=f"agent-{uuid.uuid4().hex[:6]}",
        display_name="Agent thử",
        kind="agent",
        owner_user_id=owner,
    )
    ask_role = seed.row(
        "org.role",
        org_id=org,
        code=f"ASK-{uuid.uuid4().hex[:6]}",
        name="Ask",
        capabilities=["ask"],
    )
    seed.row(
        "org.data_space_member",
        org_id=org,
        data_space_id=space,
        principal_type="agent",
        principal_id=account,
        role_id=ask_role,
    )
    agent_id = seed.row(
        "agent.agent_def",
        org_id=org,
        data_space_id=space,
        code=f"a-{uuid.uuid4().hex[:6]}",
        name="Agent thử",
        kind="analysis",
        owner_user_id=owner,
        account_user_id=account,
        current_config_version=1,
    )
    run_id = uuid.uuid4()
    config = seed.row(
        "agent.agent_config",
        org_id=org,
        agent_id=agent_id,
        version=1,
        goal="g",
        status="testing",
        eval_run_id=run_id,
        data_scope=json.dumps(data_scope or {}),
    )
    # The version reads the semantic layer: its eval is asked with the tools that grant opens.
    seed.row(
        "agent.agent_tool",
        org_id=org,
        agent_config_id=config,
        tool="query.semantic",
        permission_level="read",
        requires_checkpoint=False,
    )
    seed.row(
        "agent.outbox",
        org_id=org,
        aggregate_type="agent_config",
        aggregate_id=config,
        event_type=agent_evals.HANDLER,
        payload=json.dumps(
            {
                "agent_id": str(agent_id),
                "config_version": 1,
                "eval_run_id": str(run_id),
                "requested_by": str(owner),
                "previous_status": "draft",
                "status": "testing",
            }
        ),
    )
    return agent_id, config, run_id


async def drain() -> None:
    for schema, handlers in (("agent", agent_evals.HANDLERS), ("eval", eval_followups.HANDLERS)):
        source = OutboxTableSource(schema=schema, event_types=frozenset(handlers))
        while await run_once(source, handlers, batch=10):
            pass


def told(seed: Seed, asked: Asked, run_id: uuid.UUID) -> list[tuple[Any, ...]]:
    return seed.all(
        "SELECT user_id, kind, title FROM notify.notification WHERE source_ref = %s", run_id
    )


async def test_a_version_at_the_bar_passes_and_may_be_deployed(seed: Seed) -> None:
    asked = ask(seed, "Câu hỏi đánh giá không có chỉ số đã biết")
    used = eval_set(seed, asked, space=asked.space, expected="refusal")
    _, config, run_id = agent_asking_for_eval(seed, asked.org, asked.space, asked.users[0])
    await drain()
    assert seed.one(
        "SELECT eval_set_id, trigger, trigger_ref, status, item_count, passed"
        " FROM eval.eval_run WHERE id = %s",
        run_id,
    ) == (used, "deploy", config, "completed", 5, 5)
    assert seed.one("SELECT status FROM agent.agent_config WHERE id = %s", config) == "passed"
    assert told(seed, asked, run_id) == [
        (asked.users[0], "task_done", "Phiên bản 1 của agent đạt bộ đánh giá")
    ]


async def test_a_version_below_the_bar_stays_testing_and_says_why(seed: Seed) -> None:
    asked = ask(seed, "Câu hỏi đánh giá không có chỉ số đã biết")
    eval_set(seed, asked, space=asked.space, expected="data")
    _, config, run_id = agent_asking_for_eval(seed, asked.org, asked.space, asked.users[0])
    await drain()
    assert seed.one("SELECT status, passed FROM eval.eval_run WHERE id = %s", run_id) == (
        "completed",
        0,
    )
    assert seed.one("SELECT status FROM agent.agent_config WHERE id = %s", config) == "testing"
    [(user, kind, title)] = told(seed, asked, run_id)
    assert (user, kind) == (asked.users[0], "alert") and "chưa đạt" in title


async def test_too_few_items_is_below_the_bar_whatever_they_score(seed: Seed) -> None:
    asked = ask(seed, "Câu hỏi đánh giá không có chỉ số đã biết")
    small = eval_set(seed, asked, space=asked.space, expected="refusal")
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE eval.eval_set SET min_items = 100 WHERE id = %s", (str(small),))
    _, config, _ = agent_asking_for_eval(seed, asked.org, asked.space, asked.users[0])
    await drain()
    assert seed.one("SELECT status FROM agent.agent_config WHERE id = %s", config) == "testing"


async def test_the_agents_own_set_wins_and_another_spaces_set_is_never_used(
    seed: Seed,
) -> None:
    asked = ask(seed, "Câu hỏi đánh giá không có chỉ số đã biết")
    elsewhere = seed.row(
        "org.data_space", org_id=asked.org, code="DS-KHAC", name="Khác", steward_id=asked.users[0]
    )
    eval_set(seed, asked, space=elsewhere, expected="refusal")
    eval_set(seed, asked, space=asked.space, expected="data")
    agent_id, _, run_id = agent_asking_for_eval(seed, asked.org, asked.space, asked.users[0])
    own = eval_set(
        seed,
        asked,
        space=asked.space,
        expected="refusal",
        subject_type="agent",
        subject_id=agent_id,
    )
    await drain()
    assert seed.one("SELECT eval_set_id FROM eval.eval_run WHERE id = %s", run_id) == own


async def test_a_space_without_a_set_tells_the_owner_and_makes_no_run(seed: Seed) -> None:
    asked = ask(seed, "Câu hỏi đánh giá không có chỉ số đã biết")
    elsewhere = seed.row(
        "org.data_space", org_id=asked.org, code="DS-KHAC", name="Khác", steward_id=asked.users[0]
    )
    eval_set(seed, asked, space=elsewhere, expected="refusal")
    _, config, run_id = agent_asking_for_eval(seed, asked.org, asked.space, asked.users[0])
    await drain()
    assert seed.one("SELECT count(*) FROM eval.eval_run WHERE id = %s", run_id) == 0
    assert seed.one("SELECT status FROM agent.agent_config WHERE id = %s", config) == "testing"
    [(_, kind, title)] = told(seed, asked, run_id)
    assert kind == "alert" and "Chưa đánh giá được" in title


@pytest.mark.parametrize("allowed", [True, False])
async def test_a_version_is_scored_as_its_agent_within_its_data_scope(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, allowed: bool
) -> None:
    # The same question passes for a version whose data_scope holds the metric and fails for
    # one that does not: the run measures the version, not the person who asked for it.
    bank = build(seed, warehouse, monkeypatch)
    used = seed.row(
        "eval.eval_set",
        org_id=bank.org,
        data_space_id=bank.space,
        subject_type="context",
        name="Bộ thử tín dụng",
        pass_threshold=1,
        min_items=1,
        created_by=bank.user,
    )
    seed.row(
        "eval.eval_item",
        org_id=bank.org,
        eval_set_id=used,
        category="correct_result",
        input=json.dumps({"question": "Tỷ lệ nợ xấu tháng 9/2026"}),
        expected=json.dumps({"kind": "data"}),
        created_by=bank.user,
    )
    # The agent answers it (the planner scripted); the scope is held by its tools (wave 2).
    script(monkeypatch, Agent(dict(BANK_PLANS)))
    scope = {"metrics": [str(bank.npl) if allowed else "SOMETHING_ELSE"]}
    agent_id, config, run_id = agent_asking_for_eval(
        seed, bank.org, bank.space, bank.user, data_scope=scope
    )
    await drain()
    account = seed.one("SELECT account_user_id FROM agent.agent_def WHERE id = %s", agent_id)
    passed, answered_as = seed.one(
        "SELECT passed, actual->>'answered_as' FROM eval.eval_result WHERE eval_run_id = %s",
        run_id,
    )
    assert passed is allowed and answered_as == str(account)
    status = seed.one("SELECT status FROM agent.agent_config WHERE id = %s", config)
    assert status == ("passed" if allowed else "testing")

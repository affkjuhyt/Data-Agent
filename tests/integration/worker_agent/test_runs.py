"""worker-agent executes an agent run from its outbox event (ADR-37 stand-in until Temporal): the
config version the run names, each question of the goal asked of the agent (a scripted planner
here), each step recorded, the run's story told, and the api's pause and cancel honoured."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from sqlalchemy.exc import DBAPIError

from libs.dataagent_db.outbox_relay import Event, OutboxTableSource
from services.worker_agent import asking, background_tasks, hitl, resolutions, runs
from services.worker_agent.main import run_once

from .conftest import Seed
from .test_answers import (
    BANK_PLANS,
    Agent,
    Bank,
    build,
    script,
    step,
    warehouse,  # noqa: F401  (the fixture `credit` reads)
    watch,
)

pytestmark = [pytest.mark.integration]


@pytest.fixture
def credit(warehouse: dict[str, Any]) -> dict[str, Any]:  # noqa: F811
    """The credit warehouse of test_answers: a run's goal is the question asked there."""
    return warehouse


# The planner of every question a run here asks: the bank's, one it asks back, two it declines.
PLANS: dict[str, Any] = {
    **BANK_PLANS,
    "Tìm nguyên nhân biến động lớn và giải thích": {
        "goal": "g",
        "mode": "ask",
        "clarification": "Mục tiêu chưa gọi tên chỉ số nào; anh/chị muốn xem chỉ số nào?",
        "options": ["Tỷ lệ nợ xấu", "Dư nợ"],
    },
    "Tỷ lệ nợ xấu theo khu vực tháng 9/2026": {
        "goal": "g",
        "mode": "answer",
        "decline": "Data Space không có chiều nào tên “khu vực”.",
    },
    "Lợi nhuận theo quý": {
        "goal": "g",
        "mode": "answer",
        "decline": "Data Space không có chỉ số lợi nhuận.",
    },
}


@pytest.fixture(autouse=True)
def planner(monkeypatch: pytest.MonkeyPatch) -> Agent:
    agent = Agent(dict(PLANS))
    script(monkeypatch, agent)
    return agent


def asked_runs(seed: Seed, run: uuid.UUID) -> int:
    """The query runs of the questions the run asked (each the caller of its own)."""
    return seed.one(  # type: ignore[no-any-return]
        "SELECT count(*) FROM query.query_run r JOIN agent.agent_step s"
        " ON r.caller_id::text = s.input->>'question_id' WHERE s.run_id = %s",
        run,
    )


def answered_sql(seed: Seed, run: uuid.UUID) -> str:
    """What the run's (only) answered question ran on the source."""
    return seed.one(  # type: ignore[no-any-return]
        "SELECT sql_executed FROM query.query_run WHERE id = (SELECT (output->>'query_run_id')::uuid"
        " FROM agent.agent_step WHERE run_id = %s AND kind = 'query' AND status = 'ok')",
        run,
    )


def counting(monkeypatch: pytest.MonkeyPatch, after: Any = None) -> dict[str, int]:
    """Counts the questions asked of the agent; `after(n)` runs once the n-th is answered."""
    real, calls = asking.ask_in_run, {"n": 0}

    async def ask(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        out = await real(*args, **kwargs)
        if after is not None:
            await after(calls["n"], out)
        return out

    monkeypatch.setattr(asking, "ask_in_run", ask)
    return calls


def agent_run(
    bank: Bank,
    *,
    goal: str = "Tỷ lệ nợ xấu theo vùng tháng 9/2026",
    tools: tuple[tuple[str, str], ...] = (("query.semantic", "read"),),
    limits: dict[str, Any] | None = None,
    status: str = "queued",
    autonomy: str = "suggest_only",
    checkpoints: tuple[str, ...] = (),
    is_test: bool = True,
    kind: str = "analysis",
    data_scope: dict[str, Any] | None = None,
    run_goal: str | None = None,
) -> uuid.UUID:
    seed = bank.seed
    agent_id = seed.row(
        "agent.agent_def",
        org_id=bank.org,
        data_space_id=bank.space,
        code=f"a-{uuid.uuid4().hex[:6]}",
        name="Theo dõi nợ xấu",
        kind=kind,
        owner_user_id=bank.user,
        account_user_id=bank.user,
        current_config_version=1,
    )
    config = seed.row(
        "agent.agent_config",
        org_id=bank.org,
        agent_id=agent_id,
        version=1,
        goal=goal,
        autonomy=autonomy,
        checkpoints=json.dumps(list(checkpoints)),
        limits=json.dumps(limits or {}),
        data_scope=json.dumps(data_scope or {}),
    )
    for tool, level in tools:
        seed.row(
            "agent.agent_tool",
            org_id=bank.org,
            agent_config_id=config,
            tool=tool,
            permission_level=level,
            requires_checkpoint=level == "send_external",
        )
    run = seed.row(
        "agent.agent_run",
        org_id=bank.org,
        agent_id=agent_id,
        config_version=1,
        data_space_id=bank.space,
        trigger_kind="test" if is_test else "manual",
        initiated_by=bank.user,
        is_test=is_test,
        goal=run_goal,
        status=status,
        **(
            {"stop_reason": "user_cancelled", "finished_at": "2026-10-17T00:00:00Z"}
            if status == "cancelled"
            else {}
        ),
    )
    created(bank, run, agent_id, status=status)
    return run


def created(
    bank: Bank,
    run: uuid.UUID,
    agent_id: uuid.UUID | None = None,
    *,
    status: str = "queued",
    previous: str | None = None,
) -> None:
    """The event the api writes with the run (routes.create_test_run, rules.resume_status)."""
    bank.seed.row(
        "agent.outbox",
        org_id=bank.org,
        aggregate_type="agent_run",
        aggregate_id=run,
        event_type="run.status_changed",
        payload=json.dumps(
            {
                "run_id": str(run),
                "agent_id": str(agent_id),
                "is_test": True,
                "previous_status": previous,
                "status": status,
            }
        ),
    )


async def drain() -> None:
    source = OutboxTableSource(schema="agent", event_types=frozenset(runs.HANDLERS))
    while await run_once(source, runs.HANDLERS, batch=50):
        pass


def run_row(seed: Seed, run: uuid.UUID) -> tuple[Any, ...]:
    return seed.one(  # type: ignore[return-value]
        "SELECT status, stop_reason, current_step, narrative, error, started_at IS NOT NULL,"
        " finished_at IS NOT NULL, stop_detail FROM agent.agent_run WHERE id = %s",
        run,
    )


def steps(seed: Seed, run: uuid.UUID) -> list[tuple[Any, ...]]:
    with seed.conn.cursor() as cur:
        cur.execute(
            "SELECT seq, kind, name, status, summary, input, output, call_fingerprint IS NOT NULL"
            " FROM agent.agent_step WHERE run_id = %s ORDER BY seq",
            (str(run),),
        )
        return list(cur.fetchall())


@pytest.mark.req("AC-13-04-01")
async def test_a_test_run_plans_its_goal_queries_in_place_and_tells_the_story(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank)
    await drain()

    status, stop, current, narrative, error, started, finished, _ = run_row(seed, run)
    assert (status, stop, error, started, finished) == ("succeeded", "completed", None, True, True)
    recorded = steps(seed, run)
    assert [(s[0], s[1], s[2], s[3]) for s in recorded] == [
        (1, "plan", "plan", "ok"),
        (2, "query", "query.semantic", "ok"),
    ]
    query = recorded[1]
    assert query[5]["question"] == "Tỷ lệ nợ xấu theo vùng tháng 9/2026" and query[7] is True
    # The goal was asked of the agent as the run's principal: its answer and the rows it read.
    assert seed.one(
        "SELECT kind, text FROM qa.answer WHERE question_id = %s", query[5]["question_id"]
    ) == ("data", query[4])
    assert query[6]["row_count"] == 2 and query[6]["columns"]
    assert current == 2
    assert [e["state"] for e in narrative] == ["done", "done", "done"]
    assert narrative[-1]["text"] == query[4]
    assert asked_runs(seed, run) >= 1
    # Each transition is told to the rest of the system, ending in succeeded.
    assert (
        seed.one(
            "SELECT payload->>'status' FROM agent.outbox WHERE aggregate_id = %s"
            " ORDER BY created_at DESC, id DESC LIMIT 1",
            run,
        )
        == "succeeded"
    )


async def test_trial_run_uses_run_goal(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(
        bank, goal="Tỷ lệ nợ xấu theo vùng tháng 9/2026", run_goal="Doanh thu theo vùng"
    )
    await drain()
    recorded = steps(seed, run)
    assert recorded[1][5]["question"] == "Doanh thu theo vùng"
    assert recorded[0][5]["goal"] == "Doanh thu theo vùng"


async def test_the_same_event_twice_runs_once(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank)
    created(bank, run)
    await drain()
    assert run_row(seed, run)[0] == "succeeded" and len(steps(seed, run)) == 2


@pytest.mark.req("AC-13-06-03")
async def test_a_run_cancelled_before_it_started_does_nothing(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank, status="cancelled")
    created(bank, run, status="queued")  # an event that raced the cancel
    await drain()
    assert run_row(seed, run)[:2] == ("cancelled", "user_cancelled") and steps(seed, run) == []


@pytest.mark.req("AC-13-06-03")
async def test_a_pause_between_steps_holds_the_run_and_a_resume_finishes_it(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank)
    real = runs._questions

    def plan_then_pause(*args: Any, **kwargs: Any) -> Any:
        planned = real(*args, **kwargs)
        # The person pauses from the run screen while the plan is being written.
        with seed.conn.cursor() as cur:
            cur.execute("UPDATE agent.agent_run SET status = 'paused' WHERE id = %s", (str(run),))
        return planned

    monkeypatch.setattr(runs, "_questions", plan_then_pause)
    await drain()
    assert run_row(seed, run)[0] == "paused"
    assert [s[1] for s in steps(seed, run)] == ["plan"]

    monkeypatch.setattr(runs, "_questions", real)
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE agent.agent_run SET status = 'running' WHERE id = %s", (str(run),))
    created(bank, run, status="running", previous="paused")
    await drain()
    assert run_row(seed, run)[:2] == ("succeeded", "completed")
    # The plan is not made twice: the run goes on from where it stopped.
    assert [s[1] for s in steps(seed, run)] == ["plan", "query"]


async def test_a_run_its_executor_left_is_taken_up_again_when_its_event_comes_back(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C1 (13/12/2026): the database went away while the run was being planned. The claim had
    committed queued → planning; the retried queued event found it planning and did nothing, so
    the run stayed planning forever and held a no_overlap schedule shut."""
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank)
    real = runs._questions
    tries: list[int] = []

    def connection_lost_once(*args: Any, **kwargs: Any) -> Any:
        tries.append(1)
        if len(tries) == 1:
            raise DBAPIError("SELECT 1", {}, Exception("server closed the connection"))
        return real(*args, **kwargs)

    monkeypatch.setattr(runs, "_questions", connection_lost_once)
    await drain()
    assert run_row(seed, run)[0] == "planning" and steps(seed, run) == []
    # The relay's backoff comes due.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE agent.outbox SET next_attempt_at = now()"
            " WHERE aggregate_id = %s AND published_at IS NULL",
            (str(run),),
        )
    await drain()
    assert run_row(seed, run)[:2] == ("succeeded", "completed")
    assert [s[1] for s in steps(seed, run)] == ["plan", "query"]


async def test_a_resume_while_the_run_is_inside_a_step_leaves_it_one_executor(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C2 (13/12/2026): the person paused and resumed while the first executor was still asking
    its question. The resume's event started a second executor; the first, finding the run running
    again, went on too, and the steps after it ran twice (a notify.internal sent twice)."""
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank)

    async def resumed_meanwhile(n: int, _: Any) -> None:
        if n != 1:
            return
        with seed.conn.cursor() as cur:
            cur.execute("UPDATE agent.agent_run SET status = 'running' WHERE id = %s", (str(run),))
        # The resume's event, handled by another replica while this executor is in its step.
        await runs.execute(
            Event(
                event_id=uuid.uuid4(),
                org_id=bank.org,
                event_type=runs.EVENT_TYPE,
                aggregate_type="agent_run",
                aggregate_id=run,
                payload={"status": "running", "previous_status": "paused"},
            )
        )

    counting(monkeypatch, resumed_meanwhile)
    await drain()
    assert run_row(seed, run)[:2] == ("succeeded", "completed")
    # The second executor ran the run; the first stopped at its boundary and wrote nothing.
    assert [s[1] for s in steps(seed, run)] == ["plan", "query"]
    assert seed.one("SELECT executor_epoch FROM agent.agent_run WHERE id = %s", run) == 2
    # It stopped, not failed: no event left to retry.
    assert (
        seed.one(
            "SELECT count(*) FROM agent.outbox WHERE aggregate_id = %s"
            " AND (last_error IS NOT NULL OR published_at IS NULL)",
            run,
        )
        == 0
    )


@pytest.mark.req("AC-13-02-10", "AC-08-05-04")
async def test_a_run_at_its_budget_waits_for_more_and_ends_when_refused(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank, limits={"max_steps": 1})
    await drain_with_inbox()
    # At its limit the run does not go on, nor end: its owner is asked for 50% more.
    assert run_row(seed, run)[:2] == ("waiting_human", None)
    assert [s[1] for s in steps(seed, run)] == ["plan", "checkpoint"]
    kind, assignee = seed.one(  # type: ignore[misc]
        "SELECT kind, assignee_id FROM inbox.hitl_request WHERE source_ref = %s", run
    )
    assert kind == "budget" and assignee is not None
    # Refused: it ends as it would have, saying so.
    await decide(bank, "rejected")
    await drain()
    status, stop, _, _, error, *_, detail = run_row(seed, run)
    assert (status, stop) == ("failed", "budget_steps")
    assert detail == {"used": 1, "limit": 1, "budget": "max_steps"}
    assert "không duyệt thêm ngân sách" in error
    assert [s[1] for s in steps(seed, run)] == ["plan", "checkpoint"]


@pytest.mark.req("AC-08-05-04")
async def test_a_run_granted_more_budget_goes_on_within_it(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank, limits={"max_steps": 1})
    await drain_with_inbox()
    await decide(bank, "approved")
    await drain()
    # One step was its limit; granted 50% more, the query step runs and the run ends.
    assert run_row(seed, run)[:2] == ("succeeded", "completed")
    assert [s[1] for s in steps(seed, run)] == ["plan", "checkpoint", "query"]


async def test_a_goal_that_names_no_metric_fails_and_says_why(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank, goal="Tìm nguyên nhân biến động lớn và giải thích")
    await drain()
    status, stop, _, narrative, error, _, _, detail = run_row(seed, run)
    assert (status, stop) == ("failed", "error")
    assert "chỉ số" in error and narrative[-1]["text"] == error
    # R0-11: a goal the agent asks back about is an intent mismatch, routed to restating it.
    assert detail == {
        "error_class": "INTENT_MISMATCH",
        "route": "clarify",
        "code": "UNRESOLVED_ENTITY",
    }


async def test_a_run_without_the_query_tool_is_refused_before_it_queries(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank, tools=(("doc.search", "read"),))
    await drain()
    status, stop, *_ = run_row(seed, run)
    assert (status, stop) == ("failed", "error")
    assert [(s[1], s[3]) for s in steps(seed, run)] == [("plan", "ok"), ("query", "skipped")]
    assert asked_runs(seed, run) == 0


async def test_a_run_uses_only_the_tools_its_grants_open(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Granted the semantic layer only: a plan reading the tables with SQL is not the run's.
    bank = build(seed, credit, monkeypatch)
    script(
        monkeypatch,
        Agent({"Tỷ lệ nợ xấu theo vùng": step("explore_sql", question="nợ xấu")}),
    )
    # Worded without a period: the turn probes no coverage, so any query run would be the SQL.
    run = agent_run(bank, goal="Tỷ lệ nợ xấu theo vùng")
    await drain()
    assert run_row(seed, run)[:2] == ("failed", "error")
    assert [(s[1], s[3]) for s in steps(seed, run)] == [("plan", "ok"), ("query", "error")]
    assert asked_runs(seed, run) == 0


async def test_a_goal_the_agent_declines_fails_with_its_reason(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank, goal="Tỷ lệ nợ xấu theo khu vực tháng 9/2026")
    await drain()
    status, stop, _, _, error, *_ = run_row(seed, run)
    assert (status, stop) == ("failed", "error")
    assert "“khu vực”" in error
    # Declined, not down: the run is not asked again later.
    assert run_row(seed, run)[7]["error_class"] == "EVIDENCE_INSUFFICIENT"


async def decide(bank: Bank, decision: str) -> None:
    """A person decides the run's checkpoint in the inbox: the inbox records it and emits
    hitl.resolved (api inbox routes), which the run's resume follows."""
    seed = bank.seed
    request, run, kind = seed.one(  # type: ignore[misc]
        "SELECT id, source_ref, kind FROM inbox.hitl_request WHERE org_id = %s AND status = 'open'",
        bank.org,
    )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE inbox.hitl_request SET status = %s, resolved_at = now(), resolved_by = %s"
            " WHERE id = %s",
            (decision, str(bank.user), str(request)),
        )
    seed.row(
        "inbox.outbox",
        org_id=bank.org,
        aggregate_type="hitl_request",
        aggregate_id=request,
        event_type="hitl.resolved",
        payload=json.dumps(
            {
                "hitl_request_id": str(request),
                "kind": kind,
                "status": decision,
                "decision": "approve" if decision == "approved" else "reject",
                "source_service": "agent",
                "source_ref": str(run),
                "resolved_by": str(bank.user),
            }
        ),
    )
    source = OutboxTableSource(schema="inbox", event_types=frozenset(resolutions.HANDLERS))
    while await run_once(source, resolutions.HANDLERS, batch=50):
        pass


async def drain_with_inbox() -> None:
    """The run and the HITL request it asks for, both from agent.outbox."""
    handlers = {**runs.HANDLERS, **hitl.HANDLERS}
    source = OutboxTableSource(schema="agent", event_types=frozenset(handlers))
    while await run_once(source, handlers, batch=50):
        pass


def notifications(seed: Seed, org: uuid.UUID) -> list[tuple[Any, ...]]:
    with seed.conn.cursor() as cur:
        cur.execute(
            "SELECT user_id, kind, title, body, link FROM notify.notification WHERE org_id = %s",
            (str(org),),
        )
        return list(cur.fetchall())


NOTIFY = (("query.semantic", "read"), ("notify.internal", "write_derived"))


@pytest.mark.req("AC-13-02-06")
async def test_a_write_waits_at_its_checkpoint_and_runs_once_approved(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(
        bank,
        tools=NOTIFY,
        autonomy="propose_approve",
        checkpoints=("before_write_derived",),
        is_test=False,
    )
    await drain_with_inbox()

    status, _, _, narrative, *_ = run_row(seed, run)
    assert status == "waiting_human"
    assert [(s[1], s[3]) for s in steps(seed, run)] == [
        ("plan", "ok"),
        ("query", "ok"),
        ("checkpoint", "ok"),
    ]
    assert narrative[-1]["state"] == "now" and "duyệt" in narrative[-1]["text"]
    # The request is in the inbox, for the agent's owner, pointing at the run.
    assert seed.one(
        "SELECT kind, source_service, source_ref, assignee_id FROM inbox.hitl_request"
        " WHERE org_id = %s",
        bank.org,
    ) == ("checkpoint", "agent", run, bank.user)
    assert seed.one(
        "SELECT subject_kind, subject_id FROM inbox.hitl_request WHERE org_id = %s", bank.org
    ) == ("agent_run", run)
    assert notifications(seed, bank.org) == []

    await decide(bank, "approved")
    await drain_with_inbox()

    status, stop, *_ = run_row(seed, run)
    assert (status, stop) == ("succeeded", "completed")
    assert [(s[1], s[2], s[3]) for s in steps(seed, run)][-1] == (
        "tool_call",
        "notify.internal",
        "ok",
    )
    [(user, kind, title, body, link)] = notifications(seed, bank.org)
    assert (user, kind) == (bank.user, "report") and "kết quả" in body
    assert link == f"/agents/run/{run}" and "Theo dõi nợ xấu" in title
    assert seed.one(
        "SELECT outcome, resolved_at IS NOT NULL FROM agent.agent_checkpoint_hit WHERE run_id = %s",
        run,
    ) == ("approved", True)


async def test_a_rejected_write_is_skipped_and_the_run_still_ends(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(
        bank,
        tools=NOTIFY,
        autonomy="propose_approve",
        checkpoints=("before_write_derived",),
        is_test=False,
    )
    await drain_with_inbox()
    await decide(bank, "rejected")
    await drain_with_inbox()
    status, stop, *_ = run_row(seed, run)
    assert (status, stop) == ("succeeded", "completed")
    assert steps(seed, run)[-1][1:4] == ("tool_call", "notify.internal", "skipped")
    assert notifications(seed, bank.org) == []


@pytest.mark.req("AC-13-04-01")
async def test_a_test_run_simulates_the_write_without_asking_or_sending(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank, tools=NOTIFY, checkpoints=("before_write_derived",))
    await drain_with_inbox()
    assert run_row(seed, run)[:2] == ("succeeded", "completed")
    assert steps(seed, run)[-1][1:4] == ("tool_call", "notify.internal", "simulated")
    assert notifications(seed, bank.org) == []
    assert seed.one("SELECT count(*) FROM inbox.hitl_request WHERE org_id = %s", bank.org) == 0


async def test_an_agent_that_acts_then_reports_writes_without_waiting(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank, tools=NOTIFY, autonomy="act_then_report", is_test=False)
    await drain_with_inbox()
    assert run_row(seed, run)[:2] == ("succeeded", "completed")
    assert len(notifications(seed, bank.org)) == 1


def timers(seed: Seed, run: uuid.UUID) -> list[tuple[Any, ...]]:
    """The run's timers still to fire: kind, and how far ahead (minutes, rounded)."""
    with seed.conn.cursor() as cur:
        cur.execute(
            "SELECT payload->>'timer', round(extract(epoch FROM"
            " ((payload->>'not_before')::timestamptz - now())) / 60)"
            " FROM agent.outbox WHERE aggregate_id = %s AND event_type = 'run.timer'"
            " AND published_at IS NULL ORDER BY (payload->>'not_before')::timestamptz",
            (str(run),),
        )
        return [(kind, int(minutes)) for kind, minutes in cur.fetchall()]


def elapse(seed: Seed, run: uuid.UUID) -> None:
    """Time passes until the run's next timer is due."""
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE agent.outbox SET payload = jsonb_set(payload, '{not_before}',"
            " to_jsonb((now() - interval '1 second')::text)) WHERE id = ("
            " SELECT id FROM agent.outbox WHERE aggregate_id = %s AND event_type = 'run.timer'"
            " AND published_at IS NULL ORDER BY (payload->>'not_before')::timestamptz LIMIT 1)",
            (str(run),),
        )


@pytest.mark.req("AC-13-06-05")
async def test_an_unanswered_checkpoint_is_reminded_then_times_out(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(
        bank,
        tools=NOTIFY,
        autonomy="propose_approve",
        checkpoints=("before_write_derived",),
        is_test=False,
    )
    await drain_with_inbox()
    day = 24 * 60
    # Timers not yet due stay in the outbox: nothing fired on the first drain.
    assert timers(seed, run) == [("reminder", day), ("reminder", 3 * day), ("timeout", 7 * day)]

    elapse(seed, run)
    await drain_with_inbox()
    assert run_row(seed, run)[0] == "waiting_human"
    [reminder] = notifications(seed, bank.org)
    assert reminder[1] == "hitl" and "Nhắc" in reminder[2]

    for _ in range(2):  # the second reminder, then the seventh day
        elapse(seed, run)
        await drain_with_inbox()
    status, stop, _, narrative, error, *_ = run_row(seed, run)
    assert (status, stop) == ("cancelled", "waiting_timeout")
    assert "7 ngày" in error and narrative[-1]["text"] == error
    assert seed.one("SELECT outcome FROM agent.agent_checkpoint_hit WHERE run_id = %s", run) == (
        "expired"
    )
    # Two reminders, then the owner is told the run ended; nothing was sent.
    assert [n[1] for n in notifications(seed, bank.org)].count("hitl") == 2
    assert not [n for n in notifications(seed, bank.org) if n[1] == "report"]


async def test_a_checkpoint_decided_in_time_cancels_nothing(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(
        bank,
        tools=NOTIFY,
        autonomy="propose_approve",
        checkpoints=("before_write_derived",),
        is_test=False,
    )
    await drain_with_inbox()
    await decide(bank, "approved")
    await drain_with_inbox()
    for _ in range(3):
        elapse(seed, run)
        await drain_with_inbox()
    assert run_row(seed, run)[:2] == ("succeeded", "completed")
    assert [n[1] for n in notifications(seed, bank.org)] == ["report"]


def failing(monkeypatch: pytest.MonkeyPatch, planner: Agent, times: int) -> None:
    """The model is away for the run's first `times` questions, then back."""
    real, calls = asking.ask_in_run, {"n": 0}

    async def ask(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        planner.down = calls["n"] <= times
        try:
            return await real(*args, **kwargs)
        finally:
            planner.down = False

    monkeypatch.setattr(asking, "ask_in_run", ask)


@pytest.mark.req("AC-13-06-04")
async def test_a_passing_failure_is_retried_after_5_then_15_minutes(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    planner: Agent,
) -> None:
    bank = build(seed, credit, monkeypatch)
    failing(monkeypatch, planner, 2)
    run = agent_run(bank)
    await drain()
    assert run_row(seed, run)[0] == "running" and timers(seed, run) == [("retry", 5)]
    elapse(seed, run)
    await drain()
    assert timers(seed, run) == [("retry", 15)]
    elapse(seed, run)
    await drain()
    assert run_row(seed, run)[:2] == ("succeeded", "completed")
    assert [(s[1], s[3]) for s in steps(seed, run)] == [
        ("plan", "ok"),
        ("query", "retried"),
        ("query", "retried"),
        ("query", "ok"),
    ]


@pytest.mark.req("AC-13-06-04")
async def test_after_three_retries_the_run_fails_and_the_owner_is_told(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    planner: Agent,
) -> None:
    bank = build(seed, credit, monkeypatch)
    failing(monkeypatch, planner, 9)
    run = agent_run(bank, is_test=False)
    await drain()
    for _ in range(3):
        elapse(seed, run)
        await drain()
    status, stop, *_, detail = run_row(seed, run)
    assert (status, stop) == ("failed", "error") and timers(seed, run) == []
    # The same class four times in a row: past what its route allows, so the run stops (R0-11).
    assert detail["error_class"] == "SOURCE_UNAVAILABLE" and detail["route"] == "retry"
    queried = [s for s in steps(seed, run) if s[1] == "query"]
    assert {s[6]["error_class"] for s in queried} == {"SOURCE_UNAVAILABLE"}
    assert [s[3] for s in steps(seed, run) if s[1] == "query"] == [
        "retried",
        "retried",
        "retried",
        "error",
    ]
    [(user, kind, title, *_)] = notifications(seed, bank.org)
    assert (user, kind) == (bank.user, "alert") and "không chạy được" in title


async def test_a_wrong_plan_is_not_retried(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    # The planner names a metric the space does not have: the same plan every time.
    wrong = {
        "Tỷ lệ nợ xấu theo vùng tháng 9/2026": {
            "goal": "g",
            "mode": "analyze",
            "steps": [{"id": "s1", "tool": "no_such_tool", "instruction": "x", "args": {}}],
        }
    }
    script(monkeypatch, Agent(wrong))
    run = agent_run(bank)
    await drain()
    assert run_row(seed, run)[:2] == ("failed", "error") and timers(seed, run) == []
    # A failure that comes back the same way every time is refused at once, not retried.
    assert run_row(seed, run)[7]["error_class"] != "SOURCE_UNAVAILABLE"


async def test_a_run_judges_its_answer_against_the_metrics_threshold(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    watch(bank, {"direction": "above", "value": 12, "early": 8})
    run = agent_run(bank)
    await drain()
    status, _, _, narrative, *_ = run_row(seed, run)
    assert status == "succeeded"
    told = narrative[-1]["text"]
    # Both regions at 10%: above the early level of 8, under the limit of 12.
    assert "cảnh báo sớm" in told and "Miền Bắc" in told and "Miền Nam" in told


REPORT = """Báo cáo nợ xấu tháng 9/2026:
- Tỷ lệ nợ xấu theo vùng tháng 9/2026
- Dư nợ theo vùng tháng 9/2026
- Tỷ lệ nợ xấu tháng 9/2026"""


async def test_a_goal_of_several_questions_runs_one_step_each_with_its_chart(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank, goal=REPORT)
    await drain()
    status, stop, current, narrative, *_ = run_row(seed, run)
    assert (status, stop) == ("succeeded", "completed")
    recorded = steps(seed, run)
    assert [(s[1], s[3]) for s in recorded] == [("plan", "ok")] + [("query", "ok")] * 3
    assert current == 4
    # Each question is its own turn, its answer kept with the chart the agent drew (if any).
    assert len({s[5]["question_id"] for s in recorded[1:]}) == 3
    assert all("chart_spec" in s[6] for s in recorded[1:])
    # The plan names every question, and the run's answer gathers them in order.
    plan = recorded[0][6]
    assert [q["text"] for q in plan["questions"]] == [
        "Tỷ lệ nợ xấu theo vùng tháng 9/2026",
        "Dư nợ theo vùng tháng 9/2026",
        "Tỷ lệ nợ xấu tháng 9/2026",
    ]
    answer = narrative[-1]["text"]
    assert answer.index("1. ") < answer.index("\n2. ") < answer.index("\n3. ")
    assert len(plan["steps"]) == 3


async def test_a_question_the_space_cannot_read_stops_the_run_and_names_it(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank, goal="Tỷ lệ nợ xấu theo vùng tháng 9/2026\nLợi nhuận theo quý")
    await drain()
    status, stop, _, _, error, *_ = run_row(seed, run)
    assert (status, stop) == ("failed", "error")
    assert "Lợi nhuận theo quý" in error
    assert [(s[1], s[3]) for s in steps(seed, run)] == [
        ("plan", "ok"),
        ("query", "ok"),
        ("query", "error"),
    ]


def acting_as_its_account(
    bank: Bank,
    run: uuid.UUID,
    *,
    member: bool,
    owner_scope: dict[str, Any] | None = None,
    owner_member: bool = True,
) -> None:
    """The run of a schedule: no person started it, the agent's own account acts. A member
    exists, so the space is no longer in the open pilot state; the agent's owner (bank.user)
    asks with `owner_scope`, or has left the space."""
    seed = bank.seed
    account = seed.row(
        "org.app_user",
        org_id=bank.org,
        external_id=f"agent-{uuid.uuid4().hex[:6]}",
        username=f"agent-{uuid.uuid4().hex[:6]}",
        display_name="Agent nợ xấu",
        kind="agent",
        owner_user_id=bank.user,
    )
    ask = seed.row(
        "org.role",
        org_id=bank.org,
        code=f"ASK-{uuid.uuid4().hex[:6]}",
        name="Hỏi",
        capabilities=["ask"],
    )
    seats: list[tuple[str, uuid.UUID, dict[str, Any] | None]] = []
    if owner_member:
        seats.append(("user", bank.user, owner_scope))
    if member:
        seats.append(("agent", account, None))
    for principal_type, principal, scope in seats:
        seed.row(
            "org.data_space_member",
            org_id=bank.org,
            data_space_id=bank.space,
            principal_type=principal_type,
            principal_id=principal,
            role_id=ask,
            row_scope=json.dumps(scope) if scope is not None else None,
        )
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE agent.agent_run SET initiated_by = NULL WHERE id = %s", (str(run),))
        cur.execute(
            "UPDATE agent.agent_def SET account_user_id = %s"
            " WHERE id = (SELECT agent_id FROM agent.agent_run WHERE id = %s)",
            (str(account), str(run)),
        )
        # The steward is the space's owner and passes any check; hand the space to another.
        cur.execute(
            "UPDATE org.data_space SET steward_id = %s WHERE id = %s",
            (
                str(
                    seed.row(
                        "org.app_user",
                        org_id=bank.org,
                        external_id="kc-st",
                        username="st",
                        display_name="Steward",
                    )
                ),
                str(bank.space),
            ),
        )


async def test_a_scheduled_run_stops_once_its_owner_has_left_the_space(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The agent's seat came from its owner's grant; without that grant the agent cannot ask.
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank)
    acting_as_its_account(bank, run, member=True, owner_member=False)
    await drain()
    status, stop, _, _, error, *_ = run_row(seed, run)
    assert (status, stop) == ("failed", "error")
    assert "quyền" in error
    assert asked_runs(seed, run) == 0


async def test_a_scheduled_run_reads_no_wider_rows_than_its_owner(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank)
    acting_as_its_account(bank, run, member=True, owner_scope={"branch_code": ["HN1"]})
    await drain()
    assert run_row(seed, run)[:2] == ("succeeded", "completed")
    executed = answered_sql(seed, run)
    assert "branch_code" in executed and "HN1" in executed


async def test_a_scheduled_run_is_held_to_its_owners_access_policies(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A row policy on the owner alone still shapes what the agent's account reads.
    bank = build(seed, credit, monkeypatch)
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Chủ agent chỉ thấy khoản vay bán lẻ",
        kind="row",
        applies_to=json.dumps({"user_ids": [str(bank.user)]}),
        condition_expr="group_code = 1",
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=bank.user,
    )
    # Retail loans hold no bad debt (a ratio of 0, which the agent does not answer): the balance.
    run = agent_run(bank, goal="Dư nợ theo vùng tháng 9/2026")
    acting_as_its_account(bank, run, member=True)
    await drain()
    assert run_row(seed, run)[:2] == ("succeeded", "completed")
    executed = answered_sql(seed, run)
    assert "group_code = 1" in executed, executed


async def test_a_run_naming_another_data_space_is_refused_before_it_reads_it(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # R1-11: an agent sees its own Data Space only, whatever the run row says.
    bank = build(seed, credit, monkeypatch)
    other = seed.row(
        "org.data_space", org_id=bank.org, code="DS-KHAC", name="Khác", steward_id=bank.user
    )
    run = agent_run(bank)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE agent.agent_run SET data_space_id = %s WHERE id = %s", (str(other), str(run))
        )
    await drain()
    status, stop, _, _, error, *_ = run_row(seed, run)
    assert (status, stop) == ("failed", "error")
    # Refused for the space, not planned against the other space's (empty) catalogue.
    assert "khác với Data Space của agent" in error and steps(seed, run) == []
    assert asked_runs(seed, run) == 0


async def test_a_scheduled_run_acts_as_its_account_granted_in_the_space(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank)
    acting_as_its_account(bank, run, member=True)
    await drain()
    status, stop, *_ = run_row(seed, run)
    assert (status, stop) == ("succeeded", "completed")


async def test_a_scheduled_run_whose_account_is_not_a_member_is_refused(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank)
    acting_as_its_account(bank, run, member=False)
    await drain()
    status, stop, _, _, error, *_ = run_row(seed, run)
    assert (status, stop) == ("failed", "error")
    assert "quyền" in error and steps(seed, run) == []
    assert asked_runs(seed, run) == 0


async def test_a_run_plans_only_with_the_metrics_its_config_names(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # R1-11: data_scope bounds what the agent's tools read; a metric outside it is not read.
    bank = build(seed, credit, monkeypatch)
    allowed = agent_run(bank, data_scope={"metrics": [str(bank.npl)]})
    narrowed = agent_run(bank, data_scope={"metrics": ["SOMETHING_ELSE"]})
    await drain()
    assert run_row(seed, allowed)[:2] == ("succeeded", "completed")
    assert run_row(seed, narrowed)[:2] == ("failed", "error")
    assert [s[3] for s in steps(seed, narrowed)] == ["ok", "error"]


async def test_a_paused_report_carries_on_with_its_next_question(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    run = agent_run(bank, goal=REPORT)

    async def pause_after_first(n: int, _: Any) -> None:
        if n == 1:
            with seed.conn.cursor() as cur:
                cur.execute(
                    "UPDATE agent.agent_run SET status = 'paused' WHERE id = %s", (str(run),)
                )

    calls = counting(monkeypatch, pause_after_first)
    await drain()
    assert run_row(seed, run)[0] == "paused"
    assert [s[1] for s in steps(seed, run)] == ["plan", "query"]

    with seed.conn.cursor() as cur:
        cur.execute("UPDATE agent.agent_run SET status = 'running' WHERE id = %s", (str(run),))
    created(bank, run, status="running", previous="paused")
    await drain()
    assert run_row(seed, run)[:2] == ("succeeded", "completed")
    assert [s[1] for s in steps(seed, run)] == ["plan", "query", "query", "query"]
    assert calls["n"] == 3


async def test_a_goal_of_too_many_questions_is_refused_before_any_is_read(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Each question is an agent turn: the plan is capped before the first one.
    bank = build(seed, credit, monkeypatch)
    calls = counting(monkeypatch)
    goal = "\n".join(["Tỷ lệ nợ xấu theo vùng tháng 9/2026"] * (runs.MAX_QUESTIONS + 1))
    run = agent_run(bank, goal=goal)
    await drain()
    status, stop, *_, error, _, _, detail = run_row(seed, run)
    assert (status, stop, calls["n"]) == ("failed", "budget_steps", 0)
    assert str(runs.MAX_QUESTIONS) in error


@pytest.mark.req("AC-08-05-04")
async def test_a_run_stops_at_its_token_limit_once_its_questions_spend_it(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)

    async def costly(n: int, out: Any) -> None:
        out[1].tokens = 600  # as if the turn's model calls spent it

    calls = counting(monkeypatch, costly)
    run = agent_run(bank, goal=REPORT, limits={"max_tokens": 1000})
    await drain_with_inbox()
    # Two questions spent 1200 tokens: the third is not asked, the owner is asked for more.
    assert run_row(seed, run)[0] == "waiting_human" and calls["n"] == 2
    assert [s[1] for s in steps(seed, run)] == ["plan", "query", "query", "checkpoint"]
    assert seed.one("SELECT tokens FROM agent.agent_run WHERE id = %s", run) == 1200


def task_world(bank: Bank, description: str) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """A running analysis agent of the bank, a session, and a task handed to the agent."""
    seed = bank.seed
    agent_id = seed.row(
        "agent.agent_def",
        org_id=bank.org,
        data_space_id=bank.space,
        code=f"a-{uuid.uuid4().hex[:6]}",
        name="Agent phân tích",
        kind="analysis",
        owner_user_id=bank.user,
        account_user_id=bank.user,
        current_config_version=1,
        status="running",
    )
    config = seed.row(
        "agent.agent_config",
        org_id=bank.org,
        agent_id=agent_id,
        version=1,
        goal="Mục tiêu thường trực của agent",
        autonomy="suggest_only",
        checkpoints="[]",
        limits="{}",
        data_scope="{}",
    )
    seed.row(
        "agent.agent_tool",
        org_id=bank.org,
        agent_config_id=config,
        tool="query.semantic",
        permission_level="read",
        requires_checkpoint=False,
    )
    session = seed.row(
        "workspace.workspace",
        org_id=bank.org,
        data_space_id=bank.space,
        owner_id=bank.user,
        title="Phiên rà soát",
    )
    task = seed.row(
        "agent.background_task",
        org_id=bank.org,
        requested_by=bank.user,
        agent_id=agent_id,
        description=description,
        workspace_id=session,
        status="pending_confirmation",
    )
    return agent_id, session, task


def task_event(bank: Bank, task: uuid.UUID, event_type: str, **payload: Any) -> Event:
    return Event(uuid.uuid4(), bank.org, event_type, "background_task", task, payload)


@pytest.mark.req("AC-08-05-01")
async def test_a_task_confirmed_runs_as_its_requester_lands_in_the_session_and_says_so(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    agent_id, session, task = task_world(bank, "Tỷ lệ nợ xấu theo vùng tháng 9/2026")
    await background_tasks.created(task_event(bank, task, background_tasks.CREATED))
    # The requester is asked to confirm what the agent will do.
    [(payload,)] = seed.all(
        "SELECT payload FROM agent.outbox WHERE event_type = 'hitl.requested'"
        " AND aggregate_id = %s",
        task,
    )
    assert payload["assignee_id"] == str(bank.user)
    assert payload["subject"] == {"kind": "agent", "id": str(agent_id)}
    assert [o["id"] for o in payload["options"]] == [
        background_tasks.CONFIRM,
        background_tasks.DECLINE,
    ]
    await background_tasks.decided(
        task_event(
            bank, task, "hitl.resolved", option=background_tasks.CONFIRM, source_ref=str(task)
        )
    )
    status, run = seed.one(  # type: ignore[misc]
        "SELECT status, run_id FROM agent.background_task WHERE id = %s", task
    )
    assert status == "running" and run is not None
    assert seed.one("SELECT initiated_by FROM agent.agent_run WHERE id = %s", run) == bank.user
    await drain()
    # The run answered the task's words, not the agent's standing goal; the task is done.
    assert run_row(seed, run)[:2] == ("succeeded", "completed")
    plan_input = seed.one(
        "SELECT input->>'goal' FROM agent.agent_step WHERE run_id = %s AND kind = 'plan'", run
    )
    assert plan_input == "Tỷ lệ nợ xấu theo vùng tháng 9/2026"
    assert seed.one("SELECT status FROM agent.background_task WHERE id = %s", task) == "done"
    # The result is a tile of the session, and the requester is told.
    assert (
        seed.one(
            "SELECT count(*) FROM workspace.tile WHERE workspace_id = %s AND kind = 'text'", session
        )
        == 1
    )
    assert (
        seed.one("SELECT kind FROM notify.notification WHERE source_ref = %s", task) == "task_done"
    )


@pytest.mark.req("AC-08-05-05")
async def test_a_requester_removed_from_the_space_loses_the_task_and_its_run(
    seed: Seed,
    credit: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, credit, monkeypatch)
    _, _, task = task_world(bank, "Tỷ lệ nợ xấu theo vùng tháng 9/2026")
    await background_tasks.created(task_event(bank, task, background_tasks.CREATED))
    await background_tasks.decided(
        task_event(
            bank, task, "hitl.resolved", option=background_tasks.CONFIRM, source_ref=str(task)
        )
    )
    run = seed.one("SELECT run_id FROM agent.background_task WHERE id = %s", task)
    await background_tasks.member_removed(
        task_event(
            bank,
            task,
            background_tasks.MEMBER_REMOVED,
            principal_type="user",
            principal_id=str(bank.user),
            data_space_id=str(bank.space),
        )
    )
    assert seed.one("SELECT status FROM agent.background_task WHERE id = %s", task) == "cancelled"
    assert run_row(seed, run)[0] == "cancelled"
    # The executor finds it cancelled and runs nothing on the rights its requester lost.
    await drain()
    assert run_row(seed, run)[0] == "cancelled"
    assert steps(seed, run) == []

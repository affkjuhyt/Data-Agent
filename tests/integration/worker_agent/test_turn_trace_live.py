"""AE-18 (AGC-05): an Ask turn's run is written when the turn starts and each step as it ends, so
the steps done are readable while the turn still runs, and a turn that dies keeps them; a run
its worker left behind is closed by the hourly housekeeping."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from services.worker_agent import housekeeping, turn_trace

from .conftest import Seed
from .test_questions import ask

pytestmark = [pytest.mark.integration, pytest.mark.req("AE-18")]


def _run(seed: Seed, question: Any) -> Any:
    return seed.one(
        "SELECT id, status, finished_at FROM agent.agent_run WHERE trigger_ref = %s",
        f"question:{question}",
    )


def _steps(seed: Seed, run_id: Any) -> list[tuple[Any, ...]]:
    return seed.all(
        "SELECT seq, name, status FROM agent.agent_step WHERE run_id = %s ORDER BY seq", run_id
    )


async def test_the_steps_done_are_written_while_the_turn_runs(seed: Seed) -> None:
    asked = ask(seed)
    async with turn_trace.turn(asked.org, asked.question, asked.users[0]):
        run_id, status, finished = _run(seed, asked.question)
        assert (status, finished) == ("running", None)
        async with turn_trace.stepping("understand"):
            # The step under way is the stream's: nothing of it in the table yet.
            assert _steps(seed, run_id) == []
        assert _steps(seed, run_id) == [(1, "understand", "ok")]
        # A model call is written with the next step that ends.
        turn_trace.model_call(
            role="planner", model="m", input_tokens=10, output_tokens=5, latency_ms=3
        )
        await turn_trace.record_step("validate", status="failed", summary="Không khớp")
        assert [s[1:] for s in _steps(seed, run_id)] == [
            ("understand", "ok"),
            ("model_call", "ok"),
            ("validate", "error"),
        ]
        assert seed.one("SELECT tokens FROM agent.agent_run WHERE id = %s", run_id) == 15
    # The turn ended: the same run, finished, with no step written twice.
    again, _, finished = _run(seed, asked.question)
    assert again == run_id and finished is not None
    assert len(_steps(seed, run_id)) == 3


async def test_a_turn_that_fails_keeps_the_steps_it_finished(seed: Seed) -> None:
    asked = ask(seed)
    with pytest.raises(RuntimeError):
        async with turn_trace.turn(asked.org, asked.question, asked.users[0]):
            await turn_trace.record_step("understand")
            async with turn_trace.stepping("plan"):
                raise RuntimeError("the worker went away")
    run_id, status, _ = _run(seed, asked.question)
    assert status == "failed"
    # The step under way ends with the turn, as it failed.
    assert [s[1:] for s in _steps(seed, run_id)] == [
        ("understand", "ok"),
        ("plan", "error"),
    ]


async def test_a_turn_whose_worker_died_is_closed_when_its_event_is_handed_out_again(
    seed: Seed,
) -> None:
    """The worker died mid-turn: its run stayed `running` and the redelivered event started
    another beside it, so the timeline showed a turn running forever. The new turn closes it."""
    asked = ask(seed)
    async with turn_trace.turn(asked.org, asked.question, asked.users[0]):
        await turn_trace.record_step("understand")
        dead, status, _ = _run(seed, asked.question)
        assert status == "running"
        # The process goes away here: nothing below the block runs for it. Its run is left as
        # it was, and the event is handed out again to a new turn of the same question.
        async with turn_trace.turn(asked.org, asked.question, asked.users[0]):
            runs = seed.all(
                "SELECT id, status, stop_reason, error FROM agent.agent_run"
                " WHERE trigger_ref = %s ORDER BY started_at",
                f"question:{asked.question}",
            )
            closed = next(r for r in runs if r[0] == dead)
            assert closed[1:] == ("failed", "error", "WorkerInterrupted")
            assert [r[1] for r in runs if r[0] != dead] == ["running"]
            # The steps it finished stay with it.
            assert [s[1:] for s in _steps(seed, dead)] == [("understand", "ok")]


async def _stuck(seed: Seed, status: str, started: dt.timedelta) -> tuple[Any, Any]:
    """A turn whose worker died: its run left `running`, its question at `status`."""
    asked = ask(seed)
    async with turn_trace.turn(asked.org, asked.question, asked.users[0]):
        pass
    run_id, _, _ = _run(seed, asked.question)
    seed.one(
        "UPDATE agent.agent_run SET status = 'running', stop_reason = NULL, finished_at = NULL,"
        " started_at = now() - %s WHERE id = %s RETURNING id",
        started,
        run_id,
    )
    seed.one(
        "UPDATE qa.question SET status = %s WHERE id = %s RETURNING id", status, asked.question
    )
    return asked.org, run_id


def _state(seed: Seed, run_id: Any) -> tuple[Any, ...]:
    return seed.one("SELECT status, stop_reason, error FROM agent.agent_run WHERE id = %s", run_id)


async def test_housekeeping_closes_a_turn_left_running_once_its_question_is_done_or_it_is_old(
    seed: Seed,
) -> None:
    now = dt.datetime.now(dt.UTC)
    for status, started, closed in (
        ("answered", dt.timedelta(minutes=10), True),
        ("planning", dt.timedelta(hours=2), True),
        ("planning", dt.timedelta(minutes=10), False),
    ):
        org, run_id = await _stuck(seed, status, started)
        swept = await housekeeping.abandoned_runs(org, now)
        assert swept["turns_abandoned"] == int(closed)
        assert _state(seed, run_id) == (
            ("failed", "error", "WorkerInterrupted") if closed else ("running", None, None)
        )
        assert (await housekeeping.abandoned_runs(org, now))["turns_abandoned"] == 0


async def test_housekeeping_closes_an_executor_run_whose_last_event_is_dead(seed: Seed) -> None:
    asked = ask(seed)
    owner = asked.users[0]
    agent_id = seed.row(
        "agent.agent_def",
        org_id=asked.org,
        data_space_id=asked.space,
        code="a-chay",
        name="Agent chạy",
        kind="analysis",
        owner_user_id=owner,
        account_user_id=asked.users[1],
        current_config_version=1,
    )

    def run(*events: tuple[str | None, str | None]) -> Any:
        """A planning run and its events, each (published, dead): 'now' or None, in order."""
        run_id = seed.row(
            "agent.agent_run",
            org_id=asked.org,
            agent_id=agent_id,
            config_version=1,
            data_space_id=asked.space,
            trigger_kind="manual",
            status="planning",
        )
        for at, (published, dead) in enumerate(events):
            seed.one(
                "INSERT INTO agent.outbox (id, org_id, aggregate_type, aggregate_id, event_type,"
                " created_at, published_at, dead_at) VALUES (gen_random_uuid(), %s, 'agent_run',"
                " %s, 'run.status_changed', now() - interval '1 hour' + %s * interval '1 minute',"
                " CASE WHEN %s THEN now() END, CASE WHEN %s THEN now() END) RETURNING id",
                asked.org,
                run_id,
                at,
                published is not None,
                dead is not None,
            )
        return run_id

    stranded = run((None, "now"))
    resumed = run((None, "now"), ("now", None))  # a later event was handed out: it runs
    coming = run((None, "now"), (None, None))  # an event still to be handed out
    swept = await housekeeping.abandoned_runs(asked.org, dt.datetime.now(dt.UTC))
    assert swept["runs_abandoned"] == 1
    assert _state(seed, stranded) == ("failed", "error", "WorkerInterrupted")
    assert _state(seed, resumed)[0] == _state(seed, coming)[0] == "planning"
    # The transition is told as every other one is.
    assert (
        seed.one(
            "SELECT payload->>'status' FROM agent.outbox WHERE aggregate_id = %s"
            " ORDER BY created_at DESC LIMIT 1",
            stranded,
        )
        == "failed"
    )

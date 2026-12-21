"""A test run of an unsaved goal against PostgreSQL: the goal is the run's, one test run at a time."""

from __future__ import annotations

import httpx
import pytest

from libs.dataagent_db import uuid7

from . import test_agent as agent_tests
from .conftest import Seed
from .test_agent import AgentWorld, client, execute, new_agent, other_headers, owner_headers

pytestmark = [pytest.mark.integration, pytest.mark.contract]
world = agent_tests.world


async def trial(
    api: httpx.AsyncClient, world: AgentWorld, agent_id: str, **body: object
) -> httpx.Response:
    return await api.post(
        f"/v1/agents/{agent_id}/test-runs", headers=owner_headers(world), json=body
    )


def configs(seed: Seed, agent_id: str) -> int:
    return execute(seed, "SELECT count(*) FROM agent.agent_config WHERE agent_id = %s", agent_id)[
        0
    ][0]


async def test_trial_goal_is_stored_and_no_config_is_added(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        item = await new_agent(api, world, config={"goal": "saved goal"})
        before = configs(seed, item["id"])
        accepted = await trial(api, world, item["id"], goal="unsaved goal")
        assert accepted.status_code == 202, accepted.text
        run_id = accepted.json()["id"]
        got = await api.get(f"/v1/runs/{run_id}", headers=owner_headers(world))
        assert got.json()["goal"] == "unsaved goal"
        assert configs(seed, item["id"]) == before


async def test_trial_goal_length_is_validated(world: AgentWorld) -> None:
    async with client(world) as api:
        item = await new_agent(api, world, config={"goal": "g"})
        for goal in ("", "x" * 4001):
            rejected = await trial(api, world, item["id"], goal=goal)
            assert rejected.status_code == 422, rejected.text
        assert (await trial(api, world, item["id"], goal="x" * 4000)).status_code == 202


async def test_second_trial_while_running_is_409_with_run_id(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        item = await new_agent(api, world, config={"goal": "g"})
        first = (await trial(api, world, item["id"])).json()["id"]
        for status in ("queued", "planning", "running"):
            execute(seed, "UPDATE agent.agent_run SET status = %s WHERE id = %s", status, first)
            blocked = await trial(api, world, item["id"])
            assert blocked.status_code == 409, blocked.text
            assert blocked.json()["code"] == "invalid_state"
            error = blocked.json()["errors"][0]
            assert (error["field"], error["code"], error["message"]) == (
                "run_id",
                "active_test_run",
                first,
            )


async def test_trial_allowed_while_waiting_human(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        item = await new_agent(api, world, config={"goal": "g"})
        first = (await trial(api, world, item["id"])).json()["id"]
        for status in ("waiting_human", "paused"):
            execute(seed, "UPDATE agent.agent_run SET status = %s WHERE id = %s", status, first)
            assert (await trial(api, world, item["id"])).status_code == 202
            execute(
                seed,
                "UPDATE agent.agent_run SET status = 'cancelled', stop_reason = 'user_cancelled',"
                " finished_at = now() WHERE id <> %s",
                first,
            )


async def test_runs_filter_is_test(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        item = await new_agent(api, world, config={"goal": "g"})
        test_run = (await trial(api, world, item["id"])).json()["id"]
        other = (await trial(api, world, item["id"])).status_code
        assert other == 409
        execute(
            seed,
            "UPDATE agent.agent_run SET status = 'succeeded', stop_reason = 'completed',"
            " finished_at = now() WHERE id = %s",
            test_run,
        )
        execute(
            seed,
            "INSERT INTO agent.agent_run (id, org_id, agent_id, config_version, data_space_id,"
            " trigger_kind, is_test) SELECT %s, org_id, agent_id, config_version, data_space_id,"
            " 'manual', false FROM agent.agent_run WHERE id = %s",
            uuid7(),
            test_run,
        )
        tests = await api.get("/v1/runs?is_test=true", headers=owner_headers(world))
        real = await api.get("/v1/runs?is_test=false", headers=owner_headers(world))
        everything = await api.get("/v1/runs", headers=owner_headers(world))
        assert [r["id"] for r in tests.json()["items"]] == [test_run]
        assert [r["is_test"] for r in real.json()["items"]] == [False]
        assert len(everything.json()["items"]) == 2


async def test_retry_keeps_goal(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        item = await new_agent(api, world, config={"goal": "g"})
        first = (await trial(api, world, item["id"], goal="unsaved goal")).json()["id"]
        execute(
            seed,
            "UPDATE agent.agent_run SET status = 'failed', stop_reason = 'error',"
            " finished_at = now() WHERE id = %s",
            first,
        )
        retried = await api.post(f"/v1/runs/{first}:retry", headers=owner_headers(world))
        assert retried.status_code == 202, retried.text
        got = await api.get(f"/v1/runs/{retried.json()['id']}", headers=owner_headers(world))
        assert got.json()["goal"] == "unsaved goal"


async def failed_trial(api: httpx.AsyncClient, world: AgentWorld, seed: Seed, agent_id: str) -> str:
    run_id: str = (await trial(api, world, agent_id, goal="unsaved goal")).json()["id"]
    execute(
        seed,
        "UPDATE agent.agent_run SET status = 'failed', stop_reason = 'error',"
        " finished_at = now() WHERE id = %s",
        run_id,
    )
    return run_id


async def test_retry_of_a_trial_waits_for_the_open_one(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        item = await new_agent(api, world, config={"goal": "g"})
        failed = await failed_trial(api, world, seed, item["id"])
        running = (await trial(api, world, item["id"])).json()["id"]
        blocked = await api.post(f"/v1/runs/{failed}:retry", headers=owner_headers(world))
        assert blocked.status_code == 409, blocked.text
        error = blocked.json()["errors"][0]
        assert (error["field"], error["code"], error["message"]) == (
            "run_id",
            "active_test_run",
            running,
        )


async def test_only_owner_or_steward_retries_a_trial(world: AgentWorld, seed: Seed) -> None:
    """The initiator of a trial who no longer may change the agent cannot rerun its goal."""
    async with client(world) as api:
        item = await new_agent(api, world, config={"goal": "g"})
        steward = "UPDATE org.data_space SET steward_id = %s WHERE id = %s"
        execute(seed, steward, world.other, world.space)
        started = await api.post(
            f"/v1/agents/{item['id']}/test-runs", headers=other_headers(world), json={"goal": "x"}
        )
        assert started.status_code == 202, started.text
        failed = started.json()["id"]
        execute(
            seed,
            "UPDATE agent.agent_run SET status = 'failed', stop_reason = 'error',"
            " finished_at = now() WHERE id = %s",
            failed,
        )
        execute(seed, steward, world.owner, world.space)
        refused = await api.post(f"/v1/runs/{failed}:retry", headers=other_headers(world))
        assert refused.status_code == 403, refused.text
        assert (
            await api.post(f"/v1/runs/{failed}:retry", headers=owner_headers(world))
        ).status_code == 202

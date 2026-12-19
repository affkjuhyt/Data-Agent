"""Deployments listed and read, an agent edited and retired, runs that have children (UI-13 §5)
against PostgreSQL."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from . import test_agent_lock_retry as lock_retry
from .conftest import Seed
from .test_agent_lock_retry import (
    World,
    client,
    events,
    execute,
    fail,
    headers,
    new_agent,
    new_run,
)

pytestmark = [pytest.mark.integration, pytest.mark.contract]
world = lock_retry.world


def deployment(seed: Seed, world: World, agent_id: str, status: str, version: int = 1) -> str:
    return str(
        seed.row(
            "agent.agent_deployment",
            org_id=world.org,
            agent_id=uuid.UUID(agent_id),
            config_version=version,
            gates="{}",
            status=status,
            rollback_reason="Loi" if status == "rolled_back" else None,
        )
    )


async def ids(api: httpx.AsyncClient, url: str, **kwargs: Any) -> list[str]:
    got = await api.get(url, **kwargs)
    assert got.status_code == 200, got.text
    return [item["id"] for item in got.json()["items"]]


# ---------------------------------------------------------------- deployments


async def test_list_deployments_filters_and_pages(world: World, seed: Seed) -> None:
    async with client(world) as api:
        first = await new_agent(api, world)
        second = await new_agent(api, world)
        done = deployment(seed, world, first["id"], "completed")
        rolling = deployment(seed, world, first["id"], "rolling", 2)
        other = deployment(seed, world, second["id"], "rolled_back")

        listed = await api.get("/v1/deployments", headers=headers(world))
        assert listed.status_code == 200, listed.text
        items = {item["id"]: item for item in listed.json()["items"]}
        assert set(items) == {done, rolling, other}
        assert items[rolling]["agent_name"] == first["name"]
        assert items[rolling]["agent_id"] == first["id"]
        assert (items[rolling]["config_version"], items[rolling]["status"]) == (2, "rolling")
        assert items[other]["rollback_reason"] == "Loi"

        by_agent = await ids(
            api, "/v1/deployments", headers=headers(world), params={"agent_id": first["id"]}
        )
        assert set(by_agent) == {done, rolling}
        by_status = await ids(
            api, "/v1/deployments", headers=headers(world), params={"status": "rolling"}
        )
        assert by_status == [rolling]

        page = await api.get("/v1/deployments", headers=headers(world), params={"page_size": 2})
        assert page.status_code == 200, page.text
        token = page.json()["next_page_token"]
        assert len(page.json()["items"]) == 2 and token
        rest = await ids(
            api, "/v1/deployments", headers=headers(world), params={"page_token": token}
        )
        assert {item["id"] for item in page.json()["items"]} | set(rest) == {done, rolling, other}
        assert len(rest) == 1


async def test_deployments_other_space_hidden(world: World, seed: Seed) -> None:
    async with client(world) as api:
        agent = await new_agent(api, world)
        row = deployment(seed, world, agent["id"], "completed")
        elsewhere = headers(world, space=world.other_space)
        assert await ids(api, "/v1/deployments", headers=elsewhere) == []
        hidden = await api.get(f"/v1/deployments/{row}", headers=elsewhere)
        assert hidden.status_code == 404, hidden.text
        # A soft-deleted agent's deployments go with it.
        execute(seed, "UPDATE agent.agent_def SET deleted_at = now() WHERE id = %s", agent["id"])
        assert await ids(api, "/v1/deployments", headers=headers(world)) == []


async def test_get_deployment(world: World, seed: Seed) -> None:
    async with client(world) as api:
        agent = await new_agent(api, world)
        row = deployment(seed, world, agent["id"], "pending_approval")
        # A member who only asks reads it, as they read the agent.
        got = await api.get(f"/v1/deployments/{row}", headers=headers(world, "viewer"))
        assert got.status_code == 200, got.text
        body = got.json()
        assert (body["id"], body["agent_name"], body["status"]) == (
            row,
            agent["name"],
            "pending_approval",
        )
        assert got.headers["etag"]
        unknown = await api.get(f"/v1/deployments/{uuid.uuid4()}", headers=headers(world))
        assert unknown.status_code == 404, unknown.text


# ---------------------------------------------------------------- PATCH /v1/agents/{id}


async def test_patch_agent_name_budget(world: World, seed: Seed) -> None:
    async with client(world) as api:
        agent = await new_agent(api, world)
        url = f"/v1/agents/{agent['id']}"
        read = await api.get(url, headers=headers(world))
        patched = await api.patch(
            url,
            headers={**headers(world), "If-Match": read.headers["etag"]},
            json={"name": "Agent moi", "monthly_budget": "1500000.50"},
        )
        assert patched.status_code == 200, patched.text
        assert (patched.json()["name"], patched.json()["monthly_budget"]) == (
            "Agent moi",
            "1500000.50",
        )
        assert patched.json()["code"] == agent["code"]
        # A field left out is kept; an explicit null budget clears it.
        cleared = await api.patch(url, headers=headers(world), json={"monthly_budget": None})
        assert cleared.status_code == 200, cleared.text
        assert (cleared.json()["name"], cleared.json()["monthly_budget"]) == ("Agent moi", None)
        negative = await api.patch(url, headers=headers(world), json={"monthly_budget": "-1"})
        assert negative.status_code == 422, negative.text
        goal = await api.patch(url, headers=headers(world), json={"goal": "x"})
        assert goal.status_code == 422, goal.text
    assert dict(events(seed, agent["id"]))["agent.updated"]["name"] == "Agent moi"


async def test_patch_agent_stale_etag_refused(world: World, seed: Seed) -> None:
    async with client(world) as api:
        agent = await new_agent(api, world)
        url = f"/v1/agents/{agent['id']}"
        read = await api.get(url, headers=headers(world))
        stale = read.headers["etag"]
        first = await api.patch(
            url, headers={**headers(world), "If-Match": stale}, json={"name": "Lan mot"}
        )
        assert first.status_code == 200, first.text
        second = await api.patch(
            url, headers={**headers(world), "If-Match": stale}, json={"name": "Lan hai"}
        )
        assert second.status_code == 412, second.text
        assert second.json()["code"] == "precondition_failed"
    assert execute(seed, "SELECT name FROM agent.agent_def WHERE id = %s", agent["id"]) == [
        ("Lan mot",)
    ]


async def test_patch_agent_without_capability_403(world: World, seed: Seed) -> None:
    async with client(world) as api:
        agent = await new_agent(api, world)
        url = f"/v1/agents/{agent['id']}"
        # Without create_agent: refused before anything is read.
        viewer = await api.patch(url, headers=headers(world, "viewer"), json={"name": "x"})
        assert viewer.status_code == 403, viewer.text
        # create_agent alone does not open someone else's agent (BR-147).
        stranger = await api.patch(url, headers=headers(world, "other"), json={"name": "x"})
        assert stranger.status_code == 403, stranger.text
        elsewhere = await api.patch(
            url, headers=headers(world, space=world.other_space), json={"name": "x"}
        )
        assert elsewhere.status_code == 404, elsewhere.text
    assert execute(seed, "SELECT name FROM agent.agent_def WHERE id = %s", agent["id"]) == [
        (agent["name"],)
    ]


# ---------------------------------------------------------------- :retire


async def test_retire_refused_while_running(world: World, seed: Seed) -> None:
    async with client(world) as api:
        agent = await new_agent(api, world)
        url = f"/v1/agents/{agent['id']}:retire"
        run = await new_run(api, world, agent["id"])
        for status in ("running", "waiting_human"):
            execute(seed, "UPDATE agent.agent_run SET status = %s WHERE id = %s", status, run)
            refused = await api.post(url, headers=headers(world), json={})
            assert refused.status_code == 409, refused.text
            assert refused.json()["code"] == "invalid_state"
        fail(seed, run)
        live = deployment(seed, world, agent["id"], "rolling")
        refused = await api.post(url, headers=headers(world), json={})
        assert refused.status_code == 409, refused.text
        assert refused.json()["code"] == "invalid_state"
        execute(seed, "UPDATE agent.agent_deployment SET status = 'completed' WHERE id = %s", live)
        retired = await api.post(url, headers=headers(world), json={})
        assert retired.status_code == 200, retired.text


async def test_retire_refused_while_agent_call_target(world: World, seed: Seed) -> None:
    async with client(world) as api:
        target = await new_agent(api, world)
        caller = await new_agent(api, world)
        seed.row(
            "agent.agent_trigger",
            org_id=world.org,
            agent_id=uuid.UUID(caller["id"]),
            kind="agent_call",
            condition=f'{{"agent_id": "{target["id"]}"}}',
        )
        refused = await api.post(
            f"/v1/agents/{target['id']}:retire", headers=headers(world), json={}
        )
        assert refused.status_code == 409, refused.text
        assert refused.json()["code"] == "invalid_state"
        assert caller["name"] in refused.json()["detail"]
        assert caller["code"] in refused.json()["detail"]
        # The caller itself is no one's target.
        free = await api.post(f"/v1/agents/{caller['id']}:retire", headers=headers(world), json={})
        assert free.status_code == 200, free.text
    assert execute(seed, "SELECT status FROM agent.agent_def WHERE id = %s", target["id"]) == [
        ("draft",)
    ]


async def test_retire_sets_retired_and_audits(world: World, seed: Seed, audit_log: Any) -> None:
    async with client(world) as api:
        agent = await new_agent(api, world)
        url = f"/v1/agents/{agent['id']}"
        triggers = await api.put(
            f"{url}/triggers",
            headers=headers(world),
            json={"triggers": [{"kind": "schedule", "cron": "0 9 * * 1-5"}]},
        )
        assert triggers.status_code == 200, triggers.text
        done = await new_run(api, world, agent["id"])
        fail(seed, done)

        viewer = await api.post(f"{url}:retire", headers=headers(world, "viewer"), json={})
        assert viewer.status_code == 403, viewer.text
        stranger = await api.post(f"{url}:retire", headers=headers(world, "other"), json={})
        assert stranger.status_code == 403, stranger.text

        retired = await api.post(
            f"{url}:retire", headers=headers(world), json={"reason": "Het nhu cau"}
        )
        assert retired.status_code == 200, retired.text
        assert retired.json()["status"] == "retired"
        assert all(not t["enabled"] for t in retired.json()["triggers"])
        again = await api.post(f"{url}:retire", headers=headers(world), json={})
        assert again.status_code == 409, again.text
        # Runs and the account stay.
        assert execute(seed, "SELECT status FROM agent.agent_run WHERE id = %s", done) == [
            ("failed",)
        ]
        run_again = await api.post(f"{url}/test-runs", headers=headers(world))
        assert run_again.status_code == 409, run_again.text

    [row] = audit_log(world.org, "agent.retired")
    assert (row["actor_id"], row["object_kind"], row["object_id"]) == (
        str(world.owner),
        "agent",
        agent["id"],
    )
    assert row["before"] == {"status": "draft"}
    assert row["after"] == {"status": "retired", "reason": "Het nhu cau"}
    assert dict(events(seed, agent["id"]))["agent.retired"]["previous_status"] == "draft"


# ---------------------------------------------------------------- runs


async def test_runs_has_children(world: World, seed: Seed) -> None:
    async with client(world) as api:
        agent = await new_agent(api, world)
        lead = await new_run(api, world, agent["id"])
        alone = await new_run(api, world, agent["id"])
        child = str(
            seed.row(
                "agent.agent_run",
                org_id=world.org,
                agent_id=uuid.UUID(agent["id"]),
                config_version=1,
                data_space_id=world.space,
                trigger_kind="agent_call",
                parent_run_id=uuid.UUID(lead),
                depth=1,
                status="queued",
            )
        )
        assert await ids(
            api, "/v1/runs", headers=headers(world), params={"has_children": "true"}
        ) == [lead]
        assert set(
            await ids(api, "/v1/runs", headers=headers(world), params={"has_children": "false"})
        ) == {alone, child}
        assert set(await ids(api, "/v1/runs", headers=headers(world))) == {lead, alone, child}

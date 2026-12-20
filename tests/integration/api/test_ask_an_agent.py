"""Ask an agent (UI-29), the agent module's side: the owner's suggested questions and the
`askable` filter of GET /v1/agents."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from . import test_agent as agent_tests
from .conftest import Seed
from .test_agent import AgentWorld, client, execute, new_agent, other_headers, owner_headers

pytestmark = [pytest.mark.integration, pytest.mark.contract]

world = agent_tests.world

CONFIG = {"goal": "So NPL voi bao cao da nop", "limits": {"max_steps": 40}}


async def askable_agent(
    api: httpx.AsyncClient, world: AgentWorld, seed: Seed, **extra: Any
) -> dict[str, Any]:
    created = await new_agent(api, world, config=CONFIG, **extra)
    execute(seed, "UPDATE agent.agent_def SET status = 'running' WHERE id = %s", created["id"])
    return created


async def test_patch_suggested_questions_owner_steward_other_and_428(
    world: AgentWorld, seed: Seed
) -> None:
    async with client(world) as api:
        mine = await new_agent(api, world)
        path = f"/v1/agents/{mine['id']}"
        patched = await api.patch(
            path,
            headers=owner_headers(world),
            json={"suggested_questions": ["  Doanh thu?  ", "B"]},
        )
        assert patched.status_code == 200, patched.text
        assert patched.json()["suggested_questions"] == ["Doanh thu?", "B"]
        assert (await api.get(path, headers=owner_headers(world))).json()[
            "suggested_questions"
        ] == ["Doanh thu?", "B"]

        assert (
            await api.patch(path, headers=other_headers(world), json={"suggested_questions": ["x"]})
        ).status_code == 403
        blind = await api.request(
            "PATCH", path, headers=owner_headers(world), json={"suggested_questions": ["x"]}
        )
        assert blind.status_code == 428, blind.text

        # The steward is the space's, and the agent is another member's.
        execute(
            seed,
            "UPDATE agent.agent_def SET owner_user_id = %s WHERE id = %s",
            world.other,
            mine["id"],
        )
        by_steward = await api.patch(
            path, headers=owner_headers(world), json={"suggested_questions": ["Ky nay?"]}
        )
        assert by_steward.status_code == 200, by_steward.text
        assert by_steward.json()["suggested_questions"] == ["Ky nay?"]


async def test_patch_suggested_questions_validation(world: AgentWorld) -> None:
    bad: list[Any] = [
        [f"q{i}" for i in range(7)],
        ["  "],
        ["x" * 301],
        ["Cung cau", "  Cung cau "],
        None,
    ]
    async with client(world) as api:
        mine = await new_agent(api, world)
        for questions in bad:
            got = await api.patch(
                f"/v1/agents/{mine['id']}",
                headers=owner_headers(world),
                json={"suggested_questions": questions},
            )
            assert got.status_code == 422, (questions, got.text)


async def test_get_agent_and_list_carry_suggested_questions(world: AgentWorld) -> None:
    async with client(world) as api:
        mine = await new_agent(api, world)
        assert mine["suggested_questions"] == []
        await api.patch(
            f"/v1/agents/{mine['id']}",
            headers=owner_headers(world),
            json={"suggested_questions": ["Mot", "Hai"]},
        )
        got = await api.get(f"/v1/agents/{mine['id']}", headers=owner_headers(world))
        assert got.json()["suggested_questions"] == ["Mot", "Hai"]
        listed = await api.get("/v1/agents", headers=owner_headers(world))
        assert listed.json()["items"][0]["suggested_questions"] == ["Mot", "Hai"]


async def test_list_askable_drops_retired_and_versionless(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        ready = await askable_agent(api, world, seed, name="San sang")
        draft = await new_agent(api, world, config=CONFIG, name="Nhap")
        retired = await askable_agent(api, world, seed, name="Da nghi")
        execute(seed, "UPDATE agent.agent_def SET status = 'retired' WHERE id = %s", retired["id"])
        versionless = await askable_agent(api, world, seed, name="Chua co ban")
        execute(
            seed,
            "UPDATE agent.agent_def SET current_config_version = NULL WHERE id = %s",
            versionless["id"],
        )
        url = "/v1/agents?askable=true"
        listed = await api.get(url, headers=owner_headers(world))
        assert [a["id"] for a in listed.json()["items"]] == [ready["id"]]
        every = await api.get("/v1/agents", headers=owner_headers(world))
        assert len(every.json()["items"]) == 4
        assert draft["id"] in {a["id"] for a in every.json()["items"]}

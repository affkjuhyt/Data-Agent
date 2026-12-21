"""Ask an agent (UI-29), the agent module's side: the owner's suggested questions and the
`askable` filter of GET /v1/agents."""

from __future__ import annotations

import uuid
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
        rest = await api.get("/v1/agents?askable=false", headers=owner_headers(world))
        assert {a["id"] for a in rest.json()["items"]} == {
            draft["id"],
            retired["id"],
            versionless["id"],
        }
        assert draft["id"] in {a["id"] for a in every.json()["items"]}


async def ask(api: httpx.AsyncClient, world: AgentWorld, **body: Any) -> httpx.Response:
    return await api.post(
        "/v1/questions", headers=owner_headers(world), json={"text": "Doanh thu quy nay?", **body}
    )


def question_row(seed: Seed, question_id: str) -> tuple[Any, ...]:
    return execute(
        seed, "SELECT agent_id, agent_config_version FROM qa.question WHERE id = %s", question_id
    )[0]


async def test_question_records_agent_version_and_event(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        created = await askable_agent(api, world, seed, name="Agent Hoi")
        version = execute(
            seed,
            "SELECT current_config_version FROM agent.agent_def WHERE id = %s",
            created["id"],
        )[0][0]
        accepted = await ask(api, world, agent_id=created["id"])
        assert accepted.status_code == 202, accepted.text
        question_id = accepted.json()["question_id"]
        agent_id, config_version = question_row(seed, question_id)
        assert (str(agent_id), config_version) == (created["id"], version)
        payload = execute(
            seed,
            "SELECT payload FROM qa.outbox WHERE aggregate_id = %s AND event_type = 'question.received'",
            question_id,
        )[0][0]
        assert (payload["agent_id"], payload["agent_config_version"]) == (created["id"], version)
        got = await api.get(f"/v1/questions/{question_id}", headers=owner_headers(world))
        assert got.json()["agent"] == {
            "id": created["id"],
            "name": "Agent Hoi",
            "config_version": version,
        }


async def test_question_without_agent_has_null_agent(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        accepted = await ask(api, world)
        assert accepted.status_code == 202, accepted.text
        question_id = accepted.json()["question_id"]
        assert question_row(seed, question_id) == (None, None)
        payload = execute(
            seed,
            "SELECT payload FROM qa.outbox WHERE aggregate_id = %s AND event_type = 'question.received'",
            question_id,
        )[0][0]
        assert payload["agent_id"] is None and payload["agent_config_version"] is None
        got = await api.get(f"/v1/questions/{question_id}", headers=owner_headers(world))
        assert got.json()["agent"] is None


async def test_question_with_agent_of_another_space_is_404(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        created = await askable_agent(api, world, seed)
        other_space = seed.row(
            "org.data_space",
            org_id=world.org,
            code=f"DS-X{world.suffix}",
            name="Khac",
            steward_id=world.owner,
        )
        execute(
            seed,
            "UPDATE agent.agent_def SET data_space_id = %s WHERE id = %s",
            other_space,
            created["id"],
        )
        assert (await ask(api, world, agent_id=created["id"])).status_code == 404
        assert (await ask(api, world, agent_id=str(uuid.uuid4()))).status_code == 404


@pytest.mark.parametrize(
    "status", ["draft", "testing", "running", "paused", "locked", "retired", "versionless"]
)
async def test_askable_list_and_question_check_agree(
    world: AgentWorld, seed: Seed, status: str
) -> None:
    async with client(world) as api:
        created = await askable_agent(api, world, seed)
        if status == "versionless":
            execute(
                seed,
                "UPDATE agent.agent_def SET current_config_version = NULL WHERE id = %s",
                created["id"],
            )
        elif status == "locked":
            execute(
                seed,
                "UPDATE agent.agent_def SET status = 'locked', status_before_lock = 'running'"
                " WHERE id = %s",
                created["id"],
            )
        else:
            execute(
                seed, "UPDATE agent.agent_def SET status = %s WHERE id = %s", status, created["id"]
            )
        listed = await api.get("/v1/agents?askable=true", headers=owner_headers(world))
        in_list = created["id"] in {a["id"] for a in listed.json()["items"]}
        posted = await ask(api, world, agent_id=created["id"])
        assert in_list == (posted.status_code == 202), posted.text
        assert in_list == (status == "running")
        if not in_list:
            assert posted.status_code == 409
            assert posted.json()["code"] == "invalid_state"


async def test_follow_up_may_change_agent(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        created = await askable_agent(api, world, seed)
        first = (await ask(api, world, agent_id=created["id"])).json()
        second = await ask(api, world, conversation_id=first["conversation_id"])
        assert second.status_code == 202, second.text
        assert str(question_row(seed, first["question_id"])[0]) == created["id"]
        assert question_row(seed, second.json()["question_id"]) == (None, None)


async def test_reopened_turns_say_which_agent_was_asked(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        created = await askable_agent(api, world, seed)
        first = (await ask(api, world, agent_id=created["id"])).json()
        await ask(api, world, conversation_id=first["conversation_id"])
        detail = await api.get(
            f"/v1/conversations/{first['conversation_id']}", headers=owner_headers(world)
        )
        assert detail.status_code == 200, detail.text
        assert [t["agent_id"] for t in detail.json()["turns"]] == [created["id"], None]


async def test_unknown_field_still_refused(world: AgentWorld) -> None:
    async with client(world) as api:
        assert (await ask(api, world, agent="x")).status_code == 422

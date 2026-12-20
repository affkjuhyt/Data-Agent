"""Agent templates against PostgreSQL: the three built in code, the organisation's own saved from
an agent, and who may rename or delete them."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest

from . import test_agent as agent_tests
from .conftest import Seed
from .test_agent import AgentWorld, client, execute, new_agent, other_headers, owner_headers

pytestmark = [pytest.mark.integration, pytest.mark.contract]
world = agent_tests.world

CONFIG_KEYS = {
    "goal",
    "skill_ids",
    "autonomy",
    "checkpoints",
    "denied_actions",
    "limits",
    "model_by_task",
    "tools",
}


def template_row(seed: Seed, org: uuid.UUID, creator: uuid.UUID, name: str, **config: Any) -> str:
    return str(
        seed.row(
            "agent.agent_template",
            org_id=org,
            name=name,
            kind="analysis",
            config=json.dumps({"goal": "g", **config}),
            created_by=creator,
        )
    )


def admin_headers(seed: Seed, world: AgentWorld) -> dict[str, str]:
    name = f"admin-{world.suffix}"
    user = seed.row(
        "org.app_user",
        org_id=world.org,
        external_id=f"kc-{name}",
        username=name,
        display_name=name,
        status="active",
    )
    role = seed.row(
        "org.role",
        org_id=world.org,
        code=f"ADM{world.suffix}",
        name="Admin",
        capabilities=["ask", "admin"],
    )
    seed.row("org.user_role", org_id=world.org, user_id=user, role_id=role, source="manual")
    seed.row(
        "org.data_space_member",
        org_id=world.org,
        data_space_id=world.space,
        principal_type="user",
        principal_id=user,
        role_id=role,
    )
    return {"Authorization": f"Bearer kc-{name}", "X-Data-Space": str(world.space)}


async def etag_of(api: httpx.AsyncClient, path: str, headers: dict[str, str]) -> dict[str, str]:
    read = await api.get(path, headers=headers)
    assert read.status_code == 200, read.text
    return {**headers, "If-Match": read.headers["ETag"]}


async def test_builtins_listed_for_a_new_org_without_rows(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        listed = await api.get("/v1/agent-templates", headers=owner_headers(world))
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert [i["source"] for i in body["items"]] == ["builtin"] * 3
    assert body["counts"] == {"builtin": 3, "org": 0}
    assert body["next_page_token"] is None
    assert not any(i["can_edit"] or i["can_delete"] for i in body["items"])
    assert execute(seed, "SELECT count(*) FROM agent.agent_template") == [(0,)]


async def test_save_as_template_drops_data_scope_and_is_a_snapshot(
    world: AgentWorld, seed: Seed
) -> None:
    seed.row(
        "context.metric",
        org_id=world.org,
        data_space_id=world.space,
        code="NPL_RATIO",
        owner_id=world.owner,
    )
    tools = [{"tool": "query", "permission_level": "read"}]
    async with client(world) as api:
        item = await new_agent(
            api,
            world,
            config={
                "goal": "Doi soat so lieu",
                "data_scope": {"metrics": ["NPL_RATIO"]},
                "tools": tools,
            },
        )
        saved = await api.post(
            f"/v1/agents/{item['id']}:save-as-template",
            headers=owner_headers(world),
            json={"name": "Mau doi soat", "description": "Cho nhom ke toan"},
        )
        assert saved.status_code == 201, saved.text
        template = saved.json()
        assert template["source"] == "org" and template["name"] == "Mau doi soat"
        assert template["from_agent_id"] == item["id"] and template["kind"] == "reconcile"
        assert template["can_edit"] and template["can_delete"]
        assert set(template["config"]) == CONFIG_KEYS
        assert template["config"]["goal"] == "Doi soat so lieu"
        assert [t["tool"] for t in template["config"]["tools"]] == ["query"]
        assert execute(
            seed,
            "SELECT config ? 'data_scope' FROM agent.agent_template WHERE id = %s",
            template["id"],
        ) == [(False,)]

        edited = await api.post(
            f"/v1/agents/{item['id']}/configs",
            headers=owner_headers(world),
            json={"goal": "Muc tieu moi"},
        )
        assert edited.status_code == 201, edited.text
        again = await api.get(f"/v1/agent-templates/{template['id']}", headers=owner_headers(world))
        assert again.json()["config"]["goal"] == "Doi soat so lieu"

        defaulted = await api.post(
            f"/v1/agents/{item['id']}:save-as-template", headers=owner_headers(world)
        )
        assert defaulted.status_code == 201 and defaulted.json()["name"] == item["name"]
        # A draft agent serves its newest version, so the new snapshot has the new goal.
        assert defaulted.json()["config"]["goal"] == "Muc tieu moi"


async def test_steward_saves_others_agent_as_template(world: AgentWorld) -> None:
    async with client(world) as api:
        made = await api.post(
            "/v1/agents",
            headers=other_headers(world),
            json={
                "code": f"mine-{uuid.uuid4().hex[:6]}",
                "name": "Cua toi",
                "kind": "report",
                "config": {"goal": "g"},
            },
        )
        assert made.status_code == 201, made.text
        theirs = made.json()["id"]
        assert (await api.get(f"/v1/agents/{theirs}", headers=owner_headers(world))).json()[
            "can_manage"
        ] is True
        assert (await api.get(f"/v1/agents/{theirs}", headers=other_headers(world))).json()[
            "can_manage"
        ] is True

        by_steward = await api.post(
            f"/v1/agents/{theirs}:save-as-template", headers=owner_headers(world)
        )
        assert by_steward.status_code == 201, by_steward.text

        stewards = await new_agent(api, world, config={"goal": "g"})
        assert (await api.get(f"/v1/agents/{stewards['id']}", headers=other_headers(world))).json()[
            "can_manage"
        ] is False
        refused = await api.post(
            f"/v1/agents/{stewards['id']}:save-as-template", headers=other_headers(world)
        )
        assert refused.status_code == 403, refused.text


async def test_template_detail_marks_invisible_skills(world: AgentWorld, seed: Seed) -> None:
    elsewhere = seed.row(
        "org.data_space",
        org_id=world.org,
        code=f"DS-X{world.suffix}",
        name="X",
        steward_id=world.owner,
    )

    def make_skill(code: str, space: uuid.UUID) -> uuid.UUID:
        return seed.row(
            "skill.skill",
            org_id=world.org,
            data_space_id=space,
            code=code,
            name=f"Skill {code}",
            category="custom",
            scope="data_space",
            owner_id=world.owner,
        )

    here, away = make_skill("here", world.space), make_skill("away", elsewhere)
    template = template_row(
        seed, world.org, world.owner, "Co ky nang", skill_ids=[str(here), str(away)]
    )
    async with client(world) as api:
        read = await api.get(f"/v1/agent-templates/{template}", headers=owner_headers(world))
    assert read.status_code == 200, read.text
    assert read.json()["skill_count"] == 2
    assert read.json()["skills"] == [
        {"id": str(here), "name": "Skill here", "visible": True},
        {"id": str(away), "name": None, "visible": False},
    ]


async def test_list_filters_source_and_q(world: AgentWorld, seed: Seed) -> None:
    template_row(seed, world.org, world.owner, "Alpha mau")
    template_row(seed, world.org, world.owner, "Beta mau")
    headers = owner_headers(world)
    async with client(world) as api:

        async def listed(**query: Any) -> dict[str, Any]:
            response = await api.get("/v1/agent-templates", headers=headers, params=query)
            assert response.status_code == 200, response.text
            body: dict[str, Any] = response.json()
            return body

        everything = await listed()
        assert everything["counts"] == {"builtin": 3, "org": 2}
        assert [i["source"] for i in everything["items"]] == ["builtin"] * 3 + ["org"] * 2

        only_org = await listed(source="org")
        assert [i["name"] for i in only_org["items"]] == ["Beta mau", "Alpha mau"]
        assert only_org["counts"] == {"builtin": 3, "org": 2}

        assert len((await listed(source="builtin"))["items"]) == 3

        by_name = await listed(q="alpha")
        assert [i["name"] for i in by_name["items"]] == ["Alpha mau"]
        assert by_name["counts"] == {"builtin": 0, "org": 1}

        by_builtin = await listed(q="Phân tích")
        assert by_builtin["counts"] == {"builtin": 1, "org": 0}

        assert (await listed(q="100%"))["counts"] == {"builtin": 0, "org": 0}

        first = await listed(page_size=1)
        assert [i["source"] for i in first["items"]] == ["builtin"] * 3 + ["org"]
        assert first["next_page_token"]
        second = await listed(page_size=1, page_token=first["next_page_token"])
        assert [i["name"] for i in second["items"]] == ["Alpha mau"]
        assert second["next_page_token"] is None


async def test_builtin_patch_and_delete_are_409(world: AgentWorld) -> None:
    async with client(world) as api:
        headers = owner_headers(world)
        builtin = (await api.get("/v1/agent-templates", headers=headers)).json()["items"][0]["id"]
        path = f"/v1/agent-templates/{builtin}"
        patched = await api.patch(
            path, headers=await etag_of(api, path, headers), json={"name": "Doi ten"}
        )
        assert patched.status_code == 409 and patched.json()["code"] == "invalid_state"
        deleted = await api.delete(path, headers=headers)
        assert deleted.status_code == 409 and deleted.json()["code"] == "invalid_state"


async def test_patch_template_without_if_match_is_428(world: AgentWorld, seed: Seed) -> None:
    template = template_row(seed, world.org, world.owner, "Mau")
    async with client(world) as api:
        path = f"/v1/agent-templates/{template}"
        headers = owner_headers(world)
        # api.request, not api.patch: the conftest's patch adds If-Match.
        missing = await api.request("PATCH", path, headers=headers, json={"name": "Moi"})
        assert missing.status_code == 428, missing.text
        renamed = await api.patch(
            path,
            headers=await etag_of(api, path, headers),
            json={"name": "Moi", "description": "Mo ta"},
        )
        assert renamed.status_code == 200, renamed.text
        assert (renamed.json()["name"], renamed.json()["description"]) == ("Moi", "Mo ta")
        stale = await api.patch(
            path, headers={**headers, "If-Match": 'W/"stale"'}, json={"name": "Khac"}
        )
        assert stale.status_code == 412
        null_name = await api.patch(
            path, headers=await etag_of(api, path, headers), json={"name": None}
        )
        assert null_name.status_code == 422


async def test_rename_others_template_403_admin_deletes(world: AgentWorld, seed: Seed) -> None:
    template = template_row(seed, world.org, world.owner, "Cua owner")
    path = f"/v1/agent-templates/{template}"
    async with client(world) as api:
        mine = other_headers(world)
        view = await api.get(path, headers=mine)
        assert view.json()["can_edit"] is False and view.json()["can_delete"] is False
        refused = await api.patch(path, headers=await etag_of(api, path, mine), json={"name": "X"})
        assert refused.status_code == 403, refused.text
        assert (await api.delete(path, headers=mine)).status_code == 403

        admin = admin_headers(seed, world)
        assert (await api.get(path, headers=admin)).json()["can_delete"] is True
        assert (await api.delete(path, headers=admin)).status_code == 204
        listed = await api.get("/v1/agent-templates", headers=owner_headers(world))
        assert listed.json()["counts"]["org"] == 0
        assert (await api.get(path, headers=owner_headers(world))).status_code == 404


async def test_template_of_other_org_is_404(world: AgentWorld, seed: Seed) -> None:
    foreign_org = seed.org()
    foreign = template_row(seed, foreign_org, world.owner, "Cua to chuc khac")
    async with client(world) as api:
        headers = owner_headers(world)
        path = f"/v1/agent-templates/{foreign}"
        assert (await api.get(path, headers=headers)).status_code == 404
        assert (await api.delete(path, headers=headers)).status_code == 404
        assert (await api.get("/v1/agent-templates", headers=headers)).json()["counts"]["org"] == 0


async def test_template_writes_audit_and_outbox(
    world: AgentWorld, seed: Seed, audit_log: Any
) -> None:
    async with client(world) as api:
        headers = owner_headers(world)
        item = await new_agent(api, world, config={"goal": "g"})
        saved = await api.post(
            f"/v1/agents/{item['id']}:save-as-template", headers=headers, json={"name": "Mau"}
        )
        template = saved.json()["id"]
        path = f"/v1/agent-templates/{template}"
        assert (
            await api.patch(path, headers=await etag_of(api, path, headers), json={"name": "Mau 2"})
        ).status_code == 200
        assert (await api.delete(path, headers=headers)).status_code == 204

    events = execute(
        seed,
        "SELECT event_type FROM agent.outbox WHERE aggregate_id = %s ORDER BY created_at, id",
        template,
    )
    assert events == [
        ("agent_template.saved",),
        ("agent_template.updated",),
        ("agent_template.deleted",),
    ]
    for action in ("saved", "updated", "deleted"):
        rows = audit_log(world.org, f"agent_template.{action}")
        assert [(r["object_kind"], r["object_id"], r["actor_id"]) for r in rows] == [
            ("agent_template", template, str(world.owner))
        ]
    assert audit_log(world.org, "agent_template.updated")[0]["before"] == {
        "name": "Mau",
        "description": None,
    }

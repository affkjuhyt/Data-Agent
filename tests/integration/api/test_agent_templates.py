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
from .test_agent import AgentWorld, client, events, execute, new_agent, other_headers, owner_headers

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


async def test_template_keeps_model_routing_but_not_tool_targets(world: AgentWorld) -> None:
    target = str(uuid.uuid4())
    async with client(world) as api:
        item = await new_agent(
            api,
            world,
            config={
                "goal": "g",
                "model_by_task": {"plan": "main"},
                "tools": [
                    {"tool": "query", "permission_level": "read", "allowed_targets": [target]}
                ],
            },
        )
        saved = await api.post(
            f"/v1/agents/{item['id']}:save-as-template", headers=owner_headers(world)
        )
    assert saved.status_code == 201, saved.text
    config = saved.json()["config"]
    assert config["model_by_task"] == {"plan": "main"}
    assert [t["allowed_targets"] for t in config["tools"]] == [None]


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
    assert "Skill away" not in read.text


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
        # api.request, not api.patch: the conftest's patch adds If-Match.
        blind = await api.request("PATCH", path, headers=headers, json={"name": "Doi ten"})
        assert blind.status_code == 409 and blind.json()["code"] == "invalid_state"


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


def make_skill(
    seed: Seed, world: AgentWorld, code: str, space: uuid.UUID, scope: str, owner: uuid.UUID
) -> uuid.UUID:
    return seed.row(
        "skill.skill",
        org_id=world.org,
        data_space_id=space,
        code=code,
        name=f"Skill {code}",
        category="custom",
        scope=scope,
        owner_id=owner,
    )


def use_count(seed: Seed, template: str) -> int:
    return int(
        execute(seed, "SELECT use_count FROM agent.agent_template WHERE id = %s", template)[0][0]
    )


async def test_create_from_template_uses_snapshot_and_counts(world: AgentWorld, seed: Seed) -> None:
    tools = [{"tool": "query", "permission_level": "read", "requires_checkpoint": True}]
    template = template_row(
        seed,
        world.org,
        world.owner,
        "Mau",
        autonomy="propose_approve",
        checkpoints=["send_external"],
        tools=tools,
    )
    async with client(world) as api:
        made = await api.post(
            "/v1/agents",
            headers=owner_headers(world),
            json={"code": "from-tpl", "name": "A", "kind": "analysis", "template_ref": template},
        )
        assert made.status_code == 201, made.text
        body = made.json()
        assert body["template_ref"] == template and body["skipped_skills"] == []
        config = body["current_config"]
        assert (config["goal"], config["data_scope"]) == ("g", {})
        assert config["checkpoints"] == ["send_external"]
        assert [(t["tool"], t["requires_checkpoint"]) for t in config["tools"]] == [("query", True)]
    assert use_count(seed, template) == 1


async def test_use_template_in_other_space_skips_invisible_skills(
    world: AgentWorld, seed: Seed
) -> None:
    elsewhere = seed.row(
        "org.data_space",
        org_id=world.org,
        code=f"DS-X{world.suffix}",
        name="X",
        steward_id=world.owner,
    )
    away = make_skill(seed, world, "away", elsewhere, "data_space", world.owner)
    here = make_skill(seed, world, "here", world.space, "data_space", world.owner)
    template = template_row(seed, world.org, world.owner, "Mau", skill_ids=[str(away), str(here)])
    async with client(world) as api:
        made = await api.post(
            "/v1/agents",
            headers=owner_headers(world),
            json={"code": "tpl-skills", "name": "A", "kind": "analysis", "template_ref": template},
        )
    assert made.status_code == 201, made.text
    assert made.json()["skipped_skills"] == [str(away)]
    assert "Skill away" not in made.text
    assert made.json()["current_config"]["skill_ids"] == [str(here)]


async def test_create_from_template_kind_mismatch_is_422(world: AgentWorld, seed: Seed) -> None:
    template = template_row(seed, world.org, world.owner, "Mau")
    async with client(world) as api:
        mismatch = await api.post(
            "/v1/agents",
            headers=owner_headers(world),
            json={"code": "tpl-kind", "name": "A", "kind": "report", "template_ref": template},
        )
        unknown = await api.post(
            "/v1/agents",
            headers=owner_headers(world),
            json={
                "code": "tpl-none",
                "name": "A",
                "kind": "report",
                "template_ref": str(uuid.uuid4()),
            },
        )
    assert mismatch.status_code == 422, mismatch.text
    assert [e["field"] for e in mismatch.json()["errors"]] == ["kind"]
    assert unknown.status_code == 422
    assert [e["field"] for e in unknown.json()["errors"]] == ["template_ref"]
    assert use_count(seed, template) == 0


async def test_draft_from_template_does_not_count(world: AgentWorld, seed: Seed) -> None:
    away = make_skill(
        seed,
        world,
        "away",
        seed.row(
            "org.data_space",
            org_id=world.org,
            code=f"DS-Y{world.suffix}",
            name="Y",
            steward_id=world.owner,
        ),
        "data_space",
        world.owner,
    )
    template = template_row(seed, world.org, world.owner, "Mau", skill_ids=[str(away)])
    async with client(world) as api:
        draft = await api.post(
            "/v1/agents:draft-from-text",
            headers=owner_headers(world),
            json={"description": "Bat ky", "template_ref": template},
        )
    assert draft.status_code == 200, draft.text
    body = draft.json()
    assert body["goal"] == "g" and body["data_scope"] == {} and body["template_ref"] == template
    assert body["skill_ids"] == [] and body["out_of_scope"] == [str(away)]
    assert "Skill away" not in draft.text
    assert use_count(seed, template) == 0


async def test_builtin_use_count_counts_agents(world: AgentWorld) -> None:
    async with client(world) as api:
        headers = owner_headers(world)
        builtin = (await api.get("/v1/agent-templates", headers=headers)).json()["items"][0]["id"]
        started = await api.post(
            "/v1/me/onboarding:try-agent", headers=headers, json={"template_ref": builtin}
        )
        assert started.status_code == 202, started.text
        items = (await api.get("/v1/agent-templates", headers=headers)).json()["items"]
    assert [i["use_count"] for i in items] == [1, 0, 0]


async def test_try_agent_with_template_id_creates_full_config(
    world: AgentWorld, seed: Seed
) -> None:
    template = template_row(
        seed,
        world.org,
        world.owner,
        "Mau thu",
        checkpoints=["send_external"],
        tools=[{"tool": "query", "permission_level": "read"}],
    )
    async with client(world) as api:
        headers = owner_headers(world)
        started = await api.post(
            "/v1/me/onboarding:try-agent", headers=headers, json={"template_ref": template}
        )
        assert started.status_code == 202, started.text
        item = (await api.get(f"/v1/agents/{started.json()['agent_id']}", headers=headers)).json()
        run = (await api.get(f"/v1/runs/{started.json()['run_id']}", headers=headers)).json()
    assert (item["name"], item["kind"], item["template_ref"]) == ("Mau thu", "analysis", template)
    assert item["current_config"]["checkpoints"] == ["send_external"]
    assert [t["tool"] for t in item["current_config"]["tools"]] == ["query"]
    assert run["is_test"] is True
    assert use_count(seed, template) == 1


@pytest.mark.parametrize(
    ("config", "code"),
    [
        (
            {"tools": [{"tool": "write", "permission_level": "write_derived"}]},
            "business_rule_violated",
        ),
        ({"limits": {"max_steps": 600}}, "business_rule_violated"),
    ],
)
async def test_try_agent_runs_the_same_checks_as_create_agent(
    world: AgentWorld, seed: Seed, config: dict[str, Any], code: str
) -> None:
    template = template_row(seed, world.org, world.owner, "Mau xau", **config)
    async with client(world) as api:
        headers = owner_headers(world)
        created = await api.post(
            "/v1/agents",
            headers=headers,
            json={"code": "bad-tpl", "name": "A", "kind": "analysis", "template_ref": template},
        )
        tried = await api.post(
            "/v1/me/onboarding:try-agent", headers=headers, json={"template_ref": template}
        )
    assert (created.status_code, created.json()["code"]) == (422, code), created.text
    assert (tried.status_code, tried.json()["code"]) == (422, code), tried.text
    assert use_count(seed, template) == 0


async def test_try_agent_unknown_template_is_422(world: AgentWorld) -> None:
    async with client(world) as api:
        refused = await api.post(
            "/v1/me/onboarding:try-agent",
            headers=owner_headers(world),
            json={"template_ref": str(uuid.uuid4())},
        )
    assert refused.status_code == 422 and refused.json()["code"] == "invalid_request"


async def test_onboarding_has_no_templates_field(world: AgentWorld) -> None:
    async with client(world) as api:
        view = await api.get("/v1/me/onboarding", headers=owner_headers(world))
    assert "templates" not in view.json()


async def copy_of(
    api: httpx.AsyncClient, world: AgentWorld, source: str, code: str, headers: dict[str, str]
) -> httpx.Response:
    return await api.post(
        f"/v1/agents/{source}:copy", headers=headers, json={"code": code, "name": "Ban sao"}
    )


async def test_copy_is_a_draft_owned_by_copier_with_data_scope(
    world: AgentWorld, seed: Seed, audit_log: Any
) -> None:
    seed.row(
        "context.metric",
        org_id=world.org,
        data_space_id=world.space,
        code="NPL_RATIO",
        owner_id=world.owner,
    )
    async with client(world) as api:
        source = await new_agent(
            api,
            world,
            config={
                "goal": "Doi soat",
                "data_scope": {"metrics": ["NPL_RATIO"]},
                "tools": [{"tool": "query", "permission_level": "read"}],
            },
        )
        copied = await copy_of(api, world, source["id"], "copy-1", other_headers(world))
    assert copied.status_code == 201, copied.text
    body = copied.json()
    assert body["status"] == "draft" and body["owner_user_id"] == str(world.other)
    assert (body["code"], body["name"], body["kind"]) == ("copy-1", "Ban sao", "reconcile")
    assert body["template_ref"] is None and body["skipped_skills"] == []
    config = body["current_config"]
    assert config["data_scope"] == {"metrics": ["NPL_RATIO"]} and config["goal"] == "Doi soat"
    assert [t["tool"] for t in config["tools"]] == ["query"]
    copied_events = [p for _, kind, p in events(seed, body["id"]) if kind == "agent.copied"]
    assert [p["from_agent_id"] for p in copied_events] == [source["id"]]
    assert audit_log(world.org, "agent.copied")[0]["object_id"] == body["id"]


async def test_copy_skips_triggers_memory_runs(world: AgentWorld, seed: Seed) -> None:
    async with client(world) as api:
        headers = owner_headers(world)
        source = await new_agent(api, world, config={"goal": "g"}, monthly_budget="100")
        triggers = await api.put(
            f"/v1/agents/{source['id']}/triggers",
            headers=headers,
            json={"triggers": [{"kind": "manual"}]},
        )
        assert triggers.status_code == 200, triggers.text
        memory = await api.post(
            f"/v1/agents/{source['id']}/memories",
            headers=headers,
            json={"scope": "agent", "kind": "decision", "content": "Ghi nho"},
        )
        assert memory.status_code == 201, memory.text
        await started_run_of(api, world, source["id"])
        copied = await copy_of(api, world, source["id"], "copy-2", headers)
    assert copied.status_code == 201, copied.text
    new_id = copied.json()["id"]
    assert copied.json()["monthly_budget"] is None and copied.json()["triggers"] == []
    for table in ("agent_trigger", "agent_memory", "agent_run"):
        assert execute(seed, f"SELECT count(*) FROM agent.{table} WHERE agent_id = %s", new_id) == [
            (0,)
        ]


async def started_run_of(api: httpx.AsyncClient, world: AgentWorld, agent_id: str) -> None:
    accepted = await api.post(f"/v1/agents/{agent_id}/test-runs", headers=owner_headers(world))
    assert accepted.status_code == 202, accepted.text


async def test_copy_duplicate_code_is_409(world: AgentWorld) -> None:
    async with client(world) as api:
        source = await new_agent(api, world, config={"goal": "g"})
        duplicate = await copy_of(api, world, source["id"], source["code"], owner_headers(world))
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["code"] == "conflict"


async def test_copy_drops_others_personal_skills(world: AgentWorld, seed: Seed) -> None:
    shared = make_skill(seed, world, "shared", world.space, "data_space", world.owner)
    theirs = make_skill(seed, world, "theirs", world.space, "personal", world.owner)
    async with client(world) as api:
        source = await new_agent(
            api,
            world,
            config={"goal": "g", "skill_ids": [str(shared), str(theirs)]},
        )
        copied = await copy_of(api, world, source["id"], "copy-3", other_headers(world))
    assert copied.status_code == 201, copied.text
    assert copied.json()["skipped_skills"] == [str(theirs)]
    assert "Skill theirs" not in copied.text
    assert copied.json()["current_config"]["skill_ids"] == [str(shared)]

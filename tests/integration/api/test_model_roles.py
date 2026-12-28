"""Provider keys, model lists and agent roles applied to LiteLLM, against PostgreSQL (UC-11-05,
BR-180, D116). OpenBao, the vendors and LiteLLM are stand-ins: nothing leaves the test."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from services.api.kernel import openbao
from services.api.modules.governance import gateway, vendors

from .test_model_providers import PUBLIC_HOST, Org, client, gov  # noqa: F401

pytestmark = [pytest.mark.integration, pytest.mark.contract]

KEY = "sk-test-0123456789"


class Vault:
    def __init__(self) -> None:
        self.kv: dict[str, dict[str, Any]] = {}

    def write_kv(self, path: str, data: dict[str, Any], *, mount: str = "secret") -> None:
        self.kv[f"{mount}/{path}"] = dict(data)

    def read_kv(self, path: str, *, mount: str = "secret") -> dict[str, Any]:
        return self.kv[f"{mount}/{path}"]

    def purge_kv(self, path: str, *, mount: str = "secret") -> None:
        self.kv.pop(f"{mount}/{path}", None)


class LiteLLM:
    """config.yaml's local deployments plus whatever /model/new adds."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = [
            {
                "model_name": role,
                "litellm_params": {
                    "model": "openai/agent-main",
                    "api_base": "http://10.10.55.101:8001/v1",
                },
                "model_info": {
                    "id": f"cfg-{role}",
                    "dataagent_profile": "qwen3.6",
                    "max_input_tokens": 32768,
                },
            }
            for role in ("planner", "responder", "text_to_sql")
        ]
        self.calls: list[tuple[str, str]] = []
        self.down = False

    async def __call__(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        if self.down:
            raise gateway.GatewayUnavailable("Không kết nối được cổng mô hình LiteLLM.")
        self.calls.append((method, path))
        if path == "/model/info":
            return {"data": self.rows}
        assert body is not None
        if path == "/model/delete":
            self.rows = [r for r in self.rows if r["model_info"]["id"] != body["id"]]
        elif path == "/model/new":
            self.rows.append(body)
        return {}

    def assigned(self, role: str) -> dict[str, Any] | None:
        return next(
            (
                r
                for r in self.rows
                if r["model_name"] == role and r["model_info"]["id"].startswith("dataagent-")
            ),
            None,
        )


@pytest.fixture
def world(gov: Org, monkeypatch: pytest.MonkeyPatch) -> tuple[Org, Vault, LiteLLM]:  # noqa: F811
    vault, litellm = Vault(), LiteLLM()
    monkeypatch.setattr(openbao, "vault", lambda: vault)
    monkeypatch.setattr(gateway, "_litellm", litellm)
    monkeypatch.setenv("LLM_GATEWAY_ORG_ID", str(gov.org))
    return gov, vault, litellm


def _local(org: Org, **values: Any) -> uuid.UUID:
    return org.provider(
        code=f"ollama-{uuid.uuid4().hex[:4]}",
        endpoint="http://ollama:11434/v1",
        enabled=True,
        **values,
    )


def _frontier(org: Org, vault: Vault, **values: Any) -> uuid.UUID:
    ref = f"secret/tenants/{org.org}/providers/claude"
    vault.kv[ref] = {"api_key": KEY}
    base: dict[str, Any] = {
        "code": f"claude-{uuid.uuid4().hex[:4]}",
        "kind": "frontier",
        "api_style": "anthropic_messages",
        "endpoint": f"https://{PUBLIC_HOST}/v1",
        "secret_ref": ref,
        "data_region": "us",
        "zero_retention": True,
        "max_classification": "public",
        "enabled": True,
        "enabled_by": org.users["admin2"],
        "approved_by": org.users["officer"],
        "approved_at": "2026-12-01T00:00:00Z",
    }
    base.update(values)
    return org.provider(**base)


async def test_presets_are_data_the_admin_reads(world: tuple[Org, Vault, LiteLLM]) -> None:
    org, _, _ = world
    async with client(org) as api:
        presets = await api.get("/v1/admin/model-provider-presets", headers=org.headers("admin"))
        assert presets.status_code == 200, presets.text
        by_id = {p["id"]: p for p in presets.json()}
        assert {"openai", "anthropic", "gemini", "qwen", "deepseek", "ollama", "vllm"} <= set(by_id)
        assert by_id["gemini"]["api_style"] == "google_genai"
        assert by_id["ollama"]["kind"] == "on_prem"
        denied = await api.get("/v1/admin/model-provider-presets", headers=org.headers("analyst"))
        assert denied.status_code == 403


async def test_a_pasted_key_goes_to_openbao_and_never_comes_back(
    world: tuple[Org, Vault, LiteLLM],
) -> None:
    org, vault, _ = world
    async with client(org) as api:
        made = await api.post(
            "/v1/admin/model-providers",
            json={
                "code": "deepseek",
                "display_name": "DeepSeek",
                "kind": "frontier",
                "endpoint": f"https://{PUBLIC_HOST}/v1",
                "data_region": "cn",
                "zero_retention": True,
                "api_key": KEY,
            },
            headers=org.headers("admin"),
        )
        assert made.status_code == 201, made.text
        assert KEY not in made.text and made.json()["has_api_key"] is True
        provider = made.json()["id"]
        ref = org.one("SELECT secret_ref FROM governance.model_provider WHERE id = %s", provider)
        assert ref.startswith(f"secret/tenants/{org.org}/providers/{provider}/key-")
        assert vault.kv[ref] == {"api_key": KEY}

        # An approved, enabled frontier provider whose key is replaced is off until approved again.
        with org.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE governance.model_provider SET approved_by = %s, approved_at = now(),"
                " enabled = true, enabled_by = %s WHERE id = %s",
                (str(org.users["officer"]), str(org.users["admin2"]), provider),
            )
        rotated = await api.put(
            f"/v1/admin/model-providers/{provider}/api-key",
            json={"api_key": "sk-new"},
            headers=org.headers("admin"),
        )
        assert rotated.status_code == 200, rotated.text
        assert "sk-new" not in rotated.text
        assert rotated.json()["enabled"] is False and rotated.json()["approved_at"] is None
        new_ref = org.one(
            "SELECT secret_ref FROM governance.model_provider WHERE id = %s", provider
        )
        assert new_ref != ref and ref not in vault.kv and vault.kv[new_ref] == {"api_key": "sk-new"}

        listed = await api.get("/v1/admin/model-providers", headers=org.headers("admin"))
        assert "sk-new" not in listed.text and KEY not in listed.text


async def test_the_model_list_is_read_with_the_stored_key(
    world: tuple[Org, Vault, LiteLLM], monkeypatch: pytest.MonkeyPatch
) -> None:
    org, vault, _ = world
    provider = _frontier(
        org, vault, api_style="google_genai", endpoint=f"https://{PUBLIC_HOST}/v1beta"
    )
    sent: list[tuple[str, str, dict[str, str]]] = []

    def answer(
        row: Any, method: str, url: str, headers: dict[str, str], payload: Any = None
    ) -> Any:
        sent.append((method, url, headers))
        return {
            "models": [
                {
                    "name": "models/gemini-2.5-pro",
                    "supportedGenerationMethods": ["generateContent"],
                },
                {
                    "name": "models/text-embedding-004",
                    "supportedGenerationMethods": ["embedContent"],
                },
            ]
        }

    monkeypatch.setattr(vendors, "_call", answer)
    async with client(org) as api:
        listed = await api.get(
            f"/v1/admin/model-providers/{provider}/models", headers=org.headers("admin")
        )
        assert listed.status_code == 200, listed.text
        assert listed.json()["models"] == ["gemini-2.5-pro"] and KEY not in listed.text
        assert sent[0][:2] == ("GET", f"https://{PUBLIC_HOST}/v1beta/models?pageSize=1000")
        assert sent[0][2]["x-goog-api-key"] == KEY

        def refused(*_: Any, **__: Any) -> Any:
            raise vendors.ProviderUnavailable(vendors._reason(vendors._Status(401)))

        monkeypatch.setattr(vendors, "_call", refused)
        failed = await api.get(
            f"/v1/admin/model-providers/{provider}/models", headers=org.headers("admin")
        )
        assert failed.status_code == 503
        assert "Khoá API bị từ chối" in failed.json()["detail"]


async def test_a_local_model_serves_a_role_and_goes_back(world: tuple[Org, Vault, LiteLLM]) -> None:
    org, _, litellm = world
    provider = _local(org)
    async with client(org) as api:
        before = await api.get("/v1/admin/model-roles", headers=org.headers("admin"))
        assert before.status_code == 200, before.text
        roles = {r["role"]: r for r in before.json()["roles"]}
        assert before.json()["can_assign"] is True
        assert roles["planner"]["serving"]["source"] == "local"
        assert roles["planner"]["local"]["max_input_tokens"] == 32768

        put = await api.put(
            "/v1/admin/model-roles/planner",
            json={"provider_id": str(provider), "model_name": "qwen3:32b"},
            headers=org.headers("admin"),
        )
        assert put.status_code == 200, put.text
        served = litellm.assigned("planner")
        assert served is not None
        assert served["litellm_params"]["model"] == "openai/qwen3:32b"
        assert served["litellm_params"]["api_base"] == "http://ollama:11434/v1"
        assert (
            served["model_info"]["order"] == 1
            and served["model_info"]["dataagent_frontier"] is False
        )
        planner = {r["role"]: r for r in put.json()["roles"]}["planner"]
        assert planner["serving"]["source"] == "assigned" and planner["drift"] is False
        assert planner["assignment"]["model_name"] == "qwen3:32b"

        back = await api.delete("/v1/admin/model-roles/planner", headers=org.headers("admin"))
        assert back.status_code == 200, back.text
        assert litellm.assigned("planner") is None
        assert {r["role"]: r for r in back.json()["roles"]}["planner"]["serving"][
            "source"
        ] == "local"


async def test_a_frontier_model_serves_a_role_only_within_the_rules(
    world: tuple[Org, Vault, LiteLLM],
) -> None:
    org, vault, litellm = world
    unapproved = _frontier(
        org, vault, approved_by=None, approved_at=None, enabled=False, enabled_by=None
    )
    provider = _frontier(org, vault)
    body = {"provider_id": str(provider), "model_name": "claude-opus-5-5"}
    admin = org.headers("admin")
    async with client(org) as api:
        off = await api.put(
            "/v1/admin/model-roles/responder",
            json={"provider_id": str(unapproved), "model_name": "x"},
            headers=admin,
        )
        assert off.status_code == 422, off.text
        no_policy = await api.put("/v1/admin/model-roles/responder", json=body, headers=admin)
        assert no_policy.status_code == 422 and "Chính sách AI" in no_policy.json()["detail"]
        policy = await api.put(
            "/v1/admin/ai-settings/frontier_routing",
            json={"value": {"enabled": True, "tasks": ["answer_writing"], "data_space_ids": []}},
            headers=admin,
        )
        assert policy.status_code == 200, policy.text
        unconfirmed = await api.put("/v1/admin/model-roles/responder", json=body, headers=admin)
        assert (
            unconfirmed.status_code == 422
            and "accept_data_exposure" in unconfirmed.json()["detail"]
        )
        for role in ("text_to_sql", "embedder"):
            refused = await api.put(
                f"/v1/admin/model-roles/{role}",
                json={**body, "accept_data_exposure": True},
                headers=admin,
            )
            assert refused.status_code == 422, (role, refused.text)
        assert litellm.assigned("responder") is None

        ok = await api.put(
            "/v1/admin/model-roles/responder",
            json={**body, "accept_data_exposure": True},
            headers=admin,
        )
        assert ok.status_code == 200, ok.text
        served = litellm.assigned("responder")
        assert served is not None and KEY not in ok.text
        assert served["litellm_params"] == {
            "model": "anthropic/claude-opus-5-5",
            "api_base": f"https://{PUBLIC_HOST}",
            "api_key": KEY,
            "drop_params": True,
            "order": 1,
        }
        assert served["model_info"]["max_input_tokens"] == 1000000
        assert served["model_info"]["dataagent_frontier"] is True

        # Switching frontier off takes the role back to the local model, and switching it on again
        # does not bring the assignment back by itself.
        await api.put(
            "/v1/admin/ai-settings/frontier_routing",
            json={"value": {"enabled": False, "tasks": ["answer_writing"], "data_space_ids": []}},
            headers=admin,
        )
        assert litellm.assigned("responder") is None
        roles = await api.get("/v1/admin/model-roles", headers=admin)
        assert {r["role"]: r for r in roles.json()["roles"]}["responder"]["assignment"] is None


async def test_switching_a_provider_off_withdraws_its_roles(
    world: tuple[Org, Vault, LiteLLM],
) -> None:
    org, _, litellm = world
    provider = _local(org)
    admin = org.headers("admin")
    async with client(org) as api:
        await api.put(
            "/v1/admin/model-roles/planner",
            json={"provider_id": str(provider), "model_name": "qwen3:32b"},
            headers=admin,
        )
        assert litellm.assigned("planner") is not None
        off = await api.patch(
            f"/v1/admin/model-providers/{provider}", json={"enabled": False}, headers=admin
        )
        assert off.status_code == 200, off.text
        assert litellm.assigned("planner") is None


async def test_nothing_is_saved_when_litellm_cannot_take_it(
    world: tuple[Org, Vault, LiteLLM],
) -> None:
    org, _, litellm = world
    provider = _local(org)
    litellm.down = True
    async with client(org) as api:
        failed = await api.put(
            "/v1/admin/model-roles/planner",
            json={"provider_id": str(provider), "model_name": "qwen3:32b"},
            headers=org.headers("admin"),
        )
        assert failed.status_code == 503, failed.text
        litellm.down = False
        roles = await api.get("/v1/admin/model-roles", headers=org.headers("admin"))
        assert {r["role"]: r for r in roles.json()["roles"]}["planner"]["assignment"] is None


async def test_only_the_organisation_holding_the_gateway_assigns(
    world: tuple[Org, Vault, LiteLLM], monkeypatch: pytest.MonkeyPatch
) -> None:
    org, _, litellm = world
    provider = _local(org)
    monkeypatch.setenv("LLM_GATEWAY_ORG_ID", str(org.other_org))
    async with client(org) as api:
        refused = await api.put(
            "/v1/admin/model-roles/planner",
            json={"provider_id": str(provider), "model_name": "qwen3:32b"},
            headers=org.headers("admin"),
        )
        assert refused.status_code == 409, refused.text
        listed = await api.get("/v1/admin/model-roles", headers=org.headers("admin"))
        assert listed.json()["can_assign"] is False
    assert litellm.assigned("planner") is None

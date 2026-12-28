"""Provider keys, model lists and agent roles applied to LiteLLM, against PostgreSQL (UC-11-05,
BR-180, D117). OpenBao, the vendors and LiteLLM are stand-ins: nothing leaves the test."""

from __future__ import annotations

import socket
import uuid
from typing import Any

import pytest

from services.api.kernel import openbao
from services.api.modules.governance import gateway, vendors

from .test_model_providers import PUBLIC_HOST, Org, client, gov  # noqa: F401

pytestmark = [pytest.mark.integration, pytest.mark.contract]

KEY = "sk-test-0123456789"
# The test database holds many organisations; most tests stand in for an installation of one.
REAL_ORGANISATIONS = gateway._organisations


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
            self.rows.append({**body, "model_info": {**body["model_info"], "db_model": True}})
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

    async def one(_: Any) -> int:
        return 1

    monkeypatch.setattr(gateway, "_organisations", one)
    return gov, vault, litellm


def _local(org: Org, **values: Any) -> uuid.UUID:
    base: dict[str, Any] = {
        "code": f"ollama-{uuid.uuid4().hex[:4]}",
        "endpoint": "http://ollama:11434/v1",
        "enabled": True,
    }
    return org.provider(**{**base, **values})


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
        assert vault.kv[ref] == {"api_key": KEY, "origin": f"https://{PUBLIC_HOST}:443"}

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
        assert new_ref != ref and ref not in vault.kv and vault.kv[new_ref]["api_key"] == "sk-new"

        listed = await api.get("/v1/admin/model-providers", headers=org.headers("admin"))
        assert "sk-new" not in listed.text and KEY not in listed.text


async def test_a_key_stays_with_the_host_it_was_pasted_for(
    world: tuple[Org, Vault, LiteLLM],
) -> None:
    org, vault, _ = world
    admin = org.headers("admin")
    async with client(org) as api:
        made = await api.post(
            "/v1/admin/model-providers",
            json={
                "code": "ollama-keyed",
                "display_name": "Ollama",
                "kind": "on_prem",
                "endpoint": "http://ollama:11434/v1",
                "api_key": KEY,
            },
            headers=admin,
        )
        assert made.status_code == 201, made.text
        provider = made.json()["id"]
        ref = org.one("SELECT secret_ref FROM governance.model_provider WHERE id = %s", provider)
        # Another path on the same host keeps the key.
        same = await api.patch(
            f"/v1/admin/model-providers/{provider}",
            json={"endpoint": "http://ollama:11434/api/v1"},
            headers=admin,
        )
        assert same.status_code == 200 and same.json()["has_api_key"] is True, same.text
        # Another host does not: the key is dropped from the row and from OpenBao.
        moved = await api.patch(
            f"/v1/admin/model-providers/{provider}",
            json={"endpoint": "http://vllm:8000/v1"},
            headers=admin,
        )
        assert moved.status_code == 200 and moved.json()["has_api_key"] is False, moved.text
        assert ref not in vault.kv

        # Resending the current secret_ref with a new host does not keep the key either.
        again = await api.put(
            f"/v1/admin/model-providers/{provider}/api-key", json={"api_key": KEY}, headers=admin
        )
        ref = org.one("SELECT secret_ref FROM governance.model_provider WHERE id = %s", provider)
        moved = await api.patch(
            f"/v1/admin/model-providers/{provider}",
            json={"endpoint": "http://ollama:11434/v1", "secret_ref": ref},
            headers=admin,
        )
        assert again.status_code == 200 and moved.status_code == 200, moved.text
        assert moved.json()["has_api_key"] is False and ref not in vault.kv

        # Another provider may not name a key the api stored for this one.
        await api.put(
            f"/v1/admin/model-providers/{provider}/api-key", json={"api_key": KEY}, headers=admin
        )
        ref = org.one("SELECT secret_ref FROM governance.model_provider WHERE id = %s", provider)
        borrowed = await api.post(
            "/v1/admin/model-providers",
            json={
                "code": "borrower",
                "display_name": "Borrower",
                "kind": "on_prem",
                "endpoint": "http://vllm:8000/v1",
                "secret_ref": ref,
            },
            headers=admin,
        )
        assert borrowed.status_code == 422, borrowed.text

        frontier = _frontier(org, vault)
        moved = await api.patch(
            f"/v1/admin/model-providers/{frontier}",
            json={"endpoint": f"https://{PUBLIC_HOST}:8443/v1"},
            headers=admin,
        )
        assert moved.status_code == 422 and "provider mới" in moved.json()["detail"], moved.text
        assert vault.kv[f"secret/tenants/{org.org}/providers/claude"] == {"api_key": KEY}


async def test_a_stored_key_is_never_sent_to_another_host_however_the_row_got_there(
    world: tuple[Org, Vault, LiteLLM], monkeypatch: pytest.MonkeyPatch
) -> None:
    org, vault, _ = world
    admin = org.headers("admin")
    sent: list[str] = []
    monkeypatch.setattr(vendors, "_call", lambda row, method, url, *a, **k: sent.append(url) or {})
    async with client(org) as api:
        made = await api.post(
            "/v1/admin/model-providers",
            json={
                "code": "ollama-bound",
                "display_name": "Ollama",
                "kind": "on_prem",
                "endpoint": "http://ollama:11434/v1",
                "api_key": KEY,
            },
            headers=admin,
        )
        provider = made.json()["id"]
        # Whatever sequence of edits led here, the row now names the key and another host.
        with org.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE governance.model_provider SET endpoint = 'http://vllm:8000/v1' WHERE id = %s",
                (provider,),
            )
        listed = await api.get(f"/v1/admin/model-providers/{provider}/models", headers=admin)
        assert listed.status_code == 503 and "máy khác" in listed.json()["detail"], listed.text
        assert sent == []
        # A key the api stored before the binding existed is not sent either: paste it again.
        ref = org.one("SELECT secret_ref FROM governance.model_provider WHERE id = %s", provider)
        vault.kv[ref] = {"api_key": KEY}
        listed = await api.get(f"/v1/admin/model-providers/{provider}/models", headers=admin)
        assert listed.status_code == 503 and sent == [], listed.text
        for ref in (
            f"secret/tenants/{org.org}/providers/x\n",
            f"secret/tenants/{org.org}/providers/x ",
        ):
            bad = await api.patch(
                f"/v1/admin/model-providers/{provider}", json={"secret_ref": ref}, headers=admin
            )
            assert bad.status_code == 422, (ref, bad.text)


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


def _answer(monkeypatch: pytest.MonkeyPatch, host: str, address: str) -> None:
    resolve = socket.getaddrinfo

    def answer(name: Any, *args: Any, **kwargs: Any) -> Any:
        if name == host:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443))]
        return resolve(name, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", answer)


async def test_a_public_api_declared_on_prem_never_serves_a_role(
    world: tuple[Org, Vault, LiteLLM], monkeypatch: pytest.MonkeyPatch
) -> None:
    org, _, litellm = world
    admin = org.headers("admin")
    async with client(org) as api:
        made = await api.post(
            "/v1/admin/model-providers",
            json={
                "code": "openai-as-local",
                "display_name": "OpenAI",
                "kind": "on_prem",
                "endpoint": f"https://{PUBLIC_HOST}/v1",
            },
            headers=admin,
        )
        assert made.status_code == 422 and "frontier" in made.json()["detail"], made.text
        local = _local(org)
        moved = await api.patch(
            f"/v1/admin/model-providers/{local}",
            json={"endpoint": f"https://{PUBLIC_HOST}/v1"},
            headers=admin,
        )
        assert moved.status_code == 422, moved.text
        # A row that predates the check: its claim is checked again at assignment.
        sneaked = _local(org, endpoint=f"https://{PUBLIC_HOST}/v1")
        refused = await api.put(
            "/v1/admin/model-roles/text_to_sql",
            json={"provider_id": str(sneaked), "model_name": "gpt-5"},
            headers=admin,
        )
        assert refused.status_code == 422 and "frontier" in refused.json()["detail"]
        ok = await api.put(
            "/v1/admin/model-roles/text_to_sql",
            json={"provider_id": str(local), "model_name": "qwen3:32b"},
            headers=admin,
        )
        assert ok.status_code == 200 and litellm.assigned("text_to_sql") is not None
    # The name now answers a public address (DNS rebinding): the next reconcile withdraws it,
    # and serves it again once the name is internal again; the assignment itself stays.
    _answer(monkeypatch, "ollama", "93.184.216.34")
    await gateway.reconcile_installation()
    assert litellm.assigned("text_to_sql") is None
    _answer(monkeypatch, "ollama", "10.20.0.9")
    await gateway.reconcile_installation()
    assert litellm.assigned("text_to_sql") is not None


async def test_an_installation_of_several_organisations_assigns_nothing(
    world: tuple[Org, Vault, LiteLLM], monkeypatch: pytest.MonkeyPatch
) -> None:
    org, _, litellm = world
    provider = _local(org)
    admin = org.headers("admin")
    async with client(org) as api:
        put = await api.put(
            "/v1/admin/model-roles/planner",
            json={"provider_id": str(provider), "model_name": "qwen3:32b"},
            headers=admin,
        )
        assert put.status_code == 200 and litellm.assigned("planner") is not None
        # The database really holds several organisations (this test's two at least).
        monkeypatch.setattr(gateway, "_organisations", REAL_ORGANISATIONS)
        refused = await api.put(
            "/v1/admin/model-roles/responder",
            json={"provider_id": str(provider), "model_name": "qwen3:32b"},
            headers=admin,
        )
        assert refused.status_code == 409 and "nhiều tổ chức" in refused.json()["detail"]
        listed = (await api.get("/v1/admin/model-roles", headers=admin)).json()
        assert listed["can_assign"] is False and "nhiều tổ chức" in listed["assign_blocked_reason"]
        # The next reconcile withdraws what was assigned before; going back is still allowed.
        await gateway.reconcile_installation()
        assert litellm.assigned("planner") is None
        back = await api.delete("/v1/admin/model-roles/planner", headers=admin)
        assert back.status_code == 200, back.text


async def test_a_withdrawal_litellm_cannot_take_is_not_saved(
    world: tuple[Org, Vault, LiteLLM],
) -> None:
    org, vault, litellm = world
    local, frontier = _local(org), _frontier(org, vault)
    admin = org.headers("admin")
    policy = {"enabled": True, "tasks": ["answer_writing"], "data_space_ids": []}
    async with client(org) as api:
        await api.put(
            "/v1/admin/ai-settings/frontier_routing", json={"value": policy}, headers=admin
        )
        for role, provider, model in (
            ("planner", local, "qwen3:32b"),
            ("responder", frontier, "claude-opus-5-5"),
        ):
            put = await api.put(
                f"/v1/admin/model-roles/{role}",
                json={
                    "provider_id": str(provider),
                    "model_name": model,
                    "accept_data_exposure": True,
                },
                headers=admin,
            )
            assert put.status_code == 200, put.text
        litellm.down = True
        off = await api.patch(
            f"/v1/admin/model-providers/{local}", json={"enabled": False}, headers=admin
        )
        assert off.status_code == 503, off.text
        assert org.one("SELECT enabled FROM governance.model_provider WHERE id = %s", local)
        closed = await api.put(
            "/v1/admin/ai-settings/frontier_routing",
            json={"value": {**policy, "enabled": False}},
            headers=admin,
        )
        assert closed.status_code == 503, closed.text
        litellm.down = False
        roles = {
            r["role"]: r
            for r in (await api.get("/v1/admin/model-roles", headers=admin)).json()["roles"]
        }
        assert roles["planner"]["assignment"] and roles["responder"]["assignment"]
        assert litellm.assigned("planner") and litellm.assigned("responder")
        assert (
            await api.patch(
                f"/v1/admin/model-providers/{local}", json={"enabled": False}, headers=admin
            )
        ).status_code == 200
        assert litellm.assigned("planner") is None and litellm.assigned("responder") is not None


async def test_the_periodic_reconcile_removes_what_nobody_asked_for(
    world: tuple[Org, Vault, LiteLLM], monkeypatch: pytest.MonkeyPatch
) -> None:
    org, _, litellm = world
    provider = _local(org)
    async with client(org) as api:
        await api.put(
            "/v1/admin/model-roles/planner",
            json={"provider_id": str(provider), "model_name": "qwen3:32b"},
            headers=org.headers("admin"),
        )
    stale = [
        {
            "model_name": "responder",
            "litellm_params": {"model": "openai/x", "order": 1},
            "model_info": {"id": f"dataagent-{org.other_org}-responder", "order": 1},
        },
        {
            "model_name": "judge",
            "litellm_params": {"model": "openai/x"},
            "model_info": {"id": "added-with-the-master-key", "db_model": True},
        },
    ]
    planner = f"dataagent-{org.org}-planner-"
    litellm.rows = [
        r for r in litellm.rows if not r["model_info"]["id"].startswith(planner)
    ] + stale
    await gateway.reconcile_installation()
    ids = {r["model_info"]["id"] for r in litellm.rows}
    assert any(i.startswith(planner) for i in ids)
    assert not ids & {r["model_info"]["id"] for r in stale}
    assert {"cfg-planner", "cfg-responder", "cfg-text_to_sql"} <= ids
    # No organisation named for the gateway: every runtime deployment goes.
    monkeypatch.delenv("LLM_GATEWAY_ORG_ID")
    await gateway.reconcile_installation()
    assert litellm.assigned("planner") is None
    assert {"cfg-planner", "cfg-responder", "cfg-text_to_sql"} <= {
        r["model_info"]["id"] for r in litellm.rows
    }


async def test_an_organisation_without_the_gateway_learns_only_where_roles_run(
    world: tuple[Org, Vault, LiteLLM], monkeypatch: pytest.MonkeyPatch
) -> None:
    org, _, litellm = world
    litellm.rows.append(
        {
            "model_name": "responder",
            "litellm_params": {
                "model": "anthropic/claude",
                "api_base": f"https://{PUBLIC_HOST}",
                "order": 1,
            },
            "model_info": {
                "id": f"dataagent-{org.other_org}-responder",
                "order": 1,
                "dataagent_org_id": str(org.other_org),
                "dataagent_frontier": True,
            },
        }
    )
    monkeypatch.setenv("LLM_GATEWAY_ORG_ID", str(org.other_org))
    async with client(org) as api:
        listed = await api.get("/v1/admin/model-roles", headers=org.headers("admin"))
    assert listed.status_code == 200, listed.text
    assert PUBLIC_HOST not in listed.text and "10.10.55.101" not in listed.text
    assert "claude" not in listed.text and str(org.other_org) not in listed.text
    roles = {r["role"]: r for r in listed.json()["roles"]}
    assert roles["responder"]["served_externally"] is True
    assert roles["planner"]["served_externally"] is False
    assert all(r["serving"] is None and r["local"] is None for r in roles.values())


async def test_who_accepted_the_exposure_is_in_the_audited_assignment(
    world: tuple[Org, Vault, LiteLLM],
) -> None:
    org, vault, _ = world
    provider = _frontier(org, vault)
    admin = org.headers("admin")
    async with client(org) as api:
        await api.put(
            "/v1/admin/ai-settings/frontier_routing",
            json={"value": {"enabled": True, "tasks": ["answer_writing"], "data_space_ids": []}},
            headers=admin,
        )
        put = await api.put(
            "/v1/admin/model-roles/responder",
            json={
                "provider_id": str(provider),
                "model_name": "claude-opus-5-5",
                "accept_data_exposure": True,
            },
            headers=admin,
        )
        assert put.status_code == 200, put.text
    setting = org.one(
        "SELECT id FROM governance.ai_setting WHERE org_id = %s AND key = 'model_roles'", org.org
    )
    accepted = org.one(
        "SELECT value->'responder'->'data_exposure_accepted' FROM governance.ai_setting"
        " WHERE id = %s",
        setting,
    )
    assert accepted["by"] == str(org.users["admin"]) and accepted["at"]
    assert (accepted["role"], accepted["task"]) == ("responder", "answer_writing")
    assert accepted["provider_id"] == str(provider) and accepted["provider_kind"] == "frontier"
    audited = [p for kind, p in org.events(setting) if kind == "audit.requested"]
    assert audited[-1]["after"]["value"]["responder"]["data_exposure_accepted"] == accepted


async def test_a_policy_written_over_a_version_not_read_is_refused(
    world: tuple[Org, Vault, LiteLLM],
) -> None:
    org, _, _ = world
    url, admin = "/v1/admin/ai-settings/frontier_routing", org.headers("admin")
    value = {"enabled": False, "tasks": [], "data_space_ids": []}
    async with client(org) as api:
        first = await api.put(url, json={"value": value, "expected_version": 0}, headers=admin)
        assert first.status_code == 200 and first.json()["version"] == 1, first.text
        stale = await api.put(url, json={"value": value, "expected_version": 0}, headers=admin)
        assert stale.status_code == 409, stale.text
        fresh = await api.put(url, json={"value": value, "expected_version": 1}, headers=admin)
        assert fresh.status_code == 200 and fresh.json()["version"] == 2


async def test_a_key_or_model_naming_a_litellm_secret_is_refused(
    world: tuple[Org, Vault, LiteLLM],
) -> None:
    org, vault, litellm = world
    provider = _local(org)
    admin = org.headers("admin")
    async with client(org) as api:
        for key in ("os.environ/LITELLM_MASTER_KEY", "sk bad", "sk-\nx"):
            made = await api.post(
                "/v1/admin/model-providers",
                json={
                    "code": f"p-{uuid.uuid4().hex[:4]}",
                    "display_name": "x",
                    "kind": "on_prem",
                    "endpoint": "http://ollama:11434/v1",
                    "api_key": key,
                },
                headers=admin,
            )
            assert made.status_code == 422, (key, made.text)
            put = await api.put(
                f"/v1/admin/model-providers/{provider}/api-key",
                json={"api_key": key},
                headers=admin,
            )
            assert put.status_code == 422, (key, put.text)
        assert vault.kv == {}
        for model in ("os.environ/DATABASE_URL", "oidc/env/LITELLM_MASTER_KEY", "a b"):
            refused = await api.put(
                "/v1/admin/model-roles/planner",
                json={"provider_id": str(provider), "model_name": model},
                headers=admin,
            )
            assert refused.status_code == 422, (model, refused.text)
        for endpoint in ("http://ollama:11434/v1?x=os.environ/K", "http://u:p@ollama:11434/v1"):
            moved = await api.patch(
                f"/v1/admin/model-providers/{provider}", json={"endpoint": endpoint}, headers=admin
            )
            assert moved.status_code == 422, (endpoint, moved.text)
    assert litellm.assigned("planner") is None

"""A provider's api_style becomes LiteLLM's parameters, and a vendor's refusal becomes a reason the
admin can act on (D117)."""

from __future__ import annotations

import pathlib
import ssl
import urllib.error
import uuid

import pytest
import yaml

from libs.dataagent_db.models import governance
from services.api.modules.governance import gateway, vendors

pytestmark = pytest.mark.unit

ORG = uuid.UUID("01920000-0000-7000-8000-000000000001")


def _provider(**values: object) -> governance.ModelProvider:
    base: dict[str, object] = {
        "id": uuid.UUID("01920000-0000-7000-8000-0000000000aa"),
        "org_id": ORG,
        "kind": "frontier",
        "api_style": "openai_compatible",
        "endpoint": "https://api.example.com/v1",
        "secret_ref": "secret/tenants/x/providers/a",
    }
    base.update(values)
    return governance.ModelProvider(**base)


@pytest.mark.parametrize(
    ("api_style", "endpoint", "model", "api_base"),
    [
        (
            "openai_compatible",
            "https://api.deepseek.com/v1",
            "openai/deepseek-chat",
            "https://api.deepseek.com/v1",
        ),
        (
            "anthropic_messages",
            "https://api.anthropic.com/v1/",
            "anthropic/deepseek-chat",
            "https://api.anthropic.com",
        ),
        (
            "google_genai",
            "https://generativelanguage.googleapis.com/v1beta",
            "gemini/deepseek-chat",
            "https://generativelanguage.googleapis.com",
        ),
    ],
)
def test_a_deployment_follows_the_api_style(
    api_style: str, endpoint: str, model: str, api_base: str
) -> None:
    row = gateway.deployment(
        ORG, "planner", _provider(api_style=api_style, endpoint=endpoint), "deepseek-chat", "k"
    )
    assert row["model_name"] == "planner"
    assert row["litellm_params"]["model"] == model
    assert row["litellm_params"]["api_base"] == api_base
    assert row["model_info"]["id"] == (
        f"dataagent-{ORG}-planner-{row['model_info']['dataagent_revision']}"
    )
    assert row["model_info"]["order"] == 1


def test_a_role_pointed_elsewhere_is_a_deployment_the_worker_has_never_seen() -> None:
    # A worker that cached the first as local must not read the second as local too.
    first = gateway.deployment(ORG, "planner", _provider(), "deepseek-chat", "k")
    other = gateway.deployment(ORG, "planner", _provider(), "deepseek-reasoner", "k")
    assert first["model_info"]["id"] != other["model_info"]["id"]


def test_a_known_model_carries_its_profile_and_an_unknown_one_the_safe_default() -> None:
    known = gateway.deployment(ORG, "responder", _provider(), "gpt-5", "k")["model_info"]
    assert known["max_input_tokens"] == 272000
    assert known["dataagent_structured_output"] == "json_schema"
    assert known["dataagent_send_temperature"] is False
    unknown = gateway.deployment(ORG, "responder", _provider(kind="on_prem"), "my-model", None)
    assert unknown["model_info"]["dataagent_structured_output"] == "prompt"
    assert "dataagent_think_tags" not in unknown["model_info"]
    assert unknown["litellm_params"]["api_key"] == "not-needed"


def test_a_changed_key_or_model_is_a_new_revision() -> None:
    provider = _provider()
    first = gateway._revision(provider, "gpt-5")
    assert gateway._revision(provider, "gpt-5-mini") != first
    provider.secret_ref = "secret/tenants/x/providers/b"
    assert gateway._revision(provider, "gpt-5") != first


def test_every_catalogued_role_has_a_task_and_every_preset_a_known_style() -> None:
    assert {"planner", "responder", "text_to_sql", "embedder"} <= set(gateway.ROLES)
    assert all(entry["task"] for entry in gateway.ROLES.values())
    assert gateway.refusal(
        _provider(kind="on_prem", enabled=True, status="active"), "embedder", None
    )


@pytest.mark.parametrize(
    ("error", "words"),
    [
        (vendors._Status(401), "Khoá API bị từ chối"),
        (urllib.error.HTTPError("u", 403, "x", {}, None), "Khoá API bị từ chối"),  # type: ignore[arg-type]
        (vendors._Status(404), "kiểm tra địa chỉ"),
        (vendors._Status(429), "hạn mức"),
        (vendors._Status(503), "thử lại sau"),
        (vendors._Status(302), "chuyển hướng"),
        (urllib.error.URLError(TimeoutError("timed out")), "không trả lời"),
        (ssl.SSLError("bad cert"), "TLS"),
        (ValueError("not json"), "JSON"),
        (ConnectionRefusedError(), "Không kết nối được"),
    ],
)
def test_a_refusal_is_worded_for_the_admin(error: BaseException, words: str) -> None:
    assert words in vendors._reason(error)


@pytest.mark.parametrize(
    ("endpoint", "model", "key"),
    [
        ("https://api.example.com/v1", "os.environ/LITELLM_MASTER_KEY", "k"),
        ("https://api.example.com/v1", "gpt-5", "os.environ/LITELLM_MASTER_KEY"),
        ("https://api.example.com/v1", "gpt-5", "oidc/env/LITELLM_SALT_KEY"),
        ("https://api.example.com/os.environ/DATABASE_URL", "gpt-5", "k"),
    ],
)
def test_a_deployment_never_names_one_of_litellms_secrets(
    endpoint: str, model: str, key: str
) -> None:
    with pytest.raises(ValueError):
        gateway.deployment(ORG, "planner", _provider(endpoint=endpoint), model, key)


def _resolving(monkeypatch: pytest.MonkeyPatch, address: str) -> None:
    monkeypatch.setattr(
        vendors.socket,
        "getaddrinfo",
        lambda host, port, **_: [(None, None, None, "", (address, port))],
    )


def test_an_on_prem_claim_is_borne_out_by_the_endpoints_addresses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A public API registered as on_prem would take text_to_sql, which never leaves, outside.
    provider = _provider(
        kind="on_prem", enabled=True, status="active", endpoint="https://api.openai.com/v1"
    )
    monkeypatch.delenv("LLM_ONPREM_HOSTS", raising=False)
    _resolving(monkeypatch, "104.18.7.192")
    reason = gateway.refusal(provider, "text_to_sql", None, "gpt-5")
    assert reason is not None and "frontier" in reason
    # A public name answering a private address once proves nothing: LiteLLM resolves it again.
    _resolving(monkeypatch, "10.0.0.7")
    assert gateway.refusal(provider, "text_to_sql", None, "gpt-5") is not None
    inside = _provider(
        kind="on_prem", enabled=True, status="active", endpoint="http://vllm.svc:8000/v1"
    )
    assert gateway.refusal(inside, "text_to_sql", None, "qwen") is None
    _resolving(monkeypatch, "169.254.169.254")
    monkeypatch.setenv("LLM_ONPREM_HOSTS", "api.openai.com")
    assert gateway.refusal(provider, "text_to_sql", None, "gpt-5") is not None


def test_only_runtime_role_deployments_are_ever_deleted() -> None:
    assert gateway._role_deployment(
        {"model_name": "planner", "model_info": {"id": f"dataagent-{ORG}-planner"}}
    )
    assert gateway._role_deployment(
        {"model_name": "x", "model_info": {"id": "dataagent-other-x", "db_model": False}}
    )
    assert gateway._role_deployment(
        {"model_name": "planner", "model_info": {"id": "added-by-hand", "db_model": True}}
    )
    assert not gateway._role_deployment(
        {"model_name": "planner", "model_info": {"id": "cfg-planner", "db_model": False}}
    )
    assert not gateway._role_deployment(
        {"model_name": "not-a-role", "model_info": {"id": "cfg", "db_model": True}}
    )


def test_every_assignable_role_is_one_the_workers_key_may_call() -> None:
    # roles/k8s_litellm grants the workers' virtual key config.yaml's model names and no others: a
    # role the screen assigns outside them would answer 401 to every worker call.
    config = pathlib.Path(__file__).parents[3] / "deploy" / "docker" / "litellm" / "config.yaml"
    served = {row["model_name"] for row in yaml.safe_load(config.read_text("utf-8"))["model_list"]}
    assert set(gateway.ROLES) <= served

"""A provider's api_style becomes LiteLLM's parameters, and a vendor's refusal becomes a reason the
admin can act on (D116)."""

from __future__ import annotations

import ssl
import urllib.error
import uuid

import pytest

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
    assert row["model_info"]["id"] == f"dataagent-{ORG}-planner"
    assert row["model_info"]["order"] == 1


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

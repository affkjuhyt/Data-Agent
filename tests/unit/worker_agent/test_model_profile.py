"""The model profile of a LiteLLM role: read from /model/info's model_info (or LLM_MODEL_PROFILES),
today's Qwen3-14B behaviour when nothing is said, and the agent's prompt limits grown from it."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from services.worker_agent import model_profile
from services.worker_agent.agentic import corpus
from services.worker_agent.model_profile import ModelProfile, Profiles, default_for, grown

from .turn_modules import turn

pytestmark = [pytest.mark.unit]

CLAUDE_INFO = {
    "dataagent_profile": "claude-opus-5-5",
    "max_input_tokens": 1_000_000,
    "max_output_tokens": 32_000,
    "dataagent_structured_output": "json_schema",
    "dataagent_think_tags": False,
    "dataagent_reasoning_effort": "high",
    "dataagent_send_temperature": "false",
    "dataagent_timeout_s": 600,
}


@pytest.fixture(autouse=True)
def _restore_profiles() -> Iterator[None]:
    before = model_profile.current()
    yield
    model_profile.install(before)


def test_nothing_configured_is_todays_qwen() -> None:
    planner, responder = default_for("planner"), default_for("responder")
    assert planner == ModelProfile(
        name="qwen3-14b-awq",
        context_window=16_384,
        max_output_tokens=8_192,
        structured_output="json_schema",
        think_tags=True,
        reasoning_effort=None,
        send_temperature=True,
        timeout_s=None,
    )
    # Qwen's thinking aliases take the schema in the prompt so the <think> block survives.
    assert responder.structured_output == "prompt"
    assert default_for("orchestrator-planner").structured_output == "prompt"
    # A role with no model_info (every role of today's config) keeps its default.
    profiles = model_profile.from_model_info(
        [{"model_name": "planner", "model_info": {"id": "x", "db_model": False}}]
    )
    assert profiles.for_role("planner") == planner
    assert profiles.for_role("responder") == responder


def test_model_info_and_env_overrides_shape_the_profile() -> None:
    rows: list[dict[str, Any]] = [
        {"model_name": "responder", "model_info": CLAUDE_INFO},
        # A second deployment of the same role does not override the first.
        {"model_name": "responder", "model_info": {"max_input_tokens": 1}},
        {"model_name": "planner", "model_info": {"max_input_tokens": "131072"}},
    ]
    profiles = model_profile.from_model_info(
        rows, {"planner": {"dataagent_think_tags": "0", "dataagent_reasoning_effort": "medium"}}
    )
    assert profiles.for_role("responder") == ModelProfile(
        name="claude-opus-5-5",
        context_window=1_000_000,
        max_output_tokens=32_000,
        structured_output="json_schema",
        think_tags=False,
        reasoning_effort="high",
        send_temperature=False,
        timeout_s=600.0,
    )
    planner = profiles.for_role("planner")
    assert (planner.context_window, planner.think_tags, planner.reasoning_effort) == (
        131_072,
        False,
        "medium",
    )
    assert profiles.names() == {
        "planner": "qwen3-14b-awq (131072 ctx)",
        "responder": "claude-opus-5-5 (1000000 ctx)",
    }


def test_a_value_that_does_not_read_keeps_the_default() -> None:
    profile = model_profile.profile_of(
        "planner",
        {
            "max_input_tokens": "lots",
            "max_output_tokens": -5,
            "dataagent_structured_output": "tools",
            "dataagent_timeout_s": None,
        },
    )
    assert profile == default_for("planner")


class _Info:
    def __init__(self, status: int, body: Any) -> None:
        self.status, self.body, self.auth = status, body, None
        info = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                info.auth = self.headers.get("authorization")
                data = json.dumps(info.body).encode()
                self.send_response(info.status if self.path == "/model/info" else 404)
                self.send_header("content-type", "application/json")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args: Any) -> None:
                pass

        self.http = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


def test_load_reads_model_info_and_falls_back_to_defaults() -> None:
    server = _Info(200, {"data": [{"model_name": "responder", "model_info": CLAUDE_INFO}]})
    try:
        profiles = model_profile.load(
            server.url,
            "sk-test",
            env={"LLM_MODEL_PROFILES": json.dumps({"planner": {"max_input_tokens": 32768}})},
        )
        assert server.auth == "Bearer sk-test"
        assert profiles.for_role("responder").name == "claude-opus-5-5"
        assert profiles.for_role("planner").context_window == 32_768
        server.status = 500
        assert model_profile.load(server.url, "k", env={}).for_role("responder") == default_for(
            "responder"
        )
    finally:
        server.http.shutdown()
    # Nobody listening: the worker starts on its defaults.
    assert model_profile.load(server.url, "k", env={}, timeout=0.5).for_role(
        "planner"
    ) == default_for("planner")


def test_the_agents_limits_are_todays_on_the_default_profile() -> None:
    model_profile.install(Profiles())
    assert grown(turn.HISTORY_TURNS, up_to=20) == turn.HISTORY_TURNS == 5
    assert grown(turn.MAX_VERIFIED, up_to=100) == turn.MAX_VERIFIED == 20
    assert grown(turn.CATALOG_ABOUT, up_to=2_000) == turn.CATALOG_ABOUT == 200
    assert grown(turn.SPACE_ABOUT, up_to=6_000) == turn.SPACE_ABOUT == 600
    p = default_for("planner")
    for asked in (400, 500, 900, 1200, 1500, 1600, 8192):
        assert p.output_tokens(asked) == asked
    # The corpus the planner reads is cut where it was.
    tables = tuple(
        corpus.CorpusTable(f"s.t{i}", f"t{i}", None, tuple(f"c{j}" for j in range(60)))
        for i in range(40)
    )
    brief = corpus.CorpusBrief(tables, (), (), (), (), ())
    text = corpus.render_corpus(brief)
    assert "s.t29 " in text and "s.t30 " not in text
    assert " c39," not in text and ", c39" in text and "c40" not in text


def test_the_limits_grow_with_a_larger_window_up_to_their_ceiling() -> None:
    model_profile.install(Profiles({"planner": ModelProfile(context_window=65_536)}))
    assert grown(turn.HISTORY_TURNS, up_to=20) == 20
    assert grown(turn.MAX_VERIFIED, up_to=100) == 80
    assert grown(turn.CATALOG_ABOUT, up_to=2_000) == 800
    assert grown(turn.SPACE_ABOUT, up_to=6_000) == 2_400
    # Only the planner's window counts for the planner's prompt.
    assert grown(5, up_to=20, role="responder") == 5
    model_profile.install(Profiles({"planner": ModelProfile(context_window=1_000_000)}))
    assert grown(turn.HISTORY_TURNS, up_to=20) == 20
    assert grown(turn.SPACE_ABOUT, up_to=6_000) == 6_000
    # A smaller window keeps today's limits; the gateway's context-window retry stays the net.
    model_profile.install(Profiles({"planner": ModelProfile(context_window=8_192)}))
    assert grown(turn.HISTORY_TURNS, up_to=20) == 5
    # Output grows with the window, never past what the model may write.
    big = ModelProfile(context_window=131_072, max_output_tokens=32_000)
    assert (big.output_tokens(1600), big.output_tokens(8192)) == (12_800, 32_000)
    tables = tuple(corpus.CorpusTable(f"s.t{i}", f"t{i}", None, ()) for i in range(300))
    model_profile.install(Profiles({"planner": ModelProfile(context_window=131_072)}))
    text = corpus.render_corpus(corpus.CorpusBrief(tables, (), (), (), (), ()))
    assert "s.t199 " in text and "s.t200 " not in text


def test_the_deployment_litellm_serves_gives_the_profile() -> None:
    # config.yaml's row comes first in /model/info; a role assigned on the admin screen is a later
    # row with order 1, which LiteLLM's router serves alone.
    rows: list[dict[str, Any]] = [
        {"model_name": "responder", "model_info": {"id": "cfg", "max_input_tokens": 32768}},
        {
            "model_name": "responder",
            "litellm_params": {"order": 1},
            "model_info": {**CLAUDE_INFO, "id": "dataagent-org-responder", "order": 1},
        },
    ]
    assert model_profile.from_model_info(rows).for_role("responder").context_window == 1_000_000


def test_each_deployment_says_whether_an_outside_model_serves_it() -> None:
    rows: list[dict[str, Any]] = [
        {"model_name": "responder", "model_info": {"id": "cfg"}},
        {
            "model_name": "responder",
            "model_info": {"id": "dataagent-o-responder", "order": 1, "dataagent_frontier": True},
        },
        {"model_name": "planner", "model_info": {"id": "claude", "dataagent_frontier": "true"}},
    ]
    profiles = model_profile.from_model_info(rows)
    assert profiles.for_role("responder").frontier is True
    assert profiles.served_externally("responder", "cfg") is False
    assert profiles.served_externally("responder", "dataagent-o-responder") is True
    assert profiles.served_externally("planner", "claude") is True
    # No header: the role's serving deployment decides; an unseen api deployment is outside.
    assert profiles.served_externally("planner", None) is True
    assert profiles.served_externally("judge", "dataagent-o-judge") is True
    assert profiles.served_externally("judge", None) is False

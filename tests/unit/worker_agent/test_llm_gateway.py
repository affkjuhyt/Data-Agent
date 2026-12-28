"""The LiteLLM gateway over a scripted OpenAI-compatible server: busy answers are retried, an answer
that does not fit its model is asked again once, and anything else falls back to ModelUnavailable."""

from __future__ import annotations

import dataclasses
import json
import threading
import uuid
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from pydantic import BaseModel

from services.worker_agent import llm, turn_trace
from services.worker_agent.llm import LiteLLMGateway, ModelUnavailable
from services.worker_agent.model_profile import ModelProfile, Profiles

pytestmark = [pytest.mark.unit]


class Draft(BaseModel):
    sql: str


class Server:
    def __init__(self) -> None:
        self.script: list[tuple[int, str]] = []
        self.bodies: list[dict[str, Any]] = []
        self.prompt_tokens = 10
        # The deployment LiteLLM says answered (x-litellm-model-id); None sends no header.
        self.model_id: str | None = None
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                server.bodies.append(
                    json.loads(self.rfile.read(int(self.headers["content-length"])))
                )
                status, content = server.script.pop(0)
                body = {
                    "id": "c",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "agent-main",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {"role": "assistant", "content": content},
                        }
                    ],
                    "usage": {
                        "prompt_tokens": server.prompt_tokens,
                        "completion_tokens": 5,
                        "total_tokens": server.prompt_tokens + 5,
                    },
                }
                error = {"error": {"message": content or "busy"}}
                data = json.dumps(body if status == 200 else error)
                self.send_response(status)
                self.send_header("content-type", "application/json")
                # The SDK honours this, so a retried 429 does not wait its default backoff.
                self.send_header("retry-after-ms", "1")
                if server.model_id:
                    self.send_header("x-litellm-model-id", server.model_id)
                self.end_headers()
                self.wfile.write(data.encode())

            def log_message(self, *args: Any) -> None:
                pass

        self.http = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"


@pytest.fixture
def server() -> Iterator[Server]:
    s = Server()
    thread = threading.Thread(target=s.http.serve_forever, daemon=True)
    thread.start()
    yield s
    s.http.shutdown()


async def test_a_busy_gateway_is_retried_and_the_answer_is_typed(server: Server) -> None:
    server.script = [(429, ""), (200, '{"sql": "SELECT 1"}')]
    reply = await LiteLLMGateway(server.url, "k").json_chat(
        "text_to_sql", "rules", "question", Draft, max_tokens=50
    )
    assert reply.content == Draft(sql="SELECT 1")
    assert (reply.model, reply.tokens) == ("agent-main", 15)
    sent = server.bodies[-1]
    assert sent["model"] == "text_to_sql"
    assert sent["messages"][0] == {"role": "system", "content": "rules"}
    assert sent["response_format"]["json_schema"]["schema"]["required"] == ["sql"]


async def test_think_blocks_are_stripped_before_json_is_validated(server: Server) -> None:
    # Qwen3 with enable_thinking emits <think>…</think> before the JSON object.
    # Constrained decoding is off for thinking roles so the model can reason first.
    server.script = [
        (
            200,
            "<think>\ncheck the grain, then pick the measure\n</think>\n" '{"sql": "SELECT 1"}',
        )
    ]
    reply = await LiteLLMGateway(server.url, "k").json_chat(
        "responder", "rules", "question", Draft, max_tokens=50
    )
    assert reply.content == Draft(sql="SELECT 1")
    sent = server.bodies[-1]
    assert sent["model"] == "responder"
    assert "response_format" not in sent


async def test_thinking_role_retries_once_after_invalid_json(server: Server) -> None:
    server.script = [
        (200, "<think>\n草稿\n</think>\nnot json"),
        (200, '<think>\nok\n</think>\n{"sql": "SELECT 2"}'),
    ]
    reply = await LiteLLMGateway(server.url, "k").json_chat("responder", "rules", "q", Draft)
    assert reply.content.sql == "SELECT 2"
    assert reply.tokens == 30
    assert "sql" in server.bodies[-1]["messages"][-1]["content"]


async def test_an_answer_that_does_not_fit_is_asked_again_with_its_errors(server: Server) -> None:
    server.script = [(200, '{"query": "SELECT 1"}'), (200, '{"sql": "SELECT 2"}')]
    reply = await LiteLLMGateway(server.url, "k").json_chat("text_to_sql", "rules", "q", Draft)
    assert reply.content.sql == "SELECT 2"
    assert reply.tokens == 30
    assert "sql" in server.bodies[-1]["messages"][-1]["content"]


async def test_no_usable_answer_is_model_unavailable(server: Server) -> None:
    server.script = [(200, "not json"), (200, "{}")]
    with pytest.raises(ModelUnavailable):
        await LiteLLMGateway(server.url, "k").json_chat("planner", "s", "q", Draft)
    server.script = [(500, "")] * 3
    with pytest.raises(ModelUnavailable):
        await LiteLLMGateway(server.url, "k").json_chat("planner", "s", "q", Draft)


async def test_each_call_lands_on_the_turns_trace_without_its_content(server: Server) -> None:
    trace = turn_trace.Trace(org_id=uuid.uuid4(), question_id=uuid.uuid4(), user_id=None)
    token = turn_trace._current.set(trace)
    try:
        server.script = [(200, '{"sql": "SELECT 1"}')]
        await LiteLLMGateway(server.url, "k").json_chat("text_to_sql", "rules", "secret q", Draft)
        server.script = [(500, "")] * 3
        with pytest.raises(ModelUnavailable):
            await LiteLLMGateway(server.url, "k").json_chat("planner", "s", "q", Draft)
    finally:
        turn_trace._current.reset(token)
    answered, failed = trace.steps
    assert (answered.kind, answered.name, answered.status) == ("llm_call", "model_call", "ok")
    assert answered.output["_view"]["title"] == "Gọi mô hình text_to_sql"
    assert {k: v for k, v in answered.output["detail"].items() if k != "latency_ms"} == {
        "model": "agent-main",
        "input_tokens": 10,
        "output_tokens": 5,
    }
    assert "secret q" not in json.dumps(answered.output) and answered.summary is None
    # The kind of failure only, never the provider's message.
    assert (failed.output["_view"]["title"], failed.status, failed.summary) == (
        "Gọi mô hình planner",
        "error",
        "ModelHTTPError 500",
    )
    assert trace.tokens == 15


async def test_a_call_over_the_context_window_asks_half_the_output_again(server: Server) -> None:
    # vLLM's refusal through LiteLLM, as the reporter got it for a long "so sánh theo vùng" prompt.
    refused = (
        "ContextWindowExceededError: This model's maximum context length is 16384 tokens. However,"
        " you requested 8192 output tokens and your prompt contains at least 8193 input tokens"
    )

    def asked() -> list[Any]:
        return [b.get("max_tokens") or b.get("max_completion_tokens") for b in server.bodies]

    server.script = [(400, refused), (200, '{"sql": "SELECT 1"}')]
    reply = await LiteLLMGateway(server.url, "k").json_chat(
        "responder", "rules", "q", Draft, max_tokens=8192
    )
    assert reply.content.sql == "SELECT 1" and asked() == [8192, 4096]
    server.bodies.clear()
    server.script = [(400, refused), (400, refused), (200, '{"sql": "SELECT 2"}')]
    reply = await LiteLLMGateway(server.url, "k").json_chat(
        "text_to_sql", "rules", "q", Draft, max_tokens=4096
    )
    assert reply.content.sql == "SELECT 2" and asked() == [4096, 2048, 1024]
    # Below a useful answer it is not asked again, and another 400 is not retried at all.
    server.bodies.clear()
    server.script = [(400, refused)]
    with pytest.raises(ModelUnavailable):
        await LiteLLMGateway(server.url, "k").json_chat(
            "text_to_sql", "rules", "q", Draft, max_tokens=512
        )
    server.script = [(400, "invalid schema")]
    with pytest.raises(ModelUnavailable):
        await LiteLLMGateway(server.url, "k").json_chat(
            "responder", "rules", "q", Draft, max_tokens=8192
        )
    assert len(server.bodies) == 2


# A model with native structured output and a separate reasoning channel (Claude, GPT via LiteLLM).
FRONTIER = ModelProfile(
    name="frontier",
    context_window=131_072,
    max_output_tokens=32_000,
    structured_output="json_schema",
    think_tags=False,
    reasoning_effort="high",
    send_temperature=False,
    timeout_s=600,
)


def _asked(body: dict[str, Any]) -> Any:
    return body.get("max_tokens") or body.get("max_completion_tokens")


async def test_the_default_profile_sends_what_it_always_sent(server: Server) -> None:
    server.script = [(200, '{"sql": "SELECT 1"}'), (200, '<think>x</think>{"sql": "SELECT 2"}')]
    gateway = LiteLLMGateway(server.url, "k", profiles=Profiles())
    await gateway.json_chat("planner", "s", "q", Draft, max_tokens=1600)
    await gateway.json_chat("responder", "s", "q", Draft, max_tokens=8192)
    constrained, prompted = server.bodies
    assert "response_format" in constrained and "response_format" not in prompted
    for body, asked in ((constrained, 1600), (prompted, 8192)):
        assert _asked(body) == asked
        assert body["temperature"] == 0.0
        assert "reasoning_effort" not in body


async def test_a_frontier_role_gets_a_schema_effort_no_temperature_and_more_room(
    server: Server,
) -> None:
    server.script = [(200, '{"sql": "SELECT 1"}')]
    gateway = LiteLLMGateway(server.url, "k", profiles=Profiles({"responder": FRONTIER}))
    reply = await gateway.json_chat("responder", "s", "q", Draft, max_tokens=1600)
    assert reply.content.sql == "SELECT 1"
    sent = server.bodies[-1]
    # Native structured output even for a role that is prompted on Qwen.
    assert sent["response_format"]["json_schema"]["schema"]["required"] == ["sql"]
    assert sent["reasoning_effort"] == "high"
    assert "temperature" not in sent
    # 1600 sized for 16k, on a window eight times as large: 12 800, under the model's 32 000.
    assert _asked(sent) == 12_800


async def test_think_tags_are_stripped_only_where_the_model_writes_them(server: Server) -> None:
    prompted = dataclasses.replace(FRONTIER, structured_output="prompt")
    quoted = '{"sql": "SELECT \'<think>a</think>\'"}'
    server.script = [(200, quoted)]
    gateway = LiteLLMGateway(server.url, "k", profiles=Profiles({"responder": prompted}))
    reply = await gateway.json_chat("responder", "s", "q", Draft)
    # A model with its own reasoning channel may quote the tag: the answer is kept whole.
    assert reply.content.sql == "SELECT '<think>a</think>'"
    sent = server.bodies[-1]
    assert "response_format" not in sent and "temperature" not in sent
    assert sent["reasoning_effort"] == "high"
    server.script = [(200, quoted)]
    reply = await LiteLLMGateway(server.url, "k", profiles=Profiles()).json_chat(
        "responder", "s", "q", Draft
    )
    assert reply.content.sql == "SELECT ''"


async def test_the_output_is_sized_to_the_room_the_prompt_leaves(server: Server) -> None:
    # The planner asked 1600 of a 16384 window over a ~14.8k-token prompt and was refused 42
    # times in 6 h (02/12/2026): the refusal's "at least N" is only the window less the output.
    gateway = LiteLLMGateway(server.url, "k")
    system, user = "r" * 9_000, "q" * 1_000
    server.prompt_tokens = 14_000  # 1.4 tokens per character on the first, answered call
    server.script = [(200, '{"sql": "SELECT 1"}')] * 2
    await gateway.json_chat("planner", system, user, Draft, max_tokens=1600)
    await gateway.json_chat("planner", system, user, Draft, max_tokens=1600)
    # 10 000 characters x 1.4 x 1.1 + 64 = 15 464 of 16 384: 920 left.
    assert [_asked(b) for b in server.bodies] == [1600, 920]
    # A short prompt asks its output whole; a role with no measured call is not sized.
    server.bodies.clear()
    server.script = [(200, '{"sql": "SELECT 1"}')] * 2
    await gateway.json_chat("planner", "s", "q", Draft, max_tokens=1600)
    await gateway.json_chat("responder", system, user, Draft, max_tokens=8192)
    assert [_asked(b) for b in server.bodies] == [1600, 8192]


async def test_a_refusal_raises_the_rate_and_asks_less(server: Server) -> None:
    refused = (
        "ContextWindowExceededError: This model's maximum context length is 16384 tokens. However,"
        " you requested 920 output tokens and your prompt contains at least 15465 input tokens"
    )
    gateway = LiteLLMGateway(server.url, "k")
    system, user = "r" * 9_000, "q" * 1_000
    server.prompt_tokens = 14_000
    server.script = [(200, '{"sql": "SELECT 1"}'), (400, refused), (200, '{"sql": "SELECT 2"}')]
    await gateway.json_chat("planner", system, user, Draft, max_tokens=1600)
    reply = await gateway.json_chat("planner", system, user, Draft, max_tokens=1600)
    # Half of 920 is under the floor of a useful plan, so the floor is asked: 512.
    assert reply.content.sql == "SELECT 2"
    assert [_asked(b) for b in server.bodies] == [1600, 920, 512]


async def test_the_context_window_retry_starts_from_the_grown_output(server: Server) -> None:
    refused = "ContextWindowExceededError: This model's maximum context length is 131072 tokens."
    server.script = [(400, refused), (200, '{"sql": "SELECT 1"}')]
    gateway = LiteLLMGateway(server.url, "k", profiles=Profiles({"planner": FRONTIER}))
    await gateway.json_chat("planner", "s", "q", Draft, max_tokens=8192)
    assert [_asked(b) for b in server.bodies] == [32_000, 16_000]


class _Item(BaseModel):
    name: str
    ranked: bool = False


class _Reply(BaseModel):
    items: list[_Item] = []
    note: str | None = None
    top: int = 3


async def test_a_null_for_a_field_with_a_default_is_the_default(server: Server) -> None:
    # re7 (11/12/2026): Qwen3.6-35B writes "top_desc": null where Qwen3-14B left the key out, and
    # every such reply was refused. Nested models and lists of them too; a null where one is
    # allowed is kept.
    server.script = [(200, '{"items": [{"name": "a", "ranked": null}], "note": null, "top": null}')]
    reply = await LiteLLMGateway(server.url, "k", profiles=Profiles()).json_chat(
        "responder", "s", "q", _Reply
    )
    assert reply.content == _Reply(items=[_Item(name="a")], note=None, top=3)
    # A required field written null is still the model's mistake.
    server.script = [(200, '{"items": [{"name": null}]}')] * 2
    with pytest.raises(ModelUnavailable):
        await LiteLLMGateway(server.url, "k", profiles=Profiles()).json_chat(
            "responder", "s", "q", _Reply
        )


async def test_a_fenced_object_after_some_sentences_is_the_reply(server: Server) -> None:
    # Qwen3.6-35B (11/12/2026), its reasoning split off by vLLM: sentences, then a ```json fence.
    raw = 'Xét {a} và {b} trước.\nVậy:\n\n```json\n{"items": [{"name": "a"}], "top": 4}\n```'
    server.script = [(200, raw)]
    reply = await LiteLLMGateway(server.url, "k", profiles=Profiles()).json_chat(
        "responder", "s", "q", _Reply
    )
    assert reply.content == _Reply(items=[_Item(name="a")], top=4)


async def test_profiles_are_read_again_once_old_and_kept_when_unreadable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services.worker_agent import llm, model_profile

    claude = ModelProfile(name="claude", context_window=1_000_000)
    answers = [Profiles({"responder": claude}), Profiles()]
    monkeypatch.setattr(model_profile, "load", lambda url, key: answers.pop(0))
    monkeypatch.setattr(model_profile, "_current", Profiles())
    gateway = LiteLLMGateway("http://litellm", "key")
    await gateway._reread_profiles()
    assert len(answers) == 2  # fresh: not read again yet
    for _ in range(2):
        gateway._profiles_read -= llm.PROFILES_TTL_S + 1
        await gateway._reread_profiles()
        # The second read found nothing (an unreachable gateway): the first one's profiles stay.
        assert model_profile.current().for_role("responder") == claude
    assert answers == []


@pytest.mark.parametrize("role", ["text_to_sql", "responder"])
async def test_a_call_an_outside_model_answered_is_marked_for_the_receipt(
    server: Server, role: str
) -> None:
    # Both call paths (constrained, prompted): the deployment LiteLLM names is looked up in the
    # profiles, and one added since they were read counts as outside when the api added it.
    profiles = Profiles({}, {"cfg-1": False, "dataagent-org-responder": True})
    trace = turn_trace.Trace(org_id=uuid.uuid4(), question_id=uuid.uuid4(), user_id=None)
    token = turn_trace._current.set(trace)
    try:
        for model_id, outside in (
            ("cfg-1", False),
            ("dataagent-org-responder", True),
            ("dataagent-org-new", True),
        ):
            server.model_id = model_id
            server.script = [(200, '{"sql": "SELECT 1"}')]
            await LiteLLMGateway(server.url, "k", profiles=profiles).json_chat(
                role, "s", "q", Draft
            )
            assert trace.calls[-1].get("frontier", False) is outside, model_id
    finally:
        turn_trace._current.reset(token)


def test_a_call_retried_through_an_outside_model_is_marked_even_when_a_local_one_answered_last() -> (
    None
):
    profiles = Profiles({}, {"cfg-1": False, "dataagent-org-responder-r1": True})
    gateway = LiteLLMGateway("http://unused", "k", profiles=profiles)
    token = llm._SERVED_BY.set(["dataagent-org-responder-r1", "cfg-1"])
    try:
        assert gateway._external("responder") is True
    finally:
        llm._SERVED_BY.reset(token)
    token = llm._SERVED_BY.set(["cfg-1"])
    try:
        assert gateway._external("responder") is False
    finally:
        llm._SERVED_BY.reset(token)

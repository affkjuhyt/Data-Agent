"""The model gateway as worker-agent sees it (tab 5 G1.1, ADR-37/38/41): one typed call through LiteLLM.

LiteLLM serves an OpenAI-compatible API (LITELLM_BASE_URL, LITELLM_API_KEY) and maps the role
aliases to the on-prem models: `planner` is the fast MoE (understanding, routing), `responder` the
main dense model (writing). The worker never names a provider, so the gateway's routing and its
frontier rules (never for SQL, the Understander, or tainted runs) stay in one place.

How a call is shaped follows the role's model profile (model_profile.py, read from the alias's
model_info in LiteLLM): its window grows the output a caller asked for, `structured_output` picks
between the two paths below, `think_tags` whether `<think>` is stripped, and `reasoning_effort`,
`send_temperature` and `timeout_s` what the request carries. With no profile configured every role
behaves as it did on Qwen3-14B.

Every call names the Pydantic model its answer must fit. With `structured_output: json_schema`
(every role by default but the two below) PydanticAI sends that model's JSON schema as
`response_format`: vLLM constrains the decoding to it, LiteLLM turns it into Claude's or GPT's
native structured output. With `prompt` (Qwen's thinking roles, `responder` and
`orchestrator-planner`) constrained decoding stays off so Qwen3 can emit `<think>…</think>` first;
the gateway strips those blocks, validates the JSON, and shows validation errors once before
giving up. A validated answer is only well-formed: the caller still checks it against the Data
Space's own vocabulary or figures. Without a gateway configured the port is absent and the worker
keeps to its deterministic path.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Generic, Protocol, TypeVar, get_args

from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError
from pydantic_ai import Agent, ModelRetry, NativeOutput, RunContext, TextOutput
from pydantic_ai.exceptions import AgentRunError, UnexpectedModelBehavior
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.profiles.openai import OpenAIModelProfile
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings

from services.worker_agent import model_profile, turn_trace
from services.worker_agent.model_profile import ModelProfile, Profiles

T = TypeVar("T", bound=BaseModel)

# One more request with the validation errors when an answer does not fit its model.
OUTPUT_RETRIES = 1
# The SDK's own retries, with backoff, on 408/409/429/5xx and dropped connections.
HTTP_RETRIES = 2
# Thinking + a long JSON answer needs headroom beyond the old 20s JSON-only timeout: the prompted
# path's timeout unless the role's profile sets one.
THINKING_TIMEOUT_S = 120.0
_FENCED = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
# Tags no model writes: a profile whose model does not reason in <think> keeps the tag as text.
_NO_THINK_TAGS = ("\x00no-think\x00", "\x00/no-think\x00")
_THINK_BLOCK = re.compile(r"<think>\s*.*?\s*</think>\s*", re.DOTALL | re.IGNORECASE)
# A prompt and the output asked of it that overflow the model's window (vLLM's max_model_len): the
# reporter asked 8192 of a 16384 window and a long prompt was refused with HTTP 400. The refusal's
# "at least N input tokens" is only the window less the output asked, not the prompt's length
# (14785 for 1600 asked, 44 refusals in 6 h on 02/12/2026), so the gateway sizes the output from
# the prompt it sends: its characters times the tokens per character the role's last answered
# call measured, with a margin. A refusal raises that rate and halves the output, down to this:
# below it no plan or answer fits, and the refusal stands.
MIN_OUTPUT_TOKENS = 512
# The estimate's margin and the chat template's own tokens (role markers, the schema line).
FIT_MARGIN = 1.1
TEMPLATE_TOKENS = 64
# How much a refusal raises the role's tokens per character: the estimate was short.
REFUSED_RATE = 1.2
_CONTEXT_WINDOW = re.compile(r"maximum context length|ContextWindowExceeded", re.IGNORECASE)


def _over_window(exc: ModelUnavailable) -> bool:
    cause = exc.__cause__
    return cause is not None and bool(_CONTEXT_WINDOW.search(str(cause)))


@dataclass(frozen=True)
class Reply(Generic[T]):
    content: T
    model: str  # the alias the gateway answered for
    tokens: int  # every request of the call, validation retries included
    latency_ms: int
    # The prompt of the call's last request as the model counted it; 0 when it did not say.
    input_tokens: int = 0


class ModelUnavailable(RuntimeError):
    """The gateway did not answer usefully; the caller falls back to its deterministic path."""


class OutputRefused(ModelUnavailable):
    """Every answer the model gave was refused by the caller's `validate`; the message is the last
    reason it gave. The model answered: the caller decides, it is not a model that is down."""


@dataclass
class _Check:
    """The caller's check of one call's answer, and the last reason it refused one."""

    fn: Callable[[Any], Any]
    refused: str | None = None


def _checked(ctx: RunContext[_Check | None], answer: Any) -> Any:
    """pydantic-ai's output validator: an answer the caller refuses is asked again in the same
    conversation with the reason (ModelRetry), within OUTPUT_RETRIES."""
    if ctx.deps is None:
        return answer
    try:
        answer = ctx.deps.fn(answer)
    except ValueError as exc:
        ctx.deps.refused = str(exc)
        raise ModelRetry(str(exc)) from exc
    ctx.deps.refused = None
    return answer


class Gateway(Protocol):
    async def json_chat(
        self,
        role: str,
        system: str,
        user: str,
        output: type[T],
        *,
        max_tokens: int = 800,
        temperature: float = 0.0,
        validate: Callable[[T], T] | None = None,
    ) -> Reply[T]: ...


def strip_think_blocks(text: str) -> str:
    """Drop Qwen3 `<think>…</think>` (and the empty tag form) so only the answer remains."""
    return _THINK_BLOCK.sub("", text).strip()


def _null_as_default(model: type[BaseModel], data: Any) -> Any:
    """`data` without the nulls written for fields that take none and have a default, through
    nested models and lists of them: Qwen3.6-35B writes "top_desc": null where Qwen3-14B left the
    key out, and every such reply was refused (re7, 11/12/2026). A required field written null is
    kept, and refused as the model's mistake."""
    if not isinstance(data, dict):
        return data
    out: dict[str, Any] = {}
    for key, value in data.items():
        info = model.model_fields.get(key)
        if info is None:
            out[key] = value
            continue
        takes_null = info.annotation is Any or type(None) in _members(info.annotation)
        if value is None and not info.is_required() and not takes_null:
            continue
        nested = [
            a for a in _members(info.annotation) if isinstance(a, type) and issubclass(a, BaseModel)
        ]
        if nested and isinstance(value, dict):
            value = _null_as_default(nested[0], value)
        elif nested and isinstance(value, list):
            value = [_null_as_default(nested[0], v) for v in value]
        out[key] = value
    return out


def _members(annotation: Any) -> list[Any]:
    """The types an annotation names, unions and lists opened: list[Block] | None → [Block]."""
    found: list[Any] = []
    for arg in get_args(annotation) or (annotation,):
        if get_args(arg):
            found += _members(arg)
        else:
            found.append(arg)
    return found


def _json_payload(text: str, *, think_tags: bool = True) -> str:
    """Prefer a whole-string JSON object; otherwise take the outermost `{…}` span. `<think>` is
    stripped only from a model that writes its reasoning that way: another may quote the tag."""
    cleaned = strip_think_blocks(text) if think_tags else text.strip()
    if not cleaned:
        return cleaned
    try:
        json.loads(cleaned)
        return cleaned
    except json.JSONDecodeError:
        # Qwen3.6-35B, its reasoning split off by vLLM, writes a few sentences and then the object
        # in a ```json fence: the fence is the answer, wherever a brace sits in the sentences.
        fenced = _FENCED.findall(cleaned)
        if fenced:
            return str(fenced[-1]).strip()
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start >= 0 and end > start:
            return cleaned[start : end + 1]
        return cleaned


class LiteLLMGateway:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 20.0,
        profiles: Profiles | None = None,
    ) -> None:
        # One client for the worker's life, so its connection pool is shared by every call.
        # Thinking roles share this pool but override per-request timeout via the create() call.
        self._client = AsyncOpenAI(
            base_url=base_url.rstrip("/") + "/v1",
            api_key=api_key,
            timeout=timeout,
            max_retries=HTTP_RETRIES,
        )
        self._provider = OpenAIProvider(openai_client=self._client)
        self._agents: dict[tuple[str, type[BaseModel]], Agent[_Check | None, Any]] = {}
        self._prompted_agents: dict[
            tuple[str, type[BaseModel], bool], Agent[_Check | None, Any]
        ] = {}
        # None: the profiles installed for the worker (model_profile.current()), read per call.
        self._profiles = profiles
        # role → the prompt tokens per character its last answered call measured (_fit).
        self._rates: dict[str, float] = {}

    def profile(self, role: str) -> ModelProfile:
        return (self._profiles or model_profile.current()).for_role(role)

    def _agent(self, role: str, output: type[T]) -> Agent[_Check | None, T]:
        key = (role, output)
        if key not in self._agents:
            agent: Agent[_Check | None, Any] = Agent(
                OpenAIChatModel(role, provider=self._provider),
                output_type=NativeOutput(output),
                deps_type=_Check | None,
                retries=OUTPUT_RETRIES,
            )
            agent.output_validator(_checked)
            self._agents[key] = agent
        return self._agents[key]

    async def json_chat(
        self,
        role: str,
        system: str,
        user: str,
        output: type[T],
        *,
        max_tokens: int = 800,
        temperature: float = 0.0,
        validate: Callable[[T], T] | None = None,
    ) -> Reply[T]:
        """`temperature` above 0 only where several samples are wanted (N-version SQL).
        `validate` is the caller's check of an answer: one it refuses (a ValueError) is asked again
        with the reason, in the same conversation; OutputRefused when none passes.
        `max_tokens` is what the caller needs of the 16k reference model; the role's profile grows
        it with the model's window (ModelProfile.output_tokens)."""
        profile = self.profile(role)
        asked = profile.output_tokens(max_tokens)
        chars = len(system) + len(user)
        max_tokens = self._fit(role, profile, chars, asked)
        chat = (
            self._json_chat_prompted
            if profile.structured_output == "prompt"
            else self._json_chat_constrained
        )
        while True:
            try:
                reply = await chat(
                    role,
                    system,
                    user,
                    output,
                    profile,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    check=_Check(validate) if validate is not None else None,
                )
            except ModelUnavailable as exc:
                if not _over_window(exc):
                    raise
                if role in self._rates:
                    self._rates[role] *= REFUSED_RATE
                smaller = max(
                    MIN_OUTPUT_TOKENS, min(max_tokens // 2, self._fit(role, profile, chars, asked))
                )
                if smaller >= max_tokens:
                    raise
                max_tokens = smaller
                continue
            if reply.input_tokens and chars:
                self._rates[role] = reply.input_tokens / chars
            return reply

    def _fit(self, role: str, profile: ModelProfile, chars: int, asked: int) -> int:
        """The output asked, less what the prompt would leave no room for in the role's window. A
        role with no answered call yet has no rate: the output is asked whole, and a refusal
        halves it."""
        rate = self._rates.get(role)
        if rate is None:
            return asked
        prompt = int(chars * rate * FIT_MARGIN) + TEMPLATE_TOKENS
        return max(MIN_OUTPUT_TOKENS, min(asked, profile.context_window - prompt))

    async def _json_chat_constrained(
        self,
        role: str,
        system: str,
        user: str,
        output: type[T],
        profile: ModelProfile,
        *,
        max_tokens: int,
        temperature: float,
        check: _Check | None = None,
    ) -> Reply[T]:
        started = time.monotonic()
        settings = ModelSettings(max_tokens=max_tokens)
        if profile.send_temperature:
            settings["temperature"] = temperature
        if profile.timeout_s is not None:
            settings["timeout"] = profile.timeout_s
        if profile.reasoning_effort:
            settings["extra_body"] = {"reasoning_effort": profile.reasoning_effort}
        try:
            result = await self._agent(role, output).run(
                user, instructions=system, model_settings=settings, deps=check
            )
        except AgentRunError as exc:
            if check is not None and check.refused is not None:
                _refused_on_trace(role, started)
                raise OutputRefused(check.refused) from exc
            # Kept short: the message lands in a candidate's error and a run's trace.
            # The trace keeps the kind of failure only: the message can quote the provider's body.
            status = getattr(exc, "status_code", None)
            turn_trace.model_call(
                role=role,
                model=role,
                input_tokens=0,
                output_tokens=0,
                latency_ms=int((time.monotonic() - started) * 1000),
                error=type(exc).__name__ + (f" {status}" if status else ""),
            )
            raise ModelUnavailable(f"{type(exc).__name__}: {str(exc)[:200]}") from exc
        reply = Reply(
            content=result.output,
            model=result.response.model_name or role,
            tokens=result.usage.total_tokens,
            latency_ms=int((time.monotonic() - started) * 1000),
            # The last request's prompt, not the run's: an output retry would count it twice.
            input_tokens=result.response.usage.input_tokens or 0,
        )
        # What was asked of the model, without its content, on the turn's trace (turn_trace.py).
        turn_trace.model_call(
            role=role,
            model=reply.model,
            input_tokens=result.usage.input_tokens or 0,
            output_tokens=result.usage.output_tokens or 0,
            latency_ms=reply.latency_ms,
        )
        return reply

    def _prompted(self, role: str, output: type[T], think_tags: bool) -> Agent[_Check | None, T]:
        """The role's agent for a model that writes its answer as free text: the reply is read by
        `_read_reply` (TextOutput); a reply that does not fit is asked again in the same
        conversation with its errors (ModelRetry), as the hand-written loop did. <think> is split
        off only where the profile says the model writes it: another may quote the tag."""
        key = (role, output, think_tags)
        if key not in self._prompted_agents:
            schema = output.model_json_schema()

            def read(text: str) -> T:
                return _read_reply(text, output, schema, think_tags=think_tags)

            model = OpenAIChatModel(
                role,
                provider=self._provider,
                profile=None if think_tags else OpenAIModelProfile(thinking_tags=_NO_THINK_TAGS),
            )
            agent: Agent[_Check | None, Any] = Agent(
                model,
                output_type=TextOutput(read),
                deps_type=_Check | None,
                retries=OUTPUT_RETRIES,
            )
            agent.output_validator(_checked)
            self._prompted_agents[key] = agent
        return self._prompted_agents[key]

    async def _json_chat_prompted(
        self,
        role: str,
        system: str,
        user: str,
        output: type[T],
        profile: ModelProfile,
        *,
        max_tokens: int,
        temperature: float,
        check: _Check | None = None,
    ) -> Reply[T]:
        """Free-form completion (no response_format) with the schema in the prompt, the reply
        read as JSON after any reasoning, one repair pass with its errors (pydantic-ai)."""
        started = time.monotonic()
        schema = json.dumps(output.model_json_schema(), ensure_ascii=False)
        settings = ModelSettings(
            max_tokens=max_tokens, timeout=profile.timeout_s or THINKING_TIMEOUT_S
        )
        if profile.send_temperature:
            settings["temperature"] = temperature
        if profile.reasoning_effort:
            # In the body as written, so LiteLLM maps it for whichever provider serves the role.
            settings["extra_body"] = {"reasoning_effort": profile.reasoning_effort}
        asked = (
            f"{user}\n\nReply with a JSON object that matches this schema "
            f"(after any private reasoning):\n{schema}"
        )
        try:
            result = await self._prompted(role, output, profile.think_tags).run(
                asked, instructions=system, model_settings=settings, deps=check
            )
        except AgentRunError as exc:
            if check is not None and check.refused is not None:
                _refused_on_trace(role, started)
                raise OutputRefused(check.refused) from exc
            status = getattr(exc, "status_code", None)
            # A reply that never fit is a ValidationError on the trace, as before; anything else
            # the kind of failure only (the message can quote the provider's body).
            kind = (
                "ValidationError"
                if isinstance(exc, UnexpectedModelBehavior) and status is None
                else type(exc).__name__ + (f" {status}" if status else "")
            )
            turn_trace.model_call(
                role=role,
                model=role,
                input_tokens=0,
                output_tokens=0,
                latency_ms=int((time.monotonic() - started) * 1000),
                error=kind,
            )
            raise ModelUnavailable(f"{kind}: {str(exc)[:200]}") from exc
        reply = Reply(
            content=result.output,
            model=result.response.model_name or role,
            tokens=result.usage.total_tokens,
            latency_ms=int((time.monotonic() - started) * 1000),
            # The last request's prompt, not the run's: a repair pass would count it twice.
            input_tokens=result.response.usage.input_tokens or 0,
        )
        turn_trace.model_call(
            role=role,
            model=reply.model,
            input_tokens=reply.input_tokens,
            output_tokens=result.response.usage.output_tokens or 0,
            latency_ms=reply.latency_ms,
        )
        return reply


def _refused_on_trace(role: str, started: float) -> None:
    turn_trace.model_call(
        role=role,
        model=role,
        input_tokens=0,
        output_tokens=0,
        latency_ms=int((time.monotonic() - started) * 1000),
        error="Refused",
    )


def _read_reply(text: str, output: type[T], schema: dict[str, Any], *, think_tags: bool) -> T:
    """A free-text reply as `output`: the JSON after any reasoning (the last fenced block, else the
    outermost object), nulls for defaulted fields dropped. A reply that does not fit is asked
    again with its errors and the schema's field names."""
    payload = _json_payload(text, think_tags=think_tags)
    try:
        return output.model_validate(_null_as_default(output, json.loads(payload)))
    except (ValidationError, ValueError) as exc:
        raise ModelRetry(
            f"Validation errors:\n{str(exc)[:400]}\n\nFix the errors and reply with JSON only. "
            f"The schema fields include: {sorted(schema.get('properties', {}))}."
        ) from exc


def gateway_from_env() -> Gateway | None:
    url = os.environ.get("LITELLM_BASE_URL")
    if not url:
        return None
    key = os.environ.get("LITELLM_API_KEY", "")
    # Once per worker: the profiles size the agent's prompts too (model_profile.grown).
    model_profile.install(model_profile.load(url, key))
    return LiteLLMGateway(url, key)

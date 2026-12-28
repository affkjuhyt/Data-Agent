"""What the model behind each LiteLLM role can do, so the agent asks it for what it can give.

Every chat role (planner, responder, …) is an alias in deploy/docker/litellm/config.yaml. Until
02/12/2026 the gateway and the agent were sized for the one model all of them map to, Qwen3-14B-AWQ
with a 16 384-token window: reasoning written inline as `<think>…</think>`, JSON constrained by
vLLM, prompts cut to fit. A stronger model (Claude, GPT, a larger Qwen) given the same cuts answers
no better, so the cuts and the call's shape are read from the role's profile here.

The profile comes from the alias's `model_info` in LiteLLM's config (its /model/info endpoint),
then from `LLM_MODEL_PROFILES` (JSON, {role: {key: value}}) for a run that tries a value without
a redeploy. A key left out keeps the default, which is exactly today's Qwen3-14B behaviour: a role
whose alias carries no model_info, or a worker that cannot reach /model/info, changes nothing.

Keys of model_info, all optional:
    max_input_tokens            the context window (LiteLLM's own key; it fills it for models it
                                knows, e.g. anthropic/… or openai/gpt-…)
    max_output_tokens           the most output one call may ask for (LiteLLM's own key)
    dataagent_profile           a name for the reports (agent-eval prints it)
    dataagent_structured_output json_schema: response_format carries the answer's schema (vLLM
                                constrains decoding, Claude/GPT have native structured output);
                                prompt: the schema is in the prompt, the reply is validated and
                                repaired once (needed where constrained decoding would erase the
                                model's reasoning, as with Qwen3's enable_thinking)
    dataagent_think_tags        the reply carries its reasoning inline as <think>…</think>, which
                                is stripped before the JSON is read (Qwen3, DeepSeek-R1)
    dataagent_reasoning_effort  low/medium/high…: sent as `reasoning_effort`, which LiteLLM maps
                                to the provider's own setting (OpenAI's reasoning_effort,
                                Anthropic's thinking/effort)
    dataagent_send_temperature  false for models that refuse a temperature (reasoning models)
    dataagent_timeout_s         seconds one request may take (deep reasoning takes minutes)
    dataagent_frontier          a model outside the organisation serves the deployment: a call it
                                answers makes the receipt say so (frontier_used, invariant 14)
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

import httpx

logger = logging.getLogger(__name__)

StructuredOutput = Literal["json_schema", "prompt"]

# The window every fixed limit of the agent was sized for (Qwen3-14B-AWQ served with
# max_model_len 16 384): a profile with this window gets exactly those limits.
REFERENCE_CONTEXT = 16_384
DEFAULT_NAME = "qwen3-14b-awq"
# Roles whose Qwen alias has enable_thinking: true. The schema goes in the prompt for them:
# constrained decoding would force JSON tokens at once and erase the reasoning the alias is for.
THINKING_ROLES = frozenset({"responder", "orchestrator-planner"})
# The role whose prompt the catalogue, corpus, conversation and space description fill.
PLANNING_ROLE = "planner"


@dataclass(frozen=True)
class ModelProfile:
    name: str = DEFAULT_NAME
    context_window: int = REFERENCE_CONTEXT
    max_output_tokens: int = 8_192
    structured_output: StructuredOutput = "json_schema"
    think_tags: bool = True
    reasoning_effort: str | None = None
    send_temperature: bool = True
    timeout_s: float | None = None
    frontier: bool = False

    @property
    def ratio(self) -> float:
        """How many reference windows the model has, never below one: a smaller window keeps
        today's limits and the gateway's context-window retry stays the safety net."""
        return max(1.0, self.context_window / REFERENCE_CONTEXT)

    def output_tokens(self, asked: int) -> int:
        """The output a caller sized for the reference model gets on this one: grown with the
        window, never past what the model may write in one call."""
        return max(1, min(int(asked * self.ratio), self.max_output_tokens))


def default_for(role: str) -> ModelProfile:
    """Today's behaviour for a role, with nothing configured."""
    if role in THINKING_ROLES:
        return ModelProfile(structured_output="prompt")
    return ModelProfile()


# model_info key → profile field and how to read it.
_KEYS: dict[str, tuple[str, type]] = {
    "dataagent_profile": ("name", str),
    "max_input_tokens": ("context_window", int),
    "max_output_tokens": ("max_output_tokens", int),
    "dataagent_structured_output": ("structured_output", str),
    "dataagent_think_tags": ("think_tags", bool),
    "dataagent_reasoning_effort": ("reasoning_effort", str),
    "dataagent_send_temperature": ("send_temperature", bool),
    "dataagent_timeout_s": ("timeout_s", float),
    "dataagent_frontier": ("frontier", bool),
}


def _flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def profile_of(role: str, info: Mapping[str, Any] | None) -> ModelProfile:
    """The role's default with every usable key of `info` over it; a value that does not read is
    left at the default (logged), so a typo cannot take a role down."""
    profile = default_for(role)
    changes: dict[str, Any] = {}
    for key, (attr, kind) in _KEYS.items():
        value = (info or {}).get(key)
        if value is None or value == "":
            continue
        try:
            if kind is bool:
                read: Any = _flag(value)
            elif kind is int:
                read = int(value)
                if read <= 0:
                    raise ValueError(value)
            elif kind is float:
                read = float(value)
                if read <= 0:
                    raise ValueError(value)
            else:
                read = str(value)
        except (TypeError, ValueError):
            logger.warning("model profile of %s: %s=%r ignored", role, key, value)
            continue
        if attr == "structured_output" and read not in ("json_schema", "prompt"):
            logger.warning("model profile of %s: %s=%r ignored", role, key, value)
            continue
        changes[attr] = read
    return dataclasses.replace(profile, **changes) if changes else profile


class Profiles:
    """The profile of each role; a role nobody described has its default."""

    def __init__(
        self,
        by_role: Mapping[str, ModelProfile] | None = None,
        frontier_deployments: Mapping[str, bool] | None = None,
    ) -> None:
        self._by_role = dict(by_role or {})
        # model_info.id → served by a model outside the organisation.
        self._frontier = dict(frontier_deployments or {})

    def for_role(self, role: str) -> ModelProfile:
        return self._by_role.get(role) or default_for(role)

    def served_externally(self, role: str, deployment_id: str | None) -> bool:
        """Whether the deployment that answered (LiteLLM's x-litellm-model-id) is outside the
        organisation. One added since the profiles were read counts as outside when the api added
        it (dataagent-…): the receipt may overstate an external call, never hide one."""
        if deployment_id in self._frontier:
            return self._frontier[deployment_id]
        if deployment_id and deployment_id.startswith("dataagent-"):
            return True
        return self.for_role(role).frontier

    def described(self) -> bool:
        """Some role has a profile: what an unreachable /model/info never gives."""
        return bool(self._by_role)

    def names(self, roles: tuple[str, ...] = (PLANNING_ROLE, "responder")) -> dict[str, str]:
        """role → `name (window)`, for a report that must say which model it measured."""
        out = {}
        for role in roles:
            p = self.for_role(role)
            out[role] = f"{p.name} ({p.context_window} ctx)"
        return out


def _order(row: Mapping[str, Any]) -> float:
    for part in ("litellm_params", "model_info"):
        section = row.get(part)
        order = section.get("order") if isinstance(section, Mapping) else None
        if isinstance(order, int | float) and not isinstance(order, bool):
            return float(order)
    return float("inf")


def from_model_info(
    rows: list[Mapping[str, Any]], overrides: Mapping[str, Mapping[str, Any]] | None = None
) -> Profiles:
    """Profiles from /model/info's `data` rows (one per deployment) with `overrides` (role → keys)
    over them. Of a role's deployments the one LiteLLM serves counts: the lowest `order`, as its
    router picks (a role assigned on Quản trị > Mô hình AI has order 1 over config.yaml's)."""
    infos: dict[str, dict[str, Any]] = {}
    frontier: dict[str, bool] = {}
    for row in sorted(rows, key=_order):
        role = row.get("model_name")
        info = row.get("model_info")
        info = dict(info) if isinstance(info, Mapping) else {}
        if info.get("id"):
            frontier[str(info["id"])] = _flag(info.get("dataagent_frontier", False))
        if isinstance(role, str) and role not in infos:
            infos[role] = info
    for role, keys in (overrides or {}).items():
        if isinstance(keys, Mapping):
            infos.setdefault(role, {}).update(keys)
    return Profiles({role: profile_of(role, info) for role, info in infos.items()}, frontier)


def _env_overrides(env: Mapping[str, str]) -> dict[str, Mapping[str, Any]]:
    raw = env.get("LLM_MODEL_PROFILES", "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("LLM_MODEL_PROFILES is not JSON; ignored")
        return {}
    return parsed if isinstance(parsed, dict) else {}


def load(
    base_url: str,
    api_key: str,
    *,
    env: Mapping[str, str] | None = None,
    timeout: float = 5.0,
) -> Profiles:
    """Read every role's model_info from LiteLLM once. Unreachable or refused, the roles keep
    their defaults (today's model): a worker never fails to start over a profile."""
    env = os.environ if env is None else env
    rows: list[Mapping[str, Any]] = []
    try:
        response = httpx.get(
            base_url.rstrip("/") + "/model/info",
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
            timeout=timeout,
        )
        response.raise_for_status()
        data = response.json().get("data")
        rows = [r for r in data if isinstance(r, Mapping)] if isinstance(data, list) else []
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        logger.warning("model profiles: /model/info unreadable (%s); defaults kept", exc)
    return from_model_info(rows, _env_overrides(env))


_current = Profiles()


def current() -> Profiles:
    return _current


def install(profiles: Profiles) -> None:
    """Make `profiles` what the agent sizes its prompts by (the gateway installs what it loaded)."""
    global _current
    _current = profiles


def grown(reference: int, *, up_to: int, role: str = PLANNING_ROLE) -> int:
    """A prompt limit sized for the 16k reference window (the agent's own constant, unchanged),
    grown with the role's window. `up_to` is where more stops helping: past it the prompt is mostly
    noise for the planner whatever the window (a 1M-token window would otherwise list 320 earlier
    turns). The reference profile gets `reference` itself."""
    return max(reference, min(int(reference * current().for_role(role).ratio), up_to))

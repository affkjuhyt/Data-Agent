"""Request and response shapes of the skill module (tab 4 A3, group "Kỹ năng").

Responses are the table's columns minus org_id, created_by, updated_by, deleted_at (A3 "Trả về").
"""

from __future__ import annotations

import datetime
import re
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from libs.code_sandbox.local import SKILL_LIMITS

Category = Literal[
    "decomposition", "causal", "forecast", "reconciliation", "quality", "report", "custom"
]
Scope = Literal["personal", "data_space", "org"]
Origin = Literal["manual", "from_session", "agent_suggested"]
SuggestionStatus = Literal["open", "accepted", "dismissed"]

_CODE = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$"


class SandboxLimits(BaseModel):
    """BR-94 (and BR-08): a step gets at most 2 vCPU, 4 GB and 120 seconds, and never the network."""

    model_config = ConfigDict(extra="forbid")

    cpu: float | None = Field(default=None, gt=0, le=2)
    memory_mb: int | None = Field(default=None, gt=0, le=4096)
    timeout_s: int | None = Field(default=None, gt=0, le=120)
    network: Literal[False] = False


class SkillCreate(BaseModel):
    code: str = Field(pattern=_CODE)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4_000)
    category: Category
    scope: Scope = "personal"
    origin: Origin = "manual"
    # The workspace (from_session) or the suggestion (agent_suggested) the skill came from.
    origin_ref: uuid.UUID | None = None
    # from_session (UC-03-03 step 3): the session's values that become the skill's parameters,
    # by name, as {"period": "2026-09", "region": "Miền Bắc"}.
    params: dict[str, str] = Field(default_factory=dict, max_length=20)
    # from_session: the tiles the author kept (all that ran when absent).
    tile_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)

    @field_validator("params")
    @classmethod
    def _param_names(cls, value: dict[str, str]) -> dict[str, str]:
        for name, given in value.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", name):
                raise ValueError(f"{name!r} is not a parameter name (a-z, 0-9, _)")
            if not 0 < len(given) <= 200:
                raise ValueError(f"{name}: a value of 1 to 200 characters")
        return value


class SkillView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    data_space_id: uuid.UUID | None
    code: str
    name: str
    description: str | None
    category: str
    scope: str
    owner_id: uuid.UUID
    origin: str
    origin_ref: uuid.UUID | None
    current_version: int | None
    replaced_by_skill_id: uuid.UUID | None
    # Runs of the last 30 days (skill_run, mode run, not eval), counted when listed: the stored
    # column has no writer.
    run_count_30d: int
    created_at: datetime.datetime
    updated_at: datetime.datetime
    # What the library row shows of the versions without reading each skill: one waiting for
    # review, one under test, and the steps of the published version.
    pending_version_id: uuid.UUID | None = None
    has_testing_version: bool = False
    step_count: int = 0
    # AC-03-05-03: whether the caller can run the published version, and why not: a table its
    # metrics read is hidden from them.
    runnable: bool = True
    not_runnable_reason: str | None = None


class VersionCreate(BaseModel):
    params_schema: dict[str, Any]
    steps: list[dict[str, Any]] = Field(min_length=1, max_length=100)
    template_md: str | None = Field(default=None, max_length=20_000)
    metric_version_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    sandbox_limits: SandboxLimits | None = None


class VersionPatch(BaseModel):
    params_schema: dict[str, Any] | None = None
    steps: list[dict[str, Any]] | None = Field(default=None, min_length=1, max_length=100)
    template_md: str | None = Field(default=None, max_length=20_000)
    sandbox_limits: SandboxLimits | None = None


class VersionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    skill_id: uuid.UUID
    version: int
    params_schema: Any
    steps: Any
    template_md: str | None
    metric_version_ids: list[uuid.UUID]
    sandbox_limits: Any
    status: str
    eval_run_id: uuid.UUID | None

    @field_validator("sandbox_limits", mode="before")
    @classmethod
    def effective_limits(cls, stored: Any) -> dict[str, Any]:
        """AC-03-01-05: what a Python step of this version gets, defaults filled in (2 vCPU,
        4 GiB, 120 s, never the network), as the worker applies it (code_sandbox.limits_of)."""
        return {**SKILL_LIMITS.view(), **(stored or {}), "network": False}

    approved_by: uuid.UUID | None
    approved_at: datetime.datetime | None
    approval_steps: int
    retire_at: datetime.datetime | None
    created_at: datetime.datetime


class VersionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    version: int
    status: str
    eval_run_id: uuid.UUID | None
    approved_at: datetime.datetime | None
    retire_at: datetime.datetime | None
    created_at: datetime.datetime


class SkillUse(BaseModel):
    """Where the published version is used (UC-03-06): an agent, a session, a report made from
    that session."""

    kind: Literal["agent", "session", "report_schedule"]
    id: uuid.UUID
    name: str
    owner_id: uuid.UUID


class SkillDetail(SkillView):
    # The version a run uses (published, or published then flagged needs_review, UC-03-04 1a).
    published_version: VersionView | None = None
    versions: list[VersionSummary] = Field(default_factory=list)
    # AC-03-06-01: listed before a version is retired, so its owner sees who moves.
    used_by: list[SkillUse] = Field(default_factory=list)


class RunCreate(BaseModel):
    params: dict[str, Any]
    as_of: datetime.date | None = None


class TryRequest(BaseModel):
    """POST /v1/skill-versions/{id}:try: one trial of a draft with these parameters."""

    params: dict[str, Any]


class ToolView(BaseModel):
    """A tool an agent may be given (tab 5 G2): code, what it does, its permission level."""

    code: str
    level: Literal["read", "write_derived", "external_send", "system_action"]
    description: str
    executed_by: str
    default_checkpoint: str | None
    # Source, so the library can group by it. Every tool_def is "native"; wire-into-agent Part A
    # adds outbound MCP tools as "mcp:<server>".
    provider: str = "native"
    # The agent kinds this tool is allowed for; empty means any. The builder's picker hides a tool
    # an agent's kind may not be given (create_config is the real gate).
    restricted_agent_kinds: list[str] = Field(default_factory=list)


class Accepted(BaseModel):
    """A1.6: the body of a 202, next to the Location header."""

    id: uuid.UUID
    status: str
    poll_after_ms: int


class RunStepView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    seq: int
    name: str
    query_run_id: uuid.UUID | None
    output: Any
    status: str
    duration_ms: int | None
    created_at: datetime.datetime


class RunView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    skill_version_id: uuid.UUID
    data_space_id: uuid.UUID
    caller_kind: str
    caller_ref: uuid.UUID | None
    principal_id: uuid.UUID
    params: Any
    as_of: datetime.date | None
    status: str
    result: Any
    result_ref: str | None
    started_at: datetime.datetime | None
    finished_at: datetime.datetime | None
    error: str | None
    created_at: datetime.datetime


class RunDetail(RunView):
    skill_id: uuid.UUID
    version: int
    steps: list[RunStepView] = Field(default_factory=list)


class RetireRequest(BaseModel):
    replaced_by_skill_id: uuid.UUID | None = None
    reason: str = Field(min_length=1, max_length=4_000, pattern=r"\S")


class ShareRequest(BaseModel):
    scope: Scope


class SuggestionView(BaseModel):
    """BR-98: the step structure and the sessions it was seen in, never a cell's content."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    data_space_id: uuid.UUID
    pattern: Any
    session_ids: list[uuid.UUID]
    user_count: int
    status: str
    dismissed_until: datetime.datetime | None
    accepted_skill_id: uuid.UUID | None
    created_at: datetime.datetime
    updated_at: datetime.datetime

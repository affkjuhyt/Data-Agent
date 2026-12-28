"""Response shapes for governance administration endpoints."""

from __future__ import annotations

import datetime
import decimal
import uuid
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr

from services.api.kernel.pagination import Page
from services.api.modules.governance import vendors


def _api_key(value: SecretStr) -> SecretStr:
    key = value.get_secret_value().strip()
    problem = vendors.api_key_problem(key)
    if problem:
        raise ValueError(problem)
    return SecretStr(key)


def _endpoint(value: str) -> str:
    # The scheme a kind needs and the addresses are the route's to check: here only the shape.
    problem = vendors.endpoint_url_problem(value, "on_prem")
    if problem:
        raise ValueError(problem)
    return value


def _model_name(value: str) -> str:
    problem = vendors.model_name_problem(value.strip())
    if problem:
        raise ValueError(problem)
    return value.strip()


ApiKey = Annotated[SecretStr, Field(min_length=1, max_length=600), AfterValidator(_api_key)]
Endpoint = Annotated[str, Field(min_length=1, max_length=2_000), AfterValidator(_endpoint)]
ModelName = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_model_name)]


class ModelProviderView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    display_name: str
    kind: str
    api_style: str
    endpoint: str
    data_region: str | None
    zero_retention: bool
    contract_ref: str | None
    max_classification: str
    enabled: bool
    approved_by: uuid.UUID | None
    approved_at: datetime.datetime | None
    price: Any
    monthly_budget_vnd: decimal.Decimal | None
    monthly_cost_vnd: decimal.Decimal = decimal.Decimal("0")
    # Whether a key is stored; the key itself and its OpenBao path never leave the api.
    has_api_key: bool = False
    status: str
    created_at: datetime.datetime
    updated_at: datetime.datetime


ModelProviderPage = Page[ModelProviderView]


class ModelRouteDecisionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    data_space_id: uuid.UUID | None
    task: str
    caller_kind: str
    caller_id: uuid.UUID | None
    data_product_id: uuid.UUID | None
    product_scope: str
    context_labels: list[str]
    max_classification: str
    contains_internal_data: bool
    pii_redactions: int
    candidate_provider_id: uuid.UUID | None
    decision: str
    reasons: list[str]
    chosen_provider_id: uuid.UUID
    model_name: str
    prompt_sha256: str
    input_tokens: int | None
    output_tokens: int | None
    outcome: str
    model_usage_id: uuid.UUID | None
    decided_at: datetime.datetime


ModelRouteDecisionPage = Page[ModelRouteDecisionView]


class ModelProviderTest(BaseModel):
    model_name: ModelName


class ModelProviderTestResult(BaseModel):
    provider_id: uuid.UUID
    model_name: str
    outcome: Literal["ok", "error"]
    latency_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    error: str | None = None


class ModelProviderCreate(BaseModel):
    code: str = Field(min_length=1, max_length=100)
    display_name: str = Field(min_length=1, max_length=500)
    kind: Literal["on_prem", "frontier"]
    api_style: Literal["openai_compatible", "anthropic_messages", "google_genai", "other"] = (
        "openai_compatible"
    )
    endpoint: Endpoint
    secret_ref: str | None = Field(default=None, max_length=500)
    data_region: str | None = Field(default=None, max_length=200)
    zero_retention: bool = False
    contract_ref: str | None = Field(default=None, max_length=500)
    price: dict[str, Any] = Field(default_factory=dict)
    monthly_budget_vnd: decimal.Decimal | None = Field(default=None, ge=0, max_digits=14)
    # Pasted once: stored in OpenBao, the row keeps only the path (instead of secret_ref).
    api_key: ApiKey | None = None


class ModelProviderKey(BaseModel):
    api_key: ApiKey


class ModelProviderModels(BaseModel):
    provider_id: uuid.UUID
    latency_ms: int
    models: list[str]


class PresetModel(BaseModel):
    id: str
    max_input_tokens: int | None = None
    max_output_tokens: int | None = None
    structured_output: Literal["json_schema", "prompt"] | None = None
    reasoning_effort: str | None = None
    send_temperature: bool | None = None
    timeout_s: int | None = None


class ProviderPreset(BaseModel):
    id: str
    vendor: str
    kind: Literal["on_prem", "frontier"]
    api_style: Literal["openai_compatible", "anthropic_messages", "google_genai"]
    endpoint: str
    key_url: str | None
    data_region: str | None
    retention_note: str
    models: list[PresetModel]


class ModelServing(BaseModel):
    """A deployment LiteLLM serves a role with; never its key."""

    source: Literal["local", "assigned"]
    model: str
    profile: str | None = None
    max_input_tokens: int | None = None
    host: str | None = None


class ModelRoleAssignment(BaseModel):
    provider_id: uuid.UUID
    provider_name: str | None
    provider_kind: str | None
    model_name: str
    assigned_by: uuid.UUID | None
    assigned_at: datetime.datetime | None


class ModelRoleView(BaseModel):
    role: str
    label: str
    description: str
    task: str
    local_only: bool
    # Why the role is not assignable at all (the embedder), else None.
    fixed_reason: str | None
    # Whether a model outside the organisation serves it; null when LiteLLM was not read. The only
    # thing an organisation that does not own the gateway learns of it.
    served_externally: bool | None
    serving: ModelServing | None
    local: ModelServing | None
    assignment: ModelRoleAssignment | None
    # LiteLLM serves something other than the assignment (an apply or a withdrawal failed).
    drift: bool


class ModelRoles(BaseModel):
    gateway: Literal["ok", "no_data"]
    gateway_error: str | None
    # This organisation owns the shared gateway (LLM_GATEWAY_ORG_ID), the installation has no
    # other organisation, so it may assign roles; else assign_blocked_reason says why not.
    can_assign: bool
    assign_blocked_reason: str | None
    roles: list[ModelRoleView]


class ModelRoleAssign(BaseModel):
    provider_id: uuid.UUID
    model_name: ModelName
    # A frontier model for a role sends that role's whole context out: the admin says so.
    accept_data_exposure: bool = False


class ModelProviderPatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=500)
    endpoint: Endpoint | None = None
    secret_ref: str | None = Field(default=None, max_length=500)
    data_region: str | None = Field(default=None, max_length=200)
    zero_retention: bool | None = None
    contract_ref: str | None = Field(default=None, max_length=500)
    price: dict[str, Any] | None = None
    monthly_budget_vnd: decimal.Decimal | None = Field(default=None, ge=0, max_digits=14)
    enabled: bool | None = None
    status: Literal["active", "suspended", "retired"] | None = None


class ModelProviderApprove(BaseModel):
    note: str = Field(min_length=1, max_length=2_000)

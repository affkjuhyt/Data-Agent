"""Which model serves each agent role, applied through LiteLLM's own model management (D116).

The worker calls LiteLLM roles (planner, responder, …) and never names a provider. A role is pointed
at a registered provider by adding a deployment of that role name with `order` 1 (`POST /model/new`,
kept in LiteLLM's database with STORE_MODEL_IN_DB): LiteLLM's router then serves only the lowest
order, so config.yaml's local deployment, which has none, stands aside until the added one is
deleted (`POST /model/delete`). The desired state is the organisation's `model_roles` AI setting;
`reconcile` brings LiteLLM to it and never pushes an assignment the rules refuse (BR-180).
"""

from __future__ import annotations

import asyncio
import datetime
import hashlib
import json
import logging
import os
import urllib.parse
import uuid
from pathlib import Path as FilePath
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Path
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db.models import governance
from services.api.catalogue import endpoint
from services.api.kernel.auth import CurrentPrincipal, Principal
from services.api.kernel.db import transaction
from services.api.kernel.problems import Problem
from services.api.modules.governance import settings, vendors
from services.api.modules.governance.schemas import (
    ModelRoleAssign,
    ModelRoleAssignment,
    ModelRoles,
    ModelRoleView,
    ModelServing,
    ProviderPreset,
)

logger = logging.getLogger(__name__)
router = APIRouter()
ROLE = "svc_governance"
SETTING_KEY = "model_roles"
_CATALOGUE = json.loads(FilePath(__file__).with_name("model_catalogue.json").read_text("utf-8"))
PRESETS = [ProviderPreset.model_validate(p) for p in _CATALOGUE["providers"]]
ROLES: dict[str, dict[str, Any]] = {r["role"]: r for r in _CATALOGUE["roles"]}
_MODELS = {m.id: m for p in PRESETS for m in p.models}
# LiteLLM's provider prefix per api_style, and the version path it appends itself.
_LITELLM_PREFIX = {
    "openai_compatible": "openai",
    "anthropic_messages": "anthropic",
    "google_genai": "gemini",
}
_VERSION_PATH = {"anthropic_messages": "/v1", "google_genai": "/v1beta"}


class GatewayUnavailable(Exception):
    """LiteLLM could not be read or changed; the message is for the admin."""


async def _litellm(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    base = os.environ.get("LITELLM_BASE_URL", "").rstrip("/")
    if not base:
        raise GatewayUnavailable("api chưa được cấu hình LITELLM_BASE_URL.")
    key = os.environ.get("LITELLM_API_KEY", "")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            reply = await client.request(
                method, base + path, json=body, headers={"Authorization": f"Bearer {key}"}
            )
    except httpx.HTTPError as exc:
        raise GatewayUnavailable("Không kết nối được cổng mô hình LiteLLM.") from exc
    # The body is never quoted: LiteLLM may echo the deployment it was sent, key included.
    if reply.status_code >= 400:
        hint = " Cần STORE_MODEL_IN_DB=True và DATABASE_URL cho LiteLLM." if body else ""
        raise GatewayUnavailable(f"LiteLLM từ chối (HTTP {reply.status_code}).{hint}")
    return reply.json()


def deployment_id(org_id: uuid.UUID, role: str) -> str:
    return f"dataagent-{org_id}-{role}"


def _revision(provider: governance.ModelProvider, model_name: str) -> str:
    """What the deployment depends on: any change means LiteLLM gets it again."""
    parts = (provider.id, model_name, provider.endpoint, provider.api_style, provider.secret_ref)
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:16]


def deployment(
    org_id: uuid.UUID,
    role: str,
    provider: governance.ModelProvider,
    model_name: str,
    key: str | None,
) -> dict[str, Any]:
    """The LiteLLM deployment of `role` on `provider` (api_style → LiteLLM's parameters), with the
    model's profile as model_info, which the worker reads (worker_agent/model_profile.py)."""
    base = provider.endpoint.rstrip("/").removesuffix("/chat/completions")
    base = base.removesuffix(_VERSION_PATH.get(provider.api_style, "\0"))
    known = _MODELS.get(model_name)
    # A model the catalogue does not know gets the schema in its prompt, which any model follows.
    profile = (
        known.model_dump(exclude={"id"}, exclude_none=True)
        if known
        else {"structured_output": "prompt"}
    )
    info: dict[str, Any] = {
        "id": deployment_id(org_id, role),
        "order": 1,
        "dataagent_profile": model_name,
        "dataagent_org_id": str(org_id),
        "dataagent_provider_id": str(provider.id),
        "dataagent_frontier": provider.kind == "frontier",
        "dataagent_revision": _revision(provider, model_name),
    }
    if provider.kind == "frontier":
        info["dataagent_think_tags"] = False  # a local Qwen may still write <think>, stripped
    for key_name in ("max_input_tokens", "max_output_tokens"):
        if key_name in profile:
            info[key_name] = profile.pop(key_name)
    info.update({f"dataagent_{name}": value for name, value in profile.items()})
    return {
        "model_name": role,
        "litellm_params": {
            "model": f"{_LITELLM_PREFIX[provider.api_style]}/{model_name}",
            "api_base": base,
            "api_key": key or "not-needed",
            "drop_params": True,
            "order": 1,
        },
        "model_info": info,
    }


def refusal(provider: governance.ModelProvider | None, role: str, routing: Any) -> str | None:
    """Why `provider` may not serve `role` now, in words for the admin; None when it may."""
    entry = ROLES.get(role)
    if entry is None:
        return "Vai trò không có trong danh mục của agent."
    if entry.get("fixed_reason"):
        return str(entry["fixed_reason"])
    if provider is None or not provider.enabled or provider.status != "active":
        return "Provider phải đang bật và hoạt động."
    if provider.api_style not in _LITELLM_PREFIX:
        return f"Kiểu API {provider.api_style} chưa phục vụ được qua LiteLLM."
    if provider.kind != "frontier":
        return None
    if entry["task"] in settings.LOCAL_ONLY_TASKS:
        return "Vai trò này chỉ chạy tại chỗ (BR-180): SQL, lọc đầu vào và nhúng không ra ngoài."
    if provider.approved_at is None or not provider.zero_retention or provider.secret_ref is None:
        return "Provider frontier cần AC06 duyệt, cam kết không lưu dữ liệu và khoá API."
    policy = routing if isinstance(routing, dict) else {}
    if policy.get("enabled") is not True or entry["task"] not in (policy.get("tasks") or []):
        return f"Chính sách AI chưa cho tác vụ {entry['task']} dùng frontier."
    if policy.get("data_space_ids"):
        return (
            "Frontier đang giới hạn theo Data Space, mà một vai trò phục vụ mọi Data Space: "
            "bỏ giới hạn trước khi gán."
        )
    return None


async def _state(
    session: AsyncSession, principal: Principal, *, lock: bool = True
) -> tuple[dict[str, Any], Any, dict[uuid.UUID, governance.ModelProvider]]:
    """The desired roles, frontier_routing and the providers the roles name."""
    row = await settings.setting(session, principal, SETTING_KEY, lock=lock)
    desired = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
    routing_row = await settings.setting(session, principal, "frontier_routing")
    ids = {uuid.UUID(a["provider_id"]) for a in desired.values()}
    providers = (
        {
            p.id: p
            for p in await session.scalars(
                select(governance.ModelProvider).where(
                    governance.ModelProvider.org_id == principal.org_id,
                    governance.ModelProvider.id.in_(ids),
                )
            )
        }
        if ids
        else {}
    )
    return desired, routing_row.value if routing_row else None, providers


async def drop_ineligible(session: AsyncSession, principal: Principal) -> None:
    """Take out of the desired state every role whose provider may no longer serve it, in the
    transaction of the change that made it so. Re-enabling the provider does not bring it back:
    the admin assigns again and accepts the exposure again."""
    desired, routing, providers = await _state(session, principal)
    kept = {
        role: a
        for role, a in desired.items()
        if refusal(providers.get(uuid.UUID(a["provider_id"])), role, routing) is None
    }
    if kept != desired:
        await settings.write_setting(session, principal, SETTING_KEY, kept)


async def _deployments() -> list[dict[str, Any]]:
    data = (await _litellm("GET", "/model/info")).get("data")
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def _id(row: dict[str, Any]) -> str:
    return str((row.get("model_info") or {}).get("id") or "")


async def reconcile(
    org_id: uuid.UUID,
    desired: dict[str, Any],
    providers: dict[uuid.UUID, governance.ModelProvider],
    routing: Any,
) -> None:
    ours = {
        _id(row): row for row in await _deployments() if _id(row).startswith(f"dataagent-{org_id}-")
    }
    wanted: dict[str, tuple[str, governance.ModelProvider, str]] = {}
    for role, a in desired.items():
        provider = providers.get(uuid.UUID(a["provider_id"]))
        if provider is not None and refusal(provider, role, routing) is None:
            wanted[deployment_id(org_id, role)] = (role, provider, a["model_name"])
    for row_id, row in ours.items():
        want = wanted.get(row_id)
        if want is None or (row.get("model_info") or {}).get("dataagent_revision") != _revision(
            want[1], want[2]
        ):
            await _litellm("POST", "/model/delete", {"id": row_id})
            ours[row_id] = {}
    for row_id, (role, provider, model_name) in wanted.items():
        if ours.get(row_id):
            continue
        try:
            key = await asyncio.to_thread(vendors.secret_value, provider.secret_ref)
        except vendors.ProviderUnavailable as exc:
            raise GatewayUnavailable(str(exc)) from exc
        await _litellm("POST", "/model/new", deployment(org_id, role, provider, model_name, key))


async def sync(principal: Principal) -> str | None:
    """Bring LiteLLM to the organisation's desired state after a change already committed; the
    reason it could not, or None. A failure shows as drift on the roles screen."""
    if not _owns_gateway(principal):
        return None
    try:
        async with transaction(ROLE, principal) as session:
            desired, routing, providers = await _state(session, principal, lock=False)
        await reconcile(principal.org_id, desired, providers, routing)
    except GatewayUnavailable as exc:
        logger.warning("model roles not applied to LiteLLM: %s", exc)
        return str(exc)
    return None


def _owns_gateway(principal: Principal) -> bool:
    # One LiteLLM serves the installation: a role assigned by one organisation would answer the
    # questions of every other, so only the organisation the installation names may assign.
    return os.environ.get("LLM_GATEWAY_ORG_ID", "").strip() == str(principal.org_id)


def _serving(row: dict[str, Any]) -> ModelServing:
    params, info = row.get("litellm_params") or {}, row.get("model_info") or {}
    host = urllib.parse.urlsplit(str(params.get("api_base") or "")).hostname
    window = info.get("max_input_tokens")
    return ModelServing(
        source="assigned" if _id(row).startswith("dataagent-") else "local",
        model=str(params.get("model") or row.get("model_name") or ""),
        profile=info.get("dataagent_profile"),
        max_input_tokens=window if isinstance(window, int) else None,
        host=host,
    )


def _order(row: dict[str, Any]) -> float:
    order = (row.get("litellm_params") or {}).get("order") or (row.get("model_info") or {}).get(
        "order"
    )
    return float(order) if isinstance(order, int | float) else float("inf")


@router.get(
    "/v1/admin/model-provider-presets",
    response_model=list[ProviderPreset],
    **endpoint("GET", "/v1/admin/model-provider-presets", operation_id="listModelProviderPresets"),
)
async def list_presets(principal: CurrentPrincipal) -> list[ProviderPreset]:
    return PRESETS


@router.get(
    "/v1/admin/model-roles",
    response_model=ModelRoles,
    **endpoint("GET", "/v1/admin/model-roles", operation_id="listModelRoles"),
)
async def list_model_roles(principal: CurrentPrincipal) -> ModelRoles:
    async with transaction(ROLE, principal) as session:
        desired, _, providers = await _state(session, principal, lock=False)
    error = None
    try:
        rows = await _deployments()
    except GatewayUnavailable as exc:
        rows, error = [], str(exc)
    views = []
    for role, entry in ROLES.items():
        mine = sorted((r for r in rows if r.get("model_name") == role), key=_order)
        local = next((r for r in mine if not _id(r).startswith("dataagent-")), None)
        ours = next((r for r in mine if _id(r) == deployment_id(principal.org_id, role)), None)
        a = desired.get(role)
        provider = providers.get(uuid.UUID(a["provider_id"])) if a else None
        expected = _revision(provider, a["model_name"]) if a and provider else None
        drift = error is None and (
            (ours or {}).get("model_info", {}).get("dataagent_revision") != expected
        )
        views.append(
            ModelRoleView(
                role=role,
                label=entry["label"],
                description=entry["description"],
                task=entry["task"],
                local_only=entry["task"] in settings.LOCAL_ONLY_TASKS,
                fixed_reason=entry.get("fixed_reason"),
                serving=_serving(mine[0]) if mine else None,
                local=_serving(local) if local else None,
                assignment=ModelRoleAssignment(
                    provider_id=a["provider_id"],
                    provider_name=provider.display_name if provider else None,
                    provider_kind=provider.kind if provider else None,
                    model_name=a["model_name"],
                    assigned_by=a.get("assigned_by"),
                    assigned_at=a.get("assigned_at"),
                )
                if a
                else None,
                drift=drift,
            )
        )
    return ModelRoles(
        gateway="no_data" if error else "ok",
        gateway_error=error,
        can_assign=_owns_gateway(principal),
        roles=views,
    )


async def _apply(
    principal: Principal, role: str, assignment: dict[str, Any] | None, *, accepted: bool = False
) -> ModelRoles:
    if role not in ROLES:
        raise Problem(404, "not_found", "Vai trò không có trong danh mục của agent.")
    if not _owns_gateway(principal):
        raise Problem(
            409,
            "invalid_state",
            "Cổng mô hình phục vụ cả cài đặt; chỉ tổ chức LLM_GATEWAY_ORG_ID được gán vai trò.",
        )
    async with transaction(ROLE, principal) as session:
        desired, routing, providers = await _state(session, principal)
        before = dict(desired)
        if assignment is None:
            desired.pop(role, None)
        else:
            provider = await session.scalar(
                select(governance.ModelProvider).where(
                    governance.ModelProvider.id == uuid.UUID(assignment["provider_id"]),
                    governance.ModelProvider.org_id == principal.org_id,
                )
            )
            if provider is None:
                raise Problem(404, "not_found", "Model provider not found.")
            reason = refusal(provider, role, routing)
            if reason:
                raise Problem(422, "business_rule_violated", reason)
            if provider.kind == "frontier" and not accepted:
                raise Problem(
                    422,
                    "business_rule_violated",
                    "Gán model bên ngoài cho vai trò này gửi mọi ngữ cảnh của nó, kể cả dữ liệu "
                    "nội bộ, ra khỏi hệ thống: cần xác nhận accept_data_exposure.",
                )
            providers[provider.id] = provider
            desired[role] = assignment
        if desired != before:
            await settings.write_setting(session, principal, SETTING_KEY, desired)
        # LiteLLM changes before the commit: refused or unreachable, nothing is saved.
        try:
            await reconcile(principal.org_id, desired, providers, routing)
        except GatewayUnavailable as exc:
            raise Problem(503, "model_unavailable", str(exc)) from exc
    return await list_model_roles(principal)


@router.put(
    "/v1/admin/model-roles/{role}",
    response_model=ModelRoles,
    **endpoint("PUT", "/v1/admin/model-roles/{role}", operation_id="assignModelRole"),
)
async def assign_model_role(
    role: Annotated[str, Path(max_length=60)], body: ModelRoleAssign, principal: CurrentPrincipal
) -> ModelRoles:
    return await _apply(
        principal,
        role,
        {
            "provider_id": str(body.provider_id),
            "model_name": body.model_name.strip(),
            "assigned_by": str(principal.user_id),
            "assigned_at": datetime.datetime.now(datetime.UTC).isoformat(),
        },
        accepted=body.accept_data_exposure,
    )


@router.delete(
    "/v1/admin/model-roles/{role}",
    response_model=ModelRoles,
    **endpoint("DELETE", "/v1/admin/model-roles/{role}", operation_id="revertModelRole"),
)
async def revert_model_role(
    role: Annotated[str, Path(max_length=60)], principal: CurrentPrincipal
) -> ModelRoles:
    return await _apply(principal, role, None)

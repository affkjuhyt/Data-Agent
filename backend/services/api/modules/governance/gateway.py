"""Which model serves each agent role, applied through LiteLLM's own model management (D117).

The worker calls LiteLLM roles (planner, responder, …) and never names a provider. A role is pointed
at a registered provider by adding a deployment of that role name with `order` 1 (`POST /model/new`,
kept in LiteLLM's database with STORE_MODEL_IN_DB): LiteLLM's router then serves only the lowest
order, so config.yaml's local deployment, which has none, stands aside until the added one is
deleted (`POST /model/delete`). The desired state is the organisation's `model_roles` AI setting;
`reconcile` brings LiteLLM to it under a per-organisation advisory lock, never pushes an assignment
the rules refuse (BR-180, the endpoint's locality checked again), and deletes every other role
deployment it finds. It runs in the transaction of each change, so a change LiteLLM did not take is
not saved, and every MODEL_ROLES_RECONCILE_S in the api (`reconcile_periodically`).

One LiteLLM serves the whole installation, so only LLM_GATEWAY_ORG_ID assigns, and only while the
installation has one organisation: a role is not scoped to the organisation asking.
"""

from __future__ import annotations

import asyncio
import contextlib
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
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db import scoped_session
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
PREFIX = "dataagent-"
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
NOT_OWNER = "Cổng mô hình phục vụ cả cài đặt; chỉ tổ chức LLM_GATEWAY_ORG_ID được gán vai trò."
SHARED = (
    "Cài đặt này phục vụ nhiều tổ chức qua một cổng LiteLLM, mà vai trò chưa tách theo tổ chức: "
    "model của vai trò chỉ đổi được khi cài đặt có một tổ chức."
)


class GatewayUnavailable(Exception):
    """LiteLLM could not be read or changed; the message is for the admin."""


async def _litellm(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    base = os.environ.get("LITELLM_BASE_URL", "").rstrip("/")
    # The master key: only LiteLLM and the api hold it; the workers' key may not manage models.
    key = os.environ.get("LITELLM_ADMIN_KEY", "")
    if not base or not key:
        raise GatewayUnavailable("api chưa được cấu hình LITELLM_BASE_URL và LITELLM_ADMIN_KEY.")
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


def deployment_id(org_id: uuid.UUID, role: str, revision: str) -> str:
    # The revision is in the id so a re-pointed role is a deployment the worker has never seen,
    # which it counts as external until it reads the profiles again, never as a stale local one.
    return f"{PREFIX}{org_id}-{role}-{revision}"


def gateway_org() -> uuid.UUID | None:
    try:
        return uuid.UUID(os.environ.get("LLM_GATEWAY_ORG_ID", "").strip())
    except ValueError:
        return None


def _owns_gateway(org_id: uuid.UUID) -> bool:
    return gateway_org() == org_id


async def _organisations(session: AsyncSession) -> int:
    return int(await session.scalar(text("SELECT org.organization_count()")) or 0)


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
    model's profile as model_info, which the worker reads (worker_agent/model_profile.py). Raises
    ValueError for a value LiteLLM would read as one of its own secrets."""
    base = provider.endpoint.rstrip("/").removesuffix("/chat/completions")
    base = base.removesuffix(_VERSION_PATH.get(provider.api_style, "\0"))
    problem = (
        vendors.endpoint_url_problem(provider.endpoint, provider.kind)
        or vendors.model_name_problem(model_name)
        or (vendors.api_key_problem(key) if key else None)
    )
    if problem:
        raise ValueError(problem)
    known = _MODELS.get(model_name)
    # A model the catalogue does not know gets the schema in its prompt, which any model follows.
    profile = (
        known.model_dump(exclude={"id"}, exclude_none=True)
        if known
        else {"structured_output": "prompt"}
    )
    info: dict[str, Any] = {
        "id": deployment_id(org_id, role, _revision(provider, model_name)),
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


def refusal(
    provider: governance.ModelProvider | None,
    role: str,
    routing: Any,
    model_name: str | None = None,
    *,
    resolve: bool = True,
) -> str | None:
    """Why `provider` may not serve `role` now, in words for the admin; None when it may. With
    `resolve` the endpoint's name is looked up: an on-prem kind is a claim the addresses must bear
    out, or the operator's LLM_ONPREM_HOSTS must vouch for."""
    entry = ROLES.get(role)
    if entry is None:
        return "Vai trò không có trong danh mục của agent."
    if entry.get("fixed_reason"):
        return str(entry["fixed_reason"])
    if provider is None or not provider.enabled or provider.status != "active":
        return "Provider phải đang bật và hoạt động."
    if provider.api_style not in _LITELLM_PREFIX:
        return f"Kiểu API {provider.api_style} chưa phục vụ được qua LiteLLM."
    problem = (vendors.model_name_problem(model_name) if model_name is not None else None) or (
        vendors.endpoint_problem(provider.endpoint, provider.kind)
        if resolve
        else vendors.endpoint_url_problem(provider.endpoint, provider.kind)
    )
    if problem:
        return problem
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
    session: AsyncSession, org_id: uuid.UUID, *, lock: bool = True
) -> tuple[dict[str, Any], Any, dict[uuid.UUID, governance.ModelProvider]]:
    """The desired roles, frontier_routing and the providers the roles name. With `lock`, read
    under the organisation's advisory lock, held with the transaction across the LiteLLM calls:
    two reconciles of one organisation never interleave their deletes and adds."""
    if lock:
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"{SETTING_KEY}:{org_id}"},
        )
    row = await settings.setting(session, org_id, SETTING_KEY, lock=lock)
    desired = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
    routing_row = await settings.setting(session, org_id, "frontier_routing")
    ids = {uuid.UUID(a["provider_id"]) for a in desired.values()}
    providers = (
        {
            p.id: p
            for p in await session.scalars(
                select(governance.ModelProvider).where(
                    governance.ModelProvider.org_id == org_id,
                    governance.ModelProvider.id.in_(ids),
                )
            )
        }
        if ids
        else {}
    )
    return desired, routing_row.value if routing_row else None, providers


async def _deployments() -> list[dict[str, Any]]:
    data = (await _litellm("GET", "/model/info")).get("data")
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def _id(row: dict[str, Any]) -> str:
    return str((row.get("model_info") or {}).get("id") or "")


def _role_deployment(row: dict[str, Any]) -> bool:
    """A deployment someone added at runtime: ours (dataagent-…) or any database model of a role.
    config.yaml's are neither and are never deleted."""
    info = row.get("model_info") or {}
    return _id(row).startswith(PREFIX) or (
        info.get("db_model") is True and row.get("model_name") in ROLES
    )


async def _converge(
    org_id: uuid.UUID | None, wanted: dict[str, tuple[str, governance.ModelProvider, str]]
) -> None:
    rows = await _deployments()
    present: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not _role_deployment(row):
            continue
        row_id, want = _id(row), wanted.get(_id(row))
        if want is not None and (row.get("model_info") or {}).get("dataagent_revision") == (
            _revision(want[1], want[2])
        ):
            present[row_id] = row
            continue
        await _litellm("POST", "/model/delete", {"id": row_id})
    for row_id, (role, provider, model_name) in wanted.items():
        if row_id in present or org_id is None:
            continue
        try:
            key = await asyncio.to_thread(
                vendors.secret_value, provider.secret_ref, endpoint=provider.endpoint
            )
            body = deployment(org_id, role, provider, model_name, key)
        except vendors.ProviderUnavailable as exc:
            raise GatewayUnavailable(str(exc)) from exc
        except ValueError as exc:
            logger.warning("model role %s not applied: %s", role, exc)
            continue
        await _litellm("POST", "/model/new", body)


async def reconcile(session: AsyncSession, org_id: uuid.UUID) -> None:
    """Bring LiteLLM to the organisation's desired state, in `session`'s transaction. Every role
    deployment it did not ask for is deleted; nothing is added for an organisation that does not
    own the gateway, or while the installation has more than one."""
    if not _owns_gateway(org_id):
        return
    desired, routing, providers = await _state(session, org_id)
    wanted: dict[str, tuple[str, governance.ModelProvider, str]] = {}
    if await _organisations(session) <= 1:
        for role, a in desired.items():
            provider = providers.get(uuid.UUID(a["provider_id"]))
            reason = await asyncio.to_thread(refusal, provider, role, routing, a["model_name"])
            if reason is None and provider is not None:
                wanted[deployment_id(org_id, role, _revision(provider, a["model_name"]))] = (
                    role,
                    provider,
                    a["model_name"],
                )
            else:
                logger.warning("model role %s withheld from LiteLLM: %s", role, reason)
    await _converge(org_id, wanted)


async def apply_change(
    session: AsyncSession, principal: Principal, provider_id: uuid.UUID | None = None
) -> None:
    """In the transaction of a change to a provider or to frontier_routing: take out of the
    desired state every role it made ineligible, then bring LiteLLM to the result before the
    commit. LiteLLM unreachable is a 503 and the change is rolled back, so a withdrawal never
    stands recorded while LiteLLM still serves the role. A role taken out does not come back
    when the provider does: the admin assigns it again and accepts the exposure again."""
    desired, routing, providers = await _state(session, principal.org_id)
    # Without a lookup: a resolver hiccup must not undo an assignment; reconcile withholds it.
    kept = {
        role: a
        for role, a in desired.items()
        if refusal(providers.get(uuid.UUID(a["provider_id"])), role, routing, resolve=False) is None
    }
    if kept != desired:
        await settings.write_setting(session, principal, SETTING_KEY, kept)
    uses = provider_id is not None and any(
        a["provider_id"] == str(provider_id) for a in kept.values()
    )
    if (kept != desired or uses) and _owns_gateway(principal.org_id):
        try:
            await reconcile(session, principal.org_id)
        except GatewayUnavailable as exc:
            raise Problem(
                503, "model_unavailable", f"{exc} Thay đổi chưa được lưu: thử lại khi cổng chạy."
            ) from exc


async def reconcile_installation() -> None:
    """One pass of the periodic reconcile: the gateway organisation's roles, or, with none named,
    every role deployment withdrawn."""
    owner = gateway_org()
    if owner is None:
        await _converge(None, {})
        return
    async with scoped_session(ROLE, owner) as session:
        await reconcile(session, owner)


async def reconcile_periodically(interval_s: float) -> None:
    """What a change could not undo (LiteLLM down, DNS that changed, a deployment someone added
    with the master key) is mended here."""
    while True:
        try:
            await reconcile_installation()
        except Exception:
            logger.exception("model roles: periodic reconcile failed")
        await asyncio.sleep(interval_s)


def start_reconciler() -> asyncio.Task[None] | None:
    if not (os.environ.get("LITELLM_BASE_URL") and os.environ.get("LITELLM_ADMIN_KEY")):
        return None
    interval = float(os.environ.get("MODEL_ROLES_RECONCILE_S", "300"))
    return asyncio.create_task(reconcile_periodically(interval))


async def stop_reconciler(task: asyncio.Task[None] | None) -> None:
    if task is None:
        return
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


def _serving(row: dict[str, Any]) -> ModelServing:
    params, info = row.get("litellm_params") or {}, row.get("model_info") or {}
    host = urllib.parse.urlsplit(str(params.get("api_base") or "")).hostname
    window = info.get("max_input_tokens")
    return ModelServing(
        source="assigned" if _id(row).startswith(PREFIX) else "local",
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


def _external(row: dict[str, Any]) -> bool:
    return (row.get("model_info") or {}).get("dataagent_frontier") is True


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
    owner = _owns_gateway(principal.org_id)
    async with transaction(ROLE, principal) as session:
        desired, _, providers = await _state(session, principal.org_id, lock=False)
        shared = await _organisations(session) > 1
    error = None
    try:
        rows = await _deployments()
    except GatewayUnavailable as exc:
        rows, error = [], str(exc)
    # Another organisation's deployments are never shown, and an organisation that does not own
    # the gateway learns only where each role runs, not on which host or model. Where it runs is
    # read from every deployment: another organisation's still answers this one's questions.
    shown = [
        r
        for r in rows
        if (r.get("model_info") or {}).get("dataagent_org_id") in (None, str(principal.org_id))
    ]
    views = []
    for role, entry in ROLES.items():
        served = min((r for r in rows if r.get("model_name") == role), key=_order, default=None)
        mine = sorted((r for r in shown if r.get("model_name") == role), key=_order)
        local = next((r for r in mine if not _id(r).startswith(PREFIX)), None)
        ours = next((r for r in mine if _id(r).startswith(PREFIX)), None)
        a = desired.get(role) if owner else None
        provider = providers.get(uuid.UUID(a["provider_id"])) if a else None
        expected = _revision(provider, a["model_name"]) if a and provider else None
        drift = (
            owner
            and error is None
            and (ours or {}).get("model_info", {}).get("dataagent_revision") != expected
        )
        views.append(
            ModelRoleView(
                role=role,
                label=entry["label"],
                description=entry["description"],
                task=entry["task"],
                local_only=entry["task"] in settings.LOCAL_ONLY_TASKS,
                fixed_reason=entry.get("fixed_reason"),
                served_externally=_external(served) if served else None,
                serving=_serving(mine[0]) if mine and owner else None,
                local=_serving(local) if local and owner else None,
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
    blocked = None if owner and not shared else (SHARED if owner else NOT_OWNER)
    return ModelRoles(
        gateway="no_data" if error else "ok",
        gateway_error=error,
        can_assign=blocked is None,
        assign_blocked_reason=blocked,
        roles=views,
    )


async def _apply(
    principal: Principal, role: str, assignment: dict[str, Any] | None, *, accepted: bool = False
) -> ModelRoles:
    if role not in ROLES:
        raise Problem(404, "not_found", "Vai trò không có trong danh mục của agent.")
    if not _owns_gateway(principal.org_id):
        raise Problem(409, "invalid_state", NOT_OWNER)
    async with transaction(ROLE, principal) as session:
        desired, routing, _ = await _state(session, principal.org_id)
        before = dict(desired)
        if assignment is None:
            desired.pop(role, None)
        else:
            if await _organisations(session) > 1:
                raise Problem(409, "invalid_state", SHARED)
            provider = await session.scalar(
                select(governance.ModelProvider).where(
                    governance.ModelProvider.id == uuid.UUID(assignment["provider_id"]),
                    governance.ModelProvider.org_id == principal.org_id,
                )
            )
            if provider is None:
                raise Problem(404, "not_found", "Model provider not found.")
            reason = await asyncio.to_thread(
                refusal, provider, role, routing, assignment["model_name"]
            )
            if reason:
                raise Problem(422, "business_rule_violated", reason)
            if provider.kind == "frontier":
                if not accepted:
                    raise Problem(
                        422,
                        "business_rule_violated",
                        "Gán model bên ngoài cho vai trò này gửi mọi ngữ cảnh của nó, kể cả dữ "
                        "liệu nội bộ, ra khỏi hệ thống: cần xác nhận accept_data_exposure.",
                    )
                # In the value, so the setting's audit event says who accepted what, and when.
                assignment["data_exposure_accepted"] = {
                    "by": assignment["assigned_by"],
                    "at": assignment["assigned_at"],
                    "role": role,
                    "task": ROLES[role]["task"],
                    "provider_id": str(provider.id),
                    "provider_kind": provider.kind,
                    "data_region": provider.data_region,
                }
            desired[role] = assignment
        if desired != before:
            await settings.write_setting(session, principal, SETTING_KEY, desired)
        # LiteLLM changes before the commit: refused or unreachable, nothing is saved.
        try:
            await reconcile(session, principal.org_id)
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

"""A2 group Chính sách và Quản trị (mô hình, nhà cung cấp, cài đặt AI): the governance schema's routes."""

from __future__ import annotations

import asyncio
import datetime
import decimal
import hashlib
import re
import uuid
from collections.abc import Iterable
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db import uuid7
from libs.dataagent_db.models import governance
from services.api.catalogue import endpoint
from services.api.kernel.approval import two_people
from services.api.kernel.auth import CurrentPrincipal, Principal
from services.api.kernel.db import transaction
from services.api.kernel.pagination import (
    Order,
    Page,
    PageRequest,
    keyset,
    next_page,
    order_by,
    page_request,
)
from services.api.kernel.problems import FieldError, Problem
from services.api.modules.audit import record_self_approval
from services.api.modules.governance import gateway, vendors
from services.api.modules.governance.schemas import (
    ModelProviderApprove,
    ModelProviderCreate,
    ModelProviderKey,
    ModelProviderModels,
    ModelProviderPage,
    ModelProviderPatch,
    ModelProviderTest,
    ModelProviderTestResult,
    ModelProviderView,
    ModelRouteDecisionPage,
    ModelRouteDecisionView,
)

router = APIRouter()
ROLE = "svc_governance"


def _view(row: governance.ModelProvider, **update: object) -> ModelProviderView:
    return ModelProviderView.model_validate(row).model_copy(
        update={"has_api_key": row.secret_ref is not None, **update}
    )


async def _owned(
    session: AsyncSession, principal: Principal, provider_id: uuid.UUID, *, lock: bool = True
) -> governance.ModelProvider:
    query = select(governance.ModelProvider).where(
        governance.ModelProvider.id == provider_id,
        governance.ModelProvider.org_id == principal.org_id,
    )
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise Problem(404, "not_found", "Model provider not found.")
    return row


def _month_start() -> datetime.datetime:
    now = datetime.datetime.now(datetime.UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _provider_cost(
    provider: governance.ModelProvider, usage: Iterable[governance.ModelUsage]
) -> decimal.Decimal:
    """Price usage without exposing provider secrets or making the client derive totals.

    `price` is VND per million tokens (tab 3b model_provider.price, as the budget trigger reads
    it in routines/governance.sql)."""
    total = decimal.Decimal("0")
    price = provider.price if isinstance(provider.price, dict) else {}
    for row in usage:
        rates = price.get(row.model_name, {})
        if not isinstance(rates, dict):
            continue
        total += decimal.Decimal(str(row.input_tokens or 0)) * decimal.Decimal(
            str(rates.get("input", 0))
        )
        total += decimal.Decimal(str(row.output_tokens or 0)) * decimal.Decimal(
            str(rates.get("output", 0))
        )
    return total / decimal.Decimal(1_000_000)


@router.get(
    "/v1/admin/model-providers",
    response_model=ModelProviderPage,
    **endpoint("GET", "/v1/admin/model-providers", operation_id="listModelProviders"),
)
async def list_model_providers(
    principal: CurrentPrincipal,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(
            order_by(
                "code",
                "display_name",
                "kind",
                "status",
                "created_at",
                "updated_at",
                default="code asc",
            )
        ),
    ],
    kind: Annotated[str | None, Query(max_length=30)] = None,
    enabled: bool | None = None,
) -> ModelProviderPage:
    provider = governance.ModelProvider
    query = select(provider).where(provider.org_id == principal.org_id)
    if kind:
        query = query.where(provider.kind == kind)
    if enabled is not None:
        query = query.where(provider.enabled.is_(enabled))
    query = keyset(
        query,
        columns={
            "code": provider.code,
            "display_name": provider.display_name,
            "kind": provider.kind,
            "status": provider.status,
            "created_at": provider.created_at,
            "updated_at": provider.updated_at,
        },
        tiebreak=provider.id,
        order=order,
        page=page,
    )

    async with transaction(ROLE, principal) as session:
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
        usage_by_provider: dict[uuid.UUID, list[governance.ModelUsage]] = {
            row.id: [] for row in rows
        }
        if rows:
            usage_rows = await session.scalars(
                select(governance.ModelUsage).where(
                    governance.ModelUsage.org_id == principal.org_id,
                    governance.ModelUsage.provider_id.in_(usage_by_provider),
                    governance.ModelUsage.called_at >= _month_start(),
                )
            )
            for usage in usage_rows:
                if usage.provider_id in usage_by_provider:
                    usage_by_provider[usage.provider_id].append(usage)

    return Page[ModelProviderView](
        items=[
            _view(row, monthly_cost_vnd=_provider_cost(row, usage_by_provider[row.id]))
            for row in rows
        ],
        next_page_token=token,
    )


@router.post(
    "/v1/admin/model-providers",
    response_model=ModelProviderView,
    status_code=201,
    **endpoint("POST", "/v1/admin/model-providers", operation_id="createModelProvider"),
)
async def create_model_provider(
    body: ModelProviderCreate, principal: CurrentPrincipal
) -> ModelProviderView:
    if body.kind == "frontier" and (
        (body.secret_ref is None and body.api_key is None) or body.data_region is None
    ):
        raise Problem(
            422,
            "validation_failed",
            "A frontier provider needs an https endpoint, an api_key (or secret_ref) and data_region.",
        )
    if body.secret_ref is not None:
        vendors.tenant_secret_ref(body.secret_ref, principal.org_id)
    await _check_endpoint(body.endpoint, body.kind)
    provider_id = uuid7()
    secret_ref = body.secret_ref
    if body.api_key is not None:
        secret_ref = await _store_key(
            principal, provider_id, body.api_key.get_secret_value(), str(body.endpoint)
        )
    try:
        async with transaction(ROLE, principal) as session:
            if body.api_key is None:
                await _refuse_borrowed_key(session, provider_id, secret_ref, body.endpoint)
            row = governance.ModelProvider(
                id=provider_id,
                org_id=principal.org_id,
                code=body.code,
                display_name=body.display_name,
                kind=body.kind,
                api_style=body.api_style,
                endpoint=body.endpoint,
                secret_ref=secret_ref,
                data_region=body.data_region,
                zero_retention=body.zero_retention,
                contract_ref=body.contract_ref,
                max_classification="public" if body.kind == "frontier" else "restricted",
                enabled=False,
                price=body.price,
                monthly_budget_vnd=body.monthly_budget_vnd,
                created_by=principal.user_id,
                updated_by=principal.user_id,
            )
            session.add(row)
            await session.flush()
            await session.refresh(row)
    except BaseException:
        if body.api_key is not None:
            await asyncio.to_thread(vendors.forget_key, principal.org_id, provider_id, secret_ref)
        raise
    return _view(row)


async def _check_endpoint(url: str, kind: str) -> None:
    """The kind is a claim the endpoint's addresses must bear out (vendors.endpoint_address)."""
    problem = await asyncio.to_thread(vendors.endpoint_problem, url, kind)
    if problem:
        raise Problem(
            422,
            "validation_failed",
            problem,
            errors=[FieldError(field="endpoint", code="invalid", message=problem)],
        )


_STORED_KEY = re.compile(r"secret/tenants/[^/]+/providers/([0-9a-f-]{36})/")


async def _refuse_borrowed_key(
    session: AsyncSession, provider_id: uuid.UUID, secret_ref: str | None, endpoint: str
) -> None:
    """A key named by path is bound to its host: never one the api stored for another provider,
    nor one another provider sends to a different host."""
    if secret_ref is None:
        return
    stored_for = _STORED_KEY.match(secret_ref)
    if stored_for and stored_for.group(1) != str(provider_id):
        raise Problem(
            422,
            "validation_failed",
            "Khoá này được dán cho provider khác: dán khoá cho provider này.",
            errors=[FieldError(field="secret_ref", code="invalid", message="other provider")],
        )
    others = await session.scalars(
        select(governance.ModelProvider.endpoint).where(
            governance.ModelProvider.secret_ref == secret_ref,
            governance.ModelProvider.id != provider_id,
        )
    )
    if any(vendors.endpoint_origin(e) != vendors.endpoint_origin(endpoint) for e in others):
        raise Problem(
            422,
            "validation_failed",
            "Khoá này đang được một provider khác gửi tới máy khác.",
            errors=[FieldError(field="secret_ref", code="invalid", message="other host")],
        )


async def _store_key(
    principal: Principal, provider_id: uuid.UUID, api_key: str, endpoint: str
) -> str:
    try:
        return await asyncio.to_thread(
            vendors.store_key, principal.org_id, provider_id, uuid7(), api_key.strip(), endpoint
        )
    except vendors.ProviderUnavailable as exc:
        raise Problem(503, "model_unavailable", str(exc)) from exc


@router.patch(
    "/v1/admin/model-providers/{id}",
    response_model=ModelProviderView,
    **endpoint("PATCH", "/v1/admin/model-providers/{id}", operation_id="patchModelProvider"),
)
async def patch_model_provider(
    body: ModelProviderPatch,
    provider_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
) -> ModelProviderView:
    if body.secret_ref is not None:
        vendors.tenant_secret_ref(body.secret_ref, principal.org_id)
    async with transaction(ROLE, principal) as session:
        row = await _owned(session, principal, provider_id)

        # Resending the same value is not a change: like the reapproval trigger, only a value
        # that differs switches the provider off and clears its approval.
        changed_contract = any(
            field in body.model_fields_set and getattr(body, field) != getattr(row, field)
            for field in ("endpoint", "secret_ref", "data_region", "zero_retention")
        )
        # A key is bound to the host it was pasted for: one moved elsewhere goes with no key,
        # so a test or a model list never hands it to a host nobody chose it for. Judged on the
        # values the row ends with, so resending the current secret_ref does not keep it.
        detached = None
        new_endpoint = str(body.endpoint) if "endpoint" in body.model_fields_set else row.endpoint
        new_ref = body.secret_ref if "secret_ref" in body.model_fields_set else row.secret_ref
        moved = vendors.endpoint_origin(new_endpoint) != vendors.endpoint_origin(row.endpoint)
        if moved and new_ref is not None and new_ref == row.secret_ref:
            if row.kind == "frontier":
                raise Problem(
                    422,
                    "validation_failed",
                    "Khoá API gắn với máy nó được dán cho: đổi provider frontier sang máy khác thì "
                    "tạo provider mới với khoá mới.",
                    errors=[FieldError(field="endpoint", code="invalid", message="other host")],
                )
            detached, row.secret_ref = row.secret_ref, None
            body.secret_ref = None
        elif new_ref != row.secret_ref:
            await _refuse_borrowed_key(session, row.id, new_ref, new_endpoint)
        for field in (
            "display_name",
            "endpoint",
            "secret_ref",
            "data_region",
            "zero_retention",
            "contract_ref",
            "price",
            "monthly_budget_vnd",
            "status",
        ):
            if field in body.model_fields_set:
                setattr(row, field, getattr(body, field))

        if "endpoint" in body.model_fields_set or body.enabled is True:
            await _check_endpoint(row.endpoint, row.kind)
        if row.kind == "frontier" and (row.secret_ref is None or row.data_region is None):
            raise Problem(
                422,
                "validation_failed",
                "A frontier provider needs secret_ref and data_region.",
            )
        if row.status == "retired" and body.enabled is True:
            raise Problem(422, "business_rule_violated", "A retired provider cannot be enabled.")
        if (
            body.enabled is True
            and row.kind == "frontier"
            and (row.approved_by is None or row.approved_at is None or not row.zero_retention)
        ):
            raise Problem(
                422,
                "business_rule_violated",
                "A frontier provider needs compliance approval and zero retention before enabling.",
            )
        enabling_own_approval = body.enabled is True and two_people(
            principal,
            row.approved_by,
            message="The person who approved a frontier provider cannot enable it.",
            code="policy_denied",
        )

        if changed_contract:
            row.enabled = False
            row.approved_by = None
            row.approved_at = None
        elif body.enabled is not None:
            row.enabled = body.enabled
            if body.enabled:
                row.enabled_by = principal.user_id
        row.updated_by = principal.user_id
        row.updated_at = datetime.datetime.now(datetime.UTC)
        await session.flush()
        if enabling_own_approval and not changed_contract:
            await record_self_approval(
                principal,
                step="model_provider.enable",
                object_kind="model_provider",
                object_id=row.id,
            )
        await session.refresh(row)
        await gateway.apply_change(session, principal, row.id)
    await asyncio.to_thread(vendors.forget_key, principal.org_id, provider_id, detached)
    return _view(row)


@router.post(
    "/v1/admin/model-providers/{id}:approve",
    response_model=ModelProviderView,
    **endpoint(
        "POST",
        "/v1/admin/model-providers/{id}:approve",
        operation_id="approveModelProvider",
    ),
)
async def approve_model_provider(
    body: ModelProviderApprove,
    provider_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
) -> ModelProviderView:
    if "compliance" not in principal.capabilities:
        raise Problem(403, "policy_denied", "Only compliance can approve a model provider.")
    async with transaction(ROLE, principal) as session:
        row = await _owned(session, principal, provider_id)
        if row.kind != "frontier":
            raise Problem(422, "business_rule_violated", "Only frontier providers need approval.")
        if row.status == "retired":
            raise Problem(409, "invalid_state", "A retired provider cannot be approved.")
        approving_own_enable = row.enabled and two_people(
            principal,
            row.enabled_by,
            message="The person who enabled a frontier provider cannot approve it.",
            code="policy_denied",
        )
        if (
            not row.endpoint.startswith("https://")
            or row.secret_ref is None
            or row.data_region is None
            or not row.zero_retention
        ):
            raise Problem(
                422,
                "business_rule_violated",
                "A frontier provider needs a safe external contract before approval.",
            )
        row.approved_by = principal.user_id
        row.approved_at = datetime.datetime.now(datetime.UTC)
        row.updated_by = principal.user_id
        row.updated_at = datetime.datetime.now(datetime.UTC)
        await session.flush()
        if approving_own_enable:
            await record_self_approval(
                principal,
                step="model_provider.approve",
                object_kind="model_provider",
                object_id=row.id,
            )
        await session.refresh(row)
    return _view(row)


@router.post(
    "/v1/admin/model-providers/{id}:test",
    response_model=ModelProviderTestResult,
    **endpoint(
        "POST",
        "/v1/admin/model-providers/{id}:test",
        operation_id="testModelProvider",
    ),
)
async def test_model_provider(
    body: ModelProviderTest,
    provider_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
) -> ModelProviderTestResult:
    async with transaction(ROLE, principal) as session:
        provider = await _owned(session, principal, provider_id, lock=False)
        prompt_hash = hashlib.sha256(vendors.TEST_PROMPT.encode()).hexdigest()
        row = governance.ModelRouteDecision(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=None,
            task="provider_test",
            caller_kind="eval",
            caller_id=None,
            data_product_id=None,
            product_scope="not_applicable",
            context_labels=["public"],
            max_classification="public",
            contains_internal_data=False,
            pii_redactions=0,
            candidate_provider_id=provider.id if provider.kind == "frontier" else None,
            decision="frontier_allowed" if provider.kind == "frontier" else "on_prem_default",
            reasons=["allowed_public_only"] if provider.kind == "frontier" else [],
            chosen_provider_id=provider.id,
            model_name=body.model_name,
            prompt_sha256=prompt_hash,
        )
        session.add(row)
        await session.flush()
        await session.refresh(row)
        decision_id = row.id

    try:
        latency_ms, input_tokens, output_tokens = await asyncio.to_thread(
            vendors.probe, provider, body.model_name
        )
    except vendors.ProviderUnavailable as exc:
        async with transaction(ROLE, principal) as session:
            failed = await session.scalar(
                select(governance.ModelRouteDecision).where(
                    governance.ModelRouteDecision.id == decision_id,
                    governance.ModelRouteDecision.org_id == principal.org_id,
                )
            )
            if failed is not None:
                failed.outcome = "error"
                await session.flush()
        raise Problem(503, "model_unavailable", str(exc)) from exc

    async with transaction(ROLE, principal) as session:
        decided = await session.scalar(
            select(governance.ModelRouteDecision).where(
                governance.ModelRouteDecision.id == decision_id,
                governance.ModelRouteDecision.org_id == principal.org_id,
            )
        )
        if decided is not None:
            decided.input_tokens = input_tokens
            decided.output_tokens = output_tokens
            decided.outcome = "ok"
            await session.flush()
    return ModelProviderTestResult(
        provider_id=provider.id,
        model_name=body.model_name,
        outcome="ok",
        latency_ms=latency_ms,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


@router.put(
    "/v1/admin/model-providers/{id}/api-key",
    response_model=ModelProviderView,
    **endpoint("PUT", "/v1/admin/model-providers/{id}/api-key", operation_id="putModelProviderKey"),
)
async def put_model_provider_key(
    body: ModelProviderKey,
    provider_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
) -> ModelProviderView:
    """Store a pasted key and point the provider at it. A new path changes secret_ref, so a
    frontier provider is switched off until approved again (model_provider_reapproval)."""
    async with transaction(ROLE, principal) as session:
        endpoint = (await _owned(session, principal, provider_id)).endpoint
    ref = await _store_key(principal, provider_id, body.api_key.get_secret_value(), endpoint)
    try:
        async with transaction(ROLE, principal) as session:
            row = await _owned(session, principal, provider_id)
            replaced = row.secret_ref
            row.secret_ref = ref
            row.updated_by = principal.user_id
            row.updated_at = datetime.datetime.now(datetime.UTC)
            await session.flush()
            await session.refresh(row)
            # A local provider keeps its roles: LiteLLM gets them again with the new key.
            await gateway.apply_change(session, principal, row.id)
    except BaseException:
        await asyncio.to_thread(vendors.forget_key, principal.org_id, provider_id, ref)
        raise
    await asyncio.to_thread(vendors.forget_key, principal.org_id, provider_id, replaced)
    return _view(row)


@router.get(
    "/v1/admin/model-providers/{id}/models",
    response_model=ModelProviderModels,
    **endpoint(
        "GET", "/v1/admin/model-providers/{id}/models", operation_id="listModelProviderModels"
    ),
)
async def list_model_provider_models(
    provider_id: Annotated[uuid.UUID, Path(alias="id")], principal: CurrentPrincipal
) -> ModelProviderModels:
    """The provider's own model list. No prompt is sent, so it checks a key before approval."""
    async with transaction(ROLE, principal) as session:
        provider = await _owned(session, principal, provider_id, lock=False)
    try:
        latency_ms, models = await asyncio.to_thread(vendors.list_models, provider)
    except vendors.ProviderUnavailable as exc:
        raise Problem(503, "model_unavailable", str(exc)) from exc
    return ModelProviderModels(provider_id=provider.id, latency_ms=latency_ms, models=models)


@router.get(
    "/v1/admin/model-route-decisions",
    response_model=ModelRouteDecisionPage,
    **endpoint(
        "GET",
        "/v1/admin/model-route-decisions",
        operation_id="listModelRouteDecisions",
    ),
)
async def list_model_route_decisions(
    principal: CurrentPrincipal,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(
            order_by(
                "decided_at",
                "decision",
                "caller_kind",
                "task",
                "model_name",
                "outcome",
                default="decided_at desc",
            )
        ),
    ],
    decision: str | None = Query(default=None, max_length=40),
    reason: str | None = Query(default=None, max_length=80),
    provider_id: uuid.UUID | None = None,
    caller_kind: str | None = Query(default=None, max_length=30),
    caller_id: uuid.UUID | None = None,
    from_: Annotated[datetime.datetime | None, Query(alias="from")] = None,
    to: datetime.datetime | None = None,
) -> ModelRouteDecisionPage:
    row_type = governance.ModelRouteDecision
    query = select(row_type).where(row_type.org_id == principal.org_id)
    if decision:
        query = query.where(row_type.decision == decision)
    if reason:
        query = query.where(literal(reason) == func.any(row_type.reasons))
    if provider_id:
        query = query.where(row_type.chosen_provider_id == provider_id)
    if caller_kind:
        query = query.where(row_type.caller_kind == caller_kind)
    if caller_id:
        query = query.where(row_type.caller_id == caller_id)
    if from_:
        query = query.where(row_type.decided_at >= from_)
    if to:
        query = query.where(row_type.decided_at < to)
    query = keyset(
        query,
        columns={
            "decided_at": row_type.decided_at,
            "decision": row_type.decision,
            "caller_kind": row_type.caller_kind,
            "task": row_type.task,
            "model_name": row_type.model_name,
            "outcome": row_type.outcome,
        },
        tiebreak=row_type.id,
        order=order,
        page=page,
    )

    async with transaction(ROLE, principal) as session:
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
    return ModelRouteDecisionPage(
        items=[ModelRouteDecisionView.model_validate(row) for row in rows],
        next_page_token=token,
    )

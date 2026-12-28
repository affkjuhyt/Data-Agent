"""Forecast models and versions (UC-15-03 to UC-15-06): read, release, retrain, scenarios.

The DB guards the version life cycle and the release gate (model_version_guard: backtest of the
same version with MASE < 1, n_points, overfitting; forecast_model_current_version_check). The
routes add what the DB cannot see: who may decide (BR-158: the metric owner, never the version's
author), the state each action starts from, and the outbox events Inbox, Monitor and ml-forecast act
on. Predictions and accuracy are read point-in-time: as of a moment, only what was cut or recorded
by then (BR-157).
"""

from __future__ import annotations

import datetime
import decimal
import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Query, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs import forecast_release as release
from libs.dataagent_db import uuid7
from libs.dataagent_db.models import context
from libs.dataagent_db.models import forecast as fc
from services.api.catalogue import endpoint
from services.api.kernel.auth import CurrentDataSpace, CurrentPrincipal, Principal
from services.api.kernel.db import transaction
from services.api.kernel.pagination import (
    Order,
    Page,
    PageRequest,
    encode_page_token,
    invalid_page_token,
    keyset,
    next_page,
    order_by,
    page_request,
)
from services.api.kernel.problems import FieldError, Problem
from services.api.modules.audit import record_self_approval
from services.api.modules.context.public import metric_reads
from services.api.modules.forecast import jobs, rules, store
from services.api.modules.forecast.schemas import (
    AccuracyPage,
    AccuracyView,
    BacktestView,
    ForecastAccepted,
    ForecastModelCreate,
    ForecastModelCreated,
    ForecastModelDetail,
    ForecastModelView,
    Frequency,
    ModelVersionView,
    PredictionPage,
    PredictionView,
    RetrainRequest,
    ScenarioAccepted,
    ScenarioCreate,
    VersionNote,
    VersionReject,
)
from services.api.modules.forecast.store import ROLE
from services.api.modules.governance.public import metric_limits

router = APIRouter()

ModelId = Annotated[uuid.UUID, Path(alias="id")]
VersionId = Annotated[uuid.UUID, Path(alias="id")]
_NO_NOTE = VersionNote()
_NO_RETRAIN = RetrainRequest()

Figures = dict[uuid.UUID, tuple[decimal.Decimal | None, decimal.Decimal | None]]


async def _figures(session: AsyncSession, version_ids: list[uuid.UUID]) -> Figures:
    """Per version: backtest MASE and the latest rolling MASE (A3 of GET /v1/forecast-models)."""
    if not version_ids:
        return {}
    backtests: dict[uuid.UUID, decimal.Decimal] = dict(
        (
            await session.execute(
                select(fc.ModelVersion.id, fc.BacktestRun.mase)
                .join(fc.BacktestRun, fc.BacktestRun.id == fc.ModelVersion.backtest_id)
                .where(fc.ModelVersion.id.in_(version_ids))
            )
        )
        .tuples()
        .all()
    )
    rolling: dict[uuid.UUID, decimal.Decimal | None] = dict(
        (
            await session.execute(
                select(fc.AccuracyLog.model_version_id, fc.AccuracyLog.rolling_mase)
                .where(fc.AccuracyLog.model_version_id.in_(version_ids))
                .distinct(fc.AccuracyLog.model_version_id)
                .order_by(fc.AccuracyLog.model_version_id, fc.AccuracyLog.period.desc())
            )
        )
        .tuples()
        .all()
    )
    return {v: (backtests.get(v), rolling.get(v)) for v in version_ids}


async def _withheld(reading: store.Reading, rows: list[fc.ForecastModel], figures: Figures) -> None:
    """MASE of a current version the caller may not read the figures of is left out."""
    for row in rows:
        if row.current_version_id in figures and not await reading.ok(
            await reading.session.get(fc.ModelVersion, row.current_version_id), row.metric_code
        ):
            figures[row.current_version_id] = (None, None)


async def _version_view(
    reading: store.Reading, row: fc.ModelVersion, metric_code: str
) -> ModelVersionView:
    """The version; its card (backtest, limits) and fitted parameters only for a reader of its
    figures."""
    view = ModelVersionView.model_validate(row)
    if not await reading.ok(row, metric_code):
        view.model_card = None
        view.params = None
    return view


def _model_view(row: fc.ForecastModel, figures: Figures) -> ForecastModelView:
    view = ForecastModelView.model_validate(row)
    if row.current_version_id is not None:
        view.backtest_mase, view.rolling_mase = figures.get(row.current_version_id, (None, None))
    view.degraded = row.status == "degraded"
    return view


@router.get(
    "/v1/forecast-models",
    response_model=Page[ForecastModelView],
    **endpoint("GET", "/v1/forecast-models", operation_id="listForecastModels"),
)
async def list_models(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[
        Order,
        Depends(
            order_by("created_at", "updated_at", "metric_code", "status", default="created_at desc")
        ),
    ],
    metric_code: Annotated[str | None, Query(max_length=200)] = None,
    frequency: Frequency | None = None,
    status: Annotated[str | None, Query(pattern="^(active|degraded|retired)$")] = None,
) -> Page[ForecastModelView]:
    m = fc.ForecastModel
    query = select(m).where(m.org_id == principal.org_id, m.data_space_id == data_space)
    if metric_code:
        query = query.where(m.metric_code == metric_code)
    if frequency:
        query = query.where(m.frequency == frequency)
    if status:
        query = query.where(m.status == status)
    query = keyset(
        query,
        columns={
            "created_at": m.created_at,
            "updated_at": m.updated_at,
            "metric_code": m.metric_code,
            "status": m.status,
        },
        tiebreak=m.id,
        order=order,
        page=page,
    )
    async with transaction(ROLE, principal) as session:
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
        figures = await _figures(
            session, [r.current_version_id for r in rows if r.current_version_id]
        )
        await _withheld(store.Reading(session, principal, data_space), rows, figures)
    return Page(items=[_model_view(r, figures) for r in rows], next_page_token=token)


@router.get(
    "/v1/forecast-models/{id}",
    response_model=ForecastModelDetail,
    **endpoint("GET", "/v1/forecast-models/{id}", operation_id="getForecastModel"),
)
async def get_model(
    model_id: ModelId, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> ForecastModelDetail:
    async with transaction(ROLE, principal) as session:
        row = await store.model(session, model_id, principal, data_space)
        figures = await _figures(
            session, [row.current_version_id] if row.current_version_id else []
        )
        reading = store.Reading(session, principal, data_space)
        await _withheld(reading, [row], figures)
        out = ForecastModelDetail(**_model_view(row, figures).model_dump())
        if row.current_version_id is not None:
            current = await session.get(fc.ModelVersion, row.current_version_id)
            out.current_version = (
                await _version_view(reading, current, row.metric_code) if current else None
            )
        pending = await session.scalar(
            select(fc.ModelVersion)
            .where(fc.ModelVersion.model_id == row.id, fc.ModelVersion.status == "pending_approval")
            .order_by(fc.ModelVersion.version.desc())
            .limit(1)
        )
        out.pending_version = (
            await _version_view(reading, pending, row.metric_code) if pending else None
        )
    return out


@router.get(
    "/v1/forecast-model-versions/{id}",
    response_model=ModelVersionView,
    **endpoint("GET", "/v1/forecast-model-versions/{id}", operation_id="getForecastModelVersion"),
)
async def get_version(
    version_id: VersionId, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> ModelVersionView:
    async with transaction(ROLE, principal) as session:
        row, _ = await store.version(session, version_id, principal, data_space, figures=True)
    return ModelVersionView.model_validate(row)


@router.get(
    "/v1/forecast-model-versions/{id}/backtest",
    response_model=BacktestView,
    **endpoint(
        "GET", "/v1/forecast-model-versions/{id}/backtest", operation_id="getForecastBacktest"
    ),
)
async def get_backtest(
    version_id: VersionId, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> BacktestView:
    async with transaction(ROLE, principal) as session:
        row, _ = await store.version(session, version_id, principal, data_space, figures=True)
        run = await release.latest_backtest(session, row)
    if run is None:
        raise Problem(404, "not_found", "The version has no backtest yet.")
    return BacktestView.model_validate(run)


@router.post(
    "/v1/forecast-model-versions/{id}:submit",
    response_model=ModelVersionView,
    **endpoint(
        "POST", "/v1/forecast-model-versions/{id}:submit", operation_id="submitForecastModelVersion"
    ),
)
async def submit_version(
    version_id: VersionId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    body: Annotated[VersionNote, Body()] = _NO_NOTE,
) -> ModelVersionView:
    async with transaction(ROLE, principal) as session:
        row, owner = await store.version(session, version_id, principal, data_space, lock=True)
        try:
            await release.submit(session, row, owner, by=principal.user_id, note=body.note)
        except release.SubmitRefused as exc:
            raise Problem(exc.status, exc.code, str(exc)) from exc
        await session.flush()
        return await _version_view(
            store.Reading(session, principal, data_space), row, owner.metric_code
        )


@router.post(
    "/v1/forecast-model-versions/{id}:approve",
    response_model=ModelVersionView,
    **endpoint(
        "POST",
        "/v1/forecast-model-versions/{id}:approve",
        operation_id="approveForecastModelVersion",
    ),
)
async def approve_version(
    version_id: VersionId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    body: Annotated[VersionNote, Body()] = _NO_NOTE,
) -> ModelVersionView:
    async with transaction(ROLE, principal) as session:
        row, owner = await store.version(session, version_id, principal, data_space, lock=True)
        try:
            self_approved = await release.approve(
                session,
                row,
                owner,
                by=principal.user_id,
                note=body.note,
                allow_self=principal.self_approval,
            )
        except release.ApproveRefused as exc:
            raise Problem(exc.status, exc.code, str(exc)) from exc
        if self_approved:
            await record_self_approval(
                principal,
                step="forecast_model.decide",
                object_kind="model_version",
                object_id=row.id,
            )
        return await _version_view(
            store.Reading(session, principal, data_space), row, owner.metric_code
        )


@router.post(
    "/v1/forecast-model-versions/{id}:reject",
    response_model=ModelVersionView,
    **endpoint(
        "POST", "/v1/forecast-model-versions/{id}:reject", operation_id="rejectForecastModelVersion"
    ),
)
async def reject_version(
    body: VersionReject,
    version_id: VersionId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> ModelVersionView:
    async with transaction(ROLE, principal) as session:
        row, owner = await store.version(session, version_id, principal, data_space, lock=True)
        try:
            self_decided = await release.reject(
                session,
                row,
                owner,
                by=principal.user_id,
                reason=body.reason,
                allow_self=principal.self_approval,
            )
        except release.ApproveRefused as exc:
            raise Problem(exc.status, exc.code, str(exc)) from exc
        if self_decided:
            await record_self_approval(
                principal,
                step="forecast_model.decide",
                object_kind="model_version",
                object_id=row.id,
            )
        return await _version_view(
            store.Reading(session, principal, data_space), row, owner.metric_code
        )


def _in_force(version: context.MetricVersion, at: datetime.datetime) -> bool:
    """The current definition is certified and its validity window covers `at`."""
    return (
        version.status == "certified"
        and version.certified_at is not None
        and version.certified_at <= at
        and (version.valid_from is None or version.valid_from <= at)
        and (version.valid_to is None or version.valid_to > at)
    )


async def _policy_blocks(principal: Principal, data_space: uuid.UUID, metric_id: uuid.UUID) -> bool:
    """A policy that applies to the caller keeps from them what the metric reads: they may not
    define a forecast on it (governance/public.metric_limits)."""
    reads = await metric_reads(principal, data_space, {metric_id})
    if reads[metric_id] is None:
        # Fail closed, but not as a permission denial — the formula itself cannot be checked.
        raise Problem(422, "business_rule_violated", "The metric formula cannot be checked.")
    blocked, _ = await metric_limits(principal, data_space, reads)
    return metric_id in blocked


async def _usable_metric(
    session: AsyncSession, principal: Principal, data_space: uuid.UUID, code: str
) -> tuple[context.Metric, context.MetricVersion]:
    """The metric the caller may forecast: active, current version certified and in force,
    and not blocked by a column or mask policy that applies to the caller."""
    metric = await session.scalar(
        select(context.Metric).where(
            context.Metric.org_id == principal.org_id,
            context.Metric.data_space_id == data_space,
            context.Metric.code == code,
            context.Metric.status == "active",
        )
    )
    if metric is None:
        raise Problem(404, "not_found", "Metric not found.")
    version = None
    if metric.current_version is not None:
        version = await session.scalar(
            select(context.MetricVersion).where(
                context.MetricVersion.metric_id == metric.id,
                context.MetricVersion.version == metric.current_version,
            )
        )
    if (
        version is None
        or not _in_force(version, store.now())
        or await _policy_blocks(principal, data_space, metric.id)
    ):
        raise Problem(403, "policy_denied", "You may not use this metric.")
    return metric, version


def _scope_refused(codes: list[str]) -> Problem:
    named = ", ".join(codes)
    return Problem(
        422,
        "business_rule_violated",
        f"The metric does not allow the cut {named}.",
        errors=[
            FieldError(
                field=f"scope.{code}",
                code="not_allowed",
                message=f"{code} is not a cut of this metric.",
            )
            for code in codes
        ],
    )


async def _check_scope(
    session: AsyncSession,
    data_space: uuid.UUID,
    version: context.MetricVersion,
    scope: dict[str, list[str]],
) -> None:
    """Every scope key is a dimension the metric's current version allows."""
    if not scope:
        return
    found = (
        await session.scalars(
            select(context.SemanticDimension).where(
                context.SemanticDimension.data_space_id == data_space,
                context.SemanticDimension.code.in_(list(scope)),
            )
        )
    ).all()
    by_code = {row.code: row.id for row in found}
    allowed = set(version.allowed_dimensions or [])
    refused = [code for code in scope if by_code.get(code) not in allowed]
    if refused:
        raise _scope_refused(refused)


@router.post(
    "/v1/forecast-models",
    status_code=201,
    response_model=ForecastModelCreated,
    **endpoint("POST", "/v1/forecast-models", operation_id="createForecastModel"),
)
async def create_model(
    body: ForecastModelCreate,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
) -> ForecastModelCreated:
    # svc_qa reads the metric, as wherever a caller uses one; its policies are governance's.
    async with transaction("svc_qa", principal) as reading:
        metric, version = await _usable_metric(reading, principal, data_space, body.metric_code)
        await _check_scope(reading, data_space, version, body.scope)
        owner_id = metric.owner_id
        metric_code = metric.code
    async with transaction(ROLE, principal) as session:
        existing = await session.scalar(
            select(fc.ForecastModel.id).where(
                fc.ForecastModel.org_id == principal.org_id,
                fc.ForecastModel.data_space_id == data_space,
                fc.ForecastModel.metric_code == metric_code,
                fc.ForecastModel.frequency == body.frequency,
                fc.ForecastModel.scope == body.scope,
            )
        )
        if existing is not None:
            raise Problem(409, "conflict", "A forecast model already covers this series.")
        row = fc.ForecastModel(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            metric_code=metric_code,
            scope=body.scope,
            frequency=body.frequency,
            owner_id=owner_id,
            status="active",
            created_by=principal.user_id,
        )
        session.add(row)
        job = jobs.new_job(
            session,
            principal,
            data_space,
            metric_code=metric_code,
            frequency=body.frequency,
            horizon=body.horizon,
            scope=body.scope,
            progress={"purpose": "forecast", "model_id": str(row.id)},
        )
        await session.flush()
        await session.refresh(row)
    response.headers["Location"] = f"/v1/forecast-models/{row.id}"
    return ForecastModelCreated(**_model_view(row, {}).model_dump(), job_id=job.id)


@router.post(
    "/v1/forecast-models/{id}:retrain",
    status_code=202,
    response_model=ForecastAccepted,
    **endpoint("POST", "/v1/forecast-models/{id}:retrain", operation_id="retrainForecastModel"),
)
async def retrain_model(
    model_id: ModelId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
    body: Annotated[RetrainRequest, Body()] = _NO_RETRAIN,
) -> ForecastAccepted:
    async with transaction(ROLE, principal) as session:
        # Locked: two clicks on "Huấn luyện lại" must not both find no run going.
        owner = await store.model(session, model_id, principal, data_space, lock=True)
        if owner.status == "retired":
            raise Problem(409, "invalid_state", "The model is retired.")
        running = await session.scalar(
            select(fc.ForecastJob.id).where(
                fc.ForecastJob.org_id == principal.org_id,
                fc.ForecastJob.data_space_id == data_space,
                fc.ForecastJob.status.not_in(rules.TERMINAL_JOB),
                fc.ForecastJob.progress["purpose"].astext == "retrain",
                fc.ForecastJob.progress["model_id"].astext == str(owner.id),
            )
        )
        if running is not None:
            raise Problem(409, "invalid_state", "A retraining of this model is already running.")
        if body.training_to is not None and body.training_to > store.now().date():
            raise Problem(
                422,
                "validation_failed",
                "training_to cannot be in the future (BR-157).",
                errors=[FieldError(field="training_to", code="future", message="In the future.")],
            )
        horizon = rules.DEFAULT_HORIZON[owner.frequency]
        if owner.current_version_id is not None:
            current = await session.get(fc.ModelVersion, owner.current_version_id)
            run = await release.latest_backtest(session, current) if current else None
            horizon = run.horizon if run else horizon
        progress: dict[str, object] = {"purpose": "retrain", "model_id": str(owner.id)}
        if body.training_to is not None:
            progress["training_to"] = body.training_to.isoformat()
        if body.reason and body.reason.strip():
            progress["reason"] = body.reason.strip()
        row = jobs.new_job(
            session,
            principal,
            data_space,
            metric_code=owner.metric_code,
            frequency=owner.frequency,
            horizon=horizon,
            scope=owner.scope,
            progress=progress,
        )
        await session.flush()
        return jobs.accepted(response, row)


async def _serving_version(
    session: AsyncSession, owner: fc.ForecastModel, version_id: uuid.UUID | None = None
) -> fc.ModelVersion | None:
    """The asked version of this model, else the released one, else the newest one."""
    v = fc.ModelVersion
    if version_id is not None:
        found: fc.ModelVersion | None = await session.scalar(
            select(v).where(v.id == version_id, v.model_id == owner.id)
        )
        if found is None:
            raise Problem(
                422,
                "validation_failed",
                "model_version_id is not a version of this model.",
                errors=[
                    FieldError(
                        field="model_version_id", code="not_found", message="No such version."
                    )
                ],
            )
        return found
    if owner.current_version_id is not None:
        return await session.get(v, owner.current_version_id)
    newest: fc.ModelVersion | None = await session.scalar(
        select(v)
        .where(v.model_id == owner.id, v.status != "rejected")
        .order_by(v.version.desc())
        .limit(1)
    )
    return newest


@router.post(
    "/v1/forecast-models/{id}/scenarios",
    status_code=202,
    response_model=ScenarioAccepted,
    **endpoint("POST", "/v1/forecast-models/{id}/scenarios", operation_id="createForecastScenario"),
)
async def create_scenario(
    body: ScenarioCreate,
    model_id: ModelId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
) -> ScenarioAccepted:
    assumptions = [a.model_dump(mode="json") for a in body.assumptions]
    async with transaction(ROLE, principal) as session:
        owner = await store.model(session, model_id, principal, data_space)
        serving = await _serving_version(session, owner, body.model_version_id)
        if serving is None:
            raise Problem(409, "invalid_state", "The model has no version to run a scenario on.")
        if serving.status == "rejected":
            # The owner refused it (BR-158): nothing is forecast on it, so nothing is compared.
            raise Problem(
                409, "invalid_state", "The version was rejected; a scenario does not run on it."
            )
        unknown = {a["feature"] for a in assumptions} - rules.feature_names(serving.features)
        if unknown:
            # UC-15-05 E1: a scenario on a variable the model does not use does not apply.
            raise Problem(
                422,
                "business_rule_violated",
                f"The model does not use {', '.join(sorted(unknown))}; the scenario does not apply.",
            )
        row = fc.Scenario(
            id=uuid7(),
            org_id=principal.org_id,
            model_id=owner.id,
            name=body.name,
            assumptions=assumptions,
            created_by=principal.user_id,
        )
        session.add(row)
        # ml-forecast reruns the trained version with the fixed inputs (no new backtest,
        # AC-15-05-02) and writes the scenario's predictions as scenario_fixed (BR-173).
        store.emit(
            session,
            principal,
            "scenario",
            row.id,
            "forecast.scenario.created",
            scenario_id=row.id,
            model_id=owner.id,
            model_version_id=serving.id,
            data_space_id=owner.data_space_id,
        )
        await session.flush()
    # On the version it ran on: without it the read is the released version's, which holds no
    # point of a scenario run on another one.
    response.headers["Location"] = (
        f"/v1/forecast-models/{owner.id}/predictions"
        f"?scenario_id={row.id}&model_version_id={serving.id}"
    )
    return ScenarioAccepted(
        id=row.id,
        status="queued",
        poll_after_ms=rules.POLL_AFTER_MS,
        model_id=owner.id,
        model_version_id=serving.id,
        name=row.name,
        assumptions=assumptions,
        notice=rules.scenario_notice(assumptions, owner.metric_code),
    )


@router.get(
    "/v1/forecast-models/{id}/predictions",
    response_model=PredictionPage,
    **endpoint(
        "GET", "/v1/forecast-models/{id}/predictions", operation_id="listForecastPredictions"
    ),
)
async def list_predictions(
    model_id: ModelId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    scenario_id: uuid.UUID | None = None,
    model_version_id: uuid.UUID | None = None,
    period_from: Annotated[datetime.date | None, Query(alias="from")] = None,
    period_to: Annotated[datetime.date | None, Query(alias="to")] = None,
    as_of: Annotated[
        datetime.datetime | None,
        Query(description="Only forecasts cut by this moment, the latest per period (BR-157)"),
    ] = None,
    latest_run: Annotated[
        bool,
        Query(description="Only the newest cut-off's forecast (one run), not every period ever"),
    ] = False,
) -> PredictionPage:
    p = fc.Prediction
    async with transaction(ROLE, principal) as session:
        owner = await store.model(session, model_id, principal, data_space)
        serving = await _serving_version(session, owner, model_version_id)
        if serving is None:
            return PredictionPage(items=[])
        if not await store.readable(session, principal, data_space, serving, owner.metric_code):
            raise Problem(403, "policy_denied", store.NARROWER)
        scenario = None
        if scenario_id is not None:
            scenario = await session.scalar(
                select(fc.Scenario).where(
                    fc.Scenario.id == scenario_id, fc.Scenario.model_id == owner.id
                )
            )
            if scenario is None:
                raise Problem(404, "not_found", "Scenario not found.")
        # Point in time: for each period, the latest forecast cut by as_of.
        known = (
            p.model_version_id == serving.id,
            p.cutoff_at <= (as_of or store.now()),
            p.scenario_id == scenario_id if scenario_id else p.scenario_id.is_(None),
        )
        query = select(p).where(*known).distinct(p.period).order_by(p.period, p.cutoff_at.desc())
        if latest_run:
            # One run is one cut-off: without this, every period ever forecast comes back, the
            # oldest first, and the newest run is spread over the last pages.
            newest = select(func.max(p.cutoff_at)).where(*known).scalar_subquery()
            query = query.where(p.cutoff_at == newest)
        if period_from:
            query = query.where(p.period >= period_from)
        if period_to:
            query = query.where(p.period <= period_to)
        if page.cursor:
            try:
                after = datetime.date.fromisoformat(page.cursor["period"])
            except (KeyError, TypeError, ValueError) as exc:
                raise invalid_page_token() from exc
            query = query.where(p.period > after)
        rows = list((await session.scalars(query.limit(page.page_size + 1))).all())
    more = len(rows) > page.page_size
    rows = rows[: page.page_size]
    token = encode_page_token({"period": rows[-1].period.isoformat()} if more else None)
    assumptions = scenario.assumptions if scenario else serving.features
    return PredictionPage(
        items=[PredictionView.model_validate(r) for r in rows],
        next_page_token=token,
        model_version_id=serving.id,
        labels=rules.labels(
            serving.status, serving.algorithm, any(r.is_experimental for r in rows)
        ),
        assumptions=assumptions,
        notice=rules.scenario_notice(scenario.assumptions, owner.metric_code) if scenario else None,
    )


@router.get(
    "/v1/forecast-models/{id}/accuracy",
    response_model=AccuracyPage,
    **endpoint("GET", "/v1/forecast-models/{id}/accuracy", operation_id="listForecastAccuracy"),
)
async def list_accuracy(
    model_id: ModelId,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: Annotated[PageRequest, Depends(page_request)],
    order: Annotated[Order, Depends(order_by("period", "recorded_at", default="period desc"))],
    period_from: Annotated[datetime.date | None, Query(alias="from")] = None,
    period_to: Annotated[datetime.date | None, Query(alias="to")] = None,
    as_of: Annotated[
        datetime.datetime | None, Query(description="Only errors recorded by this moment")
    ] = None,
    model_version_id: Annotated[
        uuid.UUID | None,
        Query(description="One version's errors; its MASE figures replace the released one's"),
    ] = None,
) -> AccuracyPage:
    a = fc.AccuracyLog
    async with transaction(ROLE, principal) as session:
        owner = await store.model(session, model_id, principal, data_space)
        readable = await store.Reading(session, principal, data_space).versions(owner)
        query = select(a).where(a.model_version_id.in_(readable))
        figured = owner.current_version_id if owner.current_version_id in readable else None
        if model_version_id is not None:
            # 422 on model_version_id when it is not a version of this model.
            await _serving_version(session, owner, model_version_id)
            if model_version_id not in readable:
                raise Problem(403, "policy_denied", store.NARROWER)
            query = query.where(a.model_version_id == model_version_id)
            figured = model_version_id
        if as_of:
            query = query.where(a.recorded_at <= as_of)
        if period_from:
            query = query.where(a.period >= period_from)
        if period_to:
            query = query.where(a.period <= period_to)
        query = keyset(
            query,
            columns={"period": a.period, "recorded_at": a.recorded_at},
            tiebreak=a.id,
            order=order,
            page=page,
        )
        rows, token = next_page(list((await session.scalars(query)).all()), order=order, page=page)
        figures = await _figures(session, [figured] if figured else [])
    backtest_mase, rolling_mase = figures.get(figured, (None, None)) if figured else (None, None)
    return AccuracyPage(
        items=[AccuracyView.model_validate(r) for r in rows],
        next_page_token=token,
        rolling_mase=rolling_mase,
        backtest_mase=backtest_mase,
        in80_rate=rules.rate([r.in80 for r in rows]),
        in95_rate=rules.rate([r.in95 for r in rows]),
        degraded=owner.status == "degraded",
    )

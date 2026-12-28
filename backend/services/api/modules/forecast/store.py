"""Lookups and the outbox writer the forecast routes share.

Only forecast_job and forecast_model carry data_space_id; every other forecast row reaches its Data
Space through its model, so each lookup here joins forecast_model and answers 404 for a row of
another Data Space exactly as for a missing one (A1.7).
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any

from sqlalchemy import Select, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from libs import forecast_release as release
from libs.dataagent_db.models import context
from libs.dataagent_db.models import forecast as fc
from libs.forecast_release import readers
from services.api.kernel.auth import Principal
from services.api.kernel.pagination import PageRequest, encode_page_token, invalid_page_token
from services.api.kernel.problems import Problem
from services.api.modules.governance.public import policies_held
from services.api.modules.org.public import row_scoped

ROLE = "svc_forecast"


def now() -> datetime.datetime:
    return release.now()


def emit(
    session: AsyncSession,
    principal: Principal,
    aggregate_type: str,
    aggregate_id: uuid.UUID,
    event_type: str,
    **payload: Any,
) -> None:
    """One forecast.outbox row in the caller's transaction (D1 rule 8): ids and states only."""
    release.emit(session, principal.org_id, aggregate_type, aggregate_id, event_type, **payload)


def keyset(query: Select[Any], page: PageRequest, created: Any, ident: Any) -> Select[Any]:
    """Newest first on (created, id); the cursor is the last row's pair (A1.4)."""
    if page.cursor:
        try:
            after = (
                datetime.datetime.fromisoformat(page.cursor["created_at"]),
                uuid.UUID(page.cursor["id"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise invalid_page_token() from exc
        query = query.where(tuple_(created, ident) < after)
    return query.order_by(created.desc(), ident.desc()).limit(page.page_size + 1)


def page_token(rows: list[Any], page: PageRequest, created: str = "created_at") -> str:
    if len(rows) <= page.page_size:
        return ""
    last = rows[page.page_size - 1]
    return encode_page_token({"created_at": getattr(last, created).isoformat(), "id": str(last.id)})


async def job(
    session: AsyncSession,
    job_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    lock: bool = False,
    figures: bool = False,
) -> fc.ForecastJob:
    query = select(fc.ForecastJob).where(
        fc.ForecastJob.id == job_id,
        fc.ForecastJob.org_id == principal.org_id,
        fc.ForecastJob.data_space_id == data_space,
    )
    if lock:
        query = query.with_for_update()
    row = await session.scalar(query)
    if row is None:
        raise Problem(404, "not_found", "Forecast job not found.")
    if figures:
        await _job_figures(session, principal, data_space, row)
    return row


async def _job_figures(
    session: AsyncSession, principal: Principal, data_space: uuid.UUID, row: fc.ForecastJob
) -> None:
    """403 unless the caller may read every version the job's predictions came from, its own
    included; a prediction of no version the caller can be judged on is refused."""
    found = set(
        (
            await session.scalars(
                select(fc.Prediction.model_version_id)
                .where(fc.Prediction.job_id == row.id)
                .distinct()
            )
        ).all()
    )
    reading = Reading(session, principal, data_space)
    for version_id in found | ({row.model_version_id} - {None}):
        version = await session.get(fc.ModelVersion, version_id)
        if version is None or not await reading.ok(version, row.metric_code):
            raise Problem(403, "policy_denied", NARROWER)


async def model(
    session: AsyncSession,
    model_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    lock: bool = False,
    figures: bool = False,
) -> fc.ForecastModel:
    query = select(fc.ForecastModel).where(
        fc.ForecastModel.id == model_id,
        fc.ForecastModel.org_id == principal.org_id,
        fc.ForecastModel.data_space_id == data_space,
    )
    if lock:
        query = query.with_for_update()
    row = await session.scalar(query)
    if row is None:
        raise Problem(404, "not_found", "Forecast model not found.")
    if figures:
        await check_figures(session, principal, data_space, row.current_version_id, row.metric_code)
    return row


async def version(
    session: AsyncSession,
    version_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    lock: bool = False,
    figures: bool = False,
) -> tuple[fc.ModelVersion, fc.ForecastModel]:
    query = (
        select(fc.ModelVersion, fc.ForecastModel)
        .join(fc.ForecastModel, fc.ForecastModel.id == fc.ModelVersion.model_id)
        .where(
            fc.ModelVersion.id == version_id,
            fc.ModelVersion.org_id == principal.org_id,
            fc.ForecastModel.data_space_id == data_space,
        )
    )
    if lock:
        # Both rows: publishing repoints the model, and two approvals of one model serialise.
        query = query.with_for_update()
    found = (await session.execute(query)).first()
    if found is None:
        raise Problem(404, "not_found", "Model version not found.")
    if figures and not await readable(
        session, principal, data_space, found[0], found[1].metric_code
    ):
        raise Problem(403, "policy_denied", NARROWER)
    return found[0], found[1]


async def formula_model(
    session: AsyncSession,
    formula_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
) -> tuple[fc.FormulaModel, fc.ModelVersion, fc.ForecastModel]:
    found = (
        await session.execute(
            select(fc.FormulaModel, fc.ModelVersion, fc.ForecastModel)
            .join(fc.ModelVersion, fc.ModelVersion.id == fc.FormulaModel.model_version_id)
            .join(fc.ForecastModel, fc.ForecastModel.id == fc.ModelVersion.model_id)
            .where(
                fc.FormulaModel.id == formula_id,
                fc.FormulaModel.org_id == principal.org_id,
                fc.ForecastModel.data_space_id == data_space,
            )
        )
    ).first()
    if found is None:
        raise Problem(404, "not_found", "Formula model not found.")
    return found[0], found[1], found[2]


async def ledger_entry(
    session: AsyncSession,
    entry_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    figures: bool = False,
) -> fc.LedgerEntry:
    found = (
        await session.execute(
            select(fc.LedgerEntry, fc.ForecastModel.metric_code)
            .join(fc.ForecastModel, fc.ForecastModel.id == fc.LedgerEntry.forecast_model_id)
            .where(
                fc.LedgerEntry.id == entry_id,
                fc.LedgerEntry.org_id == principal.org_id,
                fc.ForecastModel.data_space_id == data_space,
            )
        )
    ).first()
    if found is None:
        raise Problem(404, "not_found", "Ledger entry not found.")
    row: fc.LedgerEntry = found[0]
    if figures:
        await check_figures(session, principal, data_space, row.model_version_id, found[1])
    return row


class Reading:
    """Whether the caller may read a version's figures (libs/forecast_release/readers), their
    facts gathered once for every version one answer shows. A job no version served has none."""

    def __init__(self, session: AsyncSession, principal: Principal, data_space: uuid.UUID) -> None:
        self.session, self.principal, self.data_space = session, principal, data_space
        self._owners: dict[str, uuid.UUID | None] = {}
        self._scoped: bool | None = None
        self._held: dict[frozenset[uuid.UUID] | None, list[readers.Policy]] = {}

    async def ok(self, version: fc.ModelVersion | None, metric_code: str) -> bool:
        if version is None:
            return True
        card = version.model_card
        if metric_code not in self._owners:
            self._owners[metric_code] = await self.session.scalar(
                select(context.Metric.owner_id).where(
                    context.Metric.data_space_id == self.data_space,
                    context.Metric.code == metric_code,
                )
            )
        owner, reader = self._owners[metric_code], self.principal.user_id
        if reader == readers.read_as(card, owner):
            return True
        if self._scoped is None:
            self._scoped = await row_scoped(self.principal, self.data_space)
        tables = readers.series_tables(card)
        key = None if tables is None else frozenset(tables)
        if key not in self._held:
            found = await policies_held(self.principal, self.data_space, tables)
            self._held[key] = [readers.policy(*policy) for policy in found]
        return readers.may_read(
            card,
            reader=reader,
            metric_owner=owner,
            row_scoped=self._scoped,
            policies=self._held[key],
        )

    async def versions(self, model: fc.ForecastModel) -> set[uuid.UUID]:
        """The model's versions whose figures the caller may read."""
        rows = (
            await self.session.scalars(
                select(fc.ModelVersion).where(fc.ModelVersion.model_id == model.id)
            )
        ).all()
        return {row.id for row in rows if await self.ok(row, model.metric_code)}


async def readable(
    session: AsyncSession,
    principal: Principal,
    data_space: uuid.UUID,
    version: fc.ModelVersion | None,
    metric_code: str,
) -> bool:
    return await Reading(session, principal, data_space).ok(version, metric_code)


async def check_figures(
    session: AsyncSession,
    principal: Principal,
    data_space: uuid.UUID,
    version_id: uuid.UUID | None,
    metric_code: str,
) -> None:
    """403 unless the caller may read the figures of the version (by id): every route that
    answers with predictions, intervals, a backtest or accuracy asks through its lookup here."""
    version = await session.get(fc.ModelVersion, version_id) if version_id else None
    if not await readable(session, principal, data_space, version, metric_code):
        raise Problem(403, "policy_denied", NARROWER)


NARROWER = "This forecast learned from more data than you may see."


def review_note(row: fc.ModelVersion, principal: Principal, action: str, text: str | None) -> None:
    release.review_note(row, principal.user_id, action, text)

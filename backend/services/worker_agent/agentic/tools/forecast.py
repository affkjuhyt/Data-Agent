"""forecast_metric: create or reuse a forecast job and land mean + intervals on the workspace.

Does not HTTP-loopback to the API: same tables and outbox the forecast routes write, so ml-forecast
picks the job up. Ask reads a result with confidence bands (exploratory trust, never certified).

What-if in Ask (24/11/2026; it was the studio's alone): `scenario` names one saved on the model, or
`what_if` states the assumptions ("nếu lãi suất tăng 0,5 điểm từ tháng 12"). A new scenario is the
studio's own (POST /v1/forecast-models/{id}/scenarios): a forecast.scenario row and the
forecast.scenario.created event, so ml-forecast reruns the serving version with those inputs fixed;
only variables the model uses are accepted. Its predictions land like the base ones, with the
conditional-not-causal sentence (BR-173, libs.forecast_release.scenario_notice) on the dataset.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import uuid
from typing import Any

from pydantic import Field
from sqlalchemy import select

from libs import forecast_release as release
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import forecast as fc
from services.worker_agent import forecast_readers
from services.worker_agent.agentic.tools.base import Tool, ToolArgs, ToolContext, ToolResult

ROLE = "svc_forecast"
FREQUENCIES = frozenset({"day", "week", "month", "quarter"})
TERMINAL = frozenset({"ready", "failed", "cancelled"})
# Monthly ETA target is 15 minutes; the tool waits that long then fails with the job id so Ask
# can still offer "open studio" rather than inventing numbers.
POLL_SECONDS = 5.0
ETA = {
    "day": dt.timedelta(minutes=60),
    "week": dt.timedelta(minutes=30),
    "month": dt.timedelta(minutes=15),
    "quarter": dt.timedelta(minutes=15),
}
COLUMNS = ["period", "mean", "lo80", "hi80", "lo95", "hi95"]
NARROWER = "dự báo này học trên dữ liệu rộng hơn phạm vi bạn được xem"


class ForecastMetricArgs(ToolArgs):
    metric: str = Field(description="mã chỉ số cần dự báo (trong catalog)")
    horizon: int = Field(description="số kỳ dự báo phía trước, ví dụ 3 hoặc 12", ge=1, le=120)
    frequency: str | None = Field(
        default=None,
        description="day|week|month|quarter; bỏ trống thì lấy tần suất của mô hình đã phát hành",
    )
    scope: dict[str, Any] = Field(
        default_factory=dict,
        description="phạm vi theo chiều (cùng shape với mô hình dự báo), có thể rỗng",
    )
    scenario: str | None = Field(
        default=None, description="tên một kịch bản what-if đã lưu của mô hình, hoặc null"
    )
    what_if: list[WhatIf] = Field(
        default_factory=list,
        description="giả định what-if mới (biến ngoại sinh mô hình dùng); rỗng là dự báo gốc",
    )


class WhatIf(ToolArgs):
    feature: str = Field(description="tên biến ngoại sinh của mô hình")
    from_period: dt.date = Field(description="áp dụng từ kỳ (ngày đầu kỳ)")
    change_kind: str = Field(description="cách đổi, như 'set', 'add', 'pct' theo studio")
    value: float | None = None


ForecastMetricArgs.model_rebuild()


def _plain(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    return value


def _forecast_is_current(periods: list[dt.date], today: dt.date) -> bool:
    first = min(periods, default=None)
    return first is not None and first > today


class ForecastMetric(Tool):
    name = "forecast_metric"
    title = "Dự báo chỉ số"
    description = (
        "dự báo một chỉ số đã có mô hình (mean + khoảng 80%/95%); kết quả là dataset thăm dò "
        "(exploratory), không phải chỉ số chuẩn đã chứng nhận; mở studio để what-if"
    )
    Args = ForecastMetricArgs
    timeout_seconds = 960.0

    async def run(self, ctx: ToolContext, args: ForecastMetricArgs) -> ToolResult:  # type: ignore[override]
        frequency = (args.frequency or "").strip().lower() or None
        if frequency is not None and frequency not in FREQUENCIES:
            return ToolResult(
                False,
                f"tần suất {args.frequency} không hợp lệ (day|week|month|quarter)",
                failure="arguments",
            )
        if args.horizon < 1:
            return ToolResult(False, "horizon phải ≥ 1", failure="arguments")
        vocabulary = getattr(ctx.layer, "vocabulary", None)
        if vocabulary is not None and any(
            m.code == args.metric and m.metric_id in ctx.layer.blocked_metric_ids
            for m in vocabulary.metrics
        ):
            # A metric the asker is denied, or outside an agent version's data_scope (bound in the
            # layer the same way): its forecast is not read either.
            return ToolResult(
                False,
                f"không có chỉ số {args.metric} (hoặc bạn không được xem)",
                failure="forbidden",
            )

        if args.scenario or args.what_if:
            return await _what_if(ctx, args, frequency)
        try:
            job, predictions, version = await _resolve(
                ctx,
                metric=args.metric,
                horizon=args.horizon,
                frequency=frequency,
                scope=dict(args.scope or {}),
            )
        except _NoModel as exc:
            return ToolResult(False, str(exc), failure="unavailable")
        except _Narrower:
            return ToolResult(False, NARROWER, failure="forbidden")

        if job.status == "failed":
            reason = (job.progress or {}).get("error") or (job.progress or {}).get("reason") or ""
            return ToolResult(
                False,
                f"dự báo thất bại{': ' + str(reason) if reason else ''}",
                detail={"forecast_id": str(job.id), "status": job.status},
                failure="logic",
            )
        if job.status == "cancelled":
            return ToolResult(
                False,
                "việc dự báo đã bị huỷ",
                detail={"forecast_id": str(job.id)},
                failure="unavailable",
            )
        if job.status != "ready" or not predictions:
            return ToolResult(
                False,
                "dự báo chưa xong trong thời gian chờ; mở studio / theo dõi job",
                detail={"forecast_id": str(job.id), "status": job.status},
                failure="unavailable",
            )

        rows = [
            [
                p.period.isoformat(),
                float(p.point),
                float(p.lo80),
                float(p.hi80),
                float(p.lo95),
                float(p.hi95),
            ]
            for p in predictions[: args.horizon]
        ]
        algorithm = version.algorithm if version is not None else None
        title = f"Dự báo {args.metric} ({job.frequency}, {args.horizon} kỳ)"
        ds = ctx.ws.add(
            title=title,
            columns=list(COLUMNS),
            rows=rows,
            trust="exploratory",
            step_id=ctx.step_id,
            tool=self.name,
            reading={
                "metric": args.metric,
                "forecast_id": str(job.id),
                "frequency": job.frequency,
                "horizon": args.horizon,
                "cutoff_at": job.cutoff_at.isoformat() if job.cutoff_at else None,
                "algorithm": algorithm,
                "model_version_id": str(job.model_version_id) if job.model_version_id else None,
            },
        )
        detail = {
            "dataset": ds.id,
            "forecast_id": str(job.id),
            "metric": args.metric,
            "frequency": job.frequency,
            "horizon": args.horizon,
            "row_count": len(rows),
            "cutoff_at": _plain(job.cutoff_at),
            "algorithm": algorithm,
            "status": job.status,
        }
        return ToolResult(True, ds.preview(), [ds.id], detail)


MAX_NAME = 60
MAX_LISTED = 10
_KIND = re.compile(r"[a-z_]{1,20}")


def _well_formed(a: Any, features: set[str]) -> bool:
    """An assumption of the studio's shape on a variable the model uses: feature known, a short
    lower-case change kind, a numeric value or none, an ISO first day."""
    if not isinstance(a, dict) or a.get("feature") not in features:
        return False
    if not isinstance(a.get("change_kind"), str) or not _KIND.fullmatch(a["change_kind"]):
        return False
    value = a.get("value")
    if value is not None and not isinstance(value, int | float):
        try:
            float(str(value))
        except ValueError:
            return False
    try:
        dt.date.fromisoformat(str(a.get("from_period")))
    except ValueError:
        return False
    return True


class _NoModel(Exception):
    pass


class _Narrower(Exception):
    """The asker is limited more narrowly than the series the serving version learned."""


async def _readable(ctx: ToolContext, version: fc.ModelVersion | None, metric: str) -> bool:
    return version is not None and await forecast_readers.may_read(
        ctx.org_id, ctx.space_id, ctx.user_id, version, metric
    )


async def _resolve(
    ctx: ToolContext,
    *,
    metric: str,
    horizon: int,
    frequency: str | None,
    scope: dict[str, Any],
) -> tuple[fc.ForecastJob, list[fc.Prediction], fc.ModelVersion | None]:
    """Reuse a current ready job when possible; else queue one and poll until terminal."""
    async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
        model = await _released_model(session, ctx, metric, frequency, scope)
        if model is None:
            # Frequency omitted: try any released model for the metric+scope.
            if frequency is None:
                model = await _any_released_model(session, ctx, metric, scope)
            if model is None:
                raise _NoModel(
                    f"không có mô hình dự báo đã phát hành cho chỉ số {metric}"
                    + (f" / {frequency}" if frequency else "")
                )
        if not await _readable(
            ctx, await session.get(fc.ModelVersion, model.current_version_id), metric
        ):
            raise _Narrower
        freq = model.frequency
        current = await _current_job(session, ctx, model, horizon, scope)
        if current is not None:
            preds = await _base_predictions(session, current.id)
            version = await _served(session, ctx, current, preds, metric)
            return current, preds[:horizon], version

        row = fc.ForecastJob(
            id=uuid7(),
            org_id=ctx.org_id,
            data_space_id=ctx.space_id,
            question_id=ctx.question_id,
            requested_by=ctx.user_id,
            metric_code=metric,
            scope=scope,
            assumptions=[],
            frequency=freq,
            horizon=horizon,
            cutoff_at=release.now(),
            status="queued",
            eta_at=release.now() + ETA.get(freq, ETA["month"]),
            notify_channels=[],
            progress={"step": "queued", "purpose": "forecast"},
            model_version_id=None,
            created_by=ctx.user_id,
        )
        session.add(row)
        release.job_changed(session, row, None)
        await session.flush()
        job_id = row.id

    return await _poll(ctx, job_id, horizon, freq, metric)


async def _served(
    session: Any, ctx: ToolContext, job: fc.ForecastJob, preds: list[fc.Prediction], metric: str
) -> fc.ModelVersion | None:
    """The job's version, once the asker may read every version its figures came from: those
    may differ from the one judged before the job ran."""
    version = (
        await session.get(fc.ModelVersion, job.model_version_id) if job.model_version_id else None
    )
    others = {p.model_version_id for p in preds} - {job.model_version_id}
    served = [version, *[await session.get(fc.ModelVersion, i) for i in others]]
    if preds and not all([await _readable(ctx, v, metric) for v in served]):
        raise _Narrower
    return version


async def _poll(
    ctx: ToolContext, job_id: uuid.UUID, horizon: int, frequency: str, metric: str
) -> tuple[fc.ForecastJob, list[fc.Prediction], fc.ModelVersion | None]:
    wait = ETA.get(frequency, ETA["month"]).total_seconds()
    deadline = asyncio.get_event_loop().time() + wait
    while True:
        async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
            row = await session.scalar(
                select(fc.ForecastJob).where(
                    fc.ForecastJob.id == job_id,
                    fc.ForecastJob.org_id == ctx.org_id,
                    fc.ForecastJob.data_space_id == ctx.space_id,
                )
            )
            if row is None:
                raise _NoModel("việc dự báo không còn tồn tại")
            if row.status in TERMINAL:
                preds = await _base_predictions(session, row.id) if row.status == "ready" else []
                return row, preds[:horizon], await _served(session, ctx, row, preds, metric)
        if asyncio.get_event_loop().time() >= deadline:
            async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
                row = await session.get(fc.ForecastJob, job_id)
                assert row is not None
                return row, [], None
        await asyncio.sleep(POLL_SECONDS)


async def _released_model(
    session: Any,
    ctx: ToolContext,
    metric: str,
    frequency: str | None,
    scope: dict[str, Any],
) -> fc.ForecastModel | None:
    query = select(fc.ForecastModel).where(
        fc.ForecastModel.org_id == ctx.org_id,
        fc.ForecastModel.data_space_id == ctx.space_id,
        fc.ForecastModel.metric_code == metric,
        fc.ForecastModel.scope == scope,
        fc.ForecastModel.status != "retired",
        fc.ForecastModel.current_version_id.is_not(None),
    )
    if frequency is not None:
        query = query.where(fc.ForecastModel.frequency == frequency)
    # Typed: the session is Any here, so what it returns is too.
    model: fc.ForecastModel | None = await session.scalar(query)
    return model


async def _any_released_model(
    session: Any, ctx: ToolContext, metric: str, scope: dict[str, Any]
) -> fc.ForecastModel | None:
    model: fc.ForecastModel | None = await session.scalar(
        select(fc.ForecastModel)
        .where(
            fc.ForecastModel.org_id == ctx.org_id,
            fc.ForecastModel.data_space_id == ctx.space_id,
            fc.ForecastModel.metric_code == metric,
            fc.ForecastModel.scope == scope,
            fc.ForecastModel.status != "retired",
            fc.ForecastModel.current_version_id.is_not(None),
        )
        .order_by(fc.ForecastModel.updated_at.desc())
        .limit(1)
    )
    return model


async def _current_job(
    session: Any,
    ctx: ToolContext,
    model: fc.ForecastModel,
    horizon: int,
    scope: dict[str, Any],
) -> fc.ForecastJob | None:
    candidate: fc.ForecastJob | None = await session.scalar(
        select(fc.ForecastJob)
        .where(
            fc.ForecastJob.org_id == ctx.org_id,
            fc.ForecastJob.data_space_id == ctx.space_id,
            fc.ForecastJob.metric_code == model.metric_code,
            fc.ForecastJob.frequency == model.frequency,
            fc.ForecastJob.scope == scope,
            fc.ForecastJob.assumptions == [],
            fc.ForecastJob.status == "ready",
            fc.ForecastJob.model_version_id == model.current_version_id,
            fc.ForecastJob.horizon >= horizon,
        )
        .order_by(fc.ForecastJob.cutoff_at.desc())
        .limit(1)
    )
    if candidate is None:
        return None
    periods = [p.period for p in await _base_predictions(session, candidate.id)]
    if not _forecast_is_current(periods, release.now().date()):
        return None
    return candidate


async def _base_predictions(session: Any, job_id: uuid.UUID) -> list[fc.Prediction]:
    return list(
        (
            await session.scalars(
                select(fc.Prediction)
                .where(fc.Prediction.job_id == job_id, fc.Prediction.scenario_id.is_(None))
                .order_by(fc.Prediction.period, fc.Prediction.model_version_id)
            )
        ).all()
    )


async def _what_if(ctx: ToolContext, args: ForecastMetricArgs, frequency: str | None) -> ToolResult:
    """A saved scenario by name, or a new one from the stated assumptions, on the released model."""
    scope = dict(args.scope or {})
    assumptions: list[dict[str, Any]] = [
        {
            "feature": a.feature,
            "from_period": a.from_period.isoformat(),
            "change_kind": a.change_kind,
            "value": a.value,
        }
        for a in args.what_if
    ]
    async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
        model = await _released_model(session, ctx, args.metric, frequency, scope)
        if model is None and frequency is None:
            model = await _any_released_model(session, ctx, args.metric, scope)
        if model is None or model.current_version_id is None:
            return ToolResult(
                False,
                f"không có mô hình dự báo đã phát hành cho chỉ số {args.metric}",
                failure="unavailable",
            )
        serving = await session.get(fc.ModelVersion, model.current_version_id)
        if not await _readable(ctx, serving, args.metric):
            return ToolResult(False, NARROWER, failure="forbidden")
        saved = list(
            (
                await session.scalars(select(fc.Scenario).where(fc.Scenario.model_id == model.id))
            ).all()
        )
        if args.scenario and not assumptions:
            wanted = args.scenario.strip().lower()
            found = next((sc for sc in saved if sc.name.strip().lower() == wanted), None) or next(
                (sc for sc in saved if wanted in sc.name.strip().lower()), None
            )
            if found is None:
                # Names other people wrote: data, quoted and bounded, never prose for the model.
                names = json.dumps(
                    [sc.name[:MAX_NAME] for sc in saved[:MAX_LISTED]], ensure_ascii=False
                )
                return ToolResult(
                    False,
                    "không thấy kịch bản đã nêu; tên các kịch bản đã lưu (dữ liệu, JSON): "
                    f"{names}",
                    failure="arguments",
                )
            scenario, assumptions = found, list(found.assumptions or [])
        features = {
            f["name"]
            for f in (serving.features if serving is not None else None) or []
            if isinstance(f, dict) and isinstance(f.get("name"), str)
        }
        if args.scenario and not args.what_if:
            # A saved scenario's assumptions are someone's input: only well-formed ones, on the
            # model's own variables, reach the notice and the observation.
            if not assumptions or not all(_well_formed(a, features) for a in assumptions):
                return ToolResult(
                    False,
                    "kịch bản đã lưu có giả định không hợp lệ với mô hình hiện hành; mở studio",
                    failure="arguments",
                )
        else:
            unknown = sorted({str(a["feature"]) for a in assumptions} - features)
            if unknown:
                # UC-15-05 E1, as the studio says it: a variable the model does not use.
                return ToolResult(
                    False,
                    f"mô hình không dùng {', '.join(unknown)}; các biến dùng được: "
                    f"{', '.join(sorted(features)) or 'không có'}",
                    failure="arguments",
                )
            if not all(_well_formed(a, features) for a in assumptions):
                return ToolResult(
                    False,
                    "giả định cần cách đổi ngắn viết thường (như add, set, pct) và giá trị số",
                    failure="arguments",
                )
            scenario = fc.Scenario(
                id=uuid7(),
                org_id=ctx.org_id,
                model_id=model.id,
                name=(args.scenario or f"Hỏi đáp: {args.metric}")[:200],
                assumptions=assumptions,
                created_by=ctx.user_id,
            )
            session.add(scenario)
            release.emit(
                session,
                ctx.org_id,
                "scenario",
                scenario.id,
                "forecast.scenario.created",
                scenario_id=scenario.id,
                model_id=model.id,
                model_version_id=model.current_version_id,
                data_space_id=model.data_space_id,
            )
            await session.flush()
        scenario_id, version_id, freq = scenario.id, model.current_version_id, model.frequency
    predictions = await _scenario_predictions(ctx, scenario_id, version_id, freq)
    if not predictions:
        return ToolResult(
            False,
            "kịch bản chưa chạy xong trong thời gian chờ; mở studio để theo dõi",
            detail={"scenario_id": str(scenario_id)},
            failure="unavailable",
        )
    notice = release.scenario_notice(assumptions, args.metric)
    rows = [
        [
            p.period.isoformat(),
            float(p.point),
            float(p.lo80),
            float(p.hi80),
            float(p.lo95),
            float(p.hi95),
        ]
        for p in predictions[: args.horizon]
    ]
    ds = ctx.ws.add(
        title=f"Kịch bản {args.metric} ({freq}, {len(rows)} kỳ)",
        columns=list(COLUMNS),
        rows=rows,
        trust="exploratory",
        step_id=ctx.step_id,
        tool="forecast_metric",
        reading={
            "metric": args.metric,
            "scenario_id": str(scenario_id),
            "assumptions": assumptions,
            "scenario_notice": notice,
            "frequency": freq,
            "horizon": args.horizon,
            "model_version_id": str(version_id),
            "algorithm": None,
        },
    )
    return ToolResult(
        True,
        f"{notice}\n{ds.preview()}",
        [ds.id],
        {"dataset": ds.id, "scenario_id": str(scenario_id), "row_count": len(rows)},
    )


async def _scenario_predictions(
    ctx: ToolContext, scenario_id: uuid.UUID, version_id: uuid.UUID, frequency: str
) -> list[fc.Prediction]:
    """The scenario's predictions on the serving version, waited for as a job is."""
    deadline = asyncio.get_event_loop().time() + ETA.get(frequency, ETA["month"]).total_seconds()
    while True:
        async with scoped_session(ROLE, ctx.org_id, ctx.user_id) as session:
            found = list(
                (
                    await session.scalars(
                        select(fc.Prediction)
                        .where(
                            fc.Prediction.scenario_id == scenario_id,
                            fc.Prediction.model_version_id == version_id,
                        )
                        .order_by(fc.Prediction.period)
                    )
                ).all()
            )
        if found or asyncio.get_event_loop().time() >= deadline:
            return found
        await asyncio.sleep(POLL_SECONDS)

"""forecast_metric lands mean + intervals on the workspace when a job is ready."""

from __future__ import annotations

import asyncio
import datetime as dt
import decimal
import types
import uuid
from typing import Any

import pytest

from services.worker_agent.agentic.tools import forecast
from services.worker_agent.agentic.tools.base import ToolContext
from services.worker_agent.agentic.tools.forecast import ForecastMetric, ForecastMetricArgs
from services.worker_agent.agentic.workspace import Workspace

from .turn_modules import turn

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _readable(monkeypatch: pytest.MonkeyPatch) -> None:
    """The asker reads every version here; forecast_readers has its own tests."""

    async def readable(ctx: object, version: object, metric: str) -> bool:
        return True

    monkeypatch.setattr("services.worker_agent.agentic.tools.forecast._readable", readable)


class _Pred:
    def __init__(self, period: dt.date, point: float) -> None:
        self.period = period
        self.point = decimal.Decimal(str(point))
        self.lo80 = decimal.Decimal(str(point - 1))
        self.hi80 = decimal.Decimal(str(point + 1))
        self.lo95 = decimal.Decimal(str(point - 2))
        self.hi95 = decimal.Decimal(str(point + 2))


class _Job:
    def __init__(self) -> None:
        self.id = uuid.uuid4()
        self.status = "ready"
        self.frequency = "month"
        self.cutoff_at = dt.datetime(2026, 10, 1, tzinfo=dt.UTC)
        self.model_version_id = uuid.uuid4()
        self.progress: dict[str, Any] = {}


class _Version:
    algorithm = "ets"


def _ctx() -> ToolContext:
    return ToolContext(
        org_id=uuid.uuid4(),
        space_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        question_id=uuid.uuid4(),
        question="Dự báo doanh thu Internet 3 tháng tới",
        today=dt.date(2026, 11, 5),
        as_of=None,
        purpose=None,
        layer=types.SimpleNamespace(),  # type: ignore[arg-type]
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ws=Workspace(),
        step_id="s1",
    )


def test_ready_job_writes_interval_dataset(monkeypatch: pytest.MonkeyPatch) -> None:
    job = _Job()
    preds = [
        _Pred(dt.date(2026, 11, 1), 100),
        _Pred(dt.date(2026, 12, 1), 110),
        _Pred(dt.date(2027, 1, 1), 120),
    ]

    async def fake_resolve(ctx, **kwargs):  # type: ignore[no-untyped-def]
        assert kwargs["metric"] == "DOANH_THU_INTERNET"
        assert kwargs["horizon"] == 3
        return job, preds, _Version()

    monkeypatch.setattr(
        "services.worker_agent.agentic.tools.forecast._resolve",
        fake_resolve,
    )
    ctx = _ctx()
    result = asyncio.run(
        ForecastMetric().run(
            ctx,
            ForecastMetricArgs(metric="DOANH_THU_INTERNET", horizon=3, frequency="month"),
        )
    )
    assert result.ok
    assert result.datasets
    assert result.detail["forecast_id"] == str(job.id)
    ds = ctx.ws.get(result.datasets[0])
    assert ds is not None
    assert ds.columns == ["period", "mean", "lo80", "hi80", "lo95", "hi95"]
    assert len(ds.rows) == 3
    assert ds.trust == "exploratory"
    assert ds.tool == "forecast_metric"
    assert ds.reading and ds.reading["forecast_id"] == str(job.id)


def test_no_model_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_resolve(ctx, **kwargs):  # type: ignore[no-untyped-def]
        from services.worker_agent.agentic.tools.forecast import _NoModel

        raise _NoModel("không có mô hình dự báo đã phát hành cho chỉ số X")

    monkeypatch.setattr(
        "services.worker_agent.agentic.tools.forecast._resolve",
        fake_resolve,
    )
    result = asyncio.run(ForecastMetric().run(_ctx(), ForecastMetricArgs(metric="X", horizon=3)))
    assert not result.ok
    assert result.failure == "unavailable"


def test_a_forecast_learned_on_more_than_the_asker_sees_is_forbidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_resolve(ctx, **kwargs):  # type: ignore[no-untyped-def]
        from services.worker_agent.agentic.tools.forecast import _Narrower

        raise _Narrower

    monkeypatch.setattr("services.worker_agent.agentic.tools.forecast._resolve", fake_resolve)
    result = asyncio.run(ForecastMetric().run(_ctx(), ForecastMetricArgs(metric="X", horizon=3)))
    assert (result.ok, result.failure) == (False, "forbidden")
    assert result.detail in (None, {})


def test_a_job_with_a_figure_of_a_version_the_asker_may_not_read_is_narrower(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job = _Job()
    other = uuid.uuid4()
    versions = {job.model_version_id: _Version(), other: _Version()}
    judged: list[object] = []

    class _Session:
        async def get(self, model: object, key: uuid.UUID) -> object:
            return versions[key]

    async def readable(ctx: object, version: object, metric: str) -> bool:
        judged.append(version)
        return version is not versions[other]

    monkeypatch.setattr("services.worker_agent.agentic.tools.forecast._readable", readable)
    own, mixed = _Pred(dt.date(2026, 12, 1), 10.0), _Pred(dt.date(2027, 1, 1), 11.0)
    own.model_version_id, mixed.model_version_id = job.model_version_id, other
    served = forecast._served(_Session(), _ctx(), job, [own], "X")  # type: ignore[arg-type]
    assert asyncio.run(served) is versions[job.model_version_id]
    with pytest.raises(forecast._Narrower):
        asyncio.run(forecast._served(_Session(), _ctx(), job, [own, mixed], "X"))  # type: ignore[arg-type]
    assert versions[other] in judged


def test_bad_frequency_is_arguments() -> None:
    result = asyncio.run(
        ForecastMetric().run(_ctx(), ForecastMetricArgs(metric="X", horizon=3, frequency="yearly"))
    )
    assert not result.ok
    assert result.failure == "arguments"


def test_tool_is_registered() -> None:
    from services.worker_agent.agentic.specialists import NUMBERS
    from services.worker_agent.agentic.tools import TOOLS

    assert "forecast_metric" in TOOLS
    assert "forecast_metric" in NUMBERS.tool_names


@pytest.mark.req("AL-16")
@pytest.mark.parametrize("kind", ["table", "kpi"])
def test_every_forecast_figure_is_exploratory_and_flagged_experimental(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    from libs.contracts.v1 import trust
    from services.worker_agent.agentic import blocks, engine

    job = _Job()
    preds = [_Pred(dt.date(2026, 11, 1), 100), _Pred(dt.date(2026, 12, 1), 110)]

    async def fake_resolve(ctx, **kwargs):  # type: ignore[no-untyped-def]
        return job, preds, _Version()

    monkeypatch.setattr("services.worker_agent.agentic.tools.forecast._resolve", fake_resolve)
    ctx = _ctx()
    result = asyncio.run(
        ForecastMetric().run(ctx, ForecastMetricArgs(metric="DOANH_THU", horizon=2))
    )
    dataset = result.datasets[0]
    draft = (
        blocks.BlockDraft(type="table", dataset=dataset)
        if kind == "table"
        else blocks.BlockDraft(
            type="kpi",
            kpis=[
                blocks.KpiDraft(
                    label="Dự báo tháng 12",
                    dataset=dataset,
                    column="mean",
                    match_column="period",
                    match_value="2026-12-01",
                )
            ],
        )
    )
    block = blocks.materialize(draft, ctx.ws, "b1")
    state = engine.State.__new__(engine.State)
    state.composition = [block]
    figures = turn._figures(state)
    # A table gives each period's mean and the two bounds of its 95% interval, the mean first.
    labels = [f["label"] for f in figures]
    assert labels == (["mean", "lo95", "hi95"] * 2 if kind == "table" else ["Dự báo tháng 12"])
    assert float(figures[0]["value"]) == (100 if kind == "table" else 110)
    for f in figures:
        assert f["flags"] == ["experimental", "forecast"]
        assert f["model_version_id"] == str(job.model_version_id)
        assert f["source"]["kind"] == "forecast" and f["source"]["forecast_id"] == str(job.id)
        assert trust.figure_code(f) == trust.TrustCode.EXPLORATORY
    assert block.get("trust_label") or block["items"][0]["trust_label"]
    shown = block.get("trust_label") or block["items"][0]["trust_label"]
    assert shown.startswith("Dự báo thử nghiệm")

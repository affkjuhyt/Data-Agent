"""UC-03-02: a causal skill compares a metric's 36 months with the external series as they were
published by the run's as_of (skill_runs._external, skills/external_factors.py)."""

from __future__ import annotations

import datetime
import math
import uuid
from typing import Any

import pytest

from services.worker_agent import skill_runs
from services.worker_agent.skills import external_factors as ef

from .conftest import Seed
from .test_answers import Bank, build
from .test_answers import warehouse as warehouse
from .test_skill_runs import drain, outcome, run_decomposition

pytestmark = [pytest.mark.integration]

LABELS = ef.window("2026-09", 36)
AS_OF = datetime.date(2026, 9, 30)


def _bad_loans(i: int) -> float:
    return round(60 + 25 * math.sin(i / 2.5) + 2 * i, 2)


def _npl() -> dict[str, float]:
    # NPL_RATIO = no_xau / du_no * 100: 1 000 performing and the month's bad loans.
    return {m: 100 * _bad_loans(i) / (1000 + _bad_loans(i)) for i, m in enumerate(LABELS)}


def _loans(seed: Seed) -> None:
    """The bank's loans month by month for the 36 months (this module's own warehouse)."""
    with seed.conn.cursor() as cur:
        cur.execute("DELETE FROM bank.loan")
        for i, m in enumerate(LABELS):
            day = datetime.date(int(m[:4]), int(m[5:7]), 1) + datetime.timedelta(days=27)
            cur.execute(
                "INSERT INTO bank.loan VALUES ('HN1',1,1000,'TD',%s), ('HN1',3,%s,'TD',%s)",
                (day, _bad_loans(i), day),
            )


def _series(bank: Bank, code: str, name: str, values: dict[str, float]) -> uuid.UUID:
    series = bank.seed.row(
        "skill.external_series",
        org_id=bank.org,
        code=code,
        name=name,
        provider="Tổng cục Thống kê",
        frequency="monthly",
        ingest_mode="manual_upload",
    )
    for month, value in values.items():
        day = datetime.date(int(month[:4]), int(month[5:7]), 1)
        bank.seed.row(
            "skill.external_observation",
            org_id=bank.org,
            series_id=series,
            observation_date=day,
            # Published on the 10th of the month after.
            published_at=datetime.datetime.combine(
                day + datetime.timedelta(days=40), datetime.time(), datetime.UTC
            ).replace(day=10),
            value=value,
        )
    return series


def _cpi() -> dict[str, float]:
    """CPI moves two months ahead of the bad-loan ratio."""
    npl = _npl()
    return {ef.month_shift(m, -2): round(100 + 3 * v, 4) for m, v in npl.items()}


def _as_of(seed: Seed, run: uuid.UUID) -> None:
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE skill.skill_run SET as_of = %s WHERE id = %s", (AS_OF, str(run)))


@pytest.mark.req("AC-03-02-01", "AC-03-02-03", "AC-03-02-06")
async def test_the_metric_is_compared_with_the_published_series_month_by_month(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _loans(seed)
    bank = build(seed, warehouse, monkeypatch)
    _series(bank, "CPI", "CPI", _cpi())
    noise = {m: ((i * 7919) % 97) / 10 for i, m in enumerate(LABELS)}
    _series(bank, "IBR", "Lãi suất liên ngân hàng", noise)
    # A series missing 9 of the 36 months.
    _series(
        bank, "CPI_LT", "CPI lương thực", {m: v for m, v in _cpi().items() if m not in LABELS[3:12]}
    )
    params = {"metric": "NPL_RATIO", "period": "2026-09"}
    run = run_decomposition(
        bank, params, steps=[{"kind": "external_factors", "alpha": 0.01}], category="causal"
    )
    _as_of(seed, run)
    await drain()
    status, result, error = outcome(seed, run)
    assert (status, error) == ("succeeded", None)
    [factor] = result["external"]["factors"]
    [figure] = result["figures"]["factors"]
    assert factor["name"] == "CPI" and figure["lag"] == 2 and figure["coefficient"] > 0.99
    assert figure["p_adjusted"] < 0.01 and "không phải nhân quả" in factor["overlay"]["note"]
    assert result["periods"] == 36 and result["stale_data"] is False
    # BR-93: the threshold is the skill version's own.
    assert result["alpha"] == 0.01 and "ngưỡng 0.01" in result["external"]["method_note"]
    # E1: the series missing a quarter of the months is left out, saying why.
    [left] = result["excluded"]
    assert left["series"] == "CPI_LT" and "quá 20%" in left["reason"]
    # The metric was read once, through the Query engine, as a step of the run.
    assert (
        seed.one(
            "SELECT count(*) FROM query.query_run WHERE caller_kind = 'skill_run' AND caller_id = %s",
            run,
        )
        == 1
    )


@pytest.mark.req("AC-03-02-05")
async def test_a_revision_published_after_as_of_is_not_used(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    series = _series(bank, "CPI", "CPI", {"2026-05": 104.1, "2026-06": 104.5})
    # June's CPI revised, published 5 October: after the date the run looks from.
    seed.row(
        "skill.external_observation",
        org_id=bank.org,
        series_id=series,
        observation_date=datetime.date(2026, 6, 1),
        published_at=datetime.datetime(2026, 10, 5, tzinfo=datetime.UTC),
        value=109.9,
        revision=1,
    )
    step = {"kind": "external_factors"}

    async def june(cutoff: datetime.datetime) -> float:
        [cpi], _ = await skill_runs._external_series(bank.org, step, "2026-05", "2026-06", cutoff)
        return cpi.values["2026-06"]

    end_of_september = datetime.datetime(2026, 9, 30, 23, 59, tzinfo=datetime.UTC)
    assert await june(end_of_september) == 104.5
    assert await june(datetime.datetime(2026, 10, 31, tzinfo=datetime.UTC)) == 109.9

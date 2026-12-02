"""Compiler 2 (R1-06) against PostgreSQL, on the bank of test_answers.py, as the agent's
query_metric reads it (the planner scripted, since every question is the agent's): a balance by
month, an average over a period, a metric over two tables, a grain on a metric without time.

The bank's loans: 31/08/2026 one balance of 500 in the North; 30/09/2026 3.000 outside internal
lending (North 2.000, South 1.000). Revenue, monthly as text: 2026-08 40, 2026-09 220."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from . import test_answers
from .conftest import Seed
from .test_answers import Agent, Bank, answer_of, build, drain, script, step

pytestmark = [pytest.mark.integration]

warehouse = test_answers.warehouse


def add_metric(
    bank: Bank,
    code: str,
    name: str,
    expression: str,
    *,
    semantics: str,
    grain: str = "day",
    unit: str = "tỷ đồng",
) -> uuid.UUID:
    seed = bank.seed
    owner = seed.one("SELECT certified_by FROM context.metric_version LIMIT 1")
    region = seed.one(
        "SELECT id FROM context.semantic_dimension WHERE data_space_id = %s AND code = 'vung'",
        bank.space,
    )
    m = seed.row(
        "context.metric",
        org_id=bank.org,
        data_space_id=bank.space,
        code=code,
        owner_id=owner,
        current_version=1,
        status="active",
    )
    seed.row(
        "context.metric_version",
        org_id=bank.org,
        metric_id=m,
        version=1,
        display_name=name,
        expression=expression,
        unit=unit,
        decimals=0,
        period_semantics=semantics,
        time_grain=grain,
        status="certified",
        certified_by=owner,
        certified_at="2026-06-01T00:00:00Z",
        valid_from="2026-06-01T00:00:00Z",
        allowed_dimensions=[region],
        filters=json.dumps([{"dimension": "san_pham", "op": "!=", "values": ["NOI_BO"]}])
        if "du_no" in expression
        else json.dumps([]),
    )
    return m


def add_revenue(bank: Bank) -> None:
    """The monthly revenue table, its month stored as text, as a second entity."""
    seed = bank.seed
    source = seed.one("SELECT source_id FROM catalog.dataset WHERE id = %s", bank.loans)
    revenue = seed.row(
        "catalog.dataset",
        org_id=bank.org,
        data_space_id=bank.space,
        source_id=source,
        origin="source",
        schema_name="bank",
        table_name="revenue",
        history_kind="none",
        enabled=True,
    )
    for ordinal, (name, data_type, normalized) in enumerate(
        (
            ("region", "text", "string"),
            ("net_revenue", "numeric", "decimal"),
            ("month", "text", "string"),
        )
    ):
        seed.row(
            "catalog.column_meta",
            org_id=bank.org,
            dataset_id=revenue,
            dataset_version=1,
            name=name,
            ordinal=ordinal,
            data_type=data_type,
            normalized_type=normalized,
        )
    entity = seed.row(
        "context.semantic_entity",
        org_id=bank.org,
        data_space_id=bank.space,
        code="doanh_thu",
        name="Doanh thu",
        primary_dataset_id=revenue,
        key_columns=["region", "month"],
    )
    seed.row(
        "context.semantic_measure",
        org_id=bank.org,
        data_space_id=bank.space,
        entity_id=entity,
        code="net_revenue",
        name="net_revenue",
        expression="SUM(net_revenue)",
        aggregation="sum",
        additivity="full",
    )
    seed.row(
        "context.semantic_dimension",
        org_id=bank.org,
        data_space_id=bank.space,
        entity_id=entity,
        code="thang",
        name="tháng",
        expression="month",
        is_time=True,
    )


def values(figures: list[dict[str, Any]]) -> list[float]:
    return sorted(float(f["value"]) for f in figures if f["value"] is not None)


async def answered(
    bank: Bank, monkeypatch: pytest.MonkeyPatch, asked: dict[str, dict[str, Any]]
) -> dict[str, tuple[Any, ...]]:
    """Each question asked, its plan the query_metric arguments given; each one's answer."""
    script(monkeypatch, Agent({text: step("query_metric", **args) for text, args in asked.items()}))
    questions = {text: bank.ask(text) for text in asked}
    await drain()
    return {text: answer_of(bank.seed, q) for text, q in questions.items()}


async def test_a_balance_by_month_is_each_months_last_day_not_a_sum(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    text = "Dư nợ theo tháng năm 2026"
    found = await answered(
        bank, monkeypatch, {text: {"metric": "DU_NO", "grain": "month", "period": "2026"}}
    )
    status, kind, said, figures, _, _ = found[text]
    assert (status, kind) == ("answered", "data"), said
    assert values(figures) == [500.0, 3000.0]


async def test_a_quarter_and_a_year_are_one_balance_each(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    found = await answered(
        bank,
        monkeypatch,
        {
            "Dư nợ theo quý năm 2026": {"metric": "DU_NO", "grain": "quarter", "period": "2026"},
            "Dư nợ theo năm": {"metric": "DU_NO", "grain": "year"},
        },
    )
    assert values(found["Dư nợ theo quý năm 2026"][3]) == [3000.0]
    assert values(found["Dư nợ theo năm"][3]) == [3000.0]


async def test_an_average_balance_is_the_mean_of_its_days(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    add_metric(bank, "DU_NO_BQ", "Dư nợ bình quân", "du_no", semantics="average_over_period")
    whole, by_region = "Dư nợ bình quân năm 2026", "Dư nợ bình quân theo vùng năm 2026"
    found = await answered(
        bank,
        monkeypatch,
        {
            whole: {"metric": "DU_NO_BQ", "period": "2026"},
            by_region: {"metric": "DU_NO_BQ", "group_by": ["vung"], "period": "2026"},
        },
    )
    status, kind, said, figures, _, _ = found[whole]
    assert (status, kind) == ("answered", "data"), said
    # Two days with data, 500 and 3.000: the mean, neither their sum nor the last day.
    assert values(figures) == [1750.0]
    # The South has data on one day only: its mean is over the days it has.
    assert values(found[by_region][3]) == [1000.0, 1250.0]


async def test_a_metric_over_two_tables_is_aggregated_per_table(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    add_revenue(bank)
    add_metric(
        bank,
        "DT_TREN_DU_NO",
        "Doanh thu trên dư nợ",
        "net_revenue / du_no * 100",
        semantics="sum_over_period",
        grain="month",
        unit="%",
    )
    text = "Doanh thu trên dư nợ theo tháng năm 2026"
    found = await answered(
        bank, monkeypatch, {text: {"metric": "DT_TREN_DU_NO", "grain": "month", "period": "2026"}}
    )
    status, kind, said, figures, _, _ = found[text]
    assert (status, kind) == ("answered", "data"), said
    # Revenue 40 / balance 500 in August, 220 / 3.000 in September: each table summed alone, then
    # divided; joined first, September's 2 revenue rows would multiply its 5 loan rows.
    assert values(figures) == [pytest.approx(220 / 30), pytest.approx(8.0)]


async def test_a_grain_on_a_metric_without_time_is_refused_not_totalled(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    seed.one(
        "DELETE FROM context.semantic_dimension WHERE data_space_id = %s AND code = 'ngay' "
        "RETURNING id",
        bank.space,
    )
    text = "Dư nợ theo tháng"
    found = await answered(bank, monkeypatch, {text: {"metric": "DU_NO", "grain": "month"}})
    status, kind, said, figures, _, _ = found[text]
    # query_metric refuses the grain (no time cut to make it along): no total is stated instead,
    # and a turn left with nothing it read is a refusal, not an answer of words.
    assert (status, kind) == ("refused", "refusal") and not figures, said
    statuses = seed.all(
        "SELECT s.status FROM agent.agent_step s JOIN agent.agent_run r ON r.id = s.run_id"
        " WHERE r.org_id = %s AND s.name = 'query_metric'",
        bank.org,
    )
    assert statuses and all(status != "ok" for (status,) in statuses)

"""C4 (13/12/2026): a question asked as filed, or as known at a time, is answered only from readings
that honour it, through the production handler with a scripted model.

Before: the api accepted knowledge_mode period_close but the agent read current data for it, and
in mode "at" only query_metric filtered by knowledge_at while explore_sql and the other tools read
today's rows, under a receipt that said knowledge_at."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest

from .conftest import Seed
from .test_answers import Agent, Bank, activate, answer_of, build, drain
from .test_answers import script as _agent
from .test_answers import step as _step
from .test_answers import warehouse as warehouse

pytestmark = [pytest.mark.integration]


def _bank(seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> Bank:  # noqa: F811
    bank = build(seed, warehouse, monkeypatch)
    activate(bank)
    return bank


def _filed(
    bank: Bank, value: str, reported: str | None = None, version: uuid.UUID | None = None
) -> uuid.UUID:
    """September 2026 closed and filed, NPL_RATIO computed at `value` (10 % on today's data), or
    reported by hand at `reported` with the controller's approval (BR-133)."""
    seed = bank.seed
    close = seed.row(
        "period.period_close",
        org_id=bank.org,
        data_space_id=bank.space,
        period_label="2026-09",
        business_date="2026-09-30",
        status="filed",
        closed_by=bank.user,
        closed_at="2026-10-02T09:00:00Z",
        snapshot_hash="1" * 64,
    )
    version = version or seed.one(
        "SELECT id FROM context.metric_version WHERE metric_id = %s AND version = 1", bank.npl
    )
    seed.row(
        "period.published_result",
        org_id=bank.org,
        period_close_id=close,
        metric_version_id=version,
        value=value,
        report_ref="BC-NPL",
        sha256="0" * 64,
        **(
            {
                "reported_value": reported,
                "manual_override": True,
                "override_reason": "Số báo cáo làm tròn theo mẫu",
                "approved_by": bank.user,
            }
            if reported
            else {}
        ),
    )
    return close


def _routes(seed: Seed, question: uuid.UUID) -> list[tuple[str, Any]]:
    return seed.all(  # type: ignore[return-value]
        "SELECT route, period_close_id FROM query.query_run"
        " WHERE caller_kind = 'question' AND caller_id = %s"
        # Not the reads of the asker's members (semantic/visible_members): those are live.
        " AND position('AS member' IN sql_executed) = 0 ORDER BY route",
        question,
    )


def _step_said(seed: Seed, question: uuid.UUID, tool: str) -> list[tuple[str, str]]:
    return seed.all(  # type: ignore[return-value]
        "SELECT s.status, s.summary FROM agent.agent_step s JOIN agent.agent_run r"
        " ON r.id = s.run_id WHERE r.trigger_ref = %s AND s.name = %s",
        f"question:{question}",
        tool,
    )


@pytest.mark.req("AC-10-01-01")
async def test_a_question_asked_as_filed_reads_the_filed_figure_and_not_the_source(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    close = _filed(bank, "9.5")
    # Worded without a period: no coverage probe reads the source before the step.
    text = "Tỷ lệ nợ xấu như đã nộp"
    _agent(monkeypatch, Agent({text: _step("query_metric", metric="NPL_RATIO", period="2026-09")}))
    q = bank.ask(text, knowledge_mode="period_close")
    await drain()
    status, kind, said, figures, _, _ = answer_of(seed, q)
    assert (status, kind) == ("answered", "data"), said
    assert [float(f["value"]) for f in figures] == [9.5]
    # One run, from the period close: the source was not asked for a current figure.
    assert _routes(seed, q) == [("period_snapshot", close)]
    as_of = seed.one("SELECT as_of FROM qa.question WHERE id = %s", q)
    assert as_of == datetime.date(2026, 9, 30)


@pytest.mark.req("AC-10-01-01")
async def test_a_period_not_closed_is_said_and_no_current_figure_stands_in(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    text = "Tỷ lệ nợ xấu như đã nộp"
    _agent(monkeypatch, Agent({text: _step("query_metric", metric="NPL_RATIO", period="2026-09")}))
    q = bank.ask(text, knowledge_mode="period_close")
    await drain()
    assert _routes(seed, q) == []
    said = _step_said(seed, q, "query_metric")
    assert said and all(s == "error" and "chốt" in (m or "") for s, m in said), said


async def test_a_filed_figure_is_not_given_to_an_asker_held_to_some_rows(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    _filed(bank, "9.5")
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Chỉ khối bán lẻ",
        kind="row",
        condition_expr="group_code = 1",
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=bank.user,
    )
    text = "Tỷ lệ nợ xấu như đã nộp"
    _agent(monkeypatch, Agent({text: _step("query_metric", metric="NPL_RATIO", period="2026-09")}))
    q = bank.ask(text, knowledge_mode="period_close")
    await drain()
    # The filed total is the whole bank's: it cannot be cut to the rows the asker may read.
    assert _routes(seed, q) == []
    said = _step_said(seed, q, "query_metric")
    assert said and all("phạm vi" in (m or "") for _, m in said), said


@pytest.mark.req("AC-10-01-05")
async def test_a_question_on_current_data_of_a_filed_period_has_both_figures(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    close = _filed(bank, "9.5")
    text = "Tỷ lệ nợ xấu"
    _agent(monkeypatch, Agent({text: _step("query_metric", metric="NPL_RATIO", period="2026-09")}))
    q = bank.ask(text)
    await drain()
    status, kind, said, figures, _, _ = answer_of(seed, q)
    assert (status, kind) == ("answered", "data"), said
    assert sorted(float(f["value"]) for f in figures) == [9.5, pytest.approx(10.0)]
    assert _routes(seed, q) == [("live", None), ("period_snapshot", close)]


async def test_a_tool_that_cannot_read_as_known_then_is_refused_before_it_reads(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    text = "Dư nợ từng chi nhánh"
    _agent(
        monkeypatch,
        Agent({text: _step("explore_sql", question=text, tables=["bank.loan"])}),
    )
    q = bank.ask(text, knowledge_mode="at", knowledge_at="2026-07-10T08:00:00Z")
    await drain()
    assert _routes(seed, q) == []
    said = _step_said(seed, q, "explore_sql")
    assert said and all(s == "error" and "không dùng được" in (m or "") for s, m in said), said


@pytest.mark.req("AC-10-01-01")
async def test_a_figure_reported_by_hand_and_approved_is_the_one_filed(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    _filed(bank, "9.5", reported="9.8")
    text = "Tỷ lệ nợ xấu như đã nộp"
    _agent(monkeypatch, Agent({text: _step("query_metric", metric="NPL_RATIO", period="2026-09")}))
    q = bank.ask(text, knowledge_mode="period_close")
    await drain()
    status, kind, said, figures, _, _ = answer_of(seed, q)
    assert (status, kind) == ("answered", "data"), said
    assert [float(f["value"]) for f in figures] == [9.8]


async def test_a_figure_filed_by_a_version_whose_tables_are_unknown_now_is_not_given(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Who may see a filed total is judged on the tables the filed version read, not the current
    version's: a version that no longer compiles names no tables, so its figure is refused."""
    bank = _bank(seed, warehouse, monkeypatch)
    owner = seed.one("SELECT owner_id FROM context.metric WHERE id = %s", bank.npl)
    older = seed.row(
        "context.metric_version",
        org_id=bank.org,
        metric_id=bank.npl,
        version=2,
        display_name="Tỷ lệ nợ xấu (cũ)",
        expression="no_xau_cu / du_no * 100",
        unit="%",
        period_semantics="end_of_period",
        status="superseded",
        certified_by=owner,
        certified_at="2026-01-01T00:00:00Z",
        valid_from="2026-01-01T00:00:00Z",
    )
    _filed(bank, "9.5", version=older)
    text = "Tỷ lệ nợ xấu như đã nộp"
    _agent(monkeypatch, Agent({text: _step("query_metric", metric="NPL_RATIO", period="2026-09")}))
    q = bank.ask(text, knowledge_mode="period_close")
    await drain()
    assert _routes(seed, q) == []
    said = _step_said(seed, q, "query_metric")
    assert said and all("phạm vi" in (m or "") for _, m in said), said

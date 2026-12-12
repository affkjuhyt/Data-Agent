"""AC-04-03-05: a certified metric whose column a schema change removed, with no column to replace
it, is broken; asking for it says so and why instead of the metric vanishing
(schema_changes.mark_versions_broken, semantic/loader.broken_metrics, tools/query.QueryMetric)."""

from __future__ import annotations

import datetime as dt
import types
import uuid
from typing import Any

import pytest

from libs.dataagent_db import scoped_session
from services.worker_agent import schema_changes
from services.worker_agent.agentic.tools.base import ToolContext
from services.worker_agent.agentic.tools.query import QueryMetric, QueryMetricArgs
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.semantic.loader import load

from .conftest import Seed
from .test_answers import build
from .test_answers import warehouse as warehouse

pytestmark = [pytest.mark.integration]


@pytest.mark.req("AC-04-03-05")
async def test_a_metric_broken_by_a_removed_column_says_it_cannot_run_and_why(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    # The loan table's balance column went, and no column was guessed to replace it.
    async with scoped_session(schema_changes.CONTEXT_ROLE, bank.org, bank.user) as session:
        broken = await schema_changes.mark_versions_broken(session, bank.loans, ["balance"])
    assert "NPL_RATIO" in broken
    status, reason = seed.one(  # type: ignore[misc]
        "SELECT v.status, v.broken_reason FROM context.metric_version v"
        " JOIN context.metric m ON m.id = v.metric_id WHERE m.code = 'NPL_RATIO'"
    )
    assert status == "broken" and "balance" in reason and "bank.loan" in reason
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        layer = await load(session, bank.space)
    assert layer.broken_metrics["NPL_RATIO"] == ("Tỷ lệ nợ xấu", reason)
    ctx = ToolContext(
        org_id=bank.org,
        space_id=bank.space,
        user_id=bank.user,
        question_id=uuid.uuid4(),
        question="Tỷ lệ nợ xấu tháng 9/2026?",
        today=dt.date(2026, 10, 1),
        as_of=None,
        purpose=None,
        layer=layer,
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ws=Workspace(),
        step_id="s1",
    )
    result = await QueryMetric().run(ctx, QueryMetricArgs(metric="NPL_RATIO", period="2026-09"))
    assert not result.ok
    assert "đang không chạy được" in result.observation and "balance" in result.observation

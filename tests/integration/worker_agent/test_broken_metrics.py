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
        " AND m.org_id = %s",
        bank.org,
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
    # An asker a policy keeps from the loan table is not told the metric exists, nor which of its
    # columns went: the broken metric reads to them as a metric they cannot see.
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Ẩn dư nợ thô",
        kind="column",
        columns=["balance"],
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=bank.user,
    )
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        hidden = await load(session, bank.space)
    assert "NPL_RATIO" not in hidden.broken_metrics
    ctx.layer = hidden
    result = await QueryMetric().run(ctx, QueryMetricArgs(metric="NPL_RATIO", period="2026-09"))
    assert not result.ok and "balance" not in result.observation
    assert "đang không chạy được" not in result.observation


async def test_a_column_a_scan_finds_renamed_keeps_its_label_and_its_masks(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Security review of 87c3619d: a renamed column is the same column; its personal-data label
    and the policies on it follow it to its new name."""
    import datetime

    from libs.dataagent_db.models import catalog

    bank = build(seed, warehouse, monkeypatch)
    for ordinal, (name, label) in enumerate((("branch_code", "account_no"), ("balance", None))):
        seed.row(
            "catalog.column_meta",
            org_id=bank.org,
            dataset_id=bank.loans,
            dataset_version=1,
            name=name,
            ordinal=ordinal,
            data_type="text" if name == "branch_code" else "numeric",
            normalized_type="string" if name == "branch_code" else "decimal",
            pii_label=label,
            pii_confirmed=label is not None,
        )
    policy = seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Che mã chi nhánh",
        kind="mask",
        columns=["branch_code"],
        mask_method="last4",
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
    )
    async with scoped_session(schema_changes.ROLE, bank.org, bank.user) as session:
        dataset = await session.get(catalog.Dataset, bank.loans)
        before = await schema_changes.current_columns(session, dataset)
        after = [
            {**c, "name": "branch_code_v2"} if c["name"] == "branch_code" else c for c in before
        ]
        d = schema_changes.diff(before, after)
        assert [(r["from"], r["to"]) for r in d.renames] == [("branch_code", "branch_code_v2")]
        await schema_changes.write_version(
            session,
            dataset,
            after,
            d,
            org_id=bank.org,
            by=bank.user,
            scan_run_id=None,
            proposal_id=uuid.uuid4(),
            now=datetime.datetime.now(datetime.UTC),
        )
    await schema_changes.cover_renamed_columns(
        bank.org, bank.loans, {"branch_code": "branch_code_v2"}, bank.user
    )
    assert (
        seed.one(
            "SELECT pii_label FROM catalog.column_meta WHERE dataset_id = %s"
            " AND name = 'branch_code_v2'",
            bank.loans,
        )
        == "account_no"
    )
    assert seed.one("SELECT columns FROM governance.access_policy WHERE id = %s", policy) == [
        "branch_code",
        "branch_code_v2",
    ]


def test_a_policy_names_columns_without_regard_to_case() -> None:
    """Security review of 5786a1f7: policies are applied without regard to case, so they are
    covered the same way."""
    renames = {"branch_code": "branch_code_v2"}
    assert schema_changes.covered(["BRANCH_CODE"], renames) == ["branch_code_v2"]
    assert schema_changes.covered(["branch_code", "Branch_Code_V2"], renames) == []
    assert schema_changes.covered(["balance"], renames) == []


@pytest.mark.req("AC-07-02-05")
async def test_an_active_example_reading_a_removed_column_goes_stale_and_leaves_the_context(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services.worker_agent.sqlgen.verified import active_examples

    bank = build(seed, warehouse, monkeypatch)

    def example(sql: str, status: str = "active") -> uuid.UUID:
        return seed.row(
            "context.example_query",
            org_id=bank.org,
            data_space_id=bank.space,
            question="Dư nợ theo chi nhánh",
            sql=sql,
            status=status,
            created_by=bank.user,
        )

    reads_balance = example("SELECT branch_code, sum(balance) FROM bank.loan GROUP BY 1")
    keeps = example("SELECT branch_code, count(*) FROM bank.loan GROUP BY 1")
    draft = example("SELECT count(*) FROM bank.loan", status="draft")
    async with scoped_session(schema_changes.CONTEXT_ROLE, bank.org, bank.user) as session:
        assert await schema_changes.mark_examples_stale(session, bank.loans, ["balance"]) == 1
    assert seed.one("SELECT status FROM context.example_query WHERE id = %s", reads_balance) == (
        "stale"
    )
    assert seed.one("SELECT status FROM context.example_query WHERE id = %s", keeps) == "active"
    # What the model is given: only active examples; the stale one and the draft are not there.
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        given = {row[0] for row in await active_examples(session, bank.space)}
    assert keeps in given and reads_balance not in given and draft not in given

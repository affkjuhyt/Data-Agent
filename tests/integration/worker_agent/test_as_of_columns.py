"""AC-04-03-06: a question about a period before a column was renamed is compiled against the
table version then in force, under the column's old name, by the version rows closed with
valid_to (never deleted) (semantic/loader._history, compiler._as_of)."""

from __future__ import annotations

import datetime
import json
from typing import Any

import pytest

from libs.dataagent_db import scoped_session
from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic.loader import load

from .conftest import Seed
from .test_answers import build
from .test_answers import warehouse as warehouse

pytestmark = [pytest.mark.integration]


async def _sql(bank: Any, period: c.Period) -> str:
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        layer = await load(session, bank.space)
    version = next(v for v in layer.versions.values() if v.metric_code == "NPL_RATIO")
    return c.compile_metric(c.Request(version, period=period), layer.layer, dialect="postgres").sql


@pytest.mark.req("AC-04-03-06")
async def test_a_period_before_a_rename_reads_the_old_version_under_the_old_column_name(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    # Until 05/10/2026 the loans were kept in loan_truoc_doi_ten, the balance in so_du; since
    # then the table renamed so_du to balance.
    seed.row(
        "catalog.dataset_version",
        org_id=bank.org,
        dataset_id=bank.loans,
        version=1,
        schema_hash="v1",
        change_kind="initial",
        valid_from="2026-01-01T00:00:00Z",
        valid_to="2026-10-05T00:00:00Z",
        physical_table="loan_truoc_doi_ten",
    )
    seed.row(
        "catalog.dataset_version",
        org_id=bank.org,
        dataset_id=bank.loans,
        version=2,
        schema_hash="v2",
        change_kind="reload",
        diff=json.dumps({"renamed": {"so_du": "balance"}}),
        valid_from="2026-10-05T00:00:00Z",
    )
    august = await _sql(bank, c.Period(datetime.date(2026, 8, 1), datetime.date(2026, 9, 1)))
    assert '"loan_truoc_doi_ten"' in august and '"so_du"' in august
    assert '"balance"' not in august
    # A period after the rename reads the table as it is.
    october = await _sql(bank, c.Period(datetime.date(2026, 10, 1), datetime.date(2026, 11, 1)))
    assert '"bank"."loan" AS t0' in october and "t0.balance" in october and "so_du" not in october
    # No version row was deleted: both are there, the earlier one closed.
    assert seed.all(
        "SELECT version, valid_to IS NOT NULL FROM catalog.dataset_version"
        " WHERE dataset_id = %s ORDER BY version",
        bank.loans,
    ) == [(1, True), (2, False)]

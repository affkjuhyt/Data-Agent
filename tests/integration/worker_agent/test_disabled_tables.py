"""AC-04-04-04 (BR-102): a table not enabled in the Data Space is not in the context the model is
given, and a query that reads it, a hand-written SQL tile's or a table tile's, is refused."""

from __future__ import annotations

from typing import Any

import pytest

from libs.contracts.v1.provider import ProviderRequest
from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog
from services.worker_agent import query_runs
from services.worker_agent.query.executor import ROLE as QUERY_ROLE
from services.worker_agent.query.executor import run_query
from services.worker_agent.questions import provider_registry, secrets
from services.worker_agent.sqlgen.schema import Schema, Tbl
from services.worker_agent.sqlgen.space import load_space, with_origins

from .conftest import Seed
from .test_answers import build
from .test_answers import warehouse as warehouse

pytestmark = [pytest.mark.integration]


async def _tables(bank: Any) -> set[str]:
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        space = await load_space(session, bank.space, bank.user)
    return {t.name for t in space.schema.tables}


async def _read_loans(bank: Any) -> Any:
    async with scoped_session(QUERY_ROLE, bank.org, bank.user) as session:
        dataset = await session.get(catalog.Dataset, bank.loans)
        source = await session.get(catalog.Source, dataset.source_id)
    return await run_query(
        org_id=bank.org,
        data_space_id=bank.space,
        principal_id=bank.user,
        caller_kind="ad_hoc",
        caller_id=bank.user,
        source=source,
        sql="SELECT branch_code, balance FROM bank.loan",
        secrets=secrets(),
    )


@pytest.mark.req("AC-04-04-04")
async def test_a_table_not_enabled_is_neither_shown_to_the_model_nor_read(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    for ordinal, (name, kind) in enumerate((("branch_code", "string"), ("balance", "decimal"))):
        seed.row(
            "catalog.column_meta",
            org_id=bank.org,
            dataset_id=bank.loans,
            dataset_version=1,
            name=name,
            ordinal=ordinal,
            data_type=kind,
            normalized_type=kind,
        )
    assert "loan" in await _tables(bank)
    assert (await _read_loans(bank)).ok
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE catalog.dataset SET enabled = false WHERE id = %s", (str(bank.loans),))
    # Not in the schema the model is given.
    assert "loan" not in await _tables(bank)
    # A hand-written SQL reading it is refused before the source.
    refused = await _read_loans(bank)
    assert not refused.ok and "not a dataset of this Data Space" in (refused.error or "")
    # A table tile on it is not built.
    async with scoped_session(QUERY_ROLE, bank.org, bank.user) as session:
        with pytest.raises(query_runs.Unbuildable, match="chưa được bật"):
            await query_runs.dataset_sql(session, bank.space, {"dataset_id": str(bank.loans)})


async def test_an_ingest_source_is_shown_to_the_model_by_its_loaded_copies_only(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A source in ingest mode is never queried in place: its scanned table would be a table the
    model may pick and the query then refuses; the copy loaded into the Data Space's schema is
    the one shown."""
    bank = build(seed, warehouse, monkeypatch)
    source = seed.one("SELECT source_id FROM catalog.dataset WHERE id = %s", bank.loans)
    copy = seed.row(
        "catalog.dataset",
        org_id=bank.org,
        data_space_id=bank.space,
        source_id=source,
        origin="source",
        schema_name=f"ws_{bank.space.hex}",
        table_name="ingest_loan_0a1b2c3d",
        enabled=True,
    )
    for dataset in (bank.loans, copy):
        seed.row(
            "catalog.column_meta",
            org_id=bank.org,
            dataset_id=dataset,
            dataset_version=1,
            name="balance",
            ordinal=0,
            data_type="decimal",
            normalized_type="decimal",
        )
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE catalog.source SET mode = 'ingest' WHERE id = %s", (str(source),))
    shown = await _tables(bank)
    assert "ingest_loan_0a1b2c3d" in shown
    assert "loan" not in shown

    # An archived source's copies are asked of no more.
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE catalog.source SET status = 'archived' WHERE id = %s", (str(source),))
    assert "ingest_loan_0a1b2c3d" not in await _tables(bank)


async def test_a_source_of_another_data_space_answers_only_for_its_tables_enabled_here(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    source = seed.one("SELECT source_id FROM catalog.dataset WHERE id = %s", bank.loans)
    home = seed.row(
        "org.data_space", org_id=bank.org, code="DS-KHO", name="Kho", steward_id=bank.user
    )

    def execute(sql: str, *params: object) -> None:
        with seed.conn.cursor() as cur:
            cur.execute(sql, [str(p) for p in params])

    async def read(table: str) -> Any:
        request = ProviderRequest(
            provider="relational",
            org_id=bank.org,
            data_space_id=bank.space,
            principal_id=bank.user,
            source_id=source,
            sql=f"SELECT count(*) FROM bank.{table}",
            caller_kind="question",
            caller_id=bank.user,
        )
        return await provider_registry().get("relational").execute(request)

    execute("UPDATE catalog.source SET data_space_id = %s WHERE id = %s", home, source)
    # The home Data Space holds branch; loan alone is assigned here.
    execute(
        "UPDATE catalog.dataset SET data_space_id = %s WHERE source_id = %s AND id <> %s",
        home,
        source,
        bank.loans,
    )
    assert (await read("loan")).error is None
    assert "not a dataset of this Data Space" in ((await read("branch")).error or "")

    # Another person's personal table admits nobody else.
    execute("UPDATE catalog.dataset SET scope = 'personal' WHERE id = %s", bank.loans)
    with pytest.raises(LookupError):
        await read("loan")
    execute(
        "UPDATE catalog.dataset SET scope = 'data_space', enabled = false WHERE id = %s", bank.loans
    )
    with pytest.raises(LookupError):
        await read("loan")


async def test_a_table_its_own_data_space_holds_under_a_policy_is_not_shown_in_another(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    source = seed.one("SELECT source_id FROM catalog.dataset WHERE id = %s", bank.loans)
    seed.row(
        "catalog.column_meta",
        org_id=bank.org,
        dataset_id=bank.loans,
        dataset_version=1,
        name="balance",
        ordinal=0,
        data_type="decimal",
        normalized_type="decimal",
    )
    home = seed.row(
        "org.data_space", org_id=bank.org, code="DS-KHO", name="Kho", steward_id=bank.user
    )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.source SET data_space_id = %s WHERE id = %s", (str(home), str(source))
        )
    at_home = seed.row(
        "catalog.dataset",
        org_id=bank.org,
        data_space_id=home,
        source_id=source,
        origin="source",
        schema_name="bank",
        table_name="loan",
        enabled=True,
    )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.dataset SET origin_dataset_id = %s WHERE id = %s",
            (str(at_home), str(bank.loans)),
        )
    assert "loan" in await _tables(bank)
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=home,
        dataset_id=at_home,
        name="Che mã chi nhánh",
        kind="mask",
        columns=["branch_code"],
        mask_method="last4",
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=bank.user,
    )
    assert "loan" not in await _tables(bank)


async def test_a_loaded_copy_knows_the_table_its_job_read(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    copy = Tbl(bank.loans, f"ws_{bank.space.hex}", "ingest_loan_0a1b", "Khoản vay", ())
    seed.row(
        "ingest.ingestion_job",
        org_id=bank.org,
        data_space_id=bank.space,
        source_id=seed.one("SELECT source_id FROM catalog.dataset WHERE id = %s", bank.loans),
        name="loan",
        mode="full",
        source_object="bank.loan",
        target_dataset_id=bank.loans,
        deleted_at="2026-12-30T08:00:00Z",
    )
    schema = await with_origins(Schema([copy]), bank.org, bank.user)
    assert schema.tables[0].loaded_from == "bank.loan"

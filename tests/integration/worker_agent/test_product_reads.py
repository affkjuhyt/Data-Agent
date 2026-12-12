"""AC-06-06-05: a Data Space that consumes another's published data product reads its table as
the provider keeps it: the provider's mask on the citizen ID still applies, and nothing the
consumer runs writes into it (query/scope.consumed_products)."""

from __future__ import annotations

import json
import uuid

import pytest

from libs.dataagent_db.models import catalog
from services.worker_agent.query.executor import QueryOutcome, run_query

from .conftest import Seed
from .test_executor import _source
from .test_executor import warehouse as warehouse

pytestmark = [pytest.mark.integration]


def _workspace_source(org: uuid.UUID, space: uuid.UUID) -> catalog.Source:
    return catalog.Source(
        id=uuid.uuid4(),
        org_id=org,
        data_space_id=space,
        name="Data Space workspace",
        kind="postgresql",
        host="unused",
        database_name="unused",
        conn_options={"schema": "workspace"},
        secret_ref="internal://workspace",
        mode="federated",
        status="active",
        max_concurrency=2,
        query_timeout_s=5,
    )


@pytest.mark.req("AC-06-06-05")
async def test_a_consumer_reads_a_product_under_the_providers_mask_and_cannot_write_it(
    seed: Seed,
    warehouse: dict[str, object],  # noqa: F811
) -> None:
    org, consumer, user, _, secrets = _source(seed, warehouse)
    provider = seed.row(
        "org.data_space", org_id=org, code="DS-KH", name="Khách hàng", steward_id=user
    )
    table = f"khach_hang_{uuid.uuid4().hex[:8]}"
    with seed.conn.cursor() as cur:
        cur.execute(f'CREATE TABLE workspace."{table}" (so_cccd text, du_no numeric)')
        cur.execute(f'GRANT SELECT ON workspace."{table}" TO svc_query')
        cur.execute(
            f'INSERT INTO workspace."{table}" VALUES (%s, %s), (%s, %s)',
            ("001099000123", 10, "079088000456", 20),
        )
    dataset = seed.row(
        "catalog.dataset",
        org_id=org,
        data_space_id=provider,
        origin="derived",
        schema_name="workspace",
        table_name=table,
        enabled=True,
    )
    for ordinal, name in enumerate(("so_cccd", "du_no"), 1):
        seed.row(
            "catalog.column_meta",
            org_id=org,
            dataset_id=dataset,
            dataset_version=1,
            name=name,
            ordinal=ordinal,
            data_type="text",
            normalized_type="string",
        )
    # The provider masks the citizen ID for everyone.
    seed.row(
        "governance.access_policy",
        org_id=org,
        data_space_id=provider,
        dataset_id=dataset,
        name="che CCCD",
        kind="mask",
        applies_to=json.dumps({}),
        columns=["so_cccd"],
        mask_method="last4",
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=user,
    )
    local = _workspace_source(org, consumer)
    sql = f'SELECT so_cccd, du_no FROM workspace."{table}" ORDER BY du_no'

    async def run(statement: str) -> QueryOutcome:
        return await run_query(
            org_id=org,
            data_space_id=consumer,
            principal_id=user,
            caller_kind="ad_hoc",
            caller_id=user,
            source=local,
            secrets=secrets,
            sql=statement,
        )

    # Not a product it consumes: the provider's table is not the consumer's to read.
    refused = await run(sql)
    assert not refused.ok and "not a dataset of this Data Space" in (refused.error or "")

    product = seed.row(
        "pipeline.data_product",
        org_id=org,
        data_space_id=provider,
        code="khach_hang",
        name="Khách hàng",
        dataset_id=dataset,
        contract=json.dumps({"columns": []}),
        consumers=[consumer],
        owner_id=user,
        approved_by=user,
        status="published",
    )
    read = await run(sql)
    assert read.ok, read.error
    # The provider's mask holds for the consumer: only the last four digits.
    assert read.rows == [["****0123", "10"], ["****0456", "20"]]

    # Nothing the consumer runs writes into the product.
    for statement in (
        f'UPDATE workspace."{table}" SET du_no = 0',
        f'DELETE FROM workspace."{table}"',
        f"INSERT INTO workspace.\"{table}\" VALUES ('x', 1)",
    ):
        out = await run(statement)
        assert not out.ok, statement
    assert seed.one(f'SELECT sum(du_no) FROM workspace."{table}"') == 30

    # A deprecated version is read only while the version published in its place still names
    # the consumer, and only until it retires.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE pipeline.data_product SET status = 'deprecated',"
            " retire_after = now() + interval '30 days' WHERE id = %s",
            (str(product),),
        )
    # Version 2 is published over another table; while it does not name the consumer, the old
    # version is not the consumer's to read.
    other = seed.row(
        "catalog.dataset",
        org_id=org,
        data_space_id=provider,
        origin="derived",
        schema_name="workspace",
        table_name=f"khach_hang_v2_{uuid.uuid4().hex[:8]}",
        enabled=True,
    )
    newer = seed.row(
        "pipeline.data_product",
        org_id=org,
        data_space_id=provider,
        code="khach_hang",
        name="Khách hàng",
        version=2,
        dataset_id=other,
        contract=json.dumps({"columns": []}),
        consumers=[],
        owner_id=user,
        approved_by=user,
        status="published",
    )
    assert not (await run(sql)).ok
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE pipeline.data_product SET consumers = %s::uuid[] WHERE id = %s",
            ([str(consumer)], str(newer)),
        )
    assert (await run(sql)).ok
    # Past its retire date, the old version is not served.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE pipeline.data_product SET retire_after = now() - interval '1 day',"
            " breaking_notice_at = now() - interval '40 days' WHERE id = %s",
            (str(product),),
        )
    assert not (await run(sql)).ok
    # A product no longer published is not read.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE pipeline.data_product SET status = 'retired' WHERE id IN (%s, %s)",
            (str(product), str(newer)),
        )
    gone = await run(sql)
    assert not gone.ok

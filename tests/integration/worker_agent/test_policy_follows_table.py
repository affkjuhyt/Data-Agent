"""A policy is the table's (N14, governance.policy_in_force): set in the Data Space of the table's
source it holds in every Data Space and on loaded copies, set elsewhere it holds there only."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

import psycopg2
import pytest
from sqlalchemy import select

from libs.dataagent_db import scoped_session, space_schema
from libs.dataagent_db.models import catalog
from libs.dataagent_db.outbox_relay import OutboxTableSource
from libs.dataagent_db.policies import PolicyInForce, blanks, policies_in_force
from services.worker_agent import policy_backtests, query_runs, questions, schema_changes
from services.worker_agent.main import run_once
from services.worker_agent.query.executor import run_query
from services.worker_agent.query.secrets import StaticReader

from . import test_answers
from .conftest import Seed
from .test_answers import PASSWORD, build

pytestmark = [pytest.mark.integration]

warehouse = test_answers.warehouse
PHONE = "0901234567"
SCAN = ["Số ĐT", "ten", "vung", "luong"]
COPY = ["so_dt", "ten", "vung", "luong"]


@pytest.fixture(scope="module")
def customers(ddl_server: dict[str, str], warehouse: dict[str, Any]) -> None:
    """A source table and what loading it writes: "Số ĐT" is so_dt in the copy."""
    conn = psycopg2.connect(ddl_server["dataagent"])
    conn.autocommit = True
    with conn.cursor() as cur:
        for table, names in (("khach", SCAN), ("khach_copy", COPY)):
            cur.execute(
                f'CREATE TABLE bank.{table} ("{names[0]}" text, ten text, vung text, luong int)'
            )
            cur.execute(
                f"INSERT INTO bank.{table} VALUES ('{PHONE}','An','Bắc',10), ('0987','Bình','Nam',20)"
            )
            cur.execute(f"GRANT SELECT ON bank.{table} TO loans_reader")
    conn.close()


@dataclass
class Shared:
    """One table read by four datasets: its scan and its copy, `home` and `here`."""

    seed: Seed
    org: uuid.UUID
    user: uuid.UUID
    source: uuid.UUID
    spaces: dict[str, uuid.UUID]
    datasets: dict[str, uuid.UUID]

    def policy(self, where: str, kind: str, **values: Any) -> uuid.UUID:
        active = {
            "status": "active",
            "simulated_at": "2026-12-30T08:00:00Z",
            "activated_at": "2026-12-30T09:00:00Z",
            "activated_by": self.user,
        }
        return self.seed.row(
            "governance.access_policy",
            org_id=self.org,
            data_space_id=self.spaces[where.split()[0]],
            dataset_id=self.datasets[where],
            name=f"{kind} {where}",
            kind=kind,
            **(
                {"applies_to": json.dumps({})}
                | ({} if values.get("status") == "draft" else active)
                | values
            ),
        )

    async def sql(
        self, space: str, sql: str, source: catalog.Source | None = None, limit: int = 100
    ) -> Any:
        async with scoped_session("svc_query", self.org, self.user) as session:
            source = source or await session.scalar(
                select(catalog.Source).where(catalog.Source.id == self.source)
            )
        assert source is not None
        return await run_query(
            org_id=self.org,
            data_space_id=self.spaces[space],
            principal_id=self.user,
            source=source,
            sql=sql,
            secrets=StaticReader(
                {source.secret_ref: {"user": "loans_reader", "password": PASSWORD}}
            ),
            caller_kind="ad_hoc",
            limit=limit,
            caller_id=uuid.uuid4(),
        )

    async def read(self, where: str) -> tuple[list[str], list[list[Any]]]:
        space, kind = where.split()
        table = "khach" if kind == "scan" else "khach_copy"
        out = await self.sql(space, f"SELECT * FROM bank.{table} ORDER BY ten")
        assert out.ok, out.error
        return [c["name"] for c in out.columns], out.rows


@pytest.fixture
def shared(
    seed: Seed, warehouse: dict[str, Any], customers: None, monkeypatch: pytest.MonkeyPatch
) -> Shared:
    bank = build(seed, warehouse, monkeypatch)
    source = seed.one("SELECT source_id FROM catalog.dataset WHERE id = %s", bank.loans)
    here = seed.row(
        "org.data_space", org_id=bank.org, code="DS-NHAN", name="Nhận", steward_id=bank.user
    )
    spaces = {"home": bank.space, "here": here}
    datasets: dict[str, uuid.UUID] = {}
    for where in ("home scan", "home copy", "here scan", "here copy"):
        space, kind = where.split()
        datasets[where] = seed.row(
            "catalog.dataset",
            org_id=bank.org,
            data_space_id=spaces[space],
            source_id=source,
            origin="source",
            schema_name="bank",
            table_name="khach" if kind == "scan" else "khach_copy",
            enabled=True,
            origin_dataset_id=datasets.get("home scan"),
        )
        for ordinal, name in enumerate(SCAN if kind == "scan" else COPY):
            seed.row(
                "catalog.column_meta",
                org_id=bank.org,
                dataset_id=datasets[where],
                dataset_version=1,
                name=name,
                ordinal=ordinal,
                data_type="text",
                normalized_type="string",
            )
    return Shared(seed, bank.org, bank.user, source, spaces, datasets)  # type: ignore[arg-type]


@pytest.mark.parametrize("where", ["home scan", "home copy", "here scan", "here copy"])
async def test_a_policy_holds_wherever_its_table_is_read(shared: Shared, where: str) -> None:
    phone = (SCAN if where.endswith("scan") else COPY)[0]
    shared.policy(where, "mask", columns=[phone], mask_method="last4")
    shared.policy(where, "column", columns=["luong"])
    shared.policy(where, "row", condition_expr="vung = 'Bắc'")
    for read in shared.datasets:
        names, rows = await shared.read(read)
        if where.startswith("home") or read.startswith("here"):
            assert names[1:] == ["ten", "vung"], read
            assert rows == [["****4567", "An", "Bắc"]], read
        else:
            assert (len(names), [r[0] for r in rows]) == (4, [PHONE, "0987"]), read


async def test_one_query_over_a_table_and_its_copy_masks_both(shared: Shared) -> None:
    policy = shared.policy("home scan", "mask", columns=["Số ĐT"], mask_method="last4")
    out = await shared.sql(
        "here",
        'SELECT s."Số ĐT" AS a, c.so_dt AS b FROM bank.khach s'
        " JOIN bank.khach_copy c ON c.ten = s.ten WHERE s.ten = 'An'",
    )
    assert out.ok, out.error
    assert out.rows == [["****4567", "****4567"]]
    assert shared.seed.one(
        "SELECT policies_applied::text[] FROM query.query_run WHERE id = %s", out.query_run_id
    ) == [str(policy)]


async def test_the_source_data_spaces_mask_wins_and_two_in_one_data_space_are_refused(
    shared: Shared,
) -> None:
    shared.policy("here copy", "mask", columns=["so_dt"], mask_method="null")
    assert [r[0] for r in (await shared.read("here scan"))[1]] == [None, None]
    shared.policy("home scan", "mask", columns=["Số ĐT"], mask_method="last4")
    assert (await shared.read("here scan"))[1][0][0] == "****4567"
    shared.policy("home copy", "mask", columns=["so_dt"], mask_method="hash")
    refused = await shared.sql("here", "SELECT ten FROM bank.khach")
    assert "conflicting masks" in (refused.error or "")


async def test_a_renamed_column_is_covered_by_the_policies_of_every_data_space(
    shared: Shared,
) -> None:
    root = shared.policy("home scan", "mask", columns=["Số ĐT"], mask_method="last4")
    local = shared.policy("here copy", "column", columns=["so_dt"])
    unrelated = shared.policy("here copy", "column", columns=["luong"])
    await schema_changes.cover_renamed_columns(
        shared.org, shared.datasets["home scan"], {"Số ĐT": "Điện thoại"}, shared.user
    )
    columns = {
        i: shared.seed.one("SELECT columns FROM governance.access_policy WHERE id = %s", i)
        for i in (root, local, unrelated)
    }
    assert columns == {
        root: ["Số ĐT", "Điện thoại"],
        local: ["so_dt", "Điện thoại"],
        unrelated: ["luong"],
    }


async def test_a_column_no_scan_has_seen_is_withheld_while_its_table_has_a_policy(
    shared: Shared,
) -> None:
    copy = shared.datasets["here copy"]

    def seen_by_a_scan(seen: bool) -> None:
        with shared.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE catalog.column_meta SET dataset_version = 2, pii_evidence = %s"
                " WHERE dataset_id = %s"
                " AND name = 'luong'",
                (None if seen else json.dumps({"awaiting_scan": True}), str(copy)),
            )

    seen_by_a_scan(False)
    assert [r[3] for r in (await shared.read("here copy"))[1]] == [10, 20]
    # Two methods on the table: the unscanned column takes neither, so they do not conflict on it.
    shared.policy("home scan", "mask", columns=["Số ĐT"], mask_method="last4")
    shared.policy("home scan", "mask", columns=["ten"], mask_method="partial")
    assert (await shared.read("here copy"))[1][0] == ["****4567", "An***", "Bắc", None]
    assert (await shared.read("here scan"))[1][0][3] == 10
    async with scoped_session("svc_query", shared.org, shared.user) as session:
        for _ in range(2):  # an agent and its owner are read in one session
            held = await policies_in_force(session, PolicyInForce.dataset_id == copy)
            assert len(held) == 2 and all(blanks(p, "luong") for p in held)
    # Naming the column for someone else leaves it blank for this reader; for them, it decides.
    someone = {"user_ids": [str(uuid.uuid4())]}
    shared.policy("here copy", "column", columns=["luong"], applies_to=json.dumps(someone))
    assert (await shared.read("here copy"))[1][0][3] is None
    shared.policy("here copy", "mask", columns=["luong"], mask_method="last4")
    assert (await shared.read("here copy"))[1][0][3] == "****10"
    shared.policy("home scan", "column", columns=["vung"])
    assert "luong" not in (await shared.read("here copy"))[0]
    seen_by_a_scan(True)
    assert "luong" in (await shared.read("here copy"))[0]


async def test_a_backtest_counts_the_runs_of_every_data_space_and_of_the_copies(
    shared: Shared,
) -> None:
    here = shared.spaces["here"]
    schema = space_schema.schema_for(here)
    with shared.seed.conn.cursor() as cur:
        cur.execute(f"CREATE SCHEMA {schema}")
        cur.execute(f"CREATE TABLE {schema}.khach_copy AS SELECT * FROM bank.khach_copy")
        cur.execute(f"GRANT USAGE ON SCHEMA {schema} TO svc_query")
        cur.execute(f"GRANT SELECT ON {schema}.khach_copy TO svc_query")
        cur.execute(
            "UPDATE catalog.dataset SET schema_name = %s WHERE id = %s",
            (schema, str(shared.datasets["here copy"])),
        )
    workspace = questions._internal_workspace_source(here, shared.org)
    async with scoped_session("svc_query", shared.org, shared.user) as session:
        for table, source_id in (
            (f"{schema}.khach_copy", workspace.id),
            ("bank.khach", shared.source),
        ):
            found = await query_runs.sql_source(session, here, f"SELECT 1 FROM {table}")
            assert str(found.id) == str(source_id)
    for space, sql, source in (
        ("home", 'SELECT "Số ĐT" FROM bank.khach', None),
        ("here", 'SELECT "Số ĐT" FROM bank.khach', None),
        ("here", f"SELECT so_dt AS x FROM {schema}.khach_copy", workspace),
        ("here", f"SELECT ten, luong FROM {schema}.khach_copy", workspace),
    ):
        # Cut at one row of two: the replay reads one more, as the run did.
        out = await shared.sql(space, sql, source, limit=1)
        assert out.ok, out.error

    async def backtest(policy: uuid.UUID) -> Any:
        test = shared.seed.row(
            "governance.policy_backtest",
            org_id=shared.org,
            policy_kind="access",
            policy_id=policy,
            window_from="2020-01-01T00:00:00Z",
            window_to="2100-01-01T00:00:00Z",
        )
        shared.seed.row(
            "governance.outbox",
            org_id=shared.org,
            aggregate_type="policy_backtest",
            aggregate_id=test,
            event_type=policy_backtests.EVENT_TYPE,
            payload=json.dumps({"backtest_id": str(test), "requested_by": str(shared.user)}),
        )
        events = OutboxTableSource(
            schema="governance", event_types=frozenset(policy_backtests.HANDLERS)
        )
        assert await run_once(events, policy_backtests.HANDLERS) == 1
        return shared.seed.one(
            "SELECT ARRAY[matched_count, changed_result_count, blocked_count]"
            " FROM governance.policy_backtest WHERE id = %s",
            test,
        )

    mask = {"columns": ["Số ĐT"], "mask_method": "last4", "status": "draft"}
    # The copy's names and salaries stay as they were: a replay is hashed as the run was.
    assert await backtest(shared.policy("home scan", "mask", **mask)) == [4, 3, 0]
    # Set in the receiving Data Space, it is not the source Data Space's.
    assert await backtest(shared.policy("here scan", "mask", **mask)) == [3, 2, 0]
    # An active policy already lists the table's columns in what ran.
    shared.policy("home scan", "mask", columns=["ten"], mask_method="partial")
    out = await shared.sql("home", "SELECT vung FROM bank.khach", limit=1)
    assert out.ok, out.error
    hide = {"columns": ["luong"], "status": "draft"}
    assert await backtest(shared.policy("home scan", "column", **hide)) == [5, 1, 0]
    # Every run was a person's own.
    for actor, counts in (("agent", [0, 0, 0]), ("person", [5, 3, 0])):
        only = {"applies_to": json.dumps({"actors": [actor]})}
        assert await backtest(shared.policy("home scan", "mask", **mask, **only)) == counts
    rows = {"condition_expr": "vung = 'Nam'", "status": "draft"}
    assert await backtest(shared.policy("home scan", "row", **rows)) == [5, 5, 0]


async def test_a_condition_the_copys_dialect_cannot_read_refuses_the_query(shared: Shared) -> None:
    shared.policy("home scan", "row", condition_expr="`vung` = 'Bắc'")
    refused = await shared.sql("here", "SELECT ten FROM bank.khach_copy")
    assert refused.denied and not refused.rows


async def test_another_organisation_sees_none_of_them(shared: Shared) -> None:
    shared.policy("home scan", "column", columns=["luong"])
    seen = select(PolicyInForce.dataset_id)
    async with scoped_session("svc_query", shared.org, shared.user) as session:
        assert set(await session.scalars(seen)) == set(shared.datasets.values())
    other = shared.seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Khác")
    async with scoped_session("svc_query", other, shared.user) as session:
        assert not (await session.scalars(seen)).all()

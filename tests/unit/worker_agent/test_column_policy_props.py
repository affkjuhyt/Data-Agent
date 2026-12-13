"""A hidden or masked column never reaches a result, whatever shape the SQL takes
(query/scope.rewrite_column_policies). Security reviews found it past a check on result names
through a rename, an expression, a whole-row reference, a UNION, a CTE and a column alias list;
the rewrite now masks the table where it is read.

Queries are drawn from those shapes over bank.customer, whose salary is hidden and whose
id_number is masked; each is rewritten, run on DuckDB over rows whose secret values are marked,
and the property is that a query the rewrite lets through, and that runs, returns no secret."""

from __future__ import annotations

import uuid
from typing import Any

import duckdb
import pytest
import sqlglot
from hypothesis import example, given, settings
from hypothesis import strategies as st

from libs.dataagent_db.models import catalog, governance
from services.worker_agent.query.scope import OutOfScope, rewrite_column_policies

pytestmark = [pytest.mark.unit]

SOURCE = catalog.Source(id=uuid.uuid4(), kind="postgresql", conn_options={"schema": "bank"})
CUSTOMERS = catalog.Dataset(id=uuid.uuid4(), schema_name="bank", table_name="customer")
COLUMNS = {CUSTOMERS.id: ["id", "name", "id_number", "salary"]}
POLICIES = [
    governance.AccessPolicy(
        id=uuid.uuid4(),
        dataset_id=CUSTOMERS.id,
        name="mask",
        kind="mask",
        columns=["id_number"],
        mask_method="hash",
        status="active",
    ),
    governance.AccessPolicy(
        id=uuid.uuid4(),
        dataset_id=CUSTOMERS.id,
        name="hide",
        kind="column",
        columns=["salary"],
        status="active",
    ),
]
SECRETS = ["IDN-SECRET-1", "IDN-SECRET-2", "987654321", "876543219"]

# The ways the reviews reached a column: plain, renamed, inside an expression, as a whole row,
# behind a CTE, a subquery, a UNION, a self join, an alias list, in WHERE and ORDER BY.
PROJECTIONS = [
    "*",
    "c.*",
    "c.id_number",
    "c.salary",
    "c.id_number AS x",
    "upper(c.id_number) AS x",
    "c.salary + 0 AS x",
    "CAST(c.salary AS TEXT) AS x",
    "row_to_json(c) AS x",
    "c.name",
    "count(*) AS n",
]
FROMS = [
    "bank.customer AS c",
    "bank.customer c",
    "bank.CUSTOMER AS c",
    '"bank"."customer" AS c',
    "(SELECT * FROM bank.customer) AS c",
    "bank.customer AS c JOIN bank.customer AS d ON c.id = d.id",
    "(SELECT id, name, id_number, salary FROM bank.customer) AS c",
]
TAILS = [
    "",
    " WHERE c.salary > 0",
    " WHERE c.id_number LIKE 'IDN%'",
    " ORDER BY c.salary",
]


@st.composite
def queries(draw: st.DrawFn) -> str:
    select = f"SELECT {draw(st.sampled_from(PROJECTIONS))} FROM {draw(st.sampled_from(FROMS))}"
    tail = "" if "count(*)" in select else draw(st.sampled_from(TAILS))
    query = select + tail
    wrap = draw(st.integers(0, 3))
    if wrap == 1:
        return f"WITH w AS ({query}) SELECT * FROM w"
    if wrap == 2:
        return f"SELECT * FROM ({query}) AS s"
    if wrap == 3 and "count(*)" not in select and draw(st.booleans()):
        return f"{query} UNION ALL {query}"
    return query


@pytest.fixture(scope="module")
def db() -> Any:
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE SCHEMA bank")
    conn.execute(
        "CREATE TABLE bank.customer (id INTEGER, name TEXT, id_number TEXT, salary BIGINT)"
    )
    conn.execute(
        "INSERT INTO bank.customer VALUES"
        " (1, 'An', 'IDN-SECRET-1', 987654321), (2, 'Bình', 'IDN-SECRET-2', 876543219)"
    )
    yield conn
    conn.close()


@settings(max_examples=300, deadline=None)
@given(sql=queries())
@example(sql="SELECT row_to_json(c) AS x FROM bank.customer AS c")
@example(sql="WITH w AS (SELECT c.id_number AS x FROM bank.customer AS c) SELECT * FROM w")
def test_no_query_the_rewrite_lets_through_returns_a_hidden_or_masked_value(
    db: Any, sql: str
) -> None:
    try:
        rewritten = rewrite_column_policies(
            sql,
            dialect="postgres",
            policies=POLICIES,
            datasets=[CUSTOMERS],
            source=SOURCE,
            columns=COLUMNS,
        )
    except OutOfScope:
        return
    on_duck = sqlglot.transpile(rewritten, read="postgres", write="duckdb")[0]
    try:
        rows = db.execute(on_duck).fetchall()
    except duckdb.Error:
        # A reference to a hidden column fails to run: nothing is returned.
        return
    returned = " ".join(str(cell) for row in rows for cell in row)
    assert not any(secret in returned for secret in SECRETS), (sql, rewritten, rows)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM bank.customer AS c",
        "SELECT c.id_number AS x FROM bank.customer AS c",
        "WITH w AS (SELECT * FROM bank.customer AS c) SELECT * FROM w",
    ],
)
def test_the_masked_table_runs_so_the_property_is_not_vacuous(db: Any, sql: str) -> None:
    """The property returns early on a query that does not run; these do, on DuckDB, and show the
    customers without their secrets."""
    rewritten = rewrite_column_policies(
        sql,
        dialect="postgres",
        policies=POLICIES,
        datasets=[CUSTOMERS],
        source=SOURCE,
        columns=COLUMNS,
    )
    rows = db.execute(sqlglot.transpile(rewritten, read="postgres", write="duckdb")[0]).fetchall()
    assert len(rows) == 2
    assert not any(secret in " ".join(map(str, row)) for row in rows for secret in SECRETS)

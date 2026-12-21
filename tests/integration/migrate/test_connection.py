"""catalog.connection and the copy a source keeps of it (v3_0102)."""

from __future__ import annotations

import uuid

import psycopg2
import pytest

from tests.integration.migrate._ddl import new_id, new_org, one
from tests.integration.migrate.test_alembic import _alembic, _db, _fresh, _one, admin  # noqa: F401
from tests.integration.migrate.test_core import ins

pytestmark = pytest.mark.integration


def test_a_source_always_holds_its_connections_address(db):
    org, space = new_org(db), new_id()
    connection = ins(
        db, "catalog.connection", org, data_space_id=space, name="C", kind="mysql", host="a"
    )
    source = ins(
        db, "catalog.source", org, data_space_id=space, name="S", connection_id=str(connection)
    )
    host = "SELECT kind || ':' || host FROM catalog.source WHERE id = %s"
    assert one(db, host, (str(source),)) == "mysql:a"
    with db.cursor() as cur:
        cur.execute("UPDATE catalog.source SET host = 'x' WHERE id = %s", (str(source),))
        assert one(db, host, (str(source),)) == "mysql:a"
        cur.execute("UPDATE catalog.connection SET host = 'b' WHERE id = %s", (str(connection),))
    assert one(db, host, (str(source),)) == "mysql:b"


def test_each_live_database_source_gets_a_connection_of_its_own_id(admin):  # noqa: F811
    _fresh(admin, "chain_conn", "chain_conn_audit")
    db = _db(admin, "chain_conn")
    _alembic(db, "upgrade", "head")
    org, space = str(uuid.uuid4()), str(uuid.uuid4())
    failed = '{"checks": [{"ok": false, "blocking": true}]}'
    rows = {
        "tested": ("mysql", "now()", "null", "null"),
        "refused": ("mysql", "now()", f"'{failed}'", "null"),
        "new": ("postgresql", "null", "null", "null"),
        "deleted": ("mysql", "null", "null", "now()"),
        "rest": ("rest_api", "null", "null", "null"),
    }
    ids = {name: str(uuid.uuid4()) for name in rows}
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        for name, (kind, checked, last_test, deleted) in rows.items():
            cur.execute(
                "INSERT INTO catalog.source (id, org_id, data_space_id, name, kind, mode, host,"
                " secret_ref, status_reason, last_checked_at, last_test, deleted_at)"
                " VALUES (%s, %s, %s, %s, %s,"
                f" 'ingest', 'h', 'secret/x', 'why', {checked}, {last_test}, {deleted})",
                (ids[name], org, space, name, kind),
            )
    conn.close()
    found = "SELECT string_agg(name || ':' || status, ',' ORDER BY name) FROM catalog.connection"
    # What a source says of its freshness is not the connection's.
    reasons = "SELECT string_agg(name, ',') FROM catalog.connection WHERE status_reason = 'why'"
    _alembic(db, "downgrade", "v3_0101")
    assert _one(db, "SELECT to_regclass('catalog.connection')") is None
    for _ in range(2):  # the second time over the rows of the first
        _alembic(db, "upgrade", "head")
        assert _one(db, found) == "new:untested,refused:failed,tested:ok"
        assert _one(db, reasons) == "refused"
        assert _one(db, "SELECT count(*) FROM catalog.source WHERE connection_id = id") == 3
        _alembic(db, "stamp", "v3_0101")

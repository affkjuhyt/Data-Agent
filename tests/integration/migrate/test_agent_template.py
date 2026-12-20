"""agent.agent_template and agent.agent_run.goal, the unsaved goal of a test run (v3_0096)."""

from __future__ import annotations

import psycopg2
import pytest
from psycopg2.extras import Json

from tests.integration.migrate._ddl import as_role, new_id, new_org, one
from tests.integration.migrate.test_alembic import _alembic, _db, _fresh, _one, admin  # noqa: F401
from tests.integration.migrate.test_core import CHECK, _agent, ins, refused

pytestmark = pytest.mark.integration

SHAPE = (
    "SELECT string_agg(column_name || ' ' || data_type || ' ' || is_nullable || ' '"
    " || coalesce(column_default, ''), ', ' ORDER BY column_name) FROM information_schema.columns"
    " WHERE table_schema = 'agent' AND table_name = '{table}'"
    " AND ('{column}' = '' OR column_name = '{column}')"
)
CONSTRAINTS = (
    "SELECT string_agg(conname || ' ' || pg_get_constraintdef(oid), ' | ' ORDER BY conname)"
    " FROM pg_constraint WHERE conrelid = '{table}'::regclass AND contype = 'c'"
)
INDEXES = (
    "SELECT string_agg(indexdef, ' | ' ORDER BY indexname) FROM pg_indexes"
    " WHERE schemaname = 'agent' AND tablename = 'agent_template'"
)


def _template(db, org, **kw):
    return ins(
        db,
        "agent.agent_template",
        org,
        name="Mẫu",
        kind="analysis",
        config=Json({"goal": "x"}),
        **kw,
    )


def test_v3_0096_matches_fresh_install(admin, ddl_server):  # noqa: F811
    _fresh(admin, "chain_template", "chain_template_audit")
    db = _db(admin, "chain_template")
    _alembic(db, "upgrade", "v3_0095")
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        # the chain starts from today's baseline; take both away as a v3_0095 cluster has them
        cur.execute("DROP TABLE agent.agent_template")
        cur.execute("ALTER TABLE agent.agent_run DROP COLUMN goal")
    conn.close()
    _alembic(db, "upgrade", "head")
    fresh = ddl_server["dataagent"]
    for query in (
        SHAPE.format(table="agent_template", column=""),
        SHAPE.format(table="agent_run", column="goal"),
        CONSTRAINTS.format(table="agent.agent_template"),
        CONSTRAINTS.format(table="agent.agent_run"),
        INDEXES,
        "SELECT string_agg(policyname || ' ' || coalesce(qual, ''), ' | ') FROM pg_policies"
        " WHERE tablename = 'agent_template'",
        "SELECT string_agg(grantee || ' ' || privilege_type, ',' ORDER BY grantee, privilege_type)"
        " FROM information_schema.role_table_grants WHERE table_name = 'agent_template'",
        "SELECT col_description('agent.agent_run'::regclass, attnum) FROM pg_attribute"
        " WHERE attrelid = 'agent.agent_run'::regclass AND attname = 'goal'",
    ):
        assert _one(db, query) == _one(fresh, query), query
    assert _one(db, "SELECT count(*) FROM agent.agent_template") == 0
    _alembic(db, "downgrade", "v3_0095")
    assert _one(db, "SELECT to_regclass('agent.agent_template') IS NULL") is True
    assert (
        _one(
            db,
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'agent'"
            " AND table_name = 'agent_run' AND column_name = 'goal'",
        )
        == 0
    )


def test_agent_template_refuses_data_scope(db):
    org = new_org(db)
    refused(
        db,
        "agent.agent_template",
        org,
        name="Mẫu",
        kind="analysis",
        config=Json({"goal": "x", "data_scope": {}}),
    )
    refused(db, "agent.agent_template", org, name="Mẫu", kind="other", config=Json({}))
    refused(
        db, "agent.agent_template", org, name="Mẫu", kind="analysis", config=Json({}), use_count=-1
    )
    row = _template(db, org)
    assert one(db, "SELECT use_count FROM agent.agent_template WHERE id = %s", (str(row),)) == 0


def test_agent_run_goal_only_on_test_runs(db):
    org = new_org(db)
    agent = _agent(db, org)
    refused(db, "agent.agent_run", org, sqlstate=CHECK, **_run_columns(agent, goal="x"))
    ins(db, "agent.agent_run", org, **_run_columns(agent, goal="x", is_test=True))
    ins(db, "agent.agent_run", org, **_run_columns(agent))


def _run_columns(agent, **kw) -> dict:
    return {
        "agent_id": agent,
        "config_version": 1,
        "data_space_id": new_id(),
        "trigger_kind": "manual",
        **kw,
    }


def test_agent_template_org_isolation(db):
    mine, theirs = new_org(db), new_org(db)
    _template(db, theirs)
    mine_row = _template(db, mine)
    as_role(db, "svc_agent", mine)
    assert one(db, "SELECT count(*) FROM agent.agent_template") == 1
    assert one(db, "SELECT count(*) FROM agent.agent_template WHERE id = %s", (str(mine_row),)) == 1

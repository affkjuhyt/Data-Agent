"""agent.agent_def.suggested_questions and qa.question.agent_id + agent_config_version (v3_0098)."""

from __future__ import annotations

import psycopg2
import pytest
from psycopg2.extras import Json

from tests.integration.migrate._ddl import new_id, new_org, one
from tests.integration.migrate.test_alembic import _alembic, _db, _fresh, _one, admin  # noqa: F401
from tests.integration.migrate.test_core import _agent, ins, refused

pytestmark = pytest.mark.integration


def test_suggested_questions_default_empty_array_and_must_be_array(db):
    org = new_org(db)
    agent = _agent(db, org)
    got = one(db, "SELECT suggested_questions FROM agent.agent_def WHERE id = %s", (str(agent),))
    assert got == []
    refused(
        db,
        "agent.agent_def",
        org,
        data_space_id=new_id(),
        code=f"a-{new_id().hex[:8]}",
        name="Agent",
        kind="analysis",
        owner_user_id=new_id(),
        account_user_id=new_id(),
        suggested_questions=Json({"a": 1}),
    )


def test_question_agent_columns_null_together(db):
    org = new_org(db)
    conv = ins(db, "qa.conversation", org, data_space_id=new_id(), user_id=new_id())
    ins(db, "qa.question", org, conversation_id=conv, seq=1, text="?")
    ins(
        db,
        "qa.question",
        org,
        conversation_id=conv,
        seq=2,
        text="?",
        agent_id=new_id(),
        agent_config_version=3,
    )
    refused(db, "qa.question", org, conversation_id=conv, seq=3, text="?", agent_id=new_id())
    refused(db, "qa.question", org, conversation_id=conv, seq=4, text="?", agent_config_version=3)


def test_v3_0098_upgrade_and_downgrade(admin):  # noqa: F811
    _fresh(admin, "chain_ask_agent", "chain_ask_agent_audit")
    db = _db(admin, "chain_ask_agent")
    _alembic(db, "upgrade", "v3_0097")
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        # the chain starts from today's baseline; take the columns away as a v3_0097 cluster has them
        cur.execute(
            "ALTER TABLE agent.agent_def DROP COLUMN suggested_questions;"
            " ALTER TABLE qa.question DROP COLUMN agent_id, DROP COLUMN agent_config_version"
        )
    conn.close()
    _alembic(db, "upgrade", "v3_0098")
    columns = (
        "SELECT count(*) FROM information_schema.columns WHERE (table_schema, table_name, column_name)"
        " IN (('agent','agent_def','suggested_questions'), ('qa','question','agent_id'),"
        " ('qa','question','agent_config_version'))"
    )
    assert _one(db, columns) == 3
    names = (
        "SELECT count(*) FROM pg_constraint WHERE conname IN"
        " ('agent_def_suggested_questions_check', 'question_check1')"
    )
    assert _one(db, names) == 2
    _alembic(db, "downgrade", "v3_0097")
    assert _one(db, columns) == 0

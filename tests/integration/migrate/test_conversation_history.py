"""qa.conversation for the chat history: pinned_at, a required last_question_at, the live-rows index (v3_0090)."""

from __future__ import annotations

import uuid

import psycopg2
import pytest

from tests.integration.migrate._ddl import new_id, new_org, one
from tests.integration.migrate.test_alembic import _alembic, _db, _fresh, _one, admin  # noqa: F401
from tests.integration.migrate.test_core import NOT_NULL, ins, refused

pytestmark = pytest.mark.integration

HISTORY_INDEX = "conversation_user_id_data_space_id_last_question_at_i_idx"


def test_a_conversation_without_last_question_at_gets_its_created_at(admin):  # noqa: F811
    _fresh(admin, "chain_history", "chain_history_audit")
    db = _db(admin, "chain_history")
    _alembic(db, "upgrade", "v3_0089")
    conversation = str(uuid.uuid4())
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        # the chain starts from today's baseline; put the column back as a v3_0089 cluster has it
        cur.execute(
            "ALTER TABLE qa.conversation ALTER COLUMN last_question_at DROP NOT NULL,"
            " ALTER COLUMN last_question_at DROP DEFAULT"
        )
        cur.execute(
            "INSERT INTO qa.conversation (id, org_id, data_space_id, user_id, created_at)"
            " VALUES (%s, %s, %s, %s, '2026-01-02T03:04:05Z')",
            (conversation, *(str(uuid.uuid4()) for _ in range(3))),
        )
        cur.execute("SELECT last_question_at IS NULL FROM qa.conversation")
        assert cur.fetchone()[0]
    conn.close()
    _alembic(db, "upgrade", "v3_0090")
    row = _one(
        db,
        f"SELECT last_question_at = created_at FROM qa.conversation WHERE id = '{conversation}'",
    )
    assert row is True


def test_last_question_at_is_required_and_defaults_to_now(db):
    org = new_org(db)
    conversation = ins(db, "qa.conversation", org, data_space_id=new_id(), user_id=new_id())
    assert one(
        db,
        "SELECT last_question_at IS NOT NULL AND pinned_at IS NULL FROM qa.conversation"
        " WHERE id = %s",
        (str(conversation),),
    )
    refused(
        db,
        "qa.conversation",
        org,
        NOT_NULL,
        data_space_id=new_id(),
        user_id=new_id(),
        last_question_at=None,
    )


def test_the_history_index_is_partial_on_live_rows(db):
    definition = one(
        db,
        "SELECT indexdef FROM pg_indexes WHERE schemaname = 'qa' AND indexname = %s",
        (HISTORY_INDEX,),
    )
    assert "(user_id, data_space_id, last_question_at DESC, id)" in definition
    assert "WHERE (deleted_at IS NULL)" in definition
    assert (
        one(
            db,
            "SELECT count(*) FROM pg_indexes WHERE schemaname = 'qa'"
            " AND indexname = 'conversation_user_id_last_question_at_idx'",
        )
        == 0
    )

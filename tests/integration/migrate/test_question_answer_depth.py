"""qa.question.answer_depth, the asker's Nhanh or Kỹ (v3_0095)."""

from __future__ import annotations

import uuid

import psycopg2
import pytest

from tests.integration.migrate._ddl import new_id, new_org, one
from tests.integration.migrate.test_alembic import _alembic, _db, _fresh, _one, admin  # noqa: F401
from tests.integration.migrate.test_core import ins, refused

pytestmark = pytest.mark.integration


def test_a_question_is_fast_unless_asked_with_care(db):
    org = new_org(db)
    conv = ins(db, "qa.conversation", org, data_space_id=new_id(), user_id=new_id())
    plain = ins(db, "qa.question", org, conversation_id=conv, seq=1, text="?")
    assert one(db, "SELECT answer_depth FROM qa.question WHERE id = %s", (str(plain),)) == "fast"
    ins(db, "qa.question", org, conversation_id=conv, seq=2, text="?", answer_depth="careful")
    refused(db, "qa.question", org, conversation_id=conv, seq=3, text="?", answer_depth="deep")


def test_questions_asked_before_are_fast_but_reports_and_downgrade_drops_it(admin):  # noqa: F811
    _fresh(admin, "chain_depth", "chain_depth_audit")
    db = _db(admin, "chain_depth")
    _alembic(db, "upgrade", "v3_0093")
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        # the chain starts from today's baseline; take the column away as a v3_0093 cluster has it
        cur.execute("ALTER TABLE qa.question DROP COLUMN answer_depth")
        conversation, question, report = (str(uuid.uuid4()) for _ in range(3))
        cur.execute(
            "INSERT INTO qa.conversation (id, org_id, data_space_id, user_id)"
            " VALUES (%s, %s, %s, %s)",
            (conversation, *(str(uuid.uuid4()) for _ in range(3))),
        )
        for seq, (row, purpose) in enumerate(((question, None), (report, "deep")), start=1):
            cur.execute(
                "INSERT INTO qa.question (id, org_id, conversation_id, seq, text, purpose)"
                " VALUES (%s, %s, %s, %s, '?', %s)",
                (row, str(uuid.uuid4()), conversation, seq, purpose),
            )
    conn.close()
    _alembic(db, "upgrade", "v3_0095")
    assert _one(db, f"SELECT answer_depth FROM qa.question WHERE id = '{question}'") == "fast"
    # what /report asked deep before the column keeps its depth
    assert _one(db, f"SELECT answer_depth FROM qa.question WHERE id = '{report}'") == "careful"
    _alembic(db, "downgrade", "v3_0093")
    column = (
        "SELECT count(*) FROM information_schema.columns"
        " WHERE table_schema = 'qa' AND table_name = 'question' AND column_name = 'answer_depth'"
    )
    assert _one(db, column) == 0

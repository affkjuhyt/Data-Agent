"""context.semantic_entity.check_result + pending_change, and the `entity` proposal and subject kinds (v3_0100)."""

from __future__ import annotations

import pytest
from psycopg2.extras import Json

from libs.contracts.hitl_subject import SUBJECT_KINDS
from tests.integration.migrate._ddl import new_id, new_org, one
from tests.integration.migrate.test_alembic import _alembic, _db, _fresh, _one, admin  # noqa: F401
from tests.integration.migrate.test_core import ins, refused

pytestmark = pytest.mark.integration


def test_entity_is_a_proposal_kind_and_a_subject_kind(db):
    org = new_org(db)
    ins(
        db,
        "inbox.proposal",
        org,
        data_space_id=new_id(),
        kind="entity",
        target_service="context",
        title="Customer",
        proposed_by=new_id(),
    )
    ins(
        db,
        "inbox.hitl_request",
        org,
        data_space_id=new_id(),
        kind="approve_proposal",
        title="t",
        source_service="inbox",
        assignee_id=new_id(),
        subject_kind="entity",
        subject_id=new_id(),
    )
    refused(
        db,
        "inbox.proposal",
        org,
        data_space_id=new_id(),
        kind="not_a_kind",
        target_service="context",
        title="t",
        proposed_by=new_id(),
    )
    assert "entity" in SUBJECT_KINDS


def test_entity_review_columns_default_to_null(db):
    org = new_org(db)
    entity = ins(
        db,
        "context.semantic_entity",
        org,
        data_space_id=new_id(),
        code="customer",
        name="Customer",
        primary_dataset_id=new_id(),
        key_columns=["id"],
    )
    row = one(
        db,
        "SELECT ARRAY[check_result::text, pending_change::text] FROM context.semantic_entity WHERE id = %s",
        (entity,),
    )
    assert row == [None, None]
    change = {"action": "update", "fields": {"name": "Client"}}
    with db.cursor() as cur:
        cur.execute(
            "UPDATE context.semantic_entity SET pending_change = %s, check_result = %s WHERE id = %s",
            (Json(change), Json({"ok": True}), entity),
        )
    assert (
        one(db, "SELECT pending_change FROM context.semantic_entity WHERE id = %s", (entity,))
        == change
    )


def test_v3_0100_downgrade_removes_columns_and_kinds(admin):  # noqa: F811
    _fresh(admin, "chain_entity_review", "chain_entity_review_audit")
    db = _db(admin, "chain_entity_review")
    _alembic(db, "upgrade", "head")
    columns = (
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'context'"
        " AND table_name = 'semantic_entity' AND column_name IN ('check_result', 'pending_change')"
    )
    assert _one(db, columns) == 2
    _alembic(db, "downgrade", "v3_0099")
    assert _one(db, columns) == 0
    kinds = (
        "SELECT count(*) FROM pg_constraint WHERE conname IN"
        " ('proposal_kind_check', 'hitl_request_subject_kind_check')"
        " AND pg_get_constraintdef(oid) LIKE '%%''entity''%%'"
    )
    assert _one(db, kinds) == 0
    _alembic(db, "upgrade", "v3_0100")
    assert _one(db, columns) == 2
    assert _one(db, kinds) == 2

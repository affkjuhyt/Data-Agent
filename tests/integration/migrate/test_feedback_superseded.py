"""qa.feedback: a superseded status, one current vote per person per answer; feedback is a request subject (v3_0097)."""

from __future__ import annotations

import uuid

import psycopg2
import pytest

from tests.integration.migrate.test_alembic import _alembic, _db, _fresh, admin  # noqa: F401

pytestmark = pytest.mark.integration

ANSWER, USER = str(uuid.uuid4()), str(uuid.uuid4())


def _chain(admin_dsn: str, name: str) -> str:
    _fresh(admin_dsn, name, f"{name}_audit")
    db = _db(admin_dsn, name)
    _alembic(db, "upgrade", "head")
    return db


def _sql(db: str, sql: str, params: tuple = ()):
    conn = psycopg2.connect(db)
    conn.autocommit = True
    try:
        with conn.cursor() as cur:
            cur.execute("SET session_replication_role = replica")  # no FK to a real answer
            cur.execute(sql, params)
            return cur.fetchall() if cur.description else None
    finally:
        conn.close()


def _vote(
    db: str, rating="up", status="open", answer=ANSWER, user=USER, created="2026-01-01", **cols
):
    row = {
        "id": str(uuid.uuid4()),
        "org_id": str(uuid.uuid4()),
        "answer_id": answer,
        "user_id": user,
        "rating": rating,
        "status": status,
        "created_at": created,
        **cols,
    }
    _sql(
        db,
        f"INSERT INTO qa.feedback ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))})",
        tuple(row.values()),
    )
    return row["id"]


def _status(db: str, feedback_id: str) -> str:
    return _sql(db, "SELECT status FROM qa.feedback WHERE id = %s", (feedback_id,))[0][0]


def _request(
    db: str,
    subject_kind: str | None,
    subject_id: str | None,
    kind="checkpoint",
    service="inbox",
    source_ref=None,
):
    request_id = str(uuid.uuid4())
    _sql(
        db,
        "INSERT INTO inbox.hitl_request (id, org_id, data_space_id, kind, title, source_service,"
        " source_ref, assignee_id, subject_kind, subject_id)"
        " VALUES (%s, %s, %s, %s, 't', %s, %s, %s, %s, %s)",
        (
            request_id,
            str(uuid.uuid4()),
            str(uuid.uuid4()),
            kind,
            service,
            source_ref,
            str(uuid.uuid4()),
            subject_kind,
            subject_id,
        ),
    )
    return request_id


def test_superseded_is_a_status(admin):  # noqa: F811
    db = _chain(admin, "chain_fb_status")
    _alembic(db, "downgrade", "v3_0096")
    vote = _vote(db)
    with pytest.raises(psycopg2.errors.CheckViolation):
        _sql(db, "UPDATE qa.feedback SET status = 'superseded' WHERE id = %s", (vote,))
    _alembic(db, "upgrade", "v3_0097")
    _sql(db, "UPDATE qa.feedback SET status = 'superseded' WHERE id = %s", (vote,))
    assert _status(db, vote) == "superseded"


def test_one_current_vote_per_person(admin):  # noqa: F811
    db = _chain(admin, "chain_fb_vote")
    _vote(db, "up")
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _vote(db, "down")
    _vote(db, "wrong", error_kind="other")
    _vote(db, "up", user=str(uuid.uuid4()))
    other = str(uuid.uuid4())
    _vote(db, "down", status="superseded", answer=other)
    _vote(db, "up", answer=other)
    # The vote that opened a review stays for its reviewer beside the person's new vote.
    reviewed = str(uuid.uuid4())
    _vote(db, "down", status="in_review", answer=reviewed)
    _vote(db, "up", answer=reviewed)


def test_the_index_has_the_documented_shape(admin):  # noqa: F811
    db = _chain(admin, "chain_fb_index")
    definition = _sql(
        db, "SELECT indexdef FROM pg_indexes WHERE indexname = 'feedback_answer_id_user_id_key'"
    )[0][0]
    assert "UNIQUE" in definition and "(answer_id, user_id)" in definition
    assert "rating = ANY" in definition and "status = 'open'" in definition
    # The baseline's index and v3_0097's are one index at head, under gen_ddl's name.
    names = _sql(
        db,
        "SELECT indexname FROM pg_indexes WHERE indexname IN"
        " ('feedback_answer_id_user_id_idx', 'feedback_answer_id_user_id_key')",
    )
    assert names == [("feedback_answer_id_user_id_key",)]


def test_feedback_is_a_subject_kind(admin):  # noqa: F811
    db = _chain(admin, "chain_fb_subject")
    _request(db, "feedback", str(uuid.uuid4()))


def test_upgrade_supersedes_older_duplicate_votes(admin):  # noqa: F811
    db = _chain(admin, "chain_fb_dedupe")
    _alembic(db, "downgrade", "v3_0096")
    old = _vote(db, "up", created="2026-01-01")
    new = _vote(db, "down", created="2026-01-02")
    reviewed = _vote(db, "down", status="in_review", created="2026-01-02")
    decided = _vote(
        db,
        "up",
        status="confirmed",
        created="2026-01-03",
        reviewer_id=str(uuid.uuid4()),
        decided_at="2026-01-04",
    )
    _alembic(db, "upgrade", "v3_0097")
    assert [_status(db, v) for v in (old, new, reviewed, decided)] == [
        "superseded",
        "open",
        "in_review",
        "confirmed",
    ]


def test_an_open_review_keeps_its_vote_in_review(admin):  # noqa: F811
    db = _chain(admin, "chain_fb_review")
    _alembic(db, "downgrade", "v3_0096")
    oldest = _vote(db, "down", created="2026-01-01")
    middle = _vote(db, "down", created="2026-01-02")
    opened = _vote(db, "down", created="2026-01-03")
    _request(db, None, None, kind="data_review", service="qa", source_ref=opened)
    wrong = _vote(db, "wrong", error_kind="other", user=str(uuid.uuid4()))
    _request(db, None, None, kind="data_review", service="qa", source_ref=wrong)
    _alembic(db, "upgrade", "v3_0097")
    assert [_status(db, v) for v in (oldest, middle, opened, wrong)] == [
        "superseded",
        "open",
        "in_review",
        "in_review",
    ]
    _alembic(db, "downgrade", "v3_0096")
    assert _status(db, opened) == "in_review"


def test_downgrade_returns_superseded_to_open(admin):  # noqa: F811
    db = _chain(admin, "chain_fb_down")
    vote = _vote(db, "up", status="superseded")
    _vote(db, "down")
    subject = str(uuid.uuid4())
    request = _request(db, "feedback", subject)
    _alembic(db, "downgrade", "v3_0096")
    assert _status(db, vote) == "open"
    assert (
        _sql(
            db, "SELECT count(*) FROM pg_indexes WHERE indexname = 'feedback_answer_id_user_id_idx'"
        )[0][0]
        == 0
    )
    _vote(db, "up")  # the duplicates are allowed again
    assert _sql(
        db, "SELECT subject_kind, subject_id FROM inbox.hitl_request WHERE id = %s", (request,)
    ) == [(None, None)]
    with pytest.raises(psycopg2.errors.CheckViolation):
        _request(db, "feedback", subject)

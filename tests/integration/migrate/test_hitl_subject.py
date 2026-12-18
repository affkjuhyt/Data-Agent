"""inbox.hitl_request.subject_kind/subject_id: the CHECKs, the contract's kinds and v3_0088's backfill."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
from psycopg2.extras import Json

from libs.contracts.hitl_subject import SUBJECT_KINDS
from tests.integration.migrate._ddl import new_id, new_org, one
from tests.integration.migrate.test_core import CHECK, ins, refused, run

pytestmark = pytest.mark.integration

MIGRATION = Path(__file__).resolve().parents[3] / "backend/alembic/versions/v3_0088_hitl_subject.py"


def _backfill_statements() -> list[str]:
    spec = importlib.util.spec_from_file_location("v3_0088_hitl_subject", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.backfill_statements()


def _request(db, org, kind: str, **cols):
    return ins(
        db,
        "inbox.hitl_request",
        org,
        data_space_id=new_id(),
        kind=kind,
        title="t",
        source_service=cols.pop("source_service", "inbox"),
        assignee_id=new_id(),
        **cols,
    )


def _proposal(db, org, kind: str, **cols):
    return ins(
        db,
        "inbox.proposal",
        org,
        data_space_id=new_id(),
        kind=kind,
        target_service="context",
        title="p",
        proposed_by=new_id(),
        **cols,
    )


def _subject(db, request_id):
    row = one(
        db,
        "SELECT ARRAY[subject_kind, subject_id::text] FROM inbox.hitl_request WHERE id = %s",
        (request_id,),
    )
    return None if row[0] is None else (row[0], row[1])


def _refused(db, **subject):
    return refused(
        db,
        "inbox.hitl_request",
        new_org(db),
        CHECK,
        data_space_id=new_id(),
        kind="checkpoint",
        title="t",
        source_service="agent",
        assignee_id=new_id(),
        **subject,
    )


def test_subject_columns_null_together(db):
    _refused(db, subject_kind="metric")
    _refused(db, subject_id=new_id())


def test_subject_kind_checked(db):
    _refused(db, subject_kind="bogus", subject_id=new_id())


def test_subject_kinds_match_ddl(db):
    definition = one(
        db,
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
        " WHERE conrelid = 'inbox.hitl_request'::regclass AND contype = 'c'"
        " AND pg_get_constraintdef(oid) LIKE %s",
        ("%subject_kind = ANY%",),
    )
    assert tuple(re.findall(r"'([a-z_]+)'::text", definition)) == SUBJECT_KINDS


def test_backfill_sets_subjects(db):
    org = new_org(db)
    run_id, metric_id, dataset_id, close_id = new_id(), new_id(), new_id(), new_id()
    source_id, schedule_id, page_id, agent_id = new_id(), new_id(), new_id(), new_id()

    page_version = new_id()
    model_id = ins(
        db,
        "forecast.forecast_model",
        org,
        data_space_id=new_id(),
        metric_code="m",
        frequency="month",
        owner_id=new_id(),
    )
    page = ins(
        db,
        "context.knowledge_page",
        org,
        data_space_id=new_id(),
        kind="topic",
        subject_kind="topic",
        slug="trang-thu",
        title="t",
        owner_id=new_id(),
    )
    ins(
        db,
        "context.knowledge_page_version",
        org,
        id=page_version,
        page_id=page,
        version=1,
        origin="manual",
        body="b",
        body_sha256="x",
    )
    forecast_version = ins(
        db,
        "forecast.model_version",
        org,
        model_id=model_id,
        version=1,
        algorithm="ets",
        training_from="2025-01-01",
        training_to="2025-12-31",
    )
    page_proposal = _proposal(db, org, "knowledge_page", target_ref=page_version)
    forecast_proposal = _proposal(db, org, "forecast_model", target_ref=forecast_version)
    metric_proposal = _proposal(db, org, "metric_change", diff=Json({"metric_id": str(metric_id)}))
    schema_proposal = _proposal(db, org, "schema_change", target_ref=dataset_id)
    requests = {
        "checkpoint": _request(db, org, "checkpoint", source_ref=run_id),
        "metric": _request(db, org, "approve_proposal", source_ref=metric_proposal),
        "dataset": _request(db, org, "approve_proposal", source_ref=schema_proposal),
        "period": _request(
            db, org, "period_exception", context=Json({"period_close_id": str(close_id)})
        ),
        "drift": _request(
            db,
            org,
            "schema_drift",
            source_service="acquire",
            context=Json({"source_id": str(source_id)}),
        ),
        "report": _request(
            db, org, "report_publish", context=Json({"report_schedule_id": str(schedule_id)})
        ),
        "finding": _request(db, org, "knowledge_finding", context=Json({"page_id": str(page_id)})),
        "task": _request(
            db,
            org,
            "clarification",
            source_service="task",
            context=Json({"agent_id": str(agent_id)}),
        ),
        "monitor": _request(db, org, "clarification", source_service="monitor"),
        "closed": _request(
            db,
            org,
            "checkpoint",
            source_ref=run_id,
            status="approved",
            resolved_at="2026-12-01T00:00:00Z",
        ),
        "page_proposal": _request(db, org, "approve_proposal", source_ref=page_proposal),
        "forecast": _request(db, org, "approve_proposal", source_ref=forecast_proposal),
        "no_proposal": _request(db, org, "approve_proposal", source_ref=new_id()),
    }

    for statement in _backfill_statements():
        run(db, statement)

    expected = {
        "checkpoint": ("agent_run", run_id),
        "metric": ("metric", metric_id),
        "dataset": ("dataset", dataset_id),
        "period": ("period_close", close_id),
        "drift": ("source", source_id),
        "report": ("report_schedule", schedule_id),
        "finding": ("knowledge_page", page_id),
        "task": ("agent", agent_id),
        "page_proposal": ("knowledge_page", page),
        "forecast": ("forecast_model", model_id),
        "monitor": None,
        "closed": None,
        "no_proposal": None,
    }
    actual = {name: _subject(db, request_id) for name, request_id in requests.items()}
    assert actual == {
        name: None if subject is None else (subject[0], str(subject[1]))
        for name, subject in expected.items()
    }

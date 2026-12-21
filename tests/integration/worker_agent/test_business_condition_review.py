"""DF-28 pha 2: the business-condition review path — a submitted version opens a proposal, and a
second person's acceptance certifies it (superseding the old certified version), end to end on the
event flow. Mirrors test_semantic_review's drain/decide harness."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import metric_changes, proposals, semantic_review
from services.worker_agent.main import run_once

from .conftest import Seed
from .test_answers import build
from .test_answers import warehouse as warehouse

pytestmark = [pytest.mark.integration]

TREE = {"op": "leaf", "leaf": {"dimension": "vung", "op": "=", "values": ["Miền Bắc"]}}


async def _drain(org: uuid.UUID) -> None:
    handled = True
    while handled:
        handled = False
        for schema, handlers in (
            ("context", {**metric_changes.HANDLERS, **semantic_review.HANDLERS}),
            ("inbox", {proposals.DECIDED: proposals.decided}),
        ):
            source = OutboxTableSource(schema=schema, event_types=frozenset(handlers))
            while await run_once(source, handlers, batch=50):
                handled = True


def _condition(
    bank: Any, version_status: str = "pending_review", version: int = 1
) -> tuple[uuid.UUID, uuid.UUID]:
    bc = bank.seed.row(
        "context.business_condition",
        org_id=bank.org,
        data_space_id=bank.space,
        code="CHI_MB",
        display_name="Chỉ Miền Bắc",
        status="active",
        created_by=bank.user,
    )
    v = bank.seed.row(
        "context.business_condition_version",
        org_id=bank.org,
        business_condition_id=bc,
        version=version,
        display_name="v1",
        tree=json.dumps(TREE),
        status=version_status,
        created_by=bank.user,
    )
    bank.seed.row(
        "context.outbox",
        org_id=bank.org,
        aggregate_type="business_condition_version",
        aggregate_id=v,
        event_type="business_condition.submitted",
        payload=json.dumps(
            {
                "version_id": str(v),
                "business_condition_id": str(bc),
                "data_space_id": str(bank.space),
                "submitted_by": str(bank.user),
            }
        ),
    )
    return bc, v


def _decide(bank: Any, proposal: uuid.UUID, status: str, reviewer: uuid.UUID) -> None:
    with bank.seed.conn.cursor() as cur:
        cur.execute("UPDATE inbox.proposal SET status = %s WHERE id = %s", (status, str(proposal)))
    bank.seed.row(
        "inbox.outbox",
        org_id=bank.org,
        aggregate_type="proposal",
        aggregate_id=proposal,
        event_type="proposal.decided",
        payload=json.dumps(
            {"proposal_id": str(proposal), "status": status, "reviewer_id": str(reviewer)}
        ),
    )


def _reviewer(bank: Any) -> uuid.UUID:
    return bank.seed.row(
        "org.app_user",
        org_id=bank.org,
        external_id="kc-reviewer",
        username="reviewer",
        display_name="Reviewer",
    )


async def test_submit_opens_a_proposal_and_acceptance_certifies(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    bc, v = _condition(bank)
    reviewer = _reviewer(bank)

    await _drain(bank.org)
    proposal = seed.one(
        "SELECT id FROM inbox.proposal WHERE kind = 'business_condition' AND org_id = %s", bank.org
    )
    assert proposal is not None, "submit should open a business_condition proposal"
    # Four-eyes (BR-100): the proposal names the version author, so the author cannot self-approve.
    assert str(seed.one("SELECT proposed_by FROM inbox.proposal WHERE id = %s", proposal)) == str(
        bank.user
    )

    _decide(bank, proposal, "accepted", reviewer)
    await _drain(bank.org)

    status, certified_by, valid_from = seed.one(  # type: ignore[misc]
        "SELECT status, certified_by, valid_from FROM context.business_condition_version WHERE id = %s",
        v,
    )
    assert status == "certified" and str(certified_by) == str(reviewer) and valid_from is not None
    assert seed.one("SELECT current_version FROM context.business_condition WHERE id = %s", bc) == 1


async def test_rejection_sends_the_version_back_to_draft(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    _bc, v = _condition(bank)
    reviewer = _reviewer(bank)
    await _drain(bank.org)
    proposal = seed.one(
        "SELECT id FROM inbox.proposal WHERE kind = 'business_condition' AND org_id = %s", bank.org
    )
    _decide(bank, proposal, "rejected", reviewer)
    await _drain(bank.org)
    assert (
        seed.one("SELECT status FROM context.business_condition_version WHERE id = %s", v)
        == "draft"
    )

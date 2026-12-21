"""Requests opened in the inbox (worker_agent/hitl.py): the risk and due time each kind gets
(AC-07-07-09), and a high-risk request an agent made, kept from its owner (AC-07-07-08)."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import hitl

from .conftest import Seed

pytestmark = [pytest.mark.integration]


def _world(seed: Seed) -> dict[str, uuid.UUID]:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ngân hàng")
    owner = seed.row("org.app_user", org_id=org, external_id="kc-o", username="o", display_name="O")
    account = seed.row(
        "org.app_user", org_id=org, external_id="kc-bot", username="bot", display_name="Bot"
    )
    space = seed.row("org.data_space", org_id=org, code="DS-TD", name="Tín dụng", steward_id=owner)
    agent = seed.row(
        "agent.agent_def",
        org_id=org,
        data_space_id=space,
        code=f"a-{uuid.uuid4().hex[:6]}",
        name="Agent dư nợ",
        kind="analysis",
        owner_user_id=owner,
        account_user_id=account,
        current_config_version=1,
    )
    return {"org": org, "owner": owner, "account": account, "space": space, "agent": agent}


async def _open(w: dict[str, uuid.UUID], kind: str, **extra: Any) -> uuid.UUID:
    request_id = uuid.uuid4()
    payload = {
        "hitl_request_id": str(request_id),
        "data_space_id": str(w["space"]),
        "kind": kind,
        "title": f"Yêu cầu {kind}",
        "context": {},
        "options": [],
        "source_service": "agent",
        "source_ref": str(uuid.uuid4()),
        "created_by": str(w["account"]),
        "assignee_id": str(w["owner"]),
        "assignee_group": None,
        "assignee_capability": None,
        "approval_steps": [],
        "excluded_approver_ids": [],
        "due_at": None,
        "parent_run_label": None,
        **extra,
    }
    await hitl.open_request(
        Event(uuid.uuid4(), w["org"], hitl.EVENT_TYPE, "hitl_request", request_id, payload)
    )
    return request_id


@pytest.mark.req("AC-07-07-09")
async def test_a_write_to_a_filed_period_is_high_for_a_working_day_a_clarification_low_for_2_hours(
    seed: Seed,
) -> None:
    w = _world(seed)
    before = dt.datetime.now(dt.UTC)
    # The producer said medium: a write to a filed period's data is high whatever it said.
    write = await _open(w, "retro_change", risk="medium")
    ask = await _open(w, "clarification")
    risk, due = seed.one(  # type: ignore[misc]
        "SELECT risk, due_at FROM inbox.hitl_request WHERE id = %s", write
    )
    assert risk == "high"
    # One working day on: at least a day, landing on a weekday.
    assert dt.timedelta(days=1) <= due - before <= dt.timedelta(days=3, seconds=5)
    assert due.isoweekday() not in hitl.WEEKEND
    risk, due = seed.one(  # type: ignore[misc]
        "SELECT risk, due_at FROM inbox.hitl_request WHERE id = %s", ask
    )
    assert risk == "low"
    assert dt.timedelta(hours=1, minutes=59) < due - before <= dt.timedelta(hours=2, seconds=5)
    # Friday evening: one working day on is Monday.
    friday = dt.datetime(2026, 12, 11, 18, 0, tzinfo=dt.UTC)
    assert hitl.one_working_day(friday) == dt.datetime(2026, 12, 14, 18, 0, tzinfo=dt.UTC)


@pytest.mark.req("AC-07-07-08")
async def test_a_high_risk_request_an_agent_made_is_not_its_owners_to_approve(
    seed: Seed,
) -> None:
    w = _world(seed)
    high = await _open(w, "checkpoint", risk="high", context={"agent_id": str(w["agent"])})
    assignee, capability, excluded = seed.one(  # type: ignore[misc]
        "SELECT assignee_id, assignee_capability, context->'excluded_approver_ids'"
        " FROM inbox.hitl_request WHERE id = %s",
        high,
    )
    # The owner may not approve it: excluded, and it goes to whoever holds approve.
    assert assignee is None and capability == "approve"
    assert str(w["owner"]) in excluded
    # A medium one stays the owner's to decide.
    medium = await _open(w, "checkpoint", risk="medium", context={"agent_id": str(w["agent"])})
    assert (
        seed.one("SELECT assignee_id FROM inbox.hitl_request WHERE id = %s", medium) == w["owner"]
    )


async def test_open_request_stores_subject(seed: Seed) -> None:
    w = _world(seed)
    metric = uuid.uuid4()
    request = await _open(w, "approve_proposal", subject={"kind": "metric", "id": str(metric)})
    assert seed.one(
        "SELECT subject_kind, subject_id FROM inbox.hitl_request WHERE id = %s", request
    ) == ("metric", metric)


async def test_open_request_without_subject(seed: Seed) -> None:
    w = _world(seed)
    request = await _open(w, "checkpoint")
    assert seed.one(
        "SELECT subject_kind, subject_id FROM inbox.hitl_request WHERE id = %s", request
    ) == (None, None)

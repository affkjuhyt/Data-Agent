"""Behaviour rules at work (UC-07-08, worker_agent/behavior_rules.py): a decision remembered as a
rule and backtested, an auto_handle rule answering in the inbox unless a require_approval rule
also matches, a rule's 90 days, and a rule disabled after its second correction."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import behavior_rules, hitl, resolutions

from .conftest import Seed

pytestmark = [pytest.mark.integration]

OPTIONS = [{"id": "core", "label": "Core banking"}, {"id": "dwh", "label": "Kho dữ liệu"}]


def _world(seed: Seed) -> dict[str, uuid.UUID]:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ngân hàng")
    steward = seed.row(
        "org.app_user", org_id=org, external_id="kc-s", username="s", display_name="S"
    )
    analyst = seed.row(
        "org.app_user", org_id=org, external_id="kc-a", username="a", display_name="A"
    )
    space = seed.row(
        "org.data_space", org_id=org, code="DS-TD", name="Tín dụng", steward_id=steward
    )
    return {"org": org, "steward": steward, "analyst": analyst, "space": space}


def _context(**extra: Any) -> dict[str, Any]:
    return {"data_kind": "dư nợ", **extra}


async def _open(
    w: dict[str, uuid.UUID], kind: str = "conflict", risk: str | None = None, **context: Any
) -> uuid.UUID:
    request_id = uuid.uuid4()
    await hitl.open_request(
        Event(
            uuid.uuid4(),
            w["org"],
            hitl.EVENT_TYPE,
            "hitl_request",
            request_id,
            {
                "hitl_request_id": str(request_id),
                "data_space_id": str(w["space"]),
                "kind": kind,
                "risk": risk,
                "title": "Dư nợ chi nhánh lệch giữa hai nguồn",
                "context": _context(**context),
                "options": OPTIONS,
                "source_service": "conflict",
                "source_ref": str(uuid.uuid4()),
                "created_by": None,
                "assignee_id": str(w["analyst"]),
                "approval_steps": [],
                "excluded_approver_ids": [],
            },
        )
    )
    return request_id


def _rule(
    seed: Seed, w: dict[str, uuid.UUID], kind: str, condition: dict[str, Any], **values: Any
) -> uuid.UUID:
    values.setdefault("status", "active")
    return seed.row(
        "governance.behavior_policy",
        org_id=w["org"],
        scope="data_space",
        data_space_id=w["space"],
        kind=kind,
        description=f"Quy tắc {kind}",
        condition=json.dumps(condition),
        action=json.dumps({"option": "core"} if kind == "auto_handle" else {}),
        **values,
    )


def _resolved(w: dict[str, uuid.UUID], request: uuid.UUID, **payload: Any) -> Event:
    return Event(
        uuid.uuid4(),
        w["org"],
        resolutions.EVENT_TYPE,
        "hitl_request",
        request,
        {
            "hitl_request_id": str(request),
            "data_space_id": str(w["space"]),
            "kind": "conflict",
            "status": "answered",
            "decision": "answer",
            "source_service": "conflict",
            **payload,
        },
    )


@pytest.mark.req("AC-07-08-01")
async def test_a_remembered_decision_is_a_draft_rule_backtested_on_30_days_for_the_steward(
    seed: Seed,
) -> None:
    w = _world(seed)
    agent = uuid.uuid4()
    # The last 30 days: three such requests from an agent, one of them a require_approval rule
    # keeps asking about; one older than the window.
    asked = [await _open(w, agent_id=str(agent)) for _ in range(2)]
    await _open(w, agent_id=str(agent), subject_key="Chi nhánh Hà Nội")
    old = await _open(w)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE inbox.hitl_request SET created_at = now() - interval '45 days' WHERE id = %s",
            (str(old),),
        )
    _rule(seed, w, "require_approval", {"kind": "conflict", "subject_key": "Chi nhánh Hà Nội"})
    # The analyst picks Core banking and remembers it.
    await resolutions.act_on_decision(
        _resolved(w, asked[0], option="core", remember_as_rule=True, resolved_by=str(w["analyst"]))
    )
    rule, status, origin, ref, review, condition, action = seed.one(  # type: ignore[misc]
        "SELECT id, status, origin, origin_ref, review_at, condition, action"
        " FROM governance.behavior_policy WHERE kind = 'auto_handle' AND org_id = %s",
        w["org"],
    )
    assert (status, origin, ref) == ("draft", "hitl", asked[0])
    assert review == dt.date.today() + dt.timedelta(days=90)
    assert condition == {"kind": "conflict", "source_service": "conflict", "data_kind": "dư nợ"}
    assert action == {"option": "core"}
    matched, auto, blocked, agents = seed.one(  # type: ignore[misc]
        "SELECT matched_count, auto_handled_count, blocked_count, affected_agent_ids"
        " FROM governance.policy_backtest WHERE policy_id = %s",
        rule,
    )
    assert (matched, auto, blocked) == (3, 2, 1) and agents == [agent]
    # The Data Space's steward is told, with the backtest.
    [(title, body)] = seed.all(
        "SELECT title, body FROM notify.notification WHERE user_id = %s", w["steward"]
    )
    assert "chờ bạn duyệt" in title and "2 lần tự xử lý, 1 lần vẫn hỏi người" in body


@pytest.mark.req("AC-07-08-03")
async def test_require_approval_wins_over_auto_handle_and_both_are_shown(seed: Seed) -> None:
    w = _world(seed)
    auto = _rule(seed, w, "auto_handle", {"kind": "conflict", "data_kind": "dư nợ"})
    # Alone, the auto_handle rule answers: no one is asked.
    handled = await _open(w)
    status, response = seed.one(  # type: ignore[misc]
        "SELECT status, response FROM inbox.hitl_request WHERE id = %s", handled
    )
    assert status == "answered" and response == {
        "decision": "answer",
        "option": "core",
        "by_rule": str(auto),
    }
    assert seed.one(
        "SELECT payload->>'by_rule' FROM inbox.outbox WHERE aggregate_id = %s"
        " AND event_type = 'hitl.resolved'",
        handled,
    ) == str(auto)
    # A require_approval rule for the same situation: asked, and the screen shows both rules.
    needs = _rule(seed, w, "require_approval", {"kind": "conflict", "data_kind": "dư nợ"})
    asked = await _open(w)
    status, rules = seed.one(  # type: ignore[misc]
        "SELECT status, context->'rules' FROM inbox.hitl_request WHERE id = %s", asked
    )
    assert status == "open"
    assert [r["id"] for r in rules["applied"]] == [str(needs)]
    assert [r["id"] for r in rules["overridden"]] == [str(auto)]


@pytest.mark.req("AC-07-08-04")
async def test_a_rule_from_a_decision_is_reminded_on_02_01_and_expires_on_09_01(
    seed: Seed,
) -> None:
    w = _world(seed)
    # Created 11/10/2026: 90 days on is 09/01/2027.
    rule = _rule(
        seed,
        w,
        "auto_handle",
        {"kind": "conflict"},
        origin="hitl",
        origin_ref=uuid.uuid4(),
        review_at="2027-01-09",
        created_at="2026-10-11T08:00:00Z",
    )
    jan_1 = dt.datetime(2027, 1, 1, 8, 0, tzinfo=dt.UTC)
    assert await behavior_rules.expire(w["org"], jan_1) == {"rules_reminded": 0, "rules_expired": 0}
    jan_2 = dt.datetime(2027, 1, 2, 8, 0, tzinfo=dt.UTC)
    assert await behavior_rules.expire(w["org"], jan_2) == {"rules_reminded": 1, "rules_expired": 0}
    assert await behavior_rules.expire(w["org"], jan_2) == {"rules_reminded": 0, "rules_expired": 0}
    [(title,)] = seed.all("SELECT title FROM notify.notification WHERE user_id = %s", w["steward"])
    assert "09/01/2027" in title
    jan_9 = dt.datetime(2027, 1, 9, 8, 0, tzinfo=dt.UTC)
    assert await behavior_rules.expire(w["org"], jan_9) == {"rules_reminded": 0, "rules_expired": 1}
    assert seed.one("SELECT status FROM governance.behavior_policy WHERE id = %s", rule) == (
        "expired"
    )


@pytest.mark.req("AC-07-08-05")
async def test_the_second_correction_disables_a_rule_and_the_next_situation_asks_a_person(
    seed: Seed,
) -> None:
    w = _world(seed)
    rule = _rule(seed, w, "auto_handle", {"kind": "conflict", "data_kind": "dư nợ"})
    for _ in range(2):
        handled = await _open(w)
        await resolutions.act_on_decision(
            _resolved(
                w, handled, option="dwh", resolved_by=str(w["analyst"]), corrects_rule=str(rule)
            )
        )
    count, status = seed.one(  # type: ignore[misc]
        "SELECT override_count, status FROM governance.behavior_policy WHERE id = %s", rule
    )
    assert (count, status) == (2, "disabled")
    asked = await _open(w)
    assert seed.one("SELECT status FROM inbox.hitl_request WHERE id = %s", asked) == "open"


@pytest.mark.req("AC-07-08-03")
async def test_a_rule_never_answers_an_approval_or_a_high_risk_request(seed: Seed) -> None:
    w = _world(seed)
    _rule(seed, w, "auto_handle", {"data_kind": "dư nợ"})
    # The same words, but an export to approve or a high-risk conflict: a person decides.
    export = await _open(w, kind="export")
    risky = await _open(w, risk="high")
    for request in (export, risky):
        assert seed.one("SELECT status FROM inbox.hitl_request WHERE id = %s", request) == "open"
    # The low-risk conflict is still the rule's.
    assert seed.one("SELECT status FROM inbox.hitl_request WHERE id = %s", await _open(w)) == (
        "answered"
    )

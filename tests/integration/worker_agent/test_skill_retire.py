"""UC-03-06: a retired skill version's sessions move to its replacement, the owners of what used
it are told, and a run under way finishes on the version it started with (skill_retire.py)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import skill_retire, skill_runs
from services.worker_agent.main import run_once

from .conftest import Seed
from .test_answers import build
from .test_answers import warehouse as warehouse
from .test_skill_runs import outcome

pytestmark = [pytest.mark.integration]

PARAMS = {"metric": "NPL_RATIO", "dimension": "vung", "period": "2026-09"}
SCHEMA = {"type": "object", "properties": {"metric": {}, "period": {}}, "required": ["metric"]}


def _person(seed: Seed, org: Any, name: str) -> uuid.UUID:
    return seed.row(
        "org.app_user", org_id=org, external_id=f"kc-{name}", username=name, display_name=name
    )


async def _drain(schema: str, handlers: dict[str, Any]) -> None:
    source = OutboxTableSource(schema=schema, event_types=frozenset(handlers))
    while await run_once(source, handlers, batch=20):
        pass


@pytest.mark.req("AC-03-06-01", "AC-03-06-03")
async def test_a_retired_version_moves_its_sessions_tells_owners_and_lets_a_run_finish(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    skill = seed.row(
        "skill.skill",
        org_id=bank.org,
        data_space_id=bank.space,
        code="phan_ra",
        name="Phân rã biến động",
        category="decomposition",
        scope="data_space",
        owner_id=bank.user,
        current_version=2,
    )

    def version(n: int, status: str) -> uuid.UUID:
        return seed.row(
            "skill.skill_version",
            org_id=bank.org,
            skill_id=skill,
            version=n,
            params_schema=json.dumps(SCHEMA),
            steps=json.dumps([{"kind": "decompose"}]),
            status=status,
            approved_by=bank.user,
            eval_run_id=uuid.uuid4(),
        )

    # One published version at a time: version 2 is published as version 1 is retired.
    v1, v2 = version(1, "published"), version(2, "testing")
    # A run on version 1, queued before it is retired.
    run = seed.row(
        "skill.skill_run",
        org_id=bank.org,
        skill_version_id=v1,
        data_space_id=bank.space,
        caller_kind="user",
        principal_id=bank.user,
        params=json.dumps(PARAMS),
    )
    # Version 1 is used by an agent (through its skill), a session tile and the report on it.
    agent_owner, session_owner, report_owner = (
        _person(seed, bank.org, n) for n in ("ao", "so", "ro")
    )
    account = _person(seed, bank.org, "agent-acc")
    agent_id = seed.row(
        "agent.agent_def",
        org_id=bank.org,
        data_space_id=bank.space,
        code="a-skill",
        name="Agent Phân tích",
        kind="analysis",
        owner_user_id=agent_owner,
        account_user_id=account,
        current_config_version=1,
    )
    seed.row(
        "agent.agent_config",
        org_id=bank.org,
        agent_id=agent_id,
        version=1,
        goal="g",
        skill_ids=[skill],
    )
    ws = seed.row(
        "workspace.workspace",
        org_id=bank.org,
        data_space_id=bank.space,
        owner_id=session_owner,
        title="Phân tích dư nợ",
        tile_count=1,
    )
    tile = seed.row(
        "workspace.tile",
        org_id=bank.org,
        workspace_id=ws,
        position=0,
        kind="skill_run",
        spec=json.dumps({"skill_version_id": str(v1), "params": PARAMS}),
    )
    seed.row(
        "monitor.report_schedule",
        org_id=bank.org,
        data_space_id=bank.space,
        workspace_id=ws,
        owner_id=report_owner,
        title="Báo cáo dư nợ",
        cron="0 8 * * *",
        as_of_rule="end_of_previous_day",
        status="active",
    )
    # :retire, choosing version 2 (what the api writes).
    seed.one("UPDATE skill.skill_version SET status = 'retired' WHERE id = %s RETURNING 1", v1)
    seed.one("UPDATE skill.skill_version SET status = 'published' WHERE id = %s RETURNING 1", v2)
    for _ in range(2):  # a redelivery moves and tells nothing twice
        seed.row(
            "skill.outbox",
            org_id=bank.org,
            aggregate_type="skill_version",
            aggregate_id=v1,
            event_type=skill_retire.EVENT_TYPE,
            payload=json.dumps(
                {
                    "skill_version_id": str(v1),
                    "skill_id": str(skill),
                    "version": 1,
                    "replaced_by_version_id": str(v2),
                    "replaced_by_version": 2,
                    "skill_name": "Phân rã biến động",
                    "retired_by": str(bank.user),
                    "status": "retired",
                }
            ),
        )
        await _drain("skill", skill_retire.HANDLERS)

    spec, stale = seed.one("SELECT spec, stale FROM workspace.tile WHERE id = %s", tile)
    assert spec["skill_version_id"] == str(v2) and stale is True
    told = seed.all(
        "SELECT user_id::text FROM notify.notification WHERE source_ref = %s ORDER BY user_id", v1
    )
    assert sorted(u for (u,) in told) == sorted(
        str(o) for o in (agent_owner, session_owner, report_owner)
    )

    # AC-03-06-03: the run queued on version 1 finishes on version 1.
    seed.row(
        "skill.outbox",
        org_id=bank.org,
        aggregate_type="skill_run",
        aggregate_id=run,
        event_type="skill_run.requested",
        payload=json.dumps({"skill_run_id": str(run)}),
    )
    await _drain("skill", skill_runs.HANDLERS)
    status, *_ = outcome(seed, run)
    assert status == "succeeded"
    assert seed.one("SELECT skill_version_id FROM skill.skill_run WHERE id = %s", run) == v1

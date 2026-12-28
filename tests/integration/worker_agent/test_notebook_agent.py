"""UC-02-06: an agent asked in a notebook tile answers with the asker's rights, within its own
data_scope, as one run of it, and adds its tiles (notebook_agent.py)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import notebook_agent
from services.worker_agent.main import run_once

from .conftest import Seed
from .test_answers import Agent, Bank, build, script, seat, step
from .test_answers import warehouse as warehouse

pytestmark = [pytest.mark.integration]

TEXT = "Dư nợ theo vùng tháng 9/2026"


def _agent(seed: Seed, bank: Bank, data_scope: dict[str, Any] | None = None) -> uuid.UUID:
    tag = uuid.uuid4().hex[:6]
    account = seed.row(
        "org.app_user",
        org_id=bank.org,
        external_id=f"kc-agent-{tag}",
        username=f"agent-{tag}",
        display_name="Agent Phân tích",
    )
    agent_id = seed.row(
        "agent.agent_def",
        org_id=bank.org,
        data_space_id=bank.space,
        code=f"a-{tag}",
        name="Agent Phân tích",
        kind="analysis",
        owner_user_id=bank.user,
        account_user_id=account,
        current_config_version=1,
        status="running",
    )
    config = seed.row(
        "agent.agent_config",
        org_id=bank.org,
        agent_id=agent_id,
        version=1,
        goal="phân tích",
        status="testing",
        data_scope=json.dumps(data_scope or {}),
    )
    # It may read the layer and write SQL: the tools those grants open.
    for tool in ("query.semantic", "query.sql"):
        seed.row(
            "agent.agent_tool",
            org_id=bank.org,
            agent_config_id=config,
            tool=tool,
            permission_level="read",
            requires_checkpoint=False,
        )
    return agent_id


def _asked(seed: Seed, bank: Bank, agent_id: uuid.UUID, asker: Any) -> tuple[uuid.UUID, uuid.UUID]:
    ws = seed.row(
        "workspace.workspace",
        org_id=bank.org,
        data_space_id=bank.space,
        owner_id=asker,
        title="Nợ xấu T9",
        tile_count=1,
    )
    seed.row(
        "workspace.ws_participant",
        org_id=bank.org,
        workspace_id=ws,
        principal_type="agent",
        principal_id=agent_id,
        role="agent_helper",
    )
    tile = seed.row(
        "workspace.tile",
        org_id=bank.org,
        workspace_id=ws,
        position=0,
        kind="question",
        spec=json.dumps({"question": TEXT, "agent_id": str(agent_id)}),
    )
    seed.row(
        "workspace.outbox",
        org_id=bank.org,
        aggregate_type="tile",
        aggregate_id=tile,
        event_type=notebook_agent.EVENT_TYPE,
        payload=json.dumps(
            {
                "tile_id": str(tile),
                "workspace_id": str(ws),
                "data_space_id": str(bank.space),
                "agent_id": str(agent_id),
                "requested_by": str(asker),
            }
        ),
    )
    return ws, tile


async def _drain() -> None:
    source = OutboxTableSource(schema="workspace", event_types=frozenset(notebook_agent.HANDLERS))
    while await run_once(source, notebook_agent.HANDLERS, batch=10):
        pass


def _north(seed: Seed, bank: Bank) -> Any:
    north = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-nb", username="nb", display_name="Bắc"
    )
    seat(seed, bank, north)
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Chỉ miền Bắc",
        kind="row",
        condition_expr="branch_code IN ('HN1','HN2')",
        applies_to=json.dumps({"user_ids": [str(north)]}),
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=bank.user,
    )
    return north


@pytest.mark.req("AC-02-06-01", "AC-02-06-06")
async def test_an_agent_asked_in_a_tile_adds_its_tiles_reading_with_the_askers_rights(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    script(
        monkeypatch,
        Agent({TEXT: step("query_metric", metric="DU_NO", group_by=["vung"], period="2026-09")}),
    )
    agent_id = _agent(seed, bank)
    north = _north(seed, bank)
    ws, origin = _asked(seed, bank, agent_id, north)
    await _drain()

    spec = seed.one("SELECT spec FROM workspace.tile WHERE id = %s", origin)
    run = spec["agent_run_id"]
    # One run of the agent asked, started by the person who asked, tied to the tile.
    assert seed.one("SELECT agent_id, initiated_by FROM agent.agent_run WHERE id = %s", run) == (
        agent_id,
        north,
    )
    made = seed.all(
        "SELECT kind, author_kind, depends_on, spec FROM workspace.tile"
        " WHERE workspace_id = %s AND id <> %s ORDER BY position",
        ws,
        origin,
    )
    assert [k for k, *_ in made] == ["sql", "chart"]
    assert all(a == "agent" for _, a, _, _ in made)
    assert all(s["derived_from_tile_id"] == str(origin) for *_, s in made)
    assert [str(d) for d in made[0][2]] == [str(origin)]
    assert seed.one("SELECT tile_count FROM workspace.workspace WHERE id = %s", ws) == 3
    # AC-02-06-06: the agent read with the North's rights of who asked it, not the whole country.
    executed = seed.all(
        "SELECT principal_id, sql_executed FROM query.query_run"
        " WHERE caller_kind = 'question' AND caller_id = %s"
        " AND position('AS member' IN sql_executed) = 0",
        uuid.UUID(spec["question_id"]),
    )
    assert executed and all(str(p) == str(north) and "HN1" in s for p, s in executed)
    # Redelivered, the tile is not asked twice.
    seed.row(
        "workspace.outbox",
        org_id=bank.org,
        aggregate_type="tile",
        aggregate_id=origin,
        event_type=notebook_agent.EVENT_TYPE,
        payload=json.dumps(
            {
                "tile_id": str(origin),
                "workspace_id": str(ws),
                "data_space_id": str(bank.space),
                "agent_id": str(agent_id),
                "requested_by": str(north),
            }
        ),
    )
    await _drain()
    assert seed.one("SELECT tile_count FROM workspace.workspace WHERE id = %s", ws) == 3


@pytest.mark.req("AC-02-06-05")
async def test_an_agent_whose_scope_leaves_the_table_out_says_it_lacks_the_rights(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    script(
        monkeypatch,
        Agent({TEXT: step("query_metric", metric="DU_NO", group_by=["vung"], period="2026-09")}),
    )
    # The agent may read the branches only, not the loans the question needs.
    agent_id = _agent(seed, bank, {"tables": ["bank.branch"]})
    ws, origin = _asked(seed, bank, agent_id, bank.user)
    await _drain()
    status, error = seed.one(
        "SELECT s.status, s.error FROM workspace.tile t"
        " JOIN workspace.tile_snapshot s ON s.id = t.latest_snapshot_id WHERE t.id = %s",
        origin,
    )
    assert status == "failed" and error == notebook_agent.NO_RIGHTS
    assert (
        seed.one(
            "SELECT count(*) FROM workspace.tile WHERE workspace_id = %s AND id <> %s", ws, origin
        )
        == 0
    )

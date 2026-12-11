"""Phiên làm việc (API-03) against PostgreSQL 16: access levels, tile graph, sharing,
comments, session reports and the outbox rows each change writes."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import pytest

from services.api.app import create_app
from services.api.config import Settings

from .conftest import Seed

pytestmark = [pytest.mark.integration, pytest.mark.contract]


@dataclass
class Team:
    org: uuid.UUID
    space: uuid.UUID
    other_space: uuid.UUID
    owner: uuid.UUID
    peer: uuid.UUID
    tag: str


class Tokens:
    def __init__(self, org: uuid.UUID) -> None:
        self.org = org

    def claims(self, token: str) -> dict[str, Any]:
        return {"sub": token, "org_id": str(self.org)}


def _team(seed: Seed) -> Team:
    """One org, two Data Spaces, two members (both `ask` and `approve`)."""
    org = seed.org()
    tag = org.hex[:8]
    role = seed.row(
        "org.role", org_id=org, code=f"WS-{tag}", name="Workspace", capabilities=["ask", "approve"]
    )
    users = []
    for name in ("owner", "peer"):
        user = seed.row(
            "org.app_user",
            org_id=org,
            external_id=f"kc-{name}-{tag}",
            username=f"{name}-{tag}",
            display_name=name,
            status="active",
        )
        seed.row("org.user_role", org_id=org, user_id=user, role_id=role, source="manual")
        users.append(user)
    spaces = []
    for code in ("A", "B"):
        space = seed.row(
            "org.data_space",
            org_id=org,
            code=f"DS-{code}-{tag}",
            name=f"Space {code}",
            steward_id=users[0],
        )
        for user in users:
            seed.row(
                "org.data_space_member",
                org_id=org,
                data_space_id=space,
                principal_type="user",
                principal_id=user,
                role_id=role,
            )
        spaces.append(space)
    return Team(
        org=org, space=spaces[0], other_space=spaces[1], owner=users[0], peer=users[1], tag=tag
    )


@pytest.fixture
def team(seed: Seed) -> Team:
    return _team(seed)


@asynccontextmanager
async def _api(team: Team) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(Settings(), token_verifier=Tokens(team.org))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api"
    ) as api:
        yield api


def _as(team: Team, who: str, space: uuid.UUID | None = None) -> dict[str, str]:
    return {
        "Authorization": f"Bearer kc-{who}-{team.tag}",
        "X-Data-Space": str(space or team.space),
    }


def _events(seed: Seed, aggregate_id: str) -> list[tuple[str, str, dict[str, Any]]]:
    with seed.conn.cursor() as cur:
        cur.execute(
            "SELECT event_type, aggregate_type, payload FROM workspace.outbox"
            " WHERE aggregate_id = %s ORDER BY created_at, id",
            (aggregate_id,),
        )
        return [(t, a, p if isinstance(p, dict) else json.loads(p)) for t, a, p in cur.fetchall()]


def _sql(seed: Seed, statement: str, *params: object) -> None:
    with seed.conn.cursor() as cur:
        cur.execute(statement, params)


def _drawn(seed: Seed, team: Team, report_id: str, tile_id: str, snapshot: str | None) -> None:
    """What the report writer records once it drafted a report from a tile (session_reports.py):
    the edge tile -> report, via the snapshot it drew from."""
    _sql(
        seed,
        "INSERT INTO pipeline.lineage_edge (id, org_id, data_space_id, from_kind, from_id,"
        " to_kind, to_id, via, via_ref) VALUES (%s, %s, %s, 'tile', %s, 'report', %s,"
        " 'snapshot', %s)",
        str(uuid.uuid4()),
        str(team.org),
        str(team.space),
        tile_id,
        report_id,
        snapshot,
    )


def _agent(seed: Seed, team: Team, space: uuid.UUID | None = None) -> str:
    """An agent of the Data Space (agent.agent_def), with the account it runs as."""
    tag = uuid.uuid4().hex[:6]
    account = seed.row(
        "org.app_user",
        org_id=team.org,
        external_id=f"kc-agent-{tag}",
        username=f"agent-{tag}",
        display_name="Agent Phân tích",
        status="active",
    )
    return str(
        seed.row(
            "agent.agent_def",
            org_id=team.org,
            data_space_id=space or team.space,
            code=f"a-{tag}",
            name="Agent Phân tích",
            kind="analysis",
            owner_user_id=team.owner,
            account_user_id=account,
            status="running",
        )
    )


async def _workspace(api: httpx.AsyncClient, team: Team, title: str = "Nợ xấu T9") -> str:
    created = await api.post("/v1/workspaces", headers=_as(team, "owner"), json={"title": title})
    assert created.status_code == 201, created.text
    return created.json()["id"]


async def _tile(
    api: httpx.AsyncClient, team: Team, workspace_id: str, **body: Any
) -> dict[str, Any]:
    body.setdefault("kind", "sql")
    body.setdefault("spec", {"sql": "select 1"})
    created = await api.post(
        f"/v1/workspaces/{workspace_id}/tiles", headers=_as(team, "owner"), json=body
    )
    assert created.status_code == 201, created.text
    return created.json()


@pytest.mark.req("AC-02-01-01")
async def test_create_list_and_read_a_workspace(team: Team) -> None:
    owner = _as(team, "owner")
    async with _api(team) as api:
        created = await api.post(
            "/v1/workspaces",
            headers=owner,
            json={"title": "Nợ xấu T9", "params": {"period": "2026-09"}, "created_from": "blank"},
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["owner_id"] == str(team.owner)
        assert body["data_space_id"] == str(team.space)
        assert body["status"] == "active"
        assert "org_id" not in body and "created_by" not in body

        detail = await api.get(f"/v1/workspaces/{body['id']}", headers=owner)
        assert detail.status_code == 200, detail.text
        assert detail.json()["permission"] == "owner"
        assert [(p["principal_id"], p["role"]) for p in detail.json()["participants"]] == [
            (str(team.owner), "owner")
        ]

        mine = await api.get("/v1/workspaces?owner=me&status=active", headers=owner)
        assert mine.status_code == 200, mine.text
        assert [w["id"] for w in mine.json()["items"]] == [body["id"]]
        archived = await api.get("/v1/workspaces?status=archived", headers=owner)
        assert archived.json()["items"] == []

        # The peer neither owns nor was given it.
        peer_list = await api.get("/v1/workspaces", headers=_as(team, "peer"))
        assert peer_list.json()["items"] == []
        peer_read = await api.get(f"/v1/workspaces/{body['id']}", headers=_as(team, "peer"))
        assert peer_read.status_code == 404


async def test_list_pages_with_a_cursor(team: Team) -> None:
    async with _api(team) as api:
        ids = {await _workspace(api, team, f"W{i}") for i in range(3)}
        first = await api.get("/v1/workspaces?page_size=2", headers=_as(team, "owner"))
        assert first.status_code == 200, first.text
        token = first.json()["next_page_token"]
        assert token
        second = await api.get(
            f"/v1/workspaces?page_size=2&page_token={token}", headers=_as(team, "owner")
        )
        assert second.status_code == 200, second.text
        assert second.json()["next_page_token"] == ""
        seen = [w["id"] for w in first.json()["items"] + second.json()["items"]]
        assert set(seen) == ids and len(seen) == 3


@pytest.mark.req("AC-02-06-02")
async def test_tiles_positions_and_dependencies(team: Team, seed: Seed) -> None:
    owner = _as(team, "owner")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        a = await _tile(api, team, workspace_id, title="A")
        b = await _tile(api, team, workspace_id, title="B", depends_on=[a["id"]])
        c = await _tile(api, team, workspace_id, title="C", depends_on=[b["id"]])
        assert (a["position"], b["position"], c["position"]) == (0, 1, 2)
        assert a["stale"] is False and b["latest_snapshot_id"] is None

        # Inserting at 0 moves the others down.
        top = await _tile(api, team, workspace_id, kind="text", spec={"md": "#"}, position=0)
        detail = (await api.get(f"/v1/workspaces/{workspace_id}", headers=owner)).json()
        assert detail["tile_count"] == 4
        assert [t["id"] for t in detail["tiles"]] == [top["id"], a["id"], b["id"], c["id"]]

        # Moving C to the top closes the gap it left.
        moved = await api.patch(f"/v1/tiles/{c['id']}", headers=owner, json={"position": 0})
        assert moved.status_code == 200, moved.text
        detail = (await api.get(f"/v1/workspaces/{workspace_id}", headers=owner)).json()
        assert [t["id"] for t in detail["tiles"]] == [c["id"], top["id"], a["id"], b["id"]]
        assert [t["position"] for t in detail["tiles"]] == [0, 1, 2, 3]

        edited = await api.patch(
            f"/v1/tiles/{a['id']}", headers=owner, json={"spec": {"sql": "select 2"}}
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["stale"] is True
        stale = {
            t["id"]: t["stale"]
            for t in (await api.get(f"/v1/workspaces/{workspace_id}", headers=owner)).json()[
                "tiles"
            ]
        }
        assert stale == {a["id"]: True, b["id"]: True, c["id"]: True, top["id"]: False}

        cycle = await api.patch(
            f"/v1/tiles/{a['id']}", headers=owner, json={"depends_on": [c["id"]]}
        )
        assert cycle.status_code == 422, cycle.text
        assert cycle.json()["code"] == "business_rule_violated"

        stranger = await api.post(
            f"/v1/workspaces/{workspace_id}/tiles",
            headers=owner,
            json={"kind": "sql", "spec": {}, "depends_on": [str(uuid.uuid4())]},
        )
        assert stranger.status_code == 422
        assert stranger.json()["code"] == "validation_failed"

        run = await api.post(f"/v1/tiles/{a['id']}:run", headers=owner)
        assert run.status_code == 202, run.text
        assert run.headers["Location"] == f"/v1/workspaces/{workspace_id}"
        assert run.json()["id"] == a["id"] and run.json()["poll_after_ms"] > 0
        [(event, aggregate, payload)] = _events(seed, a["id"])
        assert (event, aggregate) == ("tile.run_requested", "tile")
        assert payload["tile_ids"] == [a["id"], b["id"], c["id"]]
        assert payload["requested_by"] == str(team.owner)


@pytest.mark.req("AC-02-02-01", "AC-02-02-07")
async def test_refresh_runs_in_dependency_order(team: Team, seed: Seed) -> None:
    owner = _as(team, "owner")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        empty = await api.post(f"/v1/workspaces/{workspace_id}:refresh", headers=owner)
        assert empty.status_code == 409
        child = await _tile(api, team, workspace_id, title="child")
        root = await _tile(api, team, workspace_id, title="root")
        linked = await api.patch(
            f"/v1/tiles/{child['id']}", headers=owner, json={"depends_on": [root["id"]]}
        )
        assert linked.status_code == 200, linked.text

        refreshed = await api.post(
            f"/v1/workspaces/{workspace_id}:refresh", headers=owner, json={"as_of": "2026-09-30"}
        )
        assert refreshed.status_code == 202, refreshed.text
        assert refreshed.headers["Location"] == f"/v1/workspaces/{workspace_id}"
        [(event, _, payload)] = _events(seed, workspace_id)
        assert event == "workspace.refresh_requested"
        assert payload["tile_ids"] == [root["id"], child["id"]]
        assert payload["as_of"] == "2026-09-30"

        # AC-02-02-07: a second refresh while the first runs is refused, not run alongside; the
        # worker runs a refresh's tiles one after another (never more than 8 at once).
        again = await api.post(f"/v1/workspaces/{workspace_id}:refresh", headers=owner)
        assert again.status_code == 409 and again.json()["code"] == "invalid_state"
        assert len(_events(seed, workspace_id)) == 1
        # Once it has finished, the next one is taken.
        _sql(
            seed,
            "UPDATE workspace.workspace SET last_refreshed_at = now() + interval '1 second'"
            " WHERE id = %s",
            workspace_id,
        )
        later = await api.post(f"/v1/workspaces/{workspace_id}:refresh", headers=owner)
        assert later.status_code == 202, later.text


@pytest.mark.req("AC-02-01-02")
async def test_a_period_parameter_reruns_the_metric_tiles_and_what_is_built_on_them(
    team: Team, seed: Seed
) -> None:
    owner = _as(team, "owner")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        metric = await _tile(api, team, workspace_id, kind="question", spec={"question": "Dư nợ"})
        chart = await _tile(
            api, team, workspace_id, kind="chart", spec={"type": "bar"}, depends_on=[metric["id"]]
        )
        branch = await _tile(api, team, workspace_id, kind="sql", spec={"sql": "select 1"})
        url = f"/v1/workspaces/{workspace_id}"
        bad = await api.patch(url, headers=owner, json={"params": {"period": "tháng 8"}})
        assert bad.status_code == 422, bad.text
        _sql(seed, "UPDATE workspace.tile SET stale = false WHERE workspace_id = %s", workspace_id)
        set_period = await api.patch(url, headers=owner, json={"params": {"period": "2026-08"}})
        assert set_period.status_code == 200, set_period.text
        stale = {t["id"]: t["stale"] for t in (await api.get(url, headers=owner)).json()["tiles"]}
        # The metric tile is compiled again for August, the chart drawn from it with it; a tile
        # the period does not cut keeps its result.
        assert stale == {metric["id"]: True, chart["id"]: True, branch["id"]: False}


@pytest.mark.req("AC-02-01-07")
async def test_two_hundred_tiles_at_most(team: Team, seed: Seed) -> None:
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        _sql(seed, "UPDATE workspace.workspace SET tile_count = 200 WHERE id = %s", workspace_id)
        refused = await api.post(
            f"/v1/workspaces/{workspace_id}/tiles",
            headers=_as(team, "owner"),
            json={"kind": "text", "spec": {}},
        )
        assert refused.status_code == 422, refused.text
        assert refused.json()["code"] == "business_rule_violated"


@pytest.mark.req("AC-02-01-05")
async def test_a_workspace_lives_in_one_data_space(team: Team) -> None:
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        elsewhere = _as(team, "owner", team.other_space)
        assert (
            await api.get(f"/v1/workspaces/{workspace_id}", headers=elsewhere)
        ).status_code == 404
        added = await api.post(
            f"/v1/workspaces/{workspace_id}/tiles",
            headers=elsewhere,
            json={"kind": "sql", "spec": {}},
        )
        assert added.status_code == 404
        listed = await api.get("/v1/workspaces", headers=elsewhere)
        assert listed.json()["items"] == []


async def test_archived_workspace_is_read_only(team: Team, seed: Seed) -> None:
    owner = _as(team, "owner")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        tile = await _tile(api, team, workspace_id)
        archived = await api.patch(
            f"/v1/workspaces/{workspace_id}", headers=owner, json={"status": "archived"}
        )
        assert archived.status_code == 200, archived.text
        assert archived.json()["status"] == "archived"
        assert (
            await api.patch(f"/v1/workspaces/{workspace_id}", headers=owner, json={"title": "x"})
        ).status_code == 409
        added = await api.post(
            f"/v1/workspaces/{workspace_id}/tiles", headers=owner, json={"kind": "text", "spec": {}}
        )
        assert added.status_code == 409
        assert added.json()["code"] == "invalid_state"
        assert (await api.post(f"/v1/tiles/{tile['id']}:run", headers=owner)).status_code == 409

        back = await api.patch(
            f"/v1/workspaces/{workspace_id}",
            headers=owner,
            json={"status": "active", "params": {"region": "Bắc"}},
        )
        assert back.status_code == 200, back.text
        detail = (await api.get(f"/v1/workspaces/{workspace_id}", headers=owner)).json()
        # New session parameters put every tile up for a rerun (UC-02-01 step 4).
        assert detail["params"] == {"region": "Bắc"} and detail["tiles"][0]["stale"] is True
        assert [(e, p["status"]) for e, _, p in _events(seed, workspace_id)] == [
            ("workspace.status_changed", "archived"),
            ("workspace.status_changed", "active"),
        ]


@pytest.mark.req("AC-02-03-02")
async def test_a_shared_tile_on_data_hidden_from_the_reader_says_so(team: Team, seed: Seed) -> None:
    owner, peer = _as(team, "owner"), _as(team, "peer")

    def dataset(name: str) -> uuid.UUID:
        return seed.row(
            "catalog.dataset",
            org_id=team.org,
            data_space_id=team.space,
            origin="derived",
            schema_name="silver",
            table_name=f"{name}_{team.tag}",
        )

    detail, totals = dataset("du_no_chi_tiet"), dataset("tong_hop")
    # The detailed balances' customer columns are hidden from the peer.
    seed.row(
        "governance.access_policy",
        org_id=team.org,
        data_space_id=team.space,
        dataset_id=detail,
        name="Ẩn khách hàng",
        kind="column",
        columns=["customer_name"],
        applies_to=json.dumps({"user_ids": [str(team.peer)]}),
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=team.owner,
    )
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        hidden_tile = await _tile(api, team, workspace_id, title="Dư nợ chi tiết")
        open_tile = await _tile(api, team, workspace_id, title="Tổng hợp")
        for tile, read in ((hidden_tile, detail), (open_tile, totals)):
            snapshot = str(uuid.uuid4())
            _sql(
                seed,
                "INSERT INTO workspace.tile_snapshot (id, org_id, tile_id, query_run_ids, status,"
                " summary) VALUES (%s, %s, %s, '{}', 'ok', %s::jsonb)",
                snapshot,
                str(team.org),
                tile["id"],
                json.dumps({"dataset_versions": [{"dataset_id": str(read), "version": 1}]}),
            )
            _sql(
                seed,
                "UPDATE workspace.tile SET latest_snapshot_id = %s WHERE id = %s",
                snapshot,
                tile["id"],
            )
        grant = {"principal_type": "user", "principal_id": str(team.peer), "permission": "view"}
        shared = await api.put(
            f"/v1/workspaces/{workspace_id}/shares", headers=owner, json={"shares": [grant]}
        )
        assert shared.status_code == 200, shared.text

        def access(body: dict[str, Any]) -> dict[str, str]:
            return {t["id"]: t["access"] for t in body["tiles"]}

        seen = await api.get(f"/v1/workspaces/{workspace_id}", headers=peer)
        assert seen.status_code == 200, seen.text
        assert access(seen.json()) == {hidden_tile["id"]: "denied", open_tile["id"]: "ok"}
        mine = (await api.get(f"/v1/workspaces/{workspace_id}", headers=owner)).json()
        assert set(access(mine).values()) == {"ok"}
        # Nor does the snapshot say what the run found (its columns, counts) to the peer.
        hidden_snap = next(t for t in seen.json()["tiles"] if t["id"] == hidden_tile["id"])
        url = f"/v1/tile-snapshots/{hidden_snap['latest_snapshot_id']}"
        theirs = (await api.get(url, headers=peer)).json()
        assert theirs["summary"] is None and theirs["status"] == "ok"
        listed = (await api.get(f"/v1/tiles/{hidden_tile['id']}/snapshots", headers=peer)).json()
        assert [i["summary"] for i in listed["items"]] == [None]
        assert (await api.get(url, headers=owner)).json()["summary"]["dataset_versions"]
        # A row policy limits what the peer may see of the totals too.
        seed.row(
            "governance.access_policy",
            org_id=team.org,
            data_space_id=team.space,
            dataset_id=totals,
            name="Chỉ miền Bắc",
            kind="row",
            condition_expr="region = 'Bắc'",
            applies_to=json.dumps({"user_ids": [str(team.peer)]}),
            status="active",
            simulated_at="2026-10-17T08:00:00Z",
            activated_at="2026-10-17T09:00:00Z",
            activated_by=team.owner,
        )
        again = (await api.get(f"/v1/workspaces/{workspace_id}", headers=peer)).json()
        assert set(access(again).values()) == {"denied"}


@pytest.mark.req("AC-02-03-01")
async def test_sharing_grants_levels_and_revocation(team: Team, seed: Seed) -> None:
    owner, peer = _as(team, "owner"), _as(team, "peer")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        tile = await _tile(api, team, workspace_id)
        grant = {"principal_type": "user", "principal_id": str(team.peer), "permission": "view"}
        shared = await api.put(
            f"/v1/workspaces/{workspace_id}/shares",
            headers=owner,
            json={"shares": [{**grant, "expires_at": "2099-01-01T00:00:00Z"}]},
        )
        assert shared.status_code == 200, shared.text
        [share] = shared.json()["items"]
        assert share["permission"] == "view" and share["granted_by"] == str(team.owner)

        seen = await api.get(f"/v1/workspaces/{workspace_id}", headers=peer)
        assert seen.status_code == 200, seen.text
        assert seen.json()["permission"] == "view"
        assert {(p["principal_id"], p["role"]) for p in seen.json()["participants"]} == {
            (str(team.owner), "owner"),
            (str(team.peer), "viewer"),
        }
        assert [
            w["id"] for w in (await api.get("/v1/workspaces", headers=peer)).json()["items"]
        ] == [workspace_id]
        # A viewer refreshes (with its own rights, BR-07) but does not edit or comment.
        assert (
            await api.post(f"/v1/workspaces/{workspace_id}:refresh", headers=peer)
        ).status_code == 202
        edit = await api.post(
            f"/v1/workspaces/{workspace_id}/tiles", headers=peer, json={"kind": "text", "spec": {}}
        )
        assert edit.status_code == 403 and edit.json()["code"] == "forbidden"
        comment = await api.post(
            f"/v1/tiles/{tile['id']}/comments", headers=peer, json={"body": "?"}
        )
        assert comment.status_code == 403

        upgraded = await api.put(
            f"/v1/workspaces/{workspace_id}/shares",
            headers=owner,
            json={"shares": [{**grant, "permission": "comment"}]},
        )
        assert upgraded.status_code == 200, upgraded.text
        comment = await api.post(
            f"/v1/tiles/{tile['id']}/comments", headers=peer, json={"body": "Số này lấy từ đâu?"}
        )
        assert comment.status_code == 201, comment.text

        revoked = await api.delete(
            f"/v1/workspaces/{workspace_id}/shares/{team.peer}", headers=owner
        )
        assert revoked.status_code == 204, revoked.text
        assert (await api.get(f"/v1/workspaces/{workspace_id}", headers=peer)).status_code == 404
        again = await api.delete(f"/v1/workspaces/{workspace_id}/shares/{team.peer}", headers=owner)
        assert again.status_code == 404

    events = [e for e, _, _ in _events(seed, share["id"])]
    assert events == [
        "workspace_share.granted",
        "workspace_share.granted",
        "workspace_share.revoked",
    ]


@pytest.mark.req("AC-02-03-06")
async def test_an_expired_share_no_longer_opens_the_workspace(team: Team, seed: Seed) -> None:
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        shared = await api.put(
            f"/v1/workspaces/{workspace_id}/shares",
            headers=_as(team, "owner"),
            json={
                "shares": [
                    {"principal_type": "user", "principal_id": str(team.peer), "permission": "edit"}
                ]
            },
        )
        assert shared.status_code == 200, shared.text
        _sql(
            seed,
            "UPDATE workspace.workspace_share SET expires_at = now() - interval '1 minute' WHERE workspace_id = %s",
            workspace_id,
        )
        peer = _as(team, "peer")
        assert (await api.get(f"/v1/workspaces/{workspace_id}", headers=peer)).status_code == 404
        assert (await api.get("/v1/workspaces", headers=peer)).json()["items"] == []


async def test_only_the_owner_decides_who_gets_in(team: Team, seed: Seed) -> None:
    # UC-02-03: an editor who could rewrite the share list could lift their own expiry (BR-89),
    # remove other people or seat new editors.
    owner, peer = _as(team, "owner"), _as(team, "peer")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        grant = {
            "principal_type": "user",
            "principal_id": str(team.peer),
            "permission": "edit",
            "expires_at": "2099-01-01T00:00:00Z",
        }
        shared = await api.put(
            f"/v1/workspaces/{workspace_id}/shares", headers=owner, json={"shares": [grant]}
        )
        assert shared.status_code == 200, shared.text
        lifted = await api.put(
            f"/v1/workspaces/{workspace_id}/shares",
            headers=peer,
            json={"shares": [{**grant, "expires_at": None}]},
        )
        assert lifted.status_code == 403, lifted.text
        removed = await api.delete(
            f"/v1/workspaces/{workspace_id}/shares/{team.peer}", headers=peer
        )
        assert removed.status_code == 403, removed.text
        seated = await api.post(
            f"/v1/workspaces/{workspace_id}/participants",
            headers=peer,
            json={"principal_type": "user", "principal_id": str(uuid.uuid4()), "role": "editor"},
        )
        assert seated.status_code == 403, seated.text
    with seed.conn.cursor() as cur:
        cur.execute(
            "SELECT expires_at FROM workspace.workspace_share WHERE principal_id = %s",
            (str(team.peer),),
        )
        [(expires,)] = cur.fetchall()
    assert expires is not None


async def test_participants(team: Team, seed: Seed) -> None:
    owner = _as(team, "owner")
    agent = _agent(seed, team)
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        body = {"principal_type": "agent", "principal_id": agent, "role": "agent_helper"}
        added = await api.post(
            f"/v1/workspaces/{workspace_id}/participants", headers=owner, json=body
        )
        assert added.status_code == 201, added.text
        assert added.json()["role"] == "agent_helper"
        twice = await api.post(
            f"/v1/workspaces/{workspace_id}/participants", headers=owner, json=body
        )
        assert twice.status_code == 409

        # An invited editor edits without a share.
        editor = await api.post(
            f"/v1/workspaces/{workspace_id}/participants",
            headers=owner,
            json={"principal_type": "user", "principal_id": str(team.peer), "role": "editor"},
        )
        assert editor.status_code == 201, editor.text
        # The list says who works in it (the owner, the editor, the agent) without a read each.
        listed = await api.get("/v1/workspaces", headers=owner)
        [row] = [w for w in listed.json()["items"] if w["id"] == workspace_id]
        assert row["participant_counts"] == {"people": 2, "agents": 1}
        tile = await api.post(
            f"/v1/workspaces/{workspace_id}/tiles",
            headers=_as(team, "peer"),
            json={"kind": "text", "spec": {}},
        )
        assert tile.status_code == 201, tile.text

    [(event, aggregate, payload)] = _events(seed, added.json()["id"])
    assert (event, aggregate) == ("ws_participant.added", "ws_participant")
    assert payload["principal_id"] == agent and payload["role"] == "agent_helper"


@pytest.mark.req("AC-02-05-01", "AC-02-05-02", "AC-02-05-03")
async def test_comments_mentions_and_assigned_work(team: Team, seed: Seed) -> None:
    owner, peer = _as(team, "owner"), _as(team, "peer")
    agent = _agent(seed, team)
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        tile = await _tile(api, team, workspace_id)
        await api.post(
            f"/v1/workspaces/{workspace_id}/participants",
            headers=owner,
            json={"principal_type": "agent", "principal_id": agent, "role": "agent_helper"},
        )
        await api.put(
            f"/v1/workspaces/{workspace_id}/shares",
            headers=owner,
            json={
                "shares": [
                    {
                        "principal_type": "user",
                        "principal_id": str(team.peer),
                        "permission": "comment",
                    }
                ]
            },
        )
        created = await api.post(
            f"/v1/tiles/{tile['id']}/comments",
            headers=owner,
            json={
                "body": "Kiểm tra lại số tháng 9",
                "mentions": [str(team.peer), agent],
                "assignee_id": str(team.peer),
                "due_at": "2026-10-15T17:00:00+07:00",
            },
        )
        assert created.status_code == 201, created.text
        comment = created.json()
        assert comment["status"] == "open" and comment["assignee_id"] == str(team.peer)

        reply = await api.post(
            f"/v1/tiles/{tile['id']}/comments",
            headers=peer,
            json={"body": "Đã xem", "parent_id": comment["id"]},
        )
        assert reply.status_code == 201, reply.text
        bad_parent = await api.post(
            f"/v1/tiles/{tile['id']}/comments",
            headers=peer,
            json={"body": "x", "parent_id": str(uuid.uuid4())},
        )
        assert bad_parent.status_code == 422

        # The assignee closes the task but does not rewrite the author's text.
        rewrite = await api.patch(
            f"/v1/comments/{comment['id']}", headers=peer, json={"body": "khác"}
        )
        assert rewrite.status_code == 403 and rewrite.json()["code"] == "forbidden"
        done = await api.patch(
            f"/v1/comments/{comment['id']}", headers=peer, json={"status": "done"}
        )
        assert done.status_code == 200, done.text
        assert done.json()["status"] == "done" and done.json()["resolved_at"] is not None
        # The owner neither wrote the reply nor is assigned to it.
        foreign = await api.patch(
            f"/v1/comments/{reply.json()['id']}", headers=owner, json={"status": "done"}
        )
        assert foreign.status_code == 403

    events = _events(seed, comment["id"])
    assert [e for e, _, _ in events] == ["ws_comment.created", "ws_comment.status_changed"]
    created_payload = events[0][2]
    assert created_payload["agent_mentions"] == [agent]
    assert created_payload["assignee_id"] == str(team.peer)
    assert events[1][2]["status"] == "done"


@pytest.mark.req("AC-02-07-06", "AC-02-07-01")
async def test_session_report_checks_and_publication(team: Team, seed: Seed) -> None:
    owner, peer = _as(team, "owner"), _as(team, "peer")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        tile = await _tile(api, team, workspace_id)
        bad = await api.post(
            f"/v1/workspaces/{workspace_id}/reports",
            headers=owner,
            json={"title": "T9", "tile_ids": [str(uuid.uuid4())]},
        )
        assert bad.status_code == 422
        created = await api.post(
            f"/v1/workspaces/{workspace_id}/reports",
            headers=owner,
            json={"title": "Báo cáo T9", "tile_ids": [tile["id"]]},
        )
        assert created.status_code == 201, created.text
        report = created.json()
        assert (report["status"], report["version"]) == ("draft", 1)
        second = await api.post(
            f"/v1/workspaces/{workspace_id}/reports", headers=owner, json={"title": "Bản 2"}
        )
        assert second.json()["version"] == 2

        early = await api.post(f"/v1/session-reports/{report['id']}:publish", headers=peer, json={})
        assert early.status_code == 409 and early.json()["code"] == "invalid_state"

        checking = await api.post(f"/v1/session-reports/{report['id']}:check", headers=owner)
        assert checking.status_code == 202, checking.text
        assert checking.headers["Location"] == f"/v1/session-reports/{report['id']}"
        assert checking.json()["status"] == "checking"
        assert (
            await api.post(f"/v1/session-reports/{report['id']}:check", headers=owner)
        ).status_code == 409

        # The checks worker found a number without grounding.
        _sql(
            seed,
            """UPDATE workspace.session_report SET status = 'ready',
               checks = '{"grounding": {"status": "fail"}, "filed": "pass", "access": "pass", "personal_data": "pass"}'
               WHERE id = %s""",
            report["id"],
        )
        ungrounded = await api.post(
            f"/v1/session-reports/{report['id']}:publish", headers=peer, json={}
        )
        assert (
            ungrounded.status_code == 422 and ungrounded.json()["code"] == "business_rule_violated"
        )

        _sql(
            seed,
            """UPDATE workspace.session_report SET
               checks = '{"grounding": "pass", "filed": "pass", "access": "pass", "personal_data": "pass"}'
               WHERE id = %s""",
            report["id"],
        )
        _drawn(seed, team, report["id"], tile["id"], None)
        recipients = {
            "recipients": [{"principal_type": "group", "principal_id": str(uuid.uuid4())}]
        }
        # The author's own :publish only asks for approval.
        asked = await api.post(
            f"/v1/session-reports/{report['id']}:publish", headers=owner, json=recipients
        )
        assert asked.status_code == 200, asked.text
        assert asked.json()["status"] == "pending_approval" and asked.json()["published_at"] is None
        assert (
            await api.post(f"/v1/session-reports/{report['id']}:publish", headers=owner, json={})
        ).status_code == 409

        published = await api.post(
            f"/v1/session-reports/{report['id']}:publish", headers=peer, json=recipients
        )
        assert published.status_code == 200, published.text
        assert published.json()["status"] == "published"
        assert published.json()["approved_by"] == str(team.peer)

    events = _events(seed, report["id"])
    assert [(e, p.get("status")) for e, _, p in events] == [
        ("session_report.created", None),
        ("session_report.status_changed", "checking"),
        ("session_report.status_changed", "pending_approval"),
        ("session_report.status_changed", "published"),
    ]
    assert events[0][2]["tile_ids"] == [tile["id"]]
    assert events[3][2]["recipients"][0]["principal_type"] == "group"


@pytest.mark.req("AC-02-07-06")
async def test_session_report_approve_self_approved_when_the_org_allows_it(
    team: Team, seed: Seed, self_approvals: Any
) -> None:
    seed.allow_self_approval(team.org)
    owner = _as(team, "owner")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        tile = await _tile(api, team, workspace_id)
        created = await api.post(
            f"/v1/workspaces/{workspace_id}/reports",
            headers=owner,
            json={"title": "Báo cáo T9", "tile_ids": [tile["id"]]},
        )
        assert created.status_code == 201, created.text
        report = created.json()
        _sql(
            seed,
            """UPDATE workspace.session_report SET status = 'ready',
               checks = '{"grounding": "pass", "filed": "pass", "access": "pass", "personal_data": "pass"}'
               WHERE id = %s""",
            report["id"],
        )
        _drawn(seed, team, report["id"], tile["id"], None)
        # The author's own :publish publishes: the org takes the author as the approver too.
        published = await api.post(
            f"/v1/session-reports/{report['id']}:publish", headers=owner, json={}
        )
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"
    assert published.json()["approved_by"] == str(team.owner)
    assert self_approvals(team.org) == ["session_report.approve"]


async def test_workspace_isolation_between_orgs(team: Team, seed: Seed) -> None:
    other = _team(seed)
    async with _api(team) as api:
        workspace_id = await _workspace(api, team, "Riêng tư")
    async with _api(other) as other_api:
        response = await other_api.get(
            f"/v1/workspaces/{workspace_id}", headers=_as(other, "owner")
        )
    assert response.status_code == 404, response.text


@pytest.mark.req("AC-01-05-07", "AC-02-07-07")
async def test_a_report_built_on_an_answer_under_review_is_not_published(
    team: Team, seed: Seed
) -> None:
    owner, peer = _as(team, "owner"), _as(team, "peer")
    # An answer read from a query run, reported wrong by its asker and not decided yet.
    conversation = seed.row(
        "qa.conversation", org_id=team.org, data_space_id=team.space, user_id=team.owner
    )
    question = seed.row(
        "qa.question", org_id=team.org, conversation_id=conversation, seq=1, text="Nợ xấu T9"
    )
    plan = seed.row("qa.plan", org_id=team.org, question_id=question, chips="[]")
    answer = seed.row("qa.answer", org_id=team.org, question_id=question, plan_id=plan, text="2,3%")
    run = seed.row(
        "query.query_run",
        org_id=team.org,
        data_space_id=team.space,
        caller_kind="question",
        caller_id=question,
        principal_id=team.owner,
        route="live",
        sql_generated="select 1",
        sql_executed="select 1",
        status="succeeded",
    )
    report_wrong = seed.row(
        "qa.feedback",
        org_id=team.org,
        answer_id=answer,
        user_id=team.owner,
        rating="wrong",
        error_kind="wrong_number",
        status="open",
    )
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        tile = await _tile(api, team, workspace_id)
        snapshot = str(uuid.uuid4())
        _sql(
            seed,
            "INSERT INTO workspace.tile_snapshot (id, org_id, tile_id, query_run_ids, status)"
            " VALUES (%s, %s, %s, ARRAY[%s]::uuid[], 'ok')",
            snapshot,
            str(team.org),
            tile["id"],
            str(run),
        )
        _sql(
            seed,
            "UPDATE workspace.tile SET latest_snapshot_id = %s WHERE id = %s",
            snapshot,
            tile["id"],
        )
        created = await api.post(
            f"/v1/workspaces/{workspace_id}/reports",
            headers=owner,
            json={"title": "Báo cáo T9", "tile_ids": [tile["id"]]},
        )
        report = created.json()
        _sql(
            seed,
            """UPDATE workspace.session_report SET status = 'ready',
               checks = '{"grounding": "pass", "filed": "pass", "access": "pass", "personal_data": "pass"}'
               WHERE id = %s""",
            report["id"],
        )
        # A report with no recorded source is not cleared for publication.
        unknown = await api.post(
            f"/v1/session-reports/{report['id']}:publish", headers=peer, json={}
        )
        assert unknown.status_code == 409, unknown.text
        # Drafted from the snapshot whose run the answer under review read; the tile has been
        # run again since, and that later result is not what the report says.
        _drawn(seed, team, report["id"], tile["id"], snapshot)
        later = str(uuid.uuid4())
        _sql(
            seed,
            "INSERT INTO workspace.tile_snapshot (id, org_id, tile_id, query_run_ids, status)"
            " VALUES (%s, %s, %s, '{}', 'ok')",
            later,
            str(team.org),
            tile["id"],
        )
        _sql(
            seed,
            "UPDATE workspace.tile SET latest_snapshot_id = %s WHERE id = %s",
            later,
            tile["id"],
        )
        # The answer shows "đang kiểm tra" to anyone who reads it, the peer included.
        shown = await api.get(f"/v1/answers/{answer}", headers=peer)
        assert shown.status_code == 200, shown.text
        assert shown.json()["under_review"] is True
        held = await api.post(f"/v1/session-reports/{report['id']}:publish", headers=peer, json={})
        assert held.status_code == 422 and held.json()["code"] == "business_rule_violated"
        assert "under review" in held.json()["detail"]
        # Rejected, the label is gone (AC-01-05-04) and the report goes out.
        _sql(
            seed,
            "UPDATE qa.feedback SET status = 'rejected', reviewer_id = %s, decided_at = now()"
            " WHERE id = %s",
            str(team.peer),
            str(report_wrong),
        )
        assert (await api.get(f"/v1/answers/{answer}", headers=peer)).json()[
            "under_review"
        ] is False
        published = await api.post(
            f"/v1/session-reports/{report['id']}:publish", headers=peer, json={}
        )
        assert published.status_code == 200, published.text
        assert published.json()["status"] == "published"


async def test_tile_snapshot_versions_are_readable(team: Team, seed: Seed) -> None:
    """R1-13: each tile run is a versioned artifact; list and get keep version numbers."""
    owner = _as(team, "owner")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        tile = await _tile(api, team, workspace_id, kind="sql", spec={"sql": "select 1"})
        tile_id = tile["id"]
        first, second = str(uuid.uuid4()), str(uuid.uuid4())
        with seed.conn.cursor() as cur:
            cur.execute(
                "INSERT INTO workspace.tile_snapshot"
                " (id, org_id, tile_id, query_run_ids, status, summary, created_at)"
                " VALUES (%s, %s, %s, '{}', 'ok', %s::jsonb, now() - interval '2 minutes')",
                (first, str(team.org), tile_id, json.dumps({"row_count": 1})),
            )
            cur.execute(
                "INSERT INTO workspace.tile_snapshot"
                " (id, org_id, tile_id, query_run_ids, status, summary, created_at)"
                " VALUES (%s, %s, %s, '{}', 'failed', %s::jsonb, now() - interval '1 minute')",
                (second, str(team.org), tile_id, json.dumps({"row_count": 0})),
            )
            cur.execute(
                "UPDATE workspace.tile SET latest_snapshot_id = %s WHERE id = %s",
                (second, tile_id),
            )

        listed = await api.get(f"/v1/tiles/{tile_id}/snapshots", headers=owner)
        assert listed.status_code == 200, listed.text
        items = listed.json()["items"]
        assert [(i["id"], i["version"], i["status"], i["is_latest"]) for i in items] == [
            (first, 1, "ok", False),
            (second, 2, "failed", True),
        ]

        got = await api.get(f"/v1/tile-snapshots/{first}", headers=owner)
        assert got.status_code == 200, got.text
        assert got.json()["version"] == 1 and got.json()["is_latest"] is False

        peer = await api.get(f"/v1/tiles/{tile_id}/snapshots", headers=_as(team, "peer"))
        assert peer.status_code == 404
        other_org = _team(seed)
        async with _api(other_org) as other_api:
            hidden = await other_api.get(
                f"/v1/tile-snapshots/{second}", headers=_as(other_org, "owner")
            )
        assert hidden.status_code == 404


@pytest.mark.req("AC-02-05-05", "AC-02-05-06", "AC-02-05-07")
async def test_a_comment_asks_before_mentioning_an_outsider_links_numbers_and_ages_with_its_tile(
    team: Team, seed: Seed
) -> None:
    owner, peer = _as(team, "owner"), _as(team, "peer")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        tile = await _tile(api, team, workspace_id, title="Dư nợ")
        url = f"/v1/tiles/{tile['id']}/comments"

        # AC-02-05-05: the peer cannot open the session; the author is asked first.
        asked = await api.post(
            url, headers=owner, json={"body": "Xem giúp", "mentions": [str(team.peer)]}
        )
        assert asked.status_code == 422, asked.text
        assert [(e["code"], e["message"]) for e in asked.json()["errors"]] == [
            ("not_shared", str(team.peer))
        ]
        assert (await api.get(f"/v1/workspaces/{workspace_id}", headers=peer)).status_code == 404
        shared = await api.post(
            url,
            headers=owner,
            json={"body": "Xem giúp", "mentions": [str(team.peer)], "share_mentions": True},
        )
        assert shared.status_code == 201, shared.text
        assert (await api.get(f"/v1/workspaces/{workspace_id}", headers=peer)).status_code == 200

        # AC-02-05-07: a quoted number is a link to the tile, never its value.
        quote = f"Số này {{{{tile:{tile['id']}}}}} lệch so với tháng trước"
        quoted = await api.post(url, headers=owner, json={"body": quote})
        assert quoted.status_code == 201, quoted.text
        with seed.conn.cursor() as cur:
            cur.execute(
                "SELECT body FROM workspace.ws_comment WHERE id = %s", (quoted.json()["id"],)
            )
            assert cur.fetchone() == (quote,)
        elsewhere = await api.post(
            url, headers=owner, json={"body": f"{{{{tile:{uuid.uuid4()}}}}}"}
        )
        assert elsewhere.status_code == 422

        # AC-02-05-06: once the tile has a newer result, the comments say it changed.
        listed = (await api.get(url, headers=owner)).json()["items"]
        assert listed and not any(c["tile_changed"] for c in listed)
        snapshot = str(uuid.uuid4())
        _sql(
            seed,
            "INSERT INTO workspace.tile_snapshot (id, org_id, tile_id, query_run_ids, status,"
            " created_at) VALUES (%s, %s, %s, '{}', 'ok', now() + interval '1 minute')",
            snapshot,
            str(team.org),
            tile["id"],
        )
        _sql(
            seed,
            "UPDATE workspace.tile SET latest_snapshot_id = %s WHERE id = %s",
            snapshot,
            tile["id"],
        )
        listed = (await api.get(url, headers=owner)).json()["items"]
        assert listed and all(c["tile_changed"] for c in listed)


@pytest.mark.req("AC-02-06-03")
async def test_a_dismissed_suggestion_leaves_no_tile_and_an_accepted_one_stays(
    team: Team, seed: Seed
) -> None:
    owner = _as(team, "owner")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)

        def suggested(position: int, title: str) -> str:
            tile = str(uuid.uuid4())
            _sql(
                seed,
                "INSERT INTO workspace.tile (id, org_id, workspace_id, position, kind, title, spec,"
                " author_kind, agent_suggestion_state) VALUES (%s, %s, %s, %s, 'sql', %s,"
                " '{\"sql\": \"select 1\"}', 'agent', 'suggested')",
                tile,
                str(team.org),
                workspace_id,
                position,
                title,
            )
            _sql(
                seed,
                "UPDATE workspace.workspace SET tile_count = tile_count + 1 WHERE id = %s",
                workspace_id,
            )
            return tile

        check = suggested(0, "Kiểm tra với số đã nộp")
        other = suggested(1, "Phân rã theo sản phẩm")
        url = f"/v1/workspaces/{workspace_id}"
        dismissed = await api.patch(
            f"/v1/tiles/{check}", headers=owner, json={"agent_suggestion_state": "dismissed"}
        )
        assert dismissed.status_code == 200, dismissed.text
        accepted = await api.patch(
            f"/v1/tiles/{other}", headers=owner, json={"agent_suggestion_state": "accepted"}
        )
        assert accepted.status_code == 200, accepted.text
        tiles = (await api.get(url, headers=owner)).json()["tiles"]
        # The dismissed one is gone; the accepted one is a tile of the notebook like any other.
        assert [(t["id"], t["agent_suggestion_state"]) for t in tiles] == [(other, "accepted")]
        again = await api.patch(
            f"/v1/tiles/{other}", headers=owner, json={"agent_suggestion_state": "dismissed"}
        )
        assert again.status_code == 409


@pytest.mark.req("AC-02-06-01")
async def test_a_question_tile_is_asked_of_an_invited_agent_only(team: Team, seed: Seed) -> None:
    owner = _as(team, "owner")
    agent = _agent(seed, team)
    # An agent of another Data Space is neither invited nor asked.
    stranger = _agent(seed, team, team.other_space)
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        elsewhere = await api.post(
            f"/v1/workspaces/{workspace_id}/participants",
            headers=owner,
            json={"principal_type": "agent", "principal_id": stranger, "role": "agent_helper"},
        )
        assert elsewhere.status_code == 422, elsewhere.text
        invited = await api.post(
            f"/v1/workspaces/{workspace_id}/participants",
            headers=owner,
            json={"principal_type": "agent", "principal_id": agent, "role": "agent_helper"},
        )
        assert invited.status_code == 201, invited.text
        url = f"/v1/workspaces/{workspace_id}/tiles"
        ask = {"kind": "question", "spec": {"question": "Phân rã NPL theo vùng và sản phẩm"}}
        refused = await api.post(
            url, headers=owner, json={**ask, "spec": {**ask["spec"], "agent_id": stranger}}
        )
        assert refused.status_code == 422, refused.text
        asked = await api.post(
            url, headers=owner, json={**ask, "spec": {**ask["spec"], "agent_id": agent}}
        )
        assert asked.status_code == 201, asked.text
        [(event, _, payload)] = [
            e for e in _events(seed, asked.json()["id"]) if e[0] == "tile.agent_requested"
        ]
        assert payload["agent_id"] == agent and payload["requested_by"] == str(team.owner)


@pytest.mark.req("AC-02-06-07")
async def test_a_tile_being_edited_is_held_for_five_minutes(team: Team, seed: Seed) -> None:
    owner, peer = _as(team, "owner"), _as(team, "peer")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        tile = await _tile(api, team, workspace_id)
        grant = {"principal_type": "user", "principal_id": str(team.peer), "permission": "edit"}
        shared = await api.put(
            f"/v1/workspaces/{workspace_id}/shares", headers=owner, json={"shares": [grant]}
        )
        assert shared.status_code == 200, shared.text
        url = f"/v1/tiles/{tile['id']}"
        mine = await api.patch(url, headers=owner, json={"title": "Dư nợ"})
        assert mine.status_code == 200, mine.text
        assert mine.json()["editing_by"] == str(team.owner)
        # The owner keeps editing; the peer is refused while the hold lasts.
        assert (await api.patch(url, headers=owner, json={"title": "Dư nợ T9"})).status_code == 200
        held = await api.patch(url, headers=peer, json={"title": "Của tôi"})
        assert held.status_code == 409 and held.json()["code"] == "conflict", held.text
        # Five minutes without a change: the hold is gone and the peer edits.
        _sql(
            seed,
            "UPDATE workspace.tile SET editing_until = now() - interval '1 second' WHERE id = %s",
            tile["id"],
        )
        theirs = await api.patch(url, headers=peer, json={"title": "Của tôi"})
        assert theirs.status_code == 200, theirs.text
        assert theirs.json()["editing_by"] == str(team.peer)


@pytest.mark.req("AC-02-07-05")
async def test_a_published_report_stays_and_a_change_is_a_new_version_with_its_reason(
    team: Team, seed: Seed
) -> None:
    import psycopg2

    owner = _as(team, "owner")
    async with _api(team) as api:
        workspace_id = await _workspace(api, team)
        tile = await _tile(api, team, workspace_id)
        url = f"/v1/workspaces/{workspace_id}/reports"
        first = (await api.post(url, headers=owner, json={"title": "Báo cáo T9"})).json()
        draft = await api.post(
            url,
            headers=owner,
            json={"title": "Sửa", "revision_of": first["id"], "revision_reason": "Sai số"},
        )
        # Only a published report is revised.
        assert draft.status_code == 422, draft.text
        _sql(
            seed,
            "UPDATE workspace.session_report SET status = 'published', approved_by = %s,"
            " published_at = now() WHERE id = %s",
            str(team.peer),
            first["id"],
        )
        # Whoever writes to it, the published report does not change, nor go.
        for statement in (
            "UPDATE workspace.session_report SET title = 'Khác' WHERE id = %s",
            "DELETE FROM workspace.session_report WHERE id = %s",
        ):
            with pytest.raises(psycopg2.errors.CheckViolation):
                _sql(seed, statement, first["id"])
            seed.conn.rollback()
        reasonless = await api.post(
            url, headers=owner, json={"title": "Sửa", "revision_of": first["id"]}
        )
        assert reasonless.status_code == 422, reasonless.text
        revised = await api.post(
            url,
            headers=owner,
            json={
                "title": "Báo cáo T9 (sửa)",
                "tile_ids": [tile["id"]],
                "revision_of": first["id"],
                "revision_reason": "Dư nợ miền Nam tính thiếu khoản cơ cấu",
            },
        )
        assert revised.status_code == 201, revised.text
        body = revised.json()
        assert body["version"] == 2 and body["revision_of"] == first["id"]
        assert body["revision_reason"] == "Dư nợ miền Nam tính thiếu khoản cơ cấu"
        kept = (await api.get(f"/v1/session-reports/{first['id']}", headers=owner)).json()
        assert (kept["status"], kept["title"]) == ("published", "Báo cáo T9")

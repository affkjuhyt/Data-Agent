"""Creating, editing and retiring an entity (UI-30, UC-07-02) against PostgreSQL: every change
waits for review. A draft is written and sent to review; an active entity keeps its row while its
change, set on pending_change, waits; one change at a time, and the table and key of an entity in
use do not change."""

from __future__ import annotations

import asyncio
import datetime
import json
import uuid
from typing import Any

import httpx
import psycopg2
import pytest

from services.api.app import create_app
from services.api.config import Settings

from .test_context_reads import Ctx, _dataset, client
from .test_context_reads import ctx as ctx

pytestmark = [pytest.mark.integration, pytest.mark.contract]


def _columns(world: Ctx, dataset: uuid.UUID, *names: str) -> None:
    for ordinal, name in enumerate(names, 1):
        world.seed.row(
            "catalog.column_meta",
            org_id=world.org,
            dataset_id=dataset,
            dataset_version=1,
            name=name,
            ordinal=ordinal,
            data_type="text",
            normalized_type="string",
        )


@pytest.fixture
def world(ctx: Ctx) -> Ctx:  # noqa: F811 (the fixture of test_context_reads)
    _columns(ctx, ctx.rows["customers"], "ma_kh", "so_cmnd")
    _columns(ctx, ctx.rows["contracts"], "so_hd", "ma_kh")
    _columns(ctx, ctx.rows["branches"], *(f"c{i}" for i in range(9)), "ma_cn")
    return ctx


def _events(world: Ctx, entity: object, kind: str) -> list[dict[str, Any]]:
    return [payload for event, payload in world.events(entity) if event == kind]


def _row(world: Ctx, code: str, column: str) -> Any:
    return world.one(
        f"SELECT {column} FROM context.semantic_entity WHERE data_space_id = %s AND code = %s",
        world.space,
        code,
    )


def _patch(
    api: httpx.AsyncClient, world: Ctx, key: str, body: dict[str, Any], who: str = "steward"
) -> Any:
    # The conftest's patch sends the ETag of a GET as If-Match, as the frontend does.
    return api.patch(f"/v1/entities/{key}", json=body, headers=world.headers(who))


async def _draft(api: httpx.AsyncClient, world: Ctx, *, cleared: bool = True) -> str:
    made = await api.post(
        "/v1/entities",
        json={
            "code": "chi_nhanh",
            "name": "Chi nhánh",
            "primary_dataset_id": str(world.rows["branches"]),
            "key_columns": ["ma_cn"],
        },
        headers=world.headers("steward"),
    )
    assert made.status_code == 201, made.text
    if cleared:
        # What the worker does when the key check fails or the proposal is decided.
        world.run(
            "UPDATE context.semantic_entity SET pending_change = NULL WHERE code = 'chi_nhanh'"
        )
    return str(made.json()["id"])


def _unused_table(world: Ctx) -> uuid.UUID:
    table = _dataset(world.seed, world.org, world.space, "quay")
    _columns(world, table, "ma_cn")
    return table


def _unused_active(world: Ctx) -> uuid.UUID:
    return world.seed.row(
        "context.semantic_entity",
        org_id=world.org,
        data_space_id=world.space,
        code="phong_ban",
        name="Phòng ban",
        primary_dataset_id=_dataset(world.seed, world.org, world.space, "phong_ban"),
        key_columns=["ma_pb"],
    )


async def test_create_writes_a_draft_and_one_event(world: Ctx) -> None:
    async with client(world) as api:
        entity = await _draft(api, world, cleared=False)
        read = await api.get("/v1/entities/chi_nhanh", headers=world.headers("asker"))
    assert read.status_code == 200, read.text
    view = read.json()
    assert view["status"] == "draft" and view["key_columns"] == ["ma_cn"]
    assert view["pending_change"]["action"] == "create" and view["check_result"] is None
    assert view["pending_change"]["proposal_id"] is None
    # The worker acts only on the change its event names.
    request_id = _row(world, "chi_nhanh", "pending_change")["request_id"]
    assert _events(world, entity, "entity.created") == [
        {"entity_id": entity, "data_space_id": str(world.space), "request_id": request_id}
    ]


async def test_create_strips_the_description(world: Ctx) -> None:
    async with client(world) as api:
        made = await api.post(
            "/v1/entities",
            json={
                "code": "chi_nhanh",
                "name": "Chi nhánh",
                "description": " Nơi giao dịch.  ",
                "primary_dataset_id": str(world.rows["branches"]),
                "key_columns": ["ma_cn"],
            },
            headers=world.headers("steward"),
        )
    assert made.status_code == 201, made.text
    assert _row(world, "chi_nhanh", "description") == "Nơi giao dịch."


async def test_a_code_created_by_someone_else_at_the_same_moment_is_409(
    world: Ctx, api_database: str
) -> None:
    # Another transaction holds the same code, not yet committed: the route's check sees nothing
    # and its insert waits on the unique index, then collides once the other commits (23505 is
    # the api's 409, kernel/problems.py).
    other = psycopg2.connect(api_database)
    with other.cursor() as cur:
        cur.execute(
            "INSERT INTO context.semantic_entity (id, org_id, data_space_id, code, name,"
            " primary_dataset_id, key_columns, status) VALUES (%s, %s, %s, 'chi_nhanh', 'X', %s,"
            " ARRAY['ma_cn'], 'draft')",
            (str(uuid.uuid4()), str(world.org), str(world.space), str(_unused_table(world))),
        )
    async with client(world) as api:
        made = asyncio.create_task(
            api.post(
                "/v1/entities",
                json={
                    "code": "chi_nhanh",
                    "name": "Chi nhánh",
                    "primary_dataset_id": str(world.rows["branches"]),
                    "key_columns": ["ma_cn"],
                },
                headers=world.headers("steward"),
            )
        )
        await asyncio.sleep(1)
        other.commit()
        other.close()
        collided = await made
    assert collided.status_code == 409, collided.text


def _other_space_table(world: Ctx) -> str:
    return str(world.one("SELECT id FROM catalog.dataset WHERE table_name = 'khach_hang_b'"))


@pytest.mark.parametrize(
    ("case", "change", "status"),
    [
        ("bad code", {"code": "1chi"}, 422),
        ("code taken", {"code": "khach_hang"}, 409),
        ("code of a retired entity", {"code": "cu"}, 409),
        ("table of another space", {"primary_dataset_id": "other"}, 422),
        ("table with an entity", {"primary_dataset_id": "customers"}, 409),
        # BR-111: an entity is the whole Data Space's, a personal table its owner's alone.
        ("personal table", {"primary_dataset_id": "personal"}, 422),
        ("unknown column", {"key_columns": ["khong_co"]}, 422),
        ("no column", {"key_columns": []}, 422),
        ("nine columns", {"key_columns": [f"c{i}" for i in range(9)]}, 422),
        ("repeated column", {"key_columns": ["ma_cn", "ma_cn"]}, 422),
        ("not a steward", {"who": "asker"}, 403),
    ],
)
async def test_create_refuses(world: Ctx, case: str, change: dict[str, Any], status: int) -> None:
    old = _dataset(world.seed, world.org, world.space, "cu")
    world.seed.row(
        "context.semantic_entity",
        org_id=world.org,
        data_space_id=world.space,
        code="cu",
        name="Cũ",
        primary_dataset_id=old,
        key_columns=["id"],
        status="retired",
    )
    personal = _dataset(
        world.seed,
        world.org,
        world.space,
        "rieng",
        scope="personal",
        created_by=world.users["steward"],
    )
    _columns(world, personal, "ma_cn")
    tables = {
        "other": _other_space_table(world),
        "customers": str(world.rows["customers"]),
        "personal": str(personal),
    }
    body: dict[str, Any] = {
        "code": "chi_nhanh",
        "name": "Chi nhánh",
        "primary_dataset_id": str(world.rows["branches"]),
        "key_columns": ["ma_cn"],
    }
    who = change.pop("who", "steward")
    body.update(change)
    body["primary_dataset_id"] = tables.get(body["primary_dataset_id"], body["primary_dataset_id"])
    async with client(world) as api:
        refused = await api.post("/v1/entities", json=body, headers=world.headers(who))
    assert refused.status_code == status, (case, refused.text)


async def test_patch_active_keeps_the_row(world: Ctx) -> None:
    before = _row(world, "khach_hang", "updated_at")
    async with client(world) as api:
        asked = await _patch(api, world, "khach_hang", {"name": "Khách hàng cá nhân"})
    assert asked.status_code == 202, asked.text
    pending = asked.json()["pending_change"]
    assert pending["action"] == "update" and pending["fields"] == {"name": "Khách hàng cá nhân"}
    assert _row(world, "khach_hang", "name") == "Khách hàng"
    assert _row(world, "khach_hang", "updated_at") == before
    (event,) = _events(world, world.rows["customer"], "entity.change_requested")
    assert event["before"] == {"name": "Khách hàng"}
    assert event["after"] == {"name": "Khách hàng cá nhân"}
    assert datetime.datetime.fromisoformat(event["base_updated_at"]) == before
    assert event["requested_by"] == str(world.users["steward"])


async def test_patch_needs_if_match(world: Ctx) -> None:
    async with client(world) as api:
        bare = await api.request(
            "PATCH", "/v1/entities/khach_hang", json={"name": "X"}, headers=world.headers("steward")
        )
        stale = await api.patch(
            "/v1/entities/khach_hang",
            json={"name": "X"},
            headers={**world.headers("steward"), "If-Match": 'W/"0000"'},
        )
    assert bare.status_code == 428, bare.text
    assert stale.status_code == 412, stale.text


async def test_patch_draft_edits_in_place_and_resubmits(world: Ctx) -> None:
    async with client(world) as api:
        entity = await _draft(api, world)
        edited = await _patch(api, world, "chi_nhanh", {"name": "Chi nhánh bán lẻ"})
    assert edited.status_code == 200, edited.text
    assert edited.json()["pending_change"]["action"] == "create"
    assert _row(world, "chi_nhanh", "name") == "Chi nhánh bán lẻ"
    assert len(_events(world, entity, "entity.created")) == 2


async def test_one_pending_change_at_a_time(world: Ctx) -> None:
    async with client(world) as api:
        first = await _patch(api, world, "khach_hang", {"name": "A"})
        assert first.status_code == 202, first.text
        second = await _patch(api, world, "khach_hang", {"name": "B"})
        retire = await api.post(
            "/v1/entities/khach_hang:retire", json={"reason": "x"}, headers=world.headers("steward")
        )
        await _draft(api, world, cleared=False)
        submit = await api.post("/v1/entities/chi_nhanh:submit", headers=world.headers("steward"))
    assert [second.status_code, retire.status_code, submit.status_code] == [409, 409, 409]


async def test_two_stewards_at_once_open_one_change(world: Ctx) -> None:
    async with client(world) as api:
        read = await api.get("/v1/entities/hop_dong", headers=world.headers("steward"))
        tag = read.headers["ETag"]
        both = await asyncio.gather(
            *(
                api.patch(
                    "/v1/entities/hop_dong",
                    json={"name": name},
                    headers={**world.headers(who), "If-Match": tag},
                )
                for who, name in (("steward", "A"), ("steward_b", "B"))
            )
        )
    assert sorted(r.status_code for r in both) in ([202, 409], [202, 412])
    assert len(_events(world, world.rows["contract"], "entity.change_requested")) == 1


async def test_table_and_key_locked_when_used(world: Ctx) -> None:
    async with client(world) as api:
        # khach_hang has a dimension, a measure and metrics; hop_dong only a metric on its table.
        locked = await _patch(api, world, "khach_hang", {"key_columns": ["so_cmnd"]})
        by_metric = await _patch(api, world, "hop_dong", {"key_columns": ["so_hd", "ma_kh"]})
        retire = await api.post(
            "/v1/entities/khach_hang:retire", json={"reason": "x"}, headers=world.headers("steward")
        )
        renamed = await _patch(api, world, "khach_hang", {"name": "Khách hàng cá nhân"})
    assert locked.status_code == 409, locked.text
    assert "1 dimension(s), 1 measure(s) and 2 metric(s)" in locked.json()["detail"]
    assert by_metric.status_code == 409, by_metric.text
    assert "0 dimension(s), 0 measure(s) and 1 metric(s)" in by_metric.json()["detail"]
    assert retire.status_code == 409, retire.text
    assert renamed.status_code == 202, renamed.text


async def test_patch_description_null_is_a_change(world: Ctx) -> None:
    async with client(world) as api:
        cleared = await _patch(api, world, "khach_hang", {"description": None})
    assert cleared.status_code == 202, cleared.text
    assert cleared.json()["pending_change"]["fields"] == {"description": None}


async def test_patch_without_change_is_422(world: Ctx) -> None:
    async with client(world) as api:
        same = await _patch(api, world, "khach_hang", {"name": "Khách hàng"})
        empty = await _patch(api, world, "khach_hang", {})
        null_name = await _patch(api, world, "khach_hang", {"name": None})
    assert [same.status_code, empty.status_code, null_name.status_code] == [422, 422, 422]


async def test_submit_only_a_draft_without_pending(world: Ctx) -> None:
    async with client(world) as api:
        active = await api.post("/v1/entities/khach_hang:submit", headers=world.headers("steward"))
        entity = await _draft(api, world)
        sent = await api.post("/v1/entities/chi_nhanh:submit", headers=world.headers("steward"))
    assert active.status_code == 409, active.text
    assert sent.status_code == 202, sent.text
    assert sent.json()["pending_change"]["action"] == "create"
    assert len(_events(world, entity, "entity.created")) == 2


async def test_retire_needs_a_reason(world: Ctx) -> None:
    entity = _unused_active(world)
    async with client(world) as api:
        blank = await api.post(
            "/v1/entities/phong_ban:retire", json={"reason": "  "}, headers=world.headers("steward")
        )
        asked = await api.post(
            "/v1/entities/phong_ban:retire",
            json={"reason": " Gộp vào khách hàng "},
            headers=world.headers("steward"),
        )
    assert blank.status_code == 422, blank.text
    assert asked.status_code == 202, asked.text
    view = asked.json()
    assert view["status"] == "active" and view["pending_change"]["action"] == "retire"
    (event,) = _events(world, entity, "entity.retire_requested")
    assert event["reason"] == "Gộp vào khách hàng"
    assert event["requested_by"] == str(world.users["steward"])


def _marker(world: Ctx, code: str, age: datetime.timedelta, **extra: str) -> None:
    requested_at = datetime.datetime.now(datetime.UTC) - age
    world.run(
        "UPDATE context.semantic_entity SET pending_change = %s WHERE code = %s",
        json.dumps(
            {"action": "update", "fields": {"name": "A"}, "requested_at": requested_at.isoformat()}
            | extra
        ),
        code,
    )


async def test_a_change_its_event_never_answered_stops_blocking_after_an_hour(world: Ctx) -> None:
    hour = datetime.timedelta(hours=1, minutes=1)
    async with client(world) as api:
        _marker(world, "khach_hang", datetime.timedelta(minutes=5))
        fresh = await _patch(api, world, "khach_hang", {"name": "B"})
        _marker(world, "khach_hang", hour, proposal_id=str(uuid.uuid4()))
        proposed = await _patch(api, world, "khach_hang", {"name": "B"})
        _marker(world, "khach_hang", hour)
        read = await api.get("/v1/entities/khach_hang", headers=world.headers("steward"))
        lost = await _patch(api, world, "khach_hang", {"name": "B"})
    assert [fresh.status_code, proposed.status_code] == [409, 409]
    assert read.json()["pending_change"] is None
    assert lost.status_code == 202, lost.text
    assert lost.json()["pending_change"]["fields"] == {"name": "B"}


async def test_a_draft_is_retired_at_once_and_frees_its_table(world: Ctx) -> None:
    async with client(world) as api:
        entity = await _draft(api, world, cleared=False)
        waiting = await api.post(
            "/v1/entities/chi_nhanh:retire",
            json={"reason": "Sai"},
            headers=world.headers("steward"),
        )
        world.run(
            "UPDATE context.semantic_entity SET pending_change = NULL WHERE code = 'chi_nhanh'"
        )
        blank = await api.post(
            "/v1/entities/chi_nhanh:retire", json={"reason": " "}, headers=world.headers("steward")
        )
        retired = await api.post(
            "/v1/entities/chi_nhanh:retire",
            json={"reason": "Sai mã"},
            headers=world.headers("steward"),
        )
        again = await api.post(
            "/v1/entities/chi_nhanh:retire",
            json={"reason": "Sai mã"},
            headers=world.headers("steward"),
        )
        replaced = await api.post(
            "/v1/entities",
            json={
                "code": "chi_nhanh_2",
                "name": "Chi nhánh",
                "primary_dataset_id": str(world.rows["branches"]),
                "key_columns": ["ma_cn"],
            },
            headers=world.headers("steward"),
        )
    assert [waiting.status_code, blank.status_code] == [409, 422]
    assert retired.status_code == 200, retired.text
    assert retired.json()["status"] == "retired" and retired.json()["pending_change"] is None
    assert again.status_code == 409, again.text
    assert _events(world, entity, "entity.retire_requested") == []
    assert replaced.status_code == 201, replaced.text


def test_draft_answers_are_declared() -> None:
    paths = create_app(Settings()).openapi()["paths"]
    assert {"200", "202"} <= paths["/v1/entities/{key}"]["patch"]["responses"].keys()
    assert {"200", "202"} <= paths["/v1/entities/{key}:retire"]["post"]["responses"].keys()

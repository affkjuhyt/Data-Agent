# ruff: noqa: F811 (each test takes the imported `world` fixture)
"""An entity's dimensions and measures change through it (UI-36, UC-07-02): a draft's at once, an
active entity's as one change waiting for review; what a certified metric reads keeps its meaning,
and nothing still named is removed."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from psycopg2.extras import Json

from .test_context_reads import Ctx, client
from .test_context_reads import ctx as ctx
from .test_entity_changes import _draft, _events, _row
from .test_entity_changes import world as world

pytestmark = [pytest.mark.integration, pytest.mark.contract]


async def _parts(
    api: httpx.AsyncClient, world: Ctx, key: str, body: dict[str, Any], who: str = "steward"
) -> httpx.Response:
    read = await api.get(f"/v1/entities/{key}", headers=world.headers(who))
    headers = {**world.headers(who), "If-Match": read.headers.get("ETag", 'W/"none"')}
    return await api.post(f"/v1/entities/{key}/parts", json=body, headers=headers)


def _certify(world: Ctx, metric: str, expression: str = "count(*)") -> None:
    world.run(
        "UPDATE context.metric_version SET status = 'certified', expression = %s,"
        " certified_by = %s, certified_at = now(), valid_from = now() WHERE metric_id = %s",
        expression,
        world.users["steward"],
        world.rows[metric],
    )


def _dimension(world: Ctx, code: str, **extra: Any) -> Any:
    return world.seed.row(
        "context.semantic_dimension",
        org_id=world.org,
        data_space_id=world.space,
        entity_id=world.rows["customer"],
        code=code,
        name=code,
        expression="so_cmnd",
        **extra,
    )


ADD_REGION = {"op": "add", "code": "loai", "name": "Loại", "expression": "so_cmnd"}


async def test_a_draft_is_written_at_once(world: Ctx) -> None:
    async with client(world) as api:
        entity = await _draft(api, world)
        before = _row(world, "chi_nhanh", "updated_at")
        written = await _parts(
            api,
            world,
            "chi_nhanh",
            {
                "dimensions": [
                    {"op": "add", "code": "ma_vung", "name": "Vùng", "expression": "c1"}
                ],
                "measures": [
                    {
                        "op": "add",
                        "code": "so_quay",
                        "name": "Số quầy",
                        "expression": "ma_cn",
                        "aggregation": "count",
                    }
                ],
            },
        )
    assert written.status_code == 200, written.text
    detail = written.json()
    assert [d["code"] for d in detail["dimensions"]] == ["ma_vung"]
    (measure,) = detail["measures"]
    assert measure["expression"] == "COUNT(ma_cn)" and measure["additivity"] == "full"
    assert _row(world, "chi_nhanh", "updated_at") > before
    assert len(_events(world, entity, "entity.created")) == 1
    assert _events(world, entity, "entity.change_requested") == []


async def test_an_active_entity_waits_for_review(world: Ctx) -> None:
    before = _row(world, "khach_hang", "updated_at")
    update = {"op": "update", "code": "vung", "name": "Miền", "before": {"name": "Vùng"}}
    async with client(world) as api:
        asked = await _parts(
            api,
            world,
            "khach_hang",
            {
                "dimensions": [ADD_REGION, update],
                "measures": [
                    {
                        "op": "add",
                        "code": "so_cmnd_kh",
                        "name": "Số CMND",
                        "expression": "so_cmnd",
                        "aggregation": "count_distinct",
                    }
                ],
            },
        )
    assert asked.status_code == 202, asked.text
    fields = {
        "dimensions": [{**ADD_REGION, "is_time": False}, update],
        "measures": [
            {
                "op": "add",
                "code": "so_cmnd_kh",
                "name": "Số CMND",
                "expression": "COUNT(DISTINCT so_cmnd)",
                "aggregation": "count_distinct",
                "additivity": "full",
                "unit": None,
            }
        ],
    }
    pending = asked.json()["pending_change"]
    assert pending["action"] == "parts" and pending["fields"] == fields
    assert [d["code"] for d in asked.json()["dimensions"]] == ["vung"]
    assert _row(world, "khach_hang", "updated_at") == before
    (event,) = _events(world, world.rows["customer"], "entity.change_requested")
    assert event["action"] == "parts" and event["fields"] == fields
    assert event["request_id"] == _row(world, "khach_hang", "pending_change")["request_id"]
    assert event["requested_by"] == str(world.users["steward"])


@pytest.mark.parametrize(
    ("case", "body"),
    [
        ("bad code", {"dimensions": [{**ADD_REGION, "code": "Loai"}]}),
        ("code of a measure", {"dimensions": [{**ADD_REGION, "code": "so_kh"}]}),
        (
            "code of a dimension",
            {"measures": [{**ADD_REGION, "code": "vung", "aggregation": "sum"}]},
        ),
        (
            "two ops on one code",
            {"dimensions": [ADD_REGION], "measures": [{"op": "remove", "code": "loai"}]},
        ),
        ("unparsable", {"dimensions": [{**ADD_REGION, "expression": "so_cmnd +"}]}),
        ("another table", {"dimensions": [{**ADD_REGION, "expression": "other.so_cmnd"}]}),
        ("not a column", {"dimensions": [{**ADD_REGION, "expression": "upper(ten)"}]}),
        ("aggregating dimension", {"dimensions": [{**ADD_REGION, "expression": "max(so_cmnd)"}]}),
        ("bad aggregation", {"measures": [{**ADD_REGION, "aggregation": "median"}]}),
        ("last without aggregate", {"measures": [{**ADD_REGION, "aggregation": "last"}]}),
        ("add without a name", {"dimensions": [{"op": "add", "code": "loai", "expression": "x"}]}),
        ("update without before", {"dimensions": [{"op": "update", "code": "vung", "name": "M"}]}),
        ("update of a part not there", {"dimensions": [{"op": "remove", "code": "khong_co"}]}),
        ("empty", {"dimensions": [], "measures": []}),
    ],
)
async def test_refused_as_invalid(world: Ctx, case: str, body: dict[str, Any]) -> None:
    async with client(world) as api:
        refused = await _parts(api, world, "khach_hang", body)
    assert refused.status_code == 422, (case, refused.text)
    assert _row(world, "khach_hang", "pending_change") is None


async def test_an_in_use_measure_keeps_its_meaning(world: Ctx) -> None:
    _certify(world, "by_dimension", "so_kh / 2")
    old = {"name": "Số khách hàng", "expression": "ma_kh"}
    async with client(world) as api:
        locked = await _parts(
            api,
            world,
            "khach_hang",
            {
                "measures": [
                    {"op": "update", "code": "so_kh", "expression": "so_cmnd", "before": old}
                ]
            },
        )
        renamed = await _parts(
            api,
            world,
            "khach_hang",
            {"measures": [{"op": "update", "code": "so_kh", "name": "Khách", "before": old}]},
        )
    assert locked.status_code == 409, locked.text
    assert "metric du_no v1 (certified)" in locked.json()["detail"]
    assert renamed.status_code == 202, renamed.text


async def test_an_in_use_dimension_keeps_its_meaning(world: Ctx) -> None:
    _certify(world, "by_dimension")
    async with client(world) as api:
        locked = await _parts(
            api,
            world,
            "khach_hang",
            {
                "dimensions": [
                    {"op": "update", "code": "vung", "is_time": True, "before": {"is_time": False}}
                ]
            },
        )
        detail = await api.get("/v1/entities/khach_hang", headers=world.headers("asker"))
    assert locked.status_code == 409, locked.text
    (region,) = detail.json()["dimensions"]
    assert region["in_use"] is True and region["removable"] is False
    assert region["used_by"] == ["metric du_no v1 (certified)"]
    (measure,) = detail.json()["measures"]
    assert measure["in_use"] is False and measure["removable"] is True


async def test_what_is_still_named_is_not_removed(world: Ctx) -> None:
    named = _dimension(world, "gioi_tinh")
    world.seed.row(
        "context.synonym",
        org_id=world.org,
        data_space_id=world.space,
        phrase="Phái",
        phrase_norm="phai",
        target_kind="dimension",
        target_id=named,
        status="active",
    )
    _dimension(world, "tinh", parent_dimension_id=_dimension(world, "mien"))
    async with client(world) as api:
        # vung is in the allowed dimensions of du_no's draft version: a draft blocks removal.
        refused = [
            await _parts(api, world, "khach_hang", {"dimensions": [{"op": "remove", "code": c}]})
            for c in ("vung", "gioi_tinh", "mien")
        ]
        removed = await _parts(
            api, world, "khach_hang", {"dimensions": [{"op": "remove", "code": "tinh"}]}
        )
    assert [r.status_code for r in refused] == [409, 409, 409], [r.text for r in refused]
    assert "synonym 'Phái'" in refused[1].json()["detail"]
    assert "child dimension tinh" in refused[2].json()["detail"]
    assert removed.status_code == 202, removed.text


async def test_a_business_condition_naming_a_dimension_blocks_its_removal(world: Ctx) -> None:
    _dimension(world, "kenh")
    condition = world.seed.row(
        "context.business_condition",
        org_id=world.org,
        data_space_id=world.space,
        code="KENH_ONLINE",
        display_name="Kênh online",
        status="active",
    )
    world.seed.row(
        "context.business_condition_version",
        org_id=world.org,
        business_condition_id=condition,
        version=1,
        status="draft",
        tree=Json(
            {
                "op": "and",
                "children": [
                    {"op": "leaf", "leaf": {"dimension": "kenh", "op": "=", "values": ["online"]}}
                ],
            }
        ),
    )
    async with client(world) as api:
        refused = await _parts(
            api, world, "khach_hang", {"dimensions": [{"op": "remove", "code": "kenh"}]}
        )
    assert refused.status_code == 409, refused.text
    assert "business condition KENH_ONLINE" in refused.json()["detail"]


async def test_one_change_at_a_time_and_as_read(world: Ctx) -> None:
    async with client(world) as api:
        stale = await _parts(
            api,
            world,
            "khach_hang",
            {
                "dimensions": [
                    {"op": "update", "code": "vung", "name": "M", "before": {"name": "X"}}
                ]
            },
        )
        first = await _parts(api, world, "khach_hang", {"dimensions": [ADD_REGION]})
        second = await _parts(
            api, world, "khach_hang", {"dimensions": [{**ADD_REGION, "code": "loai_2"}]}
        )
    assert stale.status_code == 412, stale.text
    assert first.status_code == 202, first.text
    assert second.status_code == 409 and second.json()["code"] == "pending_change"


async def test_needs_if_match_and_a_steward(world: Ctx) -> None:
    body = {"dimensions": [ADD_REGION]}
    async with client(world) as api:
        bare = await api.post(
            "/v1/entities/khach_hang/parts", json=body, headers=world.headers("steward")
        )
        asker = await _parts(api, world, "khach_hang", body, who="asker")
    assert bare.status_code == 428, bare.text
    assert asker.status_code == 403, asker.text
    assert _events(world, world.rows["customer"], "entity.change_requested") == []

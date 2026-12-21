"""An entity's dimensions and measures changed through review (UI-36): the worker runs each new
expression on the entity's table, opens the `parts` proposal and applies it whole or not at all."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db import scoped_session
from services.worker_agent.semantic.loader import load

from .conftest import Seed
from .test_answers import Bank, build, warehouse  # noqa: F401  (fixture)
from .test_entity_review import base, decided, entity, proposal, proposals_of, state
from .test_semantic_review import drain_all

pytestmark = [pytest.mark.integration]


@pytest.fixture
def bank(seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> Bank:  # noqa: F811
    return build(seed, warehouse, monkeypatch)


ADD_MONTH = {"op": "add", "code": "thang", "name": "Tháng", "expression": "month", "is_time": False}
RENAME_REGION = {"op": "update", "code": "khu_vuc", "name": "Miền", "before": {"name": "Vùng"}}
REMOVE_OLD = {"op": "remove", "code": "doanh_so_cu"}


def part(bank: Bank, row: uuid.UUID, kind: str, code: str, expression: str) -> uuid.UUID:
    values: dict[str, Any] = {"name": code.capitalize(), "expression": expression}
    if kind == "measure":
        values |= {"aggregation": "sum", "additivity": "full"}
    else:
        values["name"] = "Vùng"
    return bank.seed.row(
        f"context.semantic_{kind}",
        org_id=bank.org,
        data_space_id=bank.space,
        entity_id=row,
        code=code,
        **values,
    )


def parts(bank: Bank, fields: dict[str, list[dict[str, Any]]]) -> uuid.UUID:
    """An active entity on bank.revenue with a dimension `khu_vuc`, measures `doanh_so` and
    `doanh_so_cu`, and the parts change the api leaves waiting on it."""
    row = entity(bank, "active", None, ["region", "month"])
    part(bank, row, "dimension", "khu_vuc", "region")
    part(bank, row, "measure", "doanh_so", "SUM(net_revenue)")
    part(bank, row, "measure", "doanh_so_cu", "SUM(net_revenue)")
    request = str(uuid.uuid4())
    pending = {
        "action": "parts",
        "fields": fields,
        "requested_by": str(bank.user),
        "requested_at": "x",
        "request_id": request,
    }
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.semantic_entity SET pending_change = %s WHERE id = %s",
            (json.dumps(pending), str(row)),
        )
    bank.seed.row(
        "context.outbox",
        org_id=bank.org,
        aggregate_type="semantic_entity",
        aggregate_id=row,
        event_type="entity.change_requested",
        payload=json.dumps(
            {
                "entity_id": str(row),
                "data_space_id": str(bank.space),
                "request_id": request,
                "action": "parts",
                "fields": fields,
                "requested_by": str(bank.user),
                "base_updated_at": base(bank, row),
            }
        ),
    )
    return row


def written(seed: Seed, row: uuid.UUID) -> dict[str, str]:
    """Each part's code and name."""
    found = {}
    for kind in ("dimension", "measure"):
        with seed.conn.cursor() as cur:
            cur.execute(
                f"SELECT code, name FROM context.semantic_{kind} WHERE entity_id = %s",
                (str(row),),
            )
            found |= dict(cur.fetchall())
    return found


GOOD = {"dimensions": [ADD_MONTH, RENAME_REGION], "measures": [REMOVE_OLD]}
UNTOUCHED = {"khu_vuc": "Vùng", "doanh_so": "Doanh_so", "doanh_so_cu": "Doanh_so_cu"}


async def test_an_expression_that_does_not_run_fails_its_check(bank: Bank) -> None:
    bad = {
        "op": "add",
        "code": "doanh_so_moi",
        "name": "Mới",
        "expression": "SUM(khong_co)",
        "aggregation": "sum",
        "additivity": "full",
        "unit": None,
    }
    row = parts(bank, {"dimensions": [], "measures": [bad]})
    await drain_all()
    _, _, pending, check = state(bank.seed, row)
    assert check["passed"] is False and "doanh_so_moi" in check["reason"], check
    assert (pending, proposals_of(bank.seed, row)) == (None, 0)


async def test_a_good_change_opens_a_parts_proposal(bank: Bank) -> None:
    row = parts(bank, GOOD)
    await drain_all()
    _, kind, title, diff, status = proposal(bank.seed, row)
    assert (kind, title, diff["action"], status) == (
        "entity",
        "Sửa chiều, measure của thực thể Doanh thu",
        "parts",
        "pending_review",
    )
    assert (diff["dimensions"], diff["measures"]) == (GOOD["dimensions"], GOOD["measures"])
    assert state(bank.seed, row)[3]["passed"] is True


async def test_accepted_parts_are_written_and_load(bank: Bank) -> None:
    row = parts(bank, GOOD)
    before = base(bank, row)
    assert await decided(bank, row, "accepted") == "applied"
    assert written(bank.seed, row) == {"khu_vuc": "Miền", "thang": "Tháng", "doanh_so": "Doanh_so"}
    assert state(bank.seed, row)[2] is None and base(bank, row) > before
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        space = await load(session, bank.space)
    assert "thang" in space.layer.dimensions


async def test_a_stale_before_fails_and_writes_nothing(bank: Bank) -> None:
    row = parts(bank, GOOD)
    await drain_all()
    # Another change reached the row while this one waited: its form read the old name.
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.semantic_dimension SET name = 'Khác' WHERE entity_id = %s",
            (str(row),),
        )
    assert await decided(bank, row, "accepted") == "apply_failed"
    assert written(bank.seed, row) == UNTOUCHED | {"khu_vuc": "Khác"}
    assert state(bank.seed, row)[2] is None


async def test_remove_fails_when_a_metric_now_uses_it(bank: Bank) -> None:
    row = parts(bank, GOOD)
    await drain_all()
    metric = bank.seed.row(
        "context.metric",
        org_id=bank.org,
        data_space_id=bank.space,
        code="DOANH_SO_CU",
        owner_id=bank.user,
        current_version=1,
        status="active",
    )
    bank.seed.row(
        "context.metric_version",
        org_id=bank.org,
        metric_id=metric,
        version=1,
        display_name="Doanh số cũ",
        expression="doanh_so_cu",
        period_semantics="sum_over_period",
        status="certified",
        certified_by=bank.user,
        certified_at="2026-06-01T00:00:00Z",
        valid_from="2026-06-01T00:00:00Z",
    )
    assert await decided(bank, row, "accepted") == "apply_failed"
    assert written(bank.seed, row) == UNTOUCHED


async def test_rejected_parts_write_nothing(bank: Bank) -> None:
    row = parts(bank, GOOD)
    before = base(bank, row)
    assert await decided(bank, row, "rejected") == "rejected"
    assert written(bank.seed, row) == UNTOUCHED
    assert (state(bank.seed, row)[2], base(bank, row)) == (None, before)


async def test_a_drafts_create_runs_its_measures(bank: Bank) -> None:
    row = entity(bank, "draft", "create", ["region", "month"])
    part(bank, row, "measure", "doanh_so_nhap", "SUM(khong_co)")
    await drain_all()
    _, _, pending, check = state(bank.seed, row)
    assert check["passed"] is False and "doanh_so_nhap" in check["reason"], check
    assert (pending, proposals_of(bank.seed, row)) == (None, 0)


async def test_a_drafts_create_shows_its_parts_and_refuses_them_changed(bank: Bank) -> None:
    row = entity(bank, "draft", "create", ["region", "month"])
    part(bank, row, "measure", "doanh_so_nhap", "SUM(net_revenue)")
    await drain_all()
    diff = proposal(bank.seed, row)[3]
    assert [m["code"] for m in diff["measures"]] == ["doanh_so_nhap"]
    assert len(diff["parts_digest"]) == 64
    # Written behind the review (a draft's parts are written at once): not what was read.
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.semantic_measure SET expression = 'SUM(net_revenue) * 2'"
            " WHERE entity_id = %s",
            (str(row),),
        )
    assert await decided(bank, row, "accepted") == "apply_failed"
    assert state(bank.seed, row)[:3] == ("draft", "Doanh thu", None)

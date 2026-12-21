"""An entity created, edited or retired through review (UI-30): the worker checks its table and key,
opens the entity proposal, and applies the decision, on the V3 database and a PostgreSQL source."""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db import scoped_session
from services.worker_agent import housekeeping
from services.worker_agent.semantic.loader import load

from .conftest import Seed
from .test_answers import Bank, build, warehouse  # noqa: F401  (fixture)
from .test_semantic_review import decide, drain_all

pytestmark = [pytest.mark.integration]

EVENT = {
    "create": "entity.created",
    "update": "entity.change_requested",
    "retire": "entity.retire_requested",
}


def revenue(bank: Bank, space: uuid.UUID | None = None) -> uuid.UUID:
    """bank.revenue: a region repeats (HN in two months), (region, month) does not."""
    source = bank.seed.one("SELECT source_id FROM catalog.dataset WHERE id = %s", bank.loans)
    return bank.seed.row(
        "catalog.dataset",
        org_id=bank.org,
        data_space_id=space or bank.space,
        source_id=source,
        origin="source",
        schema_name="bank",
        table_name="revenue",
        history_kind="none",
        enabled=True,
    )


def entity(
    bank: Bank,
    status: str,
    action: str | None,
    keys: list[str],
    dataset: uuid.UUID | None = None,
    code: str = "doanh_thu",
    **payload: Any,
) -> uuid.UUID:
    """An entity on bank.revenue, with the change waiting and its event as the api leaves them."""
    row = bank.seed.row(
        "context.semantic_entity",
        org_id=bank.org,
        data_space_id=bank.space,
        code=code,
        name="Doanh thu",
        primary_dataset_id=dataset or revenue(bank),
        key_columns=keys,
        status=status,
        created_by=bank.user,
        pending_change=json.dumps(
            {"action": action, "fields": {}, "requested_by": str(bank.user), "requested_at": "x"}
        )
        if action
        else None,
    )
    if action:
        bank.seed.row(
            "context.outbox",
            org_id=bank.org,
            aggregate_type="semantic_entity",
            aggregate_id=row,
            event_type=EVENT[action],
            payload=json.dumps(
                {"entity_id": str(row), "data_space_id": str(bank.space)}
                | ({"requested_by": str(bank.user)} if action != "create" else {})
                | payload
            ),
        )
    return row


def proposal(seed: Seed, row: uuid.UUID) -> tuple[Any, ...]:
    return seed.one(
        "SELECT id, kind, title, diff, status FROM inbox.proposal WHERE target_ref = %s", row
    )


def state(seed: Seed, row: uuid.UUID) -> tuple[Any, ...]:
    return seed.one(
        "SELECT status, name, pending_change, check_result FROM context.semantic_entity"
        " WHERE id = %s",
        row,
    )


def proposals_of(seed: Seed, row: uuid.UUID) -> int:
    return seed.one("SELECT count(*) FROM inbox.proposal WHERE target_ref = %s", row)


def reviewer(bank: Bank) -> uuid.UUID:
    return bank.seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-rv", username="rv", display_name="RV"
    )


async def decided(bank: Bank, row: uuid.UUID, status: str) -> str:
    await drain_all()
    pid = proposal(bank.seed, row)[0]
    decide(bank, pid, status, reviewer(bank))
    await drain_all()
    return bank.seed.one("SELECT status FROM inbox.proposal WHERE id = %s", pid)


def base(bank: Bank, row: uuid.UUID) -> str:
    return bank.seed.one(
        "SELECT updated_at FROM context.semantic_entity WHERE id = %s", row
    ).isoformat()


@pytest.fixture
def bank(seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> Bank:  # noqa: F811
    return build(seed, warehouse, monkeypatch)


async def test_created_with_repeating_key_records_the_check_and_proposes_nothing(
    bank: Bank,
) -> None:
    row = entity(bank, "draft", "create", ["region"])
    await drain_all()
    status, _, pending, check = state(bank.seed, row)
    assert check["passed"] is False and "revenue" in check["reason"], check
    assert (status, pending, proposals_of(bank.seed, row)) == ("draft", None, 0)


async def test_created_opens_an_entity_proposal(bank: Bank) -> None:
    row = entity(bank, "draft", "create", ["region", "month"])
    await drain_all()
    pid, kind, title, diff, status = proposal(bank.seed, row)
    assert (kind, title, diff["action"], diff["key_columns"]) == (
        "entity",
        "Thực thể mới Doanh thu",
        "create",
        ["region", "month"],
    )
    assert status == "pending_review"
    assert state(bank.seed, row)[3]["passed"] is True
    assert (
        bank.seed.one(
            "SELECT subject_kind || ' ' || subject_id FROM inbox.hitl_request"
            " WHERE kind = 'approve_proposal' AND source_ref = %s",
            pid,
        )
        == f"entity {row}"
    )


async def test_accepted_create_becomes_active_and_loads(bank: Bank) -> None:
    row = entity(bank, "draft", "create", ["region", "month"])
    assert await decided(bank, row, "accepted") == "applied"
    assert state(bank.seed, row)[:3] == ("active", "Doanh thu", None)
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        space = await load(session, bank.space)
    assert row in space.layer.entity_tables


async def test_accepted_create_fails_when_the_table_was_taken(bank: Bank) -> None:
    row = entity(bank, "draft", "create", ["region", "month"])
    await drain_all()
    dataset = bank.seed.one(
        "SELECT primary_dataset_id FROM context.semantic_entity WHERE id = %s", row
    )
    entity(bank, "active", None, ["region", "month"], dataset, code="doanh_thu_khac")
    assert await decided(bank, row, "accepted") == "apply_failed"
    assert state(bank.seed, row)[:3] == ("draft", "Doanh thu", None)


async def test_rejected_create_stays_draft(bank: Bank) -> None:
    row = entity(bank, "draft", "create", ["region", "month"])
    assert await decided(bank, row, "rejected") == "rejected"
    assert state(bank.seed, row)[:3] == ("draft", "Doanh thu", None)


def edit(bank: Bank, after: dict[str, Any]) -> uuid.UUID:
    row = entity(bank, "active", None, ["region", "month"])
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.semantic_entity SET pending_change = %s WHERE id = %s",
            (
                json.dumps({"action": "update", "fields": after, "requested_by": str(bank.user)}),
                str(row),
            ),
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
                "requested_by": str(bank.user),
                "before": {"name": "Doanh thu"},
                "after": after,
                "base_updated_at": base(bank, row),
            }
        ),
    )
    return row


async def test_accepted_update_writes_after(bank: Bank) -> None:
    row = edit(bank, {"name": "Doanh thu tháng"})
    await drain_all()
    _, _, title, diff, _ = proposal(bank.seed, row)
    assert (title, diff["action"], diff["after"]) == (
        "Sửa thực thể Doanh thu",
        "update",
        {"name": "Doanh thu tháng"},
    )
    assert await decided(bank, row, "accepted") == "applied"
    assert state(bank.seed, row)[:3] == ("active", "Doanh thu tháng", None)


async def test_update_after_the_row_moved_fails(bank: Bank) -> None:
    row = edit(bank, {"name": "Doanh thu tháng"})
    await drain_all()
    # A YAML import wrote the row meanwhile: the accepted edit must not overwrite it.
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.semantic_entity SET name = 'Nhập YAML',"
            " updated_at = updated_at + interval '1 second' WHERE id = %s",
            (str(row),),
        )
    assert await decided(bank, row, "accepted") == "apply_failed"
    assert state(bank.seed, row)[:3] == ("active", "Nhập YAML", None)


async def test_rejected_update_clears_pending(bank: Bank) -> None:
    row = edit(bank, {"name": "Doanh thu tháng"})
    before = base(bank, row)
    assert await decided(bank, row, "rejected") == "rejected"
    assert state(bank.seed, row)[:3] == ("active", "Doanh thu", None)
    assert base(bank, row) == before


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("repeating key", "giá trị lặp"),
        ("taken table", "khoan_vay"),
        ("other space", "không thuộc"),
    ],
)
async def test_update_of_table_or_key_is_checked_again(
    bank: Bank, change: str, reason: str
) -> None:
    # Checked again by the worker; the key's uniqueness only it can check (it reads the table).
    if change == "repeating key":
        after: dict[str, Any] = {"key_columns": ["region"]}
    elif change == "taken table":
        after = {"primary_dataset_id": str(bank.loans)}
    else:
        other = bank.seed.row(
            "org.data_space", org_id=bank.org, code="DS-X", name="Khác", steward_id=bank.user
        )
        after = {"primary_dataset_id": str(revenue(bank, other))}
    row = edit(bank, after)
    await drain_all()
    _, _, pending, check = state(bank.seed, row)
    assert check["passed"] is False and reason in check["reason"], check
    assert (pending, proposals_of(bank.seed, row)) == (None, 0)


async def test_accepted_retire(bank: Bank) -> None:
    row = entity(bank, "active", "retire", ["region", "month"], reason="Trùng bảng")
    await drain_all()
    _, _, title, diff, _ = proposal(bank.seed, row)
    assert (title, diff["action"], diff["reason"]) == (
        "Ngừng dùng thực thể Doanh thu",
        "retire",
        "Trùng bảng",
    )
    assert await decided(bank, row, "accepted") == "applied"
    assert state(bank.seed, row)[:3] == ("retired", "Doanh thu", None)


async def test_retire_fails_when_a_metric_now_uses_it(bank: Bank) -> None:
    row = entity(bank, "active", "retire", ["region", "month"], reason="Trùng bảng")
    await drain_all()
    bank.seed.row(
        "context.metric",
        org_id=bank.org,
        data_space_id=bank.space,
        code="DOANH_THU",
        owner_id=bank.user,
        current_version=1,
        status="active",
        canonical_dataset_id=bank.seed.one(
            "SELECT primary_dataset_id FROM context.semantic_entity WHERE id = %s", row
        ),
    )
    assert await decided(bank, row, "accepted") == "apply_failed"
    assert state(bank.seed, row)[:3] == ("active", "Doanh thu", None)


def mark(bank: Bank, row: uuid.UUID, **change: str) -> None:
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.semantic_entity SET pending_change = %s WHERE id = %s",
            (
                json.dumps(
                    {"action": "update", "fields": {}, "requested_by": str(bank.user)} | change
                ),
                str(row),
            ),
        )


async def test_the_proposal_is_named_on_the_change_and_its_creator_does_not_decide(
    bank: Bank,
) -> None:
    row = entity(bank, "draft", "create", ["region", "month"])
    await drain_all()
    pid = proposal(bank.seed, row)[0]
    assert state(bank.seed, row)[2]["proposal_id"] == str(pid)
    evidence = bank.seed.one("SELECT evidence FROM inbox.proposal WHERE id = %s", pid)
    assert evidence[0]["authored_by"] == str(bank.user)


async def test_a_replayed_decision_of_an_older_proposal_leaves_the_newer_change(
    bank: Bank,
) -> None:
    row = edit(bank, {"name": "Doanh thu tháng"})
    assert await decided(bank, row, "rejected") == "rejected"
    newer = {"request_id": str(uuid.uuid4()), "proposal_id": str(uuid.uuid4())}
    mark(bank, row, **newer)
    # The relay delivers the old decision again (at least once).
    rv = bank.seed.one(
        "SELECT id FROM org.app_user WHERE org_id = %s AND username = 'rv'", bank.org
    )
    decide(bank, proposal(bank.seed, row)[0], "rejected", rv)
    await drain_all()
    assert {k: state(bank.seed, row)[2][k] for k in newer} == newer


async def test_a_replayed_request_of_an_older_change_does_nothing(bank: Bank) -> None:
    row = edit(bank, {"key_columns": ["region"]})
    newer = str(uuid.uuid4())
    mark(bank, row, request_id=newer)
    await drain_all()
    _, _, pending, check = state(bank.seed, row)
    assert (pending["request_id"], check, proposals_of(bank.seed, row)) == (newer, None, 0)


async def test_an_expired_entity_proposal_ends_its_change(bank: Bank) -> None:
    row = entity(bank, "active", "retire", ["region", "month"], reason="Trùng bảng")
    await drain_all()
    pid = proposal(bank.seed, row)[0]
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE inbox.proposal SET expires_at = now() - interval '1 day' WHERE id = %s",
            (str(pid),),
        )
    now = datetime.datetime.now(datetime.UTC)
    assert await housekeeping.expire_proposals(bank.org, now) == 1
    assert bank.seed.one("SELECT status FROM inbox.proposal WHERE id = %s", pid) == "expired"
    assert state(bank.seed, row)[:3] == ("active", "Doanh thu", None)


async def test_an_apply_that_raises_still_ends_its_change(
    bank: Bank, monkeypatch: pytest.MonkeyPatch
) -> None:
    from services.worker_agent import semantic_review

    async def broken(*_: Any, **__: Any) -> bool:
        raise RuntimeError("context unavailable")

    row = edit(bank, {"name": "Doanh thu tháng"})
    monkeypatch.setattr(semantic_review, "_apply_entity", broken)
    assert await decided(bank, row, "accepted") == "apply_failed"
    assert state(bank.seed, row)[:3] == ("active", "Doanh thu", None)


async def test_loader_ignores_parts_of_entities_that_are_not_active(bank: Bank) -> None:
    dataset = revenue(bank)
    for status, code in (("active", "dang_dung"), ("draft", "ban_nhap"), ("retired", "da_bo")):
        row = entity(bank, status, None, ["region", "month"], dataset=dataset, code=code)
        part = {"org_id": bank.org, "data_space_id": bank.space, "entity_id": row, "name": code}
        bank.seed.row(
            "context.semantic_dimension", **part, code=f"chieu_{code}", expression="region"
        )
        bank.seed.row(
            "context.semantic_measure",
            **part,
            code=f"do_{code}",
            expression="sum(amount)",
            aggregation="sum",
            additivity="full",
        )
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        space = await load(session, bank.space)
    assert {m for m in space.layer.measures if m.startswith("do_")} == {"do_dang_dung"}
    assert {d for d in space.layer.dimensions if d.startswith("chieu_")} == {"chieu_dang_dung"}

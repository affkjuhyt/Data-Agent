"""AN-07: after a schema scan the model drafts each table's descriptions, one data_dictionary
proposal per table; accepted, the descriptions still empty are written approved, a person's kept."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import dictionary, proposals, questions
from services.worker_agent.llm import Reply

from .conftest import Seed

pytestmark = [pytest.mark.integration]


class _Model:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def json_chat(self, role: str, system: str, user: str, output: Any, **_: Any) -> Any:
        self.prompts.append(user)
        draft = {
            "table": "Mỗi dòng là một đơn hàng bán qua Internet",
            "columns": [
                {"name": "order_date", "description": "Ngày đặt hàng"},
                {"name": "status", "description": "Trạng thái đơn: P chờ, S đã giao"},
                {"name": "customer_phone", "description": "Số điện thoại khách 0912345678"},
                {"name": "no_such_column", "description": "Không có"},
                {"name": "amount", "description": "Đã có mô tả, không được đè"},
            ],
        }
        return Reply(output.model_validate(draft), "planner", 10, 5)


def _world(seed: Seed) -> dict[str, uuid.UUID]:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Bán lẻ")
    owner = seed.row("org.app_user", org_id=org, external_id="kc-o", username="o", display_name="O")
    steward = seed.row(
        "org.app_user", org_id=org, external_id="kc-s", username="s", display_name="S"
    )
    space = seed.row("org.data_space", org_id=org, code="DS-BL", name="Bán lẻ", steward_id=steward)
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Kho bán lẻ",
        kind="postgresql",
        secret_ref="secret/x",
        created_by=owner,
    )
    run = seed.row(
        "catalog.scan_run",
        org_id=org,
        source_id=source,
        kind="profile",
        trigger="manual",
        status="succeeded",
        finished_at=datetime.datetime.now(datetime.UTC),
    )
    stale = seed.row(
        "catalog.scan_run",
        org_id=org,
        source_id=source,
        kind="schema",
        trigger="initial",
        status="succeeded",
        finished_at=datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=30),
    )
    orders = seed.row(
        "catalog.dataset",
        org_id=org,
        data_space_id=space,
        source_id=source,
        origin="source",
        schema_name="sales",
        table_name="orders",
    )

    def column(name: str, ordinal: int, **values: object) -> uuid.UUID:
        return seed.row(
            "catalog.column_meta",
            org_id=org,
            dataset_id=orders,
            dataset_version=1,
            name=name,
            ordinal=ordinal,
            data_type="text",
            normalized_type="string",
            **values,
        )

    status = column("status", 1)
    phone = column("customer_phone", 2, pii_label="phone")
    column("order_date", 3)
    column("amount", 4, description="Thành tiền sau chiết khấu, VND", description_status="approved")
    for col, value in ((status, "P"), (phone, "0912345678")):
        seed.row(
            "catalog.column_profile",
            org_id=org,
            column_id=col,
            scan_run_id=run,
            sample_rows=100,
            top_values=f'[{{"value": "{value}", "count": 60}}]',
        )
    return {
        "org": org,
        "owner": owner,
        "steward": steward,
        "source": source,
        "orders": orders,
        "run": run,
        "stale": stale,
    }


async def test_a_scan_drafts_descriptions_that_reach_the_table_only_once_accepted(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = _world(seed)
    model = _Model()
    monkeypatch.setattr(questions, "gateway", lambda: model)

    def scan(run: uuid.UUID) -> Event:
        return Event(
            uuid.uuid4(),
            w["org"],
            dictionary.SCANNED,
            "scan_run",
            run,
            {"source_id": str(w["source"]), "status": "succeeded", "scan_run_id": str(run)},
        )

    # A scan that ended long ago (one written before this handler existed) is not drafted.
    await dictionary.scanned(scan(w["stale"]))
    assert model.prompts == []
    await dictionary.scanned(scan(w["run"]))
    await dictionary.scanned(scan(w["run"]))  # redelivered: no model call, nothing opened twice
    assert len(model.prompts) == 1

    # A personal column is described from its name: its values never reach the model.
    assert "0912345678" not in model.prompts[0]
    assert "status (string) — mẫu: P" in model.prompts[0]
    assert "amount" not in model.prompts[0]
    rows = seed.all(
        "SELECT id, status, diff FROM inbox.proposal WHERE kind = 'data_dictionary' AND target_ref = %s",
        w["orders"],
    )
    assert len(rows) == 1
    pid, status, diff = rows[0]
    assert status == "pending_review"
    assert diff["table"] == "Mỗi dòng là một đơn hàng bán qua Internet"
    # A column the table lacks, an identifier, a described column: dropped by the server.
    assert diff["columns"] == {
        "order_date": "Ngày đặt hàng",
        "status": "Trạng thái đơn: P chờ, S đã giao",
    }
    # Nothing is in the catalogue before a person accepts.
    assert seed.one("SELECT description FROM catalog.dataset WHERE id = %s", w["orders"]) is None
    assert (
        seed.one(
            "SELECT count(*) FROM inbox.hitl_request WHERE source_ref = %s AND kind = 'approve_proposal'",
            pid,
        )
        == 1
    )

    # Meanwhile a person describes order_date: their text is kept.
    seed.conn.cursor().execute(
        "UPDATE catalog.column_meta SET description = 'Ngày khách đặt' WHERE dataset_id = %s"
        " AND name = 'order_date'",
        (str(w["orders"]),),
    )
    seed.conn.cursor().execute(
        "UPDATE inbox.proposal SET status = 'accepted' WHERE id = %s", (str(pid),)
    )
    await proposals.decided(
        Event(
            uuid.uuid4(),
            w["org"],
            proposals.DECIDED,
            "proposal",
            pid,
            {"proposal_id": str(pid), "status": "accepted", "reviewer_id": str(w["steward"])},
        )
    )
    assert seed.one("SELECT status FROM inbox.proposal WHERE id = %s", pid) == "applied"
    assert seed.one(
        "SELECT description, description_status FROM catalog.dataset WHERE id = %s", w["orders"]
    ) == ("Mỗi dòng là một đơn hàng bán qua Internet", "approved")
    described = dict(
        seed.all(
            "SELECT name, description FROM catalog.column_meta WHERE dataset_id = %s", w["orders"]
        )
    )
    assert described == {
        "status": "Trạng thái đơn: P chờ, S đã giao",
        "customer_phone": None,
        "order_date": "Ngày khách đặt",
        "amount": "Thành tiền sau chiết khấu, VND",
    }

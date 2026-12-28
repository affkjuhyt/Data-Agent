"""An alert, wherever the api shows it, as its reader may see it (docs/design/analytics.md §9): on
a metric a policy keeps from them it is not found; read with its monitor owner's wider rights,
its figures are withheld (summary cut after the metric and period, no value, no explanation)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from psycopg2.extras import Json

from .test_monitor import Org, client, seed_alert, seed_monitor
from .test_monitor import mon as mon

pytestmark = [pytest.mark.integration, pytest.mark.security]

DU_NO = "Dư nợ kỳ 2026-09 = 900.\nLuật: trên ngưỡng 1.\nMở điều tra."
BARE = "Dư nợ kỳ 2026-09.\nLuật: trên ngưỡng 1.\nMở điều tra."


def _metrics(bank: Org) -> dict[str, uuid.UUID]:
    """Two certified metrics on one table: du_no reads balance, no_xau group_code."""
    dataset = bank.seed.row(
        "catalog.dataset",
        org_id=bank.org,
        data_space_id=bank.space,
        origin="derived",
        schema_name="bank",
        table_name="loan",
        enabled=True,
    )
    entity = bank.seed.row(
        "context.semantic_entity",
        org_id=bank.org,
        data_space_id=bank.space,
        code="khoan_vay",
        name="Khoản vay",
        primary_dataset_id=dataset,
        key_columns=["id"],
    )
    made = {"dataset": dataset}
    for code, column in (("du_no", "balance"), ("no_xau", "group_code")):
        bank.seed.row(
            "context.semantic_measure",
            org_id=bank.org,
            data_space_id=bank.space,
            entity_id=entity,
            code=f"m_{code}",
            name=code,
            expression=f"SUM({column})",
            aggregation="sum",
        )
        metric = bank.seed.row(
            "context.metric",
            org_id=bank.org,
            data_space_id=bank.space,
            code=code,
            owner_id=bank.users["owner"],
            current_version=1,
            status="active",
        )
        bank.seed.row(
            "context.metric_version",
            org_id=bank.org,
            metric_id=metric,
            version=1,
            display_name=code,
            expression=f"m_{code}",
            period_semantics="end_of_period",
            status="certified",
            certified_by=bank.users["owner"],
            certified_at="2026-01-01T00:00:00Z",
            valid_from="2026-01-01T00:00:00Z",
        )
        made[code] = metric
    return made


def _alert(bank: Org, metric: uuid.UUID) -> uuid.UUID:
    return seed_alert(
        bank,
        seed_monitor(bank, metric_id=metric),
        period_label="2026-09",
        summary=DU_NO,
        value=900,
        threshold_value=1,
        explanation="Dư nợ tăng vì khoản vay mới.",
    )


def _policy(
    bank: Org, dataset: uuid.UUID, kind: str, applies_to: dict[str, Any], **extra: Any
) -> None:
    bank.seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=dataset,
        name=f"Chính sách {kind} {uuid.uuid4().hex[:4]}",
        kind=kind,
        applies_to=Json(applies_to),
        status="active",
        simulated_at="2026-09-01T08:00:00Z",
        activated_at="2026-09-01T09:00:00Z",
        activated_by=bank.users["steward"],
        **extra,
    )


async def _listed(bank: Org, who: str) -> dict[str, dict[str, Any]]:
    async with client(bank) as api:
        listed = await api.get("/v1/alerts", headers=bank.headers(who))
    assert listed.status_code == 200, listed.text
    return {a["id"]: a for a in listed.json()["items"]}


async def test_an_alert_on_a_metric_masked_from_its_reader_is_not_found(mon: Org) -> None:  # noqa: F811
    made = _metrics(mon)
    shown, hidden = _alert(mon, made["du_no"]), _alert(mon, made["no_xau"])
    colleague = str(mon.users["colleague"])
    _policy(
        mon,
        made["dataset"],
        "mask",
        {"user_ids": [colleague]},
        columns=["group_code"],
        mask_method="last4",
    )
    assert set(await _listed(mon, "colleague")) == {str(shown)}
    assert set(await _listed(mon, "owner")) == {str(shown), str(hidden)}
    async with client(mon) as api:
        assert (
            await api.get(f"/v1/alerts/{hidden}", headers=mon.headers("colleague"))
        ).status_code == 404
        acked = await api.post(f"/v1/alerts/{hidden}:ack", headers=mon.headers("colleague"))
        assert acked.status_code == 404
        opened = await api.post(
            "/v1/workspaces",
            json={"title": "Điều tra", "created_from": "alert", "created_from_ref": str(hidden)},
            headers=mon.headers("colleague"),
        )
        assert opened.status_code == 422, opened.text
    assert mon.one("SELECT status FROM monitor.alert WHERE id = %s", hidden) == "open"


async def test_a_row_scoped_reader_sees_the_alert_without_its_figures(mon: Org) -> None:  # noqa: F811
    made = _metrics(mon)
    alert = str(_alert(mon, made["du_no"]))
    mon.run(
        "UPDATE org.data_space_member SET row_scope = %s WHERE principal_id = %s",
        Json({"branch_code": ["HN1"]}),
        mon.users["colleague"],
    )
    seen = (await _listed(mon, "colleague"))[alert]
    assert (seen["summary"], seen["value"], seen["explanation"]) == (BARE, None, None)
    assert float(seen["threshold_value"]) == 1
    # The monitor's owner read the figures: theirs to see.
    full = (await _listed(mon, "owner"))[alert]
    assert (full["summary"], float(full["value"])) == (DU_NO, 900)
    async with client(mon) as api:
        one = await api.get(f"/v1/alerts/{alert}", headers=mon.headers("colleague"))
        acked = await api.post(f"/v1/alerts/{alert}:ack", headers=mon.headers("colleague"))
        opened = await api.post(
            "/v1/workspaces",
            json={"title": "Điều tra", "created_from": "alert", "created_from_ref": alert},
            headers=mon.headers("colleague"),
        )
    assert one.json()["summary"] == acked.json()["summary"] == BARE
    assert acked.json()["status"] == "ack" and acked.json()["value"] is None
    assert opened.status_code == 201, opened.text
    assert opened.json()["description"] == BARE


async def test_a_row_policy_on_its_table_withholds_the_figures_from_a_person_only(
    mon: Org,  # noqa: F811
) -> None:
    made = _metrics(mon)
    alert = str(_alert(mon, made["du_no"]))
    colleague = str(mon.users["colleague"])
    # Holding only for an agent's reads: the person reads the alert as themselves.
    _policy(
        mon,
        made["dataset"],
        "row",
        {"user_ids": [colleague], "actors": ["agent"]},
        condition_expr="group_code = 1",
    )
    assert (await _listed(mon, "colleague"))[alert]["summary"] == DU_NO
    _policy(mon, made["dataset"], "row", {"user_ids": [colleague]}, condition_expr="group_code = 1")
    seen = (await _listed(mon, "colleague"))[alert]
    assert (seen["summary"], seen["value"]) == (BARE, None)


async def test_a_policy_on_a_table_its_filter_reads_counts_too(mon: Org) -> None:  # noqa: F811
    made = _metrics(mon)
    branch = mon.seed.row(
        "catalog.dataset",
        org_id=mon.org,
        data_space_id=mon.space,
        origin="derived",
        schema_name="bank",
        table_name="branch",
        enabled=True,
    )
    entity = mon.seed.row(
        "context.semantic_entity",
        org_id=mon.org,
        data_space_id=mon.space,
        code="chi_nhanh",
        name="Chi nhánh",
        primary_dataset_id=branch,
        key_columns=["code"],
    )
    mon.seed.row(
        "context.semantic_dimension",
        org_id=mon.org,
        data_space_id=mon.space,
        entity_id=entity,
        code="vung",
        name="vùng",
        expression="region_name",
    )
    mon.run(
        "UPDATE context.metric_version SET filters = %s WHERE metric_id = %s",
        Json([{"dimension": "vung", "op": "=", "values": ["Miền Bắc"]}]),
        made["du_no"],
    )
    alert = str(_alert(mon, made["du_no"]))
    colleague = str(mon.users["colleague"])
    _policy(mon, branch, "row", {"user_ids": [colleague]}, condition_expr="code = 'HN1'")
    assert (await _listed(mon, "colleague"))[alert]["summary"] == BARE
    _policy(
        mon, branch, "mask", {"user_ids": [colleague]}, columns=["region_name"], mask_method="last4"
    )
    assert alert not in await _listed(mon, "colleague")
    assert (await _listed(mon, "owner"))[alert]["summary"] == DU_NO

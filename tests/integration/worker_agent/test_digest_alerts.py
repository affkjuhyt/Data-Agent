"""A digest's alerts are its owner's to read: only on a metric they may ask about, in a Data Space
they may ask in, and without the figures another's wider row scope read (digests.alerts)."""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

import pytest

from services.worker_agent import digests

from . import test_answers
from .conftest import Seed
from .test_answers import Bank, build

warehouse = test_answers.warehouse

pytestmark = [pytest.mark.integration]

AS_OF = datetime.date(2026, 9, 30)


def metric_id(bank: Bank, code: str) -> uuid.UUID:
    return bank.seed.one(  # type: ignore[return-value]
        "SELECT id FROM context.metric WHERE data_space_id = %s AND code = %s", bank.space, code
    )


def alert_on(bank: Bank, code: str, summary: str) -> None:
    watch = bank.seed.row(
        "monitor.monitor",
        org_id=bank.org,
        data_space_id=bank.space,
        owner_id=bank.user,
        metric_id=metric_id(bank, code),
        rule_kind="threshold",
        rule=json.dumps({"direction": "above", "value": 1}),
        schedule_cron="0 8 * * *",
    )
    bank.seed.row(
        "monitor.alert",
        org_id=bank.org,
        monitor_id=watch,
        fired_at="2026-09-29T02:00:00Z",
        period_label="2026-09",
        summary=summary,
        dedup_key=f"{code}-2026-09",
    )


def member(bank: Bank, **values: Any) -> uuid.UUID:
    user = bank.seed.row(
        "org.app_user",
        org_id=bank.org,
        external_id=f"kc-{uuid.uuid4().hex[:6]}",
        username=f"u-{uuid.uuid4().hex[:6]}",
        display_name="Người đọc",
    )
    role = bank.seed.row(
        "org.role",
        org_id=bank.org,
        code=f"ASK-{uuid.uuid4().hex[:6]}",
        name="Ask",
        capabilities=["ask"],
    )
    bank.seed.row(
        "org.data_space_member",
        org_id=bank.org,
        data_space_id=bank.space,
        principal_type="user",
        principal_id=user,
        role_id=role,
        **values,
    )
    return user


NPL = "Tỷ lệ nợ xấu kỳ 2026-09 = 4.2.\nLuật: trên ngưỡng 1.\nMở điều tra."
DU_NO = "Dư nợ kỳ 2026-09 = 900.\nLuật: trên ngưỡng 1.\nMở điều tra."


async def test_a_masked_column_withholds_its_metrics_alerts_and_figures(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    alert_on(bank, "NPL_RATIO", NPL)
    alert_on(bank, "DU_NO", DU_NO)
    assert sorted(await digests.alerts(bank.org, bank.space, bank.user, AS_OF)) == [DU_NO, NPL]
    # NPL_RATIO reads group_code; DU_NO only balance. A mask withholds the metrics reading its
    # column; a column policy would withhold the whole table.
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Ẩn nhóm nợ",
        kind="mask",
        columns=["group_code"],
        mask_method="last4",
        status="active",
        simulated_at="2026-09-01T08:00:00Z",
        activated_at="2026-09-01T09:00:00Z",
        activated_by=bank.user,
    )
    assert await digests.alerts(bank.org, bank.space, bank.user, AS_OF) == [DU_NO]
    ids = [metric_id(bank, "NPL_RATIO"), metric_id(bank, "DU_NO")]
    kpis = await digests.kpis(bank.org, bank.space, bank.user, ids, AS_OF)
    assert [k.code for k in kpis] == ["DU_NO"]


async def test_an_owner_who_may_not_ask_in_the_space_gets_none_of_its_alerts(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    alert_on(bank, "DU_NO", DU_NO)
    outsider = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-x", username="x", display_name="X"
    )
    assert await digests.alerts(bank.org, bank.space, outsider, AS_OF) == []


async def test_a_narrower_row_scope_reads_the_alert_without_the_figures_another_read(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    alert_on(bank, "DU_NO", DU_NO)
    seated = member(bank)
    assert await digests.alerts(bank.org, bank.space, seated, AS_OF) == [DU_NO]
    narrow = member(bank, row_scope=json.dumps({"branch_code": ["HN1"]}))
    assert await digests.alerts(bank.org, bank.space, narrow, AS_OF) == [
        "Dư nợ kỳ 2026-09.\nLuật: trên ngưỡng 1.\nMở điều tra."
    ]
    # A policy that holds only for a person's own reads narrows the digest's reader too.
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Người đọc chỉ thấy khoản vay bán lẻ",
        kind="row",
        applies_to=json.dumps({"actors": ["person"]}),
        condition_expr="group_code = 1",
        status="active",
        simulated_at="2026-09-01T08:00:00Z",
        activated_at="2026-09-01T09:00:00Z",
        activated_by=bank.user,
    )
    assert await digests.alerts(bank.org, bank.space, seated, AS_OF) == [
        "Dư nợ kỳ 2026-09.\nLuật: trên ngưỡng 1.\nMở điều tra."
    ]

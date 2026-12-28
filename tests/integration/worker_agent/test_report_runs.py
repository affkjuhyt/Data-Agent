"""UC-08-03: worker-agent renders a scheduled report once per permission group, checks it before
sending, stores it and tells its recipients in the app (services/worker_agent/report_runs.py),
and its Temporal schedule requests a run when the cron fires (schedules.targets.fire)."""

from __future__ import annotations

import datetime
import json
import types
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import report_runs, storage
from services.worker_agent.channels import gateway
from services.worker_agent.main import run_once
from services.worker_agent.schedules import targets

from . import test_answers
from .conftest import Seed
from .test_answers import Bank, activate, build, seat
from .test_column_masking import catalogue_columns

warehouse = test_answers.warehouse

pytestmark = [pytest.mark.integration]

SQL = "SELECT branch_code, sum(balance) AS b FROM loan GROUP BY 1 ORDER BY 1"


class Store:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    async def put(self, bucket: str, key: str, body: bytes, content_type: str) -> None:
        assert bucket == "da-results"
        self.files[key] = body

    async def get(self, bucket: str, key: str) -> bytes | None:
        return self.files.get(key)


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Store:
    fake = Store()
    monkeypatch.setattr(storage, "_store", fake)
    return fake


async def drain() -> None:
    source = OutboxTableSource(schema="monitor", event_types=frozenset(report_runs.HANDLERS))
    while await run_once(source, report_runs.HANDLERS, batch=20):
        pass


def schedule(
    bank: Bank, *, kind: str = "report", formats: tuple[str, ...] = ("html", "xlsx")
) -> uuid.UUID:
    ws = None
    if kind == "report":
        ws = bank.seed.row(
            "workspace.workspace",
            org_id=bank.org,
            data_space_id=bank.space,
            owner_id=bank.user,
            title="Dư nợ",
        )
        bank.seed.row(
            "workspace.tile",
            org_id=bank.org,
            workspace_id=ws,
            position=0,
            kind="sql",
            title="Dư nợ theo chi nhánh",
            spec=json.dumps({"sql": SQL}),
        )
    return bank.seed.row(
        "monitor.report_schedule",
        org_id=bank.org,
        data_space_id=bank.space,
        kind=kind,
        workspace_id=ws,
        owner_id=bank.user,
        title="Báo cáo dư nợ",
        cron="0 8 * * *",
        as_of_rule="end_of_previous_day",
        formats=list(formats),
        status="active",
    )


def recipient(
    bank: Bank,
    report: uuid.UUID,
    user: Any,
    group: str = "g1",
    channels: tuple[str, ...] = ("in_app",),
) -> None:
    bank.seed.row(
        "monitor.report_recipient",
        org_id=bank.org,
        report_schedule_id=report,
        principal_type="user",
        principal_id=user,
        channels=list(channels),
        permission_group=group,
    )


def request(bank: Bank, report: uuid.UUID, kind: str = "report") -> uuid.UUID:
    run = bank.seed.row(
        "monitor.report_run",
        org_id=bank.org,
        report_schedule_id=report,
        kind=kind,
        as_of="2026-10-21",
        trigger="run_now",
        status="running",
    )
    bank.seed.row(
        "monitor.outbox",
        org_id=bank.org,
        aggregate_type="report_run",
        aggregate_id=run,
        event_type=report_runs.EVENT_TYPE,
        payload=json.dumps({"report_run_id": str(run), "requested_by": str(bank.user)}),
    )
    return run


def run_of(seed: Seed, run: uuid.UUID) -> tuple[Any, ...]:
    return seed.one("SELECT status, checks, outputs FROM monitor.report_run WHERE id = %s", run)  # type: ignore[return-value]


def told(seed: Seed, run: uuid.UUID) -> list[tuple[Any, ...]]:
    with seed.conn.cursor() as cur:
        cur.execute(
            "SELECT user_id, kind, body FROM notify.notification WHERE source_ref = %s ORDER BY user_id",
            (str(run),),
        )
        return list(cur.fetchall())


def other_user(seed: Seed, bank: Bank) -> Any:
    return seed.one("SELECT id FROM org.app_user WHERE org_id = %s AND username = 'o'", bank.org)


@pytest.mark.req("AC-02-04-02")
async def test_a_report_is_rendered_stored_and_told_to_its_recipients(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    catalogue_columns(seed, bank)
    report = schedule(bank)
    recipient(bank, report, bank.user)
    seat(seed, bank, other_user(seed, bank))
    recipient(bank, report, other_user(seed, bank))
    run = request(bank, report)
    await drain()
    status, checks, outputs = run_of(seed, run)
    assert status == "sent", (checks, outputs)
    assert {c["status"] for c in checks.values()} == {"pass"}
    assert sorted(o["format"] for o in outputs) == ["html", "xlsx"]
    assert all(o["delivery"] == "stored" and o["permission_group"] == "g1" for o in outputs)
    # AL-13: each output names its sections, the query run that read each and the datasets it
    # read at their versions.
    version = seed.one("SELECT current_version FROM catalog.dataset WHERE id = %s", bank.loans)
    for output in outputs:
        [section] = output["sections"]
        assert section["title"] == "Dư nợ theo chi nhánh" and section["ok"] is True
        assert section["dataset_versions"] == [{"dataset_id": str(bank.loans), "version": version}]
        assert (
            seed.one(
                "SELECT caller_kind FROM query.query_run WHERE id = %s", section["query_run_id"]
            )
            == "tile"
        )
    page = store.files[f"report-runs/{run}/g1.html"].decode()
    assert "Dư nợ theo chi nhánh" in page and "<td>HN1</td>" in page and "21/10/2026" in page
    # Both told in the app, with no figures in the notification.
    assert [(k, b) for _, k, b in told(seed, run)] == [("report", None), ("report", None)]
    assert (
        seed.one(
            "SELECT payload->>'status' FROM monitor.outbox WHERE aggregate_id = %s AND event_type = %s",
            run,
            report_runs.DELIVERED,
        )
        == "sent"
    )


async def test_a_member_with_narrower_rights_does_not_receive_the_groups_rendering(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    catalogue_columns(seed, bank)
    narrow = other_user(seed, bank)
    seat(seed, bank, narrow)
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Chỉ bán lẻ cho O",
        kind="row",
        applies_to=json.dumps({"user_ids": [str(narrow)]}),
        condition_expr="group_code = 1",
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=bank.user,
    )
    report = schedule(bank, formats=("html",))
    recipient(bank, report, bank.user)
    recipient(bank, report, narrow)  # saved in the same group before the policy
    run = request(bank, report)
    await drain()
    status, checks, _ = run_of(seed, run)
    assert status == "partially_sent" and checks["rights"]["status"] == "fail"
    notified = told(seed, run)
    # The group is rendered with one member's rights; the other, whose SQL would differ, is left
    # out. Either way no one receives figures computed with rights other than their own.
    assert len([u for u, k, _ in notified if k == "report"]) == 1
    # The owner hears who was left out, as an alert.
    assert [k for u, k, _ in notified if str(u) == str(bank.user)].count("alert") == 1


@pytest.mark.req("AC-02-04-07")
async def test_a_recipient_with_narrower_rights_gets_their_own_rendering_saying_what_is_left_out(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    catalogue_columns(seed, bank)
    north = other_user(seed, bank)
    seat(seed, bank, north)
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Chỉ miền Bắc",
        kind="row",
        applies_to=json.dumps({"user_ids": [str(north)]}),
        condition_expr="branch_code IN ('HN1','HN2')",
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=bank.user,
    )
    report = schedule(bank, formats=("html",))
    recipient(bank, report, bank.user, group="g1")
    # Saved after the policy: the North reader is a permission group of their own.
    recipient(bank, report, north, group="g2")
    run = request(bank, report)
    await drain()
    status, _, _ = run_of(seed, run)
    assert status == "sent"
    whole = store.files[f"report-runs/{run}/g1.html"].decode()
    theirs = store.files[f"report-runs/{run}/g2.html"].decode()
    assert "<td>SG1</td>" in whole and report_runs.NOT_PERMITTED not in whole
    # The South's branch is not in theirs, and the table says something was left out.
    assert "<td>SG1</td>" not in theirs and "<td>HN1</td>" in theirs
    assert report_runs.NOT_PERMITTED in theirs


@pytest.mark.req("AC-08-03-06")
async def test_a_report_reading_personal_data_is_not_sent(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    catalogue_columns(seed, bank)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.column_meta SET pii_label = 'account_no'"
            " WHERE dataset_id = %s AND name = 'branch_code'",
            (str(bank.loans),),
        )
    report = schedule(bank)
    recipient(bank, report, bank.user)
    run = request(bank, report)
    await drain()
    status, checks, outputs = run_of(seed, run)
    assert (status, outputs) == ("blocked_by_checks", [])
    assert "branch_code (account_no)" in checks["personal_data"]["detail"]
    assert store.files == {}


class Mailbox:
    def __init__(self) -> None:
        self.sent: list[tuple[str, Any]] = []

    async def send(self, address: str, m: Any) -> None:
        self.sent.append((address, m))


@pytest.mark.req("AC-08-03-06")
async def test_a_bound_email_gets_the_card_and_an_unbound_one_makes_it_partial(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    catalogue_columns(seed, bank)
    mailbox = Mailbox()
    monkeypatch.setattr(gateway, "senders", lambda: {"email": mailbox})
    seed.row(
        "notify.channel_binding",
        org_id=bank.org,
        user_id=bank.user,
        channel="email",
        external_address="a@bank.example",
        verified_at="2026-10-17T00:00:00Z",
        status="active",
    )
    report = schedule(bank, formats=("html", "pdf"))
    recipient(bank, report, bank.user, channels=("in_app", "email"))
    seat(seed, bank, other_user(seed, bank))
    recipient(bank, report, other_user(seed, bank), channels=("email",))  # bound to nothing
    run = request(bank, report)
    await drain()
    status, _, outputs = run_of(seed, run)
    assert status == "partially_sent"
    assert {o["format"]: o["delivery"] for o in outputs} == {
        "html": "stored",
        "pdf": "not_supported",
    }
    ((address, card),) = mailbox.sent
    assert address == "a@bank.example" and card.subject == "[Báo cáo] Báo cáo dư nợ"
    # A title, a date and the way in: no figure goes out by mail (BR-35).
    assert f"/analyst/digest/{run}" in card.link and "HN1" not in card.text
    assert seed.one(
        "SELECT channel, status FROM notify.channel_delivery WHERE user_id = %s", bank.user
    ) == ("email", "sent")


async def test_a_digest_tells_its_owner_the_key_metrics_the_alerts_and_what_waits(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    activate(bank, metrics=("DU_NO",))
    du_no = seed.one(
        "SELECT id FROM context.metric WHERE data_space_id = %s AND code = 'DU_NO'", bank.space
    )
    digest = schedule(bank, kind="digest", formats=("html",))
    recipient(bank, digest, bank.user)
    # The metric list travels only in the schedule's event (no column holds it).
    seed.row(
        "monitor.outbox",
        org_id=bank.org,
        aggregate_type="report_schedule",
        aggregate_id=digest,
        event_type="report_schedule.created",
        payload=json.dumps({"metric_ids": [str(du_no)]}),
        published_at="2026-10-01T00:00:00Z",
    )
    watch = seed.row(
        "monitor.monitor",
        org_id=bank.org,
        data_space_id=bank.space,
        owner_id=bank.user,
        metric_id=du_no,
        rule_kind="threshold",
        rule=json.dumps({"op": ">", "value": 1}),
        schedule_cron="0 8 * * *",
    )
    seed.row(
        "monitor.alert",
        org_id=bank.org,
        monitor_id=watch,
        fired_at="2026-09-29T02:00:00Z",
        summary="Dư nợ vượt ngưỡng",
        dedup_key="du-no-2026-09",
    )
    seed.row(
        "inbox.hitl_request",
        org_id=bank.org,
        kind="approve_proposal",
        title="Duyệt chỉ số",
        source_service="context",
        assignee_id=bank.user,
    )
    run = bank.seed.row(
        "monitor.report_run",
        org_id=bank.org,
        report_schedule_id=digest,
        kind="digest",
        as_of="2026-09-30",
        trigger="schedule",
        status="running",
    )
    seed.row(
        "monitor.outbox",
        org_id=bank.org,
        aggregate_type="report_run",
        aggregate_id=run,
        event_type=report_runs.EVENT_TYPE,
        payload=json.dumps({"report_run_id": str(run)}),
    )
    await drain()
    status, checks, outputs = run_of(seed, run)
    assert status == "sent", (checks, outputs)
    page = store.files[f"report-runs/{run}/g1.html"].decode()
    assert "Số liệu đến ngày 30/09/2026, 1 chỉ số chính." in page
    assert "Có 1 cảnh báo trong 7 ngày qua." in page and "Dư nợ vượt ngưỡng" in page
    assert "1 việc đang chờ bạn duyệt." in page
    # Every figure links to the run it was computed by.
    query_run = seed.one(
        "SELECT id FROM query.query_run WHERE caller_id = (SELECT v.id FROM context.metric_version v"
        " WHERE v.metric_id = %s ORDER BY v.version DESC LIMIT 1) ORDER BY started_at DESC LIMIT 1",
        du_no,
    )
    assert f"/query-runs/{query_run}" in page
    assert [(k, b) for _, k, b in told(seed, run)] == [("digest", None)]


@pytest.mark.req("AC-08-04-05")
async def test_a_quiet_week_still_makes_a_short_digest(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    digest = schedule(bank, kind="digest", formats=("html",))
    recipient(bank, digest, bank.user)
    run = request(bank, digest, kind="digest")
    await drain()
    status, _, _ = run_of(seed, run)
    assert status == "sent"
    assert (
        "Không có thay đổi vượt ngưỡng trong kỳ."
        in store.files[f"report-runs/{run}/g1.html"].decode()
    )


async def test_the_scheduler_requests_a_run_once_when_the_cron_fires(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    report = schedule(bank)
    # 08:00 in Hà Nội on 22/10 is 01:00 UTC; the report is dated the day before.
    at = datetime.datetime(2026, 10, 22, 1, 0, tzinfo=datetime.UTC)
    assert (await targets.fire("report", bank.org, report, at)).endswith(" running")
    assert await targets.fire("report", bank.org, report, at) == "already served"
    assert (
        await targets.fire("report", bank.org, report, at + datetime.timedelta(hours=1))
        == "not due"
    )
    as_of, trigger, status = seed.one(
        "SELECT as_of, trigger, status FROM monitor.report_run WHERE report_schedule_id = %s",
        report,
    )  # type: ignore[misc]
    assert (str(as_of), trigger, status) == ("2026-10-21", "schedule", "running")
    assert (
        seed.one(
            "SELECT count(*) FROM monitor.outbox WHERE event_type = %s AND payload->>'report_schedule_id' = %s",
            report_runs.EVENT_TYPE,
            report,
        )
        == 1
    )


@pytest.mark.req("AC-02-04-05")
async def test_a_period_whose_data_has_not_come_tells_the_recipients_instead(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    catalogue_columns(seed, bank)
    # The loans of the period are missing from their data product.
    activate(bank, freshness="missing")
    report = schedule(bank, formats=("html",))
    recipient(bank, report, bank.user)
    run = request(bank, report)
    await drain()
    status, checks, outputs = run_of(seed, run)
    assert status == "blocked_by_checks" and outputs == []
    assert checks["data_ready"]["status"] == "fail"
    assert "Dư nợ theo chi nhánh" in checks["data_ready"]["detail"]
    assert not any(k.startswith(f"report-runs/{run}/") for k in store.files)
    [(user, kind, body)] = told(seed, run)
    assert str(user) == str(bank.user) and kind == "report" and "chưa về đủ" in body


@pytest.mark.req("AC-02-04-06")
async def test_a_recipient_outside_the_data_space_waits_for_an_approval(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    from services.worker_agent import resolutions

    bank = build(seed, warehouse, monkeypatch)
    catalogue_columns(seed, bank)
    outsider = other_user(seed, bank)  # never seated in the bank's Data Space
    report = schedule(bank, formats=("html",))
    recipient(bank, report, bank.user)
    recipient(bank, report, outsider, group="g2")
    run = request(bank, report)
    await drain()
    status, checks, _ = run_of(seed, run)
    # The owner's copy goes; the outsider's waits, and a person is asked in the inbox.
    assert status == "partially_sent"
    assert checks["external_recipients"]["status"] == "fail"
    assert [str(u) for u, k, _ in told(seed, run) if k == "report"] == [str(bank.user)]
    assert f"report-runs/{run}/g2.html" not in store.files
    asked = seed.one(
        "SELECT payload FROM monitor.outbox WHERE aggregate_id = %s AND event_type = %s",
        run,
        "hitl.requested",
    )
    assert asked["kind"] == "report_publish" and asked["source_ref"] == str(run)
    assert asked["subject"] == {
        "kind": "report_schedule",
        "id": asked["context"]["report_schedule_id"],
    }
    assert asked["excluded_approver_ids"] == [str(bank.user)]

    # The request opens in the inbox once, however often the run's events are delivered.
    from services.worker_agent import hitl

    opener = OutboxTableSource(schema="monitor", event_types=frozenset(hitl.HANDLERS))
    while await run_once(opener, hitl.HANDLERS, batch=20):
        pass
    request_id = report_runs.approval_id(run)
    assert seed.one("SELECT context->'held' FROM inbox.hitl_request WHERE id = %s", request_id) == [
        str(outsider)
    ]
    # Someone outside added after the request was made is not part of what is approved.
    late = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-late", username="late", display_name="L"
    )
    recipient(bank, report, late, group="g3")

    def decided(request: Any) -> Any:
        return types.SimpleNamespace(
            org_id=bank.org,
            payload={
                "hitl_request_id": str(request),
                "kind": "report_publish",
                "source_service": "monitor",
                "source_ref": str(run),
                "status": "approved",
                "resolved_by": str(uuid.uuid4()),
            },
        )

    def others() -> list[Any]:
        return seed.all(
            "SELECT id FROM monitor.report_run WHERE report_schedule_id = %s AND id <> %s",
            report,
            run,
        )

    # A decision that is not this run's request starts nothing.
    await resolutions.act_on_decision(decided(uuid.uuid4()))  # type: ignore[arg-type]
    await drain()
    assert others() == []
    # Approved, twice: one run sends it to the outsider the request named, and no one else.
    for _ in range(2):
        await resolutions.act_on_decision(decided(request_id))  # type: ignore[arg-type]
    await drain()
    [(sent,)] = others()
    status, _, outputs = run_of(seed, sent)
    assert status == "sent" and [o["permission_group"] for o in outputs] == ["external"]
    assert [str(u) for u, k, _ in told(seed, sent) if k == "report"] == [str(outsider)]


async def test_a_recipient_whose_seat_has_ended_is_outside(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    former = other_user(seed, bank)
    seat(seed, bank, former)
    seed.one(
        "UPDATE org.data_space_member SET valid_until = now() - interval '1 day'"
        " WHERE principal_id = %s RETURNING 1",
        former,
    )
    assert await report_runs.outside_the_space(bank.org, bank.space, {former, bank.user}) == {
        former
    }


@pytest.mark.req("AC-08-03-01")
async def test_a_report_concludes_with_what_changed_where_from_and_what_to_decide(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    # "Cuối tháng trước", read on 01/11/2026, is 31/10/2026.
    assert report_runs.as_of_for("end_of_previous_month", datetime.date(2026, 11, 1)) == (
        datetime.date(2026, 10, 31)
    )
    bank = build(seed, warehouse, monkeypatch)
    catalogue_columns(seed, bank)
    report = schedule(bank)
    recipient(bank, report, bank.user)
    first = request(bank, report)
    await drain()
    assert run_of(seed, first)[0] == "sent"
    page = store.files[f"report-runs/{first}/g1.html"].decode()
    assert "<h2>Kết luận</h2>" in page and "kỳ đầu tiên" in page
    # The figures of the group are kept beside its rendering, not on the run row.
    assert f"report-runs/{first}/g1.figures.json" in store.files
    assert "HN1" not in json.dumps(run_of(seed, first)[2])
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE bank.loan SET balance = balance + 300 WHERE branch_code = 'HN1'")
    try:
        second = request(bank, report)
        await drain()
    finally:
        with seed.conn.cursor() as cur:
            cur.execute("UPDATE bank.loan SET balance = balance - 300 WHERE branch_code = 'HN1'")
    page = store.files[f"report-runs/{second}/g1.html"].decode()
    # Three rows of HN1 moved by 300 each: its total by 900, and only it.
    assert "Điều gì đổi: Dư nợ theo chi nhánh (1/" in page and "HN1: 1.500 → 2.400" in page
    assert "Vì sao: chênh lệch đến nhiều nhất từ HN1 (+900)" in page
    assert "Cần quyết gì:" in page


@pytest.mark.req("AC-08-03-04")
async def test_a_group_whose_rendering_fails_is_told_late_while_the_other_gets_its_report(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    catalogue_columns(seed, bank)
    report = schedule(bank)
    recipient(bank, report, bank.user, group="g1")
    late = other_user(seed, bank)
    seat(seed, bank, late)
    recipient(bank, report, late, group="g2")
    # The second group's rendering fails (its reader's query cannot run today).
    render = report_runs._render

    async def failing(
        org: uuid.UUID, space: uuid.UUID, user: uuid.UUID, tile: Any, run_id: uuid.UUID
    ) -> report_runs.Rendered:
        if str(user) == str(late):
            return report_runs.Rendered(tile.title, note="nguồn không trả lời", ok=False)
        return await render(org, space, user, tile, run_id)

    monkeypatch.setattr(report_runs, "_render", failing)
    run = request(bank, report)
    await drain()
    status, checks, outputs = run_of(seed, run)
    assert status == "partially_sent", checks
    assert {o["permission_group"] for o in outputs} == {"g1"}
    assert f"report-runs/{run}/g1.html" in store.files
    assert not any(k.startswith(f"report-runs/{run}/g2") for k in store.files)
    assert checks["late_groups"]["status"] == "fail"
    # The first group got its report; the second its late notice, with the reason.
    notices = {user: (kind, body) for user, kind, body in told(seed, run)}
    assert notices[bank.user] == ("report", None)
    kind, body = notices[late]
    assert kind == "report" and "Dư nợ theo chi nhánh" in body and "lượt chạy sau" in body


def digest_of(bank: Bank, metric_codes: tuple[str, ...]) -> uuid.UUID:
    """A digest of the reader's chosen metrics, and a run of it for 30/09/2026."""
    seed = bank.seed
    ids = [
        str(
            seed.one(
                "SELECT id FROM context.metric WHERE data_space_id = %s AND code = %s",
                bank.space,
                code,
            )
        )
        for code in metric_codes
    ]
    digest = schedule(bank, kind="digest", formats=("html",))
    recipient(bank, digest, bank.user)
    seed.row(
        "monitor.outbox",
        org_id=bank.org,
        aggregate_type="report_schedule",
        aggregate_id=digest,
        event_type="report_schedule.created",
        payload=json.dumps({"metric_ids": ids}),
        published_at="2026-10-01T00:00:00Z",
    )
    run = seed.row(
        "monitor.report_run",
        org_id=bank.org,
        report_schedule_id=digest,
        kind="digest",
        as_of="2026-09-30",
        trigger="schedule",
        status="running",
    )
    seed.row(
        "monitor.outbox",
        org_id=bank.org,
        aggregate_type="report_run",
        aggregate_id=run,
        event_type=report_runs.EVENT_TYPE,
        payload=json.dumps({"report_run_id": str(run)}),
    )
    return run


@pytest.mark.req("AC-08-04-01")
async def test_one_digest_covers_every_data_space_its_reader_may_ask_in(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    other = seed.row(
        "org.data_space", org_id=bank.org, code="DS-HT", name="Huy động", steward_id=bank.user
    )
    # Something fired in the second Data Space the reader keeps, on a metric of its own: an alert
    # on a metric the reader cannot be shown is left out (digests.alerts).
    deposits = seed.row(
        "context.semantic_entity",
        org_id=bank.org,
        data_space_id=other,
        code="tien_gui",
        name="Tiền gửi",
        primary_dataset_id=bank.loans,
        key_columns=["branch_code"],
    )
    seed.row(
        "context.semantic_measure",
        org_id=bank.org,
        data_space_id=other,
        entity_id=deposits,
        code="so_du",
        name="so_du",
        expression="SUM(balance)",
        aggregation="sum",
        additivity="semi",
    )
    metric = seed.row(
        "context.metric",
        org_id=bank.org,
        data_space_id=other,
        code="TIEN_GUI",
        owner_id=bank.user,
        current_version=1,
        status="active",
    )
    seed.row(
        "context.metric_version",
        org_id=bank.org,
        metric_id=metric,
        version=1,
        display_name="Tiền gửi",
        expression="so_du",
        unit="tỷ đồng",
        period_semantics="end_of_period",
        status="certified",
        certified_by=bank.user,
        certified_at="2026-06-01T00:00:00Z",
        valid_from="2026-06-01T00:00:00Z",
    )
    watching = seed.row(
        "monitor.monitor",
        org_id=bank.org,
        data_space_id=other,
        owner_id=bank.user,
        metric_id=metric,
        rule_kind="threshold",
        rule=json.dumps({"direction": "above", "value": 1}),
        schedule_cron="0 8 * * *",
    )
    seed.row(
        "monitor.alert",
        org_id=bank.org,
        monitor_id=watching,
        fired_at="2026-09-29T02:00:00Z",
        summary="Tiền gửi vượt ngưỡng",
        dedup_key="tg-2026-09",
    )
    run = digest_of(bank, ("DU_NO",))
    await drain()
    assert run_of(seed, run)[0] == "sent"
    page = store.files[f"report-runs/{run}/g1.html"].decode()
    # The home Data Space's metric and the other's alert, each named by its Data Space.
    assert "Tín dụng: Dư nợ" in page and "Huy động: Tiền gửi vượt ngưỡng" in page


@pytest.mark.req("AC-08-04-02")
async def test_a_metric_with_no_traceable_figure_is_named_and_left_out_of_the_digest(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    broken = seed.row(
        "context.metric",
        org_id=bank.org,
        data_space_id=bank.space,
        code="KHONG_TINH",
        owner_id=bank.user,
        current_version=1,
        status="active",
    )
    seed.row(
        "context.metric_version",
        org_id=bank.org,
        metric_id=broken,
        version=1,
        display_name="Chỉ số không tính được",
        expression="khong_co_measure",
        period_semantics="sum_over_period",
        status="certified",
        certified_by=bank.user,
        certified_at="2026-06-01T00:00:00Z",
        valid_from="2026-06-01T00:00:00Z",
    )
    run = digest_of(bank, ("DU_NO", "KHONG_TINH"))
    await drain()
    page = store.files[f"report-runs/{run}/g1.html"].decode()
    table = page.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
    # In the table only the figure with its query run; the other named, not shown.
    assert "Dư nợ" in table and "Chỉ số không tính được" not in table
    assert "Không đưa vào vì không truy được số: Chỉ số không tính được" in page
    assert table.count("cách tính") == 1


@pytest.mark.req("AC-08-04-03", "AC-08-04-06")
async def test_an_overdue_product_says_how_far_its_data_reaches_and_the_digest_holds_no_row(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, store: Store
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    product = activate(bank, freshness="overdue", metrics=("DU_NO",))
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.data_product_member SET last_as_of = '2026-08-31'"
            " WHERE data_product_id = %s AND member_kind = 'dataset'",
            (str(product),),
        )
    run = digest_of(bank, ("DU_NO", "NPL_RATIO"))
    await drain()
    page = store.files[f"report-runs/{run}/g1.html"].decode()
    # Both metrics read the overdue loans table: the date stands where the number would.
    assert page.count("dữ liệu đến 31/08/2026") == 2
    assert "chỉ số chưa có số mới vì dữ liệu quá hạn cập nhật" in page
    # Aggregates only (BR-125): no branch, no row of the table, whoever reads it.
    assert not any(code in page for code in ("HN1", "HN2", "SG1"))

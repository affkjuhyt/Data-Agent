"""A monitor's alert told to its watchers (UC-08-02, worker_agent/alert_delivery.py), on the bank
of test_answers.py where NPL_RATIO is 10% in 09/2026: the owner and the recipients get its three
lines in the app and on the channels they chose, the external card without a figure; a monitor
set to with_analysis has its investigation opened for the owner."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import alert_delivery, monitor_runs
from services.worker_agent.channels import gateway

from .conftest import Seed
from .test_answers import Bank, build, seat, warehouse  # noqa: F401  (fixture)
from .test_channels import TEAMS, Recorder
from .test_digest_alerts import member
from .test_monitor_runs import AT, watch

pytestmark = [pytest.mark.integration]


@pytest.fixture
def bank(seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> Bank:  # noqa: F811
    return build(seed, warehouse, monkeypatch)


def _event(seed: Seed, made: uuid.UUID) -> Event:
    [(event_id, org, payload)] = seed.all(
        "SELECT id, org_id, payload FROM monitor.outbox WHERE event_type = 'alert.fired'"
        " AND payload->>'monitor_id' = %s",
        str(made),
    )
    return Event(
        event_id, org, alert_delivery.FIRED, "alert", uuid.UUID(payload["alert_id"]), payload
    )


@pytest.mark.req("AC-08-02-01")
async def test_an_alert_reaches_its_watchers_with_its_three_lines_and_its_investigation(
    seed: Seed, bank: Bank, monkeypatch: pytest.MonkeyPatch
) -> None:
    watcher = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-w", username="w", display_name="W"
    )
    seat(seed, bank, watcher)
    seed.row(
        "notify.notification_pref",
        org_id=bank.org,
        user_id=watcher,
        kind="alert",
        channels="{in_app,teams}",
    )
    seed.row(
        "notify.channel_binding",
        org_id=bank.org,
        user_id=watcher,
        channel="teams",
        external_address=TEAMS,
        verified_at="2026-10-17T00:00:00Z",
        status="active",
    )
    teams = Recorder()
    monkeypatch.setattr(gateway, "senders", lambda: {"teams": teams})
    made = watch(bank, "threshold", {"direction": "above", "value": 5})
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE monitor.monitor SET notify_mode = 'with_analysis', recipients = %s"
            " WHERE id = %s",
            (json.dumps([{"user_id": str(watcher)}]), str(made)),
        )
    assert (await monitor_runs.evaluate(bank.org, made, AT)).startswith("alert ")
    event = _event(seed, made)
    await alert_delivery.fired(event)
    # Told twice (a member joined): nobody is told again.
    await alert_delivery.fired(event)

    alert = event.aggregate_id
    told = seed.all(
        "SELECT user_id, kind, body, link FROM notify.notification WHERE source_ref = %s",
        alert,
    )
    assert {row[0] for row in told} == {bank.user, watcher} and len(told) == 2
    for _, kind, body, link in told:
        assert kind == "alert" and link == f"/analysis/alerts/{alert}"
        # What changed, the rule, what to do; and the investigation opened.
        lines = body.splitlines()
        assert "2026-09" in lines[0] and "Luật" in lines[1] and "điều tra" in lines[2].lower()
        assert "/analysis/sessions/" in body
    # The watcher who chose Teams got the card there: a title and a link, no figure.
    [(address, card)] = teams.sent
    assert address == TEAMS and "%" not in card.text and str(alert) in card.link
    assert (
        seed.one(
            "SELECT channel || ':' || status FROM notify.channel_delivery WHERE user_id = %s",
            watcher,
        )
        == "teams:sent"
    )
    # The investigation, once, for the owner, created from the alert.
    [(owner, plan)] = seed.all(
        "SELECT owner_id, params->'investigation'->'plan'->>'goal' FROM workspace.workspace"
        " WHERE created_from = 'alert' AND created_from_ref = %s",
        alert,
    )
    assert owner == bank.user and "Tỷ lệ nợ xấu" in plan


async def test_an_alert_only_monitor_opens_no_investigation(seed: Seed, bank: Bank) -> None:
    made = watch(bank, "threshold", {"direction": "above", "value": 5})
    await monitor_runs.evaluate(bank.org, made, AT)
    event = _event(seed, made)
    await alert_delivery.fired(event)
    assert (
        seed.one(
            "SELECT count(*) FROM workspace.workspace WHERE created_from_ref = %s",
            event.aggregate_id,
        )
        == 0
    )
    assert (
        seed.one(
            "SELECT count(*) FROM notify.notification WHERE source_ref = %s", event.aggregate_id
        )
        == 1
    )


async def test_only_the_watchers_who_may_open_the_data_space_are_told(
    seed: Seed, bank: Bank
) -> None:
    """The alert's lines carry the space's figures: a recipient never seated in it, or whose
    seat has ended, is not told. The screen names a recipient as principal_type/principal_id."""

    def person(name: str) -> Any:
        return seed.row(
            "org.app_user",
            org_id=bank.org,
            external_id=f"kc-{name}",
            username=name,
            display_name=name,
        )

    seated, outsider, former = person("seated"), person("outsider"), person("former")
    seat(seed, bank, seated)
    seat(seed, bank, former)
    made = watch(bank, "threshold", {"direction": "above", "value": 5})
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE org.data_space_member SET valid_until = now() - interval '1 day'"
            " WHERE principal_id = %s",
            (str(former),),
        )
        cur.execute(
            "UPDATE monitor.monitor SET recipients = %s WHERE id = %s",
            (
                json.dumps(
                    [
                        {"user_id": str(outsider)},
                        {"user_id": str(former)},
                        {"principal_type": "user", "principal_id": str(seated)},
                    ]
                ),
                str(made),
            ),
        )
    assert (await monitor_runs.evaluate(bank.org, made, AT)).startswith("alert ")
    event = _event(seed, made)
    await alert_delivery.fired(event)
    told = seed.all(
        "SELECT user_id FROM notify.notification WHERE source_ref = %s", event.aggregate_id
    )
    # The owner holds the space as its steward; the seated watcher is told; no one else.
    assert {row[0] for row in told} == {bank.user, seated}


async def test_a_reader_who_may_see_less_is_told_without_the_figures(
    seed: Seed, bank: Bank
) -> None:
    narrow = member(bank, row_scope=json.dumps({"branch_code": ["HN1"]}))
    made = watch(bank, "threshold", {"direction": "above", "value": 5})
    seed.one(
        "UPDATE monitor.monitor SET recipients = %s WHERE id = %s RETURNING id",
        json.dumps([{"user_id": str(narrow)}]),
        made,
    )
    assert (await monitor_runs.evaluate(bank.org, made, AT)).startswith("alert ")
    event = _event(seed, made)
    await alert_delivery.fired(event)
    told = dict(
        seed.all(
            "SELECT user_id, body FROM notify.notification WHERE source_ref = %s",
            event.aggregate_id,
        )
    )
    # The owner read the figures; the narrower reader gets the metric, period and rule only.
    assert "=" in told[bank.user].splitlines()[0]
    assert told[narrow].splitlines()[0] == "Tỷ lệ nợ xấu kỳ 2026-09."
    assert told[narrow].splitlines()[1:] == told[bank.user].splitlines()[1:]


async def test_an_alert_on_a_metric_its_watchers_may_not_read_is_told_to_no_one(
    seed: Seed, bank: Bank
) -> None:
    made = watch(bank, "threshold", {"direction": "above", "value": 5})
    assert (await monitor_runs.evaluate(bank.org, made, AT)).startswith("alert ")
    # NPL_RATIO reads group_code: masked, the metric is withheld from every reader.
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
    event = _event(seed, made)
    await alert_delivery.fired(event)
    assert (
        seed.one(
            "SELECT count(*) FROM notify.notification WHERE source_ref = %s", event.aggregate_id
        )
        == 0
    )


@pytest.mark.req("AC-08-02-04")
async def test_a_late_source_is_not_judged_and_its_owner_is_told_the_data_is_not_updated(
    seed: Seed, bank: Bank
) -> None:
    watcher = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-w2", username="w2", display_name="W2"
    )
    made = watch(bank, "threshold", {"direction": "above", "value": 5})
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE monitor.monitor SET recipients = %s WHERE id = %s",
            (json.dumps([{"user_id": str(watcher)}]), str(made)),
        )
        # Past its freshness SLA (housekeeping.py): the source waits in needs_fix.
        cur.execute(
            "UPDATE catalog.source SET status = 'needs_fix', status_reason = %s"
            " WHERE data_space_id = %s",
            (
                "Quá hạn độ mới: job “loans” nạp thành công lần cuối lúc 06:00 20/11/2026 (UTC)",
                str(bank.space),
            ),
        )
    outcome = await monitor_runs.evaluate(bank.org, made, AT)
    assert outcome == "skipped QUALITY_BLOCKED (owner told)"
    # No metric alert: the rule was not judged on old figures.
    kinds = seed.all("SELECT kind, summary FROM monitor.alert WHERE monitor_id = %s", made)
    assert [k for k, _ in kinds] == ["data_stale"]
    assert kinds[0][1].startswith("Dữ liệu chưa cập nhật") and "Quá hạn độ mới" in kinds[0][1]
    # Once a day: the next evaluation that day tells no one again.
    assert await monitor_runs.evaluate(bank.org, made, AT) == "skipped QUALITY_BLOCKED"
    await alert_delivery.fired(_event(seed, made))
    # The owner is told, not the watchers: the data is theirs to chase.
    told = seed.all(
        "SELECT user_id, title FROM notify.notification WHERE source_ref IN"
        " (SELECT id FROM monitor.alert WHERE monitor_id = %s)",
        made,
    )
    assert [(u, "chưa cập nhật" in t) for u, t in told] == [(bank.user, True)]
    # Back within its SLA, the monitor judges again and a metric alert can fire.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.source SET status = 'active', status_reason = NULL"
            " WHERE data_space_id = %s",
            (str(bank.space),),
        )
    assert (await monitor_runs.evaluate(bank.org, made, AT)).startswith("alert ")

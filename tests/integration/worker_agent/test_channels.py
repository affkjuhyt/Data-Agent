"""The channel gateway tells people outside the app (worker-agent channels/): a request in Cần
bạn reaches its assignee in the app and on the email and Teams they bound and chose; a failed
channel hands over to another; a test and a binding's code go where they were asked."""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent.channels import gateway
from services.worker_agent.channels.cards import Message
from services.worker_agent.channels.senders import SendFailed
from services.worker_agent.main import run_once

from .conftest import Seed

pytestmark = [pytest.mark.integration]

TEAMS = "https://prod-12.westus.logic.azure.com/workflows/abc/triggers/manual/paths/invoke"
EMAIL = "linh@helios.corp"


class Recorder:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[tuple[str, Message]] = []

    async def send(self, address: str, m: Message) -> None:
        if self.fail:
            raise SendFailed("Teams answered 502")
        self.sent.append((address, m))


def person(seed: Seed, channels: list[str]) -> tuple[uuid.UUID, uuid.UUID]:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Kênh thử")
    user = seed.row("org.app_user", org_id=org, external_id="kc-c", username="c", display_name="C")
    seed.row(
        "notify.notification_pref",
        org_id=org,
        user_id=user,
        kind="hitl",
        channels="{" + ",".join(channels) + "}",
    )
    for channel, address in (("teams", TEAMS), ("email", EMAIL)):
        seed.row(
            "notify.channel_binding",
            org_id=org,
            user_id=user,
            channel=channel,
            external_address=address,
            verified_at="2026-10-17T00:00:00Z",
            status="active",
        )
    return org, user


def opened(seed: Seed, org: uuid.UUID, user: uuid.UUID, *, risk: str = "high") -> uuid.UUID:
    request = seed.row(
        "inbox.hitl_request",
        org_id=org,
        kind="checkpoint",
        risk=risk,
        title="Báo giá vàng (demo): duyệt gửi kết quả",
        context=json.dumps({"preview": "Nguyễn Văn A, CCCD 012345678901"}),
        source_service="agent",
        assignee_id=user,
    )
    seed.row(
        "inbox.outbox",
        org_id=org,
        aggregate_type="hitl_request",
        aggregate_id=request,
        event_type="hitl.opened",
        payload=json.dumps({"hitl_request_id": str(request), "kind": "checkpoint", "risk": risk}),
    )
    return request


async def drain() -> None:
    for schema, types in (("inbox", gateway.INBOX_EVENTS), ("notify", gateway.NOTIFY_EVENTS)):
        source = OutboxTableSource(schema=schema, event_types=types)
        while await run_once(source, gateway.HANDLERS, batch=50):
            pass


def deliveries(seed: Seed, user: uuid.UUID) -> list[tuple[Any, ...]]:
    with seed.conn.cursor() as cur:
        cur.execute(
            "SELECT channel, status, error FROM notify.channel_delivery WHERE user_id = %s"
            " ORDER BY created_at, channel",
            (str(user),),
        )
        return list(cur.fetchall())


def senders(monkeypatch: pytest.MonkeyPatch, **by_channel: Recorder) -> None:
    monkeypatch.setattr(gateway, "senders", lambda: dict(by_channel))


async def test_a_request_reaches_its_assignee_in_the_app_and_on_the_channels_they_chose(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, user = person(seed, ["in_app", "teams"])
    teams, email = Recorder(), Recorder()
    senders(monkeypatch, teams=teams, email=email)
    request = opened(seed, org, user)
    await drain()
    assert seed.one(
        "SELECT kind, title, link, priority FROM notify.notification WHERE source_ref = %s", request
    ) == ("hitl", "Báo giá vàng (demo): duyệt gửi kết quả", "/home?inbox=open", "high")
    assert deliveries(seed, user) == [("teams", "sent", None)]
    # Teams only, as chosen; email is bound but not asked for.
    [(address, card)] = teams.sent
    assert address == TEAMS and email.sent == []
    # BR-68: the request's context (a name, a CCCD) never leaves the app; BR-67: a link only.
    assert "012345678901" not in card.text and "Nguyễn Văn A" not in card.text
    assert card.link.endswith("/home?inbox=open")


@pytest.mark.req("AC-08-06-03")
async def test_a_failed_channel_hands_the_card_to_another_bound_one(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, user = person(seed, ["in_app", "teams"])
    email = Recorder()
    senders(monkeypatch, teams=Recorder(fail=True), email=email)
    request = opened(seed, org, user)
    await drain()
    assert deliveries(seed, user) == [
        ("teams", "failed", "Teams answered 502"),
        ("email", "sent", None),
    ]
    assert [a for a, _ in email.sent] == [EMAIL]
    # And it is still in the notification centre.
    assert seed.one("SELECT kind FROM notify.notification WHERE source_ref = %s", request) == "hitl"


async def test_the_same_event_twice_tells_once(seed: Seed, monkeypatch: pytest.MonkeyPatch) -> None:
    org, user = person(seed, ["in_app", "email"])
    email = Recorder()
    senders(monkeypatch, teams=Recorder(), email=email)
    request = opened(seed, org, user)
    seed.row(
        "inbox.outbox",
        org_id=org,
        aggregate_type="hitl_request",
        aggregate_id=request,
        event_type="hitl.opened",
        payload=json.dumps({"hitl_request_id": str(request)}),
    )
    await drain()
    assert len(email.sent) == 1 and len(deliveries(seed, user)) == 1


class DiesOnce(Recorder):
    """The worker dies while the card is on its way: not a refused send (SendFailed), the handler
    itself ends in an error and the relay keeps the event for a later try."""

    def __init__(self) -> None:
        super().__init__()
        self.died = False

    async def send(self, address: str, m: Message) -> None:
        if not self.died:
            self.died = True
            raise ConnectionResetError("worker-agent stopped")
        await super().send(address, m)


async def test_a_card_the_worker_died_sending_is_sent_when_the_event_comes_back(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C7 (13/12/2026): the in-app notice was committed before the channels were tried, and the
    redelivery took that notice for "already told": the card never left the app."""
    org, user = person(seed, ["in_app", "email"])
    email = DiesOnce()
    senders(monkeypatch, teams=Recorder(), email=email)
    request = opened(seed, org, user)
    await drain()
    assert email.sent == [] and deliveries(seed, user) == []
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE inbox.outbox SET next_attempt_at = now()"
            " WHERE aggregate_id = %s AND published_at IS NULL",
            (str(request),),
        )
    await drain()
    assert [a for a, _ in email.sent] == [EMAIL]
    assert deliveries(seed, user) == [("email", "sent", None)]
    # One notice in the app, the one written before the worker died.
    assert seed.one("SELECT count(*) FROM notify.notification WHERE source_ref = %s", request) == 1


async def test_a_test_goes_on_the_channel_asked_and_a_code_to_the_address_being_bound(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, user = person(seed, ["in_app"])
    teams, email = Recorder(), Recorder()
    senders(monkeypatch, teams=teams, email=email)
    seed.row(
        "notify.outbox",
        org_id=org,
        aggregate_type="notification_test",
        aggregate_id=uuid.uuid4(),
        event_type="notification.test_requested",
        payload=json.dumps({"user_id": str(user), "channels": ["teams"]}),
    )
    monkeypatch.setenv("NOTIFY_VERIFICATION_SECRET", "s3cret")
    pending = seed.row(
        "notify.channel_binding",
        org_id=org,
        user_id=seed.row(
            "org.app_user", org_id=org, external_id="kc-d", username="d", display_name="D"
        ),
        channel="email",
        external_address="new@helios.corp",
        status="pending",
    )
    issued = datetime.datetime(2026, 10, 17, 12, 0, tzinfo=datetime.UTC)
    seed.row(
        "notify.outbox",
        org_id=org,
        aggregate_type="channel_binding",
        aggregate_id=pending,
        event_type="channel_binding.verification_requested",
        payload=json.dumps(
            {
                "binding_id": str(pending),
                "user_id": str(
                    seed.one("SELECT user_id FROM notify.channel_binding WHERE id = %s", pending)
                ),
                "channel": "email",
                "issued_at": issued.isoformat(),
            }
        ),
    )
    await drain()
    assert [a for a, _ in teams.sent] == [TEAMS]
    [(address, card)] = email.sent
    code = gateway.verification_code(b"s3cret", pending, "new@helios.corp", issued)
    assert address == "new@helios.corp" and code in card.text and len(code) == 6


async def test_a_test_requested_twice_is_sent_once(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, user = person(seed, ["in_app"])
    teams = Recorder()
    senders(monkeypatch, teams=teams, email=Recorder())
    request = uuid.uuid4()
    for _ in range(2):
        seed.row(
            "notify.outbox",
            org_id=org,
            aggregate_type="notification_test",
            aggregate_id=request,
            event_type="notification.test_requested",
            payload=json.dumps({"user_id": str(user), "channels": ["teams"]}),
        )
    await drain()
    assert len(teams.sent) == 1


class SlowTeams(Recorder):
    """A Teams webhook that takes as long as a real one: a fifth of a second a card."""

    async def send(self, address: str, m: Message) -> None:
        import asyncio

        await asyncio.sleep(0.2)
        await super().send(address, m)


@pytest.mark.req("AC-07-07-10", "AC-08-06-06")
async def test_two_hundred_cards_reach_teams_with_a_p95_under_ten_seconds(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    from libs import metrics
    from services.worker_agent.main import POLL_SECONDS

    org, user = person(seed, ["in_app", "teams"])
    teams = SlowTeams()
    senders(monkeypatch, teams=teams)
    observed: list[float] = []
    histogram = metrics.HITL_CHANNEL_DELIVERY_SECONDS.labels("teams", "sent")
    real = type(histogram).observe

    def observe(self: Any, value: float, *args: Any, **kwargs: Any) -> None:
        if self is histogram:
            observed.append(value)
        real(self, value, *args, **kwargs)

    monkeypatch.setattr(type(histogram), "observe", observe)
    # 200 cards an hour is one every 18 seconds; they come here ten at once, twenty times, so
    # each card waits behind nine others: a harder load than the hour asks for.
    for _ in range(20):
        for _ in range(10):
            opened(seed, org, user)
        await drain()
    assert len(teams.sent) == 200 and len(observed) == 200
    # On the cluster a card also waits for the relay to poll its outbox (POLL_SECONDS).
    p95 = sorted(observed)[int(len(observed) * 0.95) - 1] + POLL_SECONDS
    assert p95 <= 10, f"p95 {p95:.2f} s"


def quiet_now(seed: Seed, user: uuid.UUID) -> None:
    """The person's quiet hours run from an hour ago to an hour from now, in Hà Nội."""
    import zoneinfo

    now = datetime.datetime.now(zoneinfo.ZoneInfo("Asia/Ho_Chi_Minh"))
    window = {
        "from": (now - datetime.timedelta(hours=1)).strftime("%H:%M"),
        "to": (now + datetime.timedelta(hours=1)).strftime("%H:%M"),
    }
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE notify.notification_pref SET quiet_hours = %s WHERE user_id = %s",
            (json.dumps(window), str(user)),
        )


@pytest.mark.req("AC-08-07-04")
async def test_quiet_hours_hold_a_card_until_they_end_but_not_a_high_risk_request(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    from libs.dataagent_db.outbox_relay import Event
    from services.worker_agent.channels import quiet

    org, user = person(seed, ["in_app", "teams"])
    quiet_now(seed, user)
    teams = Recorder()
    senders(monkeypatch, teams=teams)
    calm = opened(seed, org, user, risk="medium")
    urgent = opened(seed, org, user, risk="high")
    await drain()
    # The high-risk request went now; the other waits, though it is in the app at once.
    assert len(teams.sent) == 1
    assert seed.one("SELECT count(*) FROM notify.notification WHERE source_ref = %s", calm) == 1
    [(event_id, payload, due)] = seed.all(
        "SELECT id, payload, next_attempt_at FROM notify.outbox WHERE event_type = %s"
        " AND payload->>'hitl_request_id' = %s",
        quiet.HELD,
        str(calm),
    )
    assert due > datetime.datetime.now(datetime.UTC)
    assert (
        seed.one("SELECT count(*) FROM notify.channel_delivery WHERE hitl_request_id = %s", urgent)
        == 1
    )
    # When the quiet hours end, the held card goes out.
    await quiet.on_held(Event(event_id, org, quiet.HELD, "notification", calm, payload))
    assert len(teams.sent) == 2
    assert (
        seed.one("SELECT status FROM notify.channel_delivery WHERE hitl_request_id = %s", calm)
        == "sent"
    )


def test_quiet_hours_span_midnight() -> None:
    from services.worker_agent.channels import quiet

    zone = datetime.timezone(datetime.timedelta(hours=7))
    night = {"from": "22:00", "to": "06:00"}
    at_23 = datetime.datetime(2026, 12, 13, 23, 0, tzinfo=zone)
    assert quiet.quiet_until(night, at_23) == datetime.datetime(2026, 12, 14, 6, 0, tzinfo=zone)
    at_5 = datetime.datetime(2026, 12, 14, 5, 0, tzinfo=zone)
    assert quiet.quiet_until(night, at_5) == datetime.datetime(2026, 12, 14, 6, 0, tzinfo=zone)
    assert quiet.quiet_until(night, at_23.replace(hour=12)) is None


@pytest.mark.req("AC-08-06-05")
async def test_a_decision_on_a_card_is_resolved_for_its_person_and_audited_with_its_channel(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    from libs.dataagent_db.outbox_relay import Event
    from services.worker_agent.channels import actions

    org, user = person(seed, ["in_app", "teams", "email"])
    senders(monkeypatch, teams=Recorder(fail=True), email=Recorder())
    request = opened(seed, org, user, risk="low")
    await drain()
    # Two copies exist: the failed Teams one and the email one; Teams is taken as acted on.
    teams_copy = seed.one(
        "SELECT id FROM notify.channel_delivery WHERE hitl_request_id = %s AND channel = 'teams'",
        request,
    )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE notify.channel_delivery SET status = 'acted', acted_at = now() WHERE id = %s",
            (str(teams_copy),),
        )
    await actions.acted(
        Event(
            uuid.uuid4(),
            org,
            actions.ACTED,
            "channel_delivery",
            teams_copy,
            {
                "delivery_id": str(teams_copy),
                "hitl_request_id": str(request),
                "user_id": str(user),
                "channel": "teams",
                "decision": "approve",
                "option": None,
            },
        )
    )
    status, response, by = seed.one(  # type: ignore[misc]
        "SELECT status, response, resolved_by FROM inbox.hitl_request WHERE id = %s", request
    )
    assert (status, by) == ("approved", user) and response["channel"] == "teams"
    # What waited on it goes on; audit has the decision with its channel.
    assert (
        seed.one(
            "SELECT payload->>'channel' FROM inbox.outbox WHERE aggregate_id = %s"
            " AND event_type = 'hitl.resolved'",
            request,
        )
        == "teams"
    )
    after = seed.one(
        "SELECT payload->'after' FROM inbox.outbox WHERE aggregate_id = %s"
        " AND event_type = 'audit.requested'",
        request,
    )
    assert after == {
        "status": "approved",
        "decision": "approve",
        "option": None,
        "channel": "teams",
    }
    # The other copy is handled: nobody decides it twice.
    assert (
        seed.one(
            "SELECT status FROM notify.channel_delivery WHERE hitl_request_id = %s AND channel = 'email'",
            request,
        )
        == "expired"
    )

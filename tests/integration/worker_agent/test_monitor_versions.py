"""A watched metric certified in a new version (UC-08-01, worker_agent/monitor_versions.py): its
active monitors pause and their owner is asked whether to switch; switched, the monitor runs again
on the new definition, kept, it stays paused. On the bank of test_answers.py."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import monitor_versions, resolutions

from .test_answers import Bank, build, warehouse  # noqa: F401  (fixture)
from .test_monitor_runs import watch

pytestmark = [pytest.mark.integration]


@pytest.fixture
def bank(seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> Bank:  # noqa: F811
    return build(seed, warehouse, monkeypatch)


def certified(bank: Bank, version: int) -> Event:
    return Event(
        uuid.uuid4(),
        bank.org,
        monitor_versions.CERTIFIED,
        "metric_version",
        uuid.uuid4(),
        {"metric_id": str(bank.npl), "version_id": str(uuid.uuid4()), "version": version},
    )


def answered(bank: Bank, monitor: uuid.UUID, option: str) -> Event:
    return Event(
        uuid.uuid4(),
        bank.org,
        resolutions.EVENT_TYPE,
        "hitl_request",
        uuid.uuid4(),
        {
            "kind": monitor_versions.KIND,
            "status": "answered",
            "decision": "answer",
            "option": option,
            "source_service": monitor_versions.SOURCE,
            "source_ref": str(monitor),
            "resolved_by": str(bank.user),
        },
    )


@pytest.mark.req("AC-08-01-03")
async def test_a_new_version_pauses_its_monitors_and_asks_their_owner_to_switch(
    bank: Bank,
) -> None:
    seed = bank.seed
    watching = watch(bank, "threshold", {"direction": "above", "value": 5})
    other = watch(bank, "threshold", {"direction": "above", "value": 100}, metric=uuid.uuid4())
    # A first version replaces nothing: no monitor is touched.
    await monitor_versions.certified(certified(bank, 1))
    assert seed.one("SELECT status FROM monitor.monitor WHERE id = %s", watching) == "active"

    await monitor_versions.certified(certified(bank, 2))
    status, why = seed.one(  # type: ignore[misc]
        "SELECT status, paused_reason FROM monitor.monitor WHERE id = %s", watching
    )
    assert status == "paused" and "NPL_RATIO" in why and "v2" in why
    # Another metric's monitor is not this version's business.
    assert seed.one("SELECT status FROM monitor.monitor WHERE id = %s", other) == "active"
    [(payload,)] = seed.all(
        "SELECT payload FROM monitor.outbox WHERE event_type = 'hitl.requested'"
        " AND aggregate_id = %s",
        watching,
    )
    assert payload["assignee_id"] == str(bank.user)
    assert [o["id"] for o in payload["options"]] == [monitor_versions.SWITCH, monitor_versions.KEEP]

    # Kept paused: nothing changes. Switched: the monitor runs on the new definition.
    await resolutions.act_on_decision(answered(bank, watching, monitor_versions.KEEP))
    assert seed.one("SELECT status FROM monitor.monitor WHERE id = %s", watching) == "paused"
    await resolutions.act_on_decision(answered(bank, watching, monitor_versions.SWITCH))
    assert seed.one(
        "SELECT status, paused_reason FROM monitor.monitor WHERE id = %s", watching
    ) == ("active", None)

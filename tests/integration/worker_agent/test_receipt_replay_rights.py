"""UC-01-07: a receipt is replayed with the rights of whoever asks for it (BR-177); someone who
may no longer read its data gets nothing of its figures back (AC-01-07-06)."""

from __future__ import annotations

import dataclasses
import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import replay
from services.worker_agent.main import run_once

from .conftest import Seed
from .test_answers import Agent, build, drain, script, seat, step
from .test_answers import warehouse as warehouse

pytestmark = [pytest.mark.integration]


async def _replayed(seed: Seed, bank: Any, receipt: Any, by: Any) -> uuid.UUID:
    replay_id = seed.row(
        "qa.receipt_replay",
        org_id=bank.org,
        receipt_id=receipt,
        requested_by=by,
        compiler_version_used="none",
        status="running",
    )
    seed.row(
        "qa.outbox",
        org_id=bank.org,
        aggregate_type="receipt_replay",
        aggregate_id=replay_id,
        event_type=replay.EVENT_TYPE,
        payload=json.dumps({"replay_id": str(replay_id), "requested_by": str(by)}),
    )
    source = OutboxTableSource(schema="qa", event_types=frozenset(replay.HANDLERS))
    while await run_once(source, replay.HANDLERS, batch=50):
        pass
    return replay_id


async def _answered(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Any:
    """An answer's receipt, asked by a person of the Data Space; their bank and id with it."""
    bank = build(seed, warehouse, monkeypatch)
    asker = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-ra", username="ra", display_name="RA"
    )
    seat(seed, bank, asker)
    text = "Dư nợ theo vùng tháng 9/2026"
    script(
        monkeypatch,
        Agent({text: step("query_metric", metric="DU_NO", group_by=["vung"], period="2026-09")}),
    )
    q = dataclasses.replace(bank, user=asker).ask(text)
    await drain()
    receipt = seed.one(
        "SELECT r.id FROM qa.answer_receipt r JOIN qa.answer a ON a.id = r.answer_id"
        " WHERE a.question_id = %s",
        q,
    )
    assert receipt is not None
    return bank, asker, receipt


@pytest.mark.req("AC-01-07-06")
async def test_a_replay_by_someone_who_lost_the_data_keeps_no_figure(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank, asker, receipt = await _answered(seed, warehouse, monkeypatch)
    # While they may read the data, the replay gives the figures back.
    kept = await _replayed(seed, bank, receipt, asker)
    status, outcome, results = seed.one(
        "SELECT status, outcome, figure_results FROM qa.receipt_replay WHERE id = %s", kept
    )
    assert (status, outcome) == ("completed", "identical") and results, results

    # Their seat in the Data Space is gone: nothing of the figures, the originals included.
    with seed.conn.cursor() as cur:
        cur.execute(
            "DELETE FROM org.data_space_member WHERE data_space_id = %s AND principal_id = %s",
            (str(bank.space), str(asker)),
        )
    lost = await _replayed(seed, bank, receipt, asker)
    assert seed.one(
        "SELECT status, outcome, cause_summary, figure_results::text FROM qa.receipt_replay"
        " WHERE id = %s",
        lost,
    ) == ("failed", None, replay.POLICY_DENIED, "[]")


async def test_a_replay_never_reaches_a_deleted_source(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank, asker, receipt = await _answered(seed, warehouse, monkeypatch)
    # The warehouse still answers: only the deletion keeps the replay away from it.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.source SET status = 'archived', deleted_at = now() WHERE id IN"
            " (SELECT r.source_id FROM query.query_run r JOIN qa.answer_receipt_figure f"
            " ON f.query_run_id = r.id WHERE f.receipt_id = %s)",
            (str(receipt),),
        )
        assert cur.rowcount == 1
    gone = await _replayed(seed, bank, receipt, asker)
    status, outcome, cause, runs = seed.one(
        "SELECT status, outcome, cause_summary, query_run_ids FROM qa.receipt_replay WHERE id = %s",
        gone,
    )
    assert (status, outcome, cause, runs) == (
        "completed",
        "not_reproducible",
        replay.SOURCE_DELETED,
        [],
    )

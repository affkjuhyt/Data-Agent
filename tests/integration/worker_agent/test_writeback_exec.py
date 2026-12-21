"""An approved writeback executed (UC-06-04 steps 4-5, writeback_exec.py) on the bank of
test_answers.py: the target written through the source's writeback login, in batches of 5,000
through a staging table whose totals must match the derived table's, the target's rows kept as a
snapshot first; a target or derived table that moved since the approved diff cancels the write and
computes the diff again."""

from __future__ import annotations

import decimal
import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import Event, OutboxTableSource
from services.worker_agent import proposals, questions, storage, writeback_diffs, writeback_exec
from services.worker_agent.main import run_once
from services.worker_agent.query.secrets import StaticReader

from . import test_answers
from .conftest import Seed
from .test_answers import PASSWORD, Bank, build
from .test_writeback_diffs import Tables, request, tables
from .test_writeback_diffs import drain as drain_preview

pytestmark = [pytest.mark.integration]

warehouse = test_answers.warehouse
WRITER_PASSWORD = "loans-writer"


class Store:
    def __init__(self) -> None:
        self.files: dict[tuple[str, str], bytes] = {}

    async def put(self, bucket: str, key: str, body: bytes, content_type: str) -> None:
        self.files[(bucket, key)] = body


def writable(bank: Bank, t: Tables, monkeypatch: pytest.MonkeyPatch) -> Store:
    """The source lets its owner's writeback login write the target, and only that table."""
    read_ref = f"secret/tenants/{bank.org}/sources/bank"
    write_ref = f"secret/tenants/{bank.org}/sources/bank-writeback"
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'loans_writer')"
            " THEN CREATE ROLE loans_writer LOGIN; END IF; END $$"
        )
        cur.execute("ALTER ROLE loans_writer PASSWORD %s", (WRITER_PASSWORD,))
        cur.execute("GRANT USAGE ON SCHEMA bank TO loans_writer")
        cur.execute(f"GRANT SELECT, INSERT, UPDATE ON bank.{t.target} TO loans_writer")
        cur.execute(
            "UPDATE catalog.source SET writeback_secret_ref = %s, writeback_tables = %s"
            " WHERE id = %s",
            (write_ref, [t.target], str(t.source)),
        )
    monkeypatch.setattr(
        questions,
        "_secrets",
        StaticReader(
            {
                read_ref: {"user": "loans_reader", "password": PASSWORD},
                write_ref: {"user": "loans_writer", "password": WRITER_PASSWORD},
            }
        ),
    )
    fake = Store()
    monkeypatch.setattr(storage, "_store", fake)
    return fake


async def approve(bank: Bank, made: uuid.UUID) -> None:
    """What the inbox does: the request submitted, a second person accepting its proposal."""
    approver = bank.seed.one(
        "SELECT id FROM org.app_user WHERE org_id = %s AND username = 'o'", bank.org
    )
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE pipeline.writeback_request SET status = 'submitted' WHERE id = %s",
            (str(made),),
        )
    await proposals._apply_writeback(
        Event(
            uuid.uuid4(),
            bank.org,
            proposals.DECIDED,
            "proposal",
            uuid.uuid4(),
            {"status": "accepted", "reviewer_id": str(approver)},
        ),
        {"target_ref": str(made)},
    )


async def drain() -> None:
    handlers = {**writeback_diffs.HANDLERS, **writeback_exec.HANDLERS}
    source = OutboxTableSource(schema="pipeline", event_types=frozenset(handlers))
    while await run_once(source, handlers, batch=50):
        pass


def state(seed: Seed, made: uuid.UUID) -> tuple[Any, ...]:
    return seed.one(  # type: ignore[return-value]
        "SELECT status, totals_check, snapshot_ref FROM pipeline.writeback_request WHERE id = %s",
        made,
    )


def _grow_derived(seed: Seed, t: Tables, rows: int) -> None:
    derived = seed.one("SELECT table_name FROM catalog.dataset WHERE id = %s", t.derived)
    with seed.conn.cursor() as cur:
        cur.execute(f'TRUNCATE workspace."{derived}"')
        cur.execute(
            f"INSERT INTO workspace.\"{derived}\" SELECT g, CASE WHEN g %% 2 = 0 THEN 'HN'"
            " ELSE 'SG' END, g * 10, NULL FROM generate_series(1, %s) AS g",
            (rows,),
        )


@pytest.mark.req("AC-06-04-01")
async def test_an_approved_write_of_twelve_thousand_rows_goes_in_three_batches_and_matches(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    t = tables(bank, [(1, "HN", 5, None), (2, "SG", 7, None)], [])
    _grow_derived(seed, t, 12_000)
    store = writable(bank, t, monkeypatch)
    made = request(bank, t.source, t.target, t.derived)
    await drain_preview()
    assert seed.one("SELECT status FROM pipeline.writeback_request WHERE id = %s", made) == (
        "previewed"
    )
    await approve(bank, made)
    assert seed.one("SELECT status FROM pipeline.writeback_request WHERE id = %s", made) == (
        "scheduled"
    )
    await drain()
    status, totals, snapshot = state(seed, made)
    assert status == "executed", totals
    assert totals["batches"] == [5_000, 5_000, 2_000] and totals["rows"] == 12_000
    assert (totals["updated"], totals["inserted"]) == (2, 11_998)
    expected = sum(g * 10 for g in range(1, 12_001))
    assert totals["matched"] is True and decimal.Decimal(totals["totals"]["balance"]) == expected
    assert seed.one(f"SELECT count(*), sum(balance) FROM bank.{t.target}") == (12_000, expected)
    # The target as it was, kept for an undo.
    [(key, body)] = store.files.items()
    assert snapshot == f"s3://{key[0]}/{key[1]}"
    assert {tuple(r[:2]) for r in json.loads(body)["rows"]} == {(1, "HN"), (2, "SG")}


@pytest.mark.req("AC-06-04-02")
async def test_staging_totals_that_differ_cancel_the_write_and_leave_the_target(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    t = tables(bank, [(1, "HN", 5, None)], [(1, "HN", 5, None)])
    derived = seed.one("SELECT table_name FROM catalog.dataset WHERE id = %s", t.derived)
    # The derived table holds a balance the target's numeric(18,2) rounds when staged.
    with seed.conn.cursor() as cur:
        cur.execute(f'ALTER TABLE workspace."{derived}" ALTER COLUMN balance TYPE numeric')
        cur.execute(f"INSERT INTO workspace.\"{derived}\" VALUES (2, 'SG', 100.005, NULL)")
    writable(bank, t, monkeypatch)
    made = request(bank, t.source, t.target, t.derived)
    await drain_preview()
    await approve(bank, made)
    await drain()
    status, totals, snapshot = state(seed, made)
    assert status == "cancelled_mismatch", totals
    assert totals["matched"] is False
    assert totals["columns"] == [{"column": "balance", "expected": "105.005", "found": "105.01"}]
    # Nothing reached the target.
    assert seed.all(f"SELECT id, balance FROM bank.{t.target} ORDER BY id") == [(1, 5)]
    assert snapshot is None


@pytest.mark.req("AC-06-04-04")
async def test_a_target_changed_after_the_preview_cancels_the_write_and_asks_the_diff_again(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    t = tables(bank, [(1, "HN", 5, None)], [(1, "HN", 9, None), (2, "SG", 3, None)])
    writable(bank, t, monkeypatch)
    made = request(bank, t.source, t.target, t.derived)
    await drain_preview()
    await approve(bank, made)
    # Someone edits the target between the approved preview and the window.
    with seed.conn.cursor() as cur:
        cur.execute(f"UPDATE bank.{t.target} SET balance = 6 WHERE id = 1")
    source = OutboxTableSource(schema="pipeline", event_types=frozenset(writeback_exec.HANDLERS))
    while await run_once(source, writeback_exec.HANDLERS, batch=50):
        pass
    status, totals, _ = state(seed, made)
    assert status == "draft" and totals["changed"] == ["target"], totals
    assert "đã đổi sau lúc xem trước" in totals["reason"]
    assert seed.one("SELECT approved_by FROM pipeline.writeback_request WHERE id = %s", made) is (
        None
    )
    # Nothing was written; the diff is computed again, to be submitted and approved again.
    assert seed.all(f"SELECT id, balance FROM bank.{t.target} ORDER BY id") == [(1, 6)]
    await drain_preview()
    status, summary = seed.one(  # type: ignore[misc]
        "SELECT status, diff_summary FROM pipeline.writeback_request WHERE id = %s", made
    )
    assert status == "previewed" and summary["updates"] == 1 and summary["inserts"] == 1


@pytest.mark.req("AC-06-04-01")
async def test_a_write_waits_for_its_window_and_never_runs_after_it_closes(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    t = tables(bank, [(1, "HN", 5, None)], [(1, "HN", 9, None)])
    writable(bank, t, monkeypatch)
    made = request(bank, t.source, t.target, t.derived)
    await drain_preview()
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE pipeline.writeback_request SET write_window ="
            " tstzrange(now() + interval '1 hour', now() + interval '2 hours') WHERE id = %s",
            (str(made),),
        )
    await approve(bank, made)
    # Its window has not opened: the event waits for it.
    await drain()
    assert state(seed, made)[0] == "scheduled"
    # The window passed while it waited (the worker was down): nothing is written.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE pipeline.writeback_request SET write_window ="
            " tstzrange(now() - interval '2 hours', now() - interval '1 hour') WHERE id = %s",
            (str(made),),
        )
        cur.execute(
            "UPDATE pipeline.outbox SET next_attempt_at = now() - interval '1 second'"
            " WHERE aggregate_id = %s AND event_type = %s",
            (str(made), writeback_exec.EVENT_TYPE),
        )
    await drain()
    status, totals, _ = state(seed, made)
    assert status == "failed" and "cửa sổ ghi" in totals["reason"]
    assert seed.all(f"SELECT id, balance FROM bank.{t.target}") == [(1, 5)]


@pytest.mark.parametrize(
    ("before_death", "expected"),
    [
        # The worker stopped before the customer's commit: the target is as approved.
        ([], ("executed", None, [(1, 9), (2, 3)])),
        # It stopped after the commit, before ending the request.
        (
            [
                "UPDATE bank.{t} SET balance = 9 WHERE id = 1",
                "INSERT INTO bank.{t} VALUES (2, 'SG', 3, NULL)",
            ],
            ("executed", True, [(1, 9), (2, 3)]),
        ),
        # Someone else changed the target meanwhile: a person checks it against the snapshot.
        (["UPDATE bank.{t} SET balance = 6 WHERE id = 1"], ("failed", None, [(1, 6)])),
    ],
    ids=["not-written", "written", "moved"],
)
async def test_a_write_whose_worker_stopped_is_recovered_when_its_event_comes_again(
    seed: Seed,
    warehouse: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    before_death: list[str],
    expected: tuple[Any, ...],
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    t = tables(bank, [(1, "HN", 5, None)], [(1, "HN", 9, None), (2, "SG", 3, None)])
    writable(bank, t, monkeypatch)
    made = request(bank, t.source, t.target, t.derived)
    await drain_preview()
    await approve(bank, made)
    with seed.conn.cursor() as cur:
        # What a claim left: executing, the snapshot's place noted before the write.
        cur.execute(
            "UPDATE pipeline.writeback_request SET status = 'executing', snapshot_ref = 's3://b/k'"
            " WHERE id = %s",
            (str(made),),
        )
        for statement in before_death:
            cur.execute(statement.format(t=t.target))
    await drain()
    status, totals, snapshot = state(seed, made)
    want_status, recovered, rows = expected
    assert status == want_status, totals
    assert totals.get("recovered") is recovered
    assert seed.all(f"SELECT id, balance FROM bank.{t.target} ORDER BY id") == rows
    # The undo stays named whatever the outcome; a write done again names its own snapshot.
    assert snapshot.startswith("s3://")
    if status == "failed":
        assert snapshot == "s3://b/k" and "snapshot_ref" in totals["reason"]

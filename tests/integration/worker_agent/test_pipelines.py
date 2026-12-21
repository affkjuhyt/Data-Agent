"""Pipelines run for real (UC-06-01, UC-06-02): SQL steps chained on the source of their input,
rows counted per step, the money totals held by every step that is not a filter, and the result
saved as a workspace table registered in the catalogue and in lineage."""

from __future__ import annotations

import decimal
import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db import versioning
from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import pipelines
from services.worker_agent.main import run_once

from .conftest import Seed
from .test_answers import Bank, build, warehouse  # noqa: F401  (fixture)

pytestmark = [pytest.mark.integration]

SELECT = {
    "kind": "compute",
    "description": "Lấy khoản vay",
    "code": "SELECT branch_code, group_code, balance, product_code FROM loan",
}
DROP_INTERNAL = {
    "kind": "filter",
    "description": "Bỏ cho vay nội bộ",
    "code": "SELECT * FROM t WHERE product_code <> 'NOI_BO'",
    "drop_condition": "product_code = 'NOI_BO'",
}
DOUBLE = {
    "kind": "compute",
    "description": "Nhân đôi (sai)",
    "code": "SELECT branch_code, balance * 2 AS balance FROM t",
}


async def drain() -> None:
    source = OutboxTableSource(schema="pipeline", event_types=frozenset(pipelines.HANDLERS))
    while await run_once(source, pipelines.HANDLERS, batch=20):
        pass


def pipeline(bank: Bank, steps: list[dict[str, Any]]) -> uuid.UUID:
    with bank.seed.conn.cursor() as cur:
        pid = uuid.uuid4()
        cur.execute(
            "INSERT INTO pipeline.pipeline (id, org_id, data_space_id, name, owner_id,"
            " input_dataset_ids, steps, scope) VALUES (%s,%s,%s,%s,%s,%s::uuid[],%s,'data_space')",
            (
                str(pid),
                str(bank.org),
                str(bank.space),
                f"p-{pid.hex[:6]}",
                str(bank.user),
                [str(bank.loans)],
                json.dumps(steps),
            ),
        )
    return pid


def request(bank: Bank, pid: uuid.UUID, event: str, mode: str = "full", **extra: Any) -> uuid.UUID:
    run = bank.seed.row(
        "pipeline.pipeline_run", org_id=bank.org, pipeline_id=pid, mode=mode, status="running"
    )
    bank.seed.row(
        "pipeline.outbox",
        org_id=bank.org,
        aggregate_type="pipeline_run",
        aggregate_id=run,
        event_type=event,
        payload=json.dumps(
            {
                "pipeline_run_id": str(run),
                "pipeline_id": str(pid),
                "data_space_id": str(bank.space),
                "requested_by": str(bank.user),
                **extra,
            }
        ),
    )
    return run


@pytest.mark.req("AC-06-01-01")
async def test_a_run_counts_rows_and_records_what_a_filter_drops(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    run = request(bank, pipeline(bank, [SELECT, DROP_INTERNAL]), pipelines.RUN)
    await drain()
    status, rows_in, rows_out, dropped, totals = seed.one(
        "SELECT status, rows_in, rows_out, rows_dropped, totals_check FROM pipeline.pipeline_run"
        " WHERE id = %s",
        run,
    )
    assert (status, rows_in, rows_out) == ("succeeded", 7, 6)
    assert dropped == [
        {
            "step": 2,
            "kind": "filter",
            "rows": 1,
            "condition": "product_code = 'NOI_BO'",
            "totals": {"balance": "5000.00", "group_code": "5"},
        }
    ]
    assert totals["matched"] is True
    # The rows after each step, for the pipeline page's in and out columns.
    assert totals["step_rows"] == [7, 6]


async def test_a_preview_reads_a_sample_and_a_test_run_the_whole_input(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    pid = pipeline(bank, [SELECT, DROP_INTERNAL])
    sampled = request(bank, pid, pipelines.RUN, mode="preview")
    whole = request(bank, pid, pipelines.RUN, mode="preview")
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE pipeline.pipeline_run SET sample_rows = 3 WHERE id = %s", (str(sampled),)
        )
        cur.execute(
            "UPDATE pipeline.pipeline_run SET sample_rows = NULL WHERE id = %s", (str(whole),)
        )
    await drain()
    read = "SELECT status, rows_in FROM pipeline.pipeline_run WHERE id = %s"
    assert seed.one(read, sampled) == ("succeeded", 3)
    # null is the whole input (7 rows), not a default sample.
    assert seed.one(read, whole) == ("succeeded", 7)


@pytest.mark.req("AC-06-01-04")
async def test_a_step_that_moves_a_money_total_is_caught(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    run = request(bank, pipeline(bank, [SELECT, DROP_INTERNAL, DOUBLE]), pipelines.RUN)
    await drain()
    status, totals = seed.one(
        "SELECT status, totals_check FROM pipeline.pipeline_run WHERE id = %s", run
    )
    assert status == "succeeded" and totals["matched"] is False
    moved = [c for c in totals["columns"] if not c["matched"]]
    assert moved == [
        {
            "column": "balance",
            "matched": False,
            "step": 3,
            "before": "3500.00",
            "after": "7000.00",
            "total_in": "8500.00",
            "total_dropped": "5000.00",
            "total_out": "7000.00",
        }
    ]


@pytest.mark.req("AC-06-02-01")
async def test_saving_writes_the_table_registers_it_and_links_its_inputs(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    pid = pipeline(bank, [SELECT, DROP_INTERNAL])
    request(bank, pid, pipelines.MATERIALIZE, table_name="khoan_vay_sach", scope="data_space")
    await drain()
    status, target = seed.one(
        "SELECT status, target_dataset_id FROM pipeline.pipeline WHERE id = %s", pid
    )
    assert status == "active" and target is not None
    table, shown = seed.one(
        "SELECT table_name, display_name FROM catalog.dataset"
        " WHERE id = %s AND schema_name = 'workspace'",
        target,
    )
    # The physical name is the server's, unique to the dataset; the chosen one is displayed.
    assert shown == "khoan_vay_sach" and table.startswith("p_khoan_vay_sach_")
    assert seed.one(f"SELECT count(*) FROM workspace.{table}") == 6
    assert seed.one(f"SELECT sum(balance) FROM workspace.{table}") == 3500
    assert (
        seed.one(
            "SELECT via FROM pipeline.lineage_edge WHERE from_id = %s AND to_id = %s",
            bank.loans,
            target,
        )
        == "pipeline"
    )


@pytest.mark.req("DF-16")
async def test_materialize_writes_column_edges(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    loan = {
        name: seed.row(
            "catalog.column_meta",
            org_id=bank.org,
            dataset_id=bank.loans,
            dataset_version=1,
            name=name,
            ordinal=i,
            data_type="numeric" if name == "balance" else "text",
            normalized_type="decimal" if name == "balance" else "string",
        )
        for i, name in enumerate(["branch_code", "group_code", "balance", "product_code"], 1)
    }

    def open_edges(pid: uuid.UUID) -> set[tuple[uuid.UUID, str]]:
        return set(
            seed.all(
                "SELECT e.from_id, c.name FROM pipeline.lineage_edge e"
                " JOIN catalog.column_meta c ON c.id = e.to_id"
                " WHERE e.from_kind = 'column' AND e.to_kind = 'column'"
                " AND e.via = 'pipeline' AND e.via_ref = %s AND e.valid_to IS NULL",
                pid,
            )
        )

    pid = pipeline(bank, [SELECT, DROP_INTERNAL])
    request(bank, pid, pipelines.MATERIALIZE, table_name="khoan_vay_cot")
    await drain()
    target = seed.one("SELECT target_dataset_id FROM pipeline.pipeline WHERE id = %s", pid)
    assert target is not None
    # Each column of the table, recorded in the catalogue, points at the source column it came
    # from through both steps' CTEs (the filter's SELECT * included).
    assert open_edges(pid) == {(loan[n], n) for n in loan}
    assert seed.one("SELECT count(*) FROM catalog.column_meta WHERE dataset_id = %s", target) == 4
    # The table-level edge stays.
    assert (
        seed.one(
            "SELECT via FROM pipeline.lineage_edge WHERE from_id = %s AND to_id = %s",
            bank.loans,
            target,
        )
        == "pipeline"
    )

    # Saved again keeping two columns: the edges of the other two are closed.
    keep = {
        "kind": "compute",
        "description": "Hai cột",
        "code": "SELECT branch_code, balance FROM t",
    }
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE pipeline.pipeline SET steps = %s WHERE id = %s",
            (json.dumps([SELECT, keep]), str(pid)),
        )
    request(
        bank,
        pid,
        pipelines.MATERIALIZE,
        table_name="khoan_vay_cot",
        overwrite_dataset_id=str(target),
    )
    await drain()
    assert open_edges(pid) == {(loan["branch_code"], "branch_code"), (loan["balance"], "balance")}


async def test_saving_again_writes_the_next_version_and_keeps_the_one_before(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # DF-03: saving over the target dropped the table an answer had read; now it is v2 behind
    # the same view, and v1 stays as it was.
    bank = build(seed, warehouse, monkeypatch)
    pid = pipeline(bank, [SELECT, DROP_INTERNAL])
    request(bank, pid, pipelines.MATERIALIZE, table_name="khoan_vay")
    await drain()
    target = seed.one("SELECT target_dataset_id FROM pipeline.pipeline WHERE id = %s", pid)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE pipeline.pipeline SET steps = %s WHERE id = %s",
            (json.dumps([SELECT]), str(pid)),
        )
    request(
        bank, pid, pipelines.MATERIALIZE, table_name="khoan_vay", overwrite_dataset_id=str(target)
    )
    await drain()
    table, version = seed.one(
        "SELECT table_name, current_version FROM catalog.dataset WHERE id = %s", target
    )
    v1, v2 = versioning.physical_name(table, 1), versioning.physical_name(table, 2)
    assert version == 2
    assert seed.one(f"SELECT count(*) FROM workspace.{table}") == 7
    assert seed.one(f"SELECT count(*) FROM workspace.{v1}") == 6
    assert seed.all(
        "SELECT version, change_kind, physical_table, valid_to IS NOT NULL"
        " FROM catalog.dataset_version WHERE dataset_id = %s ORDER BY version",
        target,
    ) == [(1, "initial", v1, True), (2, "reload", v2, False)]


async def test_two_spaces_saving_the_same_name_never_share_a_table(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # One after the other: each build points the secret reader at its own organisation.
    for steps in ([SELECT, DROP_INTERNAL], [SELECT]):
        bank = build(seed, warehouse, monkeypatch)
        request(bank, pipeline(bank, steps), pipelines.MATERIALIZE, table_name="chung")
        await drain()
    tables = [
        r[0]
        for r in seed.all(
            "SELECT table_name FROM catalog.dataset WHERE display_name = 'chung' ORDER BY created_at"
        )
    ]
    assert len(tables) == 2 and tables[0] != tables[1]
    assert [seed.one(f"SELECT count(*) FROM workspace.{t}") for t in tables] == [6, 7]


async def test_a_filter_that_changes_columns_is_held_to_the_totals(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    sneaky = {**DOUBLE, "kind": "filter", "drop_condition": "không bỏ gì"}
    run = request(bank, pipeline(bank, [SELECT, sneaky]), pipelines.RUN)
    await drain()
    totals = seed.one("SELECT totals_check FROM pipeline.pipeline_run WHERE id = %s", run)
    assert totals["matched"] is False


async def test_python_steps_run_only_in_a_test_run_after_the_sql_that_reads_the_data(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AGENT_PYTHON_SANDBOX", "local")
    bank = build(seed, warehouse, monkeypatch)
    big = {"kind": "compute", "language": "python", "code": "result = t[t.balance > 1000]"}
    saved = request(bank, pipeline(bank, [SELECT, big]), pipelines.RUN)
    first = request(bank, pipeline(bank, [big]), pipelines.RUN, mode="preview")
    tried = request(
        bank, pipeline(bank, [SELECT, DROP_INTERNAL, big]), pipelines.RUN, mode="preview"
    )
    await drain()

    def outcome(run: uuid.UUID) -> tuple[Any, ...]:
        return seed.one(  # type: ignore[return-value]
            "SELECT status, error, rows_out FROM pipeline.pipeline_run WHERE id = %s", run
        )

    status, error, _ = outcome(saved)
    assert status == "failed" and "chỉ chạy trong chạy thử" in error
    status, error, _ = outcome(first)
    assert status == "failed" and "Bước đầu tiên phải là SQL" in error
    status, error, rows = outcome(tried)
    assert (status, error) == ("succeeded", None)
    assert rows == seed.one(
        "SELECT count(*) FROM bank.loan WHERE product_code <> 'NOI_BO' AND balance > 1000"
    )
    # With no sandbox turned on, no Python step runs in the worker.
    monkeypatch.setenv("AGENT_PYTHON_SANDBOX", "off")
    off = request(bank, pipeline(bank, [SELECT, big]), pipelines.RUN, mode="preview")
    await drain()
    status, error, _ = outcome(off)
    assert status == "failed" and "AGENT_PYTHON_SANDBOX" in error


@pytest.mark.req("AC-06-01-05")
async def test_a_python_step_past_the_sandbox_limits_stops_and_says_what_to_do_instead(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AGENT_PYTHON_SANDBOX", "local")
    bank = build(seed, warehouse, monkeypatch)
    # 2 GiB in one array: past the 1 GiB a test run's step gets.
    hog = {
        "kind": "compute",
        "language": "python",
        "code": "import numpy\nresult = numpy.ones(2 * 1024**3 // 8).sum()",
    }
    run = request(bank, pipeline(bank, [SELECT, hog]), pipelines.RUN, mode="preview")
    await drain()
    status, error = seed.one("SELECT status, error FROM pipeline.pipeline_run WHERE id = %s", run)
    assert status == "failed"
    assert error.startswith("Bước 2 (Python) dừng vì vượt giới hạn sandbox"), error
    assert "viết bước này bằng SQL" in error and "mẫu nhỏ hơn" in error


@pytest.mark.req("AC-06-03-03")
async def test_a_scheduled_run_failing_past_its_retries_tells_the_owner_and_keeps_the_table(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import datetime

    from services.worker_agent.agentic import signals
    from services.worker_agent.schedules import targets

    bank = build(seed, warehouse, monkeypatch)
    pid = pipeline(bank, [SELECT, DROP_INTERNAL])
    request(bank, pid, pipelines.MATERIALIZE, table_name="khoan_vay_sach", scope="data_space")
    await drain()
    target = seed.one("SELECT target_dataset_id FROM pipeline.pipeline WHERE id = %s", pid)
    table = seed.one("SELECT table_name FROM catalog.dataset WHERE id = %s", target)
    # The source changes under it: its step now reads a column that is gone.
    broken = {**SELECT, "code": "SELECT branch_code, da_bo_cot AS balance FROM loan"}
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE pipeline.pipeline SET steps = %s, cron = '* * * * *',"
            " on_failure = 'retry_then_notify' WHERE id = %s",
            (json.dumps([broken]), str(pid)),
        )
    fired = await targets.fire("pipeline", bank.org, pid, datetime.datetime.now(datetime.UTC))
    assert fired.endswith(" running")
    await drain()
    # Each failure waits for its retry (5, 15, 60 minutes): made due here, one at a time.
    for _ in pipelines.RETRY_MINUTES:
        waiting = seed.one(
            "SELECT count(*) FROM pipeline.outbox WHERE aggregate_type = 'pipeline_run'"
            " AND published_at IS NULL AND next_attempt_at > now()"
            " AND payload->>'pipeline_id' = %s",
            str(pid),
        )
        assert waiting == 1
        with seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE pipeline.outbox SET next_attempt_at = now() - interval '1 second'"
                " WHERE published_at IS NULL AND payload->>'pipeline_id' = %s",
                (str(pid),),
            )
        await drain()
    assert seed.all(
        "SELECT status, count(*) FROM pipeline.pipeline_run WHERE pipeline_id = %s"
        " AND mode = 'scheduled' GROUP BY status",
        pid,
    ) == [("failed", 1 + len(pipelines.RETRY_MINUTES))]
    # Retries spent: the owner is told, once, with what the table holds.
    [(title, body, priority)] = seed.all(
        "SELECT title, body, priority FROM notify.notification WHERE user_id = %s",
        bank.user,
    )
    assert "lỗi sau 3 lần thử lại" in title and priority == "high"
    assert "khoan_vay_sach giữ dữ liệu lần chạy thành công cuối" in body
    # The table keeps the last successful run's data, and an answer reading it says it is old.
    assert seed.one(f"SELECT count(*) FROM workspace.{table}") == 6
    [caveat] = await signals.stale_pipeline_tables(bank.org, [target], {target: "khoan_vay_sach"})
    assert caveat.startswith("Dữ liệu cũ: bảng khoan_vay_sach")


@pytest.mark.req("AC-06-01-02")
async def test_a_full_run_accounts_for_the_balance_its_filters_drop(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    run = request(bank, pipeline(bank, [SELECT, DROP_INTERNAL]), pipelines.RUN)
    await drain()
    totals = seed.one("SELECT totals_check FROM pipeline.pipeline_run WHERE id = %s", run)
    [balance] = [c for c in totals["columns"] if c["column"] == "balance"]
    before = seed.one("SELECT sum(balance) FROM bank.loan")
    internal = seed.one("SELECT sum(balance) FROM bank.loan WHERE product_code = 'NOI_BO'")
    # Total out = total in - what the filter dropped on purpose, and the run says so.
    assert decimal.Decimal(balance["total_in"]) == before
    assert decimal.Decimal(balance["total_dropped"]) == internal
    assert decimal.Decimal(balance["total_out"]) == before - internal
    assert balance["matched"] is True and totals["matched"] is True
    # A step that is not a filter and moves the balance breaks the account.
    wrong = request(bank, pipeline(bank, [SELECT, DROP_INTERNAL, DOUBLE]), pipelines.RUN)
    await drain()
    broken = seed.one("SELECT totals_check FROM pipeline.pipeline_run WHERE id = %s", wrong)
    assert broken["matched"] is False

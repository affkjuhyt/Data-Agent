"""Quality rules checked on the data (UC-06-07) and the clock of the data side (UC-04-05/06,
UC-06-03): what is scheduled (schedules.targets.wanted) and what one firing does
(schedules.targets.fire, which a Temporal Schedule runs): a due load or pipeline fires once per
minute, a running pipeline is not overlapped, a pipeline does not run on its calendar's day off."""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import quality
from services.worker_agent.main import run_once
from services.worker_agent.schedules import targets

from .conftest import Seed
from .test_answers import Bank, build, warehouse  # noqa: F401  (fixture)

pytestmark = [pytest.mark.integration]


async def drain() -> None:
    source = OutboxTableSource(schema="ingest", event_types=frozenset(quality.HANDLERS))
    while await run_once(source, quality.HANDLERS, batch=20):
        pass


def rule(
    bank: Bank, kind: str, column: str | None, params: dict[str, Any], severity: str
) -> uuid.UUID:
    rid = bank.seed.row(
        "ingest.quality_rule",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        column_name=column,
        kind=kind,
        params=json.dumps(params),
        severity=severity,
        created_by=bank.user,
    )
    bank.seed.row(
        "ingest.outbox",
        org_id=bank.org,
        aggregate_type="quality_rule",
        aggregate_id=rid,
        event_type="quality_rule.created",
        payload=json.dumps({"quality_rule_id": str(rid)}),
    )
    return rid


@pytest.mark.req("AC-06-07-01")
async def test_rules_count_their_violations_on_the_data(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    ids = {
        "not_null": rule(bank, "not_null", "product_code", {}, "medium"),
        "range": rule(bank, "range", "balance", {"max": 4000}, "high"),
        "unique": rule(bank, "unique", "branch_code", {}, "low"),
        "in_list": rule(bank, "in_list", "group_code", {"values": [1, 3, 4]}, "medium"),
        "custom": rule(
            bank, "custom_sql", None, {"sql": "SELECT * FROM loan WHERE balance < 0"}, "medium"
        ),
    }
    await drain()
    got = {
        name: seed.one("SELECT violations FROM ingest.quality_result WHERE rule_id = %s", rid)
        for name, rid in ids.items()
    }
    # 7 loans: one 5000 over the max, branches HN1 x3, HN2, SG1 x3 (4 repeats), one group 5.
    assert got == {"not_null": 0, "range": 1, "unique": 4, "in_list": 1, "custom": 0}
    # A failing high-severity rule blocks the table (BR-116).
    assert (
        seed.one("SELECT quality_state FROM catalog.dataset WHERE id = %s", bank.loans) == "blocked"
    )


async def test_a_rule_that_cannot_run_fails_closed(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    # Reads a table outside the Data Space: the executor refuses, the check does not pass.
    rid = rule(bank, "custom_sql", None, {"sql": "SELECT * FROM pg_catalog.pg_roles"}, "high")
    await drain()
    passed, ref = seed.one(
        "SELECT passed, sample_ref FROM ingest.quality_result WHERE rule_id = %s", rid
    )
    # A fixed category is stored, never the refusal's text (it can name what is out of reach).
    assert passed is False and ref == "error: query did not run"
    assert (
        seed.one("SELECT quality_state FROM catalog.dataset WHERE id = %s", bank.loans) == "blocked"
    )


async def test_a_rule_runs_with_its_authors_rights(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    rid = rule(bank, "not_null", "product_code", {}, "low")
    await drain()
    run_by = seed.one(
        "SELECT q.principal_id FROM query.query_run q JOIN ingest.quality_result r"
        " ON r.sample_ref = q.id::text WHERE r.rule_id = %s",
        rid,
    )
    assert str(run_by) == str(bank.user)


def job(bank: Bank, cron: str) -> uuid.UUID:
    source = bank.seed.one("SELECT source_id FROM catalog.dataset WHERE id = %s", bank.loans)
    jid = bank.seed.row(
        "ingest.ingestion_job",
        org_id=bank.org,
        data_space_id=bank.space,
        source_id=source,
        name="Nạp khoản vay",
        mode="full",
        source_object="loan",
        schedule_cron=cron,
        created_by=bank.user,
    )
    # The api emitted this when the job was created: the scheduler finds the org from it.
    bank.seed.row(
        "ingest.outbox",
        org_id=bank.org,
        aggregate_type="ingestion_job",
        aggregate_id=jid,
        event_type="ingestion_job.created",
        payload=json.dumps({"job_id": str(jid)}),
        published_at="2026-10-01T00:00:00Z",
    )
    return jid


@pytest.mark.req("AC-04-05-01")
async def test_a_due_job_is_loaded_once_per_minute(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    due, later = job(bank, "* * * * *"), job(bank, "0 3 * * *")
    wanted = {t.schedule_id: t for t in await targets.wanted(bank.org)}
    assert wanted[f"job:{bank.org}:{due}"].cron == "* * * * *"
    assert wanted[f"job:{bank.org}:{later}"].zone == "UTC"
    # A minute already past: the run's started_at is the database clock, and a firing dedupes on
    # started_at >= the served minute, so a minute later today never matches.
    yesterday = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=1)
    at = yesterday.replace(hour=12, minute=1)
    assert (await targets.fire("job", bank.org, due, at)).startswith("job_run ")
    # A retried activity, or a second replica: the minute is already served.
    assert await targets.fire("job", bank.org, due, at) == "already served"
    # A Schedule not yet synced to a changed cron fires into nothing.
    assert await targets.fire("job", bank.org, later, at) == "not due"
    assert seed.one("SELECT count(*) FROM ingest.job_run WHERE job_id = %s", due) == 1
    assert seed.one("SELECT count(*) FROM ingest.job_run WHERE job_id = %s", later) == 0
    payload = seed.one(
        "SELECT payload FROM ingest.outbox WHERE event_type = 'job_run.backfill_requested'"
        " AND payload->>'job_id' = %s",
        str(due),
    )
    assert payload["scheduled"] is True and payload["principal_id"] == str(bank.user)


@pytest.mark.req("AC-06-03-01")
async def test_a_due_pipeline_runs_and_a_running_one_is_not_overlapped(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    pid = uuid.uuid4()
    with seed.conn.cursor() as cur:
        cur.execute(
            "INSERT INTO pipeline.pipeline (id, org_id, data_space_id, name, owner_id,"
            " input_dataset_ids, steps, status, cron) VALUES (%s,%s,%s,'p',%s,%s::uuid[],'[]',"
            " 'active','* * * * *')",
            (str(pid), str(bank.org), str(bank.space), str(bank.user), [str(bank.loans)]),
        )
    seed.row(
        "pipeline.outbox",
        org_id=bank.org,
        aggregate_type="pipeline",
        aggregate_id=pid,
        event_type="pipeline.created",
        payload=json.dumps({}),
        published_at="2026-10-01T00:00:00Z",
    )
    now = datetime.datetime.now(datetime.UTC)
    await targets.fire("pipeline", bank.org, pid, now)
    assert (
        seed.one(
            "SELECT count(*) FROM pipeline.pipeline_run WHERE pipeline_id = %s AND status = 'running'",
            pid,
        )
        == 1
    )
    # Next minute, the first run still going: the scheduled one is skipped, not stacked.
    await targets.fire("pipeline", bank.org, pid, now + datetime.timedelta(minutes=1))
    assert (
        seed.one(
            "SELECT count(*) FROM pipeline.pipeline_run WHERE pipeline_id = %s"
            " AND status = 'skipped_overlap'",
            pid,
        )
        == 1
    )


@pytest.mark.req("AC-06-03-01")
async def test_a_pipeline_on_a_work_calendar_reads_its_zone_and_skips_its_days_off(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    # Saturday and Sunday off, in Hà Nội time: what the schedule preview shows for this pipeline.
    calendar = seed.row(
        "org.work_calendar",
        org_id=bank.org,
        code="VN",
        name="Lịch VN",
        time_zone="Asia/Ho_Chi_Minh",
        weekend_days=[6, 7],
    )
    pid = uuid.uuid4()
    with seed.conn.cursor() as cur:
        cur.execute(
            "INSERT INTO pipeline.pipeline (id, org_id, data_space_id, name, owner_id,"
            " input_dataset_ids, steps, status, cron, work_calendar_id) VALUES"
            " (%s,%s,%s,'p',%s,%s::uuid[],'[]','active','0 7 * * *',%s)",
            (
                str(pid),
                str(bank.org),
                str(bank.space),
                str(bank.user),
                [str(bank.loans)],
                str(calendar),
            ),
        )
    wanted = {t.schedule_id: t for t in await targets.wanted(bank.org)}
    assert wanted[f"pipeline:{bank.org}:{pid}"].zone == "Asia/Ho_Chi_Minh"
    # 07:00 in Hà Nội is 00:00 UTC. Saturday 24/10/2026 is a day off; Monday 26/10 is not.
    saturday = datetime.datetime(2026, 10, 24, 0, 0, tzinfo=datetime.UTC)
    assert await targets.fire("pipeline", bank.org, pid, saturday) == "not a working day"
    monday = datetime.datetime(2026, 10, 26, 0, 0, tzinfo=datetime.UTC)
    assert (await targets.fire("pipeline", bank.org, pid, monday)).endswith(" running")
    # 07:00 UTC is 14:00 in Hà Nội: not when this pipeline runs.
    assert (
        await targets.fire("pipeline", bank.org, pid, monday + datetime.timedelta(hours=7))
        == "not due"
    )
    assert seed.one("SELECT count(*) FROM pipeline.pipeline_run WHERE pipeline_id = %s", pid) == 1


async def test_a_rule_touched_by_someone_else_runs_under_both(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    admin = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-adm", username="adm", display_name="Adm"
    )
    rid = rule(bank, "not_null", "product_code", {}, "low")
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE ingest.quality_rule SET updated_by = %s WHERE id = %s", (str(admin), str(rid))
        )
    await drain()
    principals = {
        str(r[0])
        for r in seed.all("SELECT principal_id FROM query.query_run WHERE caller_id = %s", rid)
    }
    assert principals == {str(bank.user), str(admin)}


@pytest.mark.req("AC-06-07-03")
async def test_a_failing_high_rule_asks_the_steward_once(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services.worker_agent import hitl

    bank = build(seed, warehouse, monkeypatch)
    rid = rule(bank, "range", "balance", {"max": 4000}, "high")
    await drain()
    # Checked again (an edit, the daily pass): still failing, not asked a second time.
    await quality.evaluate(bank.org, rid, run_kind="scheduled", run_ref=None)
    source = OutboxTableSource(schema="ingest", event_types=frozenset({hitl.EVENT_TYPE}))
    while await run_once(source, {hitl.EVENT_TYPE: hitl.open_request}, batch=20):
        pass
    asked = seed.one("SELECT count(*) FROM inbox.hitl_request WHERE source_ref = %s", rid)
    kind, service, assignee, title = seed.one(
        "SELECT kind, source_service, assignee_id, title FROM inbox.hitl_request"
        " WHERE source_ref = %s",
        rid,
    )
    steward = seed.one("SELECT steward_id FROM org.data_space WHERE id = %s", bank.space)
    assert asked == 1
    assert (kind, service, assignee) == ("data_review", "ingest", steward)
    assert "vi phạm 1 dòng" in title
    assert seed.one(
        "SELECT subject_kind, subject_id FROM inbox.hitl_request WHERE source_ref = %s", rid
    ) == ("dataset", bank.loans)


async def test_an_edited_rule_is_checked_again_while_active(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    rid = rule(bank, "range", "balance", {"max": 4000}, "medium")
    await drain()

    def edited(status: str) -> None:
        with seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE ingest.quality_rule SET params = %s, status = %s WHERE id = %s",
                (json.dumps({"max": 6000}), status, str(rid)),
            )
        seed.row(
            "ingest.outbox",
            org_id=bank.org,
            aggregate_type="quality_rule",
            aggregate_id=rid,
            event_type=quality.UPDATED,
            payload=json.dumps({"quality_rule_id": str(rid)}),
        )

    edited("active")
    await drain()
    results = seed.one(
        "SELECT array_agg(passed ORDER BY checked_at) FROM ingest.quality_result WHERE rule_id = %s",
        rid,
    )
    assert results == [False, True]
    edited("disabled")
    await drain()
    assert seed.one("SELECT count(*) FROM ingest.quality_result WHERE rule_id = %s", rid) == 2


@pytest.mark.req("DF-07")
async def test_new_expectations_mostly_and_row_condition_on_the_data(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    ids = {
        "compound": rule(
            bank, "compound_unique", None, {"columns": ["branch_code", "group_code"]}, "medium"
        ),
        "regex": rule(bank, "match_regex", "branch_code", {"regex": "^HN"}, "medium"),
        # One group 5 among 7 loans: 14 % break it, within 1 - 0.8.
        "mostly": rule(
            bank, "in_list", "group_code", {"values": [1, 3, 4], "mostly": 0.8}, "medium"
        ),
        # The group-5 loan is not looked at.
        "scoped": rule(
            bank,
            "in_list",
            "group_code",
            {"values": [1, 3, 4], "row_condition": "group_code <> 5"},
            "medium",
        ),
    }
    await drain()
    got = {
        name: seed.one(
            "SELECT passed, violations, result FROM ingest.quality_result WHERE rule_id = %s", rid
        )
        for name, rid in ids.items()
    }
    repeated = seed.one(
        "SELECT coalesce(sum(c - 1), 0) FROM (SELECT count(*) AS c FROM bank.loan"
        " GROUP BY branch_code, group_code HAVING count(*) > 1) d"
    )
    outside_hn = seed.one("SELECT count(*) FROM bank.loan WHERE branch_code !~ '^HN'")
    assert got["compound"][1] == repeated and got["compound"][0] is (repeated == 0)
    assert got["regex"][:2] == (outside_hn == 0, outside_hn)
    assert got["mostly"][:2] == (True, 1)
    assert got["mostly"][2] == {
        "expectation": "expect_column_values_to_be_in_set",
        "success": True,
        "element_count": 7,
        "unexpected_count": 1,
        "unexpected_percent": pytest.approx(100 / 7),
        "mostly": 0.8,
    }
    assert got["scoped"][:2] == (True, 0)
    assert got["regex"][2]["expectation"] == "expect_column_values_to_match_regex"


@pytest.mark.req("AC-06-03-04")
async def test_a_pipeline_does_not_run_for_a_period_its_upstream_failed(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    a, b = uuid.uuid4(), uuid.uuid4()
    with seed.conn.cursor() as cur:
        for pid, name, deps in ((a, "A dư nợ", []), (b, "B báo cáo", [str(a)])):
            cur.execute(
                "INSERT INTO pipeline.pipeline (id, org_id, data_space_id, name, owner_id,"
                " input_dataset_ids, steps, status, cron, depends_on_pipeline_ids) VALUES"
                " (%s,%s,%s,%s,%s,%s::uuid[],'[]','active','* * * * *',%s::uuid[])",
                (
                    str(pid),
                    str(bank.org),
                    str(bank.space),
                    name,
                    str(bank.user),
                    [str(bank.loans)],
                    deps,
                ),
            )
    now = datetime.datetime.now(datetime.UTC).replace(second=0, microsecond=0)
    # A's run of this period failed.
    seed.row(
        "pipeline.pipeline_run",
        org_id=bank.org,
        pipeline_id=a,
        mode="scheduled",
        status="failed",
        started_at=now,
        finished_at=now,
    )
    fired = await targets.fire("pipeline", bank.org, b, now)
    assert fired.endswith(" skipped_upstream")
    status, error = seed.one(  # type: ignore[misc]
        "SELECT status, error FROM pipeline.pipeline_run WHERE pipeline_id = %s", b
    )
    assert status == "skipped_upstream" and "“A dư nợ”" in error
    assert (
        seed.one("SELECT count(*) FROM pipeline.outbox WHERE payload->>'pipeline_id' = %s", str(b))
        == 0
    )
    # A succeeds for the period: B's next firing runs.
    later = now + datetime.timedelta(minutes=1)
    seed.row(
        "pipeline.pipeline_run",
        org_id=bank.org,
        pipeline_id=a,
        mode="scheduled",
        status="succeeded",
        started_at=later,
        finished_at=later,
    )
    assert (await targets.fire("pipeline", bank.org, b, later)).endswith(" running")

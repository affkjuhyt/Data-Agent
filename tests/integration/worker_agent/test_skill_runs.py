"""worker-agent runs the decomposition skill (UC-03-01) on the bank of test_answers.py: semantic
queries through the Query engine, each a step with its query_run, and a result whose
contributions add up to the change."""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import skill_runs
from services.worker_agent.main import run_once

from . import test_answers
from .conftest import Seed
from .test_answers import Bank, build

pytestmark = [pytest.mark.integration]

# The bank's source schema, a module fixture of test_answers.py.
warehouse = test_answers.warehouse


def run_decomposition(
    bank: Bank,
    params: dict[str, Any],
    *,
    steps: list[dict[str, Any]] | None = None,
    category: str = "decomposition",
    sandbox: dict[str, Any] | None = None,
) -> uuid.UUID:
    seed = bank.seed
    skill = seed.row(
        "skill.skill",
        org_id=bank.org,
        data_space_id=bank.space,
        code=f"phan_ra_{uuid.uuid4().hex[:6]}",
        name="Phân rã biến động",
        category=category,
        scope="data_space",
        owner_id=bank.user,
        current_version=1,
    )
    # The api only runs a published version; this worker runs what it is given, so the version
    # skips the eval and approval a published one needs.
    version = seed.row(
        "skill.skill_version",
        org_id=bank.org,
        skill_id=skill,
        version=1,
        params_schema=json.dumps({"type": "object", "properties": {}}),
        steps=json.dumps(steps or [{"kind": "decompose"}]),
        sandbox_limits=json.dumps(sandbox or {}),
        status="testing",
    )
    run = seed.row(
        "skill.skill_run",
        org_id=bank.org,
        skill_version_id=version,
        data_space_id=bank.space,
        caller_kind="user",
        principal_id=bank.user,
        params=json.dumps(params),
    )
    seed.row(
        "skill.outbox",
        org_id=bank.org,
        aggregate_type="skill_run",
        aggregate_id=run,
        event_type="skill_run.requested",
        payload=json.dumps({"skill_run_id": str(run)}),
    )
    return run


async def drain() -> None:
    source = OutboxTableSource(schema="skill", event_types=frozenset(skill_runs.HANDLERS))
    while await run_once(source, skill_runs.HANDLERS, batch=50):
        pass


def outcome(seed: Seed, run: uuid.UUID) -> tuple[Any, ...]:
    return seed.one(  # type: ignore[return-value]
        "SELECT status, result, error FROM skill.skill_run WHERE id = %s", run
    )


@pytest.mark.req("AC-03-01-06")
async def test_ac_03_01_01_npl_by_region_decomposes_into_rate_and_mix(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    run = run_decomposition(bank, {"metric": "NPL_RATIO", "dimension": "vung", "period": "2026-09"})
    await drain()
    await drain()  # a redelivery finds the run finished and changes nothing
    status, result, error = outcome(seed, run)
    assert (status, error) == ("succeeded", None)
    # August: north 0/500. September: north 200/2000, south 100/1000 → 0% to 10%.
    assert result["summary"].startswith(
        "Tỷ lệ nợ xấu tăng từ 0,00% (08/2026) lên 10,00% (09/2026), +10,00 điểm %. "
        "Đóng góp lớn nhất theo vùng: Miền Bắc +6,67 điểm % (67% mức thay đổi). "
        "Trong đó +6,67 điểm % do tỷ lệ trong từng vùng thay đổi, +3,33 điểm % do cơ cấu"
    ), result["summary"]
    assert result["reconciled"] is True and "không phải nguyên nhân" in result["method"]
    assert [c["label"] for c in result["decomposition"]["contributions"]] == [
        "Miền Bắc",
        "Miền Nam",
    ]
    # Four queries (two measures by two months) then the decomposition, each a step; every query
    # went through the Query engine as this run's (AC-03-01-06).
    steps = seed.one(
        "SELECT json_agg(json_build_array(s.status, q.caller_kind, q.status) ORDER BY s.seq) "
        "FROM skill.skill_run_step s LEFT JOIN query.query_run q ON q.id = s.query_run_id "
        "WHERE s.skill_run_id = %s",
        run,
    )
    assert steps == [["ok", "skill_run", "succeeded"]] * 4 + [["ok", None, None]]
    assert (
        seed.one(
            "SELECT count(*) FROM query.query_run WHERE caller_id = %s AND caller_kind = 'skill_run'",
            run,
        )
        == 4
    )


async def test_an_additive_metric_decomposes_by_its_own_change(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    run = run_decomposition(
        bank,
        {"metric": "DU_NO", "dimension": "vung", "period": "2026-09", "base_period": "2026-08"},
    )
    await drain()
    status, result, _ = outcome(seed, run)
    assert status == "succeeded"
    assert {c["member"]: float(c["value"]) for c in result["figures"]["contributions"]} == {
        "Miền Bắc": 1500.0,
        "Miền Nam": 1000.0,
    }
    assert result["shape"] == "additive" and "Trong đó" not in result["summary"]


async def test_with_no_cut_named_the_most_concentrated_change_is_decomposed(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Product has one member (TD): it is the total, and explains nothing. Region splits the
    # change 1500 / 1000, so region is decomposed and both cuts are ranked in the result.
    bank = build(seed, warehouse, monkeypatch)
    run = run_decomposition(
        bank,
        {
            "metric": "DU_NO",
            "dimension": "san_pham,vung",
            "period": "2026-09",
            "base_period": "2026-08",
            "rank": True,
        },
    )
    await drain()
    status, result, _ = outcome(seed, run)
    assert status == "succeeded", result
    assert result["dimension"] == "vung"
    assert [d["dimension"] for d in result["drivers"]] == ["vung", "san_pham"]
    assert result["drivers"][0]["top_member"] == "Miền Bắc"
    assert result["drivers"][1]["concentration"] == 0.0
    assert "tập trung nhất theo vùng: Miền Bắc chiếm 60%" in result["summary"]


@pytest.mark.req("AC-03-01-02")
async def test_a_long_run_tells_its_owner_when_it_ends_and_a_short_one_does_not(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    params = {"metric": "DU_NO", "dimension": "vung", "period": "2026-09"}
    quick = run_decomposition(bank, params)
    await drain()
    count = "SELECT count(*) FROM notify.notification WHERE source_ref = %s"
    assert seed.one(count, quick) == 0
    # Every run counts as long: it is background work, and the owner hears when it is done.
    monkeypatch.setattr(skill_runs, "NOTIFY_AFTER", datetime.timedelta(0))
    slow = run_decomposition(bank, params)
    await drain()
    assert seed.one(
        "SELECT user_id::text, kind, title, body FROM notify.notification WHERE source_ref = %s",
        slow,
    ) == (str(bank.user), "task_done", "Phân rã biến động: đã chạy xong", None)


@pytest.mark.req("AC-03-01-04")
async def test_a_dimension_without_data_is_skipped_and_said(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    entity = seed.one(
        "SELECT id FROM context.semantic_entity WHERE data_space_id = %s AND code = 'khoan_vay'",
        bank.space,
    )
    # A channel the source never fills: every row's member is empty.
    channel = seed.row(
        "context.semantic_dimension",
        org_id=bank.org,
        data_space_id=bank.space,
        entity_id=entity,
        code="kenh",
        name="kênh",
        expression="NULL::text",
    )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.metric_version SET allowed_dimensions = allowed_dimensions || %s::uuid "
            "WHERE metric_id = %s",
            (str(channel), str(bank.npl)),
        )
    run = run_decomposition(
        bank, {"metric": "NPL_RATIO", "dimension": "kenh,vung", "period": "2026-09"}
    )
    await drain()
    status, result, error = outcome(seed, run)
    assert (status, error) == ("succeeded", None)
    assert result["dimension"] == "vung" and result["skipped"] == ["chiều kênh"]
    assert result["summary"].endswith("Bỏ qua vì không có dữ liệu: chiều kênh.")


@pytest.mark.parametrize(
    ("params", "steps", "says"),
    [
        (
            {"metric": "NPL_RATIO", "dimension": "ngay", "period": "2026-09"},
            None,
            "không được phép",
        ),
        ({"metric": "NPL_RATIO", "dimension": "vung", "period": "9/2026"}, None, "YYYY-MM"),
        ({"metric": "KHONG_CO", "dimension": "vung", "period": "2026-09"}, None, "không có chỉ số"),
        (
            {"metric": "NPL_RATIO", "dimension": "a,b,c,d,e,f", "period": "2026-09", "rank": True},
            None,
            "tối đa 5 chiều",
        ),
        (
            {"metric": "NPL_RATIO", "dimension": "vung", "period": "2026-09"},
            [{"kind": "python"}],
            "chưa chạy được",
        ),
    ],
)
async def test_what_it_cannot_run_fails_saying_why(
    seed: Seed,
    warehouse: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    params: dict[str, Any],
    steps: list[dict[str, Any]] | None,
    says: str,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    run = run_decomposition(bank, params, steps=steps)
    await drain()
    status, result, error = outcome(seed, run)
    assert (status, result) == ("failed", None)
    assert says in error, error


# Five regions with September balances near the bank's own two (Miền Bắc 2 000, Miền Nam 1 000)
# and one far above them all (AL-14).
REGIONS = [("R1", 1200), ("R2", 1500), ("R3", 1300), ("R4", 1800), ("R5", 1600), ("R6", 50000)]


@pytest.mark.req("AL-14")
async def test_the_anomaly_skill_names_the_member_far_from_the_others(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    # The bank schema is the module's: the rows added here are taken out again.
    with seed.conn.cursor() as cur:
        for code, balance in REGIONS:
            cur.execute("INSERT INTO bank.branch VALUES (%s, %s)", (code, f"Vùng {code}"))
            cur.execute(
                "INSERT INTO bank.loan VALUES (%s, 1, %s, 'TD', '2026-09-30')", (code, balance)
            )
    try:
        run = run_decomposition(
            bank,
            {"metric": "DU_NO", "dimension": "vung", "period": "2026-09"},
            steps=[{"kind": "anomaly"}],
            category="quality",
        )
        await drain()
    finally:
        with seed.conn.cursor() as cur:
            cur.execute("DELETE FROM bank.loan WHERE branch_code LIKE 'R_'")
            cur.execute("DELETE FROM bank.branch WHERE code LIKE 'R_'")
    status, result, error = outcome(seed, run)
    assert (status, error) == ("succeeded", None)
    found = result["anomaly"]
    assert [o["member"] for o in found["outliers"]] == ["Vùng R6"]
    assert found["n_members"] == 8  # the six and Miền Bắc, Miền Nam
    assert (result["dimension"], result["period"]) == ("vung", "09/2026")
    assert "không phải nguyên nhân" in result["summary"]
    # One query through the Query engine as the run's, then the check.
    steps = seed.one(
        "SELECT json_agg(json_build_array(s.status, q.caller_kind) ORDER BY s.seq) "
        "FROM skill.skill_run_step s LEFT JOIN query.query_run q ON q.id = s.query_run_id "
        "WHERE s.skill_run_id = %s",
        run,
    )
    assert steps == [["ok", "skill_run"], ["ok", None]]


async def test_the_anomaly_skill_needs_five_members(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    run = run_decomposition(
        bank,
        {"metric": "DU_NO", "dimension": "vung", "period": "2026-09"},
        steps=[{"kind": "anomaly"}],
        category="quality",
    )
    await drain()
    status, result, error = outcome(seed, run)
    assert (status, result) == ("failed", None)
    assert "Không đủ nhóm" in error, error


NPL = {"metric": "NPL_RATIO", "dimension": "vung", "period": "2026-09"}


def _with_python(code: str) -> list[dict[str, Any]]:
    return [{"kind": "decompose"}, {"kind": "python", "name": "Tính thêm", "code": code}]


@pytest.mark.req("AC-03-01-03")
async def test_a_python_step_past_its_memory_stops_and_keeps_the_steps_before(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_PYTHON_SANDBOX", "local")
    bank = build(seed, warehouse, monkeypatch)
    # 5 GiB in one array: past the 4 GiB a step gets.
    run = run_decomposition(
        bank, NPL, steps=_with_python("import numpy\nresult = numpy.ones(5 * 1024**3 // 8).sum()")
    )
    await drain()
    status, result, error = outcome(seed, run)
    assert status == "failed" and error.startswith("Tính thêm dừng"), error
    # The decomposition before it is kept.
    assert result is not None and result["figures"]["change"] and "python" not in result


@pytest.mark.req("AC-03-01-05", "AC-03-03-04")
@pytest.mark.parametrize(
    "code",
    [
        "import socket\nsocket.create_connection(('example.com', 80))\nresult = 1",
        "result = open('/etc/passwd').read()",
    ],
)
async def test_a_python_step_reaches_neither_the_network_nor_the_files(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    monkeypatch.setenv("AGENT_PYTHON_SANDBOX", "local")
    bank = build(seed, warehouse, monkeypatch)
    run = run_decomposition(bank, NPL, steps=_with_python(code))
    await drain()
    status, _, error = outcome(seed, run)
    assert status == "failed" and "bị chặn" in error, error


@pytest.mark.req("AC-03-03-04")
async def test_a_python_step_is_stopped_at_its_time_limit_and_one_that_runs_adds_its_table(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from libs.code_sandbox import local

    monkeypatch.setenv("AGENT_PYTHON_SANDBOX", "local")
    # 150 seconds asked: capped at the 120 a skill step gets.
    assert local.limits_of({"timeout_s": 150}).timeout_s == 120
    bank = build(seed, warehouse, monkeypatch)
    # The version's own limit, one second, so the test does not wait two minutes.
    slow = run_decomposition(
        bank, NPL, steps=_with_python("while True:\n    pass"), sandbox={"timeout_s": 1}
    )
    ok = run_decomposition(bank, NPL, steps=_with_python("result = d1[['member', 'value']]"))
    await drain()
    status, _, error = outcome(seed, slow)
    assert status == "failed" and "quá 1 giây" in error, error
    status, result, error = outcome(seed, ok)
    assert (status, error) == ("succeeded", None)
    [table] = result["python"]
    assert table["columns"] == ["member", "value"] and len(table["rows"]) == 2

"""UC-02-02: worker-agent runs a workspace's tiles in dependency order on the bank schema of the
answer tests, writes one snapshot per runnable tile, and skips the dependents of a failed one."""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import tiles
from services.worker_agent.main import run_once
from services.worker_agent.query_runs import HISTORY

from . import test_answers
from .test_answers import BANK_PLANS, Agent, Bank, activate, build, script, seat, step

warehouse = test_answers.warehouse

pytestmark = [pytest.mark.integration]


# A question tile is asked of the agent (tiles._question); the session's period is worded into it.
AUGUST = "Dư nợ theo vùng tháng 9/2026 (tính cho kỳ 2026-08, thay cho kỳ câu hỏi nêu)"
PLANS = {
    **BANK_PLANS,
    AUGUST: step("query_metric", metric="DU_NO", group_by=["vung"], period="2026-08"),
}


def _bank(seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> Bank:
    bank = build(seed, warehouse, monkeypatch)
    script(monkeypatch, Agent(dict(PLANS)))
    return bank


def _workspace(bank: Bank) -> uuid.UUID:
    return bank.seed.row(
        "workspace.workspace",
        org_id=bank.org,
        data_space_id=bank.space,
        owner_id=bank.user,
        title="Nợ xấu T9",
    )


def _tile(
    bank: Bank, ws: uuid.UUID, position: int, kind: str, spec: dict[str, Any], *deps: uuid.UUID
) -> uuid.UUID:
    return bank.seed.row(
        "workspace.tile",
        org_id=bank.org,
        workspace_id=ws,
        position=position,
        kind=kind,
        spec=json.dumps(spec, default=str),
        depends_on=list(deps),
    )


def _emit(bank: Bank, event_type: str, ws: uuid.UUID, order: list[uuid.UUID], **extra: Any) -> None:
    bank.seed.row(
        "workspace.outbox",
        org_id=bank.org,
        aggregate_type="workspace",
        aggregate_id=ws,
        event_type=event_type,
        payload=json.dumps(
            {
                "workspace_id": str(ws),
                "data_space_id": str(bank.space),
                "requested_by": str(bank.user),
                "tile_ids": [str(t) for t in order],
                **extra,
            },
            default=str,
        ),
    )


async def _drain() -> None:
    source = OutboxTableSource(schema="workspace", event_types=frozenset(tiles.HANDLERS))
    while await run_once(source, tiles.HANDLERS, batch=50):
        pass


def _latest(bank: Bank, tile: uuid.UUID) -> tuple[Any, ...] | None:
    return bank.seed.one(  # type: ignore[return-value]
        "SELECT s.status, s.error, cardinality(s.query_run_ids), s.summary FROM workspace.tile t"
        " JOIN workspace.tile_snapshot s ON s.id = t.latest_snapshot_id WHERE t.id = %s",
        tile,
    )


@pytest.mark.req("AC-02-01-06")
async def test_uc_02_02_a_refresh_runs_each_tile_in_order_and_skips_after_a_failure(
    seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    ws = _workspace(bank)
    sql = _tile(
        bank, ws, 0, "sql", {"sql": "SELECT branch_code, sum(balance) AS b FROM loan GROUP BY 1"}
    )
    chart = _tile(bank, ws, 1, "chart", {"type": "bar"}, sql)
    question = _tile(bank, ws, 2, "question", {"question": "Tỷ lệ nợ xấu theo vùng tháng 9/2026"})
    table = _tile(bank, ws, 3, "table", {"dataset_id": str(bank.loans), "filters": [], "limit": 2})
    note = _tile(bank, ws, 4, "text", {"md": "Ghi chú"})
    broken = _tile(bank, ws, 5, "sql", {"sql": "SELECT * FROM pg_catalog.pg_roles"})
    after = _tile(bank, ws, 6, "chart", {"type": "line"}, broken)
    order = [sql, chart, question, table, note, broken, after]
    _emit(bank, tiles.REFRESH, ws, order, as_of=None)
    await _drain()

    status, error, runs, summary = _latest(bank, sql)  # type: ignore[misc]
    assert (status, error, runs) == ("ok", None, 1) and summary["row_count"] == 3
    assert _latest(bank, chart)[:3] == ("ok", None, 1)  # type: ignore[index]
    status, _, runs, summary = _latest(bank, question)  # type: ignore[misc]
    # The snapshot is every member's: it holds the run, not the answer's text or values.
    assert status == "ok" and runs == 1 and summary["figure_count"] == 2
    assert "text" not in summary and "figures" not in summary
    status, _, _, summary = _latest(bank, table)  # type: ignore[misc]
    assert status == "ok" and summary["row_count"] == 2 and summary["truncated"]
    assert _latest(bank, note) is None
    status, error, _, _ = _latest(bank, broken)  # type: ignore[misc]
    assert status == "failed" and "Data Space" in error
    assert _latest(bank, after)[:2] == ("failed", tiles.DEPENDENCY_FAILED)  # type: ignore[index]
    assert seed.one(
        "SELECT last_refreshed_at IS NOT NULL FROM workspace.workspace WHERE id = %s", ws
    )
    # sql and table ran as the tile, the question as the agent's turn; the chart reused the sql
    # tile's run, and the broken tile was refused before any run was recorded.
    assert (
        seed.one(
            "SELECT count(*) FROM query.query_run WHERE caller_kind = 'tile' AND org_id = %s",
            bank.org,
        )
        == 2
    )


async def test_a_tile_run_reruns_the_tile_and_its_dependents(
    seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    ws = _workspace(bank)
    sql = _tile(bank, ws, 0, "sql", {"sql": "SELECT count(*) AS n FROM bank.loan"})
    chart = _tile(bank, ws, 1, "chart", {"type": "bar"}, sql)
    seed.one("UPDATE workspace.tile SET stale = true WHERE id = %s RETURNING 1", chart)
    _emit(bank, tiles.TILE_RUN, ws, [sql, chart])
    await _drain()
    assert _latest(bank, chart)[:3] == ("ok", None, 1)  # type: ignore[index]
    assert seed.one("SELECT stale FROM workspace.tile WHERE id = %s", chart) is False


async def test_a_past_knowledge_time_fails_instead_of_running_live(
    seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    ws = _workspace(bank)
    sql = _tile(bank, ws, 0, "sql", {"sql": "SELECT count(*) AS n FROM bank.loan"})
    _emit(bank, tiles.REFRESH, ws, [sql], as_of=datetime.date(2026, 1, 31))
    await _drain()
    assert _latest(bank, sql)[:2] == ("failed", HISTORY)  # type: ignore[index]


def _snapshot_id(bank: Bank, tile: uuid.UUID) -> str:
    return str(bank.seed.one("SELECT latest_snapshot_id FROM workspace.tile WHERE id = %s", tile))


@pytest.mark.req("AL-12")
async def test_a_run_at_the_same_versions_replays_the_previous_snapshot(
    seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    ws = _workspace(bank)
    sql = _tile(
        bank, ws, 0, "sql", {"sql": "SELECT branch_code, sum(balance) AS b FROM loan GROUP BY 1"}
    )
    _emit(bank, tiles.TILE_RUN, ws, [sql])
    await _drain()
    _, _, _, first = _latest(bank, sql)  # type: ignore[misc]
    version = seed.one("SELECT current_version FROM catalog.dataset WHERE id = %s", bank.loans)
    # The datasets the SQL read, at their versions (DF-05); no value, no result hash.
    assert first["dataset_versions"] == [{"dataset_id": str(bank.loans), "version": version}]
    assert "reproduced" not in first and "rows" not in first
    replayed = _snapshot_id(bank, sql)

    _emit(bank, tiles.TILE_RUN, ws, [sql])
    await _drain()
    _, _, _, again = _latest(bank, sql)  # type: ignore[misc]
    assert (again["reproduced"], again["replay_of"]) == (True, replayed)

    # The source changed under the same version: the same SQL no longer gives the same result.
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE bank.loan SET balance = balance + 1")
    _emit(bank, tiles.TILE_RUN, ws, [sql])
    await _drain()
    assert _latest(bank, sql)[3]["reproduced"] is False  # type: ignore[index]


@pytest.mark.req("AL-12")
async def test_a_chart_tile_goes_through_chart_check(
    seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    ws = _workspace(bank)
    # One value for every branch: a measure that did not split by the axis (CONSTANT_MEASURE).
    flat = _tile(
        bank,
        ws,
        0,
        "chart",
        {"type": "bar", "sql": "SELECT branch_code, 1 AS one FROM loan GROUP BY 1"},
    )
    sql = _tile(
        bank, ws, 1, "sql", {"sql": "SELECT branch_code, sum(balance) AS b FROM loan GROUP BY 1"}
    )
    drawn = _tile(bank, ws, 2, "chart", {"type": "bar"}, sql)
    _emit(bank, tiles.REFRESH, ws, [flat, sql, drawn], as_of=None)
    await _drain()
    blocked = _latest(bank, flat)[3]["chart"]  # type: ignore[index]
    assert blocked["drawable"] is False
    assert [i["code"] for i in blocked["issues"]] == ["CONSTANT_MEASURE"]
    assert blocked["note"].startswith("Không vẽ biểu đồ")
    fine = _latest(bank, drawn)[3]  # type: ignore[index]
    assert fine["chart"] == {"drawable": True, "issues": [], "note": None}
    # The sql tile it draws from is not a chart: it is not checked.
    assert "chart" not in _latest(bank, sql)[3]  # type: ignore[index]


@pytest.mark.req("AC-02-01-02")
async def test_a_metric_tile_reads_the_sessions_period_and_keeps_it_in_its_history(
    seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    ws = _workspace(bank)
    question = _tile(bank, ws, 0, "question", {"question": "Dư nợ theo vùng tháng 9/2026"})
    _emit(bank, tiles.REFRESH, ws, [question], as_of=None)
    await _drain()
    september = _latest(bank, question)
    assert september is not None and september[0] == "ok" and "params" not in september[3]

    # The session's period set to August: the tile is compiled again for it.
    seed.one(
        "UPDATE workspace.workspace SET params = %s::jsonb WHERE id = %s RETURNING 1",
        json.dumps({"period": "2026-08"}),
        ws,
    )
    _emit(bank, tiles.REFRESH, ws, [question], as_of=None)
    await _drain()
    status, _, runs, summary = _latest(bank, question)  # type: ignore[misc]
    assert status == "ok" and runs == 1 and summary["params"] == {"period": "2026-08"}
    ran = seed.one(
        "SELECT r.sql_generated FROM workspace.tile t"
        " JOIN workspace.tile_snapshot s ON s.id = t.latest_snapshot_id"
        " JOIN query.query_run r ON r.id = s.query_run_ids[1] WHERE t.id = %s",
        question,
    )
    assert "2026-08-01" in str(ran) and "2026-09-01" in str(ran)
    # Both runs are in the tile's history, each with what it ran under.
    history = seed.all(
        "SELECT summary->'params' FROM workspace.tile_snapshot WHERE tile_id = %s"
        " ORDER BY created_at",
        question,
    )
    assert [h[0] for h in history] == [None, {"period": "2026-08"}]


def _snapshots(bank: Bank, tile: uuid.UUID) -> list[tuple[Any, ...]]:
    return bank.seed.all(
        "SELECT status, error, summary FROM workspace.tile_snapshot WHERE tile_id = %s"
        " ORDER BY created_at",
        tile,
    )


@pytest.mark.req("AC-02-02-04")
async def test_a_failed_tile_keeps_its_last_result_and_its_dependents_are_skipped(
    seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    ws = _workspace(bank)
    a = _tile(
        bank, ws, 0, "sql", {"sql": "SELECT branch_code, sum(balance) AS b FROM loan GROUP BY 1"}
    )
    b = _tile(bank, ws, 1, "chart", {"type": "bar"}, a)
    c = _tile(bank, ws, 2, "sql", {"sql": "SELECT count(*) AS n FROM bank.loan"})
    _emit(bank, tiles.REFRESH, ws, [a, b, c], as_of=None)
    await _drain()
    first = {
        t: seed.one("SELECT latest_snapshot_id FROM workspace.tile WHERE id = %s", t)
        for t in (a, b, c)
    }

    # A now reads a table outside the Data Space: it fails on the next refresh.
    seed.one(
        "UPDATE workspace.tile SET spec = %s::jsonb WHERE id = %s RETURNING 1",
        json.dumps({"sql": "SELECT * FROM pg_catalog.pg_roles"}),
        a,
    )
    _emit(bank, tiles.REFRESH, ws, [a, b, c], as_of=None)
    await _drain()
    after = {
        t: seed.one("SELECT latest_snapshot_id FROM workspace.tile WHERE id = %s", t)
        for t in (a, b, c)
    }
    # A and B still show their last result, up for a rerun; C has a new one.
    assert after[a] == first[a] and after[b] == first[b] and after[c] != first[c]
    assert seed.one("SELECT stale FROM workspace.tile WHERE id = %s", a) is True
    # The failure is in A's history with its reason (and time), B's says it was skipped.
    status, error, _ = _snapshots(bank, a)[-1]
    assert status == "failed" and "Data Space" in error
    assert _snapshots(bank, b)[-1][:2] == ("failed", tiles.DEPENDENCY_FAILED)


@pytest.mark.req("AC-02-02-02")
async def test_a_metric_tile_read_on_a_new_definition_is_marked(
    seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    ws = _workspace(bank)
    tile = _tile(bank, ws, 0, "question", {"question": "Tỷ lệ nợ xấu theo vùng tháng 9/2026"})
    _emit(bank, tiles.REFRESH, ws, [tile], as_of=None)
    await _drain()
    v1 = seed.one(
        "SELECT id FROM context.metric_version WHERE metric_id = %s AND version = 1", bank.npl
    )
    assert _latest(bank, tile)[3]["metric_version_id"] == str(v1)  # type: ignore[index]

    # Version 2 certified in its place: the next refresh compiles the tile on it.
    owner = seed.one("SELECT certified_by FROM context.metric_version WHERE id = %s", v1)
    region = seed.one("SELECT allowed_dimensions FROM context.metric_version WHERE id = %s", v1)
    seed.one(
        "UPDATE context.metric_version SET status = 'superseded' WHERE id = %s RETURNING 1", v1
    )
    v2 = seed.row(
        "context.metric_version",
        org_id=bank.org,
        metric_id=bank.npl,
        version=2,
        display_name="Tỷ lệ nợ xấu",
        expression="no_xau / du_no * 100",
        unit="%",
        period_semantics="end_of_period",
        status="certified",
        certified_by=owner,
        certified_at="2026-10-01T00:00:00Z",
        valid_from="2026-10-01T00:00:00Z",
        allowed_dimensions=region,
        filters=json.dumps([]),
    )
    seed.one("UPDATE context.metric SET current_version = 2 WHERE id = %s RETURNING 1", bank.npl)
    _emit(bank, tiles.REFRESH, ws, [tile], as_of=None)
    await _drain()
    status, _, _, summary = _latest(bank, tile)  # type: ignore[misc]
    assert status == "ok" and summary["metric_version_id"] == str(v2)
    assert summary["definition_changed"] == {"from": str(v1), "to": str(v2)}
    used = seed.one(
        "SELECT r.metric_version_ids FROM workspace.tile t"
        " JOIN workspace.tile_snapshot s ON s.id = t.latest_snapshot_id"
        " JOIN query.query_run r ON r.id = s.query_run_ids[1] WHERE t.id = %s",
        tile,
    )
    assert [str(v) for v in used] == [str(v2)]


@pytest.mark.req("AC-02-02-05")
async def test_a_tile_on_overdue_data_still_runs_and_says_so(
    seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    activate(bank, freshness="overdue")
    ws = _workspace(bank)
    tile = _tile(bank, ws, 0, "sql", {"sql": "SELECT count(*) AS n FROM bank.loan"})
    _emit(bank, tiles.REFRESH, ws, [tile], as_of=None)
    await _drain()
    status, _, runs, summary = _latest(bank, tile)  # type: ignore[misc]
    assert status == "ok" and runs == 1 and summary["stale_data"] is True


@pytest.mark.req("AC-02-02-06")
async def test_a_refresh_runs_with_the_rights_of_whoever_asked_for_it(
    seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    north = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-n", username="n", display_name="Bắc"
    )
    seat(seed, bank, north)
    # The member the session is shared with may read the North's branches only.
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Chỉ miền Bắc",
        kind="row",
        condition_expr="branch_code IN ('HN1','HN2')",
        applies_to=json.dumps({"user_ids": [str(north)]}),
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=bank.user,
    )
    ws = _workspace(bank)
    tile = _tile(
        bank, ws, 0, "sql", {"sql": "SELECT branch_code, sum(balance) AS b FROM loan GROUP BY 1"}
    )
    _emit(bank, tiles.REFRESH, ws, [tile], as_of=None, requested_by=str(north))
    await _drain()
    status, _, _, summary = _latest(bank, tile)  # type: ignore[misc]
    assert status == "ok" and summary["row_count"] == 2
    principal, executed = seed.one(
        "SELECT r.principal_id, r.sql_executed FROM workspace.tile t"
        " JOIN workspace.tile_snapshot s ON s.id = t.latest_snapshot_id"
        " JOIN query.query_run r ON r.id = s.query_run_ids[1] WHERE t.id = %s",
        tile,
    )
    assert str(principal) == str(north) and "HN1" in executed


async def test_a_question_tile_the_agent_does_not_answer_fails_with_a_fixed_reason(
    seed: Any, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    ws = _workspace(bank)
    # No plan for it: the planner is away, the turn is refused.
    tile = _tile(bank, ws, 0, "question", {"question": "Câu hỏi agent không lập được kế hoạch"})
    _emit(bank, tiles.REFRESH, ws, [tile], as_of=None)
    await _drain()
    status, error, runs, _ = _latest(bank, tile)  # type: ignore[misc]
    # The snapshot is every member's: the reason is fixed, never the asker's answer text.
    assert (status, runs) == ("failed", 0)
    assert error == f"{tiles.NOT_ANSWERED} (TOOL_UNAVAILABLE)"

"""The semantic review path and the context evaluation run (UC-07-01/02/03/06), end to end on the
V3 database and a PostgreSQL source: an eval run scores real answers, a metric draft opens a
metric_change proposal with its preview and the standard set's run (metric_changes.py owns the
version; test_metric_changes.py covers its impact and breaks), and an accepted proposal is what makes the
agent use the new version or synonym."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import (
    asking,
    eval_runs,
    metric_changes,
    proposals,
    semantic_review,
)
from services.worker_agent.agentic.turn import prepare
from services.worker_agent.eval_jobs import followups as eval_followups
from services.worker_agent.main import run_once

from .conftest import Seed
from .test_answers import (  # noqa: F401  (fixture)
    Agent,
    Bank,
    answer_of,
    build,
    drain,
    script,
    step,
    warehouse,
)

pytestmark = [pytest.mark.integration]


async def drain_all() -> None:
    # A closed eval run opens its proposal: the sources are drained until none has work left.
    handled = True
    while handled:
        handled = False
        for schema, handlers in (
            ("eval", {**eval_runs.HANDLERS, **eval_followups.HANDLERS}),
            ("context", {**metric_changes.HANDLERS, **semantic_review.HANDLERS}),
            ("inbox", {proposals.DECIDED: proposals.decided}),
        ):
            source = OutboxTableSource(schema=schema, event_types=frozenset(handlers))
            while await run_once(source, handlers, batch=50):
                handled = True


def eval_set(bank: Bank, items: list[tuple[dict[str, Any], dict[str, Any]]]) -> uuid.UUID:
    s = bank.seed.row(
        "eval.eval_set",
        org_id=bank.org,
        data_space_id=bank.space,
        subject_type="context",
        name="Bộ câu hỏi chuẩn",
    )
    for asked, expected in items:
        bank.seed.row(
            "eval.eval_item",
            org_id=bank.org,
            eval_set_id=s,
            input=json.dumps(asked),
            expected=json.dumps(expected),
        )
    return s


ITEMS = [
    ({"question": "Dư nợ tháng 9/2026"}, {"metric": "DU_NO", "value": 3000}),
    ({"question": "Giá vàng hôm nay là bao nhiêu?"}, {"behavior": "refuse"}),
    ({"question": "Tỷ lệ nợ xấu tháng 9/2026"}, {"metric": "NPL_RATIO", "value": 99}),
]


@pytest.mark.req("AC-07-06-01")
async def test_an_eval_run_scores_real_answers(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    # The agent answers each item (the planner scripted): the gold question is declined.
    script(
        monkeypatch,
        Agent(
            {
                "Dư nợ tháng 9/2026": step("query_metric", metric="DU_NO", period="2026-09"),
                "Giá vàng hôm nay là bao nhiêu?": {
                    "goal": "g",
                    "mode": "answer",
                    "decline": "Dữ liệu tín dụng không có giá vàng.",
                },
                "Tỷ lệ nợ xấu tháng 9/2026": step(
                    "query_metric", metric="NPL_RATIO", period="2026-09"
                ),
            }
        ),
    )
    s = eval_set(bank, ITEMS)
    run = seed.row(
        "eval.eval_run",
        org_id=bank.org,
        eval_set_id=s,
        subject_version="ctx",
        trigger="manual",
        status="running",
    )
    seed.row(
        "eval.outbox",
        org_id=bank.org,
        aggregate_type="eval_run",
        aggregate_id=run,
        event_type="eval_run.requested",
        payload=json.dumps(
            {
                "eval_run_id": str(run),
                "eval_set_id": str(s),
                "data_space_id": str(bank.space),
                "requested_by": str(bank.user),
            }
        ),
    )
    await drain_all()
    status, passed, failed, rate = seed.one(
        "SELECT status, passed, failed, pass_rate::float FROM eval.eval_run WHERE id = %s", run
    )
    assert (status, passed, failed) == ("completed", 2, 1)
    assert round(rate, 4) == 0.6667
    causes = [
        r[0]
        for r in seed.all(
            "SELECT cause FROM eval.eval_result WHERE eval_run_id = %s AND NOT passed", run
        )
    ]
    # The cause names what missed, not the value: the answer is its asker's alone to read.
    assert causes == ["the answer's value is not what the item expects"]


def decide(bank: Bank, proposal: uuid.UUID, status: str, reviewer: uuid.UUID) -> None:
    with bank.seed.conn.cursor() as cur:
        cur.execute("UPDATE inbox.proposal SET status = %s WHERE id = %s", (status, str(proposal)))
    bank.seed.row(
        "inbox.outbox",
        org_id=bank.org,
        aggregate_type="proposal",
        aggregate_id=proposal,
        event_type="proposal.decided",
        payload=json.dumps(
            {"proposal_id": str(proposal), "status": status, "reviewer_id": str(reviewer)}
        ),
    )


@pytest.mark.req("AC-07-01-01", "AC-07-03-01")
async def test_a_metric_draft_is_previewed_proposed_and_certified_on_acceptance(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    eval_set(bank, ITEMS[:1])
    du_no = seed.one(
        "SELECT id FROM context.metric WHERE code = 'DU_NO' AND data_space_id = %s", bank.space
    )
    draft = seed.row(
        "context.metric_version",
        org_id=bank.org,
        metric_id=du_no,
        version=2,
        display_name="Dư nợ (tỷ)",
        expression="du_no / 1000",
        unit="nghìn tỷ",
        period_semantics="end_of_period",
        status="testing",
        filters=json.dumps([{"dimension": "san_pham", "op": "!=", "values": ["NOI_BO"]}]),
    )
    # Its author, as the api records it: a version no one wrote is never certified (maker-checker,
    # metric_changes._author).
    seed.row(
        "context.outbox",
        org_id=bank.org,
        aggregate_type="metric_version",
        aggregate_id=draft,
        event_type="metric_version.created",
        payload=json.dumps({"version_id": str(draft), "created_by": str(bank.user)}),
        published_at="2026-10-01T00:00:00Z",
    )
    seed.row(
        "context.outbox",
        org_id=bank.org,
        aggregate_type="metric_version",
        aggregate_id=draft,
        event_type="metric_version.preview_requested",
        payload=json.dumps(
            {
                "metric_id": str(du_no),
                "version_id": str(draft),
                "data_space_id": str(bank.space),
                "requested_by": str(bank.user),
            }
        ),
    )
    await drain_all()
    assert (
        seed.one("SELECT status FROM context.metric_version WHERE id = %s", draft)
        == "pending_review"
    )
    pid, kind, diff, eval_run = seed.one(
        "SELECT id, kind, diff, eval_run_id FROM inbox.proposal WHERE target_ref = %s", draft
    )
    assert kind == "metric_change"
    assert diff["changes"]["expression"] == {"before": "du_no", "after": "du_no / 1000"}
    assert diff["preview"] and all(
        "new" in month and "current" in month for month in diff["preview"]
    )
    # The standard set ran with the draft in place (semantic_review.evaluate_overlay), under the
    # eval run the proposal names.
    assert eval_run is not None and diff["eval"]["items"] == 1
    assert seed.one("SELECT proposal_id FROM context.metric_version WHERE id = %s", draft) == pid

    reviewer = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-r", username="r", display_name="R"
    )
    decide(bank, pid, "accepted", reviewer)
    await drain_all()
    rows = dict(
        seed.all("SELECT version, status FROM context.metric_version WHERE metric_id = %s", du_no)
    )
    assert rows == {1: "superseded", 2: "certified"}
    assert seed.one("SELECT current_version FROM context.metric WHERE id = %s", du_no) == 2
    assert seed.one("SELECT status FROM inbox.proposal WHERE id = %s", pid) == "applied"


def proposed_synonym(bank: Bank, du_no: Any, phrase: str, norm: str) -> uuid.UUID:
    synonym = bank.seed.row(
        "context.synonym",
        org_id=bank.org,
        data_space_id=bank.space,
        phrase=phrase,
        phrase_norm=norm,
        target_kind="metric",
        target_id=du_no,
        status="pending_review",
        created_by=bank.user,
    )
    bank.seed.row(
        "context.outbox",
        org_id=bank.org,
        aggregate_type="synonym",
        aggregate_id=synonym,
        event_type="synonym.created",
        payload=json.dumps({"synonym_id": str(synonym), "data_space_id": str(bank.space)}),
    )
    return synonym


def finished_run(bank: Bank, eval_set_id: uuid.UUID, trigger: str, passed: dict[str, bool]) -> None:
    """A completed run of the set, each item (by its question) passed or not."""
    run = bank.seed.row(
        "eval.eval_run",
        org_id=bank.org,
        eval_set_id=eval_set_id,
        subject_version="context@test",
        trigger=trigger,
        status="completed",
    )
    for question, ok in passed.items():
        bank.seed.row(
            "eval.eval_result",
            org_id=bank.org,
            eval_run_id=run,
            eval_item_id=bank.seed.one(
                "SELECT id FROM eval.eval_item WHERE eval_set_id = %s AND input->>'question' = %s",
                eval_set_id,
                question,
            ),
            passed=ok,
        )


LENDING = "Tổng cho vay tháng 9/2026"
GOLD = "Giá vàng hôm nay là bao nhiêu?"


async def test_a_proposal_is_compared_with_what_is_in_use_and_a_slip_is_asked_again(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two synonyms proposed together: each one's run used to take the other's as its baseline,
    # so "dư nợ ròng" was charged with the item "tổng cho vay" had made pass. The baseline is the
    # set's last run that was not a proposal's; an item that passed there and fails here is asked
    # once more (a turn is not deterministic), a regression only if it fails again.
    bank = build(seed, warehouse, monkeypatch)
    items = eval_set(
        bank,
        [
            ({"question": LENDING}, {"metric": "DU_NO", "value": 3000}),
            ({"question": GOLD}, {"behavior": "refuse"}),
        ],
    )
    finished_run(bank, items, "nightly", {LENDING: True, GOLD: True})
    finished_run(bank, items, "proposal", {LENDING: False, GOLD: False})
    right = step("query_metric", metric="DU_NO", period="2026-09")
    # The lending item slips once (the model away), then is answered; the gold one is answered
    # with a number twice.
    planner = Agent({LENDING: right, GOLD: right})
    script(monkeypatch, planner)
    real_ask, slipped = asking.ask, []

    async def ask(org: Any, conversation: Any, asker: Any, seq: int, text: str, **kw: Any) -> Any:
        # The drain also runs what another test left in the outbox: only this one's asks count.
        planner.down = str(org) == str(bank.org) and text == LENDING and not any(slipped)
        slipped.append(planner.down)
        try:
            return await real_ask(org, conversation, asker, seq, text, **kw)
        finally:
            planner.down = False

    monkeypatch.setattr(asking, "ask", ask)
    layers: list[Any] = []
    real = prepare.load

    async def load(session: Any, space: Any, overlay: Any = None) -> Any:
        if str(space) == str(bank.space):
            layers.append(overlay)
        return await real(session, space, overlay)

    monkeypatch.setattr(prepare, "load", load)
    du_no = seed.one(
        "SELECT id FROM context.metric WHERE code = 'DU_NO' AND data_space_id = %s", bank.space
    )
    lending = proposed_synonym(bank, du_no, "tổng cho vay", "tong cho vay")
    await drain_all()

    impact = seed.one("SELECT diff->'impact' FROM inbox.proposal WHERE target_ref = %s", lending)
    gold = seed.one(
        "SELECT id FROM eval.eval_item WHERE eval_set_id = %s AND input->>'question' = %s",
        items,
        GOLD,
    )
    assert (impact["regressions"], impact["changed_items"]) == (1, [str(gold)])
    # Each slipped item was asked twice, on the layer the proposal leaves.
    asked = dict(
        seed.all(
            "SELECT text, count(*) FROM qa.question WHERE org_id = %s AND text IN (%s, %s)"
            " GROUP BY text",
            bank.org,
            LENDING,
            GOLD,
        )
    )
    assert asked == {LENDING: 2, GOLD: 2}
    assert layers and all(o is not None and lending in o.synonym_ids for o in layers)


async def test_an_accepted_synonym_becomes_active(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    du_no = seed.one(
        "SELECT id FROM context.metric WHERE code = 'DU_NO' AND data_space_id = %s", bank.space
    )
    synonym = seed.row(
        "context.synonym",
        org_id=bank.org,
        data_space_id=bank.space,
        phrase="tổng cho vay",
        phrase_norm="tong cho vay",
        target_kind="metric",
        target_id=du_no,
        status="pending_review",
        created_by=bank.user,
    )
    seed.row(
        "context.outbox",
        org_id=bank.org,
        aggregate_type="synonym",
        aggregate_id=synonym,
        event_type="synonym.created",
        payload=json.dumps({"synonym_id": str(synonym), "data_space_id": str(bank.space)}),
    )
    await drain_all()
    pid = seed.one(
        "SELECT id FROM inbox.proposal WHERE target_ref = %s AND kind = 'synonym'", synonym
    )
    reviewer = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-r", username="r", display_name="R"
    )
    decide(bank, pid, "accepted", reviewer)
    await drain_all()
    # Active, it is one of the words the agent's search_catalog finds the metric by.
    assert seed.one("SELECT status FROM context.synonym WHERE id = %s", synonym) == "active"


def _branches(bank: Bank) -> uuid.UUID:
    return bank.seed.one(
        "SELECT id FROM catalog.dataset WHERE data_space_id = %s AND table_name = 'branch'",
        bank.space,
    )


async def test_a_relationship_a_scheduled_scan_inferred_reaches_the_stewards_review(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A scan with nobody behind it (a schedule) leaves created_by empty. The handler used to drop
    # such a relationship, so it stayed pending_review for good and no metric could join on it.
    bank = build(seed, warehouse, monkeypatch)
    loans = seed.one("SELECT id FROM catalog.dataset WHERE id = %s", bank.loans)
    branches = _branches(bank)
    relationship = seed.row(
        "context.relationship",
        org_id=bank.org,
        data_space_id=bank.space,
        from_dataset_id=loans,
        from_columns="{branch_code}",
        to_dataset_id=branches,
        to_columns="{code}",
        cardinality="many_to_one",
        origin="inferred",
        status="pending_review",
    )
    seed.row(
        "context.outbox",
        org_id=bank.org,
        aggregate_type="relationship",
        aggregate_id=relationship,
        event_type="relationship.created",
        payload=json.dumps(
            {"relationship_id": str(relationship), "data_space_id": str(bank.space)}
        ),
    )
    await drain_all()
    # build() makes bank.user the Data Space's steward.
    pid = seed.one(
        "SELECT id FROM inbox.proposal WHERE target_ref = %s AND kind = 'relationship'",
        relationship,
    )
    assert seed.one("SELECT proposed_by FROM inbox.proposal WHERE id = %s", pid) == bank.user
    # Its standard set has run: it waits for a reviewer, which is what the review page decides.
    assert seed.one("SELECT status FROM inbox.proposal WHERE id = %s", pid) == "pending_review"
    table = seed.one("SELECT table_name FROM catalog.dataset WHERE id = %s", loans)
    other = seed.one("SELECT table_name FROM catalog.dataset WHERE id = %s", branches)
    assert seed.one("SELECT title FROM inbox.proposal WHERE id = %s", pid) == (
        f"Quan hệ {table}(branch_code) → {other}(code)"
    )
    assert (
        seed.one(
            "SELECT check_result->>'passed' FROM context.relationship WHERE id = %s", relationship
        )
        == "true"
    )
    # And it reaches the inbox: an approve_proposal request for whoever holds approve, the steward
    # who proposed it excluded.
    assert (
        seed.one(
            "SELECT assignee_capability || ' ' || (context->'excluded_approver_ids'->>0)"
            " FROM inbox.hitl_request WHERE kind = 'approve_proposal' AND source_ref = %s",
            pid,
        )
        == f"approve {bank.user}"
    )


@pytest.mark.parametrize(
    ("decision", "after", "ends"),
    [("accepted", "rejected", "applied"), ("rejected", "active", "rejected")],
)
async def test_retiring_an_active_relationship_is_a_proposal_someone_else_decides(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    decision: str,
    after: str,
    ends: str,
) -> None:
    # POST /v1/relationships/{id}:retire emits relationship.retire_requested; accepted, the join
    # stops being active; rejected, it stays.
    bank = build(seed, warehouse, monkeypatch)
    relationship = seed.row(
        "context.relationship",
        org_id=bank.org,
        data_space_id=bank.space,
        from_dataset_id=bank.loans,
        from_columns="{ship_date_key}",
        to_dataset_id=bank.loans,
        to_columns="{loan_id}",
        cardinality="many_to_one",
        origin="declared",
        status="active",
        created_by=bank.user,
        updated_by=bank.user,
    )
    seed.row(
        "context.outbox",
        org_id=bank.org,
        aggregate_type="relationship",
        aggregate_id=relationship,
        event_type="relationship.retire_requested",
        payload=json.dumps(
            {
                "relationship_id": str(relationship),
                "data_space_id": str(bank.space),
                "requested_by": str(bank.user),
                "reason": "Vai ngày giao hàng",
            }
        ),
    )
    await drain_all()
    with seed.conn.cursor() as cur:
        cur.execute(
            "SELECT id, title, status, diff FROM inbox.proposal WHERE target_ref = %s",
            (str(relationship),),
        )
        pid, title, status, diff = cur.fetchone()
    table = seed.one("SELECT table_name FROM catalog.dataset WHERE id = %s", bank.loans)
    assert title == f"Gỡ quan hệ {table}(ship_date_key) → {table}(loan_id)"
    assert (status, diff["action"], diff["reason"]) == (
        "pending_review",
        "retire",
        "Vai ngày giao hàng",
    )
    assert (
        seed.one(
            "SELECT count(*) FROM inbox.hitl_request WHERE kind = 'approve_proposal' AND source_ref = %s",
            pid,
        )
        == 1
    )
    reviewer = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-rv", username="rv", display_name="RV"
    )
    decide(bank, pid, decision, reviewer)
    await drain_all()
    assert seed.one("SELECT status FROM context.relationship WHERE id = %s", relationship) == after
    assert seed.one("SELECT status FROM inbox.proposal WHERE id = %s", pid) == ends


@pytest.mark.req("AC-07-02-02")
async def test_a_join_that_multiplies_rows_fails_its_check_and_is_not_proposed(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    # Declared many-to-one onto the loans themselves: a branch has several loans, so the join
    # would repeat every row once per loan of its branch.
    relationship = seed.row(
        "context.relationship",
        org_id=bank.org,
        data_space_id=bank.space,
        from_dataset_id=_branches(bank),
        from_columns="{code}",
        to_dataset_id=bank.loans,
        to_columns="{branch_code}",
        cardinality="many_to_one",
        origin="declared",
        status="pending_review",
        created_by=bank.user,
    )
    seed.row(
        "context.outbox",
        org_id=bank.org,
        aggregate_type="relationship",
        aggregate_id=relationship,
        event_type="relationship.created",
        payload=json.dumps(
            {"relationship_id": str(relationship), "data_space_id": str(bank.space)}
        ),
    )
    await drain_all()
    check = seed.one("SELECT check_result FROM context.relationship WHERE id = %s", relationship)
    assert check["passed"] is False and "giá trị lặp" in check["reason"], check
    assert "nhân dòng" in check["reason"]
    assert seed.one("SELECT count(*) FROM inbox.proposal WHERE target_ref = %s", relationship) == 0


def _example(bank: Bank, sql: str) -> uuid.UUID:
    metric = bank.seed.one(
        "SELECT id FROM context.metric WHERE org_id = %s AND code = 'DU_NO'", bank.org
    )
    example = bank.seed.row(
        "context.example_query",
        org_id=bank.org,
        data_space_id=bank.space,
        question="Dư nợ toàn hàng tháng 9/2026",
        sql=sql,
        metric_ids=[metric],
        origin="manual",
        status="draft",
        created_by=bank.user,
        sql_changed_by=bank.user,
    )
    bank.seed.row(
        "context.outbox",
        org_id=bank.org,
        aggregate_type="example_query",
        aggregate_id=example,
        event_type="example_query.created",
        payload=json.dumps({"example_id": str(example)}),
    )
    return example


@pytest.mark.req("AC-07-02-02")
async def test_an_example_whose_figure_differs_from_its_metric_fails_and_stays_a_draft(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    # Summing every loan of 30/09 counts internal lending, which DU_NO's own filter leaves out.
    wrong = _example(bank, "SELECT sum(balance) FROM bank.loan WHERE as_of_date = '2026-09-30'")
    right = _example(
        bank,
        "SELECT sum(balance) FROM bank.loan WHERE as_of_date = '2026-09-30'"
        " AND product_code <> 'NOI_BO'",
    )
    await drain_all()
    status, check = seed.one(  # type: ignore[misc]
        "SELECT status, check_result FROM context.example_query WHERE id = %s", wrong
    )
    assert status == "draft" and check["passed"] is False, check
    assert "lệch chỉ số" in check["reason"]
    assert seed.one("SELECT count(*) FROM inbox.proposal WHERE target_ref = %s", wrong) == 0
    status, check = seed.one(  # type: ignore[misc]
        "SELECT status, check_result FROM context.example_query WHERE id = %s", right
    )
    assert (status, check["passed"]) == ("pending_review", True), check
    assert seed.one("SELECT count(*) FROM inbox.proposal WHERE target_ref = %s", right) == 1

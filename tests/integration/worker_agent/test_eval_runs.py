"""Real eval execution: 120 items go through the production QA handler."""

from __future__ import annotations

import json
import uuid

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import proposals
from services.worker_agent.eval_jobs import launch, scoring
from services.worker_agent.eval_runs import run_eval

from .test_questions import ask

pytestmark = [pytest.mark.integration]


@pytest.mark.req("AC-07-06-01", "AC-07-06-06")
async def test_context_eval_runs_120_items_and_records_three_scores(seed) -> None:
    first = ask(seed, "Câu hỏi đánh giá không có chỉ số đã biết")
    eval_set = seed.row(
        "eval.eval_set",
        org_id=first.org,
        data_space_id=first.space,
        subject_type="context",
        name="Context refusal gate",
        pass_threshold=0.95,
        min_items=100,
        created_by=first.users[0],
    )
    item_ids = []
    for number in range(120):
        item_ids.append(
            seed.row(
                "eval.eval_item",
                org_id=first.org,
                eval_set_id=eval_set,
                category="refusal",
                input=json.dumps({"question": f"Câu hỏi đánh giá {number}"}),
                expected=json.dumps({"kind": "refusal"}),
                created_by=first.users[0],
            )
        )
    run_id = seed.row(
        "eval.eval_run",
        org_id=first.org,
        eval_set_id=eval_set,
        subject_version="context@draft",
        trigger="nightly",
        item_count=120,
        status="running",
    )
    await run_eval(
        Event(
            uuid.uuid4(),
            first.org,
            "eval_run.requested",
            "eval_run",
            run_id,
            {
                "eval_run_id": str(run_id),
                "data_space_id": str(first.space),
                "requested_by": str(first.users[0]),
                "trigger": "nightly",
            },
        )
    )
    count, passed, failed, refusals, rate, status = seed.one(
        "SELECT item_count, passed, failed, correct_refusals, pass_rate, status"
        " FROM eval.eval_run WHERE id = %s",
        run_id,
    )
    result_count, scored = seed.one(
        "SELECT count(*), count(*) FILTER (WHERE understanding_ok AND value_ok AND behavior_ok)"
        " FROM eval.eval_result WHERE eval_run_id = %s",
        run_id,
    )
    assert (count, passed, failed, refusals, float(rate), status) == (
        120,
        120,
        0,
        120,
        1.0,
        "completed",
    )
    assert (result_count, scored) == (120, 120)
    metric = seed.one(
        "SELECT payload FROM eval.outbox WHERE aggregate_id = %s AND event_type = 'eval.metric_recorded'",
        run_id,
    )
    assert metric["metric_name"] == "da_eval_pass_ratio" and metric["gate_passed"] is True


@pytest.mark.req("AC-07-06-05")
async def test_eval_drop_notifies_steward_when_open_space_falls_below_ninety_percent(seed) -> None:
    first = ask(seed, "Câu hỏi đánh giá bị tụt chất lượng")
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE org.data_space SET status = 'active' WHERE id = %s", (first.space,))
    eval_set = seed.row(
        "eval.eval_set",
        org_id=first.org,
        data_space_id=first.space,
        subject_type="context",
        name="Drop gate",
        pass_threshold=0.90,
        min_items=1,
    )
    item = seed.row(
        "eval.eval_item",
        org_id=first.org,
        eval_set_id=eval_set,
        category="correct_result",
        input=json.dumps({"question": "Một chỉ số không tồn tại"}),
        expected=json.dumps({"kind": "data"}),
    )
    baseline = seed.row(
        "eval.eval_run",
        org_id=first.org,
        eval_set_id=eval_set,
        subject_version="context@v1",
        trigger="nightly",
        item_count=1,
        passed=1,
        pass_rate=0.91,
        status="completed",
    )
    seed.row(
        "eval.eval_result",
        org_id=first.org,
        eval_run_id=baseline,
        eval_item_id=item,
        understanding_ok=True,
        value_ok=True,
        behavior_ok=True,
        passed=True,
    )
    run_id = seed.row(
        "eval.eval_run",
        org_id=first.org,
        eval_set_id=eval_set,
        subject_version="context@v2",
        trigger="nightly",
        item_count=1,
        baseline_run_id=baseline,
        status="running",
    )
    await run_eval(
        Event(
            uuid.uuid4(),
            first.org,
            "eval_run.requested",
            "eval_run",
            run_id,
            {
                "eval_run_id": str(run_id),
                "data_space_id": str(first.space),
                "requested_by": str(first.users[0]),
            },
        )
    )
    notified = seed.one(
        "SELECT count(*) FROM notify.notification WHERE source_ref = %s AND user_id = %s",
        run_id,
        first.users[0],
    )
    assert notified == 1


def _sourced_claim(seed, org, space, version) -> None:
    """BR-161: a version goes to review only with a claim that has a source of its own."""
    link = seed.row(
        "context.knowledge_source_link",
        org_id=org,
        page_version_id=version,
        source_kind="glossary_term",
        source_ref=uuid.uuid4(),
        source_label="Thuật ngữ",
        content_sha256="33" * 32,
        data_space_id=space,
        classification="internal",
    )
    seed.row(
        "context.knowledge_claim",
        org_id=org,
        page_version_id=version,
        anchor="c1",
        statement="Trang dùng để kiểm thử.",
        source_link_id=link,
        valid_from="2026-01-01",
    )


@pytest.mark.req("AC-07-10-02")
async def test_accepted_knowledge_page_version_is_served_and_old_version_is_preserved(seed) -> None:
    first = ask(seed, "Kiểm thử trang tri thức")
    page = seed.row(
        "context.knowledge_page",
        org_id=first.org,
        data_space_id=first.space,
        kind="topic",
        subject_kind="topic",
        slug="kiem-thu-trang-tri-thuc",
        title="Kiểm thử trang tri thức",
        owner_id=first.users[0],
        status="draft",
        policy_state="pending",
    )
    # BR-164: a version is born a draft; review is an update, and its trigger serves the page.
    old = seed.row(
        "context.knowledge_page_version",
        org_id=first.org,
        page_id=page,
        version=1,
        status="draft",
        origin="manual",
        body="Bản cũ",
        body_sha256="11" * 32,
        summary="Bản cũ",
        created_by=first.users[0],
    )
    _sourced_claim(seed, first.org, first.space, old)
    seed.conn.cursor().execute(
        "UPDATE context.knowledge_page_version SET status = 'pending_review' WHERE id = %s",
        (str(old),),
    )
    seed.conn.cursor().execute(
        "UPDATE context.knowledge_page_version SET status = 'reviewed', reviewed_by = %s,"
        " reviewed_at = '2026-10-01T00:00:00+00:00' WHERE id = %s",
        (str(first.users[1]), str(old)),
    )
    proposal_id = uuid.uuid4()
    new = seed.row(
        "context.knowledge_page_version",
        org_id=first.org,
        page_id=page,
        version=2,
        parent_version_id=old,
        status="draft",
        origin="manual",
        body="Bản mới",
        body_sha256="22" * 32,
        summary="Cập nhật",
        proposal_id=proposal_id,
        created_by=first.users[0],
    )
    _sourced_claim(seed, first.org, first.space, new)
    seed.conn.cursor().execute(
        "UPDATE context.knowledge_page_version SET status = 'pending_review' WHERE id = %s",
        (str(new),),
    )
    await proposals.knowledge_page_submitted(
        Event(
            uuid.uuid4(),
            first.org,
            proposals.KNOWLEDGE_SUBMITTED,
            "knowledge_page_version",
            new,
            {
                "page_id": str(page),
                "version_id": str(new),
                "version": 2,
                "data_space_id": str(first.space),
                "proposal_id": str(proposal_id),
                "created_by": str(first.users[0]),
                "origin": "manual",
            },
        )
    )
    assert (
        seed.one("SELECT kind FROM inbox.proposal WHERE id = %s", proposal_id) == "knowledge_page"
    )
    # What POST /v1/proposals/{id}:decide does before it emits proposal.decided.
    seed.conn.cursor().execute(
        "UPDATE inbox.proposal SET status = 'accepted' WHERE id = %s", (str(proposal_id),)
    )
    await proposals.decided(
        Event(
            uuid.uuid4(),
            first.org,
            proposals.DECIDED,
            "proposal",
            proposal_id,
            {
                "proposal_id": str(proposal_id),
                "status": "accepted",
                "reviewer_id": str(first.users[1]),
            },
        )
    )
    assert seed.one(
        "SELECT status, current_version_id, policy_state FROM context.knowledge_page WHERE id = %s",
        page,
    ) == ("active", new, "current")
    assert seed.one(
        "SELECT status, reviewed_by FROM context.knowledge_page_version WHERE id = %s", new
    ) == ("reviewed", first.users[1])
    assert (
        seed.one("SELECT status FROM context.knowledge_page_version WHERE id = %s", old)
        == "superseded"
    )
    assert seed.one("SELECT status FROM inbox.proposal WHERE id = %s", proposal_id) == "applied"


async def test_a_follow_up_is_asked_after_its_history_in_one_conversation(
    seed, monkeypatch
) -> None:
    # DS-TLC's multi-turn cases (02/12/2026): "Tháng 4 thì sao?" was asked in a new conversation
    # of its own, with nothing to follow.
    from types import SimpleNamespace

    from services.worker_agent import asking, eval_runs

    first = ask(seed, "Câu hỏi mở đầu")
    answered: list[str] = []

    async def handler(event: Event) -> None:
        answered.append(event.payload["question_id"])

    monkeypatch.setattr(asking, "answer_question", handler)
    item = SimpleNamespace(
        input={
            "question": "Tháng 4 thì sao?",
            "history": [
                {"role": "user", "text": "Số chuyến taxi vàng tháng 3/2024"},
                {"role": "assistant", "text": "…"},
            ],
        },
        as_of=None,
    )
    question_id = await eval_runs.ask_with_history(
        first.org, first.space, first.users[0], item, {"remember": False}
    )
    rows = seed.all(
        "SELECT q.seq, q.text, q.id::text FROM qa.question q WHERE q.conversation_id ="
        " (SELECT conversation_id FROM qa.question WHERE id = %s) ORDER BY q.seq",
        question_id,
    )
    assert [(seq, text) for seq, text, _ in rows] == [
        (1, "Số chuyến taxi vàng tháng 3/2024"),
        (2, "Tháng 4 thì sao?"),
    ]
    assert answered == [rows[0][2], rows[1][2]] and rows[1][2] == str(question_id)


async def test_a_run_taken_up_again_asks_only_what_is_left_and_closes_once(seed) -> None:
    first = ask(seed, "Câu hỏi đánh giá chạy tiếp")
    eval_set = seed.row(
        "eval.eval_set",
        org_id=first.org,
        data_space_id=first.space,
        subject_type="context",
        name="Resume",
        created_by=first.users[0],
    )
    items = [
        seed.row(
            "eval.eval_item",
            org_id=first.org,
            eval_set_id=eval_set,
            category="refusal",
            input=json.dumps({"question": f"Câu hỏi chạy tiếp {n}"}),
            expected=json.dumps({"kind": "refusal"}),
            created_by=first.users[0],
        )
        for n in range(3)
    ]
    run_id = seed.row(
        "eval.eval_run",
        org_id=first.org,
        eval_set_id=eval_set,
        subject_version="context@resume",
        trigger="manual",
        status="running",
    )
    job = launch.job(
        run_id, first.org, actor=first.users[0], asker=first.users[0], then="nobody", context={}
    )
    # The worker died after the first item: it was scored, the run never closed.
    await scoring.score_item(job, str(items[0]))
    asked = seed.one("SELECT count(*) FROM qa.question WHERE org_id = %s", first.org)

    await launch.run_here(job)
    await launch.run_here(job)  # Temporal starts nothing twice; a step that runs again does nothing

    assert seed.one("SELECT count(*) FROM qa.question WHERE org_id = %s", first.org) == asked + 2
    assert seed.one(
        "SELECT count(*), count(DISTINCT eval_item_id) FROM eval.eval_result WHERE eval_run_id = %s",
        run_id,
    ) == (3, 3)
    assert seed.one("SELECT status, item_count FROM eval.eval_run WHERE id = %s", run_id) == (
        "completed",
        3,
    )
    completed = seed.all(
        "SELECT payload FROM eval.outbox WHERE aggregate_id = %s AND event_type = %s",
        run_id,
        scoring.COMPLETED,
    )
    assert [(p["then"], p["context"]["actor"]) for (p,) in completed] == [
        ("nobody", str(first.users[0]))
    ]

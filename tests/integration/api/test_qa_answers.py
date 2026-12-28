"""Hỏi đáp against PostgreSQL 16: answers and lineage, feedback and its review, exports,
receipts (verify, replay) and the outbox rows each change writes."""

from __future__ import annotations

import datetime
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from .conftest import Seed
from .test_qa_query import (
    World,
    api_for,
    as_,
    ask,
    build,
    events,
    jsonb,
    plan_for,
    query_run,
    sql,
)

pytestmark = [pytest.mark.integration, pytest.mark.contract]


@pytest.fixture
def world(seed: Seed) -> World:
    return build(seed)


async def answered(
    api: httpx.AsyncClient,
    seed: Seed,
    world: World,
    *,
    figures: list[dict[str, object]] | None = None,
    in_scope: bool = False,
    **stored: object,
) -> tuple[uuid.UUID, uuid.UUID]:
    """A question the worker has answered: (answer id, plan id)."""
    question = await ask(api, world)
    plan = plan_for(seed, world, question["id"])
    product = uuid.uuid4() if in_scope else None
    answer = seed.row(
        "qa.answer",
        org_id=world.org,
        question_id=uuid.UUID(question["id"]),
        plan_id=plan,
        text="Doanh thu 10 tỷ.",
        figures=jsonb(figures or []),
        product_scope="in_scope" if in_scope else "not_applicable",
        data_product_id=product,
        **stored,
    )
    return answer, plan


# --- answers and lineage ------------------------------------------------------------------------


@pytest.mark.req("AC-01-02-01")
async def test_answer_and_lineage_of_a_figure(world: World, seed: Seed) -> None:
    run = query_run(seed, world)
    version = seed.row(
        "context.metric_version",
        org_id=world.org,
        metric_id=seed.row(
            "context.metric",
            org_id=world.org,
            data_space_id=world.space,
            code=f"REV_{uuid.uuid4().hex[:6]}",
            owner_id=world.users["reviewer"],
            current_version=1,
        ),
        version=1,
        display_name="Doanh thu",
        expression="sum(revenue)",
        period_semantics="sum_over_period",
    )
    figures = [
        {"key": "F1", "value": "10", "query_run_id": str(run), "metric_version_id": str(version)},
        {
            "key": "F2",
            "value": "1",
            "source": {"compute_run_id": str(uuid.uuid4()), "expr": "F1-F0"},
        },
    ]
    async with api_for(world) as api:
        answer, plan = await answered(api, seed, world, figures=figures)
        got = await api.get(f"/v1/answers/{answer}", headers=as_(world, "voter1"))
        assert got.status_code == 200, got.text
        assert got.json()["plan_id"] == str(plan) and got.json()["figures"][0]["key"] == "F1"
        hidden = await api.get(
            f"/v1/answers/{answer}", headers=as_(world, "asker", world.other_space)
        )
        assert hidden.status_code == 404

        lineage = await api.get(
            f"/v1/answers/{answer}/lineage", headers=as_(world, "asker"), params={"figure": "F1"}
        )
        assert lineage.status_code == 200, lineage.text
        [figure] = lineage.json()["figures"]
        assert figure["query_run"]["id"] == str(run)
        assert figure["metric_version"]["id"] == str(version)
        assert lineage.json()["plan"]["id"] == str(plan)
        whole = await api.get(f"/v1/answers/{answer}/lineage", headers=as_(world, "asker"))
        assert whole.json()["figures"][1]["compute_run_id"] is not None
        missing = await api.get(
            f"/v1/answers/{answer}/lineage", headers=as_(world, "asker"), params={"figure": "F9"}
        )
        assert missing.status_code == 404
    audits = [p["action"] for e, _, p in events(seed, "qa", answer) if e == "audit.requested"]
    assert audits == ["view_lineage", "view_lineage"]


@pytest.mark.req("AC-01-02-05")
async def test_the_lineage_says_a_newer_definition_was_certified_since(
    world: World, seed: Seed
) -> None:
    run = query_run(seed, world)
    metric = seed.row(
        "context.metric",
        org_id=world.org,
        data_space_id=world.space,
        code=f"REV_{uuid.uuid4().hex[:6]}",
        owner_id=world.users["reviewer"],
        current_version=1,
    )
    certified = {
        "status": "certified",
        "certified_by": world.users["reviewer"],
        "certified_at": "2026-06-01T00:00:00Z",
        "valid_from": "2026-06-01T00:00:00Z",
    }

    def version(n: int, **extra: object) -> uuid.UUID:
        return seed.row(
            "context.metric_version",
            org_id=world.org,
            metric_id=metric,
            version=n,
            display_name="Doanh thu",
            expression="sum(revenue)",
            period_semantics="sum_over_period",
            **extra,
        )

    used = version(1, **certified)
    figures = [
        {"key": "F1", "value": "10", "query_run_id": str(run), "metric_version_id": str(used)}
    ]
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world, figures=figures)

        async def newer() -> object:
            got = await api.get(f"/v1/answers/{answer}/lineage", headers=as_(world, "asker"))
            assert got.status_code == 200, got.text
            return got.json()["figures"][0]["newer_version"]

        assert await newer() is None
        # A draft waiting for review is no new definition yet; a certified one is.
        version(2)
        assert await newer() is None
        with seed.conn.cursor() as cur:
            # At most one certified version per metric: certifying v2 supersedes v1.
            cur.execute(
                "UPDATE context.metric_version SET status = 'superseded' WHERE id = %s",
                (str(used),),
            )
            cur.execute(
                "UPDATE context.metric_version SET status = 'certified', certified_by = %s,"
                " certified_at = now(), valid_from = now() WHERE metric_id = %s AND version = 2",
                (str(world.users["reviewer"]), str(metric)),
            )
        assert await newer() == 2


# --- feedback -----------------------------------------------------------------------------------


@pytest.mark.req("AC-01-05-01", "AC-01-05-02")
async def test_a_liked_answer_from_model_written_sql_is_proposed_as_a_verified_query(
    world: World, seed: Seed
) -> None:
    # R1-08: only an up-vote on an exploratory answer asks for a verified query; the worker
    # drafts it (worker_agent/liked.py). A governed answer already has its metric.
    async with api_for(world) as api:
        explored, explored_plan = await answered(api, seed, world)
        sql(
            seed,
            "UPDATE qa.plan SET steps = %s WHERE id = %s",
            jsonb({"path": "exploratory_sql", "steps": []}),
            explored_plan,
        )
        governed, _ = await answered(api, seed, world)
        liked = []
        for answer in (explored, governed):
            up = await api.post(
                f"/v1/answers/{answer}/feedback",
                headers=as_(world, "asker"),
                json={"rating": "up"},
            )
            assert up.status_code == 201, up.text
            liked.append(up.json()["id"])
    [(event, aggregate, payload)] = events(seed, "qa", liked[0])
    assert (event, aggregate) == ("feedback.liked", "feedback")
    assert payload["answer_id"] == str(explored)
    assert payload["user_id"] == str(world.users["asker"])
    assert events(seed, "qa", liked[1]) == []


async def test_a_wrong_report_is_reviewed_and_confirmed(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        reported = await api.post(
            f"/v1/answers/{answer}/feedback",
            headers=as_(world, "asker"),
            json={"rating": "wrong", "error_kind": "wrong_number", "expected_value": "9,8 tỷ"},
        )
        assert reported.status_code == 201, reported.text
        feedback = reported.json()
        # The report is the row its review decides: in review from the start.
        assert feedback["status"] == "in_review"
        assert feedback["user_id"] == str(world.users["asker"])
        # Both rows share the transaction's created_at; their uuid7 ids order only by millisecond.
        written = sorted(
            events(seed, "qa", feedback["id"]), key=lambda e: e[0] != "feedback.reported"
        )
        [(event, aggregate, payload), (opened, _, request)] = written
        assert (event, aggregate) == ("feedback.reported", "feedback")
        assert payload["trigger"] == "reported_wrong" and "expected_value" not in payload
        assert payload["status"] == "in_review"
        # The review opens in the inbox for the Data Space's steward, never for the reporter.
        assert opened == "hitl.requested" and request["kind"] == "data_review"
        assert request["assignee_id"] == str(world.users["reviewer"])
        assert request["source_service"] == "qa" and request["source_ref"] == feedback["id"]
        assert request["excluded_approver_ids"] == [str(world.users["asker"])]
        assert "expected_value" not in request["context"]

        # Its inbox request decides it (worker_agent/feedback_reviews.py), not the feedback page.
        on_the_page = await api.patch(
            f"/v1/feedback/{feedback['id']}",
            headers=as_(world, "reviewer"),
            json={"status": "confirmed"},
        )
        assert on_the_page.status_code == 409 and on_the_page.json()["code"] == "invalid_state"
        assert "inbox" in on_the_page.json()["detail"]
    written_types = [e for e, _, _ in events(seed, "qa", feedback["id"])]
    assert sorted(written_types) == ["feedback.reported", "hitl.requested"]


async def test_an_open_down_is_decided_on_the_feedback(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        down = await _vote(api, world, answer, "asker", rating="down", error_kind="wrong_period")
        url = f"/v1/feedback/{down}"
        asker_cannot = await api.patch(
            url, headers=as_(world, "asker"), json={"status": "confirmed"}
        )
        assert asker_cannot.status_code == 403
        confirmed = await api.patch(
            url, headers=as_(world, "reviewer"), json={"status": "confirmed"}
        )
        assert confirmed.status_code == 200, confirmed.text
        assert confirmed.json()["reviewer_id"] == str(world.users["reviewer"])
        assert confirmed.json()["decided_at"] is not None
        final = await api.patch(
            url, headers=as_(world, "reviewer"), json={"status": "rejected", "reason": "đổi ý"}
        )
        assert final.status_code == 409 and final.json()["code"] == "invalid_state"
    assert [e for e, _, _ in events(seed, "qa", down)] == ["feedback.confirmed"]


async def test_a_thumbs_up_is_not_reviewed(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        up = await _vote(api, world, answer, "asker", rating="up")
        decided = await api.patch(
            f"/v1/feedback/{up}", headers=as_(world, "reviewer"), json={"status": "confirmed"}
        )
    assert decided.status_code == 409 and decided.json()["code"] == "invalid_state"
    assert _status(seed, up) == "open"


@pytest.mark.req("AC-01-05-05")
async def test_a_report_the_steward_may_not_read_all_of_goes_to_a_data_admin(
    world: World, seed: Seed
) -> None:
    dataset = seed.row(
        "catalog.dataset",
        org_id=world.org,
        data_space_id=world.space,
        origin="derived",
        schema_name="silver",
        table_name=f"loans_{world.tag}",
    )
    # A row policy aimed at the steward by name: some figures of the space are not theirs to see.
    seed.row(
        "governance.access_policy",
        org_id=world.org,
        data_space_id=world.space,
        dataset_id=dataset,
        name="Chỉ chi nhánh HN",
        kind="row",
        condition_expr="branch_code = 'HN1'",
        applies_to=json.dumps({"user_ids": [str(world.users["reviewer"])]}),
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=world.users["reviewer"],
    )
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        reported = await api.post(
            f"/v1/answers/{answer}/feedback",
            headers=as_(world, "asker"),
            json={"rating": "wrong", "error_kind": "wrong_number", "expected_value": "9,8 tỷ"},
        )
        assert reported.status_code == 201, reported.text
    [request] = [
        p for e, _, p in events(seed, "qa", reported.json()["id"]) if e == "hitl.requested"
    ]
    assert request["assignee_id"] is None and request["assignee_capability"] == "admin_data"
    assert set(request["excluded_approver_ids"]) == {
        str(world.users["asker"]),
        str(world.users["reviewer"]),
    }


@pytest.mark.req("AC-01-05-03")
async def test_three_thumbs_down_open_one_review(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        ids = []
        for who in ("asker", "voter1", "asker", "voter2", "reviewer"):
            vote = await api.post(
                f"/v1/answers/{answer}/feedback", headers=as_(world, who), json={"rating": "down"}
            )
            assert vote.status_code == 201, vote.text
            ids.append(vote.json()["id"])
    reported = [i for i in ids if events(seed, "qa", i)]
    # The third distinct voter (voter2) opens the review; a repeat or a fourth voter does not.
    assert reported == [ids[3]]
    # The two events of one transaction order only by millisecond.
    [trigger] = [p["trigger"] for e, _, p in events(seed, "qa", ids[3]) if e == "feedback.reported"]
    assert trigger == "down_votes"


async def _vote(
    api: httpx.AsyncClient, world: World, answer: uuid.UUID, who: str, **body: object
) -> str:
    vote = await api.post(f"/v1/answers/{answer}/feedback", headers=as_(world, who), json=body)
    assert vote.status_code == 201, vote.text
    return str(vote.json()["id"])


async def _read(api: httpx.AsyncClient, world: World, answer: uuid.UUID, who: str) -> dict:
    got = await api.get(f"/v1/answers/{answer}", headers=as_(world, who))
    assert got.status_code == 200, got.text
    return dict(got.json())


def _status(seed: Seed, feedback: str) -> str:
    [[status]] = sql(seed, "SELECT status FROM qa.feedback WHERE id = %s", feedback)
    return str(status)


def decided_in_inbox(seed: Seed, world: World, feedback: str, status: str) -> None:
    """What worker_agent/feedback_reviews.py does once the feedback's inbox request is decided."""
    sql(
        seed,
        "UPDATE qa.feedback SET status = %s, decided_at = now(), reviewer_id = %s WHERE id = %s",
        status,
        world.users["reviewer"],
        feedback,
    )


def _reports(seed: Seed, ids: list[str]) -> list[str]:
    return [i for i in ids for e, _, _ in events(seed, "qa", i) if e == "feedback.reported"]


async def test_a_new_vote_supersedes_the_old_one(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        up = await _vote(api, world, answer, "asker", rating="up")
        down = await _vote(api, world, answer, "asker", rating="down")
        mine = (await _read(api, world, answer, "asker"))["my_feedback"]
    assert _status(seed, up) == "superseded" and _status(seed, down) == "open"
    assert mine["id"] == down and mine["rating"] == "down" and mine["status"] == "open"


async def test_a_report_is_never_superseded(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        wrong = await _vote(api, world, answer, "asker", rating="wrong", error_kind="wrong_number")
        await _vote(api, world, answer, "asker", rating="up")
        view = await _read(api, world, answer, "asker")
    assert _status(seed, wrong) == "in_review"
    assert view["my_feedback"]["rating"] == "up" and view["under_review"] is True


async def test_a_decided_vote_is_never_superseded(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        down = await _vote(api, world, answer, "asker", rating="down")
        # No review step by hand: a feedback is in review only when it opened one.
        started = await api.patch(
            f"/v1/feedback/{down}", headers=as_(world, "reviewer"), json={"status": "in_review"}
        )
        assert started.status_code == 409 and started.json()["code"] == "invalid_state"
        confirmed = await api.patch(
            f"/v1/feedback/{down}", headers=as_(world, "reviewer"), json={"status": "confirmed"}
        )
        assert confirmed.status_code == 200, confirmed.text
        await _vote(api, world, answer, "asker", rating="up")
    assert _status(seed, down) == "confirmed"


async def test_switching_away_from_down_leaves_the_count(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        ids = [
            await _vote(api, world, answer, "asker", rating="down"),
            await _vote(api, world, answer, "voter1", rating="down"),
            await _vote(api, world, answer, "asker", rating="up"),
            await _vote(api, world, answer, "voter2", rating="down"),
        ]
        assert _reports(seed, ids) == []
        fourth = await _vote(api, world, answer, "auditor", rating="down")
    [(_, _, payload)] = [e for e in events(seed, "qa", fourth) if e[0] == "feedback.reported"]
    assert _reports(seed, ids) == [] and payload["trigger"] == "down_votes"


async def test_down_up_down_counts_once(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        ids = [
            await _vote(api, world, answer, who, rating=rating)
            for who, rating in (
                ("asker", "down"),
                ("asker", "up"),
                ("asker", "down"),
                ("voter1", "down"),
                ("voter2", "down"),
                # Thumbs-down again on the same answer is no new voter.
                ("asker", "down"),
            )
        ]
        view = await _read(api, world, answer, "voter1")
    assert len(_reports(seed, ids)) == 1 and view["under_review"] is True
    [[current]] = sql(
        seed,
        "SELECT count(*) FROM qa.feedback WHERE answer_id = %s AND user_id = %s"
        " AND rating = 'down' AND status <> 'superseded'",
        answer,
        world.users["asker"],
    )
    assert current == 1


async def test_under_review_ignores_superseded(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        # The reviewer's down, superseded by an up, is no decided down.
        for who, rating in (
            ("reviewer", "down"),
            ("reviewer", "up"),
            ("asker", "down"),
            ("voter1", "down"),
            ("voter2", "down"),
        ):
            await _vote(api, world, answer, who, rating=rating)
        assert (await _read(api, world, answer, "asker"))["under_review"] is True


async def test_the_vote_that_opened_a_review_stays_for_the_reviewer(
    world: World, seed: Seed
) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        for who in ("asker", "voter1"):
            await _vote(api, world, answer, who, rating="down")
        third = await _vote(api, world, answer, "voter2", rating="down")
        assert _status(seed, third) == "in_review"
        await _vote(api, world, answer, "voter2", rating="up")
        view = await _read(api, world, answer, "voter2")
        assert _status(seed, third) == "in_review"
        assert view["my_feedback"]["rating"] == "up" and view["under_review"] is True
        decided_in_inbox(seed, world, third, "confirmed")
        assert (await _read(api, world, answer, "voter2"))["under_review"] is False


async def test_a_second_round_of_down_votes_does_not_open_a_second_review(
    world: World, seed: Seed
) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        ids = [
            await _vote(api, world, answer, who, rating=rating)
            for who, rating in (
                ("asker", "down"),
                ("voter1", "down"),
                ("voter2", "down"),
                ("asker", "up"),
                ("auditor", "down"),
            )
        ]
    assert _reports(seed, ids) == [ids[2]]
    requests = [i for i in ids for e, _, _ in events(seed, "qa", i) if e == "hitl.requested"]
    assert requests == [ids[2]]


async def test_decided_downs_do_not_count_toward_a_new_round(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        ids = [await _vote(api, world, answer, who, rating="down") for who in ("asker", "voter1")]
        third = await _vote(api, world, answer, "voter2", rating="down")
        decided_in_inbox(seed, world, third, "rejected")
        # The rejected down and the one left open belong to the settled round.
        ids.append(await _vote(api, world, answer, "asker", rating="up"))
        fourth = await _vote(api, world, answer, "auditor", rating="down")
    assert _reports(seed, [*ids, third, fourth]) == [third]


async def test_review_request_names_its_subject(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        wrong = await _vote(api, world, answer, "asker", rating="wrong", error_kind="other")
    [request] = [p for e, _, p in events(seed, "qa", wrong) if e == "hitl.requested"]
    assert request["subject"] == {"kind": "feedback", "id": wrong}


async def test_a_second_report_waits_for_the_first(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        report = {"rating": "wrong", "error_kind": "wrong_number"}
        first = await _vote(api, world, answer, "asker", **report)
        await _vote(api, world, answer, "asker", rating="up")
        assert (await _read(api, world, answer, "asker"))["my_report_pending"] is True
        assert (await _read(api, world, answer, "voter1"))["my_report_pending"] is False
        again = await api.post(
            f"/v1/answers/{answer}/feedback", headers=as_(world, "asker"), json=report
        )
        assert again.status_code == 409 and again.json()["code"] == "invalid_state"
        # Someone else's report is theirs to send.
        await _vote(api, world, answer, "voter1", **report)
        decided_in_inbox(seed, world, first, "rejected")
        assert (await _read(api, world, answer, "asker"))["my_report_pending"] is False
        await _vote(api, world, answer, "asker", **report)


async def test_a_report_supersedes_my_open_vote(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        down = await _vote(api, world, answer, "asker", rating="down")
        theirs = await _vote(api, world, answer, "voter1", rating="down")
        await _vote(api, world, answer, "asker", rating="wrong", error_kind="other")
    assert _status(seed, down) == "superseded" and _status(seed, theirs) == "open"


async def test_my_feedback_is_only_mine(world: World, seed: Seed) -> None:
    # An answer is read by anyone of its Data Space (scope.answers_in), so voter1 reads asker's.
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        await _vote(api, world, answer, "asker", rating="up")
        assert (await _read(api, world, answer, "asker"))["my_feedback"]["rating"] == "up"
        assert (await _read(api, world, answer, "voter1"))["my_feedback"] is None


@pytest.mark.req("AC-01-05-06")
def _eval_set(seed: Seed, world: World, space: uuid.UUID) -> str:
    eval_set = uuid.uuid4()
    sql(
        seed,
        "INSERT INTO eval.eval_set (id, org_id, data_space_id, subject_type, name) "
        "VALUES (%s, %s, %s, 'context', 'Bộ câu hỏi chuẩn')",
        eval_set,
        world.org,
        space,
    )
    return str(eval_set)


@pytest.mark.req("AC-07-06-02")
async def test_only_confirmed_feedback_goes_to_eval_once(world: World, seed: Seed) -> None:
    eval_set = _eval_set(seed, world, world.space)
    elsewhere = _eval_set(seed, world, world.other_space)
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        created = await api.post(
            f"/v1/answers/{answer}/feedback",
            headers=as_(world, "asker"),
            json={"rating": "wrong", "error_kind": "wrong_period", "expected_value": "Quý 3"},
        )
        feedback = created.json()["id"]
        url = f"/v1/feedback/{feedback}:to-eval"
        early = await api.post(url, headers=as_(world, "reviewer"), json={"eval_set_id": eval_set})
        assert early.status_code == 409 and early.json()["code"] == "invalid_state"
        decided_in_inbox(seed, world, feedback, "confirmed")
        # Another Data Space's eval set would receive this Data Space's question and answer.
        crossed = await api.post(
            url, headers=as_(world, "reviewer"), json={"eval_set_id": elsewhere}
        )
        assert crossed.status_code == 422, crossed.text
        assert crossed.json()["code"] == "validation_failed"
        sent = await api.post(url, headers=as_(world, "reviewer"), json={"eval_set_id": eval_set})
        assert sent.status_code == 202, sent.text
        item = sent.json()["id"]
        assert sent.json()["eval_set_id"] == eval_set
        again = await api.post(url, headers=as_(world, "reviewer"), json={"eval_set_id": eval_set})
        assert again.status_code == 409
    [[stored]] = sql(seed, "SELECT eval_item_id FROM qa.feedback WHERE id = %s", feedback)
    assert str(stored) == item
    last = events(seed, "qa", feedback)[-1]
    assert last[0] == "feedback.sent_to_eval" and last[2]["eval_item_id"] == item


# --- exports ------------------------------------------------------------------------------------


@pytest.mark.req("AC-01-06-02", "AC-01-06-03", "AC-01-06-05")
async def test_exports_by_size_and_owner(world: World, seed: Seed) -> None:
    small, large, huge = (query_run(seed, world, row_count=n) for n in (2_000, 15_000, 2_000_000))
    async with api_for(world) as api:
        answers = {}
        for name, run in (("small", small), ("large", large), ("huge", huge)):
            answers[name], _ = await answered(
                api, seed, world, figures=[{"key": "F1", "query_run_id": str(run)}]
            )
        queued = await api.post(
            f"/v1/answers/{answers['small']}/exports",
            headers=as_(world, "asker"),
            json={"format": "xlsx"},
        )
        assert queued.status_code == 202, queued.text
        assert queued.json()["status"] == "queued"
        assert queued.headers["location"] == f"/v1/exports/{queued.json()['id']}"
        [(event, _, payload)] = events(seed, "qa", queued.json()["id"])
        assert event == "export_job.requested" and payload["row_count"] == 2_000

        waiting = await api.post(
            f"/v1/answers/{answers['large']}/exports",
            headers=as_(world, "asker"),
            json={"format": "csv"},
        )
        assert waiting.json()["status"] == "waiting_approval"
        detail = await api.post(
            f"/v1/answers/{answers['small']}/exports",
            headers=as_(world, "asker"),
            json={"format": "csv", "include_detail_rows": True},
        )
        assert detail.json()["status"] == "waiting_approval"

        refused = await api.post(
            f"/v1/answers/{answers['huge']}/exports",
            headers=as_(world, "asker"),
            json={"format": "csv"},
        )
        assert refused.status_code == 422 and refused.json()["code"] == "business_rule_violated"
        assert sql(seed, "SELECT 1 FROM qa.export_job WHERE answer_id = %s", answers["huge"]) == []

        export = queued.json()["id"]
        mine = await api.get(f"/v1/exports/{export}", headers=as_(world, "asker"))
        assert mine.status_code == 200, mine.text
        assert mine.json()["format"] == "xlsx" and "object_key" not in mine.json()
        theirs = await api.get(f"/v1/exports/{export}", headers=as_(world, "voter1"))
        assert theirs.status_code == 404
        sql(
            seed,
            "UPDATE qa.export_job SET status = 'ready', object_key = 'x', expires_at = now() - interval '1 hour'"
            " WHERE id = %s",
            export,
        )
        expired = await api.get(f"/v1/exports/{export}", headers=as_(world, "asker"))
        assert expired.status_code == 410 and expired.json()["code"] == "gone"


class _Files:
    def __init__(self) -> None:
        self.opened: list[str] = []

    async def open(self, key: str) -> AsyncIterator[bytes]:
        self.opened.append(key)

        async def chunks() -> AsyncIterator[bytes]:
            yield b"a,b\r\n1,2\r\n"

        return chunks()


@pytest.mark.req("AC-01-06-05")
async def test_a_ready_export_is_downloaded_through_the_api_by_its_requester_only_and_audited(
    world: World, seed: Seed
) -> None:
    run = query_run(seed, world, row_count=2_000)
    files = _Files()

    def downloads() -> list[dict[str, Any]]:
        return [
            e[2]
            for e in events(seed, "qa", export)
            if e[0] == "audit.requested" and e[2]["action"] == "export.downloaded"
        ]

    async with api_for(world, export_files=files) as api:
        answer, _ = await answered(
            api, seed, world, figures=[{"key": "F1", "query_run_id": str(run)}]
        )
        made = await api.post(
            f"/v1/answers/{answer}/exports", headers=as_(world, "asker"), json={"format": "csv"}
        )
        export = made.json()["id"]
        queued = await api.get(f"/v1/exports/{export}/file", headers=as_(world, "asker"))
        assert queued.status_code == 409 and files.opened == []

        key = f"{world.org}/{export}.csv"
        sql(
            seed,
            "UPDATE qa.export_job SET status = 'ready', object_key = %s,"
            " expires_at = now() + interval '1 day' WHERE id = %s",
            key,
            export,
        )
        ready = await api.get(f"/v1/exports/{export}", headers=as_(world, "asker"))
        assert ready.status_code == 200 and "download_url" not in ready.json()
        assert files.opened == [] and downloads() == []

        got = await api.get(f"/v1/exports/{export}/file", headers=as_(world, "asker"))
        assert got.status_code == 200, got.text
        assert got.content == b"a,b\r\n1,2\r\n"
        assert got.headers["content-type"].startswith("text/csv")
        assert got.headers["content-disposition"] == f'attachment; filename="{export}.csv"'
        assert files.opened == [key] and len(downloads()) == 1

        theirs = await api.get(f"/v1/exports/{export}/file", headers=as_(world, "voter1"))
        assert theirs.status_code == 404 and files.opened == [key]

        # A key outside the organisation is never opened, whatever the row holds.
        sql(
            seed,
            "UPDATE qa.export_job SET object_key = %s WHERE id = %s",
            f"{uuid.uuid4()}/x.csv",
            export,
        )
        foreign = await api.get(f"/v1/exports/{export}/file", headers=as_(world, "asker"))
        assert foreign.status_code == 404 and files.opened == [key] and len(downloads()) == 1


@pytest.mark.req("AC-01-06-05")
async def test_an_answers_exports_list_only_the_callers_own_without_links(
    world: World, seed: Seed
) -> None:
    small, large = (query_run(seed, world, row_count=n) for n in (2_000, 15_000))
    files = _Files()
    async with api_for(world, export_files=files) as api:
        answer, _ = await answered(
            api, seed, world, figures=[{"key": "F1", "query_run_id": str(small)}]
        )
        url = f"/v1/answers/{answer}/exports"
        made = {}
        for name in ("ready", "expired", "running"):
            made[name] = (
                await api.post(url, headers=as_(world, "asker"), json={"format": "xlsx"})
            ).json()["id"]
        theirs = await api.post(url, headers=as_(world, "voter1"), json={"format": "xlsx"})
        assert theirs.status_code == 202, theirs.text
        sql(
            seed,
            "UPDATE qa.export_job SET status = 'ready', object_key = %s,"
            " expires_at = now() + interval '1 day' WHERE id = %s",
            f"{world.org}/{made['ready']}.xlsx",
            made["ready"],
        )
        sql(
            seed,
            "UPDATE qa.export_job SET status = 'ready', object_key = 'x',"
            " expires_at = now() - interval '1 hour' WHERE id = %s",
            made["expired"],
        )
        sql(seed, "UPDATE qa.export_job SET status = 'running' WHERE id = %s", made["running"])
        big, _ = await answered(
            api, seed, world, figures=[{"key": "F1", "query_run_id": str(large)}]
        )
        waiting = await api.post(
            f"/v1/answers/{big}/exports", headers=as_(world, "asker"), json={"format": "xlsx"}
        )

        listed = await api.get(url, headers=as_(world, "asker"))
        assert listed.status_code == 200, listed.text
        items = listed.json()["items"]
        assert [i["id"] for i in items] == [made["running"], made["expired"], made["ready"]]
        status = {i["id"]: i["status"] for i in items}
        assert status == {
            made["running"]: "running",
            made["expired"]: "expired",
            made["ready"]: "ready",
        }
        # Listing opens no file: a download, audited, is GET /v1/exports/{id}/file.
        assert all("download_url" not in i for i in items) and files.opened == []

        pending = await api.get(f"/v1/answers/{big}/exports", headers=as_(world, "asker"))
        [held] = pending.json()["items"]
        assert held["id"] == waiting.json()["id"] and held["status"] == "waiting_approval"
        assert "download_url" not in held

        others = await api.get(url, headers=as_(world, "voter1"))
        assert [i["id"] for i in others.json()["items"]] == [theirs.json()["id"]]

        elsewhere = await api.get(url, headers=as_(world, "asker", world.other_space))
        assert elsewhere.status_code == 404


# --- receipts and replays -----------------------------------------------------------------------


def receipt(
    seed: Seed, world: World, answer: uuid.UUID, plan: uuid.UUID, *, retain_until: str | None = None
) -> tuple[uuid.UUID, str]:
    [[product]] = sql(seed, "SELECT data_product_id FROM qa.answer WHERE id = %s", answer)
    values: dict[str, object] = {
        "org_id": world.org,
        "answer_id": answer,
        "receipt_no": "BN-00000000-000000",
        "data_product_id": uuid.UUID(str(product)),
        "data_product_code": "GIA_XANG_DAU",
        "data_product_version": 3,
        "plan_id": plan,
        "answered_at": "2026-07-02T09:00:00Z",
        "knowledge_mode": "latest",
        "compiler_version": "semcomp 1.8.2",
        "runtime_version": "runtime 3.1",
    }
    if retain_until:
        values["retain_until"] = retain_until
    receipt_id = seed.row("qa.answer_receipt", **values)
    seed.row(
        "qa.answer_receipt_figure",
        org_id=world.org,
        receipt_id=receipt_id,
        figure_key="F1",
        label="Giá trần E5RON92",
        value="19730",
        unit="đ/lít",
        source_kind="query_run",
        query_run_id=uuid.uuid4(),
        compiled_sql_sha256="9f" * 32,
        freshness_state="fresh",
    )
    sql(seed, "UPDATE qa.answer_receipt SET sealed_at = now() WHERE id = %s", receipt_id)
    [[number]] = sql(seed, "SELECT receipt_no FROM qa.answer_receipt WHERE id = %s", receipt_id)
    return receipt_id, number


@pytest.mark.req("AC-01-07-01")
async def test_receipts_are_shown_sealed_and_verified(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, plan = await answered(api, seed, world, in_scope=True)
        receipt_id, number = receipt(seed, world, answer, plan)
        by_answer = await api.get(f"/v1/answers/{answer}/receipt", headers=as_(world, "voter1"))
        assert by_answer.status_code == 200, by_answer.text
        body = by_answer.json()
        assert body["receipt_no"] == number and body["figure_count"] == 1
        assert body["figures"][0]["value"] == "19730" and body["hash_match"] is None

        # An answer that sealed no receipt has none to show.
        unsealed, _ = await answered(api, seed, world)
        none = await api.get(f"/v1/answers/{unsealed}/receipt", headers=as_(world, "asker"))
        assert none.status_code == 404

        verified = await api.get(
            f"/v1/receipts/{number}", headers=as_(world, "asker"), params={"verify": "true"}
        )
        assert verified.status_code == 200, verified.text
        assert verified.json()["hash_match"] is True
        by_id = await api.get(f"/v1/receipts/{receipt_id}", headers=as_(world, "asker"))
        assert by_id.json()["id"] == str(receipt_id)
        elsewhere = await api.get(
            f"/v1/receipts/{number}", headers=as_(world, "asker", world.other_space)
        )
        assert elsewhere.status_code == 404

        # Tampering below the triggers (as the owner, replication role) breaks the seal.
        sql(
            seed,
            "SET session_replication_role = replica;"
            " UPDATE qa.answer_receipt_figure SET value = 19000 WHERE receipt_id = %s;"
            " SET session_replication_role = origin;",
            receipt_id,
        )
        tampered = await api.get(
            f"/v1/receipts/{number}", headers=as_(world, "asker"), params={"verify": "true"}
        )
        assert tampered.status_code == 409 and tampered.json()["code"] == "conflict"
    assert [e for e, _, _ in events(seed, "qa", receipt_id)] == ["qa.receipt.hash_mismatch"]


async def test_a_receipt_names_the_period_closes_its_filed_figures_were_read_from(
    world: World, seed: Seed
) -> None:
    async with api_for(world) as api:
        answer, plan = await answered(api, seed, world, in_scope=True)
        receipt_id, number = receipt(seed, world, answer, plan)
        assert (await api.get(f"/v1/answers/{answer}/receipt", headers=as_(world, "asker"))).json()[
            "filed_periods"
        ] == []

        close = seed.row(
            "period.period_close",
            org_id=world.org,
            data_space_id=world.space,
            period_label="2013-12",
            business_date=datetime.date(2013, 12, 31),
            version=2,
            status="filed",
            snapshot_hash="snap-2",
            closed_at=datetime.datetime(2014, 1, 5, tzinfo=datetime.UTC),
        )
        filed_run = seed.row(
            "query.query_run",
            org_id=world.org,
            data_space_id=world.space,
            caller_kind="question",
            caller_id=uuid.uuid4(),
            principal_id=world.users["asker"],
            route="period_snapshot",
            period_close_id=close,
            sql_generated="-- filed",
            sql_executed="-- filed",
            row_count=1,
            status="succeeded",
        )
        sql(
            seed,
            "SET session_replication_role = replica;"
            " UPDATE qa.answer_receipt_figure SET query_run_id = %s WHERE receipt_id = %s;"
            " SET session_replication_role = origin;",
            filed_run,
            receipt_id,
        )
        expected = [{"period_label": "2013-12", "business_date": "2013-12-31", "version": 2}]
        by_answer = await api.get(f"/v1/answers/{answer}/receipt", headers=as_(world, "voter1"))
        assert by_answer.json()["filed_periods"] == expected
        by_number = await api.get(f"/v1/receipts/{number}", headers=as_(world, "asker"))
        assert by_number.json()["filed_periods"] == expected


@pytest.mark.req("AC-01-07-02", "AC-01-07-06")
async def test_a_replay_is_recorded_for_the_worker(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, plan = await answered(api, seed, world, in_scope=True)
        _, number = receipt(seed, world, answer, plan)
        started = await api.post(
            f"/v1/receipts/{number}:replay",
            headers=as_(world, "voter1"),
            json={"mode": "figures", "reason": "Kiểm toán nội bộ"},
        )
        assert started.status_code == 202, started.text
        replay = started.json()["id"]
        assert started.headers["location"] == f"/v1/receipt-replays/{replay}"
        kinds = {e: p for e, _, p in events(seed, "qa", replay)}
        assert kinds["audit.requested"]["action"] == "receipt.replay"
        requested = kinds["receipt_replay.requested"]
        assert requested["knowledge_mode"] == "at" and requested["requested_by"] == str(
            world.users["voter1"]
        )
        assert "reason" not in requested

        got = await api.get(f"/v1/receipt-replays/{replay}", headers=as_(world, "voter1"))
        assert got.status_code == 200, got.text
        assert (
            got.json()["status"] == "running"
            and got.json()["compiler_version_used"] == "semcomp 1.8.2"
        )
        hidden = await api.get(
            f"/v1/receipt-replays/{replay}", headers=as_(world, "voter1", world.other_space)
        )
        assert hidden.status_code == 404

        # AC-01-07-06: the worker refused it for the caller's rights and kept no figure: 403,
        # and nothing of the receipt's numbers in the reply. The ask was audited above.
        sql(
            seed,
            "UPDATE qa.receipt_replay SET status = 'failed', cause_summary = 'policy_denied',"
            " finished_at = now() WHERE id = %s",
            replay,
        )
        denied = await api.get(f"/v1/receipt-replays/{replay}", headers=as_(world, "voter1"))
        assert denied.status_code == 403 and denied.json()["code"] == "policy_denied"
        assert "figure" not in denied.text and "value" not in denied.text

        old_answer, old_plan = await answered(api, seed, world, in_scope=True)
        _, old_number = receipt(seed, world, old_answer, old_plan, retain_until="2020-01-01")
        gone = await api.post(
            f"/v1/receipts/{old_number}:replay", headers=as_(world, "asker"), json={}
        )
        assert gone.status_code == 410 and gone.json()["code"] == "gone"


def _figure(key: str, trust: str) -> dict[str, object]:
    return {"key": key, "value": "1", "trust": trust, "display_state": "shown"}


async def test_ae_06_an_answer_says_how_far_it_can_be_trusted(world: World, seed: Seed) -> None:
    """The code the worker stored is served as it is; an answer older than v3_0045 has none and
    is read by the same rule (libs/contracts/v1/trust.py), so every answer carries one."""
    async with api_for(world) as api:
        stored, _ = await answered(
            api,
            seed,
            world,
            trust_code="DERIVED",
            envelope=jsonb(
                {
                    "version": 1,
                    "path": "agentic",
                    "trust_code": "DERIVED",
                    "figures": {"F1": "DERIVED"},
                    "blocks": [None, "DERIVED"],
                    "stopped": "budget_steps",
                }
            ),
        )
        old, _ = await answered(
            api,
            seed,
            world,
            figures=[
                _figure("F1", "Theo chỉ số chuẩn"),
                _figure("F2", "Khám phá (truy vấn do mô hình viết)"),
            ],
        )
        got = (await api.get(f"/v1/answers/{stored}", headers=as_(world, "asker"))).json()
        assert got["trust_code"] == "DERIVED"
        assert got["trust"]["path"] == "agentic" and got["trust"]["stopped"] == "budget_steps"
        got = (await api.get(f"/v1/answers/{old}", headers=as_(world, "asker"))).json()
        assert got["trust_code"] == "EXPLORATORY" and got["trust"]["path"] is None
        assert got["trust"]["figures"] == {"F1": "GOVERNED", "F2": "EXPLORATORY"}

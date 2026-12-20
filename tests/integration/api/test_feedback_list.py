"""The steward's list of a Data Space's feedback (GET /v1/feedback) and :to-eval's answer key,
against PostgreSQL 16 and the V3 grants."""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

import httpx
import pytest

from .conftest import Seed
from .test_qa_answers import _eval_set, _vote, answered, decided_in_inbox
from .test_qa_query import World, api_for, as_, ask, build, events, plan_for, sql

pytestmark = [pytest.mark.integration, pytest.mark.contract]


@pytest.fixture
def world(seed: Seed) -> World:
    return build(seed)


async def _list(
    api: httpx.AsyncClient, world: World, who: str = "reviewer", **params: object
) -> dict[str, Any]:
    got = await api.get("/v1/feedback", headers=as_(world, who), params=params)
    assert got.status_code == 200, got.text
    return got.json()


def _ids(page: dict[str, Any]) -> list[str]:
    return [row["id"] for row in page["items"]]


async def test_list_newest_first_with_keyset(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        ids = [await _vote(api, world, answer, who, rating="up") for who in ("asker", "voter1")]
        ids.append(await _vote(api, world, answer, "voter2", rating="down"))
        first = await _list(api, world, page_size=2)
        assert _ids(first) == [ids[2], ids[1]] and first["next_page_token"]
        second = await _list(api, world, page_size=2, page_token=first["next_page_token"])
        assert _ids(second) == [ids[0]] and second["next_page_token"] == ""
    row = second["items"][0]
    assert row["question"] == "Doanh thu tháng 9?"
    assert row["answer_summary"] == "Doanh thu 10 tỷ."
    assert row["reporter_name"] == "asker" and row["conversation_deleted"] is False
    assert first["counts"] == {"up": 2, "down": 1, "wrong": 0}


async def test_filters_and_counts(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        superseded = await _vote(api, world, answer, "asker", rating="up")
        down = await _vote(api, world, answer, "asker", rating="down")
        wrong = await _vote(api, world, answer, "voter1", rating="wrong", error_kind="wrong_period")
        old = await _vote(api, world, answer, "voter2", rating="up")
        sql(
            seed,
            "UPDATE qa.feedback SET created_at = now() - interval '30 days' WHERE id = %s",
            old,
        )
        cut = (datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=15)).isoformat()
        everything = await _list(api, world)
        assert _ids(everything) == [wrong, down, old]
        assert everything["counts"] == {"up": 1, "down": 1, "wrong": 1}
        by_rating = await _list(api, world, rating="down")
        # The counts ignore the rating filter: the bar still shows every rating.
        assert _ids(by_rating) == [down] and by_rating["counts"] == everything["counts"]
        in_review = await _list(api, world, status="in_review")
        assert _ids(in_review) == [wrong]
        assert in_review["counts"] == {"up": 0, "down": 0, "wrong": 1}
        either = await _list(api, world, status=["open", "in_review"])
        assert _ids(either) == [wrong, down, old]
        assert _ids(await _list(api, world, error_kind="wrong_period")) == [wrong]
        recent = await _list(api, world, **{"from": cut})
        assert _ids(recent) == [wrong, down]
        assert recent["counts"] == {"up": 0, "down": 1, "wrong": 1}
        assert _ids(await _list(api, world, to=cut)) == [old]
        refused = await api.get(
            "/v1/feedback", headers=as_(world, "reviewer"), params={"status": "superseded"}
        )
        assert refused.status_code == 422
    assert superseded not in _ids(everything)


async def test_one_feedback_by_id_whatever_its_age(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        old = await _vote(api, world, answer, "asker", rating="down")
        await _vote(api, world, answer, "voter1", rating="up")
        sql(
            seed,
            "UPDATE qa.feedback SET created_at = now() - interval '200 days' WHERE id = %s",
            old,
        )
        page = await _list(api, world, id=old)
        elsewhere = await api.get(
            "/v1/feedback",
            headers=as_(world, "reviewer", world.other_space),
            params={"id": old},
        )
    assert _ids(page) == [old]
    [row] = page["items"]
    assert row["numbers_hidden"] is False and row["has_receipt"] is False
    assert elsewhere.status_code == 200 and _ids(elsewhere.json()) == []


async def test_list_says_whether_the_answer_has_a_receipt(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, plan = await answered(api, seed, world)
        feedback = await _vote(api, world, answer, "asker", rating="down")
        assert (await _list(api, world, id=feedback))["items"][0]["has_receipt"] is False
        seed.row(
            "qa.answer_receipt",
            org_id=world.org,
            answer_id=answer,
            receipt_no="BN-00000000-000001",
            plan_id=plan,
            answered_at="2026-12-01T09:00:00Z",
            knowledge_mode="latest",
            compiler_version="semcomp 1.8.2",
            runtime_version="runtime 3.1",
        )
        # Shown only once sealed (BR-176).
        assert (await _list(api, world, id=feedback))["items"][0]["has_receipt"] is False
        sql(seed, "UPDATE qa.answer_receipt SET sealed_at = now() WHERE answer_id = %s", answer)
        assert (await _list(api, world, id=feedback))["items"][0]["has_receipt"] is True


async def test_list_needs_approve(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        got = await api.get("/v1/feedback", headers=as_(world, "asker"))
    assert got.status_code == 403, got.text


async def test_other_space_is_invisible(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        created = await api.post(
            "/v1/questions",
            headers=as_(world, "asker", world.other_space),
            json={"text": "Doanh thu tháng 9?"},
        )
        assert created.status_code == 202, created.text
        question = created.json()["id"]
        answer = seed.row(
            "qa.answer",
            org_id=world.org,
            question_id=uuid.UUID(question),
            plan_id=plan_for(seed, world, question),
            text="Doanh thu 10 tỷ.",
            figures="[]",
        )
        voted = await api.post(
            f"/v1/answers/{answer}/feedback",
            headers=as_(world, "asker", world.other_space),
            json={"rating": "wrong", "error_kind": "wrong_number"},
        )
        assert voted.status_code == 201, voted.text
        feedback = voted.json()["id"]
        assert _ids(await _list(api, world)) == []
        crossed = await api.patch(
            f"/v1/feedback/{feedback}",
            headers=as_(world, "reviewer"),
            json={"status": "confirmed"},
        )
        assert crossed.status_code == 404, crossed.text
        there = await api.get("/v1/feedback", headers=as_(world, "reviewer", world.other_space))
    assert _ids(there.json()) == [feedback]


def _mask_for_reviewer(seed: Seed, world: World) -> None:
    dataset = seed.row(
        "catalog.dataset",
        org_id=world.org,
        data_space_id=world.space,
        origin="derived",
        schema_name="silver",
        table_name=f"revenue_{world.tag}",
    )
    # The figure's column is masked for the steward by name.
    seed.row(
        "governance.access_policy",
        org_id=world.org,
        data_space_id=world.space,
        dataset_id=dataset,
        name="Che doanh thu",
        kind="mask",
        columns=["revenue"],
        mask_method="null",
        applies_to=json.dumps({"user_ids": [str(world.users["reviewer"])]}),
        status="active",
        simulated_at="2026-12-01T00:00:00Z",
    )


async def test_masked_answer_has_no_number_in_summary(world: World, seed: Seed) -> None:
    _mask_for_reviewer(seed, world)
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        await _vote(api, world, answer, "asker", rating="down")
        [row] = (await _list(api, world))["items"]
    assert row["answer_summary"] is not None and "10" not in row["answer_summary"]
    assert row["answer_summary"].startswith("Doanh thu")


async def test_masked_reader_sees_no_number_in_reporter_text(world: World, seed: Seed) -> None:
    _mask_for_reviewer(seed, world)
    async with api_for(world) as api:
        question = await ask(api, world, text="Doanh thu 12345 tháng 9?")
        answer = seed.row(
            "qa.answer",
            org_id=world.org,
            question_id=uuid.UUID(question["id"]),
            plan_id=plan_for(seed, world, question["id"]),
            text="Doanh thu 12345 tỷ.",
            figures="[]",
        )
        feedback = await _vote(
            api,
            world,
            answer,
            "asker",
            rating="wrong",
            error_kind="wrong_number",
            expected_value="12345",
            comment="Phải là 12345 mới đúng",
        )
        decided_in_inbox(seed, world, feedback, "rejected")
        sql(seed, "UPDATE qa.feedback SET reason = 'Số 12345 đã đúng' WHERE id = %s", feedback)
        [row] = (await _list(api, world))["items"]
    for field in ("question", "answer_summary", "expected_value", "comment", "reason"):
        assert "12345" not in row[field], field
    assert row["comment"].startswith("Phải là")
    # The panel then leaves the eval item's answer empty: :to-eval falls back to the raw value.
    assert row["numbers_hidden"] is True


async def test_deleted_conversation_still_listed(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        answer, _ = await answered(api, seed, world)
        feedback = await _vote(api, world, answer, "asker", rating="down")
        sql(
            seed,
            "UPDATE qa.conversation SET deleted_at = now() WHERE id ="
            " (SELECT q.conversation_id FROM qa.question q JOIN qa.answer a"
            " ON a.question_id = q.id WHERE a.id = %s)",
            answer,
        )
        [row] = (await _list(api, world))["items"]
    assert row["id"] == feedback and row["conversation_deleted"] is True


async def _confirmed(
    api: httpx.AsyncClient, seed: Seed, world: World, **report: object
) -> tuple[str, uuid.UUID]:
    answer, _ = await answered(api, seed, world)
    feedback = await _vote(
        api, world, answer, "asker", rating="wrong", error_kind="wrong_number", **report
    )
    decided_in_inbox(seed, world, feedback, "confirmed")
    return feedback, answer


async def test_to_eval_defaults_expected_to_reported_value(world: World, seed: Seed) -> None:
    eval_set = _eval_set(seed, world, world.space)
    async with api_for(world) as api:
        feedback, answer = await _confirmed(api, seed, world, expected_value="123")
        sent = await api.post(
            f"/v1/feedback/{feedback}:to-eval",
            headers=as_(world, "reviewer"),
            json={"eval_set_id": eval_set},
        )
        assert sent.status_code == 202, sent.text
    [(question, conversation)] = sql(
        seed,
        "SELECT q.id, q.conversation_id FROM qa.question q JOIN qa.answer a"
        " ON a.question_id = q.id WHERE a.id = %s",
        answer,
    )
    event, _, payload = events(seed, "qa", feedback)[-1]
    assert event == "feedback.sent_to_eval"
    assert payload["expected"] == "123" and payload["expected_action"] == "answer"
    assert payload["question_id"] == str(question)
    assert payload["conversation_id"] == str(conversation)


async def test_to_eval_takes_the_reviewers_answer_key(world: World, seed: Seed) -> None:
    eval_set = _eval_set(seed, world, world.space)
    async with api_for(world) as api:
        feedback, _ = await _confirmed(api, seed, world, expected_value="123")
        sent = await api.post(
            f"/v1/feedback/{feedback}:to-eval",
            headers=as_(world, "reviewer"),
            json={
                "eval_set_id": eval_set,
                "expected": {"value": "9,8 tỷ"},
                "expected_action": "clarify",
            },
        )
        assert sent.status_code == 202, sent.text
    payload = events(seed, "qa", feedback)[-1][2]
    assert payload["expected"] == {"value": "9,8 tỷ"}
    assert payload["expected_action"] == "clarify"


async def test_to_eval_without_any_expected_is_422(world: World, seed: Seed) -> None:
    eval_set = _eval_set(seed, world, world.space)
    async with api_for(world) as api:
        feedback, _ = await _confirmed(api, seed, world)
        sent = await api.post(
            f"/v1/feedback/{feedback}:to-eval",
            headers=as_(world, "reviewer"),
            json={"eval_set_id": eval_set, "expected_action": "answer"},
        )
        assert sent.status_code == 422, sent.text
        assert sent.json()["code"] == "validation_failed"
        # A refusal needs no value: what the agent should do is the key.
        refusal = await api.post(
            f"/v1/feedback/{feedback}:to-eval",
            headers=as_(world, "reviewer"),
            json={"eval_set_id": eval_set, "expected_action": "refuse_permission"},
        )
        assert refusal.status_code == 202, refusal.text
    [[stored]] = sql(seed, "SELECT eval_item_id FROM qa.feedback WHERE id = %s", feedback)
    assert stored is not None


async def _own_report(api: httpx.AsyncClient, seed: Seed, world: World) -> str:
    answer, _ = await answered(api, seed, world)
    # A down, decided on the feedback: a report is decided in the inbox, where its reporter is
    # never an approver.
    return await _vote(
        api,
        world,
        answer,
        "reviewer",
        rating="down",
        error_kind="wrong_number",
        expected_value="1",
    )


async def test_the_reporter_does_not_decide_their_own_feedback(world: World, seed: Seed) -> None:
    eval_set = _eval_set(seed, world, world.space)
    async with api_for(world) as api:
        feedback = await _own_report(api, seed, world)
        decided = await api.patch(
            f"/v1/feedback/{feedback}", headers=as_(world, "reviewer"), json={"status": "confirmed"}
        )
        assert decided.status_code == 403, decided.text
        assert decided.json()["code"] == "forbidden"
        # Confirmed by someone else, the reporter still does not send it into an eval set.
        sql(
            seed,
            "UPDATE qa.feedback SET status = 'confirmed', decided_at = now(), reviewer_id = %s"
            " WHERE id = %s",
            world.users["auditor"],
            feedback,
        )
        sent = await api.post(
            f"/v1/feedback/{feedback}:to-eval",
            headers=as_(world, "reviewer"),
            json={"eval_set_id": eval_set},
        )
        assert sent.status_code == 403, sent.text
        assert sent.json()["code"] == "forbidden"
    [[eval_item]] = sql(seed, "SELECT eval_item_id FROM qa.feedback WHERE id = %s", feedback)
    assert eval_item is None


async def test_self_approval_lets_the_reporter_decide_and_is_audited(
    world: World, seed: Seed, self_approvals: Any
) -> None:
    seed.allow_self_approval(world.org)
    eval_set = _eval_set(seed, world, world.space)
    async with api_for(world) as api:
        feedback = await _own_report(api, seed, world)
        decided = await api.patch(
            f"/v1/feedback/{feedback}", headers=as_(world, "reviewer"), json={"status": "confirmed"}
        )
        assert decided.status_code == 200, decided.text
        sent = await api.post(
            f"/v1/feedback/{feedback}:to-eval",
            headers=as_(world, "reviewer"),
            json={"eval_set_id": eval_set},
        )
        assert sent.status_code == 202, sent.text
    assert self_approvals(world.org) == ["feedback.review", "feedback.to_eval"]

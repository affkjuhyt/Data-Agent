"""Conversation list and detail against PostgreSQL 16 and the V3 grants (UI-16)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from .conftest import Seed
from .test_qa_query import World, api_for, as_, ask, build, sql

pytestmark = [pytest.mark.integration, pytest.mark.contract]


@pytest.fixture
def world(seed: Seed) -> World:
    return build(seed)


async def listed(
    api: httpx.AsyncClient, world: World, who: str = "asker", **params: Any
) -> list[dict[str, Any]]:
    response = await api.get("/v1/conversations", headers=as_(world, who), params=params)
    assert response.status_code == 200, response.text
    return response.json()["items"]  # type: ignore[no-any-return]


def ids_of(items: list[dict[str, Any]]) -> list[str]:
    return [item["id"] for item in items]


async def test_conversations_are_mine_filtered_and_paged(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        mine = [await ask(api, world, text=f"Câu {i}") for i in range(3)]
        await ask(api, world, who="voter1")
        sql(
            seed,
            "UPDATE qa.conversation SET title = 'Nợ xấu theo vùng' WHERE id = %s",
            mine[0]["conversation_id"],
        )
        first = await api.get(
            "/v1/conversations", headers=as_(world, "asker"), params={"page_size": 2}
        )
        assert first.status_code == 200, first.text
        page = first.json()
        assert len(page["items"]) == 2 and page["next_page_token"]
        second = await api.get(
            "/v1/conversations",
            headers=as_(world, "asker"),
            params={"page_size": 2, "page_token": page["next_page_token"]},
        )
        ids = [c["id"] for c in page["items"] + second.json()["items"]]
        assert sorted(ids) == sorted(q["conversation_id"] for q in mine)
        assert second.json()["next_page_token"] == ""

        found = await api.get(
            "/v1/conversations", headers=as_(world, "asker"), params={"q": "nợ xấu"}
        )
        assert [c["id"] for c in found.json()["items"]] == [mine[0]["conversation_id"]]
        future = await api.get(
            "/v1/conversations",
            headers=as_(world, "asker"),
            params={"from": "2100-01-01T00:00:00Z"},
        )
        assert future.json()["items"] == []
        other_space = await api.get(
            "/v1/conversations", headers=as_(world, "asker", world.other_space)
        )
        assert other_space.json()["items"] == []


async def test_a_conversation_is_titled_by_its_first_question(world: World) -> None:
    async with api_for(world) as api:
        first = await ask(api, world, text="  Doanh thu\n tháng 9   theo vùng?  ")
        await ask(api, world, text="còn tháng 8 thì sao?", parent_question_id=first["id"])
        long = await ask(api, world, text="Tỷ lệ nợ xấu " + "của các chi nhánh miền Bắc " * 6)

        def title(question: dict[str, Any]) -> str:
            return next(
                c["title"] for c in listed.json()["items"] if c["id"] == question["conversation_id"]
            )

        listed = await api.get("/v1/conversations", headers=as_(world, "asker"))
        # Whitespace folded; a follow-up does not rename it.
        assert title(first) == "Doanh thu tháng 9 theo vùng?"
        # Cut at a word, at most 80 characters with the ellipsis.
        cut = title(long)
        assert cut.endswith("…") and len(cut) <= 80, cut
        assert ("Tỷ lệ nợ xấu " + "của các chi nhánh miền Bắc " * 6).startswith(cut[:-1]), cut
        assert not cut[:-1].endswith(" ")


async def test_conversation_detail_lists_turns_in_seq(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        first = await ask(api, world, text="Câu đầu")
        second = await ask(
            api,
            world,
            text="Câu tiếp",
            conversation_id=first["conversation_id"],
        )
        assert first["conversation_id"] == second["conversation_id"]
        detail = await api.get(
            f"/v1/conversations/{first['conversation_id']}",
            headers=as_(world, "asker"),
        )
        assert detail.status_code == 200, detail.text
        body = detail.json()
        assert body["id"] == first["conversation_id"]
        assert [t["seq"] for t in body["turns"]] == [1, 2]
        assert [t["question_id"] for t in body["turns"]] == [
            first["question_id"],
            second["question_id"],
        ]
        assert body["turns"][0]["text"] == "Câu đầu"
        assert body["turns"][1]["text"] == "Câu tiếp"
        # ask() leaves questions received unless the worker answers; answer_id stays null.
        assert all(t["answer_id"] is None for t in body["turns"])

        missing = await api.get(
            f"/v1/conversations/{uuid.uuid4()}",
            headers=as_(world, "asker"),
        )
        assert missing.status_code == 404
        other = await api.get(
            f"/v1/conversations/{first['conversation_id']}",
            headers=as_(world, "voter1"),
        )
        assert other.status_code == 404
        other_space = await api.get(
            f"/v1/conversations/{first['conversation_id']}",
            headers=as_(world, "asker", world.other_space),
        )
        assert other_space.status_code == 404


async def two_conversations(api: httpx.AsyncClient, world: World) -> tuple[str, str]:
    first = await ask(api, world, text="Câu A")
    second = await ask(api, world, text="Câu B")
    return first["conversation_id"], second["conversation_id"]


async def test_renaming_does_not_move_a_conversation(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        a, b = await two_conversations(api, world)
        sql(
            seed,
            "UPDATE qa.conversation SET title = 'Đổi tên', updated_at = now() WHERE id = %s",
            a,
        )
        assert ids_of(await listed(api, world)) == [b, a]


async def test_pinned_filters_both_ways(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        a, b = await two_conversations(api, world)
        sql(seed, "UPDATE qa.conversation SET pinned_at = now() WHERE id = %s", a)
        pinned = await listed(api, world, pinned="true")
        assert ids_of(pinned) == [a] and pinned[0]["pinned_at"] is not None
        assert ids_of(await listed(api, world, pinned="false")) == [b]


async def test_state_deleted_lists_only_deleted(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        a, b = await two_conversations(api, world)
        sql(seed, "UPDATE qa.conversation SET deleted_at = now() WHERE id = %s", a)
        assert ids_of(await listed(api, world)) == [b]
        gone = await listed(api, world, state="deleted")
        assert ids_of(gone) == [a] and gone[0]["deleted_at"] is not None


async def test_api_channel_is_left_out_unless_asked(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        a, b = await two_conversations(api, world)
        sql(seed, "UPDATE qa.conversation SET channel = 'api' WHERE id = %s", a)
        assert ids_of(await listed(api, world)) == [b]
        assert ids_of(await listed(api, world, channel="api")) == [a]
        assert ids_of(await listed(api, world, channel=["web", "api"])) == [b, a]


async def test_q_matches_question_text(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        first = await ask(api, world, text="Câu đầu")
        await ask(api, world, text="doanh thu miền Bắc", conversation_id=first["conversation_id"])
        await ask(api, world, text="Câu khác")
        sql(
            seed,
            "UPDATE qa.conversation SET title = 'Câu đầu' WHERE id = %s",
            first["conversation_id"],
        )
        assert ids_of(await listed(api, world, q="miền bắc")) == [first["conversation_id"]]


async def test_q_is_literal(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        a, b = await two_conversations(api, world)
        sql(seed, "UPDATE qa.conversation SET title = %s WHERE id = %s", "Tăng 50% doanh thu", a)
        sql(seed, "UPDATE qa.conversation SET title = %s WHERE id = %s", "Tăng 50 doanh thu", b)
        assert ids_of(await listed(api, world, q="50%")) == [a]


async def test_question_count_and_running(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        first = await ask(api, world, text="Một")
        conversation = first["conversation_id"]
        second = await ask(api, world, text="Hai", conversation_id=conversation)
        await ask(api, world, text="Ba", conversation_id=conversation)
        sql(
            seed,
            "UPDATE qa.question SET status = 'answered' WHERE conversation_id = %s",
            conversation,
        )
        sql(seed, "UPDATE qa.question SET status = 'running' WHERE id = %s", second["question_id"])
        row = (await listed(api, world))[0]
        assert (row["question_count"], row["running"]) == (3, True)
        sql(
            seed,
            "UPDATE qa.question SET received_at = now() - interval '2 hours' WHERE id = %s",
            second["question_id"],
        )
        assert (await listed(api, world))[0]["running"] is False
        sql(
            seed,
            "UPDATE qa.question SET status = 'clarifying', received_at = now() WHERE id = %s",
            second["question_id"],
        )
        assert (await listed(api, world))[0]["running"] is False


async def test_another_persons_conversation_is_never_listed(world: World, seed: Seed) -> None:
    async with api_for(world) as api:
        other = (await ask(api, world, who="voter1", text="Nợ xấu"))["conversation_id"]
        sql(seed, "UPDATE qa.conversation SET pinned_at = now() WHERE id = %s", other)
        for params in (
            {},
            {"pinned": "true"},
            {"pinned": "false"},
            {"channel": "api"},
            {"q": "nợ xấu"},
            {"state": "deleted"},
        ):
            assert other not in ids_of(await listed(api, world, **params)), params
        sql(seed, "UPDATE qa.conversation SET deleted_at = now() WHERE id = %s", other)
        assert other not in ids_of(await listed(api, world, state="deleted"))

"""RG-07: one standalone sentence is what document retrieval searches."""

from __future__ import annotations

import datetime
import uuid

import pytest

from libs.language.rank import choose
from services.worker_agent.agentic.tools.base import ToolContext
from services.worker_agent.agentic.tools.documents import SearchDocuments, SearchDocumentsArgs
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.documents.retrieval_query import retrieval_query
from services.worker_agent.llm import ModelUnavailable, Reply

pytestmark = [pytest.mark.unit]


class _Model:
    def __init__(self, content: str, *, fail: bool = False) -> None:
        self.content = content
        self.fail = fail
        self.user = ""

    async def json_chat(
        self, role: str, system: str, user: str, output: type, **_: object
    ) -> Reply:
        self.user = user
        if self.fail:
            raise ModelUnavailable("down")
        return Reply(output(query=self.content), "planner", 4, 1)


async def test_a_follow_up_becomes_one_sentence_carrying_the_conversation() -> None:
    model = _Model("lãi suất cho vay năm 2013\nđây là giải thích")
    got = await retrieval_query(
        model,
        question="cái đó là bao nhiêu",
        history="Người dùng: lãi suất cho vay",
        slots="metric: lãi suất",
    )
    assert got.query == "lãi suất cho vay năm 2013"
    assert "cái đó là bao nhiêu" in model.user
    assert "lãi suất cho vay" in model.user
    assert "metric: lãi suất" in model.user
    assert got.tokens == 4


async def test_a_down_model_searches_the_question_as_asked() -> None:
    got = await retrieval_query(_Model("", fail=True), question="lãi suất cho vay")
    assert got.query == "lãi suất cho vay"
    assert got.model is None


async def test_an_empty_rewrite_is_the_question() -> None:
    got = await retrieval_query(_Model("   "), question="lãi suất cho vay")
    assert got.query == "lãi suất cho vay"


def test_the_reranker_drops_what_fused_first_and_keeps_what_it_scores() -> None:
    # "a" wins reciprocal rank and shares no words the reranker will stand behind.
    chosen = choose(
        ["a", "b"],
        reranked=[0.05, 0.9],
        covered=[1.0, 0.0],
        overlaps=[1.0, 0.0],
        fused={"a": 0.9, "b": 0.1},
        dense={"a": 0.9, "b": 0.2},
    )
    assert [item for item, _ in chosen] == ["b"]


def test_without_a_reranker_a_passage_needs_the_words_or_a_close_neighbour() -> None:
    chosen = choose(
        ["a", "b"],
        reranked=None,
        covered=[0.0, 0.0],
        overlaps=[0.0, 1.0],
        fused={"a": 0.5, "b": 0.1},
        dense={"a": 0.1, "b": 0.1},
    )
    assert [item for item, _ in chosen] == ["b"]


class _Session:
    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_: object) -> bool:
        return False


async def test_search_documents_retrieves_the_rewritten_sentence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, str] = {}

    async def fake_retrieve(session: object, services: object, **kwargs: object) -> list[object]:
        seen["question"] = str(kwargs["question"])
        return []

    monkeypatch.setattr("services.worker_agent.agentic.tools.documents.retrieve", fake_retrieve)
    monkeypatch.setattr(
        "services.worker_agent.agentic.tools.documents.scoped_session",
        lambda *_a, **_k: _Session(),
    )
    model = _Model("lãi suất cho vay")
    ctx = ToolContext(
        org_id=uuid.uuid4(),
        space_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        question_id=uuid.uuid4(),
        question="cái đó là gì",
        today=datetime.date(2026, 12, 13),
        as_of=None,
        purpose=None,
        layer=None,  # type: ignore[arg-type]
        model=model,
        ws=Workspace(),
        history="Người dùng: lãi suất cho vay",
    )
    result = await SearchDocuments().run(ctx, SearchDocumentsArgs(query="cái đó là gì"))
    assert seen["question"] == "lãi suất cho vay"
    assert "Người dùng: lãi suất cho vay" in model.user
    assert result.ok is False
    assert ctx.models == [{"task": "retrieval_query", "model_name": "planner", "tokens": 4}]


def test_the_pool_widens_only_when_a_reranker_will_order_it() -> None:
    # DI-29: a wide over-fetch is worth it only when the cross-encoder reranks the pool.
    from services.worker_agent.documents.retrieve import POOL, RERANK_POOL, _fetch_size

    assert RERANK_POOL > POOL
    assert _fetch_size(reranks=True) == RERANK_POOL
    assert _fetch_size(reranks=False) == POOL

"""The router (router.py, AE-01 as decided on 25/11/2026): every question goes to the agent; code
no longer reads it to choose. Only the policy (ASK_ENGINE) and the explicit flags (DEEP,
INVESTIGATION) label the route."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from services.worker_agent import router
from services.worker_agent.events import Event

pytestmark = [pytest.mark.unit]


@pytest.mark.parametrize(
    ("value", "policy"),
    [
        (None, "router"),
        ("router", "router"),
        ("AGENTIC", "agentic"),
        ("governed", "governed"),
        ("x", "router"),
    ],
)
def test_ask_engine_picks_the_policy(
    monkeypatch: pytest.MonkeyPatch, value: str | None, policy: str
) -> None:
    if value is None:
        monkeypatch.delenv("ASK_ENGINE", raising=False)
    else:
        monkeypatch.setenv("ASK_ENGINE", value)
    assert router.engine() == policy


async def test_the_rollback_policy_routes_without_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    event = Event(uuid.uuid4(), uuid.uuid4(), "question.received", "question", uuid.uuid4(), {})
    monkeypatch.setenv("ASK_ENGINE", "governed")
    assert await router.decide(event, uuid.uuid4()) == router.Route("governed", "ENGINE_GOVERNED")


class _Session:
    def __init__(self, question: Any, conversation: Any) -> None:
        self.rows = {"Question": question, "Conversation": conversation}

    async def get(self, model: Any, _id: Any) -> Any:
        return self.rows.get(model.__name__)

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None


def _world(
    monkeypatch: pytest.MonkeyPatch,
    *,
    text: str,
    allowed: bool = True,
    prepared: Any = None,
    purpose: str | None = None,
) -> None:
    question = SimpleNamespace(conversation_id=uuid.uuid4(), text=text, purpose=purpose)
    conversation = SimpleNamespace(data_space_id=uuid.uuid4(), user_id=uuid.uuid4())
    monkeypatch.setattr(router, "scoped_session", lambda *_a: _Session(question, conversation))

    async def can_ask(*_a: Any, **_k: Any) -> bool:
        return allowed

    async def plan_of(*_a: Any) -> Any:
        return prepared

    monkeypatch.setattr(router, "can_ask_data_space", can_ask)
    monkeypatch.setattr(router.investigation, "prepared", plan_of)


@pytest.mark.parametrize(
    "text",
    [
        # What the rules used to keep governed (a certified metric, a follow-up, an ambiguous
        # name) and what they sent to the agent (a why, an overview, a listing, out of scope):
        # every one is the agent's now.
        "Doanh thu năm 2013",
        "Còn năm 2012 thì sao?",
        "Lãi gộp năm 2013",
        "Vì sao doanh thu năm 2013 giảm?",
        "Các dữ liệu ở đây là về gì?",
        "Có những nhóm sản phẩm nào?",
        "Giá cổ phiếu của công ty hôm nay",
    ],
)
async def test_every_question_goes_to_the_agent(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.delenv("ASK_ENGINE", raising=False)
    _world(monkeypatch, text=text)
    event = Event(uuid.uuid4(), uuid.uuid4(), "question.received", "question", uuid.uuid4(), {})
    assert await router.decide(event, uuid.uuid4()) == router.Route("agentic", "AGENT")


async def test_the_explicit_flags_are_engine_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASK_ENGINE", raising=False)
    deep = Event(
        uuid.uuid4(), uuid.uuid4(), "question.received", "question", uuid.uuid4(), {"depth": "deep"}
    )
    _world(monkeypatch, text="Doanh thu năm 2013")
    assert (await router.decide(deep, uuid.uuid4())).reason == "DEEP"
    _world(monkeypatch, text="Doanh thu năm 2013", prepared=object())
    event = Event(uuid.uuid4(), uuid.uuid4(), "question.received", "question", uuid.uuid4(), {})
    assert await router.decide(event, uuid.uuid4()) == router.Route("agentic", "INVESTIGATION")
    # An asker who may not ask is labelled before any alert plan is read; the agent refuses.
    _world(monkeypatch, text="Doanh thu năm 2013", allowed=False, prepared=object())
    assert await router.decide(event, uuid.uuid4()) == router.Route("agentic", "FORBIDDEN")

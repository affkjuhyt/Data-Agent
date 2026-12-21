"""The turn mode (turn_mode.py, AE-01 as decided on 25/11/2026): every question goes to the agent; code
no longer reads it to choose, and since wave 2 there is no other engine (no ASK_ENGINE). Only the
explicit flags (DEEP, INVESTIGATION, EDITED, SCOPED) label the route."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import turn_mode

pytestmark = [pytest.mark.unit]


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
    answer_depth: str = "fast",
    agent_id: uuid.UUID | None = None,
) -> None:
    question = SimpleNamespace(
        conversation_id=uuid.uuid4(),
        text=text,
        purpose=None,
        answer_depth=answer_depth,
        agent_id=agent_id,
    )
    conversation = SimpleNamespace(data_space_id=uuid.uuid4(), user_id=uuid.uuid4())
    monkeypatch.setattr(turn_mode, "scoped_session", lambda *_a: _Session(question, conversation))

    async def can_ask(*_a: Any, **_k: Any) -> bool:
        return allowed

    async def plan_of(*_a: Any) -> Any:
        return prepared

    monkeypatch.setattr(turn_mode, "can_ask_data_space", can_ask)
    monkeypatch.setattr(turn_mode.investigation, "prepared", plan_of)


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
    _world(monkeypatch, text=text)
    event = Event(uuid.uuid4(), uuid.uuid4(), "question.received", "question", uuid.uuid4(), {})
    assert await turn_mode.decide(event, uuid.uuid4()) == turn_mode.TurnMode("agentic", "AGENT")


async def test_the_explicit_flags_are_engine_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    event = Event(uuid.uuid4(), uuid.uuid4(), "question.received", "question", uuid.uuid4(), {})
    _world(monkeypatch, text="Doanh thu năm 2013", answer_depth="careful")
    assert (await turn_mode.decide(event, uuid.uuid4())).reason == "DEEP"
    _world(monkeypatch, text="Doanh thu năm 2013", prepared=object())
    assert await turn_mode.decide(event, uuid.uuid4()) == turn_mode.TurnMode(
        "agentic", "INVESTIGATION"
    )
    # An asker who may not ask is labelled before any alert plan is read; the agent refuses.
    _world(monkeypatch, text="Doanh thu năm 2013", allowed=False, prepared=object())
    assert await turn_mode.decide(event, uuid.uuid4()) == turn_mode.TurnMode("agentic", "FORBIDDEN")


async def test_an_edited_plan_and_a_scoped_eval_run_are_labelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _world(monkeypatch, text="Doanh thu năm 2013")
    plain = Event(uuid.uuid4(), uuid.uuid4(), "question.received", "question", uuid.uuid4(), {})
    assert (await turn_mode.decide(plain, uuid.uuid4(), edited=True)).reason == "EDITED"
    scoped = Event(
        uuid.uuid4(),
        uuid.uuid4(),
        "question.received",
        "question",
        uuid.uuid4(),
        {"data_scope": {"metrics": ["DOANH_THU"]}},
    )
    assert await turn_mode.decide(scoped, uuid.uuid4()) == turn_mode.TurnMode("agentic", "SCOPED")


async def test_a_question_asked_of_an_agent_is_scoped(monkeypatch: pytest.MonkeyPatch) -> None:
    _world(monkeypatch, text="Doanh thu năm 2013", agent_id=uuid.uuid4())
    plain = Event(uuid.uuid4(), uuid.uuid4(), "question.received", "question", uuid.uuid4(), {})
    assert await turn_mode.decide(plain, uuid.uuid4()) == turn_mode.TurnMode("agentic", "SCOPED")

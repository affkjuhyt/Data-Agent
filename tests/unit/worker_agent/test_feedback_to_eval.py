"""feedback.sent_to_eval: a confirmed report becomes the item :to-eval reserved
(worker_agent/feedback_to_eval.py), against fake sessions; the end-to-end run against PostgreSQL
is tests/integration/worker_agent/test_feedback_reviews.py."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from libs.dataagent_db.models import eval as evaluation
from libs.dataagent_db.models import qa
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import eval_runs, feedback_to_eval

pytestmark = [pytest.mark.unit]

ORG = uuid.uuid4()
FEEDBACK = uuid.uuid4()
ITEM = uuid.uuid4()
EVAL_SET = uuid.uuid4()
QUESTION = uuid.uuid4()
CONVERSATION = uuid.uuid4()
STEWARD = uuid.uuid4()


class _Session:
    """What the handler asks of a session: get() by model and id, scalars() of earlier turns,
    add() of the item."""

    def __init__(self, store: dict[Any, Any], earlier: list[str]) -> None:
        self._store = store
        self._earlier = earlier

    async def get(self, model: Any, key: uuid.UUID) -> Any:
        return self._store.get((model, key))

    async def scalars(self, _stmt: Any) -> Any:
        return SimpleNamespace(all=lambda: list(self._earlier))

    def add(self, row: Any) -> None:
        self._store[(type(row), row.id)] = row


@pytest.fixture
def db(monkeypatch: pytest.MonkeyPatch) -> dict[Any, Any]:
    store: dict[Any, Any] = {
        (evaluation.EvalSet, EVAL_SET): SimpleNamespace(id=EVAL_SET, status="active"),
        (qa.Question, QUESTION): SimpleNamespace(
            id=QUESTION, conversation_id=CONVERSATION, seq=3, text="Còn tháng 4 thì sao?"
        ),
    }
    roles: list[str] = []
    earlier = ["Doanh thu tháng 3/2024?", "Theo vùng?"]

    @asynccontextmanager
    async def session(role: str, org_id: uuid.UUID, user_id: uuid.UUID | None = None) -> Any:
        assert org_id == ORG
        roles.append(role)
        yield _Session(store, earlier)

    monkeypatch.setattr(feedback_to_eval, "scoped_session", session)
    store["roles"] = roles
    store["earlier"] = earlier
    return store


def _event(**payload: Any) -> Event:
    return Event(
        event_id=uuid.uuid4(),
        org_id=ORG,
        event_type="feedback.sent_to_eval",
        aggregate_type="feedback",
        aggregate_id=FEEDBACK,
        payload={
            "feedback_id": str(FEEDBACK),
            "eval_item_id": str(ITEM),
            "eval_set_id": str(EVAL_SET),
            "question_id": str(QUESTION),
            "conversation_id": str(CONVERSATION),
            "requested_by": str(STEWARD),
            "expected": "123",
            "expected_action": "answer",
            **payload,
        },
    )


def _items(db: dict[Any, Any]) -> list[evaluation.EvalItem]:
    return [
        row for key, row in db.items() if isinstance(key, tuple) and key[0] is evaluation.EvalItem
    ]


async def test_creates_the_reserved_item(db: dict[Any, Any]) -> None:
    await feedback_to_eval.to_eval(_event(expected_action="clarify"))
    [item] = _items(db)
    assert item.id == ITEM and item.eval_set_id == EVAL_SET and item.org_id == ORG
    assert (item.origin, item.origin_ref) == ("feedback", FEEDBACK)
    assert (item.status, item.verification_status) == ("active", "draft")
    assert item.expected == {"value": "123"} and item.expected_action == "clarify"
    assert item.created_by == STEWARD
    # The question is read as Hỏi đáp, the item written as Eval.
    assert db["roles"] == ["svc_qa", eval_runs.ROLE]


async def test_an_answer_key_already_an_object_is_kept(db: dict[Any, Any]) -> None:
    await feedback_to_eval.to_eval(_event(expected={"value": "9,8 tỷ", "unit": "VND"}))
    [item] = _items(db)
    assert item.expected == {"value": "9,8 tỷ", "unit": "VND"}


async def test_input_has_the_history(db: dict[Any, Any]) -> None:
    await feedback_to_eval.to_eval(_event())
    [item] = _items(db)
    assert item.input == {
        "question": "Còn tháng 4 thì sao?",
        "history": [
            {"role": "user", "text": "Doanh thu tháng 3/2024?"},
            {"role": "user", "text": "Theo vùng?"},
        ],
    }
    # The shape the eval run asks it in.
    assert eval_runs.history_turns(item) == ["Doanh thu tháng 3/2024?", "Theo vùng?"]
    assert eval_runs.question_text(item) == "Còn tháng 4 thì sao?"


async def test_history_keeps_the_last_turns(db: dict[Any, Any]) -> None:
    db["earlier"][:] = [f"Câu {n}?" for n in range(1, 10)]
    await feedback_to_eval.to_eval(_event())
    [item] = _items(db)
    kept = [f"Câu {n}?" for n in range(10 - feedback_to_eval.HISTORY_TURNS, 10)]
    assert eval_runs.history_turns(item) == kept


async def test_input_is_masked(db: dict[Any, Any]) -> None:
    db[(qa.Question, QUESTION)].text = "Khách CCCD 001203004567 vay bao nhiêu?"
    await feedback_to_eval.to_eval(_event())
    [item] = _items(db)
    assert "001203004567" not in item.input["question"]


async def test_expected_is_masked(db: dict[Any, Any]) -> None:
    await feedback_to_eval.to_eval(
        _event(expected={"value": "123", "note": "khách 001203004567, a.b@vd.vn"})
    )
    [item] = _items(db)
    assert item.expected["value"] == "123"
    assert "001203004567" not in item.expected["note"] and "a.b@vd.vn" not in item.expected["note"]


async def test_replay_is_a_no_op(db: dict[Any, Any]) -> None:
    await feedback_to_eval.to_eval(_event())
    first = _items(db)
    await feedback_to_eval.to_eval(_event(expected="456"))
    assert _items(db) == first and first[0].expected == {"value": "123"}


async def test_archived_set_dead_letters(db: dict[Any, Any]) -> None:
    db[(evaluation.EvalSet, EVAL_SET)].status = "archived"
    # Raising is what the relay retries and, at the last try, dead-letters (outbox_relay.settle).
    with pytest.raises(feedback_to_eval.EvalSetClosed):
        await feedback_to_eval.to_eval(_event())
    assert _items(db) == []

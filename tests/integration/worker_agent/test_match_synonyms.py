"""DA-08: a member two systems write differently, matched by the model against a dimension of the
semantic layer, is proposed as a value synonym for a steward; once active it is matched without
a model, on the V3 DDL."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db import scoped_session
from services.worker_agent.agentic.tools.base import ToolContext
from services.worker_agent.agentic.tools.meaning import MatchByMeaning, MatchByMeaningArgs
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.llm import Reply
from services.worker_agent.semantic.loader import load

from . import test_answers
from .conftest import Seed
from .test_answers import build

pytestmark = [pytest.mark.integration, pytest.mark.req("DA-08")]

warehouse = test_answers.warehouse


class Matcher:
    def __init__(self) -> None:
        self.asked: list[list[str]] = []

    async def json_chat(self, role: str, system: str, user: str, output: Any, **_: Any) -> Any:
        left = json.loads(user.split("<left>\n", 1)[1].split("\n</left>", 1)[0])
        self.asked.append(left)
        known = {"North": "Miền Bắc", "South": "Miền Nam"}
        pairs = [{"left": v, "right": known.get(v, "")} for v in left]
        return Reply(output.model_validate({"pairs": pairs}), "planner", 10, 5)


async def _ctx(bank: Any, model: Any) -> ToolContext:
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        layer = await load(session, bank.space)
    ws = Workspace()
    ws.add(
        title="Chỉ tiêu",
        columns=["Region", "Chỉ tiêu"],
        rows=[["North", 90], ["South", 70], ["Central", 5]],
        trust="exploratory",
    )
    ws.add(
        title="Dư nợ theo vùng",
        columns=["Vùng", "Dư nợ"],
        rows=[["Miền Bắc", 100], ["Miền Nam", 80]],
        trust="certified",
        reading={"metric": "DU_NO", "group_by": ["vung"], "cuts": {"Vùng": "vung"}},
    )
    return ToolContext(
        org_id=bank.org,
        space_id=bank.space,
        user_id=bank.user,
        question_id=uuid.uuid4(),
        question="Dư nợ so với chỉ tiêu theo vùng",
        today=dt.date(2026, 10, 1),
        as_of=None,
        purpose=None,
        layer=layer,
        model=model,
        ws=ws,
        step_id="s1",
    )


ARGS = MatchByMeaningArgs(left="d1", left_column="Region", right="d2", right_column="Vùng")


async def test_model_pairs_are_proposed_and_once_approved_used_without_a_model(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    model = Matcher()
    result = await MatchByMeaning().run(await _ctx(bank, model), ARGS)
    assert result.ok, result.observation
    assert (result.detail["by_model"], result.detail["proposed"]) == (2, 2)
    proposed = seed.all(
        "SELECT phrase, target_value, origin, status, created_by FROM context.synonym"
        " WHERE data_space_id = %s AND target_kind = 'value' ORDER BY phrase",
        bank.space,
    )
    assert [p[:4] for p in proposed] == [
        ("North", "Miền Bắc", "agent_suggested", "pending_review"),
        ("South", "Miền Nam", "agent_suggested", "pending_review"),
    ]
    assert {p[4] for p in proposed} == {bank.user}
    assert (
        seed.one(
            "SELECT count(*) FROM context.outbox WHERE event_type = 'synonym.created'"
            " AND payload->>'data_space_id' = %s",
            str(bank.space),
        )
        == 2
    )

    # A steward accepts "North"; asked again, it is matched by the approved pair, the model sees
    # only what is left, and nothing is proposed twice.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.synonym SET status = 'active' WHERE phrase = 'North' AND data_space_id = %s",
            (str(bank.space),),
        )
    again = Matcher()
    second = await MatchByMeaning().run(await _ctx(bank, again), ARGS)
    assert (second.detail["approved"], second.detail["proposed"]) == (1, 0)
    assert again.asked == [["South", "Central"]]
    assert "1 theo cặp đã duyệt" in second.observation


async def test_a_second_side_that_is_no_dimension_proposes_nothing(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    ctx = await _ctx(bank, Matcher())
    plain = ctx.ws.get("d2")
    assert plain is not None
    plain.reading = None
    result = await MatchByMeaning().run(ctx, ARGS)
    assert result.ok and result.detail["proposed"] == 0
    assert (
        seed.one(
            "SELECT count(*) FROM context.synonym WHERE data_space_id = %s AND target_kind = 'value'",
            bank.space,
        )
        == 0
    )

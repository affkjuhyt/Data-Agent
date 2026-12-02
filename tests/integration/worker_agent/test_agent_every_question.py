"""Every question is the agent's (25/11/2026, ASK_ENGINE_SPEC §2): a metric question, an overview of
the space, a listing of a cut's members, a follow-up, a question the space cannot answer and one
an approved query answers all reach the planner, through the production handler, with a scripted
model. No rule answers before it, and none answers when the model is down: that is a refusal
with TOOL_UNAVAILABLE and retry."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from services.worker_agent import questions
from services.worker_agent.agentic import blocks as b
from services.worker_agent.agentic import plan as p
from services.worker_agent.llm import ModelUnavailable, Reply

from .conftest import Seed
from .test_answers import Bank, activate, answer_of, build, drain
from .test_answers import warehouse as warehouse
from .test_sql import catalogue

pytestmark = [pytest.mark.integration]

SAID = {"headline": "Trả lời.", "blocks": [{"type": "markdown", "content": "Đây là kết quả."}]}


class Agent:
    """The model as a script: the planner's plan for each question as asked, the reporter's one
    composition; anything else (review, memory, the reviewer of the draft) is away."""

    def __init__(self, plans: dict[str, dict[str, Any]], *, down: bool = False) -> None:
        self.plans = plans
        self.down = down
        self.planned: list[tuple[str, str]] = []

    async def json_chat(
        self,
        role: str,
        system: str,
        user: str,
        output: type[Any],
        *,
        max_tokens: int = 800,
        temperature: float = 0.0,
    ) -> Reply[Any]:
        if self.down:
            raise ModelUnavailable("the gateway is down in this test")
        if role == "planner" and output is p.Plan:
            asked = user.split("<question>\n", 1)[1].split("\n</question>", 1)[0]
            if asked not in self.plans:
                # A question another test of the suite left in the outbox.
                raise ModelUnavailable("not this test's question")
            self.planned.append((system, user))
            return Reply(output.model_validate(self.plans[asked]), "agent-main", 100, 5)
        if role == "responder" and output is b.Composition:
            # A listing is shown as the table of what list_members found, as the reporter would.
            listed = "giá trị" in user and "list_members" in user
            said = (
                {**SAID, "blocks": [*SAID["blocks"], {"type": "table", "dataset": "d1"}]}
                if listed
                else SAID
            )
            return Reply(output.model_validate(said), "agent-main", 100, 5)
        raise ModelUnavailable(f"{role} is not scripted")


def _agent(monkeypatch: pytest.MonkeyPatch, agent: Agent | None) -> None:
    monkeypatch.setenv("ASK_ENGINE", "router")
    monkeypatch.setattr(questions, "_gateway", agent)
    monkeypatch.setattr(questions, "_gateway_read", True)


def _step(tool: str, **args: Any) -> dict[str, Any]:
    return {
        "goal": "g",
        "mode": "analyze",
        "steps": [{"id": "s1", "tool": tool, "instruction": tool, "args": args}],
    }


def _refusal(seed: Seed, question: uuid.UUID) -> tuple[Any, ...]:
    return seed.one(  # type: ignore[return-value]
        "SELECT q.status, a.kind, a.number_check, a.trust_code, pl.steps FROM qa.question q"
        " JOIN qa.answer a ON a.question_id = q.id JOIN qa.plan pl ON pl.id = a.plan_id"
        " WHERE q.id = %s",
        question,
    )


def _bank(seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> Bank:  # noqa: F811
    bank = build(seed, warehouse, monkeypatch)
    activate(bank)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE org.data_space SET description = %s WHERE id = %s",
            ("Dư nợ và nợ xấu của các chi nhánh, theo tháng.", str(bank.space)),
        )
    return bank


@pytest.mark.req("AE-01")
async def test_every_kind_of_question_reaches_the_planner(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    metric = "Tỷ lệ nợ xấu theo vùng tháng 9/2026"
    overview = "Dữ liệu ở đây nói về gì?"
    listing = "Có những vùng nào?"
    follow_up = "Còn theo sản phẩm thì sao?"
    outside = "Giá cổ phiếu của công ty hôm nay là bao nhiêu?"
    decline = "Dữ liệu tín dụng này không có giá cổ phiếu; bạn có thể hỏi về dư nợ và nợ xấu."
    agent = Agent(
        {
            metric: _step("query_metric", metric="NPL_RATIO", group_by=["vung"], period="2026-09"),
            overview: _step("describe_space"),
            listing: _step("list_members", dimension="vung"),
            follow_up: _step(
                "query_metric", metric="NPL_RATIO", group_by=["san_pham"], period="2026-09"
            ),
            outside: {"goal": "g", "mode": "answer", "decline": decline, "steps": []},
        }
    )
    _agent(monkeypatch, agent)
    conv = seed.row("qa.conversation", org_id=bank.org, data_space_id=bank.space, user_id=bank.user)
    asked = bank.ask(metric, conversation=conv, seq=1)
    await drain()
    later = bank.ask(follow_up, conversation=conv, seq=2)
    await drain()
    about = bank.ask(overview)
    members = bank.ask(listing)
    refused = bank.ask(outside)
    await drain()

    # Each reached the planner as it was asked, the follow-up with the conversation before it.
    said = [
        user.split("<question>\n", 1)[1].split("\n</question>", 1)[0] for _, user in agent.planned
    ]
    # (A turn may ask the planner again: a replan, a gate's recheck.)
    assert list(dict.fromkeys(said)) == [metric, follow_up, overview, listing, outside]
    follow_prompt = next(u for _, u in agent.planned if f"<question>\n{follow_up}" in u)
    assert f"Người dùng: {metric}" in follow_prompt
    # The space's own words are in every plan's context.
    assert all("Dư nợ và nợ xấu của các chi nhánh" in system for system, _ in agent.planned)
    assert all("<space>" in system and "Tín dụng" in system for system, _ in agent.planned)

    for q in (asked, later):
        status, kind, text, figures, _, _ = answer_of(seed, q)
        assert (status, kind) == ("answered", "data"), text
        assert figures and all(f["trust"] == "Theo chỉ số chuẩn" for f in figures)
        steps = seed.one("SELECT steps FROM qa.plan WHERE question_id = %s", q)
        assert steps["engine"] == "agentic"
    status, kind, _, _, _, _ = answer_of(seed, about)
    assert (status, kind) == ("answered", "document")
    status, kind, _, _, _, _ = answer_of(seed, members)
    assert status == "answered"
    shown = seed.one("SELECT blocks FROM qa.answer WHERE question_id = %s", members)
    assert "Miền Trung" in json.dumps(shown, ensure_ascii=False)
    status, kind, check, code, _ = _refusal(seed, refused)
    assert (status, kind, code) == ("refused", "refusal", "INSUFFICIENT")
    assert check["refusal"] == {"code": "INSUFFICIENT_EVIDENCE", "next_action": "rephrase"}
    assert seed.one("SELECT text FROM qa.answer WHERE question_id = %s", refused) == decline


@pytest.mark.req("AE-01")
async def test_a_model_that_is_down_is_said_and_no_rule_answers(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    # The rule path would answer this one (a certified metric, a region, a month).
    _agent(monkeypatch, Agent({}, down=True))
    down = bank.ask("Tỷ lệ nợ xấu theo vùng tháng 9/2026")
    await drain()
    _agent(monkeypatch, None)
    none = bank.ask("Tỷ lệ nợ xấu theo vùng tháng 9/2026")
    await drain()
    for q in (down, none):
        status, kind, check, code, steps = _refusal(seed, q)
        assert (status, kind, code) == ("failed", "refusal", "INSUFFICIENT")
        assert check["refusal"] == {"code": "TOOL_UNAVAILABLE", "next_action": "retry"}
        assert steps["engine"] == "agentic"
        # One answer, the refusal: no figure from the rule path (prepare's coverage probe may
        # have read where the data is, before the planner; nothing is answered from it).
        assert seed.one("SELECT count(*) FROM qa.answer WHERE question_id = %s", q) == 1
        assert seed.one("SELECT figures FROM qa.answer WHERE question_id = %s", q) in (None, [])


async def test_an_asker_who_may_not_ask_is_refused_before_the_planner(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    agent = Agent({})
    _agent(monkeypatch, agent)
    stranger = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-x", username="x", display_name="X"
    )
    conv = seed.row("qa.conversation", org_id=bank.org, data_space_id=bank.space, user_id=stranger)
    q = seed.row("qa.question", org_id=bank.org, conversation_id=conv, seq=1, text="Dư nợ")
    seed.row(
        "qa.outbox",
        org_id=bank.org,
        aggregate_type="question",
        aggregate_id=q,
        event_type="question.received",
        payload=json.dumps({"question_id": str(q), "user_id": str(stranger)}),
    )
    await drain()
    status, kind, check, _, _ = _refusal(seed, q)
    assert (status, kind) == ("refused", "refusal")
    assert check["refusal"]["code"] == "ACCESS_DENIED"
    assert agent.planned == []


APPROVED = (
    "SELECT branch_code AS ma_chi_nhanh, COUNT(*) AS so_khoan_vay FROM bank.loan"
    " WHERE as_of_date >= :period_start AND as_of_date < :period_end GROUP BY branch_code"
)


@pytest.mark.req("R1-08")
async def test_an_approved_query_is_the_planners_to_choose_and_runs_verified(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    catalogue(bank)
    approved = bank.seed.row(
        "context.example_query",
        org_id=bank.org,
        data_space_id=bank.space,
        question="Số khoản vay theo mã chi nhánh tháng 8/2026",
        sql=APPROVED,
        status="active",
        created_by=bank.user,
    )
    # Worded otherwise than the example: no text equality would have matched it.
    text = "Mỗi chi nhánh có bao nhiêu khoản vay trong tháng 9/2026?"
    agent = Agent({text: _step("run_verified_query", id=str(approved), period="2026-09")})
    _agent(monkeypatch, agent)
    q = bank.ask(text)
    await drain()
    system = agent.planned[0][0]
    assert f"{approved}: Số khoản vay theo mã chi nhánh tháng 8/2026" in system
    status, kind, _, figures, _, _ = answer_of(seed, q)
    assert (status, kind) == ("answered", "data")
    assert figures and all(f["trust"] == "Đã kiểm (truy vấn đã duyệt)" for f in figures)
    assert seed.one("SELECT trust_code FROM qa.answer WHERE question_id = %s", q) == "VERIFIED"
    ran = seed.one(
        "SELECT sql_executed FROM query.query_run WHERE caller_kind = 'question' AND caller_id = %s",
        q,
    )
    assert "2026-09-01" in ran and "2026-10-01" in ran


@pytest.mark.req("R1-08")
async def test_an_approved_query_over_a_table_the_asker_may_not_read_is_forbidden(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    approved = bank.seed.row(
        "context.example_query",
        org_id=bank.org,
        data_space_id=bank.space,
        question="Số khoản vay",
        sql=APPROVED,
        status="active",
        created_by=bank.user,
    )
    # The loans table is disabled: no dataset the asker may read holds it (verified.origin_of).
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE catalog.dataset SET enabled = false WHERE id = %s", (str(bank.loans),))
    text = "Số khoản vay tháng 9/2026"
    _agent(monkeypatch, Agent({text: _step("run_verified_query", id=str(approved))}))
    q = bank.ask(text)
    await drain()
    assert (
        seed.one(
            "SELECT count(*) FROM query.query_run WHERE caller_kind = 'question' AND caller_id = %s",
            q,
        )
        == 0
    )
    status, kind, _, _, _ = _refusal(seed, q)
    assert kind == "refusal" and status == "refused"


@pytest.mark.req("AE-01")
async def test_a_bare_measure_is_read_by_query_metric_as_exploratory(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    # no_xau is a measure no certified metric is exactly (S1): the catalogue offers it.
    text = "Nợ xấu theo vùng tháng 9/2026"
    agent = Agent(
        {text: _step("query_metric", metric="measure:no_xau", group_by=["vung"], period="2026-09")}
    )
    _agent(monkeypatch, agent)
    q = bank.ask(text)
    await drain()
    assert "measure:no_xau: no_xau (chưa chứng nhận, measure)" in agent.planned[0][0]
    status, kind, text_, figures, _, _ = answer_of(seed, q)
    assert (status, kind) == ("answered", "data"), text_
    assert figures and all(f["trust"] == "SQL thăm dò, chưa qua chỉ số chuẩn" for f in figures)
    assert seed.one("SELECT trust_code FROM qa.answer WHERE question_id = %s", q) == "EXPLORATORY"
    blocks = seed.one("SELECT blocks FROM qa.answer WHERE question_id = %s", q)
    assert "chưa qua chứng nhận" in json.dumps(blocks, ensure_ascii=False)


async def test_an_asker_held_to_some_rows_is_not_listed_the_whole_value_index(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The security review of 24/11, on the agent's path: list_members refuses an asker who sees
    # less than the space (a row scope), so the members of the whole index are never shown.
    bank = _bank(seed, warehouse, monkeypatch)
    scoped = seed.row(
        "org.app_user",
        org_id=bank.org,
        external_id="kc-scoped-list",
        username="scoped-list",
        display_name="Scoped",
    )
    role = seed.row(
        "org.role", org_id=bank.org, code="ASK-SCOPED-L", name="Scoped", capabilities=["ask"]
    )
    seed.row(
        "org.data_space_member",
        org_id=bank.org,
        data_space_id=bank.space,
        principal_type="user",
        principal_id=scoped,
        role_id=role,
        row_scope=json.dumps({"branch_code": ["HN1"]}),
    )
    bank.user = scoped
    text = "Có những vùng nào?"
    _agent(monkeypatch, Agent({text: _step("list_members", dimension="vung")}))
    q = bank.ask(text)
    await drain()
    answer = seed.one("SELECT text, blocks FROM qa.answer WHERE question_id = %s", q)
    assert "Miền Trung" not in json.dumps(answer, ensure_ascii=False)
    # The step ran and was refused, on the turn's timeline.
    listed = seed.all(
        "SELECT s.status FROM agent.agent_step s JOIN agent.agent_run r ON r.id = s.run_id"
        " WHERE r.trigger_ref = %s AND s.name = 'list_members'",
        f"question:{q}",
    )
    assert listed and all(status != "ok" for (status,) in listed)

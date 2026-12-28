"""Every question is the agent's (docs/design/agent.md §1): a metric question, an overview of
the space, a listing of a cut's members, a follow-up, a question the space cannot answer and one
an approved query answers all reach the planner, through the production handler, with a scripted
model. No rule answers before it, and none answers when the model is down: that is a refusal
with TOOL_UNAVAILABLE and retry."""

from __future__ import annotations

import contextlib
import json
import uuid
from typing import Any

import pytest

from services.worker_agent import asking
from services.worker_agent.agentic.tools import TOOLS

from .conftest import Seed
from .test_answers import (
    Agent,
    Bank,
    _hold_back,
    activate,
    answer_of,
    build,
    drain,
    edit_plan,
    seat,
)
from .test_answers import script as _agent
from .test_answers import step as _step
from .test_answers import warehouse as warehouse
from .test_sql import catalogue

pytestmark = [pytest.mark.integration]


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
    # The security review of 24/11, on the agent's path: an asker held to some rows is listed only
    # the members their rows hold (semantic/visible_members). The region is the branch table's,
    # which the row scope's branch_code cannot bind, so the region keeps no member at all.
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
    # The step ran and found no member to list, on the turn's timeline.
    listed = seed.all(
        "SELECT s.status FROM agent.agent_step s JOIN agent.agent_run r ON r.id = s.run_id"
        " WHERE r.trigger_ref = %s AND s.name = 'list_members'",
        f"question:{q}",
    )
    assert listed and all(status != "ok" for (status,) in listed)


def _runs(seed: Seed, question: uuid.UUID) -> int:
    return int(
        seed.one(  # type: ignore[arg-type]
            "SELECT count(*) FROM query.query_run WHERE caller_kind = 'question' AND caller_id = %s",
            question,
        )
    )


def _step_statuses(seed: Seed, question: uuid.UUID, name: str) -> list[str]:
    return [
        status
        for (status,) in seed.all(
            "SELECT s.status FROM agent.agent_step s JOIN agent.agent_run r ON r.id = s.run_id"
            " WHERE r.trigger_ref = %s AND s.name = %s",
            f"question:{question}",
            name,
        )
    ]


@pytest.mark.req("AE-01")
async def test_an_agent_eval_run_is_held_to_its_data_scope_by_the_tools(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Wave 2: an agent version's eval run (agent_evals.py → eval_runs.py) is answered by the agent
    # within the version's data_scope; the tools refuse what is outside it, whatever is planned.
    bank = _bank(seed, warehouse, monkeypatch)
    inside = "Dư nợ theo vùng tháng 9/2026"
    other_metric = "Tỷ lệ nợ xấu tháng 9/2026"
    other_table = "Dư nợ tháng 9/2026"
    agent = Agent(
        {
            inside: _step("query_metric", metric="DU_NO", group_by=["vung"], period="2026-09"),
            other_metric: _step("query_metric", metric="NPL_RATIO", period="2026-09"),
            other_table: _step("query_metric", metric="DU_NO", period="2026-09"),
        }
    )
    _agent(monkeypatch, agent)
    metrics_only = {"data_scope": {"metrics": ["DU_NO"]}}
    answered = bank.ask(inside, payload=metrics_only)
    denied = bank.ask(other_metric, payload=metrics_only)
    # The loans table is outside: only the branch table is in the scope.
    off_table = bank.ask(other_table, payload={"data_scope": {"tables": ["bank.branch"]}})
    await drain()

    status, kind, text, figures, _, _ = answer_of(seed, answered)
    assert (status, kind) == ("answered", "data"), text
    assert figures and _runs(seed, answered) >= 1
    # The metric outside the scope is not in the planner's catalogue, and is never read.
    systems = {
        user.split("<question>\n", 1)[1].split("\n</question>", 1)[0]: system
        for system, user in agent.planned
    }
    assert "NPL_RATIO" not in systems[other_metric] and "DU_NO" in systems[other_metric]
    # The metric outside the scope is never read (prepare may probe where an admitted metric has
    # data; that is not the step's reading); nothing is read from a table outside it.
    npl = seed.one("SELECT id::text FROM context.metric_version WHERE metric_id = %s", bank.npl)
    read = seed.all(
        "SELECT metric_version_ids::text FROM query.query_run"
        " WHERE caller_kind = 'question' AND caller_id = %s",
        denied,
    )
    assert all(npl not in ids for (ids,) in read)
    assert _runs(seed, off_table) == 0
    for q in (denied, off_table):
        statuses = _step_statuses(seed, q, "query_metric")
        assert statuses and all(st != "ok" for st in statuses)
        assert seed.one("SELECT figures FROM qa.answer WHERE question_id = %s", q) in (None, [])


def _asked_of_agent(
    seed: Seed,
    bank: Bank,
    question: uuid.UUID,
    data_scope: dict[str, Any],
    *,
    tools: tuple[str, ...] = ("query.semantic",),
    version: int = 1,
) -> uuid.UUID:
    """An agent of the space whose version 1 holds `data_scope` and `tools`, and the question's
    two columns naming `version` of it (what POST /v1/questions writes)."""
    tag = uuid.uuid4().hex[:6]
    account = seed.row(
        "org.app_user",
        org_id=bank.org,
        external_id=f"kc-agent-{tag}",
        username=f"agent-{tag}",
        display_name="Agent",
    )
    agent_id = seed.row(
        "agent.agent_def",
        org_id=bank.org,
        data_space_id=bank.space,
        code=f"a-{tag}",
        name="Agent dư nợ",
        kind="analysis",
        owner_user_id=bank.user,
        account_user_id=account,
        current_config_version=1,
        status="running",
    )
    config = seed.row(
        "agent.agent_config",
        org_id=bank.org,
        agent_id=agent_id,
        version=1,
        goal="g",
        status="testing",
        data_scope=json.dumps(data_scope),
    )
    for tool in tools:
        seed.row(
            "agent.agent_tool",
            org_id=bank.org,
            agent_config_id=config,
            tool=tool,
            permission_level="read",
            requires_checkpoint=False,
        )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE qa.question SET agent_id = %s, agent_config_version = %s WHERE id = %s",
            (str(agent_id), version, str(question)),
        )
    return account


@pytest.mark.req("AE-01")
async def test_a_question_asked_of_an_agent_is_held_to_its_versions_scope(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    text = "Tỷ lệ nợ xấu tháng 9/2026"
    agent = Agent({text: _step("query_metric", metric="NPL_RATIO", period="2026-09")})
    _agent(monkeypatch, agent)
    q = bank.ask(text)
    account = _asked_of_agent(seed, bank, q, {"metrics": ["DU_NO"]})
    await drain()

    assert "NPL_RATIO" not in agent.planned[0][0] and "DU_NO" in agent.planned[0][0]
    npl = seed.one("SELECT id::text FROM context.metric_version WHERE metric_id = %s", bank.npl)
    read = seed.all(
        "SELECT metric_version_ids::text FROM query.query_run"
        " WHERE caller_kind = 'question' AND caller_id = %s",
        q,
    )
    assert all(npl not in ids for (ids,) in read)
    statuses = _step_statuses(seed, q, "query_metric")
    assert statuses and all(st != "ok" for st in statuses)
    # The asker stays the person: no run is the agent account's.
    owners = {
        str(created_by)
        for (created_by,) in seed.all(
            "SELECT principal_id FROM query.query_run WHERE caller_kind = 'question'"
            " AND caller_id = %s",
            q,
        )
    }
    assert owners <= {str(bank.user)} and str(account) not in owners


@pytest.mark.req("AE-01")
async def test_an_agent_question_reads_what_its_version_allows_as_the_asker(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    text = "Dư nợ theo vùng tháng 9/2026"
    _agent(
        monkeypatch,
        Agent({text: _step("query_metric", metric="DU_NO", group_by=["vung"], period="2026-09")}),
    )
    q = bank.ask(text)
    account = _asked_of_agent(seed, bank, q, {"metrics": ["DU_NO"]})
    await drain()
    status, kind, text_, figures, _, _ = answer_of(seed, q)
    assert (status, kind) == ("answered", "data"), text_
    assert figures and _runs(seed, q) >= 1
    # invariant 14: the trust label, and every figure names its query run.
    assert seed.one("SELECT trust_code FROM qa.answer WHERE question_id = %s", q) is not None
    assert all(f.get("query_run_id") or f.get("source") for f in figures)
    created_by = {
        str(c)
        for (c,) in seed.all(
            "SELECT principal_id FROM query.query_run WHERE caller_kind = 'question'"
            " AND caller_id = %s",
            q,
        )
    }
    assert created_by == {str(bank.user)} and str(account) not in created_by


@pytest.mark.req("AE-01")
async def test_an_edited_plan_of_an_agents_question_stays_in_its_scope(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    text = "Dư nợ và tỷ lệ nợ xấu tháng 9/2026"
    agent = Agent({text: _step("query_metric", metric="DU_NO", period="2026-09")})
    _agent(monkeypatch, agent)
    q = bank.ask(text)
    _asked_of_agent(seed, bank, q, {"metrics": ["DU_NO"]})
    await drain()
    before = len(agent.planned)
    edit_plan(
        bank,
        q,
        [
            {"kind": "metric", "value": "DU_NO", "label": "Dư nợ", "origin": "user"},
            {"kind": "period", "value": "2026-09-01/2026-10-01", "label": "tháng 9/2026"},
        ],
    )
    await drain()
    # The edited turn planned again, and its planner never saw the metric outside the scope.
    assert len(agent.planned) > before
    assert all("NPL_RATIO" not in system for system, _ in agent.planned)


@pytest.mark.req("AE-01")
async def test_an_agent_without_doc_search_does_not_search_documents(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    text = "Dư nợ tháng 9/2026"
    agent = Agent({text: _step("query_metric", metric="DU_NO", period="2026-09")})
    _agent(monkeypatch, agent)
    q = bank.ask(text)
    _asked_of_agent(seed, bank, q, {"metrics": ["DU_NO"]})
    await drain()
    # The tool cards: query_metric is offered, search_documents is not.
    card = TOOLS["search_documents"].card()
    assert agent.planned and all(card not in system for system, _ in agent.planned)
    assert all(TOOLS["query_metric"].card() in system for system, _ in agent.planned)


@pytest.mark.req("AE-01")
async def test_an_agents_question_whose_version_is_gone_fails(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    text = "Dư nợ tháng 9/2026"
    agent = Agent({text: _step("query_metric", metric="DU_NO", period="2026-09")})
    _agent(monkeypatch, agent)
    q = bank.ask(text)
    _asked_of_agent(seed, bank, q, {"metrics": ["DU_NO"]}, version=9)
    await drain()
    assert seed.one("SELECT status FROM qa.question WHERE id = %s", q) == "failed"
    assert (
        asking.refusal_code(await asking.answer_of(bank.org, bank.user, q)) == "AGENT_CONFIG_ERROR"
    )
    assert _runs(seed, q) == 0
    assert agent.planned == []


@pytest.mark.req("AC-01-03-01")
async def test_an_edited_plan_is_answered_by_the_agent_from_its_chips(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    text = "Dư nợ và tỷ lệ nợ xấu tháng 9/2026"
    agent = Agent(
        {
            text: [
                _step("query_metric", metric="NPL_RATIO", period="2026-09"),
                _step(
                    "query_metric",
                    metric="DU_NO",
                    group_by=["vung"],
                    period="2026-09-01/2026-10-01",
                ),
            ]
        }
    )
    _agent(monkeypatch, agent)
    q = bank.ask(text)
    await drain()
    plan = edit_plan(
        bank,
        q,
        [
            {"kind": "metric", "value": "DU_NO", "label": "Dư nợ", "origin": "user"},
            {"kind": "dimension", "value": "vung", "label": "vùng", "origin": "user"},
            {"kind": "period", "value": "2026-09-01/2026-10-01", "label": "tháng 9/2026"},
        ],
    )
    await drain()
    await drain()  # a redelivery changes nothing: the edited plan has its steps
    # The chips reached the planner as its binding instruction.
    edited_prompt = agent.planned[-1][1]
    assert "<edited_plan>" in edited_prompt and "metric=DU_NO" in edited_prompt
    assert "group_by=['vung']" in edited_prompt
    assert seed.one("SELECT status FROM qa.question WHERE id = %s", q) == "answered"
    kind, figures, plan_of_answer = seed.one(
        "SELECT kind, figures, plan_id FROM qa.answer WHERE question_id = %s "
        "ORDER BY created_at DESC LIMIT 1",
        q,
    )
    assert kind == "data" and str(plan_of_answer) == str(plan)
    # Dư nợ end of September by region, internal loans excluded: Bắc 2000, Nam 1000.
    assert {float(f["value"]) for f in figures if f.get("value") is not None} >= {2000.0, 1000.0}
    steps, chips = seed.one("SELECT steps, chips FROM qa.plan WHERE id = %s", plan)
    assert steps["engine"] == "agentic" and chips[0]["value"] == "DU_NO"
    assert seed.one("SELECT count(*) FROM qa.answer WHERE question_id = %s", q) == 2


@pytest.mark.req("AE-26")
async def test_a_question_asked_with_care_runs_deep_and_so_does_its_edited_plan(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    text = "Dư nợ tháng 9/2026"
    agent = Agent({text: _step("query_metric", metric="DU_NO", period="2026-09")})
    _agent(monkeypatch, agent)

    def path_of(question: uuid.UUID) -> str:
        return seed.one(  # type: ignore[no-any-return]
            "SELECT steps->>'path' FROM qa.plan WHERE question_id = %s"
            " ORDER BY version DESC LIMIT 1",
            question,
        )

    quick = bank.ask(text)
    await drain()
    assert path_of(quick) == "agentic"
    assert "phân tích sâu" not in agent.planned[-1][0]

    careful = bank.ask(text, answer_depth="careful")
    await drain()
    assert path_of(careful) == "agentic_deep"
    assert "phân tích sâu" in agent.planned[-1][0]

    # plan.edited carries no depth: the run reads it from the question.
    edit_plan(
        bank,
        careful,
        [
            {"kind": "metric", "value": "DU_NO", "label": "Dư nợ", "origin": "user"},
            {"kind": "period", "value": "2026-09-01/2026-10-01", "label": "tháng 9/2026"},
        ],
    )
    await drain()
    assert path_of(careful) == "agentic_deep"
    assert "<edited_plan>" in agent.planned[-1][1] and "phân tích sâu" in agent.planned[-1][0]


async def test_an_edited_chip_the_space_does_not_have_is_refused(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    text = "Dư nợ tháng 9/2026"
    agent = Agent({text: _step("query_metric", metric="DU_NO", period="2026-09")})
    _agent(monkeypatch, agent)
    q = bank.ask(text)
    await drain()
    planned = len(agent.planned)
    plan = edit_plan(bank, q, [{"kind": "metric", "value": "KHONG_CO", "origin": "user"}])
    await drain()
    status, kind, answer_text, plan_of_answer = seed.one(
        "SELECT q.status, a.kind, a.text, a.plan_id FROM qa.question q JOIN qa.answer a"
        " ON a.question_id = q.id WHERE q.id = %s ORDER BY a.created_at DESC LIMIT 1",
        q,
    )
    assert (status, kind) == ("refused", "refusal") and "KHONG_CO" in answer_text
    assert str(plan_of_answer) == str(plan)
    # Refused before the planner: nothing is read on a reading the person did not set.
    assert len(agent.planned) == planned


@pytest.mark.req("AE-01")
async def test_an_edited_plan_with_the_model_down_is_said_and_no_rule_answers(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    text = "Dư nợ tháng 9/2026"
    _agent(monkeypatch, Agent({text: _step("query_metric", metric="DU_NO", period="2026-09")}))
    q = bank.ask(text)
    await drain()
    _agent(monkeypatch, Agent({}, down=True))
    plan = edit_plan(
        bank,
        q,
        [
            {"kind": "metric", "value": "DU_NO", "label": "Dư nợ", "origin": "user"},
            {"kind": "dimension", "value": "vung", "label": "vùng", "origin": "user"},
        ],
    )
    await drain()
    status, kind, check, figures, plan_of_answer = seed.one(
        "SELECT q.status, a.kind, a.number_check, a.figures, a.plan_id FROM qa.question q"
        " JOIN qa.answer a ON a.question_id = q.id WHERE q.id = %s"
        " ORDER BY a.created_at DESC LIMIT 1",
        q,
    )
    assert (status, kind) == ("failed", "refusal")
    assert check["refusal"] == {"code": "TOOL_UNAVAILABLE", "next_action": "retry"}
    assert str(plan_of_answer) == str(plan)
    # No figure from a rule path in its place.
    assert figures in (None, [])


# The guards the rule path's end-to-end tests held (test_answers.py until wave 2), on the agent's
# path: a row scope reaches the source SQL, a held-back table is not stated from, an overdue
# product's figures are not stated either.


@pytest.mark.req("AC-11-01-01")
async def test_a_membership_row_scope_limits_the_rows_the_agent_reads(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    scoped = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-scoped", username="s", display_name="S"
    )
    role = seed.row(
        "org.role", org_id=bank.org, code="ASK-SCOPED", name="Scoped", capabilities=["ask"]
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
    text = "Tỷ lệ nợ xấu tháng 9/2026"
    _agent(monkeypatch, Agent({text: _step("query_metric", metric="NPL_RATIO", period="2026-09")}))
    q = bank.ask(text)
    await drain()
    status, kind, said, figures, _, _ = answer_of(seed, q)
    assert (status, kind) == ("answered", "data"), said
    # The branch HN1 alone: 20 %, where the whole space is 10 %.
    assert [float(f["value"]) for f in figures] == [pytest.approx(20.0)]
    executed = seed.all(
        "SELECT sql_executed FROM query.query_run WHERE caller_kind = 'question' AND caller_id = %s",
        q,
    )
    assert executed and all("branch_code" in s and "HN1" in s for (s,) in executed)


@pytest.mark.req("DF-08")
async def test_a_held_back_table_is_not_stated_from(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    _hold_back(bank)
    text = "Tỷ lệ nợ xấu theo vùng tháng 9/2026"
    _agent(
        monkeypatch,
        Agent(
            {text: _step("query_metric", metric="NPL_RATIO", group_by=["vung"], period="2026-09")}
        ),
    )
    q = bank.ask(text)
    await drain()
    status, kind, said, figures, _, answer = answer_of(seed, q)
    assert (status, kind) == ("refused", "refusal") and not figures
    assert "chất lượng" in said
    assert (
        seed.one(
            "SELECT count(*) FROM qa.answer_receipt_figure f JOIN qa.answer_receipt r"
            " ON r.id = f.receipt_id WHERE r.answer_id = %s",
            answer,
        )
        == 0
    )


async def test_an_overdue_products_figures_are_not_stated(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    activate(bank, freshness="overdue")
    text = "Tỷ lệ nợ xấu tháng 9/2026"
    _agent(monkeypatch, Agent({text: _step("query_metric", metric="NPL_RATIO", period="2026-09")}))
    q = bank.ask(text)
    await drain()
    status, kind, said, figures, _, _ = answer_of(seed, q)
    assert kind == "refusal" and not figures, said
    assert "10,00" not in said
    check = seed.one("SELECT number_check FROM qa.answer WHERE question_id = %s", q)
    assert check["refusal"]["code"] == "STALE_SOURCE"


@pytest.mark.req("AC-11-02-06", "AC-11-02-08")
async def test_row_access_policies_rewrite_the_agents_query_before_it_runs(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE org.app_user SET attributes = %s::jsonb WHERE id = %s",
            (json.dumps({"branch": "HN1"}), str(bank.user)),
        )
    for name, condition in (
        ("Khoản vay cần kiểm soát", "branch_code = :user.branch"),
        ("Khối bán lẻ", "group_code = 1"),
    ):
        seed.row(
            "governance.access_policy",
            org_id=bank.org,
            data_space_id=bank.space,
            dataset_id=bank.loans,
            name=name,
            kind="row",
            condition_expr=condition,
            status="active",
            simulated_at="2026-10-17T08:00:00Z",
            activated_at="2026-10-17T09:00:00Z",
            activated_by=bank.user,
        )
    # Worded without a period: the step's run is the turn's only one (no coverage probe) beside
    # the reads of the asker's members (semantic/visible_members).
    text = "Tỷ lệ nợ xấu"
    _agent(monkeypatch, Agent({text: _step("query_metric", metric="NPL_RATIO", period="2026-09")}))
    q = bank.ask(text)
    await drain()
    executed, applied = seed.one(
        "SELECT sql_executed, cardinality(policies_applied) FROM query.query_run"
        " WHERE caller_kind = 'question' AND caller_id = %s"
        " AND position('AS member' IN sql_executed) = 0",
        q,
    )
    # Both predicates, intersected, in the SQL that ran: HN1's group-1 loans hold no bad debt.
    assert "branch_code" in executed and "HN1" in executed and "group_code" in executed
    assert applied == 2
    _, _, said, figures, _, _ = answer_of(seed, q)
    assert all(float(f["value"]) == 0.0 for f in figures if f["value"] is not None), said


@pytest.mark.req("AC-10-01-03")
async def test_a_question_asked_as_known_then_reads_only_rows_recorded_by_then(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    with seed.conn.cursor() as cur:
        cur.execute("ALTER TABLE bank.loan ADD COLUMN recorded_at timestamptz")
        cur.execute("UPDATE bank.loan SET recorded_at = '2026-07-01T00:00:00Z'")
        cur.execute(
            "UPDATE bank.loan SET recorded_at = '2026-07-15T00:00:00Z' "
            "WHERE branch_code = 'SG1' AND group_code = 4"
        )
        cur.execute(
            "UPDATE catalog.dataset SET history_kind = 'temporal', knowledge_time_col = 'recorded_at' "
            "WHERE id = %s",
            (str(bank.loans),),
        )
        cur.execute("GRANT SELECT ON bank.loan TO loans_reader")
    text = "Tỷ lệ nợ xấu"
    _agent(monkeypatch, Agent({text: _step("query_metric", metric="NPL_RATIO", period="2026-09")}))
    q = bank.ask(text, knowledge_mode="at", knowledge_at="2026-07-10T08:00:00Z")
    await drain()
    status, kind, said, figures, _, _ = answer_of(seed, q)
    assert (status, kind) == ("answered", "data"), said
    # The loan recorded on 15/07 is not known on 10/07: 200 of 2.900, not 10 %.
    assert [float(f["value"]) for f in figures] == [pytest.approx(200 / 2900 * 100)]
    executed = seed.one(
        "SELECT sql_executed FROM query.query_run WHERE caller_kind = 'question' AND caller_id = %s",
        q,
    )
    assert "recorded_at" in executed


@pytest.mark.req("AC-01-04-04")
async def test_a_cut_the_metric_does_not_allow_is_refused_naming_the_cuts_it_does(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    # DU_NO is not cut by product here: only its region is allowed.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.metric_version SET allowed_dimensions = ARRAY["
            "(SELECT id FROM context.semantic_dimension WHERE data_space_id = %s AND code = 'vung')]"
            " WHERE metric_id = (SELECT id FROM context.metric WHERE data_space_id = %s"
            " AND code = 'DU_NO')",
            (str(bank.space), str(bank.space)),
        )
    text = "Dư nợ theo sản phẩm"
    _agent(
        monkeypatch,
        Agent(
            {text: _step("query_metric", metric="DU_NO", group_by=["san_pham"], period="2026-09")}
        ),
    )
    q = bank.ask(text)
    await drain()
    # The step fails as wrong arguments, and says which cuts the metric allows; nothing is read.
    said = seed.all(
        "SELECT s.summary FROM agent.agent_step s JOIN agent.agent_run r ON r.id = s.run_id"
        " WHERE r.trigger_ref = %s AND s.name = 'query_metric'",
        f"question:{q}",
    )
    assert said and all("sản phẩm" in (s or "") and "vùng" in (s or "") for (s,) in said)
    assert _runs(seed, q) == 0


class _GoneAfterPlanning(Agent):
    """The model plans, then goes away for every later planner call (a replan, an executor, the
    review); the reporter, when `reports`, still answers with words."""

    def __init__(self, plans: dict[str, Any], *, reports: bool) -> None:
        super().__init__(plans)
        self.reports = reports

    async def json_chat(
        self, role: str, system: str, user: str, output: type[Any], **kw: Any
    ) -> Any:
        from services.worker_agent.llm import ModelUnavailable

        if (role == "planner" and self.planned) or (role == "responder" and not self.reports):
            raise ModelUnavailable("the gateway went away mid-turn")
        return await super().json_chat(role, system, user, output, **kw)


@pytest.mark.req("AE-01")
@pytest.mark.parametrize("reports", [True, False])
async def test_a_model_that_goes_away_mid_turn_ends_in_a_refusal_not_an_answer_of_words(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    reports: bool,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    # The first step reads a metric the space does not have; the replan finds no model.
    text = "Dư nợ bình quân theo kênh"
    _agent(
        monkeypatch,
        _GoneAfterPlanning({text: _step("query_metric", metric="KHONG_CO")}, reports=reports),
    )
    q = bank.ask(text)
    await drain()
    status, kind, check, code, _ = _refusal(seed, q)
    assert (status, kind, code) == ("failed", "refusal", "INSUFFICIENT")
    assert check["refusal"] == {"code": "TOOL_UNAVAILABLE", "next_action": "retry"}
    assert seed.one("SELECT figures FROM qa.answer WHERE question_id = %s", q) in (None, [])


@pytest.mark.req("AC-01-01-07")
async def test_a_metric_is_read_on_its_certified_version_and_one_without_it_says_so(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    certified = seed.one(
        "SELECT id FROM context.metric_version WHERE metric_id = %s AND version = 1", bank.npl
    )
    # A newer version waits for review and is the metric's current one: the certified v1 is read.
    draft = seed.row(
        "context.metric_version",
        org_id=bank.org,
        metric_id=bank.npl,
        version=2,
        display_name="Tỷ lệ nợ xấu",
        expression="no_xau / du_no * 1000",
        unit="%",
        period_semantics="end_of_period",
        status="pending_review",
    )
    du_no = seed.one(
        "SELECT id FROM context.metric WHERE data_space_id = %s AND code = 'DU_NO'", bank.space
    )
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE context.metric SET current_version = 2 WHERE id = %s", (str(bank.npl),))
        # DU_NO's only version loses its certification: it has no standard definition.
        cur.execute(
            "UPDATE context.metric_version SET status = 'testing' WHERE metric_id = %s",
            (str(du_no),),
        )
    ratio, balance = "Tỷ lệ nợ xấu theo vùng tháng 9/2026", "Dư nợ theo vùng tháng 9/2026"
    _agent(
        monkeypatch,
        Agent(
            {
                ratio: _step(
                    "query_metric", metric="NPL_RATIO", group_by=["vung"], period="2026-09"
                ),
                balance: _step("query_metric", metric="DU_NO", group_by=["vung"], period="2026-09"),
            }
        ),
    )
    asked_ratio, asked_balance = bank.ask(ratio), bank.ask(balance)
    await drain()

    status, kind, said, _, _, _ = answer_of(seed, asked_ratio)
    assert (status, kind) == ("answered", "data"), said
    used = seed.all(
        "SELECT r.metric_version_ids FROM query.query_run r WHERE r.caller_id = %s"
        " AND r.status = 'succeeded' AND r.metric_version_ids <> '{}'",
        asked_ratio,
    )
    # The metric's own read is on v1; the pending v2 is never read (other runs of the turn read
    # the parts the answer checks itself against).
    read = {str(v) for row in used for v in row[0]}
    assert str(certified) in read and str(draft) not in read
    assert seed.one("SELECT trust_code FROM qa.answer WHERE question_id = %s", asked_ratio) == (
        "GOVERNED"
    )

    status, kind, said, _, _, _ = answer_of(seed, asked_balance)
    assert (status, kind) == ("answered", "data"), said
    shown = seed.one(
        "SELECT text || ' ' || coalesce(blocks::text, '') FROM qa.answer WHERE question_id = %s",
        asked_balance,
    )
    assert "chưa có định nghĩa chuẩn" in str(shown)
    assert seed.one("SELECT trust_code FROM qa.answer WHERE question_id = %s", asked_balance) != (
        "GOVERNED"
    )


@pytest.mark.req("AC-01-01-04")
async def test_a_question_on_a_table_the_asker_may_not_read_is_refused_without_naming_it(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = _bank(seed, warehouse, monkeypatch)
    # A column policy on the loans table: the asker may not read it, so neither metric on it.
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Ẩn dư nợ",
        kind="column",
        columns=["balance"],
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=bank.user,
    )
    text = "Tỷ lệ nợ xấu theo vùng tháng 9/2026"
    _agent(
        monkeypatch,
        Agent(
            {text: _step("query_metric", metric="NPL_RATIO", group_by=["vung"], period="2026-09")}
        ),
    )
    q = bank.ask(text)
    await drain()
    assert (
        seed.one(
            "SELECT count(*) FROM query.query_run WHERE caller_kind = 'question' AND caller_id = %s",
            q,
        )
        == 0
    )
    status, kind, said, figures, _, _ = answer_of(seed, q)
    assert (status, kind) == ("refused", "refusal"), said
    assert not figures
    # What the asker is shown and what the stream carried: the answer, the plan's steps and the
    # events the turn wrote. None of them names the table or a column of it.
    shown = " ".join(
        str(v)
        for v in seed.one(
            "SELECT a.text, a.blocks, pl.steps FROM qa.answer a JOIN qa.plan pl ON pl.id = a.plan_id"
            " WHERE a.question_id = %s",
            q,
        )
    )
    shown += " ".join(
        str(row[0])
        for row in seed.all("SELECT payload FROM qa.outbox WHERE payload::text LIKE %s", f"%{q}%")
    )
    assert "không có quyền" in shown.lower()
    for name in ("bank.loan", "loan", "balance", "group_code", "branch_code"):
        assert name not in shown, name


@pytest.mark.req("AC-01-03-05")
async def test_the_third_person_to_correct_a_question_the_same_way_proposes_an_example(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import dataclasses

    bank = _bank(seed, warehouse, monkeypatch)
    text = "Dư nợ tháng 9/2026"
    asked = _step("query_metric", metric="DU_NO", period="2026-09")
    edited = _step("query_metric", metric="DU_NO", group_by=["vung"], period="2026-09")
    # Each person asks, then edits: the planner's plan for each turn in that order.
    _agent(monkeypatch, Agent({text: [asked, edited] * 5}))
    chips = [
        {"kind": "metric", "value": "DU_NO", "label": "Dư nợ"},
        {"kind": "dimension", "value": "vung", "label": "vùng"},
        {"kind": "period", "value": "2026-09"},
    ]

    def proposed() -> list[tuple[Any, ...]]:
        return seed.all(
            "SELECT origin, status, metric_ids FROM context.example_query"
            " WHERE data_space_id = %s AND question = %s",
            bank.space,
            text,
        )

    async def corrected_by(n: int, *, same: bool = True) -> None:
        user = seed.row(
            "org.app_user",
            org_id=bank.org,
            external_id=f"kc-edit-{n}",
            username=f"edit-{n}",
            display_name=f"Edit {n}",
        )
        seat(seed, bank, user)
        asker = dataclasses.replace(bank, user=user)
        q = asker.ask(text)
        await drain()
        # Each person's chips in their own order and with their own origin: the reading counts.
        theirs = [dict(c, origin="user") for c in reversed(chips)] if same else chips[:1]
        edit_plan(asker, q, theirs)
        await drain()

    await corrected_by(1)
    await corrected_by(2)
    # Someone reading it another way does not count toward the same correction.
    await corrected_by(3, same=False)
    assert proposed() == []
    await corrected_by(4)
    [(origin, status, metric_ids)] = proposed()
    assert origin == "agent_suggested" and status in ("draft", "pending_review")
    du_no = seed.one(
        "SELECT id FROM context.metric WHERE data_space_id = %s AND code = 'DU_NO'", bank.space
    )
    assert [str(m) for m in metric_ids] == [str(du_no)]
    # A fourth person agreeing adds nothing: the Data Space has that example on its way.
    await corrected_by(5)
    assert len(proposed()) == 1


@pytest.mark.req("AC-01-07-07")
async def test_an_answer_is_sealed_with_its_receipt_or_not_written_at_all(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from services.worker_agent import receipts

    bank = _bank(seed, warehouse, monkeypatch)
    text, broken = "Dư nợ theo vùng tháng 9/2026", "Dư nợ tháng 9/2026"
    _agent(
        monkeypatch,
        Agent(
            {
                text: _step("query_metric", metric="DU_NO", group_by=["vung"], period="2026-09"),
                broken: _step("query_metric", metric="DU_NO", period="2026-09"),
            }
        ),
    )
    q = bank.ask(text)
    await drain()
    status, kind, _, figures, _, answer = answer_of(seed, q)
    assert (status, kind) == ("answered", "data") and figures
    # Sealed in the transaction that wrote the answer: both rows were last written by it.
    sealed_at, sha, same_transaction = seed.one(
        "SELECT r.sealed_at, r.receipt_sha256, r.xmin::text = a.xmin::text"
        " FROM qa.answer_receipt r JOIN qa.answer a ON a.id = r.answer_id"
        " WHERE r.answer_id = %s",
        answer,
    )
    assert sealed_at is not None and len(sha) == 64 and same_transaction

    # A receipt that cannot be written takes the answer with it: nothing half-sealed is kept.
    async def fail(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("the receipt could not be written")

    monkeypatch.setattr(receipts, "seal", fail)
    lost = bank.ask(broken)
    # The handler may raise (the relay retries it later) or record the failure: either way.
    with contextlib.suppress(RuntimeError):
        await drain()
    assert seed.one("SELECT count(*) FROM qa.answer WHERE question_id = %s", lost) == 0

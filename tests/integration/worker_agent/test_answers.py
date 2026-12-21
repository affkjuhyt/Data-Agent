"""The bank the worker-agent suites ask questions of: a credit Data Space over a PostgreSQL source
(a schema of the test server reached as a read-only login), its semantic layer and certified
metrics, and the scripted model the agent answers with (`Agent`, `script`, `step`).

Until wave 2 (25/11/2026) this module also held the rule path's end-to-end tests; the rule path is
gone, and what it guarded is tested on the agent's path (test_agent_every_question.py)."""

from __future__ import annotations

import datetime
import json
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import psycopg2
import pytest
from sqlalchemy import select

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog
from libs.dataagent_db.outbox_relay import OutboxTableSource
from services.worker_agent import policy_backtests, questions
from services.worker_agent.agentic import blocks as b
from services.worker_agent.agentic import plan as p
from services.worker_agent.llm import ModelUnavailable, Reply
from services.worker_agent.main import run_once
from services.worker_agent.query.executor import run_query
from services.worker_agent.query.secrets import StaticReader

from .conftest import Seed

pytestmark = [pytest.mark.integration]

PASSWORD = "loans-reader"


@pytest.fixture(scope="module")
def warehouse(ddl_server: dict[str, str]) -> dict[str, Any]:
    dsn = ddl_server["dataagent"]
    conn = psycopg2.connect(dsn)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS bank CASCADE")
        cur.execute("CREATE SCHEMA bank")
        cur.execute("CREATE TABLE bank.branch (code text PRIMARY KEY, region_name text)")
        cur.execute(
            "CREATE TABLE bank.loan (branch_code text, group_code int, balance numeric(18,2), "
            "product_code text, as_of_date date)"
        )
        cur.execute(
            "INSERT INTO bank.branch VALUES ('HN1','Miền Bắc'),('HN2','Miền Bắc'),('SG1','Miền Nam'),"
            # A branch with no loan yet: its region has no figure in any period.
            "('DN1','Miền Trung')"
        )
        cur.execute(
            "INSERT INTO bank.loan VALUES "
            # 31/08: an older balance that must not be summed with September's.
            "('HN1',1,500,'TD','2026-08-31'),"
            "('HN1',1,800,'TD','2026-09-30'),('HN1',3,200,'TD','2026-09-30'),"
            "('HN2',1,1000,'TD','2026-09-30'),"
            "('SG1',1,900,'TD','2026-09-30'),('SG1',4,100,'TD','2026-09-30'),"
            # Internal lending is excluded by the metric's own filter.
            "('SG1',5,5000,'NOI_BO','2026-09-30')"
        )
        # Monthly revenue as an ingest leaves it: the month is text, not a date.
        cur.execute("CREATE TABLE bank.revenue (region text, net_revenue numeric, month text)")
        cur.execute(
            "INSERT INTO bank.revenue VALUES "
            "('HCM',125,'2026-09'),('HN',95,'2026-09'),('HN',40,'2026-08')"
        )
        cur.execute(
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'loans_reader') THEN "
            "CREATE ROLE loans_reader LOGIN; END IF; END $$"
        )
        cur.execute("ALTER ROLE loans_reader PASSWORD %s", (PASSWORD,))
        cur.execute("GRANT USAGE ON SCHEMA bank TO loans_reader")
        cur.execute("GRANT SELECT ON ALL TABLES IN SCHEMA bank TO loans_reader")
    conn.close()
    parts = urlsplit(dsn)
    return {"host": parts.hostname, "port": parts.port, "database": parts.path.lstrip("/")}


@dataclass
class Bank:
    org: uuid.UUID
    space: uuid.UUID
    user: uuid.UUID
    npl: uuid.UUID
    loans: uuid.UUID
    seed: Seed

    def ask(
        self,
        text: str,
        *,
        knowledge_mode: str = "latest",
        as_of: str | None = None,
        knowledge_at: str | None = None,
        conversation: uuid.UUID | None = None,
        seq: int = 1,
        audience: str | None = None,
        payload: dict[str, Any] | None = None,
        answer_depth: str = "fast",
    ) -> uuid.UUID:
        conv = conversation or self.seed.row(
            "qa.conversation", org_id=self.org, data_space_id=self.space, user_id=self.user
        )
        question = self.seed.row(
            "qa.question",
            org_id=self.org,
            conversation_id=conv,
            seq=seq,
            text=text,
            knowledge_mode=knowledge_mode,
            as_of=as_of,
            knowledge_at=knowledge_at,
            answer_depth=answer_depth,
        )
        self.seed.row(
            "qa.outbox",
            org_id=self.org,
            aggregate_type="question",
            aggregate_id=question,
            event_type="question.received",
            payload=json.dumps(
                {"question_id": str(question), "user_id": str(self.user)}
                | ({"audience": audience} if audience else {})
                | (payload or {})
            ),
        )
        return question


def build(seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> Bank:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ngân hàng thử")
    user = seed.row("org.app_user", org_id=org, external_id="kc-a", username="a", display_name="A")
    owner = seed.row("org.app_user", org_id=org, external_id="kc-o", username="o", display_name="O")
    space = seed.row("org.data_space", org_id=org, code="DS-TD", name="Tín dụng", steward_id=user)
    ref = f"secret/tenants/{org}/sources/bank"
    source = seed.row(
        "catalog.source",
        org_id=org,
        data_space_id=space,
        name="Kho tín dụng",
        kind="postgresql",
        host=warehouse["host"],
        port=warehouse["port"],
        database_name=warehouse["database"],
        conn_options=json.dumps({"schema": "bank", "sslmode": "disable"}),
        secret_ref=ref,
        mode="federated",
        status="active",
    )
    monkeypatch.setattr(
        questions, "_secrets", StaticReader({ref: {"user": "loans_reader", "password": PASSWORD}})
    )

    def dataset(table: str, history: str) -> uuid.UUID:
        return seed.row(
            "catalog.dataset",
            org_id=org,
            data_space_id=space,
            source_id=source,
            origin="source",
            schema_name="bank",
            table_name=table,
            history_kind=history,
            enabled=True,
        )

    loans, branches = dataset("loan", "snapshot"), dataset("branch", "none")
    loan_e = seed.row(
        "context.semantic_entity",
        org_id=org,
        data_space_id=space,
        code="khoan_vay",
        name="Khoản vay",
        primary_dataset_id=loans,
        key_columns=["branch_code"],
    )
    branch_e = seed.row(
        "context.semantic_entity",
        org_id=org,
        data_space_id=space,
        code="chi_nhanh",
        name="Chi nhánh",
        primary_dataset_id=branches,
        key_columns=["code"],
    )
    for code, expr in (
        ("no_xau", "SUM(CASE WHEN group_code >= 3 THEN balance ELSE 0 END)"),
        ("du_no", "SUM(balance)"),
    ):
        seed.row(
            "context.semantic_measure",
            org_id=org,
            data_space_id=space,
            entity_id=loan_e,
            code=code,
            name=code,
            expression=expr,
            aggregation="sum",
            additivity="semi",
        )
    region = seed.row(
        "context.semantic_dimension",
        org_id=org,
        data_space_id=space,
        entity_id=branch_e,
        code="vung",
        name="vùng",
        expression="region_name",
    )
    product_dim = seed.row(
        "context.semantic_dimension",
        org_id=org,
        data_space_id=space,
        entity_id=loan_e,
        code="san_pham",
        name="sản phẩm",
        expression="product_code",
    )
    seed.row(
        "context.semantic_dimension",
        org_id=org,
        data_space_id=space,
        entity_id=loan_e,
        code="ngay",
        name="ngày",
        expression="as_of_date",
        is_time=True,
    )
    seed.row(
        "context.relationship",
        org_id=org,
        data_space_id=space,
        from_dataset_id=loans,
        from_columns=["branch_code"],
        to_dataset_id=branches,
        to_columns=["code"],
        cardinality="many_to_one",
        status="active",
    )
    seed.row(
        "context.value_index",
        org_id=org,
        data_space_id=space,
        dimension_id=region,
        value_code="Miền Bắc",
        value_label="Miền Bắc",
        label_norm="mien bac",
    )
    seed.row(
        "context.value_index",
        org_id=org,
        data_space_id=space,
        dimension_id=region,
        value_code="Miền Nam",
        value_label="Miền Nam",
        label_norm="mien nam",
    )
    seed.row(
        "context.value_index",
        org_id=org,
        data_space_id=space,
        dimension_id=region,
        value_code="Miền Trung",
        value_label="Miền Trung",
        label_norm="mien trung",
    )

    def metric(code: str, name: str, expression: str) -> uuid.UUID:
        m = seed.row(
            "context.metric",
            org_id=org,
            data_space_id=space,
            code=code,
            owner_id=owner,
            current_version=1,
            status="active",
        )
        seed.row(
            "context.metric_version",
            org_id=org,
            metric_id=m,
            version=1,
            display_name=name,
            expression=expression,
            unit="%" if code == "NPL_RATIO" else "tỷ đồng",
            period_semantics="end_of_period",
            status="certified",
            certified_by=owner,
            certified_at="2026-06-01T00:00:00Z",
            valid_from="2026-06-01T00:00:00Z",
            allowed_dimensions=[region, product_dim],
            filters=json.dumps([{"dimension": "san_pham", "op": "!=", "values": ["NOI_BO"]}]),
        )
        return m

    npl = metric("NPL_RATIO", "Tỷ lệ nợ xấu", "no_xau / du_no * 100")
    metric("DU_NO", "Dư nợ", "du_no")
    return Bank(org, space, user, npl, loans, seed)


def seat(seed: Seed, bank: Bank, user: Any) -> None:
    """`user` may ask in the bank's space. A space is closed to everyone but its steward until
    someone is seated in it (query/scope.can_ask_data_space)."""
    role = seed.row(
        "org.role",
        org_id=bank.org,
        code=f"ASK-{uuid.uuid4().hex[:6]}",
        name="Ask",
        capabilities=["ask"],
    )
    seed.row(
        "org.data_space_member",
        org_id=bank.org,
        data_space_id=bank.space,
        principal_type="user",
        principal_id=user,
        role_id=role,
    )


def activate(
    bank: Bank, *, freshness: str = "fresh", metrics: tuple[str, ...] = ("NPL_RATIO",)
) -> uuid.UUID:
    seed = bank.seed
    owner, steward = (
        seed.row("org.app_user", org_id=bank.org, external_id=f"kc-{n}", username=n, display_name=n)
        for n in ("po", "ps")
    )
    # An active product carries its eval set (UC-07-10); what is in it does not matter here.
    eval_set = seed.row(
        "eval.eval_set",
        org_id=bank.org,
        data_space_id=bank.space,
        subject_type="context",
        name="Tín dụng",
    )
    product = seed.row(
        "context.data_product",
        org_id=bank.org,
        data_space_id=bank.space,
        code="tin_dung",
        name="Tín dụng",
        description="Nợ xấu và dư nợ",
        period_grain="month",
        period_from="2024-01-01",
        owner_id=owner,
        steward_id=steward,
        freshness_statement="Cập nhật ngày làm việc kế tiếp",
        scope_entities=json.dumps([]),
        status="draft",
    )
    for code in metrics:
        seed.row(
            "context.data_product_member",
            org_id=bank.org,
            data_product_id=product,
            member_kind="metric",
            member_ref=seed.one(
                "SELECT id FROM context.metric WHERE data_space_id = %s AND code = %s",
                bank.space,
                code,
            ),
        )
    seed.row(
        "context.data_product_member",
        org_id=bank.org,
        data_product_id=product,
        member_kind="dataset",
        member_ref=bank.loans,
        role="primary",
        sla_kind="max_age",
        sla_max_age="P1D",
        freshness_state=freshness,
    )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.data_product SET status = 'active', activated_by = %s, activated_at = now(),"
            " sample_questions = %s, eval_set_id = %s WHERE id = %s",
            (
                str(owner),
                json.dumps([{"text": f"q{i}"} for i in range(10)]),
                str(eval_set),
                str(product),
            ),
        )
    return product


async def drain() -> None:
    # question.received and plan.edited both come from qa.outbox.
    source = OutboxTableSource(schema="qa", event_types=frozenset(questions.HANDLERS))
    while await run_once(source, questions.HANDLERS, batch=50):
        pass


def answer_of(seed: Seed, question: uuid.UUID) -> tuple[Any, ...]:
    return seed.one(  # type: ignore[return-value]
        "SELECT q.status, a.kind, a.text, a.figures, a.product_scope, a.id FROM qa.question q "
        "JOIN qa.answer a ON a.question_id = q.id WHERE q.id = %s",
        question,
    )


def edit_plan(bank: Bank, question: uuid.UUID, chips: list[dict[str, Any]]) -> uuid.UUID:
    """What PATCH /v1/questions/{id}/plan writes (qa/routes.py edit_question_plan)."""
    seed = bank.seed
    version = seed.one("SELECT max(version) + 1 FROM qa.plan WHERE question_id = %s", question)
    plan = seed.row(
        "qa.plan",
        org_id=bank.org,
        question_id=question,
        version=version,
        chips=json.dumps(chips),
        steps=json.dumps([]),
        edited_by_user=True,
    )
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE qa.question SET status = 'planning' WHERE id = %s", (str(question),))
    seed.row(
        "qa.outbox",
        org_id=bank.org,
        aggregate_type="plan",
        aggregate_id=plan,
        event_type="plan.edited",
        payload=json.dumps(
            {"plan_id": str(plan), "question_id": str(question), "version": version}
        ),
    )
    return plan


class FakeGateway:
    """Stands in for LiteLLM: answers every call from a fixed reading, and a call whose model the
    reading does not fit is unavailable, as the real gateway makes it once its retry is spent."""

    def __init__(self, content: dict[str, Any]) -> None:
        self.content = content
        self.calls: list[str] = []

    async def json_chat(
        self, role: str, system: str, user: str, output: type[Any], *, max_tokens: int = 800
    ) -> Any:
        from pydantic import ValidationError

        from services.worker_agent.llm import ModelUnavailable, Reply

        self.calls.append(role)
        try:
            content = output.model_validate(self.content)
        except ValidationError as exc:
            raise ModelUnavailable("the answer does not fit") from exc
        return Reply(content, model="planner", tokens=120, latency_ms=5)


def watch(bank: Bank, rule: dict[str, Any], scope: dict[str, Any] | None = None) -> None:
    """The risk team's threshold watch on NPL (monitor.monitor, as WatchCreatePage writes it)."""
    bank.seed.row(
        "monitor.monitor",
        org_id=bank.org,
        data_space_id=bank.space,
        owner_id=bank.user,
        metric_id=bank.npl,
        scope_filter=json.dumps(scope or {}),
        rule_kind="threshold",
        rule=json.dumps(rule),
        schedule_cron="0 8 * * *",
        status="active",
    )


def _hold_back(bank: Bank, *, acknowledged: bool = False) -> None:
    """A high-severity rule on the loans table failed its last check (BR-116)."""
    rule = bank.seed.row(
        "ingest.quality_rule",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        column_name="balance",
        kind="range",
        params=json.dumps({"max": 4000}),
        severity="high",
        created_by=bank.user,
    )
    extra: dict[str, Any] = (
        {
            "acknowledged_by": bank.user,
            "acknowledged_at": datetime.datetime.now(datetime.UTC),
            "acknowledged_note": "Khoản 5000 đã được kiểm, dùng tiếp",
        }
        if acknowledged
        else {}
    )
    bank.seed.row(
        "ingest.quality_result",
        org_id=bank.org,
        rule_id=rule,
        run_kind="manual",
        passed=False,
        violations=1,
        **extra,
    )
    with bank.seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.dataset SET quality_state = 'blocked' WHERE id = %s", (str(bank.loans),)
        )


SAID = {"headline": "Trả lời.", "blocks": [{"type": "markdown", "content": "Đây là kết quả."}]}


async def test_ac_11_02_02_policy_backtest_replays_runs_and_records_affected_owner(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # AC-11-02-02: :backtest replays the seven-day window and records changed runs/owners.
    bank = build(seed, warehouse, monkeypatch)
    activate(bank)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE org.app_user SET attributes = %s::jsonb WHERE id = %s",
            (json.dumps({"branch": "HN1"}), str(bank.user)),
        )
    policy = seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Backtest branch policy",
        kind="row",
        condition_expr="branch_code = :user.branch",
        status="draft",
    )
    agent_run = uuid.uuid4()
    async with scoped_session("svc_query", bank.org, bank.user) as session:
        source = await session.scalar(
            select(catalog.Source).where(catalog.Source.data_space_id == bank.space)
        )
        assert source is not None
    outcome = await run_query(
        org_id=bank.org,
        data_space_id=bank.space,
        principal_id=bank.user,
        source=source,
        sql="SELECT branch_code, balance FROM bank.loan WHERE as_of_date = '2026-09-30'",
        secrets=StaticReader({source.secret_ref: {"user": "loans_reader", "password": PASSWORD}}),
        caller_kind="agent_run",
        caller_id=agent_run,
    )
    assert outcome.ok, outcome.error
    # A run the guard refused never ran: the backtest never replays it.
    refused = await run_query(
        org_id=bank.org,
        data_space_id=bank.space,
        principal_id=bank.user,
        source=source,
        sql="DELETE FROM bank.loan",
        secrets=StaticReader({source.secret_ref: {"user": "loans_reader", "password": PASSWORD}}),
        caller_kind="agent_run",
        caller_id=agent_run,
    )
    assert not refused.ok
    backtest = seed.row(
        "governance.policy_backtest",
        org_id=bank.org,
        policy_kind="access",
        policy_id=policy,
        window_from=datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=7),
        window_to=datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=1),
    )
    seed.row(
        "governance.outbox",
        org_id=bank.org,
        aggregate_type="policy_backtest",
        aggregate_id=backtest,
        event_type=policy_backtests.EVENT_TYPE,
        payload=json.dumps({"backtest_id": str(backtest), "requested_by": str(bank.user)}),
    )
    source = OutboxTableSource(
        schema="governance", event_types=frozenset(policy_backtests.HANDLERS)
    )
    assert await run_once(source, policy_backtests.HANDLERS) == 1
    assert (
        seed.one("SELECT matched_count FROM governance.policy_backtest WHERE id = %s", backtest)
        == 1
    )
    assert (
        seed.one(
            "SELECT changed_result_count FROM governance.policy_backtest WHERE id = %s", backtest
        )
        == 1
    )
    assert (
        seed.one("SELECT blocked_count FROM governance.policy_backtest WHERE id = %s", backtest)
        == 0
    )
    assert str(agent_run) in [
        str(value)
        for value in seed.one(
            "SELECT affected_agent_ids FROM governance.policy_backtest WHERE id = %s", backtest
        )
    ]
    warning_event = seed.row(
        "governance.outbox",
        org_id=bank.org,
        aggregate_type="access_policy",
        aggregate_id=policy,
        event_type=policy_backtests.IMPACT_WARNING,
        payload=json.dumps(
            {
                "policy_id": str(policy),
                "data_space_id": str(bank.space),
                "changed_result_count": 1,
                "affected_agent_ids": [str(bank.user)],
            }
        ),
    )
    assert await run_once(source, policy_backtests.HANDLERS) == 1
    assert (
        seed.one("SELECT title FROM notify.notification WHERE source_ref = %s", warning_event)
        == "Quyền dữ liệu sắp thay đổi"
    )


async def test_ac_11_02_03_column_and_mask_policies_are_applied_before_result_storage(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    # AC-11-02-03: hidden and masked values never reach the answer/query-result consumers.
    bank = build(seed, warehouse, monkeypatch)
    source_id = seed.one("SELECT source_id FROM catalog.dataset WHERE id = %s", bank.loans)
    # A covered table is read only with its columns in the catalog, so the hidden one can be left
    # out of the rewritten read (query/scope.py); a schema scan writes them like this.
    for ordinal, (name, kind) in enumerate(
        (
            ("branch_code", "string"),
            ("group_code", "integer"),
            ("balance", "decimal"),
            ("product_code", "string"),
            ("as_of_date", "date"),
        )
    ):
        seed.row(
            "catalog.column_meta",
            org_id=bank.org,
            dataset_id=bank.loans,
            dataset_version=1,
            name=name,
            ordinal=ordinal,
            data_type=kind,
            normalized_type=kind,
        )
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Ẩn dư nợ thô",
        kind="column",
        columns=["balance"],
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=bank.user,
    )
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Che mã chi nhánh",
        kind="mask",
        columns=["branch_code"],
        mask_method="last4",
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=bank.user,
    )
    async with scoped_session("svc_query", bank.org, bank.user) as session:
        source = await session.get(catalog.Source, source_id)
        assert source is not None
    secrets = StaticReader({source.secret_ref: {"user": "loans_reader", "password": PASSWORD}})

    async def run(sql: str) -> Any:
        return await run_query(
            org_id=bank.org,
            data_space_id=bank.space,
            principal_id=bank.user,
            source=source,
            sql=sql,
            secrets=secrets,
            caller_kind="ad_hoc",
            caller_id=uuid.uuid4(),
        )

    # The policies rewrite the read itself (query/scope.py): the masked column arrives masked,
    # filters included, and is what the result stores.
    outcome = await run(
        "SELECT branch_code FROM bank.loan WHERE group_code = 1 ORDER BY branch_code LIMIT 1"
    )
    assert outcome.ok, outcome.error
    assert [column["name"] for column in outcome.columns] == ["branch_code"]
    assert outcome.rows[0] == ["****HN1"]
    stored_columns, stored_rows = seed.one(
        "SELECT columns, rows FROM query.query_result WHERE query_run_id = %s",
        outcome.query_run_id,
    )
    assert [column["name"] for column in stored_columns] == ["branch_code"]
    assert stored_rows == [["****HN1"]]
    # The hidden column is not in the table the query sees: asking for it fails, nothing stored.
    hidden = await run("SELECT branch_code, balance FROM bank.loan LIMIT 1")
    assert not hidden.ok
    assert (
        seed.one(
            "SELECT count(*) FROM query.query_result WHERE query_run_id = %s", hidden.query_run_id
        )
        == 0
    )


class Agent:
    """The model as a script (every question is the agent's since 25/11/2026): the planner's plan for each question as asked, the reporter's one
    composition; anything else (review, memory, the reviewer of the draft) is away."""

    def __init__(self, plans: dict[str, Any], *, down: bool = False) -> None:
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
            plan = self.plans[asked]
            # Several plans for one question: one per turn (an edited plan asks again).
            if isinstance(plan, list):
                plan = plan.pop(0) if len(plan) > 1 else plan[0]
            return Reply(output.model_validate(plan), "agent-main", 100, 5)
        if role == "planner" and output.__name__ == "ExecutorReply":
            # The executor asked to write a step's arguments again: the planner's, unchanged, so
            # a tool's own argument check is what the step ends with.
            planned = user.split("Tham số kế hoạch: ", 1)[1].split("\n</step>", 1)[0]
            return Reply(output.model_validate({"args": json.loads(planned)}), "agent-main", 10, 1)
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


def script(monkeypatch: pytest.MonkeyPatch, agent: Agent | None) -> None:
    """The model every turn of the test is answered with: a script, or none at all."""
    monkeypatch.setattr(questions, "_gateway", agent)
    monkeypatch.setattr(questions, "_gateway_read", True)


def step(tool: str, **args: Any) -> dict[str, Any]:
    """A plan of one step, as the planner writes it."""
    return {
        "goal": "g",
        "mode": "analyze",
        "steps": [{"id": "s1", "tool": tool, "instruction": tool, "args": args}],
    }


# The bank's usual questions as the planner reads them, for the suites that need an answer to work
# on (an export, a replay, a cache hit): `script(monkeypatch, Agent(dict(BANK_PLANS)))`.
BANK_PLANS: dict[str, dict[str, Any]] = {
    "Tỷ lệ nợ xấu theo vùng tháng 9/2026": step(
        "query_metric", metric="NPL_RATIO", group_by=["vung"], period="2026-09"
    ),
    "Tỷ lệ nợ xấu tháng 9/2026": step("query_metric", metric="NPL_RATIO", period="2026-09"),
    "Dư nợ theo vùng tháng 9/2026": step(
        "query_metric", metric="DU_NO", group_by=["vung"], period="2026-09"
    ),
    "Tỷ lệ nợ xấu theo vùng": step("query_metric", metric="NPL_RATIO", group_by=["vung"]),
    # Worded without a period, so prepare probes no coverage and the turn's one query run is the
    # answer's (a suite that reads "the" run of a question); the planner names September.
    "Dư nợ theo vùng": step("query_metric", metric="DU_NO", group_by=["vung"], period="2026-09"),
    "Tỷ lệ nợ xấu": step("query_metric", metric="NPL_RATIO", period="2026-09"),
}

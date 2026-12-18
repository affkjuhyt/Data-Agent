"""The exploratory SQL path's deterministic parts (docs/design/agent.md §9, DeepEye-SQL): linking a question to
the Data Space's tables, checking each candidate before it runs, and voting on the results."""

from __future__ import annotations

import uuid

import pytest

from services.worker_agent.sqlgen.check import fingerprint, problems
from services.worker_agent.sqlgen.schema import Col, Fk, Schema, Tbl, link
from services.worker_agent.sqlgen.vote import signature, vote

pytestmark = [pytest.mark.unit]

LOANS = Tbl(
    uuid.uuid4(),
    "workspace",
    "credit_loan",
    "Dư nợ khoản vay",
    (
        Col("loan_id", "Mã khoản vay", "string"),
        Col("branch_code", "Mã chi nhánh", "string"),
        Col("product", "Sản phẩm", "string", samples=("Thẻ tín dụng", "Vay mua nhà")),
        Col("balance", "Dư nợ", "decimal"),
        Col("as_of_date", "Ngày số liệu", "date"),
    ),
)
BRANCHES = Tbl(
    uuid.uuid4(),
    "workspace",
    "branch",
    "Chi nhánh",
    (
        Col("code", "Mã chi nhánh", "string"),
        Col("city", "Thành phố", "string", samples=("Hà Nội",)),
    ),
)
PRICES = Tbl(
    uuid.uuid4(), "workspace", "gold_price", "Giá vàng", (Col("close", "Giá đóng cửa", "decimal"),)
)
SCHEMA = Schema(
    tables=[LOANS, BRANCHES, PRICES],
    fks=[Fk(LOANS.dataset_id, ("branch_code",), BRANCHES.dataset_id, ("code",))],
)


def test_a_question_is_linked_to_the_tables_it_names_and_their_keys() -> None:
    linked = link("Tổng dư nợ thẻ tín dụng ở Hà Nội", SCHEMA)
    # Dư nợ → loans; "Hà Nội" is a value of branch.city; the join comes with them.
    assert [t.name for t in linked.tables] == ["credit_loan", "branch"]
    assert linked.fks == SCHEMA.fks
    assert ("branch", "city", "Hà Nội") in linked.values
    assert ("credit_loan", "product", "Thẻ tín dụng") in linked.values


def test_a_value_said_in_part_links_its_column() -> None:
    # R1-05: "Hồ Chí Minh" is the column value "TP. Hồ Chí Minh".
    cities = Tbl(
        uuid.uuid4(),
        "workspace",
        "city_sales",
        "Doanh số",
        (Col("city", "Nơi bán", "string", samples=("TP. Hồ Chí Minh", "Hà Nội")),),
    )
    linked = link("doanh số ở Hồ Chí Minh", Schema(tables=[cities], fks=[]))
    assert ("city_sales", "city", "TP. Hồ Chí Minh") in linked.values


def test_a_question_about_nothing_in_the_tables_links_nothing() -> None:
    assert link("Fed nói gì về lạm phát", SCHEMA).tables == []


CHECKED = link("dư nợ theo thành phố", SCHEMA)


def test_a_candidate_that_reads_only_the_linked_tables_passes() -> None:
    sql = (
        "SELECT b.city, SUM(l.balance) AS du_no FROM workspace.credit_loan AS l "
        "JOIN workspace.branch AS b ON b.code = l.branch_code GROUP BY b.city"
    )
    assert problems(sql, CHECKED, "postgres") == []


def test_sql_fingerprints_match_across_whitespace() -> None:
    a = "SELECT SUM(amount) FROM dw.fact_sales_quota WHERE year = 2013"
    b = "select   sum(amount)  from  dw.fact_sales_quota where year=2013 ;"
    assert fingerprint(a, "postgres") == fingerprint(b, "postgres")
    assert fingerprint(a, "postgres") != fingerprint(
        "SELECT SUM(sales_amount) FROM dw.fact_internet_sales WHERE year = 2013", "postgres"
    )


@pytest.mark.parametrize(
    ("sql", "said"),
    [
        ("SELEC balance FROM workspace.credit_loan", "không phân tích được"),
        ("DELETE FROM workspace.credit_loan", "chỉ đọc"),
        ("SELECT close FROM workspace.gold_price", "workspace.gold_price"),
        ("SELECT amount FROM workspace.credit_loan", "amount"),
        ("SELECT * FROM workspace.credit_loan", "SELECT *"),
    ],
)
def test_a_candidate_gets_an_instruction_for_what_is_wrong(sql: str, said: str) -> None:
    found = problems(sql, CHECKED, "postgres")
    assert found and any(said in p for p in found), found


def test_results_that_agree_up_to_order_and_rounding_have_one_signature() -> None:
    a = signature([["Hà Nội", "1200.0000001"], ["HCM", 900]])
    b = signature([["HCM", "900.00"], ["Hà Nội", 1200]])
    assert a == b and a != signature([["Hà Nội", 1201], ["HCM", 900]])


@pytest.mark.parametrize(
    ("agreeing", "decision"),
    # 6/6 answers; 3/6 to 5/6 answer asking to check (24/11: 0 of 9 right at 4/6 and 5/6).
    [(6, "answer"), (5, "review"), (4, "review"), (3, "review"), (2, "ask"), (0, "failed")],
)
def test_the_vote_follows_the_design_thresholds(agreeing: int, decision: str) -> None:
    # Six candidates: `agreeing` give the same table, the others differ or fail.
    same = [["x", 1]]
    results: list[list[list[object]] | None] = [same] * agreeing
    results += [[["x", i + 10]] for i in range(min(2, 6 - agreeing))] if agreeing else []
    results += [None] * (6 - len(results))
    v = vote(results)
    assert v.decision == decision
    if agreeing:
        assert v.confidence == pytest.approx(agreeing / 6) and v.winner == 0


@pytest.mark.parametrize(
    "sql",
    [
        # Every way of reading a whole row reads the columns the model was never shown.
        "SELECT l.* FROM workspace.credit_loan AS l",
        "SELECT COUNT(DISTINCT l.*) FROM workspace.credit_loan AS l",
        "SELECT to_jsonb(l) FROM workspace.credit_loan AS l",
        "SELECT l FROM workspace.credit_loan AS l",
        "SELECT row_to_json(credit_loan) FROM workspace.credit_loan",
        # PostgreSQL folds unquoted names: L is the alias l.
        "SELECT L FROM workspace.credit_loan AS l",
        "SELECT COUNT(L) FROM workspace.credit_loan AS l",
        # The alias is a column name of another table, not of the one it names: still the row.
        "SELECT code FROM workspace.credit_loan AS code",
        "SELECT b FROM workspace.credit_loan AS l JOIN workspace.branch AS b "
        "ON l.branch_code = b.code",
        "SELECT x.l FROM (SELECT l FROM workspace.credit_loan AS l) AS x",
    ],
)
def test_a_whole_row_is_never_read(sql: str) -> None:
    assert problems(sql, CHECKED, "postgres"), sql


def test_an_alias_named_like_its_own_column_reads_that_column() -> None:
    sql = "SELECT branch_code FROM workspace.credit_loan AS branch_code"
    assert problems(sql, CHECKED, "postgres") == []


def test_count_star_is_still_a_count() -> None:
    assert problems("SELECT COUNT(*) AS n FROM workspace.credit_loan", CHECKED, "postgres") == []


def test_examples_and_joins_name_only_readable_tables() -> None:
    from services.worker_agent.sqlgen.schema import readable

    hidden = Tbl(uuid.uuid4(), "workspace", "salary", "Lương", (Col("amount", "Lương", "decimal"),))
    full = Schema(
        tables=[LOANS, BRANCHES],
        fks=[*SCHEMA.fks, Fk(LOANS.dataset_id, ("x",), hidden.dataset_id, ("y",))],
        examples=[
            (
                "Dư nợ theo chi nhánh",
                "SELECT branch_code, SUM(balance) FROM workspace.credit_loan GROUP BY 1",
            ),
            ("Lương trung bình", "SELECT AVG(amount) FROM workspace.salary"),
            ("Không đọc được", "SELEC"),
        ],
    )
    kept = readable(full, "postgres")
    assert [q for q, _ in kept.examples] == ["Dư nợ theo chi nhánh"]
    assert kept.fks == SCHEMA.fks


@pytest.mark.parametrize(
    ("sql", "dialect"),
    [
        # A name in another database or catalog: `other.workspace.credit_loan` is not ours.
        ("SELECT balance FROM other.workspace.credit_loan", "postgres"),
        ("SELECT balance FROM otherdb.workspace.credit_loan", "tsql"),
        # A table function reads outside the source (ClickHouse url/remote).
        ("SELECT a FROM url('http://x/data.csv', CSV, 'a String')", "clickhouse"),
        ("SELECT a FROM remote('host:9000', db.t)", "clickhouse"),
    ],
)
def test_nothing_outside_the_linked_tables_is_read(sql: str, dialect: str) -> None:
    assert problems(sql, CHECKED, dialect), sql


def test_a_word_of_a_tables_label_links_it_when_the_phrase_is_not_said() -> None:
    # "mua qua Internet" does not say "Bán qua Internet", but its distinctive word does.
    sales = Tbl(
        uuid.uuid4(),
        "public",
        "fact_internet_sales",
        "Bán qua Internet",
        # Its columns carry only their technical names, as AdventureWorks' do.
        (
            Col("customer_key", "customer_key", "integer"),
            Col("order_quantity", "order_quantity", "integer"),
        ),
    )
    customers = Tbl(
        uuid.uuid4(),
        "public",
        "dim_customer",
        "Khách hàng",
        (Col("customer_key", "customer_key", "integer"),),
    )
    other = Tbl(
        uuid.uuid4(), "public", "fact_finance", "Tài chính", (Col("amount", "amount", "decimal"),)
    )
    linked = link(
        "Có bao nhiêu khách hàng mua qua Internet năm 2013",
        Schema((sales, customers, other), ()),
    )
    assert {t.name for t in linked.tables} == {"fact_internet_sales", "dim_customer"}


def test_common_words_of_a_label_link_nothing() -> None:
    # "qua", "năm", "bao" and the like are in every question: only a distinctive word counts.
    other = Tbl(
        uuid.uuid4(),
        "public",
        "fact_finance",
        "Số liệu qua năm",
        (Col("amount", "amount", "decimal"),),
    )
    assert (
        link("Có bao nhiêu khách hàng mua qua Internet năm 2013", Schema((other,), ())).tables == []
    )


def test_a_statement_the_source_refused_is_diagnosed_then_rewritten() -> None:
    import asyncio

    from services.worker_agent.llm import Reply
    from services.worker_agent.sqlgen.generate import Candidate, Diagnosis, diagnose_and_repair

    asked: list[str] = []

    class Model:
        async def json_chat(self, role, system, user, output, **_):  # type: ignore[no-untyped-def]
            asked.append(user)
            if output is Diagnosis:
                return Reply(Diagnosis(reasoning="the city is on the branch table"), "m", 5, 1)
            return Reply(output(sql="SELECT 1 FROM a.b;"), "m", 7, 1)

    fixed = asyncio.run(
        diagnose_and_repair(
            Model(),  # type: ignore[arg-type]
            "dư nợ theo thành phố",
            CHECKED,
            "postgres",
            Candidate("skeleton", "SELECT city FROM a.loans", tokens=3),
            'column "city" does not exist',
        )
    )
    assert fixed.sql == "SELECT 1 FROM a.b"
    assert fixed.tokens == 3 + 5 + 7
    assert "does not exist" in asked[0] and "the city is on the branch table" in asked[1]


TRIPS = Tbl(
    uuid.uuid4(),
    "public",
    "yellow_trip",
    "Chuyến taxi vàng",
    (
        Col("tpep_pickup_datetime", "Giờ đón", "timestamp"),
        Col("trip_distance", "Quãng đường", "decimal"),
        Col("day_of_service", "Ngày", "date"),
    ),
)


@pytest.mark.parametrize(
    "where",
    [
        "y.tpep_pickup_datetime BETWEEN '2024-01-01' AND '2024-03-31'",
        "tpep_pickup_datetime <= '2024-03-31' AND tpep_pickup_datetime >= '2024-01-01'",
        "y.tpep_pickup_datetime BETWEEN CAST('2024-01-01' AS DATE) AND CAST('2024-03-31' AS DATE)",
    ],
)
def test_a_moment_bounded_by_a_bare_last_day_is_sent_back(where: str) -> None:
    # DS-TLC (02/12/2026): six ways of writing agreed on 250 trips over 100 miles, the 31st of
    # March after midnight left out; there are 252.
    sql = f"SELECT COUNT(*) AS n FROM public.yellow_trip AS y WHERE {where}"
    from services.worker_agent.sqlgen.schema import Linked

    found = problems(sql, Linked([TRIPS], [], []), "postgres")
    assert found and "< '2024-04-01'" in found[0]


def test_a_moment_bounded_by_the_next_day_or_a_date_column_passes() -> None:
    from services.worker_agent.sqlgen.schema import Linked

    linked = Linked([TRIPS], [], [])
    ok = (
        "SELECT COUNT(*) AS n FROM public.yellow_trip WHERE tpep_pickup_datetime >= '2024-01-01'"
        " AND tpep_pickup_datetime < '2024-04-01'"
    )
    assert problems(ok, linked, "postgres") == []
    day = "SELECT COUNT(*) AS n FROM public.yellow_trip WHERE day_of_service <= '2024-03-31'"
    assert problems(day, linked, "postgres") == []

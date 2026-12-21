"""Data products and the answers on them (UC-07-13, worker_agent/product_scope.py), on the bank of
test_answers.py with its active product "Tín dụng" (NPL_RATIO):
* a metric of the product losing its certification suspends the product, says why, tells its
  owner and steward, and a question asked then is out of scope "data product đang tạm ngưng"
  (AC-07-13-04);
* an answer reading a metric outside every active product is out_of_scope with "Ngoài phạm vi
  data product" on the answer and on each figure, and keeps its receipt (AC-07-13-07, decided
  13/12/2026); one inside is in_scope, its receipt naming the product."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import product_scope, schema_changes

from .conftest import Seed
from .test_answers import Agent, Bank, activate, answer_of, build, drain
from .test_answers import script as _agent
from .test_answers import step as _step
from .test_answers import warehouse as warehouse

pytestmark = [pytest.mark.integration]

RATIO = "Tỷ lệ nợ xấu theo vùng tháng 9/2026"
BALANCE = "Dư nợ theo vùng tháng 9/2026"
PLANS = {
    RATIO: _step("query_metric", metric="NPL_RATIO", group_by=["vung"], period="2026-09"),
    BALANCE: _step("query_metric", metric="DU_NO", group_by=["vung"], period="2026-09"),
}


@pytest.fixture
def bank(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Bank:
    made = build(seed, warehouse, monkeypatch)
    _agent(monkeypatch, Agent(dict(PLANS)))
    return made


def _scope(seed: Seed, question: uuid.UUID) -> tuple[Any, ...]:
    return seed.one(  # type: ignore[return-value]
        "SELECT a.product_scope, a.data_product_id, a.figures, a.blocks::text,"
        " (SELECT r.data_product_id FROM qa.answer_receipt r WHERE r.answer_id = a.id),"
        " (SELECT count(*) FROM qa.answer_receipt r WHERE r.answer_id = a.id)"
        " FROM qa.answer a WHERE a.question_id = %s",
        question,
    )


@pytest.mark.req("AC-07-13-07")
async def test_an_answer_outside_every_active_product_is_labelled_and_keeps_its_receipt(
    seed: Seed, bank: Bank
) -> None:
    product = activate(bank, metrics=("NPL_RATIO",))
    inside, outside = bank.ask(RATIO), bank.ask(BALANCE)
    await drain()
    status, kind, said, *_ = answer_of(seed, inside)
    assert (status, kind) == ("answered", "data"), said
    scope, product_id, figures, _, receipt_product, receipts = _scope(seed, inside)
    assert (scope, product_id, receipt_product, receipts) == ("in_scope", product, product, 1)
    assert all("scope_note" not in f for f in figures)

    status, kind, said, *_ = answer_of(seed, outside)
    assert (status, kind) == ("answered", "data"), said
    scope, product_id, figures, blocks, receipt_product, receipts = _scope(seed, outside)
    assert (scope, product_id) == ("out_of_scope", None)
    # The label on the answer and on every figure, which carries it to sessions and reports.
    assert "Ngoài phạm vi data product" in blocks
    assert figures and all(f["scope_note"] == "Ngoài phạm vi data product" for f in figures)
    # AE-05 stands: a receipt, naming no product.
    assert (receipts, receipt_product) == (1, None)


async def test_a_data_space_without_a_data_product_answers_not_applicable(
    seed: Seed, bank: Bank
) -> None:
    asked = bank.ask(BALANCE)
    await drain()
    assert _scope(seed, asked)[0] == "not_applicable"


@pytest.mark.req("AC-07-13-04")
async def test_a_metric_losing_its_certification_suspends_its_product_and_says_so(
    seed: Seed, bank: Bank
) -> None:
    product = activate(bank, metrics=("NPL_RATIO",))
    owner, steward = seed.one(  # type: ignore[misc]
        "SELECT owner_id, steward_id FROM context.data_product WHERE id = %s", product
    )
    # NPL_RATIO loses its certification (a removed column broke it, schema_changes.py).
    await product_scope.member_decertified(
        Event(
            uuid.uuid4(),
            bank.org,
            product_scope.METRIC_DECERTIFIED,
            "metric",
            bank.npl,
            {"metric_id": str(bank.npl)},
        )
    )
    status, reason = seed.one(  # type: ignore[misc]
        "SELECT status, suspended_reason FROM context.data_product WHERE id = %s", product
    )
    assert (status, reason) == ("suspended", "metric_decertified")
    told = seed.all(
        "SELECT user_id, title, body FROM notify.notification WHERE source_ref = %s", product
    )
    assert {row[0] for row in told} == {owner, steward}
    assert all("NPL_RATIO" in body and "tạm ngưng" in title for _, title, body in told)
    # A question asked now is out of the product, saying it is suspended.
    asked = bank.ask(RATIO)
    await drain()
    scope, _, figures, blocks, _, _ = _scope(seed, asked)
    assert scope == "out_of_scope"
    assert "Ngoài phạm vi data product: data product đang tạm ngưng" in blocks
    assert all(f["scope_note"].endswith("data product đang tạm ngưng") for f in figures)


@pytest.mark.req("AC-07-13-04")
async def test_a_certified_version_broken_by_a_removed_column_announces_the_metric_decertified(
    seed: Seed, bank: Bank
) -> None:
    from libs.dataagent_db import scoped_session

    async with scoped_session(schema_changes.CONTEXT_ROLE, bank.org) as session:
        broken = await schema_changes.mark_versions_broken(session, bank.loans, ["group_code"])
    assert "NPL_RATIO" in broken
    assert seed.one(
        "SELECT payload->>'metric_id' FROM context.outbox WHERE event_type = 'metric.decertified'"
        " AND aggregate_id = %s",
        bank.npl,
    ) == str(bank.npl)


async def test_a_dataset_certification_revoked_suspends_the_products_built_on_it(
    seed: Seed, bank: Bank
) -> None:
    product = activate(bank, metrics=("NPL_RATIO",))
    await product_scope.member_decertified(
        Event(
            uuid.uuid4(),
            bank.org,
            product_scope.DATASET_REVOKED,
            "dataset_version",
            uuid.uuid4(),
            {"dataset_id": str(bank.loans), "dataset_version_id": str(uuid.uuid4())},
        )
    )
    assert (
        seed.one("SELECT suspended_reason FROM context.data_product WHERE id = %s", product)
        == "dataset_decertified"
    )


async def test_a_figure_not_read_through_a_metric_keeps_the_answer_out_of_the_product(
    seed: Seed, bank: Bank
) -> None:
    activate(bank, metrics=("NPL_RATIO",))
    npl_version = seed.one(
        "SELECT id::text FROM context.metric_version WHERE metric_id = %s", bank.npl
    )
    governed = {"key": "F1", "value": "3.5", "metric_version_id": npl_version}
    written = {"key": "F2", "value": "12", "metric_version_id": None}
    alone = await product_scope.classify(bank.org, bank.space, [governed])
    assert alone.scope == "in_scope"
    mixed = await product_scope.classify(bank.org, bank.space, [governed, written])
    assert (mixed.scope, mixed.note) == ("out_of_scope", product_scope.OUTSIDE)


@pytest.mark.req("AC-07-13-09")
async def test_a_product_just_activated_is_in_force_for_the_next_question_within_a_minute(
    seed: Seed, bank: Bank
) -> None:
    # Before: no product, the answer is not_applicable.
    before = bank.ask(RATIO)
    await drain()
    assert _scope(seed, before)[0] == "not_applicable"
    product = activate(bank, metrics=("NPL_RATIO",))
    # Asked right after activation: nothing is cached, the scope is read when the answer is made.
    after = bank.ask(RATIO, conversation=None)
    await drain()
    scope, product_id, *_ = _scope(seed, after)
    assert (scope, product_id) == ("in_scope", product)
    waited = seed.one(
        "SELECT extract(epoch FROM a.created_at - p.activated_at) FROM qa.answer a,"
        " context.data_product p WHERE a.question_id = %s AND p.id = %s",
        after,
        product,
    )
    assert 0 <= float(waited) <= 60

"""An asker held to some rows is offered only the members their rows hold (invariant 13,
semantic/visible_members): in the turn's vocabulary and the exploratory SQL prompt. Whoever sees
the whole space keeps the index as it is, with no query asked."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db import scoped_session
from services.worker_agent.semantic import visible_members
from services.worker_agent.semantic.loader import load
from services.worker_agent.sqlgen.space import load_space

from . import test_answers
from .conftest import Seed
from .test_answers import Bank, build
from .test_column_masking import catalogue_columns

warehouse = test_answers.warehouse

pytestmark = [pytest.mark.integration]


def index(bank: Bank, *codes: str) -> None:
    dimension = bank.seed.one(
        "SELECT id FROM context.semantic_dimension WHERE data_space_id = %s AND code = 'san_pham'",
        bank.space,
    )
    for code in codes:
        bank.seed.row(
            "context.value_index",
            org_id=bank.org,
            data_space_id=bank.space,
            dimension_id=dimension,
            value_code=code,
            value_label=code,
            label_norm=code.lower(),
        )


def held_to(bank: Bank, branches: list[str]) -> uuid.UUID:
    user = bank.seed.row(
        "org.app_user",
        org_id=bank.org,
        external_id=f"kc-{uuid.uuid4().hex[:6]}",
        username=f"u-{uuid.uuid4().hex[:6]}",
        display_name="Chi nhánh",
    )
    role = bank.seed.row(
        "org.role",
        org_id=bank.org,
        code=f"ASK-{uuid.uuid4().hex[:6]}",
        name="Ask",
        capabilities=["ask"],
    )
    bank.seed.row(
        "org.data_space_member",
        org_id=bank.org,
        data_space_id=bank.space,
        principal_type="user",
        principal_id=user,
        role_id=role,
        row_scope=json.dumps({"branch_code": branches}),
    )
    return user


def runs(seed: Seed, question: uuid.UUID) -> int:
    return int(
        seed.one(  # type: ignore[arg-type]
            "SELECT count(*) FROM query.query_run WHERE caller_kind = 'question' AND caller_id = %s",
            question,
        )
    )


async def members_for(bank: Bank, user: uuid.UUID, question: uuid.UUID) -> Any:
    async with scoped_session("svc_qa", bank.org, user) as session:
        layer = await load(session, bank.space)
        await visible_members.bound(session, layer, bank.space, user, question)
        space = await load_space(session, bank.space, user, members=visible_members.samples(layer))
    return layer, space


def product_samples(space: Any) -> tuple[str, ...]:
    loan = next(t for t in space.schema.tables if t.name == "loan")
    return next(col.samples for col in loan.columns if col.name == "product_code")


async def test_a_row_scope_keeps_only_the_members_its_rows_hold(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    catalogue_columns(seed, bank)
    index(bank, "TD", "NOI_BO")  # internal lending is SG1's alone
    question = uuid.uuid4()
    layer, space = await members_for(bank, held_to(bank, ["HN1"]), question)
    assert {(v.dimension_code, v.value_code) for v in layer.vocabulary.values} == {
        ("san_pham", "TD")
    }
    # The region is the branch table's, which has no branch_code to hold it to HN1: the query
    # cannot be bound, and the dimension keeps no member at all.
    assert not any(v.dimension_code == "vung" for v in layer.vocabulary.values)
    assert product_samples(space) == ("TD",)
    # What was read for the asker is on record, as every read of the turn is.
    assert runs(seed, question) == 2


async def test_whoever_sees_the_whole_space_keeps_the_index_with_no_query(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    catalogue_columns(seed, bank)
    index(bank, "TD", "NOI_BO")
    question = uuid.uuid4()
    layer, space = await members_for(bank, bank.user, question)
    assert {"TD", "NOI_BO", "Miền Trung"} <= {v.value_code for v in layer.vocabulary.values}
    assert not layer.members_bounded and set(product_samples(space)) >= {"TD", "NOI_BO"}
    assert runs(seed, question) == 0


async def test_an_asker_held_to_some_rows_is_not_shown_the_whole_tables_profile(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    catalogue_columns(seed, bank)
    # No member indexed for the product, only the scan's most common values of its column.
    source = seed.one("SELECT source_id FROM catalog.dataset WHERE id = %s", bank.loans)
    column = seed.one(
        "SELECT id FROM catalog.column_meta WHERE dataset_id = %s AND name = 'product_code'",
        bank.loans,
    )
    scan = seed.row(
        "catalog.scan_run",
        org_id=bank.org,
        source_id=source,
        kind="schema",
        trigger="initial",
        status="succeeded",
    )
    seed.row(
        "catalog.column_profile",
        org_id=bank.org,
        column_id=column,
        scan_run_id=scan,
        sample_rows=7,
        top_values='[{"value": "NOI_BO", "count": 1}, {"value": "TD", "count": 6}]',
    )
    _, whole = await members_for(bank, bank.user, uuid.uuid4())
    assert set(product_samples(whole)) >= {"TD", "NOI_BO"}
    _, held = await members_for(bank, held_to(bank, ["HN1"]), uuid.uuid4())
    assert "NOI_BO" not in product_samples(held)

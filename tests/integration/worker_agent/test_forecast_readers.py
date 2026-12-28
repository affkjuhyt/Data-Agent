"""Whether the asker, as the agent, may read a model version's figures (forecast_readers.py over
libs/forecast_release/readers), on the bank of test_answers.py: its series read loans as the
metric owner."""

from __future__ import annotations

import json
import types
import uuid
from typing import Any

import pytest

from libs.forecast_release import readers
from services.worker_agent import forecast_readers

from .conftest import Seed
from .test_answers import Bank, build, warehouse  # noqa: F401  (fixture)
from .test_digest_alerts import member

pytestmark = [pytest.mark.integration, pytest.mark.security]


@pytest.fixture
def bank(seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> Bank:  # noqa: F811
    return build(seed, warehouse, monkeypatch)


def _policy(
    bank: Bank, applies_to: dict[str, Any], condition: str = "region = 'north'"
) -> uuid.UUID:
    return bank.seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name=f"Chính sách {uuid.uuid4().hex[:4]}",
        kind="row",
        condition_expr=condition,
        applies_to=json.dumps(applies_to),
        status="active",
        simulated_at="2026-09-01T08:00:00Z",
        activated_at="2026-09-01T09:00:00Z",
        activated_by=bank.user,
    )


def _version(bank: Bank, *held: readers.Policy) -> Any:
    return types.SimpleNamespace(
        model_card={
            readers.SERIES_TABLES: [str(bank.loans)],
            readers.READ_AS: str(bank.user),
            readers.POLICY_HASH: readers.policy_hash(held),
        }
    )


async def _may(bank: Bank, reader: uuid.UUID, version: Any) -> bool:
    return await forecast_readers.may_read(bank.org, bank.space, reader, version, "NPL_RATIO")


async def test_the_series_reader_and_a_whole_table_reader_read(bank: Bank) -> None:
    version = _version(bank)
    assert await _may(bank, bank.user, version)
    assert await _may(bank, member(bank), version)


async def test_a_row_scope_or_a_policy_for_the_agent_alone_is_narrower(bank: Bank) -> None:
    version = _version(bank)
    assert not await _may(
        bank, member(bank, row_scope=json.dumps({"branch_code": ["HN1"]})), version
    )
    _policy(bank, {"actors": ["agent"]})
    assert not await _may(bank, member(bank), version)
    assert await _may(bank, bank.user, version)


async def test_the_policies_it_was_read_under_and_no_attribute_of_the_reader(bank: Bank) -> None:
    everyone = _policy(bank, {})
    reader = member(bank)
    assert await _may(bank, reader, _version(bank, readers.policy(everyone, 1, "region = 'north'")))
    branch = _policy(bank, {}, condition="branch_code = :user.branch")
    both = (readers.policy(everyone, 1, None), readers.policy(branch, 1, None))
    assert not await _may(bank, reader, _version(bank, *both))

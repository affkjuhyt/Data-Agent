"""BR-111 in the asker's layer (semantic/loader.load): someone else's personal table is not even
named (no metric, measure, dimension, member or table name); its creator keeps all of it; a session
with no asker sees no personal table. A deleted table is out of every layer."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from libs.dataagent_db import scoped_session
from services.worker_agent.semantic.loader import SpaceLayer, load

from . import test_answers
from .conftest import Seed
from .test_answers import Bank, build

warehouse = test_answers.warehouse

pytestmark = [pytest.mark.integration]


async def layer_of(bank: Bank, user: uuid.UUID | None) -> SpaceLayer:
    async with scoped_session("svc_qa", bank.org, user) as session:
        return await load(session, bank.space)


def codes(layer: SpaceLayer) -> set[str]:
    """The metrics the asker is offered: in force and not withheld."""
    return {
        m.code
        for m in layer.vocabulary.metrics
        if m.metric_id in layer.versions and m.metric_id not in layer.blocked_metric_ids
    }


async def test_someone_elses_personal_table_is_not_in_the_layer(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    assert {"NPL_RATIO", "DU_NO"} <= codes(await layer_of(bank, bank.user))
    creator = seed.row(
        "org.app_user", org_id=bank.org, external_id="kc-p", username="p", display_name="P"
    )
    seed.one(
        "UPDATE catalog.dataset SET scope = 'personal', created_by = %s WHERE id = %s RETURNING id",
        creator,
        bank.loans,
    )
    others = await layer_of(bank, bank.user)
    assert bank.loans not in others.datasets
    assert not {"NPL_RATIO", "DU_NO"} & {m.code for m in others.vocabulary.metrics}
    assert not {"NPL_RATIO", "DU_NO"} & {v.metric_code for v in others.versions.values()}
    assert "san_pham" not in {d.code for d in others.vocabulary.dimensions}
    assert "san_pham" not in others.layer.dimensions and "du_no" not in others.layer.measures
    assert not any(v.dimension_code == "san_pham" for v in others.vocabulary.values)
    assert "vung" in {d.code for d in others.vocabulary.dimensions}
    assert "Khoản vay" not in others.table_names and "Chi nhánh" in others.table_names
    mine = await layer_of(bank, creator)
    assert bank.loans in mine.datasets and {"NPL_RATIO", "DU_NO"} <= codes(mine)
    assert bank.loans not in (await layer_of(bank, None)).datasets


async def test_a_deleted_table_is_in_no_ones_layer(
    seed: Seed, warehouse: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    seed.one("UPDATE catalog.dataset SET deleted_at = now() WHERE id = %s RETURNING id", bank.loans)
    # As a disabled table: its metrics stay named and fail when asked, with why.
    assert bank.loans not in (await layer_of(bank, bank.user)).datasets

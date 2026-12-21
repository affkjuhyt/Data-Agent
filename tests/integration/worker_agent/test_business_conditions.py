"""DF-28: the loader puts a Data Space's certified business conditions into the compiler layer, and
each metric's version in force carries the condition codes it references; a condition whose version
is only pending_review is not loaded, so a metric referencing it breaks rather than widens."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db import scoped_session
from services.worker_agent.semantic.loader import load

from .conftest import Seed
from .test_answers import build
from .test_answers import warehouse as warehouse

pytestmark = [pytest.mark.integration]


def _tree(dimension: str, value: str) -> str:
    return json.dumps(
        {"op": "leaf", "leaf": {"dimension": dimension, "op": "=", "values": [value]}}
    )


def _condition(
    seed: Seed, bank: Any, code: str, *, status: str, dimension: str = "vung"
) -> uuid.UUID:
    bc = seed.row(
        "context.business_condition",
        org_id=bank.org,
        data_space_id=bank.space,
        code=code,
        display_name=code.title(),
        current_version=1,
        status="active",
        created_by=bank.user,
    )
    fields: dict[str, object] = {
        "org_id": bank.org,
        "business_condition_id": bc,
        "version": 1,
        "display_name": "v1",
        "tree": _tree(dimension, "x"),
        "status": status,
    }
    if status in ("certified", "superseded"):
        fields |= {
            "certified_by": bank.user,
            "certified_at": "2026-10-01T00:00:00Z",
            "valid_from": "2026-10-01T00:00:00Z",
        }
    seed.row("context.business_condition_version", **fields)
    return bc


def _reference(seed: Seed, bank: Any, codes: list[str]) -> uuid.UUID:
    mv_id = seed.one(
        "SELECT v.id FROM context.metric_version v JOIN context.metric m ON m.id = v.metric_id"
        " WHERE m.code = 'NPL_RATIO' AND m.org_id = %s",
        bank.org,
    )
    seed.all(
        "UPDATE context.metric_version SET business_condition_codes = %s WHERE id = %s RETURNING id",
        codes,
        mv_id,
    )
    return seed.one(
        "SELECT id FROM context.metric WHERE code = 'NPL_RATIO' AND org_id = %s", bank.org
    )  # type: ignore[return-value]


async def test_certified_condition_loads_and_metric_carries_its_code(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    _condition(seed, bank, "CHI_THUC_TE", status="certified")
    npl = _reference(seed, bank, ["CHI_THUC_TE"])
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        space = await load(session, bank.space)
    assert "CHI_THUC_TE" in space.layer.business_conditions
    assert space.versions[npl].business_condition_codes == ("CHI_THUC_TE",)
    # The version in force is carried for the receipt (DF-28 pha 2).
    assert "CHI_THUC_TE" in space.layer.business_condition_version_ids


async def test_pending_condition_is_not_loaded(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    _condition(seed, bank, "CHI_NHAP", status="pending_review")
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        space = await load(session, bank.space)
    assert "CHI_NHAP" not in space.layer.business_conditions


async def test_condition_on_masked_dimension_is_not_loaded(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DF-28 Đ4 / security review: a certified condition filtering on a column masked for the asker
    is left out, so a metric referencing it fails closed instead of filtering on the hidden column."""
    bank = build(seed, warehouse, monkeypatch)
    seed.row(
        "governance.access_policy",
        org_id=bank.org,
        data_space_id=bank.space,
        dataset_id=bank.loans,
        name="Ẩn mã sản phẩm",
        kind="column",
        columns=["product_code"],
        status="active",
        simulated_at="2026-10-17T08:00:00Z",
        activated_at="2026-10-17T09:00:00Z",
        activated_by=bank.user,
    )
    _condition(seed, bank, "CHI_SP", status="certified", dimension="san_pham")
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        space = await load(session, bank.space)
    assert "CHI_SP" not in space.layer.business_conditions

"""AC-04-02-07: a relationship a scan inferred and no person approved is not a join the semantic
compiler takes (semantic/loader.py reads active relationships only)."""

from __future__ import annotations

from typing import Any

import pytest

from libs.dataagent_db import scoped_session
from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic.loader import load

from .conftest import Seed
from .test_answers import build
from .test_answers import warehouse as warehouse

pytestmark = [pytest.mark.integration]


async def _compile_by_region(bank: Any) -> c.Compiled:
    async with scoped_session("svc_qa", bank.org, bank.user) as session:
        layer = await load(session, bank.space)
    version = next(v for v in layer.versions.values() if v.metric_code == "NPL_RATIO")
    return c.compile_metric(c.Request(version, group_by=["vung"]), layer.layer, dialect="postgres")


@pytest.mark.req("AC-04-02-07")
async def test_an_inferred_relationship_not_yet_approved_is_not_joined(
    seed: Seed,
    warehouse: dict[str, Any],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bank = build(seed, warehouse, monkeypatch)
    # The loans-to-branches join, as a scan proposes it: inferred, waiting for review.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.relationship SET origin = 'inferred', status = 'pending_review'"
            " WHERE data_space_id = %s",
            (str(bank.space),),
        )
    with pytest.raises(c.CompileError) as refused:
        await _compile_by_region(bank)
    assert refused.value.code == "NO_JOIN_PATH"
    # Approved by a person (updated_by), it is a join like any other.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.relationship SET status = 'active', updated_by = %s"
            " WHERE data_space_id = %s",
            (str(bank.user), str(bank.space)),
        )
    compiled = await _compile_by_region(bank)
    assert "JOIN" in compiled.sql.upper()

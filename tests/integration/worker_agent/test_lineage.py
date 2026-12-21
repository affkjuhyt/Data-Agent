"""AC-06-05-04: a scenario that makes one table, one metric, one tile, one report and one skill
leaves each of them with at least one lineage edge to its inputs (worker_agent/lineage.py, and the
edges pipelines.py and session_reports.py already write)."""

from __future__ import annotations

import datetime
import json
import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import metric_changes, pipelines, proposals

from . import test_answers
from .conftest import Seed
from .test_answers import build
from .test_metric_changes import decide, du_no, new_version, preview
from .test_pipelines import DROP_INTERNAL, SELECT, pipeline, request
from .test_pipelines import drain as drain_pipelines
from .test_session_reports import Store, _draft, _refresh, _workspace
from .test_session_reports import store as store

pytestmark = [pytest.mark.integration]

warehouse = test_answers.warehouse


def _inputs(seed: Seed, to_kind: str, to_id: uuid.UUID) -> set[tuple[str, str]]:
    return {
        (kind, str(ref))
        for kind, ref in seed.all(
            "SELECT from_kind, from_id FROM pipeline.lineage_edge"
            " WHERE to_kind = %s AND to_id = %s AND valid_to IS NULL",
            to_kind,
            to_id,
        )
    }


@pytest.mark.req("AC-06-05-04")
async def test_each_object_made_has_a_lineage_edge_to_its_inputs(
    seed: Seed,
    warehouse: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    store: Store,  # noqa: F811
) -> None:
    monkeypatch.setattr(metric_changes, "_today", lambda: datetime.date(2026, 10, 19))
    bank = build(seed, warehouse, monkeypatch)
    loans = ("dataset", str(bank.loans))

    # A table: a pipeline saved over the loans.
    pid = pipeline(bank, [SELECT, DROP_INTERNAL])
    request(bank, pid, pipelines.MATERIALIZE, table_name="khoan_vay_sach", scope="data_space")
    await drain_pipelines()
    table = seed.one("SELECT target_dataset_id FROM pipeline.pipeline WHERE id = %s", pid)
    assert loans in _inputs(seed, "dataset", table)

    # A metric: a version previewed, accepted and certified.
    metric, _ = du_no(bank)
    version = new_version(bank, metric, dims=["vung"])
    await decide(bank, await preview(bank, version), "accepted")
    assert seed.one("SELECT status FROM context.metric_version WHERE id = %s", version) == (
        "certified"
    )
    assert loans in _inputs(seed, "metric", metric)

    # A tile, refreshed; and a report drafted from it.
    ws, tile = _workspace(bank)
    await _refresh(bank, ws, tile)
    assert loans in _inputs(seed, "tile", tile)
    report = await _draft(bank, ws, [tile])
    assert ("tile", str(tile)) in _inputs(seed, "report", report)

    # A skill whose published version reads the metric.
    skill_id = seed.row(
        "skill.skill",
        org_id=bank.org,
        data_space_id=bank.space,
        code=f"sk-{uuid.uuid4().hex[:6]}",
        name="Phân rã dư nợ",
        category="decomposition",
        owner_id=bank.user,
        scope="data_space",
    )
    skill_version = seed.row(
        "skill.skill_version",
        org_id=bank.org,
        skill_id=skill_id,
        version=1,
        params_schema="{}",
        steps="[]",
        status="pending_review",
        eval_run_id=uuid.uuid4(),
        metric_version_ids=[version],
    )
    await proposals.publish_requested(
        Event(
            uuid.uuid4(),
            bank.org,
            proposals.PUBLISH,
            "skill_version",
            skill_version,
            json.loads(
                json.dumps(
                    {
                        "skill_version_id": skill_version,
                        "skill_id": skill_id,
                        "version": 1,
                        "scope": "data_space",
                        "data_space_id": bank.space,
                        "approval_steps": 1,
                        "eval_run_id": uuid.uuid4(),
                        "requested_by": bank.user,
                        "status": "pending_review",
                    },
                    default=str,
                )
            ),
        )
    )
    proposal = seed.one("SELECT id FROM inbox.proposal WHERE target_ref = %s", skill_version)
    await decide(bank, proposal, "accepted")
    assert seed.one("SELECT status FROM skill.skill_version WHERE id = %s", skill_version) == (
        "published"
    )
    assert ("metric", str(metric)) in _inputs(seed, "skill", skill_id)

    # Every object made has an edge to what it is made from.
    for kind, ref in (
        ("dataset", table),
        ("metric", metric),
        ("tile", tile),
        ("report", report),
        ("skill", skill_id),
    ):
        assert _inputs(seed, kind, ref), f"{kind} {ref} has no lineage edge"

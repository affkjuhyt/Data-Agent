"""Agent Tri thức's ingest run (UC-07-10, worker_agent/knowledge_composer.py): a consolidated
dataset of deposit rates, published again in week 42 with a new column, brings the pages written
from week 41 up to date for review; at most 20 pages a run; one run at a time per Data Space; a
version that changed only its values writes no page version."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import knowledge_composer, proposals

from .conftest import Seed

pytestmark = [pytest.mark.integration]

COLUMNS = ("ngan_hang", "ky_han", "lai_suat")


def _world(seed: Seed) -> dict[str, Any]:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Ngân hàng")
    owner = seed.row("org.app_user", org_id=org, external_id="kc-o", username="o", display_name="O")
    steward = seed.row(
        "org.app_user", org_id=org, external_id="kc-s", username="s", display_name="S"
    )
    space = seed.row(
        "org.data_space", org_id=org, code="DS-TT", name="Thị trường", steward_id=steward
    )
    dataset = seed.row(
        "catalog.dataset",
        org_id=org,
        data_space_id=space,
        origin="consolidated",
        schema_name="market",
        table_name="lai_suat_huy_dong",
        display_name="Lãi suất huy động",
        enabled=True,
    )
    week_41 = seed.row(
        "catalog.dataset_version",
        org_id=org,
        dataset_id=dataset,
        version=1,
        schema_hash="a" * 64,
        valid_from="2026-10-05T00:00:00Z",
        # A consolidated version names who published it (BR-156).
        created_by=steward,
    )
    for ordinal, name in enumerate(COLUMNS, 1):
        seed.row(
            "catalog.column_meta",
            org_id=org,
            dataset_id=dataset,
            dataset_version=1,
            name=name,
            ordinal=ordinal,
            data_type="text",
            normalized_type="string",
        )
    return {
        "org": org,
        "owner": owner,
        "steward": steward,
        "space": space,
        "dataset": dataset,
        "week_41": week_41,
    }


def _publish(seed: Seed, w: dict[str, Any], version: int, *, new_column: str | None) -> uuid.UUID:
    """Week 42 of the dataset: a new column, or the same columns with new values (reload)."""
    row = seed.row(
        "catalog.dataset_version",
        org_id=w["org"],
        dataset_id=w["dataset"],
        version=version,
        schema_hash=("b" if new_column else "a") * 64,
        change_kind="additive" if new_column else "reload",
        valid_from="2026-10-12T00:00:00Z",
        created_by=w["steward"],
    )
    if new_column:
        seed.row(
            "catalog.column_meta",
            org_id=w["org"],
            dataset_id=w["dataset"],
            dataset_version=version,
            name=new_column,
            ordinal=len(COLUMNS) + 1,
            data_type="text",
            normalized_type="string",
        )
    return row


def page_on(seed: Seed, w: dict[str, Any], dataset_version: uuid.UUID) -> uuid.UUID:
    """A served page of the Data Space written from a version of the dataset."""
    page = seed.row(
        "context.knowledge_page",
        org_id=w["org"],
        data_space_id=w["space"],
        kind="topic",
        subject_kind="topic",
        slug=f"lai-suat-{uuid.uuid4().hex[:8]}",
        title="Lãi suất huy động",
        owner_id=w["owner"],
    )
    version = seed.row(
        "context.knowledge_page_version",
        org_id=w["org"],
        page_id=page,
        origin="manual",
        body="{{claim:c1}}",
        created_by=w["owner"],
    )
    source = seed.row(
        "context.knowledge_source_link",
        org_id=w["org"],
        page_version_id=version,
        source_kind="dataset_version",
        source_ref=dataset_version,
        dataset_version_id=dataset_version,
        source_label="Lãi suất huy động",
        content_sha256="a" * 64,
        data_space_id=w["space"],
    )
    seed.row(
        "context.knowledge_claim",
        org_id=w["org"],
        page_version_id=version,
        anchor="c1",
        statement="Ngân hàng B niêm yết lãi suất cao nhất nhóm.",
        source_link_id=source,
        valid_from="2026-10-05",
    )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.knowledge_page_version SET status = 'pending_review' WHERE id = %s",
            (str(version),),
        )
        cur.execute(
            "UPDATE context.knowledge_page_version SET status = 'reviewed', reviewed_by = %s,"
            " reviewed_at = now() WHERE id = %s",
            (str(w["steward"]), str(version)),
        )
    return page


def published(w: dict[str, Any], dataset_version: uuid.UUID) -> Event:
    return Event(
        uuid.uuid4(),
        w["org"],
        knowledge_composer.PUBLISHED,
        "dataset_version",
        dataset_version,
        {"dataset_version_id": str(dataset_version)},
    )


@pytest.mark.req("AC-07-10-01")
async def test_a_new_structure_published_is_one_ingest_run_and_a_page_version_for_review(
    seed: Seed,
) -> None:
    w = _world(seed)
    page = page_on(seed, w, w["week_41"])
    week_42 = _publish(seed, w, 2, new_column="kenh")
    await knowledge_composer.published(published(w, week_42))
    [(run, kind, trigger, event, status, changed)] = seed.all(
        "SELECT id, kind, trigger, trigger_event, status, pages_changed"
        " FROM context.knowledge_run WHERE data_space_id = %s",
        w["space"],
    )
    assert (kind, trigger, event, status, changed) == (
        "ingest",
        "event",
        "acquire.dataset.published",
        "completed",
        1,
    )
    version, v_status, origin, note, parent = seed.one(  # type: ignore[misc]
        "SELECT id, status, origin, change_note, parent_version_id FROM"
        " context.knowledge_page_version WHERE page_id = %s AND knowledge_run_id = %s",
        page,
        run,
    )
    assert (v_status, origin) == ("pending_review", "ingest")
    assert "thêm cột kenh" in note
    # It cites the week 42 version; the page still serves the week 41 one until accepted.
    assert (
        seed.one(
            "SELECT dataset_version_id FROM context.knowledge_source_link WHERE page_version_id = %s",
            version,
        )
        == week_42
    )
    assert (
        seed.one("SELECT current_version_id FROM context.knowledge_page WHERE id = %s", page)
        == parent
    )
    # The page owner gets the knowledge_page proposal with the difference and the new policy.
    [(outbox_id, payload)] = seed.all(
        "SELECT id, payload FROM context.outbox WHERE aggregate_id = %s"
        " AND event_type = 'knowledge_page_version.submitted'",
        version,
    )
    await proposals.knowledge_page_submitted(
        Event(
            outbox_id,
            w["org"],
            "knowledge_page_version.submitted",
            "knowledge_page_version",
            version,
            payload,
        )
    )
    kind, target, assignee, diff = seed.one(  # type: ignore[misc]
        "SELECT kind, target_ref, assignee_id, diff FROM inbox.proposal WHERE org_id = %s",
        w["org"],
    )
    assert (kind, target) == ("knowledge_page", version)
    assert assignee in (None, w["owner"])
    assert diff["structure"] == {"added": ["kenh"], "removed": []}
    assert diff["policy"] == {
        "required_data_space_ids": [str(w["space"])],
        "classification": "internal",
    }


@pytest.mark.req("AC-07-10-01")
async def test_a_data_space_runs_one_ingest_at_a_time(seed: Seed) -> None:
    w = _world(seed)
    page_on(seed, w, w["week_41"])
    week_42 = _publish(seed, w, 2, new_column="kenh")
    seed.row(
        "context.knowledge_run",
        org_id=w["org"],
        data_space_id=w["space"],
        kind="ingest",
        trigger="manual",
        status="writing",
    )
    # The event is tried again later, never run beside the one going.
    with pytest.raises(knowledge_composer.Busy):
        await knowledge_composer.published(published(w, week_42))
    assert (
        seed.one("SELECT count(*) FROM context.knowledge_run WHERE data_space_id = %s", w["space"])
        == 1
    )


@pytest.mark.req("AC-07-10-06")
async def test_twenty_six_pages_reached_write_twenty_and_defer_six(seed: Seed) -> None:
    w = _world(seed)
    pages = [page_on(seed, w, w["week_41"]) for _ in range(26)]
    week_42 = _publish(seed, w, 2, new_column="kenh")
    await knowledge_composer.published(published(w, week_42))
    status, analyzed, changed, deferred, limit = seed.one(  # type: ignore[misc]
        "SELECT status, pages_analyzed, pages_changed, pages_deferred, page_limit"
        " FROM context.knowledge_run WHERE data_space_id = %s",
        w["space"],
    )
    assert (status, analyzed, changed, deferred, limit) == ("partial", 26, 20, 6, 20)
    written = seed.one(
        "SELECT count(*) FROM context.knowledge_page_version WHERE page_id = ANY(%s::uuid[])"
        " AND origin = 'ingest'",
        [str(p) for p in pages],
    )
    assert written == 20
    # The next run takes the six left; the twenty with an open version wait for review.
    await knowledge_composer.published(published(w, week_42))
    assert (
        seed.one(
            "SELECT count(*) FROM context.knowledge_page_version WHERE page_id = ANY(%s::uuid[])"
            " AND origin = 'ingest'",
            [str(p) for p in pages],
        )
        == 26
    )


async def test_a_version_with_only_new_values_writes_no_page_version(seed: Seed) -> None:
    w = _world(seed)
    page = page_on(seed, w, w["week_41"])
    week_42 = _publish(seed, w, 2, new_column=None)
    await knowledge_composer.published(published(w, week_42))
    status, skipped, changed = seed.one(  # type: ignore[misc]
        "SELECT status, sources_skipped_unchanged, pages_changed FROM context.knowledge_run"
        " WHERE data_space_id = %s",
        w["space"],
    )
    assert (status, skipped, changed) == ("completed", 1, 0)
    assert (
        seed.one("SELECT count(*) FROM context.knowledge_page_version WHERE page_id = %s", page)
        == 1
    )

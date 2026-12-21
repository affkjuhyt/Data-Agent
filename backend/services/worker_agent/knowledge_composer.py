"""Agent Tri thức's ingest run (UC-07-10): a new version of a dataset that knowledge pages are
written from brings those pages up to date, for review.

Triggered by `acquire.dataset.published` (a consolidated dataset version, P14) and by
POST /v1/knowledge-runs kind ingest naming a dataset_version. Per Data Space whose served pages
cite an earlier version of that dataset (a source link on it, or a figure bound to the dataset):

* One ingest run at a time per Data Space (the partial unique index on knowledge_run). An event
  that finds one running is retried later, never run beside it.
* Only the values changed (same schema_hash, or change_kind reload): no page version is written.
  The placeholders read the latest figures when the page is shown, and a placeholder pinned to a
  period keeps its own (AC-07-10-03). The source counts as skipped unchanged.
* The structure changed: each page gets an `ingest` version that cites the new dataset version,
  with the columns added and removed in its change note. Its claims, figures and links are copied.
  It goes straight to pending_review, and the page owner gets the knowledge_page proposal with the
  difference and the policy the page would have (AC-07-10-01). Nothing is served until a person
  accepts it. The wording stays the served version's: the reviewer edits it if the change asks
  for it.
* At most page_limit pages (20 by default, BR-166) are written a run. The rest are counted in
  pages_deferred, the run ends partial, and the next run of that source picks them up
  (AC-07-10-06).

A source is a dataset version: raw crawl records are not knowledge until they are consolidated
(BR-154), and the api refuses them before a run is queued.
"""

from __future__ import annotations

import datetime
import hashlib
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog, context, org
from libs.dataagent_db.outbox_relay import Event

logger = logging.getLogger(__name__)

ROLE = "svc_context"
CATALOG_ROLE = "svc_catalog"
PUBLISHED = "acquire.dataset.published"
SERVED = ("active", "stale")
CLASSIFICATION_RANK = {"public": 0, "internal": 1, "confidential": 2, "restricted": 3}


class Busy(RuntimeError):
    """Another ingest run of the Data Space is going: the event is tried again later."""


@dataclass(frozen=True)
class Source:
    dataset_version_id: uuid.UUID
    dataset_id: uuid.UUID
    version: int
    schema_hash: str
    change_kind: str
    name: str
    created_by: uuid.UUID | None


@dataclass
class Outcome:
    run_id: uuid.UUID
    status: str = "completed"
    analyzed: int = 0
    written: list[uuid.UUID] = field(default_factory=list)
    deferred: int = 0
    unchanged: bool = False


async def _source(org_id: uuid.UUID, dataset_version_id: uuid.UUID) -> Source | None:
    async with scoped_session(CATALOG_ROLE, org_id) as session:
        row = (
            await session.execute(
                select(catalog.DatasetVersion, catalog.Dataset)
                .join(catalog.Dataset, catalog.Dataset.id == catalog.DatasetVersion.dataset_id)
                .where(catalog.DatasetVersion.id == dataset_version_id)
            )
        ).first()
    if row is None:
        return None
    version, dataset = row
    return Source(
        version.id,
        dataset.id,
        version.version,
        version.schema_hash,
        version.change_kind,
        dataset.display_name or dataset.table_name,
        version.created_by,
    )


async def _structure(org_id: uuid.UUID, source: Source, before: set[int]) -> dict[str, list[str]]:
    """The columns the new version added and removed against the versions the pages cite."""
    c = catalog.ColumnMeta
    async with scoped_session(CATALOG_ROLE, org_id) as session:
        rows = (
            await session.execute(
                select(c.name, c.dataset_version, c.removed_in_version).where(
                    c.dataset_id == source.dataset_id
                )
            )
        ).all()

    def present(version: int) -> set[str]:
        return {
            name
            for name, added, removed in rows
            if added <= version and (removed is None or removed > version)
        }

    now = present(source.version)
    old = set().union(*(present(v) for v in before)) if before else set()
    return {"added": sorted(now - old), "removed": sorted(old - now)}


async def _affected(
    org_id: uuid.UUID, source: Source
) -> dict[uuid.UUID, list[tuple[context.KnowledgePage, set[int]]]]:
    """Per Data Space, the served pages citing an earlier version of the dataset, with the
    numbers of the dataset versions they cite; the most read first."""
    link = context.KnowledgeSourceLink
    async with scoped_session(CATALOG_ROLE, org_id) as session:
        versions: dict[uuid.UUID, int] = dict(
            (
                await session.execute(
                    select(catalog.DatasetVersion.id, catalog.DatasetVersion.version).where(
                        catalog.DatasetVersion.dataset_id == source.dataset_id
                    )
                )
            )
            .tuples()
            .all()
        )
    earlier = [v for v in versions if v != source.dataset_version_id]
    out: dict[uuid.UUID, list[tuple[context.KnowledgePage, set[int]]]] = {}
    async with scoped_session(ROLE, org_id) as session:
        pages = (
            await session.scalars(
                select(context.KnowledgePage)
                .where(
                    context.KnowledgePage.status.in_(SERVED),
                    context.KnowledgePage.current_version_id.is_not(None),
                    or_(
                        context.KnowledgePage.current_version_id.in_(
                            select(link.page_version_id).where(link.dataset_version_id.in_(earlier))
                        ),
                        context.KnowledgePage.current_version_id.in_(
                            select(context.KnowledgeFigure.page_version_id).where(
                                context.KnowledgeFigure.dataset_id == source.dataset_id
                            )
                        ),
                    ),
                )
                .order_by(context.KnowledgePage.read_count_30d.desc(), context.KnowledgePage.id)
            )
        ).all()
        for page in pages:
            cited = (
                await session.scalars(
                    select(link.dataset_version_id).where(
                        link.page_version_id == page.current_version_id,
                        link.dataset_version_id.in_(earlier),
                    )
                )
            ).all()
            session.expunge(page)
            out.setdefault(page.data_space_id, []).append(
                (page, {versions[v] for v in cited if v is not None})
            )
    return out


async def _claim(
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    source: Source,
    *,
    run_id: uuid.UUID | None,
    trigger: str,
    trigger_event: str | None,
    created_by: uuid.UUID | None,
) -> context.KnowledgeRun:
    kr = context.KnowledgeRun
    try:
        async with scoped_session(ROLE, org_id) as session:
            if run_id is not None:
                row = await session.scalar(
                    update(kr)
                    .where(kr.id == run_id, kr.status == "queued")
                    .values(status="analyzing", started_at=datetime.datetime.now(datetime.UTC))
                    .returning(kr)
                )
                if row is None:
                    raise Busy(f"run {run_id} is not queued")
                session.expunge(row)
                return row
            row = kr(
                id=uuid7(),
                org_id=org_id,
                data_space_id=space_id,
                kind="ingest",
                trigger=trigger,
                trigger_event=trigger_event,
                source_kind="dataset_version",
                source_ref=source.dataset_version_id,
                status="analyzing",
                started_at=datetime.datetime.now(datetime.UTC),
                created_by=created_by,
            )
            session.add(row)
            await session.flush()
            await session.refresh(row)
            session.expunge(row)
            return row
    except IntegrityError as exc:
        raise Busy(f"an ingest run of {space_id} is going") from exc


def _policy(sources: list[context.KnowledgeSourceLink]) -> dict[str, Any]:
    """The policy the page takes once this version is served (BR-163)."""
    return {
        "required_data_space_ids": sorted({str(s.data_space_id) for s in sources}),
        "classification": max(
            (s.classification for s in sources),
            key=lambda c: CLASSIFICATION_RANK.get(c, 1),
            default="internal",
        ),
    }


async def _write_version(
    session: AsyncSession,
    org_id: uuid.UUID,
    run: context.KnowledgeRun,
    page: context.KnowledgePage,
    source: Source,
    structure: dict[str, list[str]],
    author: uuid.UUID,
) -> uuid.UUID:
    served = await session.get(context.KnowledgePageVersion, page.current_version_id)
    assert served is not None
    claims = (
        await session.scalars(
            select(context.KnowledgeClaim).where(
                context.KnowledgeClaim.page_version_id == served.id
            )
        )
    ).all()
    figures = (
        await session.scalars(
            select(context.KnowledgeFigure)
            .where(context.KnowledgeFigure.page_version_id == served.id)
            .order_by(context.KnowledgeFigure.id)
        )
    ).all()
    sources = (
        await session.scalars(
            select(context.KnowledgeSourceLink)
            .where(context.KnowledgeSourceLink.page_version_id == served.id)
            .order_by(context.KnowledgeSourceLink.created_at, context.KnowledgeSourceLink.id)
        )
    ).all()
    links = (
        await session.scalars(
            select(context.KnowledgeLink).where(context.KnowledgeLink.from_version_id == served.id)
        )
    ).all()
    added, removed = structure["added"], structure["removed"]
    note = f"{source.name}: phiên bản dataset mới đổi cấu trúc"
    if added:
        note += "; thêm cột " + ", ".join(added)
    if removed:
        note += "; bỏ cột " + ", ".join(removed)
    version = context.KnowledgePageVersion(
        id=uuid7(),
        org_id=org_id,
        page_id=page.id,
        parent_version_id=served.id,
        status="draft",
        origin="ingest",
        body=served.body,
        # No digit in a summary (BR-162 reads one as a handwritten number).
        summary="Nguồn dataset của trang đổi cấu trúc: xem lại trang trước khi phục vụ.",
        change_note=note,
        change_size="minor",
        knowledge_run_id=run.id,
        created_by=author,
    )
    session.add(version)
    await session.flush()
    new_source: dict[uuid.UUID, uuid.UUID] = {}
    written: list[context.KnowledgeSourceLink] = []
    cites_new = False
    for s in sources:
        new_source[s.id] = uuid7()
        on_dataset = s.dataset_version_id is not None and s.source_kind == "dataset_version"
        moved = on_dataset and s.dataset_version_id != source.dataset_version_id
        if moved and cites_new:
            # Two versions of one dataset cite as one: the new one (UNIQUE kind, ref).
            new_source[s.id] = written[-1].id if written else new_source[s.id]
            continue
        row = context.KnowledgeSourceLink(
            id=new_source[s.id],
            org_id=org_id,
            page_version_id=version.id,
            source_kind=s.source_kind,
            source_ref=source.dataset_version_id if moved else s.source_ref,
            source_label=s.source_label,
            dataset_version_id=source.dataset_version_id if moved else s.dataset_version_id,
            external=s.external,
            content_sha256=(
                hashlib.sha256(source.schema_hash.encode()).hexdigest()
                if moved
                else s.content_sha256
            ),
            data_space_id=s.data_space_id,
            classification=s.classification,
            pii_column_refs=s.pii_column_refs,
        )
        cites_new = cites_new or moved
        session.add(row)
        written.append(row)
    await session.flush()
    for c in claims:
        session.add(
            context.KnowledgeClaim(
                id=uuid7(),
                org_id=org_id,
                page_version_id=version.id,
                anchor=c.anchor,
                statement=c.statement,
                subject_key=c.subject_key,
                attribute=c.attribute,
                period=c.period,
                source_link_id=new_source[c.source_link_id],
                valid_from=c.valid_from,
                valid_to=c.valid_to,
                figure_condition=c.figure_condition,
            )
        )
    for f in figures:
        session.add(
            context.KnowledgeFigure(
                id=uuid7(),
                org_id=org_id,
                page_version_id=version.id,
                token=f.token,
                binding_kind=f.binding_kind,
                metric_code=f.metric_code,
                aggregate_code=f.aggregate_code,
                dataset_id=f.dataset_id,
                params=f.params,
                display_format=f.display_format,
                source_link_id=new_source[f.source_link_id],
            )
        )
    for link in links:
        session.add(
            context.KnowledgeLink(
                id=uuid7(),
                org_id=org_id,
                from_version_id=version.id,
                from_page_id=page.id,
                to_page_id=link.to_page_id,
                link_kind=link.link_kind,
            )
        )
    await session.flush()
    # For review at once; the guard trigger checks claims, placeholders and links (BR-161, 162).
    version.proposal_id = uuid7()
    version.status = "pending_review"
    await session.flush()
    session.add(
        context.Outbox(
            id=uuid7(),
            org_id=org_id,
            aggregate_type="knowledge_page_version",
            aggregate_id=version.id,
            event_type="knowledge_page_version.submitted",
            payload={
                "page_id": str(page.id),
                "version_id": str(version.id),
                "version": version.version,
                "data_space_id": str(page.data_space_id),
                "proposal_id": str(version.proposal_id),
                "proposal_kind": "knowledge_page",
                "target_service": "context",
                "assignee_id": str(page.owner_id),
                "created_by": str(author),
                "change_size": version.change_size,
                "origin": version.origin,
                "status": version.status,
                "knowledge_run_id": str(run.id),
                "structure": structure,
                "policy": _policy(written),
                "change_note": note,
            },
        )
    )
    return version.id


async def _has_open_draft(org_id: uuid.UUID, page: context.KnowledgePage) -> bool:
    async with scoped_session(ROLE, org_id) as session:
        found = await session.scalar(
            select(context.KnowledgePageVersion.id).where(
                context.KnowledgePageVersion.page_id == page.id,
                context.KnowledgePageVersion.status.in_(("draft", "pending_review")),
            )
        )
        return found is not None


async def _steward(org_id: uuid.UUID, space_id: uuid.UUID) -> uuid.UUID | None:
    async with scoped_session(ROLE, org_id) as session:
        steward: uuid.UUID | None = await session.scalar(
            select(org.DataSpace.steward_id).where(org.DataSpace.id == space_id)
        )
        return steward


async def compose(
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    source: Source,
    pages: list[tuple[context.KnowledgePage, set[int]]],
    *,
    run_id: uuid.UUID | None = None,
    trigger: str = "event",
    trigger_event: str | None = PUBLISHED,
    created_by: uuid.UUID | None = None,
) -> Outcome:
    """One ingest run of a Data Space for one source."""
    run = await _claim(
        org_id,
        space_id,
        source,
        run_id=run_id,
        trigger=trigger,
        trigger_event=trigger_event,
        created_by=created_by,
    )
    outcome = Outcome(run.id, analyzed=len(pages))
    author = created_by or source.created_by or await _steward(org_id, space_id)
    try:
        cited = set().union(*(versions for _, versions in pages)) if pages else set()
        structure = await _structure(org_id, source, cited)
        unchanged = source.change_kind == "reload" or not (
            structure["added"] or structure["removed"]
        )
        outcome.unchanged = unchanged
        if not unchanged:
            async with scoped_session(ROLE, org_id) as session:
                await session.execute(
                    update(context.KnowledgeRun)
                    .where(context.KnowledgeRun.id == run.id)
                    .values(status="writing")
                )
            for page, _ in pages:
                if len(outcome.written) >= run.page_limit or await _has_open_draft(org_id, page):
                    # Past the run's limit, or a draft of the page is still open (one at a time,
                    # BR-164): the next run takes it.
                    outcome.deferred += 1
                    continue
                # Someone proposes it (inbox.proposal.proposed_by); with no one else, its owner.
                writer = author or page.owner_id
                async with scoped_session(ROLE, org_id, writer) as session:
                    outcome.written.append(
                        await _write_version(session, org_id, run, page, source, structure, writer)
                    )
            if outcome.deferred:
                outcome.status = "partial"
    except Exception:
        await _finish(org_id, run.id, outcome, "failed")
        raise
    await _finish(org_id, run.id, outcome, outcome.status)
    logger.info(
        "worker-agent | knowledge ingest %s of %s: %s, %d pages written, %d deferred%s",
        run.id,
        space_id,
        outcome.status,
        len(outcome.written),
        outcome.deferred,
        ", values only" if outcome.unchanged else "",
    )
    return outcome


async def _finish(org_id: uuid.UUID, run_id: uuid.UUID, outcome: Outcome, status: str) -> None:
    async with scoped_session(ROLE, org_id) as session:
        await session.execute(
            update(context.KnowledgeRun)
            .where(context.KnowledgeRun.id == run_id)
            .values(
                status=status,
                sources_seen=1,
                sources_skipped_unchanged=1 if outcome.unchanged else 0,
                pages_analyzed=outcome.analyzed,
                pages_deferred=outcome.deferred,
                hitl_count=len(outcome.written),
                finished_at=datetime.datetime.now(datetime.UTC),
            )
        )


async def published(event: Event) -> None:
    """A dataset version published: an ingest run in each Data Space whose pages cite it."""
    source = await _source(event.org_id, uuid.UUID(str(event.payload["dataset_version_id"])))
    if source is None:
        logger.warning("worker-agent | %s names no dataset version", PUBLISHED)
        return
    for space_id, pages in (await _affected(event.org_id, source)).items():
        await compose(event.org_id, space_id, source, pages)


async def requested(event: Event) -> None:
    """An ingest run asked for through POST /v1/knowledge-runs."""
    p = event.payload
    space_id = uuid.UUID(str(p["data_space_id"]))
    run_id = uuid.UUID(str(p["run_id"]))
    source = (
        await _source(event.org_id, uuid.UUID(str(p["source_ref"])))
        if p.get("source_kind") == "dataset_version" and p.get("source_ref")
        else None
    )
    if source is None:
        # The api lets only a dataset version through; anything else ends the run, failed.
        async with scoped_session(ROLE, event.org_id) as session:
            await session.execute(
                update(context.KnowledgeRun)
                .where(context.KnowledgeRun.id == run_id, context.KnowledgeRun.status == "queued")
                .values(status="failed", finished_at=datetime.datetime.now(datetime.UTC))
            )
        return
    pages = (await _affected(event.org_id, source)).get(space_id, [])
    # The api checked the source; read again here, a run only writes pages that cite the
    # dataset, of its own Data Space (_affected), so a source no page of it cites writes nothing.
    async with scoped_session(ROLE, event.org_id) as session:
        created_by = await session.scalar(
            select(context.KnowledgeRun.created_by).where(context.KnowledgeRun.id == run_id)
        )
    await compose(
        event.org_id,
        space_id,
        source,
        pages,
        run_id=run_id,
        trigger="manual",
        trigger_event=None,
        created_by=created_by,
    )


HANDLERS = {PUBLISHED: published}

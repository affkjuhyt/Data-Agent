"""Knowledge layer: pages, versions, runs and lint findings (UC-07-10, UC-07-11, UC-07-12).

The database holds the rules (backend/schema/csdl/routines/context.sql): immutable versions and
one open draft per page (BR-164), claims with a source of their own version (BR-161), numbers only
as placeholders (BR-162), the served version's policy (BR-163), certification of external
sources (BR-165), the run's page limit and the dismissal window (BR-166). The routes add the
person checks a CHECK cannot see and the state machine around them.

Reads that serve a page to a reader run with app.knowledge_reader = 'on' plus the caller's Data
Spaces and clearance, so the reader policy decides what exists (a hidden page is a 404, BR-163).
A caller with `steward` in the Data Space reads as the writer: drafts and unserved pages included.

A run (lint, or ingest from a dataset version) is queued here and done by Agent Tri thức in
worker-agent (knowledge_lint.py, knowledge_composer.py), answered 202 (A1.6). Saving an answer is
written here, by rules (saveback.py), under a saveback run, and answered 202 with what it wrote.
"""

from __future__ import annotations

import datetime
import difflib
import hashlib
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Body, Path, Query, Response
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from libs import pii
from libs.dataagent_db import uuid7
from libs.dataagent_db.models import catalog, context, document, org, qa
from services.api.catalogue import endpoint
from services.api.kernel.approval import two_people
from services.api.kernel.auth import CurrentDataSpace, CurrentPrincipal, Principal
from services.api.kernel.db import transaction
from services.api.kernel.pagination import Page
from services.api.kernel.problems import Problem
from services.api.modules.audit import record_self_approval
from services.api.modules.context import saveback
from services.api.modules.context.common import (
    CLEARANCE,
    ROLE,
    ContextPage,
    accepted,
    audit,
    emit,
    field_error,
    keyset_page,
    now,
    reader_settings,
    require_active_users,
)
from services.api.modules.context.schemas import (
    Accepted,
    CertifyBody,
    ClaimView,
    FigureView,
    FindingResolve,
    FindingView,
    FromAnswer,
    KnowledgeIndexEntry,
    KnowledgePageCreate,
    KnowledgePageView,
    KnowledgeRunCreate,
    KnowledgeRunDetail,
    KnowledgeRunView,
    KnowledgeVersionCreate,
    KnowledgeVersionView,
    LinkView,
    ReasonBody,
    RenderedKnowledgePage,
    RunVersionRef,
    SavebackAccepted,
    SourceIn,
    SourceView,
)

router = APIRouter()

INDEX_LIMIT = 20
# BR-166: a dismissed finding stays hidden for 90 days.
DISMISS_DAYS = 90
# What a crawl leaves before consolidation (BR-154): never a source of an ingest run.
_RAW_CRAWL = ("crawl_run", "crawl_page", "extracted_record")
# The findings about one claim of the page: propose_edit drops that claim (knowledge_lint.py).
_CLAIM_FINDINGS = ("expired_claim", "stale_condition")
Render = Literal["template", "filled"]
_NO_CERTIFY = CertifyBody()


@asynccontextmanager
async def _session(principal: Principal, *, reader: bool) -> AsyncIterator[AsyncSession]:
    settings = await reader_settings(principal) if reader else {}
    async with transaction(ROLE, principal, **settings) as session:
        yield session


def _reads_as_reader(principal: Principal) -> bool:
    return "steward" not in principal.capabilities


async def _page(
    session: AsyncSession,
    page_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    lock: bool = False,
) -> context.KnowledgePage:
    query = select(context.KnowledgePage).where(
        context.KnowledgePage.id == page_id,
        context.KnowledgePage.org_id == principal.org_id,
        context.KnowledgePage.data_space_id == data_space,
    )
    if lock:
        query = query.with_for_update()
    row = await session.scalar(query)
    if row is None:
        raise Problem(404, "not_found", "Knowledge page not found.")
    return row


async def _version(
    session: AsyncSession,
    version_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    lock: bool = False,
) -> tuple[context.KnowledgePageVersion, context.KnowledgePage]:
    query = (
        select(context.KnowledgePageVersion, context.KnowledgePage)
        .join(
            context.KnowledgePage, context.KnowledgePage.id == context.KnowledgePageVersion.page_id
        )
        .where(
            context.KnowledgePageVersion.id == version_id,
            context.KnowledgePage.org_id == principal.org_id,
            context.KnowledgePage.data_space_id == data_space,
        )
    )
    if lock:
        query = query.with_for_update(of=context.KnowledgePageVersion)
    found = (await session.execute(query)).first()
    if found is None:
        raise Problem(404, "not_found", "Knowledge page version not found.")
    return found[0], found[1]


# ---------------------------------------------------------------- index and pages


@router.get(
    "/v1/knowledge/index",
    response_model=Page[KnowledgeIndexEntry],
    **endpoint("GET", "/v1/knowledge/index", operation_id="getKnowledgeIndex"),
)
async def knowledge_index(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    q: Annotated[str | None, Query(max_length=300)] = None,
    kind: str | None = None,
    metric_code: Annotated[str | None, Query(max_length=100)] = None,
    entity_key: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=INDEX_LIMIT)] = INDEX_LIMIT,
) -> Page[KnowledgeIndexEntry]:
    """The index lines a reader may see (BR-163: a hidden page has no line either). Ranked by
    full-text match on title and summary; the vector half of the RRF (Qdrant knowledge_index) is
    the retrieval worker's and is not merged here."""
    page = context.KnowledgePage
    query = select(page).where(page.org_id == principal.org_id, page.data_space_id == data_space)
    if kind:
        query = query.where(page.kind == kind)
    if metric_code:
        query = query.where(page.kind == "metric", page.subject_ref == metric_code)
    if entity_key:
        query = query.where(page.kind == "entity", page.subject_ref == entity_key)
    if q:
        searchable = func.to_tsvector("simple", page.title + " " + page.index_summary)
        terms = func.plainto_tsquery("simple", q)
        query = query.where(
            or_(searchable.op("@@")(terms), page.title.icontains(q, autoescape=True))
        ).order_by(func.ts_rank(searchable, terms).desc(), page.updated_at.desc())
    else:
        query = query.order_by(page.updated_at.desc())
    # Always as a reader: the planner reads for the person asking.
    async with _session(principal, reader=True) as session:
        rows = (await session.scalars(query.limit(limit))).all()
    return Page(items=[KnowledgeIndexEntry.model_validate(r) for r in rows])


@router.get(
    "/v1/knowledge-pages",
    response_model=Page[KnowledgePageView],
    **endpoint("GET", "/v1/knowledge-pages", operation_id="listKnowledgePages"),
)
async def list_knowledge_pages(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: ContextPage,
    status: str | None = None,
    kind: str | None = None,
    owner_id: uuid.UUID | None = None,
    q: Annotated[str | None, Query(max_length=300)] = None,
) -> Page[KnowledgePageView]:
    kp = context.KnowledgePage
    query = select(kp).where(kp.org_id == principal.org_id, kp.data_space_id == data_space)
    if status:
        query = query.where(kp.status == status)
    if kind:
        query = query.where(kp.kind == kind)
    if owner_id:
        query = query.where(kp.owner_id == owner_id)
    if q:
        query = query.where(
            or_(
                kp.title.icontains(q, autoescape=True),
                kp.slug.icontains(q, autoescape=True),
                kp.index_summary.icontains(q, autoescape=True),
            )
        )
    async with _session(principal, reader=False) as session:
        items, token = await keyset_page(session, query, kp, page, KnowledgePageView.model_validate)
    return Page(items=items, next_page_token=token)


@router.post(
    "/v1/knowledge-pages",
    status_code=201,
    response_model=KnowledgePageView,
    **endpoint("POST", "/v1/knowledge-pages", operation_id="createKnowledgePage"),
)
async def create_knowledge_page(
    body: KnowledgePageCreate, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> KnowledgePageView:
    async with _session(principal, reader=False) as session:
        await require_active_users(session, principal, {"owner_id": body.owner_id})
        row = context.KnowledgePage(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            kind=body.kind,
            subject_kind=body.subject_kind,
            subject_ref=body.subject_ref,
            slug=body.slug,
            title=body.title,
            index_summary=body.index_summary or "",
            tags=body.tags or [],
            owner_id=body.owner_id,
            status="draft",
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        emit(
            session,
            principal,
            "knowledge_page",
            row.id,
            "knowledge_page.created",
            page_id=row.id,
            data_space_id=data_space,
            kind=row.kind,
            status=row.status,
        )
        await session.flush()
        await session.refresh(row)
        return KnowledgePageView.model_validate(row)


async def _version_rows(
    session: AsyncSession, version_id: uuid.UUID
) -> tuple[
    list[context.KnowledgeClaim],
    list[context.KnowledgeFigure],
    list[context.KnowledgeSourceLink],
    list[context.KnowledgeLink],
]:
    claims = (
        await session.scalars(
            select(context.KnowledgeClaim)
            .where(context.KnowledgeClaim.page_version_id == version_id)
            .order_by(context.KnowledgeClaim.anchor)
        )
    ).all()
    figures = (
        await session.scalars(
            select(context.KnowledgeFigure)
            .where(context.KnowledgeFigure.page_version_id == version_id)
            .order_by(context.KnowledgeFigure.token)
        )
    ).all()
    sources = (
        await session.scalars(
            select(context.KnowledgeSourceLink)
            .where(context.KnowledgeSourceLink.page_version_id == version_id)
            .order_by(context.KnowledgeSourceLink.created_at, context.KnowledgeSourceLink.id)
        )
    ).all()
    links = (
        await session.scalars(
            select(context.KnowledgeLink).where(context.KnowledgeLink.from_version_id == version_id)
        )
    ).all()
    return list(claims), list(figures), list(sources), list(links)


def _labels(page: context.KnowledgePage, version: context.KnowledgePageVersion | None) -> list[str]:
    labels = []
    if page.status == "stale":
        labels.append("stale")
    if page.has_external_source:
        # BR-165: an answer built on the page carries the external-source label.
        labels.append("external_source")
    if page.certification_suspended:
        labels.append("certification_suspended")
    elif version is not None and version.status == "certified":
        labels.append("certified")
    return labels


async def _rendered(
    session: AsyncSession,
    page: context.KnowledgePage,
    version: context.KnowledgePageVersion | None,
    *,
    as_of: datetime.date,
    render: str,
    valid_only: bool,
) -> RenderedKnowledgePage:
    out = RenderedKnowledgePage(
        page=KnowledgePageView.model_validate(page),
        version=KnowledgeVersionView.model_validate(version) if version else None,
        as_of=as_of,
        render=render,
        labels=_labels(page, version),
    )
    if version is None:
        return out
    claims, figures, sources, links = await _version_rows(session, version.id)
    if valid_only:
        # BR-161: a claim outside its validity at as_of is not used to answer.
        claims = [
            c
            for c in claims
            if c.valid_from <= as_of and (c.valid_to is None or c.valid_to > as_of)
        ]
    out.claims = [ClaimView.model_validate(c) for c in claims]
    out.figures = [FigureView.model_validate(f) for f in figures]
    out.sources = [SourceView.model_validate(s) for s in sources]
    out.links = [LinkView.model_validate(link) for link in links]
    return out


@router.get(
    "/v1/knowledge-pages/{id}",
    response_model=RenderedKnowledgePage,
    **endpoint("GET", "/v1/knowledge-pages/{id}", operation_id="getKnowledgePage"),
)
async def get_knowledge_page(
    page_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    as_of: datetime.date | None = None,
    render: Render = "template",
) -> RenderedKnowledgePage:
    """The served version with the claims valid at as_of. Figures are returned as bindings; the
    numbers are filled for the reader by query.semantic under the reader's row, column and mask
    policies (BR-162, ADR-10), never stored on the page."""
    reader = _reads_as_reader(principal)
    async with _session(principal, reader=reader) as session:
        page = await _page(session, page_id, principal, data_space)
        version = None
        if page.current_version_id is not None:
            version = await session.scalar(
                select(context.KnowledgePageVersion).where(
                    context.KnowledgePageVersion.id == page.current_version_id
                )
            )
        if reader and version is None:
            # The page passes the reader policy but its served version does not (a source the
            # reader may not see): nothing to show, the same answer as a hidden page.
            raise Problem(404, "not_found", "Knowledge page not found.")
        if reader:
            # Orphan scan input (UC-07-11): when a reader last opened the page.
            page.last_read_at = now()
        return await _rendered(
            session,
            page,
            version,
            as_of=as_of or datetime.date.today(),
            render=render,
            # BR-161 holds for what answers a reader; whoever keeps the page sees its expired
            # claims too, marked by their dates (the page's "Hết hạn" filter had nothing to show).
            valid_only=reader,
        )


@router.get(
    "/v1/knowledge-pages/{id}/versions",
    response_model=Page[KnowledgeVersionView],
    **endpoint(
        "GET", "/v1/knowledge-pages/{id}/versions", operation_id="listKnowledgePageVersions"
    ),
)
async def list_knowledge_page_versions(
    page_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: ContextPage,
    status: str | None = None,
) -> Page[KnowledgeVersionView]:
    async with _session(principal, reader=_reads_as_reader(principal)) as session:
        owner = await _page(session, page_id, principal, data_space)
        version = context.KnowledgePageVersion
        query = select(version).where(version.page_id == owner.id)
        if status:
            query = query.where(version.status == status)
        items, token = await keyset_page(
            session, query, version, page, KnowledgeVersionView.model_validate
        )
    return Page(items=items, next_page_token=token)


@router.get(
    "/v1/knowledge-page-versions/{id}",
    response_model=RenderedKnowledgePage,
    **endpoint("GET", "/v1/knowledge-page-versions/{id}", operation_id="getKnowledgePageVersion"),
)
async def get_knowledge_page_version(
    version_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    render: Render = "template",
    diff: Literal["parent"] | None = None,
) -> RenderedKnowledgePage:
    """Exactly one version, superseded ones included, so an old citation opens what it cited
    (UC-07-10 step 7). A reader still needs every source of that version (BR-163)."""
    async with _session(principal, reader=_reads_as_reader(principal)) as session:
        version, page = await _version(session, version_id, principal, data_space)
        out = await _rendered(
            session,
            page,
            version,
            as_of=datetime.date.today(),
            render=render,
            valid_only=False,
        )
        if diff == "parent" and version.parent_version_id is not None:
            parent = await session.scalar(
                select(context.KnowledgePageVersion.body).where(
                    context.KnowledgePageVersion.id == version.parent_version_id
                )
            )
            if parent is not None:
                out.parent_body = parent
                out.diff = "\n".join(
                    difflib.unified_diff(
                        parent.splitlines(),
                        version.body.splitlines(),
                        fromfile=f"v{version.version - 1}",
                        tofile=f"v{version.version}",
                        lineterm="",
                    )
                )
        return out


# ---------------------------------------------------------------- writing versions


def _content_hash(kind: str, ref: uuid.UUID) -> str:
    # Stand-in when the writer gives no hash of the source part it used (a manual edit): stable
    # per source, so the next ingest compares like with like.
    return hashlib.sha256(f"{kind}:{ref}".encode()).hexdigest()


async def _org_data_spaces(
    session: AsyncSession, principal: Principal, ids: set[uuid.UUID]
) -> set[uuid.UUID]:
    found = await session.scalars(
        select(org.DataSpace.id).where(
            org.DataSpace.id.in_(ids), org.DataSpace.org_id == principal.org_id
        )
    )
    return set(found.all())


async def _source_floors(session: AsyncSession, sources: list[SourceIn]) -> dict[uuid.UUID, str]:
    """The least classification a document or page source carries (BR-163), so a writer cannot
    cite one under a lower label: a collection that keeps personal data for authorised readers
    holds it unmasked, and a page is as classified as its own sources."""
    refs: dict[str, set[uuid.UUID]] = {s.source_kind: set() for s in sources}
    for s in sources:
        refs[s.source_kind].add(s.source_ref)
    floors: dict[uuid.UUID, str] = {}
    if refs.get("document_version"):
        rows = await session.execute(
            select(document.Document.id, document.Collection.pii_policy)
            .join(document.Collection, document.Collection.id == document.Document.collection_id)
            .where(document.Document.id.in_(refs["document_version"]))
        )
        floors.update(
            (ref, "confidential" if policy == "keep_for_authorized" else "internal")
            for ref, policy in rows
        )
    if refs.get("knowledge_page"):
        rows = await session.execute(
            select(context.KnowledgePage.id, context.KnowledgePage.classification).where(
                context.KnowledgePage.id.in_(refs["knowledge_page"])
            )
        )
        floors.update((ref, label) for ref, label in rows)
    return floors


async def _write_version(
    session: AsyncSession,
    principal: Principal,
    page: context.KnowledgePage,
    body: KnowledgeVersionCreate,
) -> context.KnowledgePageVersion:
    keys = [s.source_key for s in body.sources]
    if len(keys) != len(set(keys)):
        raise field_error("sources", "source_key must be unique within sources.")
    for i, claim in enumerate(body.claims):
        if claim.source_key not in keys:
            raise field_error(f"claims[{i}].source_key", "source_key names no source.")
    for i, figure in enumerate(body.figures or []):
        if figure.source_key not in keys:
            raise field_error(f"figures[{i}].source_key", "source_key names no source.")
    spaces = {s.data_space_id for s in body.sources if s.data_space_id is not None}
    if spaces - await _org_data_spaces(session, principal, spaces):
        raise field_error("sources", "A source names a Data Space outside this organisation.")
    if body.knowledge_run_id is not None:
        run = await session.scalar(
            select(context.KnowledgeRun.id).where(
                context.KnowledgeRun.id == body.knowledge_run_id,
                context.KnowledgeRun.data_space_id == page.data_space_id,
            )
        )
        if run is None:
            raise field_error(
                "knowledge_run_id", "knowledge_run_id is not a run of this Data Space."
            )
    targets: list[tuple[uuid.UUID, str]] = []
    for i, link in enumerate(body.links or []):
        target_query = select(context.KnowledgePage.id).where(
            context.KnowledgePage.data_space_id == page.data_space_id,
            context.KnowledgePage.status != "retired",
        )
        if link.to_page_id is not None:
            target_query = target_query.where(context.KnowledgePage.id == link.to_page_id)
        else:
            target_query = target_query.where(context.KnowledgePage.slug == link.to_slug)
        target = await session.scalar(target_query)
        if target is None or target == page.id:
            raise field_error(f"links[{i}]", "A link points at a page of this Data Space in use.")
        targets.append((target, link.link_kind))

    # version, parent_version_id and body_sha256 are filled by the guard trigger (BR-164).
    version = context.KnowledgePageVersion(
        id=uuid7(),
        org_id=principal.org_id,
        page_id=page.id,
        status="draft",
        origin=body.origin or ("ingest" if body.knowledge_run_id else "manual"),
        body=body.body,
        summary=body.summary or "",
        change_note=body.change_note,
        change_size=body.change_size or "minor",
        knowledge_run_id=body.knowledge_run_id,
        created_by=principal.user_id,
    )
    session.add(version)
    await session.flush()
    source_ids: dict[str, uuid.UUID] = {}
    floors = await _source_floors(session, body.sources)
    for s in body.sources:
        floor = floors.get(s.source_ref, "public")
        classification = max(s.classification, floor, key=CLEARANCE.__getitem__)
        link_id = uuid7()
        source_ids[s.source_key] = link_id
        dataset_version_id = s.dataset_version_id
        if s.source_kind == "dataset_version" and dataset_version_id is None:
            dataset_version_id = s.source_ref
        session.add(
            context.KnowledgeSourceLink(
                id=link_id,
                org_id=principal.org_id,
                page_version_id=version.id,
                source_kind=s.source_kind,
                source_ref=s.source_ref,
                source_label=s.source_label,
                dataset_version_id=dataset_version_id,
                external=s.external,
                content_sha256=s.content_sha256 or _content_hash(s.source_kind, s.source_ref),
                data_space_id=s.data_space_id or page.data_space_id,
                classification=classification,
                pii_column_refs=s.pii_column_refs,
            )
        )
    await session.flush()
    for c in body.claims:
        session.add(
            context.KnowledgeClaim(
                id=uuid7(),
                org_id=principal.org_id,
                page_version_id=version.id,
                anchor=c.anchor,
                statement=c.statement,
                subject_key=c.subject_key,
                attribute=c.attribute,
                period=c.period,
                source_link_id=source_ids[c.source_key],
                valid_from=c.valid_from,
                valid_to=c.valid_to,
                figure_condition=c.figure_condition,
            )
        )
    for f in body.figures or []:
        session.add(
            context.KnowledgeFigure(
                id=uuid7(),
                org_id=principal.org_id,
                page_version_id=version.id,
                token=f.token,
                binding_kind=f.binding_kind,
                metric_code=f.metric_code,
                aggregate_code=f.aggregate_code,
                dataset_id=f.dataset_id,
                params=f.params,
                display_format=f.display_format,
                source_link_id=source_ids[f.source_key],
            )
        )
    for target, link_kind in targets:
        session.add(
            context.KnowledgeLink(
                id=uuid7(),
                org_id=principal.org_id,
                from_version_id=version.id,
                from_page_id=page.id,
                to_page_id=target,
                link_kind=link_kind,
            )
        )
    await session.flush()
    await session.refresh(version)
    return version


@router.post(
    "/v1/knowledge-pages/{id}/versions",
    status_code=201,
    response_model=KnowledgeVersionView,
    **endpoint(
        "POST", "/v1/knowledge-pages/{id}/versions", operation_id="createKnowledgePageVersion"
    ),
)
async def create_knowledge_page_version(
    body: KnowledgeVersionCreate,
    page_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> KnowledgeVersionView:
    async with _session(principal, reader=False) as session:
        page = await _page(session, page_id, principal, data_space)
        if page.status == "retired":
            raise Problem(409, "invalid_state", "A retired page takes no new version.")
        version = await _write_version(session, principal, page, body)
        emit(
            session,
            principal,
            "knowledge_page_version",
            version.id,
            "knowledge_page_version.created",
            page_id=page.id,
            version_id=version.id,
            version=version.version,
            data_space_id=data_space,
            origin=version.origin,
            status=version.status,
        )
        return KnowledgeVersionView.model_validate(version)


@router.post(
    "/v1/knowledge-page-versions/{id}:submit",
    response_model=KnowledgeVersionView,
    **endpoint(
        "POST", "/v1/knowledge-page-versions/{id}:submit", operation_id="submitKnowledgePageVersion"
    ),
)
async def submit_knowledge_page_version(
    version_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> KnowledgeVersionView:
    async with _session(principal, reader=False) as session:
        version, page = await _version(session, version_id, principal, data_space, lock=True)
        if version.status != "draft":
            raise Problem(409, "invalid_state", f"A {version.status} version is not submitted.")
        retired = await _retired_metrics(session, version, page)
        if not retired:
            await _submit(session, principal, version, page)
            await session.refresh(version)
            return KnowledgeVersionView.model_validate(version)
    # UC-07-10 E2: a placeholder bound to a retired metric is refused, and the lint gets a
    # finding about it, written in its own transaction so the refusal does not take it back.
    async with _session(principal, reader=False) as session:
        await _retired_metric_finding(session, principal, page, version, retired)
    raise Problem(
        422,
        "business_rule_violated",
        "Chỗ giữ số trỏ chỉ số đã ngừng: " + ", ".join(retired) + " (BR-154).",
    )


async def _retired_metrics(
    session: AsyncSession, version: context.KnowledgePageVersion, page: context.KnowledgePage
) -> list[str]:
    """The metric codes the version's placeholders bind that are retired in its Data Space."""
    codes = (
        await session.scalars(
            select(context.KnowledgeFigure.metric_code).where(
                context.KnowledgeFigure.page_version_id == version.id,
                context.KnowledgeFigure.metric_code.is_not(None),
            )
        )
    ).all()
    if not codes:
        return []
    retired = (
        await session.scalars(
            select(context.Metric.code).where(
                context.Metric.data_space_id == page.data_space_id,
                func.lower(context.Metric.code).in_([str(c).lower() for c in codes]),
                context.Metric.status == "retired",
            )
        )
    ).all()
    return sorted(set(retired))


async def _retired_metric_finding(
    session: AsyncSession,
    principal: Principal,
    page: context.KnowledgePage,
    version: context.KnowledgePageVersion,
    retired: list[str],
) -> None:
    fingerprint = hashlib.sha256(
        f"retired_metric:{page.id}:{','.join(retired)}".encode()
    ).hexdigest()
    finding = context.KnowledgeLintFinding
    known = await session.scalar(
        select(finding.id).where(
            finding.data_space_id == page.data_space_id,
            finding.fingerprint == fingerprint,
            or_(
                finding.status.in_(("open", "actioned")),
                (finding.status == "dismissed") & (finding.suppressed_until > func.now()),
            ),
        )
    )
    if known is not None:
        return
    stamp = now()
    # A finding belongs to a run: this one is the check :submit made, a completed lint.
    run = context.KnowledgeRun(
        id=uuid7(),
        org_id=principal.org_id,
        data_space_id=page.data_space_id,
        kind="lint",
        # Not a manual lint: the nightly lint resumes after its own runs only (knowledge_lint.py).
        trigger="event",
        trigger_event="knowledge_page_version.submit",
        source_kind="knowledge_page",
        source_ref=page.id,
        status="completed",
        pages_analyzed=1,
        findings_count=1,
        started_at=stamp,
        finished_at=stamp,
        created_by=principal.user_id,
    )
    session.add(run)
    await session.flush()
    session.add(
        finding(
            id=uuid7(),
            org_id=principal.org_id,
            run_id=run.id,
            data_space_id=page.data_space_id,
            page_id=page.id,
            kind="retired_metric",
            severity="high",
            fingerprint=fingerprint,
            detail={
                "metrics": retired,
                "page_version_id": str(version.id),
                "suggested_action": "propose_edit",
            },
        )
    )
    await session.flush()


async def _submit(
    session: AsyncSession,
    principal: Principal,
    version: context.KnowledgePageVersion,
    page: context.KnowledgePage,
) -> None:
    # inbox.proposal is the inbox module's: the id is reserved here and the inbox opens the
    # knowledge_page proposal for the page owner from the event (UC-07-10 step 6).
    version.proposal_id = uuid7()
    version.status = "pending_review"
    # The guard trigger checks claims, placeholders and links now (BR-161, BR-162, BR-167).
    await session.flush()
    emit(
        session,
        principal,
        "knowledge_page_version",
        version.id,
        "knowledge_page_version.submitted",
        page_id=page.id,
        version_id=version.id,
        version=version.version,
        data_space_id=page.data_space_id,
        proposal_id=version.proposal_id,
        proposal_kind="knowledge_page",
        target_service="context",
        assignee_id=page.owner_id,
        created_by=version.created_by,
        change_size=version.change_size,
        origin=version.origin,
        status=version.status,
    )
    await session.flush()


@router.post(
    "/v1/knowledge-page-versions/{id}:certify",
    response_model=KnowledgeVersionView,
    **endpoint(
        "POST",
        "/v1/knowledge-page-versions/{id}:certify",
        operation_id="certifyKnowledgePageVersion",
    ),
)
async def certify_knowledge_page_version(
    version_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    body: Annotated[CertifyBody, Body()] = _NO_CERTIFY,
) -> KnowledgeVersionView:
    async with _session(principal, reader=False) as session:
        version, page = await _version(session, version_id, principal, data_space, lock=True)
        if version.status != "reviewed":
            raise Problem(
                409,
                "invalid_state",
                f"Only a reviewed version is certified; this one is {version.status}.",
            )
        # BR-164: the certifier is a third person, neither the author nor the reviewer.
        self_approved = two_people(
            principal,
            version.created_by,
            version.reviewed_by,
            message="The certifier must be someone other than the author and the reviewer (BR-164).",
            code="policy_denied",
        )
        version.status = "certified"
        version.certified_by, version.certified_at = principal.user_id, now()
        # The guard trigger refuses an uncertified external source here (BR-165).
        await session.flush()
        if page.current_version_id == version.id and page.certification_suspended:
            # Certifying again restores the certification effect a revoked source took (BR-165).
            page.certification_suspended = False
            page.updated_by, page.updated_at = principal.user_id, now()
        if body.note:
            audit(
                session,
                principal,
                action="knowledge_page_version.certify",
                object_kind="knowledge_page_version",
                object_id=version.id,
                after={"status": version.status, "note": body.note},
            )
        await session.flush()
        await session.refresh(version)
        if self_approved:
            await record_self_approval(
                principal,
                step="knowledge_page.certify",
                object_kind="knowledge_page_version",
                object_id=version.id,
            )
        return KnowledgeVersionView.model_validate(version)


@router.post(
    "/v1/knowledge-pages/{id}:retire",
    response_model=KnowledgePageView,
    **endpoint("POST", "/v1/knowledge-pages/{id}:retire", operation_id="retireKnowledgePage"),
)
async def retire_knowledge_page(
    body: ReasonBody,
    page_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> KnowledgePageView:
    async with _session(principal, reader=False) as session:
        page = await _page(session, page_id, principal, data_space, lock=True)
        if page.status == "retired":
            raise Problem(409, "invalid_state", "The page is already retired.")
        # Pages are never deleted: history and old citations stay readable (UC-07-11).
        page.status = "retired"
        page.updated_by, page.updated_at = principal.user_id, now()
        emit(
            session,
            principal,
            "knowledge_page",
            page.id,
            "knowledge_page.retired",
            page_id=page.id,
            data_space_id=data_space,
            status=page.status,
        )
        audit(
            session,
            principal,
            action="knowledge_page.retire",
            object_kind="knowledge_page",
            object_id=page.id,
            after={"status": page.status, "reason": body.reason},
        )
        await session.flush()
        await session.refresh(page)
        return KnowledgePageView.model_validate(page)


# ---------------------------------------------------------------- save an answer (UC-07-12)

_NOT_ANSWERS = ("clarification", "refusal")


def _number_check_failures(check: Any) -> list[str]:
    if not isinstance(check, dict):
        return []
    reasons = []
    if int(check.get("untraceable_final") or 0) > 0:
        reasons.append("a number of the answer cannot be traced to a query or compute run")
    if int(check.get("sentences_dropped") or 0) > 0:
        reasons.append("a sentence was dropped because its number could not be traced")
    return reasons


@router.post(
    "/v1/knowledge-pages:from-answer",
    status_code=202,
    response_model=SavebackAccepted,
    **endpoint("POST", "/v1/knowledge-pages:from-answer", operation_id="saveAnswerAsKnowledge"),
)
async def save_answer_as_knowledge(
    body: FromAnswer,
    response: Response,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> dict[str, Any]:
    """UC-07-12: the answer as a page version for review. Its sentences are claims citing the
    answer, and its numbers are placeholders of the same metric, dimensions and period
    (saveback.py). The version goes to the page owner at once (pending_review, BR-164), recorded
    under a saveback run. Refused with every reason when BR-167 does not hold. When the target
    page is not the caller's to write, a new page of the caller's Data Space is proposed instead."""
    async with _session(principal, reader=False) as session:
        found = (
            await session.execute(
                select(qa.Answer, qa.Question.text, qa.Conversation.user_id)
                .join(qa.Question, qa.Question.id == qa.Answer.question_id)
                .join(qa.Conversation, qa.Conversation.id == qa.Question.conversation_id)
                .where(
                    qa.Answer.id == body.answer_id,
                    qa.Answer.org_id == principal.org_id,
                    qa.Conversation.data_space_id == data_space,
                )
            )
        ).first()
        if found is None:
            raise Problem(404, "not_found", "Answer not found.")
        answer, question_text, asker = found
        if asker != principal.user_id and "steward" not in principal.capabilities:
            raise Problem(
                403, "policy_denied", "Only the person who asked, or a steward, saves this answer."
            )
        reasons = _number_check_failures(answer.number_check)
        if answer.kind in _NOT_ANSWERS:
            reasons.append(f"a {answer.kind} is not knowledge")
        if answer.kind == "forecast":
            # BR-158: whether the forecast model is released lives in schema forecast, which
            # svc_context cannot read; a forecast answer is refused rather than let through.
            reasons.append("a forecast answer is not saved as knowledge (BR-158)")
        figures = [f for f in (answer.figures or []) if isinstance(f, dict)]
        if any(f.get("flags") or f.get("model_version_id") for f in figures):
            reasons.append("a forecast figure is not saved as knowledge (BR-158)")
        # The question becomes the page's title and the source's label, the note its change note:
        # personal data in any of them is refused like personal data in the answer (BR-167).
        if any(
            pii.scan(part).get("total") for part in (question_text, body.title, body.note) if part
        ):
            reasons.append("câu hỏi, tiêu đề hoặc ghi chú có dữ liệu cá nhân (BR-167)")
        saved = None
        if not reasons:
            saved = saveback.compose(answer.text, figures, await _metric_codes(session, figures))
            reasons += saved.reasons
        if reasons or saved is None:
            raise Problem(
                422,
                "business_rule_violated",
                "The answer cannot be saved (BR-167): " + "; ".join(reasons) + ".",
            )
        page, refused, created = await _saveback_page(
            session, principal, data_space, body, question_text
        )
        losing = await _readers_losing(session, page, data_space) if not refused else 0
        run = context.KnowledgeRun(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            kind="ingest",
            trigger="saveback",
            source_kind="answer",
            source_ref=answer.id,
            status="writing",
            page_limit=1,
            sources_seen=1,
            pages_analyzed=1,
            started_at=now(),
            created_by=principal.user_id,
        )
        session.add(run)
        await session.flush()
        version = await _saveback_version(
            session, principal, page, run, answer, question_text, saved, body.note
        )
        await _submit(session, principal, version, page)
        run.status, run.finished_at = "completed", now()
        await session.flush()
        out = accepted(response, f"/v1/knowledge-runs/{run.id}", run.id, run.status)
        return {
            **out,
            "page_id": page.id,
            "version_id": version.id,
            "new_page": created,
            "target_refused": refused,
            "readers_losing_access": losing,
        }


async def _metric_codes(session: AsyncSession, figures: list[dict[str, Any]]) -> dict[str, str]:
    ids = set()
    for f in figures:
        try:
            ids.add(uuid.UUID(str(f.get("metric_version_id"))))
        except ValueError:
            continue
    if not ids:
        return {}
    rows = await session.execute(
        select(context.MetricVersion.id, context.Metric.code)
        .join(context.Metric, context.Metric.id == context.MetricVersion.metric_id)
        .where(context.MetricVersion.id.in_(ids))
    )
    return {str(version): code for version, code in rows.tuples().all()}


async def _saveback_page(
    session: AsyncSession,
    principal: Principal,
    data_space: uuid.UUID,
    body: FromAnswer,
    question_text: str,
) -> tuple[context.KnowledgePage, bool, bool]:
    """The page the answer goes to, whether the target was refused, whether the page is new.

    A target the caller may not write (another Data Space's, hidden by its reader policy,
    retired) is not revealed: a new page of the caller's Data Space is proposed instead, the same
    answer whether that page exists or not (UC-07-12 E2)."""
    refused = False
    if body.mode == "append" and body.target_page_id is not None:
        # Read as the caller reads (BR-163): a page they cannot see is not theirs to write.
        async with _session(principal, reader=True) as reading:
            visible = await reading.scalar(
                select(context.KnowledgePage.id).where(
                    context.KnowledgePage.id == body.target_page_id,
                    context.KnowledgePage.org_id == principal.org_id,
                    context.KnowledgePage.data_space_id == data_space,
                    context.KnowledgePage.status != "retired",
                )
            )
        if visible is not None:
            return await _page(session, visible, principal, data_space, lock=True), False, False
        refused = True
    title = (body.title or question_text or "Câu trả lời đã lưu").strip()[:300]
    steward = await session.scalar(
        select(org.DataSpace.steward_id).where(org.DataSpace.id == data_space)
    )
    page = context.KnowledgePage(
        id=uuid7(),
        org_id=principal.org_id,
        data_space_id=data_space,
        kind="topic",
        subject_kind="topic",
        slug=saveback.slug_of(title, uuid.uuid4().hex[:6]),
        title=title,
        # The Data Space's steward keeps it: the person saving cannot review their own (BR-164).
        owner_id=steward if steward and steward != principal.user_id else principal.user_id,
        status="draft",
        created_by=principal.user_id,
        updated_by=principal.user_id,
    )
    session.add(page)
    await session.flush()
    return page, refused, True


async def _readers_losing(
    session: AsyncSession, page: context.KnowledgePage, data_space: uuid.UUID
) -> int:
    """People who read the page today and would not once a version citing this Data Space is
    served: the page then needs this Data Space too (BR-163). Shown before saving."""
    required = list(page.required_data_space_ids or [])
    if page.current_version_id is None or not required or data_space in required:
        return 0
    member = org.DataSpaceMember
    readers = (
        select(member.principal_id)
        .where(member.principal_type == "user", member.data_space_id.in_(required))
        .group_by(member.principal_id)
        .having(func.count(func.distinct(member.data_space_id)) == len(required))
    )
    staying = select(member.principal_id).where(
        member.principal_type == "user", member.data_space_id == data_space
    )
    return int(
        await session.scalar(
            select(func.count()).select_from(
                readers.where(member.principal_id.not_in(staying)).subquery()
            )
        )
        or 0
    )


async def _answer_policy(
    session: AsyncSession, figures: list[dict[str, Any]]
) -> tuple[str, list[str]]:
    """The policy the answer source takes from what its figures read (BR-163): the personal data
    columns of the datasets behind the measures of each figure's metric version. A figure over
    such a column makes the page confidential, so it is masked for readers without clearance;
    otherwise internal, the answer's own Data Space being required already."""
    ids = set()
    for f in figures:
        try:
            ids.add(uuid.UUID(str(f.get("metric_version_id"))))
        except ValueError:
            continue
    if not ids:
        return "internal", []
    versions = (
        await session.execute(
            select(context.Metric.data_space_id, context.MetricVersion.expression)
            .join(context.MetricVersion, context.MetricVersion.metric_id == context.Metric.id)
            .where(context.MetricVersion.id.in_(ids))
        )
    ).all()
    spaces = {space for space, _ in versions}
    expressions = " ".join(expr or "" for _, expr in versions)
    measures = (
        await session.execute(
            select(context.SemanticMeasure.code, context.SemanticEntity.primary_dataset_id)
            .join(
                context.SemanticEntity,
                context.SemanticEntity.id == context.SemanticMeasure.entity_id,
            )
            .where(context.SemanticMeasure.data_space_id.in_(spaces))
        )
    ).all()
    datasets = {
        dataset
        for code, dataset in measures
        if dataset is not None and re.search(rf"\b{re.escape(code)}\b", expressions)
    }
    if not datasets:
        return "internal", []
    columns = (
        await session.execute(
            select(catalog.Dataset.schema_name, catalog.Dataset.table_name, catalog.ColumnMeta.name)
            .join(catalog.ColumnMeta, catalog.ColumnMeta.dataset_id == catalog.Dataset.id)
            .where(
                catalog.Dataset.id.in_(datasets),
                catalog.ColumnMeta.pii_label.is_not(None),
                catalog.ColumnMeta.removed_in_version.is_(None),
            )
        )
    ).all()
    refs = sorted({f"{schema}.{table}.{name}" for schema, table, name in columns})
    return ("confidential" if refs else "internal"), refs


async def _saveback_version(
    session: AsyncSession,
    principal: Principal,
    page: context.KnowledgePage,
    run: context.KnowledgeRun,
    answer: qa.Answer,
    question_text: str,
    saved: saveback.Saved,
    note: str | None,
) -> context.KnowledgePageVersion:
    anchors = [f"c{i}" for i in range(1, len(saved.claims) + 1)]
    version = context.KnowledgePageVersion(
        id=uuid7(),
        org_id=principal.org_id,
        page_id=page.id,
        status="draft",
        origin="saveback",
        body="\n\n".join("{{claim:" + a + "}}" for a in anchors),
        summary="",
        change_note=note or "Lưu từ câu trả lời",
        change_size="minor",
        knowledge_run_id=run.id,
        source_answer_id=answer.id,
        created_by=principal.user_id,
    )
    session.add(version)
    await session.flush()
    classification, pii_refs = await _answer_policy(
        session, [f for f in (answer.figures or []) if isinstance(f, dict)]
    )
    source = context.KnowledgeSourceLink(
        id=uuid7(),
        org_id=principal.org_id,
        page_version_id=version.id,
        source_kind="answer",
        source_ref=answer.id,
        source_label=("Câu trả lời: " + (question_text or ""))[:300],
        content_sha256=hashlib.sha256(answer.text.encode()).hexdigest(),
        data_space_id=run.data_space_id,
        classification=classification,
        pii_column_refs=pii_refs,
    )
    session.add(source)
    await session.flush()
    today = datetime.date.today()
    for anchor, statement in zip(anchors, saved.claims, strict=True):
        session.add(
            context.KnowledgeClaim(
                id=uuid7(),
                org_id=principal.org_id,
                page_version_id=version.id,
                anchor=anchor,
                statement=statement,
                source_link_id=source.id,
                valid_from=today,
            )
        )
    for placeholder in saved.placeholders:
        session.add(
            context.KnowledgeFigure(
                id=uuid7(),
                org_id=principal.org_id,
                page_version_id=version.id,
                token=placeholder.token,
                binding_kind="metric",
                metric_code=placeholder.metric_code,
                params=placeholder.params,
                source_link_id=source.id,
            )
        )
    await session.flush()
    return version


# ---------------------------------------------------------------- runs (UC-07-10, UC-07-11)


@router.post(
    "/v1/knowledge-runs",
    status_code=202,
    response_model=Accepted,
    **endpoint("POST", "/v1/knowledge-runs", operation_id="createKnowledgeRun"),
)
async def create_knowledge_run(
    body: KnowledgeRunCreate,
    response: Response,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> dict[str, Any]:
    """A lint (UC-07-11) or an ingest from one source (UC-07-10), queued for Agent Tri thức in
    worker-agent (knowledge_lint.py, knowledge_composer.py). One run of a kind at a time per Data
    Space: the partial unique index answers a second with 409 conflict."""
    if body.data_space_id != data_space:
        raise field_error("data_space_id", "data_space_id must be the Data Space of the request.")
    if body.kind == "ingest" and (body.source_kind is None or body.source_ref is None):
        raise field_error(
            "source_ref", "An ingest run names its source: source_kind and source_ref."
        )
    if body.kind == "ingest" and body.source_kind in _RAW_CRAWL:
        # BR-154: what a crawl extracted is knowledge only once consolidated into a dataset.
        raise Problem(
            422,
            "business_rule_violated",
            "Bản ghi thu thập thô chưa hợp nhất không là nguồn tri thức; hợp nhất thành dataset"
            " rồi biên soạn từ phiên bản dataset đó (BR-154).",
        )
    if body.kind == "ingest" and body.source_kind != "dataset_version":
        raise field_error("source_kind", "An ingest run reads a dataset_version.")
    async with _session(principal, reader=False) as session:
        if body.kind == "ingest" and body.source_ref is not None:
            await _ingest_source(session, principal, data_space, body.source_ref)
        run = context.KnowledgeRun(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            kind=body.kind,
            trigger="manual",
            source_kind=body.source_kind,
            source_ref=body.source_ref,
            page_limit=body.page_limit or 20,
            created_by=principal.user_id,
        )
        session.add(run)
        await session.flush()
        emit(
            session,
            principal,
            "knowledge_run",
            run.id,
            "knowledge_run.requested",
            run_id=run.id,
            kind=run.kind,
            data_space_id=data_space,
            source_kind=run.source_kind,
            source_ref=run.source_ref,
            page_limit=run.page_limit,
        )
    return accepted(response, f"/v1/knowledge-runs/{run.id}", run.id, "queued")


async def _ingest_source(
    session: AsyncSession, principal: Principal, data_space: uuid.UUID, version_id: uuid.UUID
) -> None:
    """An ingest run reads the latest version of a dataset of this Data Space, or of a dataset its
    served pages already cite; anything else is not this Data Space's to read (404)."""
    dv, ds = catalog.DatasetVersion, catalog.Dataset
    found = (
        await session.execute(
            select(dv.dataset_id, dv.version, ds.data_space_id)
            .join(ds, ds.id == dv.dataset_id)
            .where(dv.id == version_id, dv.org_id == principal.org_id)
        )
    ).first()
    cited = False
    if found is not None and found.data_space_id != data_space:
        link, page = context.KnowledgeSourceLink, context.KnowledgePage
        cited = (
            await session.scalar(
                select(link.id)
                .join(page, page.current_version_id == link.page_version_id)
                .join(dv, dv.id == link.dataset_version_id)
                .where(page.data_space_id == data_space, dv.dataset_id == found.dataset_id)
                .limit(1)
            )
        ) is not None
    if found is None or (found.data_space_id != data_space and not cited):
        raise Problem(404, "not_found", "Dataset version not found.")
    latest = await session.scalar(
        select(func.max(dv.version)).where(dv.dataset_id == found.dataset_id)
    )
    if found.version != latest:
        raise Problem(
            422,
            "business_rule_violated",
            "Biên soạn từ phiên bản mới nhất của dataset; phiên bản này đã có bản sau.",
        )


@router.get(
    "/v1/knowledge-runs",
    response_model=Page[KnowledgeRunView],
    **endpoint("GET", "/v1/knowledge-runs", operation_id="listKnowledgeRuns"),
)
async def list_knowledge_runs(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: ContextPage,
    kind: str | None = None,
    status: str | None = None,
) -> Page[KnowledgeRunView]:
    run = context.KnowledgeRun
    query = select(run).where(run.org_id == principal.org_id, run.data_space_id == data_space)
    if kind:
        query = query.where(run.kind == kind)
    if status:
        query = query.where(run.status == status)
    async with _session(principal, reader=False) as session:
        items, token = await keyset_page(session, query, run, page, KnowledgeRunView.model_validate)
    return Page(items=items, next_page_token=token)


@router.get(
    "/v1/knowledge-runs/{id}",
    response_model=KnowledgeRunDetail,
    **endpoint("GET", "/v1/knowledge-runs/{id}", operation_id="getKnowledgeRun"),
)
async def get_knowledge_run(
    run_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> KnowledgeRunDetail:
    async with _session(principal, reader=False) as session:
        run = await session.scalar(
            select(context.KnowledgeRun).where(
                context.KnowledgeRun.id == run_id,
                context.KnowledgeRun.org_id == principal.org_id,
                context.KnowledgeRun.data_space_id == data_space,
            )
        )
        if run is None:
            raise Problem(404, "not_found", "Knowledge run not found.")
        versions = (
            await session.scalars(
                select(context.KnowledgePageVersion)
                .where(context.KnowledgePageVersion.knowledge_run_id == run.id)
                .order_by(context.KnowledgePageVersion.created_at)
            )
        ).all()
    detail = KnowledgeRunDetail.model_validate(run)
    detail.page_versions = [RunVersionRef.model_validate(v) for v in versions]
    return detail


# ---------------------------------------------------------------- findings (UC-07-11)


@router.get(
    "/v1/knowledge-findings",
    response_model=Page[FindingView],
    **endpoint("GET", "/v1/knowledge-findings", operation_id="listKnowledgeFindings"),
)
async def list_knowledge_findings(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: ContextPage,
    run_id: uuid.UUID | None = None,
    status: str | None = None,
    kind: str | None = None,
    severity: str | None = None,
    page_id: uuid.UUID | None = None,
) -> Page[FindingView]:
    finding = context.KnowledgeLintFinding
    query = select(finding).where(
        finding.org_id == principal.org_id, finding.data_space_id == data_space
    )
    if status:
        query = query.where(finding.status == status)
    else:
        # BR-166: a dismissed finding stays out of sight unless asked for by status.
        query = query.where(finding.status != "dismissed")
    for column, value in (
        (finding.run_id, run_id),
        (finding.kind, kind),
        (finding.severity, severity),
        (finding.page_id, page_id),
    ):
        if value is not None:
            query = query.where(column == value)
    async with _session(principal, reader=False) as session:
        items, token = await keyset_page(session, query, finding, page, FindingView.model_validate)
    return Page(items=items, next_page_token=token)


async def _draft_from_served(
    session: AsyncSession,
    principal: Principal,
    page: context.KnowledgePage,
    finding: context.KnowledgeLintFinding,
) -> tuple[context.KnowledgePageVersion, bool]:
    """propose_edit: a lint_fix version from the served one, sources, figures and links included,
    without the claim the finding is about (an expired claim, a condition that no longer holds)
    nor its place in the body. It goes to review at once: nothing is published without a person
    accepting it (UC-07-11 step 6, AC-07-11-03). A page left with no other claim stays a draft:
    a version for review needs one (BR-161), and its writer adds what replaces it."""
    served = await session.scalar(
        select(context.KnowledgePageVersion).where(
            context.KnowledgePageVersion.id == page.current_version_id
        )
    )
    if served is None:
        raise Problem(
            422, "business_rule_violated", "The page has no served version to propose an edit to."
        )
    claims, figures, sources, links = await _version_rows(session, served.id)
    detail = finding.detail if isinstance(finding.detail, dict) else {}
    dropped = detail.get("anchor") if finding.kind in _CLAIM_FINDINGS else None
    body = served.body
    if dropped:
        claims = [c for c in claims if c.anchor != dropped]
        body = body.replace("{{claim:" + dropped + "}}", "").strip() or served.body
    draft = context.KnowledgePageVersion(
        id=uuid7(),
        org_id=principal.org_id,
        page_id=page.id,
        parent_version_id=served.id,
        status="draft",
        origin="lint_fix",
        body=body,
        # The summary takes no digit (BR-162 reads one as a handwritten number); the anchor
        # goes in the change note.
        summary=f"Bỏ khẳng định có phát hiện {finding.kind}" if dropped else "",
        change_note=f"lint finding {finding.kind}" + (f": claim {dropped}" if dropped else ""),
        change_size="minor",
        created_by=principal.user_id,
    )
    session.add(draft)
    await session.flush()
    new_source: dict[uuid.UUID, uuid.UUID] = {}
    for s in sources:
        new_source[s.id] = uuid7()
        session.add(
            context.KnowledgeSourceLink(
                id=new_source[s.id],
                org_id=principal.org_id,
                page_version_id=draft.id,
                source_kind=s.source_kind,
                source_ref=s.source_ref,
                source_label=s.source_label,
                dataset_version_id=s.dataset_version_id,
                external=s.external,
                content_sha256=s.content_sha256,
                data_space_id=s.data_space_id,
                classification=s.classification,
                pii_column_refs=s.pii_column_refs,
            )
        )
    await session.flush()
    for c in claims:
        session.add(
            context.KnowledgeClaim(
                id=uuid7(),
                org_id=principal.org_id,
                page_version_id=draft.id,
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
                org_id=principal.org_id,
                page_version_id=draft.id,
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
                org_id=principal.org_id,
                from_version_id=draft.id,
                from_page_id=page.id,
                to_page_id=link.to_page_id,
                link_kind=link.link_kind,
            )
        )
    await session.flush()
    # Whether it can go to review: a version for review needs a claim (BR-161).
    return draft, bool(claims)


@router.post(
    "/v1/knowledge-findings/{id}:resolve",
    response_model=FindingView,
    **endpoint(
        "POST", "/v1/knowledge-findings/{id}:resolve", operation_id="resolveKnowledgeFinding"
    ),
)
async def resolve_knowledge_finding(
    body: FindingResolve,
    finding_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> FindingView:
    """One of the six fixed actions (BR-166). The page effect of mark_stale and retire_page and
    the finding events are the database's (knowledge_lint_finding_apply)."""
    async with _session(principal, reader=False) as session:
        finding = await session.scalar(
            select(context.KnowledgeLintFinding)
            .where(
                context.KnowledgeLintFinding.id == finding_id,
                context.KnowledgeLintFinding.org_id == principal.org_id,
                context.KnowledgeLintFinding.data_space_id == data_space,
            )
            .with_for_update()
        )
        if finding is None:
            raise Problem(404, "not_found", "Finding not found.")
        if finding.status != "open":
            # UC-07-11 E: a handled finding keeps the action it was handled with.
            raise Problem(409, "conflict", f"The finding is already {finding.status}.")
        page = None
        if body.action in ("propose_edit", "mark_stale", "retire_page"):
            if finding.page_id is None:
                raise field_error("action", f"{body.action} needs a finding about a page.")
            page = await _page(session, finding.page_id, principal, data_space, lock=True)
        stamp = now()
        draft, reviewable = None, False
        if body.action == "propose_edit" and page is not None:
            # Written before the finding takes its action: the draft's own flushes would write a
            # propose_edit finding with no version (knowledge_lint_finding_propose_edit_check).
            draft, reviewable = await _draft_from_served(session, principal, page, finding)
            finding.page_version_id = draft.id
        finding.action = body.action
        finding.action_reason = body.reason
        if body.action == "dismiss":
            finding.status = "dismissed"
            finding.suppressed_until = stamp + datetime.timedelta(days=DISMISS_DAYS)
            finding.resolved_by, finding.resolved_at = principal.user_id, stamp
        elif body.action == "retire_page":
            finding.status = "resolved"
            finding.resolved_by, finding.resolved_at = principal.user_id, stamp
        elif body.action == "reassign":
            # Still open, for the new assignee; the inbox moves the card from the event.
            emit(
                session,
                principal,
                "knowledge_lint_finding",
                finding.id,
                "knowledge_finding.reassigned",
                finding_id=finding.id,
                data_space_id=data_space,
                assignee_id=body.assignee_id,
                hitl_request_id=finding.hitl_request_id,
                status=finding.status,
            )
        else:
            finding.status = "actioned"
            if draft is not None and page is not None and reviewable:
                await _submit(session, principal, draft, page)
        if body.action == "reassign":
            await require_active_users(session, principal, {"assignee_id": body.assignee_id})
        await session.flush()
        await session.refresh(finding)
        return FindingView.model_validate(finding)

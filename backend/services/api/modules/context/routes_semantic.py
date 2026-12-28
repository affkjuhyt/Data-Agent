"""Semantic layer: metrics and their versions (UC-07-01), the entity model, relationships, synonyms
and examples (UC-07-02), the business glossary and personal readings (UC-07-09).
Everything a steward declares starts unapproved (draft or pending_review) and becomes usable only
through review (UC-07-03): the outbox event of each create is what the checker, the evaluation
and the inbox act on. Compiling and running a metric is the semantic compiler's job; :preview
records the request and answers 202.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable, Sequence
from typing import Annotated, Any

from fastapi import APIRouter, Body, Path, Query, Request, Response
from sqlalchemy import Select, delete, exists, func, literal, or_, select, update
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from libs import metric_tree
from libs.dataagent_db import uuid7
from libs.dataagent_db.models import catalog, context
from libs.sql_guard import DIALECTS, column_refs, has_aggregate, read_only_problem
from services.api.catalogue import endpoint
from services.api.kernel.approval import two_people
from services.api.kernel.auth import CurrentDataSpace, CurrentPrincipal, Principal
from services.api.kernel.db import transaction
from services.api.kernel.etag import STALE, still_current
from services.api.kernel.pagination import Page, encode_page_token, invalid_page_token
from services.api.kernel.problems import Problem
from services.api.modules.audit import record_self_approval
from services.api.modules.context.common import (
    ROLE,
    ContextPage,
    InUse,
    accepted,
    aggregate,
    audit,
    emit,
    field_error,
    jsonable,
    keyset_page,
    normalize,
    now,
    parts_in_use,
    require_active_users,
    waiting_change,
)
from services.api.modules.context.schemas import (
    Accepted,
    DatasetRef,
    DimensionOp,
    EntityCreate,
    EntityDetail,
    EntityDimension,
    EntityMeasure,
    EntityMetric,
    EntityPart,
    EntityParts,
    EntityPatch,
    EntityRelationship,
    EntityRetire,
    EntityView,
    ExampleCreate,
    ExamplePatch,
    ExampleView,
    MeasureOp,
    MetricCreate,
    MetricDetail,
    MetricIdentityView,
    MetricPatch,
    MetricPreview,
    MetricTreeNode,
    MetricTreeView,
    MetricUsage,
    MetricVersionCreate,
    MetricVersionPatch,
    MetricVersionView,
    MetricView,
    RelationshipCreate,
    RelationshipRetire,
    RelationshipView,
    SynonymCreate,
    SynonymView,
    TermCreate,
    TermPreferencesPut,
    TermView,
    UnmappedPhraseView,
    UserTermPrefView,
)

router = APIRouter()

# UC-07-01 step 3: the preview runs over the last six periods unless asked otherwise.
PREVIEW_PERIODS = 6
PREVIEWABLE = ("draft", "testing", "broken")
_NO_PREVIEW = MetricPreview()


async def _datasets_in_space(
    session: AsyncSession, ids: set[uuid.UUID], data_space: uuid.UUID
) -> set[uuid.UUID]:
    found = await session.scalars(
        select(catalog.Dataset.id).where(
            catalog.Dataset.id.in_(ids), catalog.Dataset.data_space_id == data_space
        )
    )
    return set(found.all())


# ---------------------------------------------------------------- metrics (UC-07-01)


async def _metric(
    session: AsyncSession,
    metric_id: uuid.UUID,
    principal: Principal,
    data_space: uuid.UUID,
    *,
    lock: bool = False,
) -> context.Metric:
    query = select(context.Metric).where(
        context.Metric.id == metric_id,
        context.Metric.org_id == principal.org_id,
        context.Metric.data_space_id == data_space,
    )
    if lock:
        # Serialises version numbers of concurrent writers of one metric.
        query = query.with_for_update()
    row = await session.scalar(query)
    if row is None:
        raise Problem(404, "not_found", "Metric not found.")
    return row


async def _metric_views(session: AsyncSession, rows: list[context.Metric]) -> list[MetricView]:
    if not rows:
        return []
    versions = (
        await session.scalars(
            select(context.MetricVersion)
            .where(context.MetricVersion.metric_id.in_([r.id for r in rows]))
            .order_by(context.MetricVersion.version)
        )
    ).all()
    by_metric: dict[uuid.UUID, list[context.MetricVersion]] = {}
    for v in versions:
        by_metric.setdefault(v.metric_id, []).append(v)
    out = []
    for row in rows:
        mine = by_metric.get(row.id, [])
        current = next((v for v in mine if v.version == row.current_version), None)
        shown = current or (mine[-1] if mine else None)
        view = MetricView.model_validate(row)
        view.display_name = shown.display_name if shown else None
        # A retired metric (DELETE /v1/metrics/{id}) is not answered from any more: it does not
        # read as certified however many of its versions were.
        view.certified = row.status != "retired" and any(v.status == "certified" for v in mine)
        out.append(view)
    return out


def _certified_version() -> Any:
    return exists().where(
        context.MetricVersion.metric_id == context.Metric.id,
        context.MetricVersion.status == "certified",
    )


@router.get(
    "/v1/metrics",
    response_model=Page[MetricView],
    **endpoint("GET", "/v1/metrics", operation_id="listMetrics"),
)
async def list_metrics(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: ContextPage,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status: str | None = None,
    certified: bool | None = None,
) -> Page[MetricView]:
    metric = context.Metric
    query = select(metric).where(
        metric.org_id == principal.org_id, metric.data_space_id == data_space
    )
    if status:
        query = query.where(metric.status == status)
    if certified is not None:
        query = query.where(_certified_version() if certified else ~_certified_version())
    if q:
        named = exists().where(
            context.MetricVersion.metric_id == metric.id,
            context.MetricVersion.display_name.icontains(q, autoescape=True),
        )
        query = query.where(or_(metric.code.icontains(q, autoescape=True), named))
    async with transaction(ROLE, principal) as session:
        rows, token = await keyset_page(session, query, metric, page, lambda r: r)
        items = await _metric_views(session, rows)
    return Page(items=items, next_page_token=token)


def _version_row(
    principal: Principal, metric: context.Metric, version: int, body: MetricVersionCreate
) -> context.MetricVersion:
    values: dict[str, Any] = body.model_dump(exclude_none=True)
    return context.MetricVersion(
        id=uuid7(),
        org_id=principal.org_id,
        metric_id=metric.id,
        version=version,
        valid_from=now(),
        status="draft",
        **values,
    )


# The filter ops the compiler reads (worker_agent/semantic/compiler.FILTER_OPS, GEN-22), with the
# number of values each takes (None: one or more). An op the compiler would refuse is refused here,
# where the steward can fix it, not at the first question.
FILTER_OPS: dict[str, int | None] = {
    "in": None,
    "not_in": None,
    "=": 1,
    "!=": 1,
    "<>": 1,
    "<": 1,
    ">": 1,
    "<=": 1,
    ">=": 1,
    "between": 2,
    "is_null": 0,
    "is_not_null": 0,
}


def _check_filters(filters: list[dict[str, Any]]) -> None:
    for f in filters:
        op = str(f.get("op") or "in").lower()
        values = f.get("values", f.get("value"))
        count = len(values) if isinstance(values, list) else 0 if values is None else 1
        if not (f.get("dimension") or f.get("column")) or op not in FILTER_OPS:
            raise field_error(
                "filters", f"a filter names a dimension and one of {', '.join(FILTER_OPS)}."
            )
        # A list is membership: {"op": "!=", "values": [...]} is NOT IN, as it always was.
        wanted = None if isinstance(values, list) and op in ("=", "!=", "<>") else FILTER_OPS[op]
        if count != wanted if wanted is not None else count == 0:
            raise field_error(
                "filters",
                f"a {op} filter takes {'one or more' if wanted is None else wanted} values.",
            )


async def _check_dimensions(
    session: AsyncSession,
    body: MetricVersionCreate | MetricVersionPatch,
    data_space: uuid.UUID,
    *,
    fields: set[str] | None = None,
) -> None:
    # A patch checks only the fields it sends; a create checks all of them.
    check = (lambda _name: True) if fields is None else fields.__contains__
    if check("filters"):
        _check_filters(body.filters or [])
    if check("time_dimension_id") and body.time_dimension_id is not None:
        is_time = await session.scalar(
            select(context.SemanticDimension.is_time).where(
                context.SemanticDimension.id == body.time_dimension_id,
                context.SemanticDimension.data_space_id == data_space,
            )
        )
        if not is_time:
            raise field_error(
                "time_dimension_id", "time_dimension_id is not a time dimension of this Data Space."
            )
    if not check("allowed_dimensions"):
        return
    wanted = set(body.allowed_dimensions or [])
    if not wanted:
        return
    found = set(
        (
            await session.scalars(
                select(context.SemanticDimension.id).where(
                    context.SemanticDimension.id.in_(wanted),
                    context.SemanticDimension.data_space_id == data_space,
                )
            )
        ).all()
    )
    if wanted - found:
        raise field_error(
            "allowed_dimensions", "allowed_dimensions names a dimension outside this Data Space."
        )


@router.post(
    "/v1/metrics",
    status_code=201,
    response_model=MetricDetail,
    **endpoint("POST", "/v1/metrics", operation_id="createMetric"),
)
async def create_metric(
    body: MetricCreate, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> MetricDetail:
    async with transaction(ROLE, principal) as session:
        await require_active_users(session, principal, {"owner_id": body.owner_id})
        if body.canonical_dataset_id is not None and not await _datasets_in_space(
            session, {body.canonical_dataset_id}, data_space
        ):
            raise field_error(
                "canonical_dataset_id", "canonical_dataset_id is not a dataset of this Data Space."
            )
        row = context.Metric(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            code=body.code,
            owner_id=body.owner_id,
            consumer_group=body.consumer_group,
            canonical_dataset_id=body.canonical_dataset_id,
            status="draft",
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        # Unique (data_space_id, code) answers 409 here, before the version is written.
        await session.flush()
        versions: list[context.MetricVersion] = []
        if body.definition is not None:
            await _check_dimensions(session, body.definition, data_space)
            versions.append(_version_row(principal, row, 1, body.definition))
            session.add(versions[0])
        emit(
            session,
            principal,
            "metric",
            row.id,
            "metric.created",
            metric_id=row.id,
            data_space_id=data_space,
            code=row.code,
            status=row.status,
            version_id=versions[0].id if versions else None,
            # metric_version has no author column: the worker reads it here (maker-checker).
            created_by=principal.user_id,
        )
        await session.flush()
        await session.refresh(row)
        for v in versions:
            await session.refresh(v)
        detail = MetricDetail.model_validate(row)
        detail.versions = [MetricVersionView.model_validate(v) for v in versions]
        detail.display_name = versions[0].display_name if versions else None
        return detail


@router.get(
    "/v1/metrics/{id}",
    response_model=MetricDetail,
    **endpoint("GET", "/v1/metrics/{id}", operation_id="getMetric"),
)
async def get_metric(
    metric_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> MetricDetail:
    async with transaction(ROLE, principal) as session:
        row = await _metric(session, metric_id, principal, data_space)
        view = (await _metric_views(session, [row]))[0]
        versions = (
            await session.scalars(
                select(context.MetricVersion)
                .where(context.MetricVersion.metric_id == row.id)
                .order_by(context.MetricVersion.version.desc())
            )
        ).all()
        products = (
            await session.scalars(
                select(context.DataProductMember.data_product_id).where(
                    context.DataProductMember.member_kind == "metric",
                    context.DataProductMember.member_ref == row.id,
                )
            )
        ).all()
        pages = (
            await session.scalars(
                select(context.KnowledgePage.id).where(
                    context.KnowledgePage.data_space_id == data_space,
                    context.KnowledgePage.kind == "metric",
                    context.KnowledgePage.subject_ref == row.code,
                )
            )
        ).all()
        made_of, part_of = await _tree(session, data_space, row.code)
    # Agents, artifacts and reports that use the metric live in schemas svc_context cannot read
    # (agent, workspace, monitor); their owners answer for them.
    return MetricDetail(
        **view.model_dump(),
        versions=[MetricVersionView.model_validate(v) for v in versions],
        usage=MetricUsage(data_product_ids=list(products), knowledge_page_ids=list(pages)),
        made_of=made_of,
        part_of=part_of,
    )


async def _identities(
    session: AsyncSession, data_space: uuid.UUID
) -> tuple[list[metric_tree.Identity], Callable[[metric_tree.Identity], MetricIdentityView]]:
    """AN-07: the identities the expressions of the space's versions in force hold
    (libs.metric_tree), and how each reads with the metrics' names and ids."""
    rows = (
        await session.execute(
            select(context.Metric, context.MetricVersion)
            .join(
                context.MetricVersion,
                (context.MetricVersion.metric_id == context.Metric.id)
                & (context.MetricVersion.version == context.Metric.current_version),
            )
            .where(
                context.Metric.data_space_id == data_space,
                context.Metric.status != "retired",
                context.MetricVersion.status != "broken",
            )
        )
    ).all()
    nodes = {
        m.code: MetricTreeNode(metric_id=m.id, code=m.code, name=v.display_name) for m, v in rows
    }
    found = metric_tree.identities(
        metric_tree.Definition(m.code, v.display_name, v.expression, v.filters, v.period_semantics)
        for m, v in rows
    )
    names = {c: n.name for c, n in nodes.items()}

    def view(identity: metric_tree.Identity) -> MetricIdentityView:
        return MetricIdentityView(
            kind=identity.kind,
            text=identity.text(names),
            metric=nodes[identity.metric],
            parts=[nodes[p] for p in identity.parts],
        )

    return found, view


async def _tree(
    session: AsyncSession, data_space: uuid.UUID, code: str
) -> tuple[list[MetricIdentityView], list[MetricIdentityView]]:
    """What this metric is made of and what it is a part of."""
    found, view = await _identities(session, data_space)
    return (
        [view(i) for i in metric_tree.of_metric(found, code)],
        [view(i) for i in metric_tree.used_in(found, code)],
    )


@router.get(
    "/v1/metric-tree",
    response_model=MetricTreeView,
    **endpoint("GET", "/v1/metric-tree", operation_id="getMetricTree"),
)
async def get_metric_tree(
    principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> MetricTreeView:
    """The whole tree, for the catalog to set each outcome metric above the metrics it is made
    of (Elton's inputs and outputs) without asking for every metric's detail."""
    async with transaction(ROLE, principal) as session:
        found, view = await _identities(session, data_space)
    return MetricTreeView(identities=[view(i) for i in found])


@router.patch(
    "/v1/metrics/{id}",
    response_model=MetricView,
    **endpoint("PATCH", "/v1/metrics/{id}", operation_id="updateMetric"),
)
async def update_metric(
    body: MetricPatch,
    metric_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    request: Request,
) -> MetricView:
    async with transaction(ROLE, principal) as session:
        row = await _metric(session, metric_id, principal, data_space, lock=True)
        still_current(request, row.updated_at)
        if body.code is not None and body.code != row.code:
            raise Problem(409, "immutable", "A metric code cannot change after creation.")
        if body.consumer_group is not None:
            row.consumer_group = body.consumer_group
        row.updated_by, row.updated_at = principal.user_id, now()
        emit(
            session,
            principal,
            "metric",
            row.id,
            "metric.updated",
            metric_id=row.id,
            data_space_id=data_space,
            changed=list(body.model_dump(exclude_unset=True)),
        )
        await session.flush()
        return (await _metric_views(session, [row]))[0]


@router.delete(
    "/v1/metrics/{id}",
    status_code=204,
    **endpoint("DELETE", "/v1/metrics/{id}", operation_id="deleteMetric"),
)
async def delete_metric(
    metric_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> Response:
    async with transaction(ROLE, principal) as session:
        row = await _metric(session, metric_id, principal, data_space, lock=True)
        if row.in_filed_report:
            raise Problem(
                409,
                "in_use",
                "A metric used by a filed report cannot be deleted; retire it instead.",
            )
        if row.status == "retired":
            raise Problem(409, "invalid_state", "The metric is already retired.")
        row.status = "retired"
        row.updated_by, row.updated_at = principal.user_id, now()
        emit(
            session,
            principal,
            "metric",
            row.id,
            "metric.retired",
            metric_id=row.id,
            data_space_id=data_space,
        )
    return Response(status_code=204)


@router.post(
    "/v1/metrics/{id}/versions",
    status_code=201,
    response_model=MetricVersionView,
    **endpoint("POST", "/v1/metrics/{id}/versions", operation_id="createMetricVersion"),
)
async def create_metric_version(
    body: MetricVersionCreate,
    metric_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> MetricVersionView:
    async with transaction(ROLE, principal) as session:
        metric = await _metric(session, metric_id, principal, data_space, lock=True)
        if metric.status == "retired":
            raise Problem(409, "invalid_state", "The metric is retired.")
        await _check_dimensions(session, body, data_space)
        latest = await session.scalar(
            select(func.max(context.MetricVersion.version)).where(
                context.MetricVersion.metric_id == metric.id
            )
        )
        # BR-26: a change of formula is a new version; the certified one stays as it is.
        row = _version_row(principal, metric, (latest or 0) + 1, body)
        session.add(row)
        metric.updated_by, metric.updated_at = principal.user_id, now()
        emit(
            session,
            principal,
            "metric_version",
            row.id,
            "metric_version.created",
            metric_id=metric.id,
            version_id=row.id,
            version=row.version,
            data_space_id=data_space,
            status=row.status,
            created_by=principal.user_id,
        )
        await session.flush()
        await session.refresh(row)
        return MetricVersionView.model_validate(row)


# Null clears these. The rest are required on the row, so a null in the patch is refused.
_CLEARABLE = {"description", "unit", "time_dimension_id", "legal_basis", "change_note"}


async def _version_author(session: AsyncSession, version_id: uuid.UUID) -> uuid.UUID | None:
    """Who wrote the version, as worker_agent/metric_changes._author reads it: metric_version has
    no author column, so it is the created_by of the event that created it; None before the api
    recorded authors."""
    payload = await session.scalar(
        select(context.Outbox.payload)
        .where(
            context.Outbox.event_type.in_(("metric.created", "metric_version.created")),
            context.Outbox.payload.op("->>")("version_id") == str(version_id),
        )
        .limit(1)
    )
    created_by = (payload or {}).get("created_by")
    return uuid.UUID(str(created_by)) if created_by else None


def _apply_version_patch(row: context.MetricVersion, body: MetricVersionPatch) -> None:
    for name in body.model_fields_set:
        value = getattr(body, name)
        if value is None and name in ("filters", "allowed_dimensions", "business_condition_codes"):
            value = []
        elif value is None and name not in _CLEARABLE:
            raise field_error(name, "Cannot be null.")
        setattr(row, name, value)


@router.patch(
    "/v1/metric-versions/{id}",
    response_model=MetricVersionView,
    **endpoint("PATCH", "/v1/metric-versions/{id}", operation_id="updateMetricVersion"),
)
async def update_metric_version(
    body: MetricVersionPatch,
    version_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> MetricVersionView:
    async with transaction(ROLE, principal) as session:
        # Writers of one metric lock the parent first, then the version.
        metric = await session.scalar(
            select(context.Metric)
            .join(
                context.MetricVersion,
                context.MetricVersion.metric_id == context.Metric.id,
            )
            .where(
                context.MetricVersion.id == version_id,
                context.Metric.org_id == principal.org_id,
                context.Metric.data_space_id == data_space,
            )
            .with_for_update(of=context.Metric)
        )
        if metric is None:
            raise Problem(404, "not_found", "Metric version not found.")
        if metric.status == "retired":
            raise Problem(409, "invalid_state", "The metric is retired.")
        row = await session.scalar(
            select(context.MetricVersion)
            .where(context.MetricVersion.id == version_id)
            .with_for_update()
        )
        # BR-26: a certified formula is never edited. A version that left draft is the one
        # that was tested or submitted, so the change is a new version, not this row.
        if row is None or row.status != "draft":
            status = row.status if row is not None else "missing"
            raise Problem(
                409,
                "invalid_state",
                f"Only a draft version is edited; this one is {status}.",
            )
        # Maker-checker: the review reads the version's author from its creation event, so a draft
        # edited by another steward would keep its first author and could be certified by the one
        # who wrote the formula. Only its author edits a draft; anyone else adds a version, of
        # which they are then the author. A draft with no recorded author is never certified
        # (metric_changes fails closed), so its edits stay open.
        author = await _version_author(session, version_id)
        if author is not None and author != principal.user_id:
            raise Problem(
                403,
                "forbidden",
                "Only the steward who wrote this draft edits it; add a new version to change it.",
            )
        await _check_dimensions(session, body, data_space, fields=set(body.model_fields_set))
        _apply_version_patch(row, body)
        metric.updated_by, metric.updated_at = principal.user_id, now()
        await session.flush()
        await session.refresh(row)
        return MetricVersionView.model_validate(row)


@router.post(
    "/v1/metric-versions/{id}:preview",
    status_code=202,
    response_model=Accepted,
    **endpoint("POST", "/v1/metric-versions/{id}:preview", operation_id="previewMetricVersion"),
)
async def preview_metric_version(
    version_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
    body: Annotated[MetricPreview, Body()] = _NO_PREVIEW,
) -> dict[str, Any]:
    async with transaction(ROLE, principal) as session:
        row = await session.scalar(
            select(context.MetricVersion)
            .join(context.Metric, context.Metric.id == context.MetricVersion.metric_id)
            .where(
                context.MetricVersion.id == version_id,
                context.Metric.org_id == principal.org_id,
                context.Metric.data_space_id == data_space,
            )
            .with_for_update(of=context.MetricVersion)
        )
        if row is None:
            raise Problem(404, "not_found", "Metric version not found.")
        if row.status not in PREVIEWABLE:
            raise Problem(409, "invalid_state", f"A {row.status} version is not previewed.")
        # eval.eval_run is the eval module's: the id is reserved here and the semantic compiler
        # and evaluation create and fill the run from the event (UC-07-01 step 3).
        eval_run_id = uuid7()
        previous, row.status = row.status, "testing"
        emit(
            session,
            principal,
            "metric_version",
            row.id,
            "metric_version.preview_requested",
            metric_id=row.metric_id,
            version_id=row.id,
            data_space_id=data_space,
            eval_run_id=eval_run_id,
            periods=body.periods or PREVIEW_PERIODS,
            previous_status=previous,
            status=row.status,
            # The worker opens the metric_change proposal as the steward who asked (maker-checker).
            requested_by=principal.user_id,
        )
    return accepted(response, f"/v1/eval-runs/{eval_run_id}", eval_run_id, "queued")


# ---------------------------------------------------------------- entity model (UC-07-02)


def _dataset_name(row: catalog.Dataset) -> str:
    return row.display_name or f"{row.schema_name}.{row.table_name}"


async def _entity_views(
    session: AsyncSession, rows: list[context.SemanticEntity], data_space: uuid.UUID
) -> list[EntityView]:
    """Each entity with its primary table and the relationships of that table, the other end
    named by the entity declared on it (svc_context reads catalog through catalog_read)."""
    if not rows:
        return []
    tables = {r.primary_dataset_id for r in rows}
    relationships = (
        await session.scalars(
            select(context.Relationship)
            .where(
                context.Relationship.data_space_id == data_space,
                context.Relationship.status != "rejected",
                or_(
                    context.Relationship.from_dataset_id.in_(tables),
                    context.Relationship.to_dataset_id.in_(tables),
                ),
            )
            .order_by(context.Relationship.created_at, context.Relationship.id)
        )
    ).all()
    touched = tables | {r.from_dataset_id for r in relationships}
    touched |= {r.to_dataset_id for r in relationships}
    entity_of = dict(
        (
            await session.execute(
                select(context.SemanticEntity.primary_dataset_id, context.SemanticEntity.code)
                .where(
                    context.SemanticEntity.data_space_id == data_space,
                    context.SemanticEntity.primary_dataset_id.in_(touched),
                    context.SemanticEntity.status != "retired",
                )
                .order_by(context.SemanticEntity.created_at)
            )
        )
        .tuples()
        .all()
    )
    datasets = {
        d.id: d
        for d in (
            await session.scalars(
                select(catalog.Dataset).where(
                    catalog.Dataset.id.in_(tables),
                    catalog.Dataset.data_space_id == data_space,
                    catalog.Dataset.deleted_at.is_(None),
                )
            )
        ).all()
    }
    views = []
    for row in rows:
        view = EntityView.model_validate(row)
        if waiting_change(row.pending_change) is None:
            view.pending_change = None
        table = datasets.get(row.primary_dataset_id)
        view.primary_dataset = DatasetRef(id=table.id, name=_dataset_name(table)) if table else None
        view.relationships = [
            EntityRelationship(
                id=r.id,
                from_dataset_id=r.from_dataset_id,
                from_columns=r.from_columns,
                from_entity=entity_of.get(r.from_dataset_id),
                to_dataset_id=r.to_dataset_id,
                to_columns=r.to_columns,
                to_entity=entity_of.get(r.to_dataset_id),
                cardinality=r.cardinality,
                origin=r.origin,
                status=r.status,
            )
            for r in relationships
            if row.primary_dataset_id in (r.from_dataset_id, r.to_dataset_id)
        ]
        views.append(view)
    return views


@router.get(
    "/v1/entities",
    response_model=Page[EntityView],
    **endpoint("GET", "/v1/entities", operation_id="listEntities"),
)
async def list_entities(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: ContextPage,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status: Annotated[str | None, Query(max_length=40)] = None,
) -> Page[EntityView]:
    entity = context.SemanticEntity
    query = select(entity).where(
        entity.org_id == principal.org_id, entity.data_space_id == data_space
    )
    if status:
        query = query.where(entity.status == status)
    if q:
        query = query.where(
            or_(
                entity.code.icontains(q, autoescape=True), entity.name.icontains(q, autoescape=True)
            )
        )
    async with transaction(ROLE, principal) as session:
        rows, token = await keyset_page(session, query, entity, page, lambda r: r)
        items = await _entity_views(session, rows, data_space)
    return Page(items=items, next_page_token=token)


async def _entity(
    session: AsyncSession,
    principal: Principal,
    data_space: uuid.UUID,
    key: str,
    *,
    lock: bool = False,
) -> context.SemanticEntity:
    query = select(context.SemanticEntity).where(
        context.SemanticEntity.org_id == principal.org_id,
        context.SemanticEntity.data_space_id == data_space,
        context.SemanticEntity.code == key,
    )
    # Locked before pending_change is read: two writers of one entity cannot both open a change.
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise Problem(404, "not_found", "Entity not found.")
    return row


def _metrics_using(entity: context.SemanticEntity, dimension_ids: list[uuid.UUID]) -> Select[Any]:
    """The non-retired metrics computed on the entity's table or broken down by one of its
    dimensions (allowed_dimensions of their current version): (id, code, display_name, status)."""
    metric, version = context.Metric, context.MetricVersion
    uses = [metric.canonical_dataset_id == entity.primary_dataset_id]
    if dimension_ids:
        # Its own alias: the outer query joins metric_version too, and would correlate it away.
        current = aliased(context.MetricVersion)
        uses.append(
            exists().where(
                current.metric_id == metric.id,
                current.version == metric.current_version,
                or_(
                    *(
                        literal(d, UUID(as_uuid=True)) == func.any(current.allowed_dimensions)
                        for d in dimension_ids
                    )
                ),
            )
        )
    return (
        select(metric.id, metric.code, version.display_name, metric.status)
        .outerjoin(
            version, (version.metric_id == metric.id) & (version.version == metric.current_version)
        )
        .where(
            metric.org_id == entity.org_id,
            metric.data_space_id == entity.data_space_id,
            metric.status != "retired",
            or_(*uses),
        )
    )


async def _entity_detail(
    session: AsyncSession, row: context.SemanticEntity, data_space: uuid.UUID
) -> EntityDetail:
    (view,) = await _entity_views(session, [row], data_space)
    dimensions = (
        await session.scalars(
            select(context.SemanticDimension)
            .where(context.SemanticDimension.entity_id == row.id)
            .order_by(context.SemanticDimension.code)
        )
    ).all()
    measures = (
        await session.scalars(
            select(context.SemanticMeasure)
            .where(context.SemanticMeasure.entity_id == row.id)
            .order_by(context.SemanticMeasure.code)
        )
    ).all()
    metrics = (
        await session.execute(
            _metrics_using(row, [d.id for d in dimensions]).order_by(context.Metric.code)
        )
    ).all()
    uses = await parts_in_use(session, row)

    def part(model: type[EntityPart], item: Any) -> Any:
        use = uses.get(item.code, InUse())
        return model.model_validate(item, from_attributes=True).model_copy(
            update={"in_use": use.locked, "removable": use.removable, "used_by": use.reasons}
        )

    return EntityDetail(
        **view.model_dump(),
        dimensions=[part(EntityDimension, d) for d in dimensions],
        measures=[part(EntityMeasure, m) for m in measures],
        metrics=[
            EntityMetric(id=m_id, code=code, display_name=name, status=status)
            for m_id, code, name, status in metrics
        ],
    )


@router.get(
    "/v1/entities/{key}",
    response_model=EntityDetail,
    **endpoint("GET", "/v1/entities/{key}", operation_id="getEntity"),
)
async def get_entity(
    key: Annotated[str, Path(max_length=200)],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> EntityDetail:
    async with transaction(ROLE, principal) as session:
        row = await _entity(session, principal, data_space, key)
        return await _entity_detail(session, row, data_space)


_GRAIN = {"primary_dataset_id", "key_columns"}


async def _check_table_and_keys(
    session: AsyncSession,
    data_space: uuid.UUID,
    dataset_id: uuid.UUID,
    key_columns: list[str],
    *,
    except_entity: uuid.UUID | None = None,
) -> None:
    """The table is of this Data Space, shared, and no other live entity holds it; the key
    columns are columns of it."""
    scope = await session.scalar(
        select(catalog.Dataset.scope).where(
            catalog.Dataset.id == dataset_id, catalog.Dataset.data_space_id == data_space
        )
    )
    if scope is None:
        raise field_error("primary_dataset_id", "The table must belong to this Data Space.")
    # An entity is the whole Data Space's context; a personal table is its owner's alone (BR-111).
    if scope == "personal":
        raise field_error("primary_dataset_id", "A personal table cannot be an entity.")
    entity = context.SemanticEntity
    holder = await session.scalar(
        select(entity.code).where(
            entity.data_space_id == data_space,
            entity.primary_dataset_id == dataset_id,
            entity.status != "retired",
            entity.id != except_entity if except_entity else literal(True),
        )
    )
    if holder is not None:
        raise Problem(409, "conflict", f"The table is already the entity {holder}'s.")
    columns = set(
        (
            await session.scalars(
                select(catalog.ColumnMeta.name).where(
                    catalog.ColumnMeta.dataset_id == dataset_id,
                    catalog.ColumnMeta.removed_in_version.is_(None),
                )
            )
        ).all()
    )
    if unknown := [c for c in key_columns if c not in columns]:
        raise field_error("key_columns", f"Not columns of the table: {', '.join(unknown)}.")


async def _in_use(session: AsyncSession, row: context.SemanticEntity) -> tuple[int, int, int]:
    """Dimensions, measures and non-retired metrics that use the entity."""
    dimension_ids = list(
        (
            await session.scalars(
                select(context.SemanticDimension.id).where(
                    context.SemanticDimension.entity_id == row.id
                )
            )
        ).all()
    )
    measures = await session.scalar(
        select(func.count()).where(context.SemanticMeasure.entity_id == row.id)
    )
    metrics = await session.scalar(
        select(func.count()).select_from(_metrics_using(row, dimension_ids).subquery())
    )
    return len(dimension_ids), measures or 0, metrics or 0


async def _refuse_in_use(session: AsyncSession, row: context.SemanticEntity, what: str) -> None:
    dimensions, measures, metrics = await _in_use(session, row)
    if dimensions or measures or metrics:
        raise Problem(
            409,
            "in_use",
            f"{what}: the entity has {dimensions} dimension(s), {measures} measure(s) and"
            f" {metrics} metric(s) using it; declare a new entity instead.",
        )


def _refuse_pending(row: context.SemanticEntity) -> None:
    if waiting_change(row.pending_change) is not None:
        raise Problem(409, "pending_change", "The entity already has a change waiting for review.")


def _propose(
    session: AsyncSession,
    principal: Principal,
    row: context.SemanticEntity,
    action: str,
    event: str,
    fields: dict[str, Any],
    /,
    **payload: Any,
) -> None:
    """The pending change on the row and its event, in one transaction, named by one request_id
    (the worker acts only on the change it names); updated_at stays, so the accepted change can
    still tell whether the row moved under it."""
    request_id = str(uuid7())
    row.pending_change = {
        "action": action,
        "fields": jsonable(fields),
        "requested_by": str(principal.user_id),
        "requested_at": now().isoformat(),
        "request_id": request_id,
    }
    emit(
        session,
        principal,
        "semantic_entity",
        row.id,
        event,
        entity_id=row.id,
        data_space_id=row.data_space_id,
        request_id=request_id,
        **payload,
    )


async def _entity_view(session: AsyncSession, row: context.SemanticEntity) -> EntityView:
    await session.flush()
    await session.refresh(row)
    return (await _entity_views(session, [row], row.data_space_id))[0]


@router.post(
    "/v1/entities",
    status_code=201,
    response_model=EntityView,
    **endpoint("POST", "/v1/entities", operation_id="createEntity"),
)
async def create_entity(
    body: EntityCreate, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> EntityView:
    """A draft, live only once review accepts it (the check of its key comes first)."""
    async with transaction(ROLE, principal) as session:
        taken = await session.scalar(
            select(context.SemanticEntity.status).where(
                context.SemanticEntity.data_space_id == data_space,
                context.SemanticEntity.code == body.code,
            )
        )
        if taken is not None:
            raise Problem(409, "conflict", f"The code {body.code} is taken ({taken}).")
        await _check_table_and_keys(session, data_space, body.primary_dataset_id, body.key_columns)
        row = context.SemanticEntity(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            status="draft",
            created_by=principal.user_id,
            updated_by=principal.user_id,
            **body.model_dump(),
        )
        session.add(row)
        _propose(session, principal, row, "create", "entity.created", {})
        return await _entity_view(session, row)


@router.patch(
    "/v1/entities/{key}",
    status_code=202,
    response_model=EntityView,
    **endpoint(
        "PATCH",
        "/v1/entities/{key}",
        operation_id="updateEntity",
        answers={200: {"model": EntityView, "description": "A draft, edited and sent again"}},
    ),
)
async def update_entity(
    body: EntityPatch,
    key: Annotated[str, Path(max_length=200)],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    request: Request,
    response: Response,
) -> EntityView:
    """A draft is edited and sent to review again (200). An active entity keeps its row: the
    change waits for review (202)."""
    async with transaction(ROLE, principal) as session:
        row = await _entity(session, principal, data_space, key, lock=True)
        still_current(request, row.updated_at)
        if row.status == "retired":
            raise Problem(409, "invalid_state", "A retired entity is not edited.")
        _refuse_pending(row)
        sent = body.model_dump(include=body.model_fields_set)
        after = {k: v for k, v in sent.items() if getattr(row, k) != v}
        if not after:
            raise field_error("body", "Nothing changes; use :submit to send the draft again.")
        if after.keys() & _GRAIN:
            await _check_table_and_keys(
                session,
                data_space,
                after.get("primary_dataset_id", row.primary_dataset_id),
                after.get("key_columns", row.key_columns),
                except_entity=row.id,
            )
            if row.status == "active":
                await _refuse_in_use(session, row, "The table and key cannot change")
        if row.status == "draft":
            for k, v in after.items():
                setattr(row, k, v)
            row.updated_by, row.updated_at = principal.user_id, now()
            _propose(session, principal, row, "create", "entity.created", {})
            response.status_code = 200
        else:
            _propose(
                session,
                principal,
                row,
                "update",
                "entity.change_requested",
                after,
                requested_by=principal.user_id,
                before={k: getattr(row, k) for k in after},
                after=after,
                base_updated_at=row.updated_at.isoformat(),
            )
        return await _entity_view(session, row)


# What an in-use part may still change (approach A): the rest would move a figure under a
# certified metric; a measure's additivity changes through its own proposal.
_OPEN_WHEN_USED = {"dimensions": {"name"}, "measures": {"name", "unit"}}
_PART_TABLES: dict[str, Any] = {
    "dimensions": context.SemanticDimension,
    "measures": context.SemanticMeasure,
}
_PART_DEFAULTS: dict[str, dict[str, Any]] = {
    "dimensions": {"is_time": False},
    "measures": {"additivity": "full", "unit": None},
}


async def _checked_parts(
    session: AsyncSession, row: context.SemanticEntity, body: EntityParts
) -> dict[str, list[dict[str, Any]]]:
    """The ops as they will be written: codes free in the Data Space, the parts updated or removed
    of this entity and as read (`before`), expressions reading only the primary table's columns,
    measure expressions aggregated; in-use parts keep what approach A locks."""
    table = await session.get(catalog.Dataset, row.primary_dataset_id)
    if table is None:
        raise Problem(409, "invalid_state", "The entity's table is gone.")
    source = await session.get(catalog.Source, table.source_id) if table.source_id else None
    dialect = DIALECTS.get(source.kind, "postgres") if source else "postgres"
    columns = {
        c.lower()
        for c in (
            await session.scalars(
                select(catalog.ColumnMeta.name).where(
                    catalog.ColumnMeta.dataset_id == table.id,
                    catalog.ColumnMeta.removed_in_version.is_(None),
                )
            )
        ).all()
    }
    ops: dict[str, Sequence[DimensionOp | MeasureOp]] = {
        "dimensions": body.dimensions,
        "measures": body.measures,
    }
    added = [o.code for o in body.dimensions if o.op == "add"]
    added += [o.code for o in body.measures if o.op == "add"]
    taken = set()
    for model in _PART_TABLES.values():
        taken |= set(
            (
                await session.scalars(
                    select(model.code).where(
                        model.data_space_id == row.data_space_id, model.code.in_(added)
                    )
                )
            ).all()
        )
    uses = await parts_in_use(session, row)
    out: dict[str, list[dict[str, Any]]] = {}
    for kind, model in _PART_TABLES.items():
        parts = {
            p.code: p
            for p in (await session.scalars(select(model).where(model.entity_id == row.id))).all()
        }
        out[kind] = []
        for op in ops[kind]:
            sent = op.model_dump(include=op.model_fields_set - {"op", "code", "before"})
            current = parts.get(op.code)
            if op.op == "add" and op.code in taken:
                raise field_error(kind, f"The code {op.code} is taken in this Data Space.")
            if op.op != "add" and current is None:
                raise field_error(kind, f"The entity has no {kind[:-1]} {op.code}.")
            use = uses.get(op.code, InUse())
            if op.op == "update" and op.before is not None:
                before = op.before.model_dump(include=op.before.model_fields_set)
                if any(getattr(current, k) != v for k, v in before.items()):
                    raise Problem(412, "precondition_failed", STALE)
                if use.locked and sent.keys() - _OPEN_WHEN_USED[kind]:
                    raise Problem(
                        409,
                        "in_use",
                        f"{op.code} is in use ({'; '.join(use.reasons)}): only"
                        f" {', '.join(sorted(_OPEN_WHEN_USED[kind]))} change.",
                    )
            if op.op == "remove" and not use.removable:
                raise Problem(
                    409, "in_use", f"{op.code} cannot be removed: {'; '.join(use.reasons)}."
                )
            if "expression" in sent:
                sent["expression"] = _part_expression(
                    kind, op.code, sent, current, dialect, table.table_name, columns
                )
            elif "aggregation" in sent:
                raise field_error(kind, f"{op.code}: send the expression with its aggregation.")
            if op.op == "add":
                sent = {**_PART_DEFAULTS[kind], **sent}
            elif op.op == "update" and op.before is not None:
                sent["before"] = before
            out[kind].append({"op": op.op, "code": op.code, **sent})
    return out


def _part_expression(
    kind: str,
    code: str,
    sent: dict[str, Any],
    current: Any,
    dialect: str,
    table: str,
    columns: set[str],
) -> str:
    expression: str = sent["expression"]
    try:
        refs = column_refs(expression, dialect)
        aggregates = has_aggregate(expression, dialect)
        if kind == "measures":
            expression = aggregate(
                expression, sent.get("aggregation") or current.aggregation, dialect
            )
    except ValueError as exc:
        raise field_error(kind, f"{code}: {exc}") from exc
    if kind == "dimensions" and aggregates:
        raise field_error(kind, f"{code}: a dimension does not aggregate.")
    if other := sorted({t for t, _ in refs if t and t.lower() != table.lower()}):
        raise field_error(kind, f"{code}: reads only {table}, not {', '.join(other)}.")
    if unknown := sorted({c for _, c in refs if c.lower() not in columns}):
        raise field_error(kind, f"{code}: not columns of {table}: {', '.join(unknown)}.")
    return expression


async def _write_parts(
    session: AsyncSession,
    principal: Principal,
    row: context.SemanticEntity,
    fields: dict[str, list[dict[str, Any]]],
) -> None:
    for kind, model in _PART_TABLES.items():
        for op in fields[kind]:
            values = {k: v for k, v in op.items() if k not in ("op", "code", "before")}
            where = (model.entity_id == row.id, model.code == op["code"])
            if op["op"] == "add":
                session.add(
                    model(
                        id=uuid7(),
                        org_id=row.org_id,
                        data_space_id=row.data_space_id,
                        entity_id=row.id,
                        code=op["code"],
                        created_by=principal.user_id,
                        updated_by=principal.user_id,
                        **values,
                    )
                )
            elif op["op"] == "update":
                await session.execute(
                    update(model)
                    .where(*where)
                    .values(**values, updated_by=principal.user_id, updated_at=now())
                )
            else:
                await session.execute(delete(model).where(*where))


@router.post(
    "/v1/entities/{key}/parts",
    status_code=202,
    response_model=EntityDetail,
    **endpoint(
        "POST",
        "/v1/entities/{key}/parts",
        operation_id="updateEntityParts",
        answers={200: {"model": EntityDetail, "description": "A draft, written at once"}},
    ),
)
async def update_entity_parts(
    body: EntityParts,
    key: Annotated[str, Path(max_length=200)],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    request: Request,
    response: Response,
) -> EntityDetail:
    """Add, change and remove an entity's dimensions and measures as one change of the entity
    (the Aggregate root). A draft's are written at once (200): the agent reads only an active
    entity's parts. An active entity's wait for review in pending_change (202)."""
    async with transaction(ROLE, principal) as session:
        row = await _entity(session, principal, data_space, key, lock=True)
        still_current(request, row.updated_at)
        if row.status == "retired":
            raise Problem(409, "invalid_state", "A retired entity is not edited.")
        _refuse_pending(row)
        fields = await _checked_parts(session, row, body)
        if row.status == "draft":
            await _write_parts(session, principal, row, fields)
            row.updated_by, row.updated_at = principal.user_id, now()
            response.status_code = 200
        else:
            _propose(
                session,
                principal,
                row,
                "parts",
                "entity.change_requested",
                fields,
                action="parts",
                fields=fields,
                requested_by=principal.user_id,
                base_updated_at=row.updated_at.isoformat(),
            )
        await session.flush()
        await session.refresh(row)
        return await _entity_detail(session, row, data_space)


@router.post(
    "/v1/entities/{key}:submit",
    status_code=202,
    response_model=EntityView,
    **endpoint("POST", "/v1/entities/{key}:submit", operation_id="submitEntity"),
)
async def submit_entity(
    key: Annotated[str, Path(max_length=200)],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> EntityView:
    """Send a draft to review again as it is (after a refusal, or a key check its data failed)."""
    async with transaction(ROLE, principal) as session:
        row = await _entity(session, principal, data_space, key, lock=True)
        if row.status != "draft":
            raise Problem(
                409, "invalid_state", f"The entity is {row.status}; only a draft is sent."
            )
        _refuse_pending(row)
        _propose(session, principal, row, "create", "entity.created", {})
        return await _entity_view(session, row)


@router.post(
    "/v1/entities/{key}:retire",
    status_code=202,
    response_model=EntityView,
    **endpoint(
        "POST",
        "/v1/entities/{key}:retire",
        operation_id="retireEntity",
        answers={200: {"model": EntityView, "description": "A draft, retired at once"}},
    ),
)
async def retire_entity(
    body: EntityRetire,
    key: Annotated[str, Path(max_length=200)],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    response: Response,
) -> EntityView:
    """An active entity: asked for, decided by someone else, active until then (202). A draft
    never reached the agent, so nothing it changes can break: retired at once, its table freed
    (200)."""
    async with transaction(ROLE, principal) as session:
        row = await _entity(session, principal, data_space, key, lock=True)
        if row.status == "retired":
            raise Problem(409, "invalid_state", "The entity is already retired.")
        _refuse_pending(row)
        if row.status == "draft":
            row.status, row.pending_change = "retired", None
            row.updated_by, row.updated_at = principal.user_id, now()
            audit(
                session,
                principal,
                action="entity.retire",
                object_kind="semantic_entity",
                object_id=row.id,
                after={"status": "retired", "reason": body.reason},
            )
            response.status_code = 200
            return await _entity_view(session, row)
        await _refuse_in_use(session, row, "The entity cannot be retired")
        _propose(
            session,
            principal,
            row,
            "retire",
            "entity.retire_requested",
            {"reason": body.reason},
            requested_by=principal.user_id,
            reason=body.reason,
        )
        return await _entity_view(session, row)


# ---------------------------------------------------------------- relationships (UC-07-02)


@router.post(
    "/v1/relationships",
    status_code=201,
    response_model=RelationshipView,
    **endpoint("POST", "/v1/relationships", operation_id="createRelationship"),
)
async def create_relationship(
    body: RelationshipCreate, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> RelationshipView:
    async with transaction(ROLE, principal) as session:
        wanted = {body.from_dataset_id, body.to_dataset_id}
        if wanted - await _datasets_in_space(session, wanted, data_space):
            raise field_error("from_dataset_id", "Both datasets must belong to this Data Space.")
        # BR-100: a declared relationship waits for review before the compiler joins on it.
        row = context.Relationship(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            from_dataset_id=body.from_dataset_id,
            from_columns=body.from_columns,
            to_dataset_id=body.to_dataset_id,
            to_columns=body.to_columns,
            cardinality=body.cardinality,
            origin="declared",
            status="pending_review",
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        emit(
            session,
            principal,
            "relationship",
            row.id,
            "relationship.created",
            relationship_id=row.id,
            data_space_id=data_space,
            status=row.status,
        )
        await session.flush()
        await session.refresh(row)
        return RelationshipView.model_validate(row)


@router.post(
    "/v1/relationships/{id}:retire",
    status_code=202,
    response_model=RelationshipView,
    **endpoint("POST", "/v1/relationships/{id}:retire", operation_id="retireRelationship"),
)
async def retire_relationship(
    relationship_id: Annotated[uuid.UUID, Path(alias="id")],
    body: RelationshipRetire,
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> RelationshipView:
    """Ask for an active relationship to stop being joined on. Approved relationships could not be
    taken back at all: a scan's role-playing joins (ship and due dates beside the order date)
    accepted by mistake left the compiler two paths to the calendar for good. Like declaring
    one, retiring is proposed and someone else decides (BR-100); it stays active until then."""
    async with transaction(ROLE, principal) as session:
        row = await session.get(context.Relationship, relationship_id, with_for_update=True)
        if row is None or row.data_space_id != data_space:
            raise Problem(404, "not_found", "No such relationship in this Data Space.")
        if row.status != "active":
            raise Problem(
                409,
                "invalid_state",
                f"The relationship is {row.status}; only an active one is retired.",
            )
        emit(
            session,
            principal,
            "relationship",
            row.id,
            "relationship.retire_requested",
            relationship_id=row.id,
            data_space_id=data_space,
            requested_by=principal.user_id,
            reason=body.reason.strip(),
        )
        await session.flush()
        return RelationshipView.model_validate(row)


# ---------------------------------------------------------------- synonyms (UC-07-02, UC-07-09)

_TARGETS: dict[str, Any] = {
    "metric": context.Metric,
    "dimension": context.SemanticDimension,
    "value": context.SemanticDimension,
    "measure": context.SemanticMeasure,
    "entity": context.SemanticEntity,
}


async def _target_exists(
    session: AsyncSession, kind: str, target_id: uuid.UUID, data_space: uuid.UUID
) -> bool:
    if kind == "column":
        # Columns are catalog rows; svc_context reads them through catalog_read.
        return bool(
            await session.scalar(
                select(
                    exists().where(
                        catalog.ColumnMeta.id == target_id,
                        catalog.ColumnMeta.dataset_id == catalog.Dataset.id,
                        catalog.Dataset.data_space_id == data_space,
                    )
                )
            )
        )
    model = _TARGETS[kind]
    return bool(
        await session.scalar(
            select(exists().where(model.id == target_id, model.data_space_id == data_space))
        )
    )


async def _make_ambiguous(
    session: AsyncSession,
    principal: Principal,
    data_space: uuid.UUID,
    body: SynonymCreate,
    norm: str,
    existing: context.Synonym,
) -> uuid.UUID:
    """UC-07-02 E1: the phrase already means something else. Nothing is overwritten; the
    glossary term of that phrase holds both meanings and goes back to review (UC-07-09)."""
    meaning_new = {
        "target_kind": body.target_kind,
        "target_id": str(body.target_id),
        "target_value": body.target_value,
    }
    meaning_old = {
        "target_kind": existing.target_kind,
        "target_id": str(existing.target_id),
        "target_value": existing.target_value,
    }
    term = await session.scalar(
        select(context.GlossaryTerm)
        .where(
            context.GlossaryTerm.data_space_id == data_space, context.GlossaryTerm.term_norm == norm
        )
        .with_for_update()
    )
    if term is None:
        term = context.GlossaryTerm(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            term=body.phrase,
            term_norm=norm,
            definition=body.phrase,
            meanings=[meaning_old, meaning_new],
            default_meaning=0,
            status="pending_review",
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(term)
        event = "glossary_term.created"
    else:
        meanings = list(term.meanings or [])
        known = {
            (m.get("target_kind"), m.get("target_id")) for m in meanings if isinstance(m, dict)
        }
        for meaning in (meaning_old, meaning_new):
            if (meaning["target_kind"], meaning["target_id"]) not in known:
                meanings.append(meaning)
        term.meanings = meanings
        if term.default_meaning is None:
            term.default_meaning = 0
        term.status = "pending_review"
        term.updated_by, term.updated_at = principal.user_id, now()
        event = "glossary_term.changed"
    emit(
        session,
        principal,
        "glossary_term",
        term.id,
        event,
        glossary_term_id=term.id,
        data_space_id=data_space,
        status=term.status,
        ambiguous=True,
    )
    return term.id


@router.get(
    "/v1/synonyms",
    response_model=Page[SynonymView],
    **endpoint("GET", "/v1/synonyms", operation_id="listSynonyms"),
)
async def list_synonyms(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: ContextPage,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status: Annotated[str | None, Query(max_length=40)] = None,
    target_kind: Annotated[str | None, Query(max_length=40)] = None,
    target_id: uuid.UUID | None = None,
) -> Page[SynonymView]:
    synonym = context.Synonym
    query = select(synonym).where(
        synonym.org_id == principal.org_id, synonym.data_space_id == data_space
    )
    for column, value in (
        (synonym.status, status),
        (synonym.target_kind, target_kind),
        (synonym.target_id, target_id),
    ):
        if value is not None:
            query = query.where(column == value)
    if q:
        # Matched on the normalised phrase, as the planner matches a question (D4.5).
        query = query.where(synonym.phrase_norm.contains(normalize(q), autoescape=True))
    async with transaction(ROLE, principal) as session:
        items, token = await keyset_page(session, query, synonym, page, SynonymView.model_validate)
    return Page(items=items, next_page_token=token)


@router.post(
    "/v1/synonyms",
    status_code=201,
    response_model=SynonymView,
    **endpoint("POST", "/v1/synonyms", operation_id="createSynonym"),
)
async def create_synonym(
    body: SynonymCreate, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> SynonymView:
    norm = normalize(body.phrase)
    if not norm:
        raise field_error("phrase", "phrase is empty once normalised.")
    async with transaction(ROLE, principal) as session:
        if not await _target_exists(session, body.target_kind, body.target_id, data_space):
            raise field_error(
                "target_id", "target_id names nothing of that kind in this Data Space."
            )
        same = await session.scalar(
            select(context.Synonym).where(
                context.Synonym.data_space_id == data_space,
                context.Synonym.phrase_norm == norm,
                context.Synonym.target_kind == body.target_kind,
                context.Synonym.target_id == body.target_id,
                context.Synonym.status != "rejected",
            )
        )
        if same is not None:
            raise Problem(409, "conflict", "This phrase already points at that target.")
        other = await session.scalar(
            select(context.Synonym)
            .where(
                context.Synonym.data_space_id == data_space,
                context.Synonym.phrase_norm == norm,
                context.Synonym.status == "active",
            )
            .limit(1)
        )
        row = context.Synonym(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            phrase=body.phrase,
            phrase_norm=norm,
            target_kind=body.target_kind,
            target_id=body.target_id,
            target_value=body.target_value,
            origin="manual",
            status="pending_review",
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        term_id = (
            await _make_ambiguous(session, principal, data_space, body, norm, other)
            if other is not None
            else None
        )
        emit(
            session,
            principal,
            "synonym",
            row.id,
            "synonym.created",
            synonym_id=row.id,
            data_space_id=data_space,
            status=row.status,
            glossary_term_id=term_id,
        )
        await session.flush()
        await session.refresh(row)
        view = SynonymView.model_validate(row)
        view.glossary_term_id = term_id
        return view


# ---------------------------------------------------------------- examples (UC-07-02)


# A sample query is read-only: one query (libs.sql_guard). Whether it runs and matches its metrics
# is the checker's job before review (UC-07-02 step 2).
# A verified query names its period with these (worker sqlgen/verified.py binds them to dates).
_PERIOD_PLACEHOLDER = re.compile(r":(?:period_start|period_end)\b")


def _read_only_sql(sql: str) -> str:
    """The statement without its trailing semicolon; 422 unless it is one read-only query
    (BR-22), its period placeholders read as the date literals they become."""
    sql = sql.strip().rstrip(";").strip()
    problem = read_only_problem(_PERIOD_PLACEHOLDER.sub("'2026-01-01'", sql))
    if problem:
        raise field_error("sql", f"sql must be one read-only query: {problem}.")
    return sql


@router.get(
    "/v1/examples",
    response_model=Page[ExampleView],
    **endpoint("GET", "/v1/examples", operation_id="listExamples"),
)
async def list_examples(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: ContextPage,
    status: Annotated[str | None, Query(max_length=40)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    origin: Annotated[str | None, Query(max_length=40)] = None,
) -> Page[ExampleView]:
    example = context.ExampleQuery
    query = select(example).where(
        example.org_id == principal.org_id, example.data_space_id == data_space
    )
    for column, value in ((example.status, status), (example.origin, origin)):
        if value is not None:
            query = query.where(column == value)
    if q:
        query = query.where(example.question.icontains(q, autoescape=True))
    async with transaction(ROLE, principal) as session:
        items, token = await keyset_page(session, query, example, page, ExampleView.model_validate)
    return Page(items=items, next_page_token=token)


@router.post(
    "/v1/examples",
    status_code=201,
    response_model=ExampleView,
    **endpoint("POST", "/v1/examples", operation_id="createExample"),
)
async def create_example(
    body: ExampleCreate, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> ExampleView:
    sql = _read_only_sql(body.sql)
    metric_ids = list(dict.fromkeys(body.metric_ids or []))
    async with transaction(ROLE, principal) as session:
        if metric_ids:
            found = set(
                (
                    await session.scalars(
                        select(context.Metric.id).where(
                            context.Metric.id.in_(metric_ids),
                            context.Metric.data_space_id == data_space,
                        )
                    )
                ).all()
            )
            if set(metric_ids) - found:
                raise field_error(
                    "metric_ids", "metric_ids names a metric outside this Data Space."
                )
        # BR-118: an example is a model sample only once reviewed and still running; it starts
        # as a draft the checker runs before it goes to review (AC-07-02-02).
        row = context.ExampleQuery(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            question=body.question,
            sql=sql,
            metric_ids=metric_ids,
            origin="manual",
            status="draft",
            created_by=principal.user_id,
            sql_changed_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        emit(
            session,
            principal,
            "example_query",
            row.id,
            "example_query.created",
            example_query_id=row.id,
            data_space_id=data_space,
            status=row.status,
        )
        await session.flush()
        await session.refresh(row)
        return ExampleView.model_validate(row)


# A confirmed example is one the checker has run (pending_review) or one already confirmed; a
# draft has not been run yet and a stale one no longer runs (BR-118).
_CONFIRMABLE = ("pending_review", "active")


@router.patch(
    "/v1/examples/{id}",
    response_model=ExampleView,
    **endpoint("PATCH", "/v1/examples/{id}", operation_id="updateExample"),
)
async def update_example(
    body: ExamplePatch,
    example_id: Annotated[uuid.UUID, Path(alias="id")],
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
) -> ExampleView:
    changes = body.model_dump(exclude_unset=True)
    for name in ("question", "sql", "status"):
        if name in changes and changes[name] is None:
            raise field_error(name, f"{name} cannot be null.")
    sql = _read_only_sql(body.sql) if body.sql is not None else None
    async with transaction(ROLE, principal) as session:
        row = await session.scalar(
            select(context.ExampleQuery)
            .where(
                context.ExampleQuery.id == example_id,
                context.ExampleQuery.org_id == principal.org_id,
                context.ExampleQuery.data_space_id == data_space,
            )
            .with_for_update()
        )
        if row is None:
            raise Problem(404, "not_found", "Example not found.")
        previous = row.status
        rerun = sql is not None and sql != row.sql
        if rerun and body.status == "active":
            # The api has no warehouse: a new SQL is run by the checker first, then confirmed.
            raise field_error("status", "A changed SQL runs again before it is confirmed.")
        if body.status == "active" and row.status not in _CONFIRMABLE:
            raise Problem(
                409,
                "invalid_state",
                f"The example is {row.status}; it is confirmed once the checker has run its SQL.",
            )
        # The SQL's last author counts as much as the creator: changing someone's SQL does not
        # make the example one's own to confirm. Re-sending the status an active example
        # already has confirms nothing, so it is neither checked nor recorded again.
        self_approved = (
            body.status == "active"
            and previous != "active"
            and two_people(
                principal,
                row.created_by,
                row.sql_changed_by,
                message="The one who created or last changed the example does not confirm it"
                " unless the organisation allows self-approval.",
            )
        )
        if body.question is not None:
            row.question = body.question
        if sql is not None and rerun:
            # Out of the standard set until the checker has run the new SQL (BR-118): it goes
            # back to draft, as a new example does, and the checker acts on the event below.
            row.sql, row.status, row.last_verified_at = sql, "draft", None
            row.sql_changed_by = principal.user_id
        if body.status is not None:
            row.status = body.status
        row.updated_by, row.updated_at = principal.user_id, now()
        emit(
            session,
            principal,
            "example_query",
            row.id,
            "example_query.updated",
            example_query_id=row.id,
            data_space_id=data_space,
            changed=sorted(changes),
            previous_status=previous,
            status=row.status,
            rerun_sql=rerun,
        )
        await session.flush()
        await session.refresh(row)
        if self_approved:
            await record_self_approval(
                principal, step="example.confirm", object_kind="example_query", object_id=row.id
            )
        return ExampleView.model_validate(row)


# ---------------------------------------------------------------- glossary (UC-07-09)


@router.get(
    "/v1/terms",
    response_model=Page[TermView],
    **endpoint("GET", "/v1/terms", operation_id="listTerms"),
)
async def list_terms(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: ContextPage,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status: str | None = None,
) -> Page[TermView]:
    term = context.GlossaryTerm
    query = select(term).where(term.org_id == principal.org_id, term.data_space_id == data_space)
    if status:
        query = query.where(term.status == status)
    if q:
        query = query.where(
            or_(
                term.term_norm.contains(normalize(q), autoescape=True),
                term.definition.icontains(q, autoescape=True),
            )
        )
    async with transaction(ROLE, principal) as session:
        items, token = await keyset_page(session, query, term, page, TermView.model_validate)
    return Page(items=items, next_page_token=token)


@router.post(
    "/v1/terms",
    status_code=201,
    response_model=TermView,
    **endpoint("POST", "/v1/terms", operation_id="createTerm"),
)
async def create_term(
    body: TermCreate, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> TermView:
    norm = normalize(body.term)
    if not norm:
        raise field_error("term", "term is empty once normalised.")
    async with transaction(ROLE, principal) as session:
        row = context.GlossaryTerm(
            id=uuid7(),
            org_id=principal.org_id,
            data_space_id=data_space,
            term=body.term,
            term_norm=norm,
            definition=body.definition,
            meanings=body.meanings or [],
            default_meaning=body.default_meaning,
            legal_basis=body.legal_basis,
            status="pending_review",
            created_by=principal.user_id,
            updated_by=principal.user_id,
        )
        session.add(row)
        emit(
            session,
            principal,
            "glossary_term",
            row.id,
            "glossary_term.created",
            glossary_term_id=row.id,
            data_space_id=data_space,
            status=row.status,
        )
        await session.flush()
        await session.refresh(row)
        return TermView.model_validate(row)


@router.get(
    "/v1/unmapped-phrases",
    response_model=Page[UnmappedPhraseView],
    **endpoint("GET", "/v1/unmapped-phrases", operation_id="listUnmappedPhrases"),
)
async def list_unmapped_phrases(
    principal: CurrentPrincipal,
    data_space: CurrentDataSpace,
    page: ContextPage,
    status: str | None = None,
    min_count: Annotated[int | None, Query(ge=1)] = None,
) -> Page[UnmappedPhraseView]:
    phrase = context.UnmappedPhrase
    # The most asked first (UC-07-09 step 3); open ones unless another status is asked for.
    query = select(phrase).where(
        phrase.org_id == principal.org_id,
        phrase.data_space_id == data_space,
        phrase.status == (status or "open"),
    )
    if min_count is not None:
        query = query.where(phrase.ask_count >= min_count)
    if page.cursor:
        try:
            after = (int(page.cursor["ask_count"]), uuid.UUID(page.cursor["id"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise invalid_page_token() from exc
        query = query.where(
            or_(
                phrase.ask_count < after[0],
                (phrase.ask_count == after[0]) & (phrase.id < after[1]),
            )
        )
    query = query.order_by(phrase.ask_count.desc(), phrase.id.desc()).limit(page.page_size + 1)
    async with transaction(ROLE, principal) as session:
        rows = list((await session.scalars(query)).all())
    more = len(rows) > page.page_size
    rows = rows[: page.page_size]
    token = {"ask_count": rows[-1].ask_count, "id": str(rows[-1].id)} if more else None
    return Page(
        items=[UnmappedPhraseView.model_validate(r) for r in rows],
        next_page_token=encode_page_token(token),
    )


@router.put(
    "/v1/me/term-preferences",
    response_model=list[UserTermPrefView],
    **endpoint("PUT", "/v1/me/term-preferences", operation_id="putTermPreferences"),
)
async def put_term_preferences(
    body: TermPreferencesPut, principal: CurrentPrincipal, data_space: CurrentDataSpace
) -> list[UserTermPrefView]:
    """Replaces the caller's personal readings in this Data Space (UC-07-09 4a). They apply to
    the caller's own questions only, never to published reports, closed periods or shared
    answers (BR-123): the planner reads them, nothing else does."""
    wanted: dict[uuid.UUID, int] = {}
    for pref in body.preferences:
        if pref.glossary_term_id in wanted:
            raise field_error("preferences", "A term appears twice in preferences.")
        wanted[pref.glossary_term_id] = pref.meaning_index
    async with transaction(ROLE, principal) as session:
        terms = {
            t.id: t
            for t in (
                await session.scalars(
                    select(context.GlossaryTerm).where(
                        context.GlossaryTerm.id.in_(list(wanted)),
                        context.GlossaryTerm.data_space_id == data_space,
                        context.GlossaryTerm.status == "active",
                    )
                )
            ).all()
        }
        for term_id, index in wanted.items():
            term = terms.get(term_id)
            if term is None:
                raise field_error(
                    "preferences",
                    "A preference names a term that is not active in this Data Space.",
                )
            if index >= len(term.meanings or []):
                raise field_error("preferences", "meaning_index is not a meaning of that term.")
        await session.execute(
            delete(context.UserTermPref).where(
                context.UserTermPref.user_id == principal.user_id,
                context.UserTermPref.data_space_id == data_space,
            )
        )
        rows = [
            context.UserTermPref(
                id=uuid7(),
                org_id=principal.org_id,
                data_space_id=data_space,
                user_id=principal.user_id,
                glossary_term_id=term_id,
                meaning_index=index,
                created_by=principal.user_id,
                updated_by=principal.user_id,
            )
            for term_id, index in wanted.items()
        ]
        session.add_all(rows)
        emit(
            session,
            principal,
            "user_term_pref",
            principal.user_id,
            "user_term_pref.replaced",
            user_id=principal.user_id,
            data_space_id=data_space,
            glossary_term_ids=list(wanted),
        )
        await session.flush()
        for row in rows:
            await session.refresh(row)
        return [UserTermPrefView.model_validate(r) for r in rows]

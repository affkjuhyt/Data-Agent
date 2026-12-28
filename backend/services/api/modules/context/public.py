"""What other api modules may ask the context module.

ADR-28: modules call each other through public interfaces. The inbox decides a data product's
activation proposal but cannot read context.data_product; it asks here who created the product,
because the creator accepting it is a self-approval (BR-175) even when an editor submitted it.

The inbox also says what a proposal changes in words (inbox/describe.py, P07 "Thay đổi"), and a
proposal's diff carries ids of the semantic layer and the document store. It asks here for their
names instead of reading those schemas itself: svc_context reads them as the caller (RLS keeps
their organisation), a knowledge page only to its readers (BR-163), and only within the Data
Space the caller named, so an id from elsewhere stays unnamed. Datasets and sources are the catalog's to name (catalog/public.py).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from libs import metric_tree
from libs.dataagent_db.models import context, document
from services.api.kernel.auth import Principal
from services.api.kernel.db import transaction
from services.api.modules.context.common import ROLE, page_readable, readable_data_spaces

NameKind = Literal[
    "metric",
    "dimension",
    # A dimension named by its code: metric_change diffs list allowed dimensions by code.
    "dimension_code",
    "measure",
    "entity",
    "document",
    "data_product",
    "knowledge_page",
]


@dataclass(frozen=True)
class Name:
    name: str
    # The object's code (a metric's TON_KHO).
    code: str | None = None


def _ids(values: Iterable[str]) -> set[uuid.UUID]:
    out = set()
    for value in values:
        try:
            out.add(uuid.UUID(str(value)))
        except ValueError:
            continue
    return out


async def _metrics(session: AsyncSession, space: uuid.UUID, ids: set[uuid.UUID]) -> dict[str, Name]:
    metric, version = context.Metric, context.MetricVersion
    found = {
        row.id: row
        for row in (
            await session.execute(
                select(metric.id, metric.code, metric.current_version).where(
                    metric.id.in_(ids), metric.data_space_id == space
                )
            )
        ).all()
    }
    if not found:
        return {}
    # The name of the version in use, else of the latest one (a metric not certified yet).
    names: dict[uuid.UUID, str] = {}
    for row in (
        await session.execute(
            select(version.metric_id, version.version, version.display_name)
            .where(version.metric_id.in_(found))
            .order_by(version.version.desc())
        )
    ).all():
        if row.version == found[row.metric_id].current_version or row.metric_id not in names:
            names[row.metric_id] = row.display_name
    return {
        str(mid): Name(name=names.get(mid, row.code), code=row.code) for mid, row in found.items()
    }


async def _coded(
    session: AsyncSession, model: Any, space: uuid.UUID, ids: set[uuid.UUID]
) -> dict[str, Name]:
    rows = await session.execute(
        select(model.id, model.name, model.code).where(
            model.id.in_(ids), model.data_space_id == space
        )
    )
    return {str(r.id): Name(name=r.name, code=r.code) for r in rows.all()}


async def _dimension_codes(
    session: AsyncSession, space: uuid.UUID, codes: set[str]
) -> dict[str, Name]:
    dim = context.SemanticDimension
    rows = await session.execute(
        select(dim.name, dim.code).where(dim.code.in_(codes), dim.data_space_id == space)
    )
    return {r.code: Name(name=r.name, code=r.code) for r in rows.all()}


async def _documents(
    session: AsyncSession, space: uuid.UUID, ids: set[uuid.UUID]
) -> dict[str, Name]:
    doc, collection = document.Document, document.Collection
    rows = await session.execute(
        select(doc.id, doc.title, doc.file_name)
        .join(collection, collection.id == doc.collection_id)
        .where(doc.id.in_(ids), collection.data_space_id == space)
    )
    return {str(r.id): Name(name=r.title or r.file_name) for r in rows.all()}


async def _pages(
    session: AsyncSession, principal: Principal, space: uuid.UUID, ids: set[uuid.UUID]
) -> dict[str, Name]:
    """Only the pages the caller may read (BR-163, page_readable). Not through the reader policy:
    that one also hides a page not served yet, which is what a knowledge_page proposal is about."""
    page = context.KnowledgePage
    rows = await session.execute(
        select(
            page.id, page.title, page.slug, page.required_data_space_ids, page.classification
        ).where(page.id.in_(ids), page.data_space_id == space)
    )
    found = rows.all()
    spaces = await readable_data_spaces(session, principal) if found else []
    return {
        str(r.id): Name(name=r.title, code=r.slug)
        for r in found
        if page_readable(r.required_data_space_ids, r.classification, spaces)
    }


async def names_in_data_space(
    principal: Principal, data_space: uuid.UUID, wanted: Mapping[NameKind, Iterable[str]]
) -> dict[tuple[NameKind, str], Name]:
    """The names behind `wanted` (ids as text; codes for dimension_code), keyed by (kind, the
    text asked for). What the caller cannot read, or that is not of the Data Space, is absent."""
    asked = {kind: {str(v) for v in values if v} for kind, values in wanted.items()}
    asked = {kind: values for kind, values in asked.items() if values}
    if not asked:
        return {}
    out: dict[tuple[NameKind, str], Name] = {}
    async with transaction(ROLE, principal) as session:
        for kind, values in asked.items():
            found: dict[str, Name]
            if kind == "dimension_code":
                found = await _dimension_codes(session, data_space, values)
            elif not (ids := _ids(values)):
                continue
            elif kind == "metric":
                found = await _metrics(session, data_space, ids)
            elif kind == "document":
                found = await _documents(session, data_space, ids)
            elif kind == "knowledge_page":
                found = await _pages(session, principal, data_space, ids)
            else:
                model = {
                    "dimension": context.SemanticDimension,
                    "measure": context.SemanticMeasure,
                    "entity": context.SemanticEntity,
                    "data_product": context.DataProduct,
                }[kind]
                found = await _coded(session, model, data_space, ids)
            # Keyed by the text asked for: an id written in capitals or without dashes still finds
            # its row, and the caller looks it up as it wrote it.
            for value in values:
                key = value if kind == "dimension_code" else _canonical(value)
                if key is not None and key in found:
                    out[(kind, value)] = found[key]
    return out


def _canonical(value: str) -> str | None:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


async def data_product_awaiting(principal: Principal, proposal_id: uuid.UUID) -> uuid.UUID | None:
    """The creator of the data product this proposal would activate, or None when the proposal
    activates none (a version change, or a product no longer waiting for it)."""
    product = context.DataProduct
    async with transaction(ROLE, principal) as session:
        return await session.scalar(
            select(product.created_by).where(
                product.org_id == principal.org_id,
                product.proposal_id == proposal_id,
                product.status == "pending_review",
            )
        )


async def metric_cards(
    principal: Principal,
    data_space: uuid.UUID,
    *,
    query: str | None = None,
    code: str | None = None,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """The definitions in force of the space's metrics, for the MCP tools search_metrics and
    get_metric_definition (UC-12-02; AN-07, after Elton's "any MCP client asks the warehouse"):
    a client asks what a figure means before it asks for the figure.

    Each card is the version in force (the current one, never a draft) with what it is made of
    and part of (libs.metric_tree), so a client reading "Doanh thu Internet" also reads
    "= Số đơn Internet * Giá trị đơn bình quân Internet". A retired metric or a broken version is
    not a definition anyone answers from, so it is not one. `code` picks one metric by its code;
    `query` matches a code or a name, case and accents as written."""
    async with transaction(ROLE, principal) as session:
        rows = (
            await session.execute(
                select(context.Metric, context.MetricVersion)
                .join(
                    context.MetricVersion,
                    (context.MetricVersion.metric_id == context.Metric.id)
                    & (context.MetricVersion.version == context.Metric.current_version),
                )
                .where(
                    context.Metric.org_id == principal.org_id,
                    context.Metric.data_space_id == data_space,
                    context.Metric.status != "retired",
                    context.MetricVersion.status != "broken",
                )
                .order_by(context.Metric.code)
            )
        ).all()
        dimensions: dict[uuid.UUID, str] = {
            row.id: row.name
            for row in await session.execute(
                select(context.SemanticDimension.id, context.SemanticDimension.name).where(
                    context.SemanticDimension.data_space_id == data_space
                )
            )
        }
    names = {m.code: v.display_name for m, v in rows}
    found = metric_tree.identities(
        metric_tree.Definition(m.code, v.display_name, v.expression, v.filters, v.period_semantics)
        for m, v in rows
    )
    wanted = (query or "").strip().casefold()
    cards: list[dict[str, Any]] = []
    for metric, version in rows:
        if code is not None and metric.code != code:
            continue
        if (
            wanted
            and wanted not in metric.code.casefold()
            and wanted not in (version.display_name.casefold())
        ):
            continue
        cards.append(
            {
                "code": metric.code,
                "name": version.display_name,
                "description": version.description,
                "certified": version.status == "certified",
                "version": version.version,
                "expression": version.expression,
                "filters": version.filters or [],
                "unit": version.unit,
                "period_semantics": version.period_semantics,
                "time_grain": version.time_grain,
                "direction": version.direction,
                "legal_basis": version.legal_basis,
                "dimensions": sorted(
                    dimensions[d] for d in version.allowed_dimensions or [] if d in dimensions
                ),
                "made_of": [i.text(names) for i in metric_tree.of_metric(found, metric.code)],
                "part_of": [i.text(names) for i in metric_tree.used_in(found, metric.code)],
            }
        )
        if len(cards) >= limit:
            break
    return cards


async def metric_version_ids(
    principal: Principal, data_space: uuid.UUID, code: str
) -> tuple[str, list[uuid.UUID]] | None:
    """(display name in force, every version's id) of the space's metric with this code, or None;
    a filed figure names the version it was filed with, not the metric (period/public.py)."""
    async with transaction(ROLE, principal) as session:
        metric = await session.scalar(
            select(context.Metric).where(
                context.Metric.org_id == principal.org_id,
                context.Metric.data_space_id == data_space,
                context.Metric.code == code,
            )
        )
        if metric is None:
            return None
        versions = (
            await session.execute(
                select(
                    context.MetricVersion.id,
                    context.MetricVersion.version,
                    context.MetricVersion.display_name,
                ).where(context.MetricVersion.metric_id == metric.id)
            )
        ).all()
    name = next((v.display_name for v in versions if v.version == metric.current_version), code)
    return name, [v.id for v in versions]


# The tables a metric reads, each with the physical columns it reads there (None: an expression
# that cannot be parsed, so any column may be read).
Reads = dict[uuid.UUID, frozenset[str] | None]


def _columns(expression: str) -> frozenset[str] | None:
    from sqlglot import exp, parse_one
    from sqlglot.errors import ParseError

    try:
        return frozenset(c.name.lower() for c in parse_one(expression).find_all(exp.Column))
    except ParseError:
        return None


def _leaf_dimensions(tree: Any) -> set[str] | None:
    """The dimension codes a business condition's leaves filter on; None for a malformed tree."""
    if not isinstance(tree, Mapping):
        return None
    if tree.get("op") == "leaf":
        leaf = tree.get("leaf")
        code = leaf.get("dimension") if isinstance(leaf, Mapping) else None
        return {code} if isinstance(code, str) else None
    children = tree.get("children")
    if not isinstance(children, list) or not children:
        return None
    found: set[str] = set()
    for child in children:
        named = _leaf_dimensions(child)
        if named is None:
            return None
        found |= named
    return found


def _filtered_on(
    filters: Any, condition_codes: Any, time_code: str | None, trees: Mapping[str, Any]
) -> set[str] | None:
    """The dimension codes a version filters on by itself; None when one cannot be traced."""
    found = {time_code} if time_code else set()
    for item in filters or []:
        code = item.get("dimension") if isinstance(item, Mapping) else None
        if not isinstance(code, str):
            return None
        found.add(code)
    for code in condition_codes or []:
        leaves = _leaf_dimensions(trees.get(code))
        if leaves is None:
            return None
        found |= leaves
    return found


async def metric_reads(
    principal: Principal, data_space: uuid.UUID, metric_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, Reads | None]:
    """What the version in force of each metric reads: its measures, and the dimensions its
    default filters, named business conditions and time dimension filter on (on their own
    tables). None for a metric with no version in force or with a part that cannot be traced."""
    ids = set(metric_ids)
    m, v = context.Metric, context.MetricVersion
    dim, entity, measure = (
        context.SemanticDimension,
        context.SemanticEntity,
        context.SemanticMeasure,
    )
    bc, bcv = context.BusinessCondition, context.BusinessConditionVersion
    async with transaction(ROLE, principal) as session:
        versions = (
            await session.execute(
                select(
                    m.id, v.expression, v.filters, v.business_condition_codes, v.time_dimension_id
                )
                .join(v, (v.metric_id == m.id) & (v.version == m.current_version))
                .where(m.data_space_id == data_space, m.id.in_(ids))
            )
        ).all()
        measures = (
            await session.execute(
                select(measure.code, measure.expression, entity.primary_dataset_id)
                .join(entity, entity.id == measure.entity_id)
                .where(measure.data_space_id == data_space)
            )
        ).all()
        dimensions = (
            await session.execute(
                select(dim.id, dim.code, dim.expression, entity.primary_dataset_id)
                .join(entity, entity.id == dim.entity_id)
                .where(dim.data_space_id == data_space)
            )
        ).all()
        trees: dict[str, Any] = {}
        for code, tree in (
            await session.execute(
                select(bc.code, bcv.tree)
                .join(bcv, bcv.business_condition_id == bc.id)
                .where(bc.data_space_id == data_space, bc.status == "active")
                .where(bcv.status == "certified")
                .order_by(bcv.version.desc())
            )
        ).all():
            trees.setdefault(code, tree)
    by_measure = {code.lower(): (expression, ds) for code, expression, ds in measures}
    by_dimension = {code: (expression, ds) for _, code, expression, ds in dimensions}
    code_of = {dim_id: code for dim_id, code, _, _ in dimensions}
    out: dict[uuid.UUID, Reads | None] = dict.fromkeys(ids)
    for metric_id, expression, filters, condition_codes, time_dimension in versions:
        named = _columns(expression)
        filtered = _filtered_on(filters, condition_codes, code_of.get(time_dimension), trees)
        if time_dimension is not None and time_dimension not in code_of:
            filtered = None
        if named is None or filtered is None or not filtered <= by_dimension.keys():
            continue
        parts = [by_measure[name] for name in named & by_measure.keys()]
        parts += [by_dimension[code] for code in filtered]
        reads: Reads = {}
        for part, dataset in parts:
            physical = _columns(part)
            known = reads.get(dataset, frozenset())
            reads[dataset] = None if physical is None or known is None else known | physical
        out[metric_id] = reads
    return out

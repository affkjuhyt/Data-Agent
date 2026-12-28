"""Loading a Data Space's semantic layer for one question, as svc_qa (context_read, catalog_read).

Builds what the Understander matches against (resolver.Vocabulary) and what the compiler compiles
with (compiler.Layer), plus each metric's version in force: the current version when it is
certified, otherwise the newest certified one, otherwise the current one uncertified (the answer
then says "chưa có định nghĩa chuẩn", AC-01-01-07). Only active rows count: a synonym pending
review, a rejected relationship or a disabled dataset is not part of what a question can use.

An `Overlay` is the exception, for evaluation only (UC-07-03): the layer as it would be once a
proposal is accepted, a draft metric version used in place of the one in force, a pending synonym
or relationship counted as active. Questions never load one.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import cast, func, or_, select
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession
from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

from libs import clock
from libs.dataagent_db.models import catalog, context, governance
from services.worker_agent.semantic import compiler as c
from services.worker_agent.understand.resolver import (
    DimensionEntry,
    MetricEntry,
    ValueEntry,
    Vocabulary,
)
from services.worker_agent.understand.value_retrieval import dimension_column, profile_supplements


@dataclass(frozen=True)
class Overlay:
    metric_version_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)
    synonym_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)
    relationship_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)

    def as_payload(self) -> dict[str, list[str]]:
        """As a question's event carries it, so the agent reads the layer the proposal leaves."""
        return {
            name: sorted(str(i) for i in getattr(self, name))
            for name in ("metric_version_ids", "synonym_ids", "relationship_ids")
        }

    @classmethod
    def of(cls, raw: Any) -> Overlay | None:
        if not isinstance(raw, dict):
            return None
        return cls(
            *(
                frozenset(uuid.UUID(str(i)) for i in raw.get(name) or [])
                for name in ("metric_version_ids", "synonym_ids", "relationship_ids")
            )
        )


# The person the session reads as (libs/dataagent_db.scoped_session sets app.user_id).
_ASKER = cast(func.nullif(func.current_setting("app.user_id", True), ""), PG_UUID(as_uuid=True))


@dataclass
class SpaceLayer:
    vocabulary: Vocabulary
    layer: c.Layer
    versions: dict[uuid.UUID, c.MetricVersion]  # metric id → version in force
    version_rows: dict[uuid.UUID, context.MetricVersion]  # metric id → its row (receipt fields)
    datasets: dict[uuid.UUID, catalog.Dataset]
    blocked_metric_ids: frozenset[uuid.UUID]
    # What the space's tables and their columns are called (entities' names, display names): a
    # question naming one is the tables' to try, not out of the space (clarify_policy).
    table_names: tuple[str, ...] = ()
    column_names: tuple[str, ...] = ()
    # The columns masked for this asker, by dataset (lower case): a quantity reading one is
    # withheld from them (blocked_metric_ids for a metric, semantic/uncertified for a measure).
    restricted_columns: Mapping[uuid.UUID, frozenset[str]] = field(default_factory=dict)
    # A metric whose version in force a schema change broke, by code: what it is called and why
    # it cannot run (AC-04-03-05). The asker is told, never offered a guess in its place.
    broken_metrics: Mapping[str, tuple[str, str]] = field(default_factory=dict)
    # vocabulary.values were narrowed to what this asker's rows hold (semantic/visible_members).
    members_bounded: bool = False


async def load(
    session: AsyncSession, space_id: uuid.UUID, overlay: Overlay | None = None
) -> SpaceLayer:
    ctx = context
    overlay = overlay or Overlay()
    drafts = (
        {
            v.metric_id: v
            for v in (
                await session.scalars(
                    select(ctx.MetricVersion).where(
                        ctx.MetricVersion.id.in_(overlay.metric_version_ids)
                    )
                )
            ).all()
        }
        if overlay.metric_version_ids
        else {}
    )
    entities = (
        await session.scalars(
            select(ctx.SemanticEntity).where(
                ctx.SemanticEntity.data_space_id == space_id, ctx.SemanticEntity.status == "active"
            )
        )
    ).all()
    dataset_ids = {e.primary_dataset_id for e in entities}
    active_column_policies = (
        await session.scalars(
            select(governance.AccessPolicy).where(
                governance.AccessPolicy.data_space_id == space_id,
                governance.AccessPolicy.status == "active",
                governance.AccessPolicy.kind.in_(("column", "mask")),
                governance.AccessPolicy.dataset_id.in_(dataset_ids),
            )
        )
    ).all()
    # Withheld whole, as a column policy withholds a table: someone else's personal table (BR-111,
    # as query/scope.datasets_read). The asker is the session's; with none, every personal table.
    personal = select(catalog.Dataset.id).where(
        catalog.Dataset.id.in_(dataset_ids),
        catalog.Dataset.scope == "personal",
        or_(
            catalog.Dataset.created_by.is_(None),
            catalog.Dataset.created_by != _ASKER,
            _ASKER.is_(None),
        ),
    )
    personal_ids = set((await session.scalars(personal)).all())
    protected_dataset_ids = {
        policy.dataset_id for policy in active_column_policies if policy.kind == "column"
    } | personal_ids
    restricted_columns = {
        policy.dataset_id: {str(column).lower() for column in policy.columns or []}
        for policy in active_column_policies
        if policy.kind == "mask"
    }
    datasets = {
        d.id: d
        for d in (
            await session.scalars(
                select(catalog.Dataset).where(
                    catalog.Dataset.id.in_(dataset_ids - protected_dataset_ids),
                    catalog.Dataset.enabled.is_(True),
                    catalog.Dataset.deleted_at.is_(None),
                )
            )
        ).all()
    }
    tables = {
        e.id: c.Table(
            e.primary_dataset_id,
            datasets[e.primary_dataset_id].schema_name,
            datasets[e.primary_dataset_id].table_name,
            datasets[e.primary_dataset_id].history_kind,
            datasets[e.primary_dataset_id].knowledge_time_col,
        )
        for e in entities
        if e.primary_dataset_id in datasets
    }
    history = await _history(session, [t.dataset_id for t in tables.values()])
    measures = (
        await session.scalars(
            select(ctx.SemanticMeasure).where(
                ctx.SemanticMeasure.data_space_id == space_id,
                ctx.SemanticMeasure.entity_id.in_([e.id for e in entities]),
            )
        )
    ).all()
    dims = (
        await session.scalars(
            select(ctx.SemanticDimension).where(
                ctx.SemanticDimension.data_space_id == space_id,
                ctx.SemanticDimension.entity_id.in_([e.id for e in entities]),
            )
        )
    ).all()
    joins = (
        await session.scalars(
            select(ctx.Relationship).where(
                ctx.Relationship.data_space_id == space_id,
                or_(
                    ctx.Relationship.status == "active",
                    ctx.Relationship.id.in_(overlay.relationship_ids),
                ),
            )
        )
    ).all()
    metrics = (
        await session.scalars(
            select(ctx.Metric).where(
                ctx.Metric.data_space_id == space_id,
                or_(ctx.Metric.status == "active", ctx.Metric.id.in_(list(drafts))),
            )
        )
    ).all()
    version_rows: dict[uuid.UUID, context.MetricVersion] = {}
    broken_rows: dict[uuid.UUID, context.MetricVersion] = {}
    for m in metrics:
        rows = (
            await session.scalars(
                select(ctx.MetricVersion)
                .where(ctx.MetricVersion.metric_id == m.id)
                .order_by(ctx.MetricVersion.version.desc())
            )
        ).all()
        current = next((r for r in rows if r.version == m.current_version), None)
        certified = next((r for r in rows if r.status == "certified"), None)
        chosen = (
            current
            if current is not None and current.status == "certified"
            else certified or current
        )
        if m.id in drafts:
            chosen = drafts[m.id]
        if chosen is not None and chosen.status != "broken":
            version_rows[m.id] = chosen
        elif chosen is not None:
            broken_rows[m.id] = chosen
    entity_dataset = {e.id: e.primary_dataset_id for e in entities}
    measures_by_code = {m.code: m for m in measures}
    # Someone else's personal table is not even named: its entity, measures, dimensions and the
    # metrics read from it leave the layer, where a column policy's table leaves them named.
    hidden: set[uuid.UUID] = set()
    if personal_ids:

        def on_personal(expression: str) -> bool:
            try:
                columns = list(parse_one(expression).find_all(exp.Column))
            except ParseError:
                return False
            return any(
                entity_dataset[measures_by_code[col.name].entity_id] in personal_ids
                for col in columns
                if col.name in measures_by_code
            )

        hidden_metric_ids = {
            mid for mid, v in {**version_rows, **broken_rows}.items() if on_personal(v.expression)
        }
        version_rows = {k: v for k, v in version_rows.items() if k not in hidden_metric_ids}
        broken_rows = {k: v for k, v in broken_rows.items() if k not in hidden_metric_ids}
        entities = [e for e in entities if e.primary_dataset_id not in personal_ids]
        shown = {e.id for e in entities}
        measures = [m for m in measures if m.entity_id in shown]
        hidden = hidden_metric_ids | {d.id for d in dims if d.entity_id not in shown}
        dims = [d for d in dims if d.entity_id in shown]
    versions = {
        mid: c.MetricVersion(
            id=v.id,
            metric_code=next(m.code for m in metrics if m.id == mid),
            display_name=v.display_name,
            expression=v.expression,
            filters=tuple(v.filters or ()),
            unit=v.unit,
            decimals=v.decimals,
            period_semantics=v.period_semantics,
            allowed_dimension_ids=frozenset(v.allowed_dimensions or ()),
            certified=v.status == "certified",
            time_grain=v.time_grain,
            time_dimension_id=v.time_dimension_id,
            business_condition_codes=tuple(v.business_condition_codes or ()),
        )
        for mid, v in version_rows.items()
    }
    dim_by_id = {d.id: d for d in dims}

    def restricted(expression: str, *, unseen_too: bool = False) -> bool:
        """Whether a metric reads a dataset or a column a policy keeps from the asker; with
        `unseen_too`, also one of a dataset they do not see at all (a broken metric's reason
        names its table, so it is told only to whoever could read it)."""
        columns: list[exp.Column]
        try:
            columns = list(parse_one(expression).find_all(exp.Column))
        except ParseError:
            return unseen_too
        for column in columns:
            measure = measures_by_code.get(column.name)
            if measure is None:
                continue
            dataset_id = entity_dataset.get(measure.entity_id)
            if dataset_id in protected_dataset_ids or (unseen_too and dataset_id not in datasets):
                return True
            if dataset_id not in restricted_columns:
                continue
            try:
                measure_columns = parse_one(measure.expression).find_all(exp.Column)
            except ParseError:
                return True
            if any(
                physical.name.lower() in restricted_columns[dataset_id]
                for physical in measure_columns
            ):
                return True
        return False

    blocked_metric_ids: set[uuid.UUID] = {
        metric_id for metric_id, version in version_rows.items() if restricted(version.expression)
    }
    # A broken metric is named, with why, only to an asker who could have read it (the same
    # checks), never to one it would have been withheld from.
    code_of = {m.id: m.code for m in metrics}
    broken = {
        code_of[metric_id]: (
            version.display_name,
            version.broken_reason or "một cột nó đọc không còn ở nguồn",
        )
        for metric_id, version in broken_rows.items()
        if not restricted(version.expression, unseen_too=True)
    }
    # The catalog type of each column a dimension names directly: a time column stored as text
    # is compared as text (compiler._text_bounds). An expression is not a column, so it has none.
    column_types = {
        (col.dataset_id, col.name): col.normalized_type
        for col in (
            await session.scalars(
                select(catalog.ColumnMeta).where(
                    catalog.ColumnMeta.dataset_id.in_(datasets),
                    catalog.ColumnMeta.removed_in_version.is_(None),
                )
            )
        ).all()
    }

    def value_type(d: context.SemanticDimension) -> str | None:
        dataset_id = entity_dataset.get(d.entity_id)
        if dataset_id is None:
            return None
        return column_types.get((dataset_id, d.expression.strip('"')))

    def withheld(d: context.SemanticDimension) -> bool:
        """A dimension whose members the asker may not read: its table is withheld or not in
        use, or one of its columns is masked. Its values are never offered to a reader, the
        planner or the timeline."""
        dataset_id = entity_dataset.get(d.entity_id)
        if dataset_id is None or dataset_id not in datasets:
            return True
        masked = restricted_columns.get(dataset_id)
        if not masked:
            return False
        try:
            columns = parse_one(d.expression).find_all(exp.Column)
        except ParseError:
            return True
        return any(column.name.lower() in masked for column in columns)

    readable = {d.id for d in dims if not withheld(d)}
    values = (
        await session.scalars(
            select(ctx.ValueIndex).where(
                ctx.ValueIndex.data_space_id == space_id,
                ctx.ValueIndex.dimension_id.in_(readable),
            )
        )
    ).all()
    # RES-03: when value_index is empty (or missing a member), use the column profile the scan
    # already wrote — same source schema_scans uses to fill the index after a refresh.
    indexed_entries = [
        ValueEntry(dim_by_id[v.dimension_id].code, v.value_code, v.value_label)
        for v in values
        if v.dimension_id in dim_by_id
    ]
    profile_dims = [
        d
        for d in dims
        if d.id in readable
        and d.value_index_enabled
        and not d.is_time
        and entity_dataset.get(d.entity_id) is not None
        and dimension_column(d.expression) is not None
    ]
    if profile_dims:
        wanted_cols = {
            (entity_dataset[d.entity_id], dimension_column(d.expression) or "")
            for d in profile_dims
        }
        profile_rows = (
            await session.execute(
                select(
                    catalog.ColumnMeta.dataset_id,
                    catalog.ColumnMeta.name,
                    catalog.ColumnProfile.top_values,
                )
                .join(
                    catalog.ColumnProfile,
                    catalog.ColumnProfile.column_id == catalog.ColumnMeta.id,
                )
                .where(
                    catalog.ColumnMeta.dataset_id.in_({ds for ds, _ in wanted_cols}),
                    catalog.ColumnMeta.removed_in_version.is_(None),
                    catalog.ColumnMeta.pii_label.is_(None),
                )
            )
        ).all()
        top_by_col = {
            (dataset_id, name): top
            for dataset_id, name, top in profile_rows
            if (dataset_id, name) in wanted_cols and top
        }
        by_code = {
            d.code: top_by_col.get(
                (entity_dataset[d.entity_id], dimension_column(d.expression) or "")
            )
            for d in profile_dims
        }
        indexed_entries.extend(
            ValueEntry(dim, code, label)
            for dim, code, label in profile_supplements(
                [(v.dimension_code, v.value_code) for v in indexed_entries],
                [(dim, top) for dim, top in by_code.items() if top is not None],
            )
        )
    synonyms = (
        await session.scalars(
            select(ctx.Synonym).where(
                ctx.Synonym.data_space_id == space_id,
                or_(ctx.Synonym.status == "active", ctx.Synonym.id.in_(overlay.synonym_ids)),
            )
        )
    ).all()
    targets: dict[str, tuple[str, ...]] = {}
    for s in synonyms:
        if s.target_id in hidden:
            continue
        if s.target_kind == "metric":
            targets[s.phrase_norm] = ("metric", str(s.target_id))
        elif s.target_kind == "dimension":
            targets[s.phrase_norm] = ("dimension", str(s.target_id))
        elif s.target_kind == "value" and s.target_value and s.target_id in readable:
            targets[s.phrase_norm] = ("value", dim_by_id[s.target_id].code, s.target_value)
    calendar = await clock.space_calendar(session, space_id)
    vocabulary = Vocabulary(
        metrics=[
            MetricEntry(
                m.id,
                m.code,
                version_rows[m.id].display_name,
                version_rows[m.id].status == "certified",
            )
            for m in metrics
            if m.id in version_rows
        ],
        dimensions=[DimensionEntry(d.id, d.code, d.name, d.is_time) for d in dims],
        values=indexed_entries,
        synonyms=targets,
        calendar=calendar,
    )
    # Named business conditions in force (DF-28): the certified version of each active condition.
    # A condition whose only version is still pending is absent, so a metric referencing it breaks
    # at compile time (compiler._side) rather than reading a different scope.
    conditions = (
        await session.scalars(
            select(ctx.BusinessCondition).where(
                ctx.BusinessCondition.data_space_id == space_id,
                ctx.BusinessCondition.status == "active",
            )
        )
    ).all()
    business_conditions: dict[str, c.ConditionNode] = {}
    business_condition_version_ids: dict[str, uuid.UUID] = {}
    dim_by_code = {d.code: d for d in dims}
    for bc in conditions:
        in_force = (
            await session.scalars(
                select(ctx.BusinessConditionVersion)
                .where(
                    ctx.BusinessConditionVersion.business_condition_id == bc.id,
                    ctx.BusinessConditionVersion.status == "certified",
                )
                .order_by(ctx.BusinessConditionVersion.version.desc())
            )
        ).first()
        if in_force is None:
            continue
        try:
            node = c.condition_of(in_force.tree or {})
        except c.CompileError:
            continue  # a malformed stored tree is treated as absent: referencing metrics fail closed
        # Fail closed (DF-28 Đ4): a condition that filters on a dimension this asker may not read
        # (its table withheld or a column masked) or that no longer exists is left out, so a metric
        # referencing it breaks with "unknown business condition" rather than filtering on a hidden
        # column and leaking it through the result.
        leaf_codes = c.condition_dimensions(node)
        if any(
            code not in dim_by_code or dim_by_code[code].id not in readable for code in leaf_codes
        ):
            continue
        business_conditions[bc.code] = node
        business_condition_version_ids[bc.code] = in_force.id
    layer = c.Layer(
        measures={
            m.code: c.Measure(m.code, m.expression, m.entity_id, m.additivity) for m in measures
        },
        dimensions={
            d.code: c.Dimension(
                d.id, d.code, d.name, d.expression, d.entity_id, d.is_time, value_type(d)
            )
            for d in dims
        },
        entity_tables=tables,
        # A join always runs to the "one" side (compiler.join_path): many-to-one and one-to-one
        # as declared, one-to-many the other way round.
        joins=tuple(
            c.Join(j.from_dataset_id, tuple(j.from_columns), j.to_dataset_id, tuple(j.to_columns))
            if j.cardinality in ("many_to_one", "one_to_one")
            else c.Join(
                j.to_dataset_id, tuple(j.to_columns), j.from_dataset_id, tuple(j.from_columns)
            )
            for j in joins
        ),
        calendar=calendar,
        history=history,
        business_conditions=business_conditions,
        business_condition_version_ids=business_condition_version_ids,
    )
    table_names = tuple(
        dict.fromkeys(
            [e.name for e in entities]
            + [d.display_name for d in datasets.values() if d.display_name]
        )
    )
    column_names = tuple(
        dict.fromkeys(
            (
                await session.scalars(
                    select(catalog.ColumnMeta.display_name).where(
                        catalog.ColumnMeta.dataset_id.in_(list(datasets)),
                        catalog.ColumnMeta.removed_in_version.is_(None),
                        catalog.ColumnMeta.display_name.is_not(None),
                    )
                )
            ).all()
        )
    )
    return SpaceLayer(
        vocabulary,
        layer,
        versions,
        version_rows,
        datasets,
        frozenset(blocked_metric_ids),
        table_names,
        tuple(n for n in column_names if n),
        {k: frozenset(v) for k, v in restricted_columns.items()},
        broken,
    )


def renames_of(diff: object) -> dict[str, str]:
    """The columns a version renamed, {old: new}: an accepted mapping (ingest, `renamed`) or a
    scan's accepted rename guesses (schema_changes, `renames`)."""
    if not isinstance(diff, dict):
        return {}
    out = {str(k): str(v) for k, v in (diff.get("renamed") or {}).items()}
    for r in diff.get("renames") or []:
        if isinstance(r, dict) and r.get("from") and r.get("to"):
            out[str(r["from"])] = str(r["to"])
    return out


async def _history(
    session: AsyncSession, dataset_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[c.TableVersion, ...]]:
    """The earlier versions of each dataset kept in a table of their own (AC-04-03-06): when each
    was in force and what its columns were called then, read back through every rename since.
    The versions are never deleted, only closed with valid_to (BR-16)."""
    if not dataset_ids:
        return {}
    rows = (
        await session.scalars(
            select(catalog.DatasetVersion)
            .where(catalog.DatasetVersion.dataset_id.in_(dataset_ids))
            .order_by(catalog.DatasetVersion.dataset_id, catalog.DatasetVersion.version.desc())
        )
    ).all()
    out: dict[uuid.UUID, list[c.TableVersion]] = {}
    then: dict[uuid.UUID, dict[str, str]] = {}  # dataset → {name now: name then}, newest first
    for v in rows:
        names = then.setdefault(v.dataset_id, {})
        if v.valid_to is not None and v.physical_table:
            out.setdefault(v.dataset_id, []).append(
                c.TableVersion(v.valid_from, v.valid_to, v.physical_table, dict(names))
            )
        # Going back past this version: a column it renamed had its old name before it.
        for old, new in renames_of(v.diff).items():
            now = next((k for k, n in names.items() if n == new), new)
            names[now] = old
    return {k: tuple(v) for k, v in out.items()}

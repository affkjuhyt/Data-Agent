"""The review path of the semantic layer (UC-07-01, UC-07-02, UC-07-03, UC-07-09).

What a steward writes in the context module is a draft: a metric version, a synonym, a declared
relationship, an example question, a glossary term. The agent reads only what is active
(semantic/loader.py), so each draft reaches it through one inbox proposal that a second person
decides. A metric version is metric_changes.py's (its impact on what depends on the metric, and
the standard set run with it in place through evaluate_overlay here); the rest are this module's:

- synonym.created, relationship.created: the standard set is run with the item counted active, as
  a job on Temporal (eval_jobs/); the closed run opens a synonym / relationship proposal.
- example_query.created / updated (back to draft): its SQL is run read-only on the Data Space
  workspace; one that fails stays a draft, one that runs becomes pending_review with a proposal.
- glossary_term.created: a glossary proposal.
- entity.created / change_requested / retire_requested: an entity proposal once its table and key
  pass their check (one live entity per table, the key repeats no value); the change waiting is on
  the row (pending_change, named by the api's request_id, then by the proposal_id opened for it),
  cleared when the check of that request fails or that proposal is decided or expires.

proposal.decided (proposals.decided routes these kinds here): accepted, the item becomes active;
rejected, it goes back to draft or rejected.
"""

from __future__ import annotations

import datetime
import decimal
import hashlib
import json
import logging
import uuid
from collections.abc import Iterator
from typing import Any

from sqlalchemy import ColumnElement, delete, exists, select, update

from libs import clock
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog, context
from libs.dataagent_db.models import org as org_models
from libs.dataagent_db.outbox_relay import Event, Handler
from libs.sql_guard import dialect_of, expression_columns
from services.worker_agent.eval_jobs import launch
from services.worker_agent.eval_jobs.done import NO_SET, Done
from services.worker_agent.query.executor import QueryOutcome, run_query
from services.worker_agent.semantic.loader import Overlay
from services.worker_agent.sqlgen import verified
from services.worker_agent.understand.text import find_period

logger = logging.getLogger(__name__)

ROLE = "svc_context"
QUERYABLE = ("active", "testing")
SYNONYM = "synonym.created"
RELATIONSHIP = "relationship.created"
RELATIONSHIP_RETIRE = "relationship.retire_requested"
EXAMPLE_CREATED = "example_query.created"
EXAMPLE_UPDATED = "example_query.updated"
TERM = "glossary_term.created"
ENTITY_CREATED = "entity.created"
ENTITY_CHANGE = "entity.change_requested"
ENTITY_RETIRE = "entity.retire_requested"
BUSINESS_CONDITION_SUBMITTED = "business_condition.submitted"
KINDS = ("synonym", "relationship", "example", "glossary", "entity", "business_condition")
GRAIN = {"primary_dataset_id", "key_columns"}
THEN = "semantic_proposal"


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


async def _open(
    event: Event,
    *,
    space_id: uuid.UUID,
    kind: str,
    target_ref: uuid.UUID,
    title: str,
    diff: dict[str, Any],
    proposed_by: uuid.UUID,
    eval_run_id: uuid.UUID | None,
    authored_by: uuid.UUID | None = None,
) -> uuid.UUID:
    from services.worker_agent import proposals

    return await proposals._open(
        event,
        data_space_id=space_id,
        kind=kind,
        target_service="context",
        target_ref=target_ref,
        title=title,
        diff=diff,
        proposed_by=proposed_by,
        eval_run_id=eval_run_id,
        authored_by=authored_by,
    )


async def evaluate_overlay(
    event: Event,
    space_id: uuid.UUID,
    actor: uuid.UUID,
    overlay: Overlay,
    subject: str,
    trigger_ref: uuid.UUID,
    *,
    then: str,
    context: dict[str, Any],
    run_id: uuid.UUID | None = None,
) -> uuid.UUID | None:
    """The standard set's run with `overlay` in place, started as a job (eval_jobs/) whose closed
    run `then` takes up with `context`; None when the Data Space has no standard set."""
    from services.worker_agent import proposals

    run = await launch.start_run(
        org_id=event.org_id,
        space_id=space_id,
        user_id=actor,
        trigger="proposal",
        trigger_ref=trigger_ref,
        subject_version=subject,
        run_id=run_id,
    )
    if run is not None:
        await launch.launch(
            launch.job(
                run,
                event.org_id,
                actor=actor,
                asker=actor,
                then=then,
                payload={"overlay": overlay.as_payload()},
                context={
                    **context,
                    "data_space_id": space_id,
                    "proposal_id": proposals.proposal_id(event),
                },
            )
        )
    return run


async def _propose_with_evidence(
    event: Event,
    *,
    space_id: uuid.UUID,
    actor: uuid.UUID,
    overlay: Overlay,
    kind: str,
    target_ref: uuid.UUID,
    title: str,
    diff: dict[str, Any],
) -> None:
    """A synonym or relationship proposal, opened once the standard set has run with it in place
    (evaluated), or now, saying so, when there is no set to run."""
    proposal = {"kind": kind, "target_ref": target_ref, "title": title, "diff": diff}
    run = await evaluate_overlay(
        event,
        space_id,
        actor,
        overlay,
        f"{kind}:{target_ref}",
        target_ref,
        then=THEN,
        context=proposal,
    )
    if run is None:
        await _open(
            event,
            space_id=space_id,
            kind=kind,
            target_ref=target_ref,
            title=title,
            diff={**diff, "impact": NO_SET},
            proposed_by=actor,
            eval_run_id=None,
        )


async def evaluated(event: Event, run: Done) -> None:
    """The closed run of a synonym or relationship: its proposal opens with the run as impact,
    unless the item left review meanwhile."""
    kind, target_ref = run.context["kind"], run.ref("target_ref")
    async with scoped_session(ROLE, event.org_id) as session:
        status = await session.scalar(
            select(context.Synonym.status).where(context.Synonym.id == target_ref)
            if kind == "synonym"
            else select(context.Relationship.status).where(context.Relationship.id == target_ref)
        )
    if status != "pending_review":
        return
    await _open(
        run.proposing(event),
        space_id=run.ref("data_space_id"),
        kind=kind,
        target_ref=target_ref,
        title=run.context["title"],
        diff={**run.context["diff"], "impact": run.impact()},
        proposed_by=run.actor,
        eval_run_id=run.run_id,
    )


async def synonym_created(event: Event) -> None:
    p = event.payload
    synonym_id = uuid.UUID(str(p["synonym_id"]))
    async with scoped_session(ROLE, event.org_id) as session:
        row = await session.get(context.Synonym, synonym_id)
        if row is None or row.status != "pending_review":
            return
        actor, phrase, kind, target, value = (
            row.created_by,
            row.phrase,
            row.target_kind,
            row.target_id,
            row.target_value,
        )
    if actor is None:
        return
    await _propose_with_evidence(
        event,
        space_id=uuid.UUID(str(p["data_space_id"])),
        actor=actor,
        overlay=Overlay(synonym_ids=frozenset({synonym_id})),
        kind="synonym",
        target_ref=synonym_id,
        title=f"Từ đồng nghĩa “{phrase}”",
        diff={
            "phrase": phrase,
            "target_kind": kind,
            "target_id": str(target),
            "target_value": value,
        },
    )


async def _relationship_title(session: Any, row: context.Relationship) -> str:
    """The tables and columns a relationship joins, as the reviewer reads them in the inbox: a scan
    proposes tens at once (45 on AdventureWorksDW), and one title for all of them left nobody able
    to tell the one to accept from the one to reject."""
    names = dict(
        (
            await session.execute(
                select(catalog.Dataset.id, catalog.Dataset.table_name).where(
                    catalog.Dataset.id.in_([row.from_dataset_id, row.to_dataset_id])
                )
            )
        ).all()
    )
    left = f"{names.get(row.from_dataset_id, '?')}({', '.join(row.from_columns)})"
    right = f"{names.get(row.to_dataset_id, '?')}({', '.join(row.to_columns)})"
    return f"Quan hệ {left} → {right}"


async def relationship_created(event: Event) -> None:
    rel_id = uuid.UUID(str(event.aggregate_id))
    async with scoped_session(ROLE, event.org_id) as session:
        row = await session.get(context.Relationship, rel_id)
        if row is None or row.status != "pending_review":
            return
        actor = row.created_by or row.updated_by
        space_id = row.data_space_id
        if actor is None:
            # A relationship a scheduled scan inferred has nobody behind it. It is put to the Data
            # Space's steward rather than dropped: dropped, it stayed pending_review for good and
            # the compiler never joined on it.
            space = await session.get(org_models.DataSpace, space_id)
            actor = space.steward_id if space is not None else None
        diff = {
            "from_dataset_id": str(row.from_dataset_id),
            "from_columns": list(row.from_columns),
            "to_dataset_id": str(row.to_dataset_id),
            "to_columns": list(row.to_columns),
            "cardinality": row.cardinality,
        }
        title = await _relationship_title(session, row)
        sides = [
            (row.to_dataset_id, list(row.to_columns))
            if row.cardinality in ("many_to_one", "one_to_one")
            else None,
            (row.from_dataset_id, list(row.from_columns))
            if row.cardinality in ("one_to_many", "one_to_one")
            else None,
        ]
    if actor is None:
        return
    # AC-07-02-02: a declared join that would multiply rows fails its check and is not proposed.
    check = await _unique_keys(event, space_id, actor, [s for s in sides if s is not None])
    await _record_check(event, context.Relationship, rel_id, check)
    if not check["passed"]:
        logger.info("worker-agent | relationship %s fails its check: %s", rel_id, check["reason"])
        return
    await _propose_with_evidence(
        event,
        space_id=space_id,
        actor=actor,
        overlay=Overlay(relationship_ids=frozenset({rel_id})),
        kind="relationship",
        target_ref=rel_id,
        title=title,
        diff=diff,
    )


async def relationship_retire_requested(event: Event) -> None:
    """A steward asks for an active relationship to go (POST /v1/relationships/{id}:retire): a
    relationship proposal whose diff says retire, decided by someone else like any other. The
    standard set is not run with the join removed (the overlay only adds items); the reviewer
    reads the reason."""
    p = event.payload
    rel_id = uuid.UUID(str(p["relationship_id"]))
    actor = uuid.UUID(str(p["requested_by"]))
    async with scoped_session(ROLE, event.org_id, actor) as session:
        row = await session.get(context.Relationship, rel_id)
        if row is None or row.status != "active":
            return
        space_id = row.data_space_id
        diff = {
            "action": "retire",
            "reason": p.get("reason"),
            "from_dataset_id": str(row.from_dataset_id),
            "from_columns": list(row.from_columns),
            "to_dataset_id": str(row.to_dataset_id),
            "to_columns": list(row.to_columns),
            "cardinality": row.cardinality,
        }
        joined = (await _relationship_title(session, row)).removeprefix("Quan hệ ")
        title = f"Gỡ quan hệ {joined}"
    await _open(
        event,
        space_id=space_id,
        kind="relationship",
        target_ref=rel_id,
        title=title,
        diff=diff,
        proposed_by=actor,
        eval_run_id=None,
    )


async def example_changed(event: Event) -> None:
    """The checker of an example's SQL (UC-07-02 step 3): a draft whose SQL runs read-only on the
    workspace becomes pending_review with a proposal; one that fails stays a draft."""
    from services.worker_agent.questions import _internal_workspace_source, secrets

    example_id = uuid.UUID(str(event.aggregate_id))
    async with scoped_session(ROLE, event.org_id) as session:
        row = await session.get(context.ExampleQuery, example_id)
        if row is None or row.status != "draft":
            return
        actor = row.created_by or row.updated_by
        space_id, question, stored_sql = row.data_space_id, row.question, row.sql
        metric_ids = list(row.metric_ids or [])
        # Run as it will answer (sqlgen/verified.py): its period placeholders bound to its own
        # question's period, on the source its tables are datasets of.
        today = clock.today(await clock.space_zone(session, space_id))
        cal = await clock.space_calendar(session, space_id)
        sql = verified.bind(stored_sql, find_period(question, today, cal), today)
        if actor is None:
            return
        origin = await verified.origin_of(session, space_id, sql, actor)
        if not origin.ok:
            logger.info("worker-agent | example %s reads no one source of its space", example_id)
            return
        source = (
            await session.get(catalog.Source, origin.source_id)
            if origin.source_id is not None
            else None
        )
        # Run only where an answer would (the agent's tools): a source queried in place, live.
        if origin.source_id is not None and (
            source is None or source.mode != "federated" or source.status not in QUERYABLE
        ):
            logger.info("worker-agent | example %s source is not queryable", example_id)
            return
        if source is not None:
            session.expunge(source)
    outcome = await run_query(
        org_id=event.org_id,
        data_space_id=space_id,
        principal_id=actor,
        caller_kind="eval",
        caller_id=example_id,
        source=source or _internal_workspace_source(space_id, event.org_id),
        sql=sql,
        secrets=secrets(),
        limit=100,
    )
    if not outcome.ok:
        logger.info("worker-agent | example %s SQL failed: %s", example_id, outcome.error)
        await _record_check(
            event,
            context.ExampleQuery,
            example_id,
            _failed("SQL của ví dụ không chạy được trên dữ liệu của Data Space."),
        )
        return
    # AC-07-02-02: an example about one metric whose figure differs from the metric's own fails
    # its check, and stays a draft.
    check = await _agrees_with_metric(
        event, space_id, actor, metric_ids, question, today, cal, outcome.rows
    )
    await _record_check(event, context.ExampleQuery, example_id, check)
    if not check["passed"]:
        logger.info("worker-agent | example %s fails its check: %s", example_id, check["reason"])
        return
    async with scoped_session(ROLE, event.org_id, actor) as session:
        await session.execute(
            update(context.ExampleQuery)
            .where(context.ExampleQuery.id == example_id, context.ExampleQuery.status == "draft")
            .values(status="pending_review", last_verified_at=_now())
        )
    await _open(
        event,
        space_id=space_id,
        kind="example",
        target_ref=example_id,
        title=f"Câu hỏi mẫu “{question[:80]}”",
        diff={
            "question": question,
            "sql": stored_sql,
            "rows": len(outcome.rows),
            "query_run_id": str(outcome.query_run_id),
        },
        proposed_by=actor,
        eval_run_id=None,
    )


def _failed(reason: str) -> dict[str, Any]:
    return {"passed": False, "reason": reason, "checked_at": _now().isoformat()}


def _passed() -> dict[str, Any]:
    return {"passed": True, "reason": None, "checked_at": _now().isoformat()}


async def _record_check(
    event: Event, model: Any, item_id: uuid.UUID, check: dict[str, Any]
) -> None:
    async with scoped_session(ROLE, event.org_id) as session:
        await session.execute(update(model).where(model.id == item_id).values(check_result=check))


async def _readable(
    event: Event, actor: uuid.UUID, dataset_id: uuid.UUID
) -> tuple[catalog.Dataset, catalog.Source] | None:
    """The dataset and the source it is read from, as `actor` sees them."""
    from services.worker_agent.quality import _source

    async with scoped_session("svc_catalog", event.org_id, actor) as session:
        dataset = await session.get(catalog.Dataset, dataset_id)
        source = await _source(session, dataset, event.org_id) if dataset else None
        if source is not None:
            session.expunge(source)
    return (dataset, source) if dataset is not None and source is not None else None


async def _read_one(
    event: Event,
    space_id: uuid.UUID,
    actor: uuid.UUID,
    dataset_id: uuid.UUID,
    source: catalog.Source,
    sql: str,
) -> QueryOutcome:
    """A read-only check query, run as `actor`: their column policies and masks apply."""
    from services.worker_agent.questions import secrets

    return await run_query(
        org_id=event.org_id,
        data_space_id=space_id,
        principal_id=actor,
        caller_kind="eval",
        caller_id=dataset_id,
        source=source,
        sql=sql,
        secrets=secrets(),
        limit=1,
    )


async def _unique_keys(
    event: Event,
    space_id: uuid.UUID,
    actor: uuid.UUID,
    sides: list[tuple[uuid.UUID, list[str]]],
) -> dict[str, Any]:
    """Each side the cardinality says is a key holds every value once; a duplicated key value
    would multiply the rows a join reads (fan-out). A side that cannot be read fails."""
    from sqlglot import exp

    for dataset_id, columns in sides:
        readable = await _readable(event, actor, dataset_id)
        if readable is None or not columns:
            return _failed("Không đọc được bảng để kiểm khoá.")
        dataset, source = readable
        keys = [exp.column(c, quoted=True) for c in columns]
        grouped = (
            exp.select(*keys)
            .from_(exp.table_(dataset.table_name, db=dataset.schema_name, quoted=True))
            .group_by(*keys)
            .having(exp.GT(this=exp.Count(this=exp.Star()), expression=exp.Literal.number(1)))
        )
        sql = (
            exp.select(exp.Count(this=exp.Star()))
            .from_(grouped.subquery("d"))
            .sql(dialect=dialect_of(source.kind))
        )
        outcome = await _read_one(event, space_id, actor, dataset_id, source, sql)
        if not outcome.ok or not outcome.rows:
            return _failed(f"Không kiểm được khoá {dataset.table_name}({', '.join(columns)}).")
        duplicated = int(outcome.rows[0][0] or 0)
        if duplicated:
            return _failed(
                f"Khoá {dataset.display_name or dataset.table_name}({', '.join(columns)}) có"
                f" {duplicated} giá trị lặp: nối theo khoá này sẽ nhân dòng."
            )
    return _passed()


async def _expressions_run(
    event: Event, row: context.SemanticEntity, actor: uuid.UUID, expressions: list[tuple[str, str]]
) -> dict[str, Any]:
    """Each part's expression (code, SQL) runs on the entity's table: `SELECT <expr> … LIMIT 1`."""
    import sqlglot
    from sqlglot import exp

    if not expressions:
        return _passed()
    readable = await _readable(event, actor, row.primary_dataset_id)
    if readable is None:
        return _failed("Không đọc được bảng để kiểm biểu thức.")
    dataset, source = readable
    dialect = dialect_of(source.kind)
    table = exp.table_(dataset.table_name, db=dataset.schema_name, quoted=True)
    for code, expression in expressions:
        try:
            sql = exp.select(expression, dialect=dialect).from_(table).limit(1).sql(dialect=dialect)
        except sqlglot.errors.ParseError as exc:
            error: str | None = str(exc)
        else:
            outcome = await _read_one(event, row.data_space_id, actor, dataset.id, source, sql)
            error = None if outcome.ok else outcome.error or outcome.status
        if error is not None:
            return _failed(
                f"Biểu thức của {code} không chạy được trên {dataset.table_name}: {error}"
            )
    return _passed()


def _single_number(rows: list[list[Any]]) -> decimal.Decimal | None:
    """The figure of a one-row result: its last value that reads as a number."""
    if len(rows) != 1:
        return None
    for value in reversed(rows[0]):
        if value is None or isinstance(value, bool):
            continue
        try:
            return decimal.Decimal(str(value))
        except decimal.InvalidOperation:
            continue
    return None


async def _agrees_with_metric(
    event: Event,
    space_id: uuid.UUID,
    actor: uuid.UUID,
    metric_ids: list[uuid.UUID],
    question: str,
    today: datetime.date,
    cal: Any,
    rows: list[list[Any]],
) -> dict[str, Any]:
    """An example about one metric that answers with one figure must give the metric's own
    figure for its period. Any other shape is not compared (its SQL ran: that is its check)."""
    from services.worker_agent import questions
    from services.worker_agent.semantic import compiler as c
    from services.worker_agent.semantic.loader import load

    figure = _single_number(rows)
    if len(metric_ids) != 1 or figure is None:
        return _passed()
    period = find_period(question, today, cal)
    async with scoped_session("svc_qa", event.org_id, actor) as session:
        space = await load(session, space_id)
        version = space.versions.get(metric_ids[0])
        if version is None:
            return _passed()
        try:
            compiled = c.compile_metric(
                c.Request(version, period=c.Period(period.start, period.end) if period else None),
                space.layer,
                dialect="postgres",
            )
        except c.CompileError:
            return _passed()
        dataset = space.datasets.get(compiled.dataset_ids[0]) if compiled.dataset_ids else None
        if dataset is None:
            return _passed()
        from libs.dataagent_db import space_schema

        source = (
            questions._internal_workspace_source(space_id, event.org_id)
            if space_schema.platform_dataset(dataset)
            else await session.get(catalog.Source, dataset.source_id)
        )
        if source is None:
            return _passed()
        compiled = c.compile_metric(
            c.Request(version, period=c.Period(period.start, period.end) if period else None),
            space.layer,
            dialect=questions.dialect_for_source(source.kind),
        )
    outcome = await run_query(
        org_id=event.org_id,
        data_space_id=space_id,
        principal_id=actor,
        caller_kind="eval",
        caller_id=version.id,
        source=source,
        sql=compiled.sql,
        secrets=questions.secrets(),
        limit=2,
    )
    expected = _single_number(list(outcome.rows)) if outcome.ok else None
    if expected is None:
        return _passed()
    tolerance = max(abs(expected) * decimal.Decimal("0.0001"), decimal.Decimal("0.000001"))
    if abs(figure - expected) > tolerance:
        return _failed(
            f"Số của ví dụ ({figure}) lệch chỉ số {version.display_name} ({expected})"
            + (f" kỳ {period.start:%d/%m/%Y} đến {period.end:%d/%m/%Y}" if period else "")
            + "."
        )
    return _passed()


async def term_created(event: Event) -> None:
    term_id = uuid.UUID(str(event.aggregate_id))
    async with scoped_session(ROLE, event.org_id) as session:
        row = await session.get(context.GlossaryTerm, term_id)
        if row is None or row.status != "pending_review":
            return
        actor = row.created_by or row.updated_by
        space_id, term, definition = row.data_space_id, row.term, row.definition
    if actor is None:
        return
    await _open(
        event,
        space_id=space_id,
        kind="glossary",
        target_ref=term_id,
        title=f"Thuật ngữ “{term}”",
        diff={"term": term, "definition": definition},
        proposed_by=actor,
        eval_run_id=None,
    )


def _table_holder(row: context.SemanticEntity, dataset_id: uuid.UUID) -> Any:
    """The code of another live entity on the table: one entity per table."""
    e = context.SemanticEntity
    return (
        select(e.code)
        .where(
            e.data_space_id == row.data_space_id,
            e.primary_dataset_id == dataset_id,
            e.status != "retired",
            e.id != row.id,
        )
        .limit(1)
    )


async def _in_use(session: Any, row: context.SemanticEntity) -> bool:
    """A dimension, a measure or a non-retired metric on its table uses the entity (the api's
    `in_use`: a metric broken down by one of its dimensions implies a dimension)."""
    metric = context.Metric
    return bool(
        await session.scalar(
            select(
                exists().where(context.SemanticDimension.entity_id == row.id)
                | exists().where(context.SemanticMeasure.entity_id == row.id)
                | exists().where(
                    metric.data_space_id == row.data_space_id,
                    metric.canonical_dataset_id == row.primary_dataset_id,
                    metric.status != "retired",
                )
            )
        )
    )


async def _grain_check(
    event: Event,
    row: context.SemanticEntity,
    actor: uuid.UUID,
    dataset_id: uuid.UUID,
    keys: list[str],
) -> dict[str, Any]:
    """The table is of the Data Space and no other live entity's, and the key repeats no value."""
    async with scoped_session(ROLE, event.org_id) as session:
        in_space = await session.scalar(
            select(catalog.Dataset.id).where(
                catalog.Dataset.id == dataset_id,
                catalog.Dataset.data_space_id == row.data_space_id,
            )
        )
        holder = await session.scalar(_table_holder(row, dataset_id))
    if in_space is None:
        return _failed("Bảng không thuộc Data Space này.")
    if holder is not None:
        return _failed(f"Bảng đã là của thực thể {holder}.")
    return await _unique_keys(event, row.data_space_id, actor, [(dataset_id, keys)])


async def _entity_checked(event: Event, row: context.SemanticEntity, check: dict[str, Any]) -> bool:
    """The check is kept on the row; a failed one ends the change waiting, with no proposal."""
    passed = bool(check["passed"])
    async with scoped_session(ROLE, event.org_id) as session:
        await session.execute(
            update(context.SemanticEntity)
            .where(marked(row.id, "request_id", event.payload.get("request_id")))
            .values(check_result=check, **({} if passed else {"pending_change": None}))
        )
    if not passed:
        logger.info("worker-agent | entity %s fails its check: %s", row.id, check["reason"])
    return passed


PARTS: dict[str, Any] = {
    "dimensions": context.SemanticDimension,
    "measures": context.SemanticMeasure,
}
# What a part keeps (the api's DimensionValues / MeasureValues) and, read by a certified or
# pending_review metric version, what of it may still change.
PART_FIELDS = {
    "dimensions": ("name", "expression", "is_time"),
    "measures": ("name", "expression", "aggregation", "additivity", "unit"),
}
UNLOCKED = {"dimensions": {"name"}, "measures": {"name", "unit"}}
LOCKING_VERSIONS = ("certified", "pending_review")


async def _parts_of(session: Any, entity_id: uuid.UUID) -> dict[str, list[dict[str, Any]]]:
    parts = {}
    for kind, model in PARTS.items():
        columns = [model.code, *(getattr(model, f) for f in PART_FIELDS[kind])]
        found = await session.execute(
            select(*columns).where(model.entity_id == entity_id).order_by(model.code)
        )
        parts[kind] = [dict(part) for part in found.mappings()]
    return parts


def _digest(parts: dict[str, list[dict[str, Any]]]) -> str:
    """What a draft's create proposal showed: its accept must make live just that."""
    canonical = json.dumps(parts, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _leaf_dimensions(node: Any) -> Iterator[str]:
    if isinstance(node, dict):
        if isinstance(leaf := node.get("leaf"), dict) and leaf.get("dimension"):
            yield str(leaf["dimension"])
        for child in node.get("children") or ():
            yield from _leaf_dimensions(child)


async def _parts_in_use(session: Any, row: context.SemanticEntity) -> tuple[set[str], set[str]]:
    """The api's parts_in_use (context/common.py) again at apply, as a metric may have come to use
    a part while its change waited: the codes locked (a certified or pending_review version reads
    them) and held (anything would be left naming them: no removal)."""
    dimension, measure = context.SemanticDimension, context.SemanticMeasure
    dimensions: dict[uuid.UUID, str] = dict(
        (
            await session.execute(
                select(dimension.id, dimension.code).where(dimension.entity_id == row.id)
            )
        )
        .tuples()
        .all()
    )
    measures: dict[uuid.UUID, str] = dict(
        (await session.execute(select(measure.id, measure.code).where(measure.entity_id == row.id)))
        .tuples()
        .all()
    )
    measure_codes = {code.lower(): code for code in measures.values()}
    dimension_codes = set(dimensions.values())
    locked: set[str] = set()
    held: set[str] = set()
    metric, version = context.Metric, context.MetricVersion
    versions = await session.execute(
        select(
            version.status,
            version.expression,
            version.filters,
            version.allowed_dimensions,
            version.time_dimension_id,
        )
        .join(metric, metric.id == version.metric_id)
        .where(
            metric.data_space_id == row.data_space_id,
            metric.status != "retired",
            version.status != "superseded",
        )
    )
    for status, expression, filters, allowed, time_dimension in versions:
        try:
            read = {
                measure_codes[c.lower()]
                for c in expression_columns(expression)
                if c.lower() in measure_codes
            }
        except ValueError:
            read = set()
        named = {
            str(f.get("dimension")) for f in filters or [] if isinstance(f, dict)
        } & dimension_codes
        named |= {dimensions[d] for d in [*(allowed or []), time_dimension] if d in dimensions}
        held |= read | named
        if status in LOCKING_VERSIONS:
            locked |= read | named
    parts = {**dimensions, **measures}
    synonym = context.Synonym
    held.update(
        parts[target]
        for target in await session.scalars(
            select(synonym.target_id).where(
                synonym.data_space_id == row.data_space_id,
                synonym.target_kind.in_(("dimension", "value", "measure")),
                synonym.target_id.in_(parts),
                synonym.status.in_(("active", "pending_review")),
            )
        )
    )
    condition, condition_version = context.BusinessCondition, context.BusinessConditionVersion
    trees = await session.scalars(
        select(condition_version.tree)
        .join(condition, condition.id == condition_version.business_condition_id)
        .where(
            condition.data_space_id == row.data_space_id,
            condition.status != "retired",
            condition_version.status != "superseded",
        )
    )
    for tree in trees:
        held |= set(_leaf_dimensions(tree)) & dimension_codes
    held.update(
        dimensions[parent]
        for parent in await session.scalars(
            select(dimension.parent_dimension_id).where(
                dimension.parent_dimension_id.in_(dimensions)
            )
        )
    )
    return locked, held


async def _apply_parts(
    session: Any,
    row: context.SemanticEntity,
    requested: dict[str, Any],
    author: Any,
    reviewer: uuid.UUID,
) -> bool:
    """Every op or none: each is checked against the rows first (an update's `before` still holds,
    an added code is still free, a locked part changes only what it may, a held one stays)."""
    locked, held = await _parts_in_use(session, row)
    ops = [(kind, op) for kind in PARTS for op in requested.get(kind) or []]
    for kind, op in ops:
        model, code = PARTS[kind], op["code"]
        if op["op"] == "add":
            taken = await session.scalar(
                select(
                    exists().where(
                        context.SemanticDimension.data_space_id == row.data_space_id,
                        context.SemanticDimension.code == code,
                    )
                    | exists().where(
                        context.SemanticMeasure.data_space_id == row.data_space_id,
                        context.SemanticMeasure.code == code,
                    )
                )
            )
            if taken:
                return False
            continue
        part = await session.scalar(
            select(model).where(model.entity_id == row.id, model.code == code).with_for_update()
        )
        if part is None or (op["op"] == "remove" and code in held):
            return False
        if op["op"] == "update":
            changed = _values(op).keys()
            if any(getattr(part, f) != v for f, v in op["before"].items()):
                return False
            if code in locked and not changed <= UNLOCKED[kind]:
                return False
    now = _now()
    for kind, op in ops:
        model, code = PARTS[kind], op["code"]
        where = (model.entity_id == row.id, model.code == code)
        if op["op"] == "add":
            session.add(
                model(
                    id=uuid7(),
                    org_id=row.org_id,
                    data_space_id=row.data_space_id,
                    entity_id=row.id,
                    code=code,
                    created_by=uuid.UUID(str(author)) if author else reviewer,
                    updated_by=reviewer,
                    **_values(op),
                )
            )
        elif op["op"] == "update":
            await session.execute(
                update(model)
                .where(*where)
                .values(**_values(op), updated_by=reviewer, updated_at=now)
            )
        else:
            await session.execute(delete(model).where(*where))
    return True


def _values(op: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in op.items() if k not in ("op", "code", "before")}


def marked(entity_id: uuid.UUID, key: str, value: Any) -> ColumnElement[bool]:
    """The entity, while the change waiting on it is still the one `key` names."""
    e = context.SemanticEntity
    field: ColumnElement[str] = e.pending_change[key].astext
    return (e.id == entity_id) & (field == str(value) if value else field.is_(None))


async def _pending_entity(
    event: Event, status: str, action: str
) -> tuple[context.SemanticEntity, uuid.UUID] | None:
    """The entity of the event and who asked, if it still waits for this request (a replayed
    event of an older request finds a newer one and does nothing)."""
    async with scoped_session(ROLE, event.org_id) as session:
        row = await session.get(context.SemanticEntity, uuid.UUID(str(event.payload["entity_id"])))
        pending = (row.pending_change if row is not None else None) or {}
        if (
            row is None
            or row.status != status
            or pending.get("action") != action
            or pending.get("request_id") != event.payload.get("request_id")
        ):
            return None
        session.expunge(row)
    return row, uuid.UUID(str(pending["requested_by"]))


async def _open_entity(
    event: Event, row: context.SemanticEntity, actor: uuid.UUID, title: str, diff: dict[str, Any]
) -> None:
    """The proposal, then its id on the change it answers: only its decision or expiry ends it."""
    pid = await _open(
        event,
        space_id=row.data_space_id,
        kind="entity",
        target_ref=row.id,
        title=f"{title} {row.name}",
        diff={**diff, "code": row.code},
        proposed_by=actor,
        eval_run_id=None,
        # Whoever declared a draft does not accept it, even when someone else sent it last.
        authored_by=row.created_by if diff["action"] == "create" else None,
    )
    async with scoped_session(ROLE, event.org_id) as session:
        waiting = await session.scalar(
            select(context.SemanticEntity)
            .where(marked(row.id, "request_id", event.payload.get("request_id")))
            .with_for_update()
        )
        if waiting is not None:
            waiting.pending_change = {**(waiting.pending_change or {}), "proposal_id": str(pid)}


async def entity_created(event: Event) -> None:
    """A draft sent to review, with the dimensions and measures it has now: their expressions run
    as its key is checked, and the proposal shows them and their digest (they are written at once
    on a draft, so its accept checks that they are still what the reviewer read)."""
    pending = await _pending_entity(event, "draft", "create")
    if pending is None:
        return
    row, actor = pending
    async with scoped_session(ROLE, event.org_id) as session:
        parts = await _parts_of(session, row.id)
    check = await _grain_check(event, row, actor, row.primary_dataset_id, list(row.key_columns))
    if check["passed"]:
        expressions = [(p["code"], p["expression"]) for kind in PARTS for p in parts[kind]]
        check = await _expressions_run(event, row, actor, expressions)
    if await _entity_checked(event, row, check):
        await _open_entity(
            event,
            row,
            actor,
            "Thực thể mới",
            {
                "action": "create",
                "name": row.name,
                "description": row.description,
                "primary_dataset_id": str(row.primary_dataset_id),
                "key_columns": list(row.key_columns),
                **parts,
                "parts_digest": _digest(parts),
            },
        )


async def entity_change_requested(event: Event) -> None:
    """An edit of an active entity, or of its dimensions and measures (`action: parts`, each
    expression added or changed run on its table); a new table or key is checked again here, its
    key's uniqueness for the first time (the api cannot read the table)."""
    p = event.payload
    action = p.get("action", "update")
    pending = await _pending_entity(event, "active", action)
    if pending is None:
        return
    row, actor = pending
    if action == "parts":
        fields = p["fields"]
        expressions = [
            (op["code"], op["expression"])
            for kind in PARTS
            for op in fields[kind]
            if "expression" in op
        ]
        if await _entity_checked(
            event, row, await _expressions_run(event, row, actor, expressions)
        ):
            diff = {"action": "parts", **{kind: fields[kind] for kind in PARTS}}
            await _open_entity(event, row, actor, "Sửa chiều, measure của thực thể", diff)
        return
    after = p["after"]
    if GRAIN & after.keys() and not await _entity_checked(
        event,
        row,
        await _grain_check(
            event,
            row,
            actor,
            uuid.UUID(str(after.get("primary_dataset_id", row.primary_dataset_id))),
            list(after.get("key_columns", row.key_columns)),
        ),
    ):
        return
    diff = {
        "action": "update",
        "before": p["before"],
        "after": after,
        "base_updated_at": p["base_updated_at"],
    }
    await _open_entity(event, row, actor, "Sửa thực thể", diff)


async def entity_retire_requested(event: Event) -> None:
    pending = await _pending_entity(event, "active", "retire")
    if pending is not None:
        diff = {"action": "retire", "reason": event.payload.get("reason")}
        await _open_entity(event, *pending, "Ngừng dùng thực thể", diff)


async def _apply_entity(
    session: Any,
    row: context.SemanticEntity,
    proposal_id: uuid.UUID,
    requested: dict[str, Any],
    accepted: bool,
    reviewer: uuid.UUID,
) -> bool:
    """The decided change of a locked entity; False when the row moved on or the change no longer
    holds. Only the proposal of the change waiting ends it, whatever the outcome; a replayed
    decision of an older one changes nothing."""
    waiting = row.pending_change or {}
    if waiting.get("proposal_id") != str(proposal_id):
        return False
    row.pending_change = None
    action = requested.get("action")
    if row.status != ("draft" if action == "create" else "active"):
        return False
    if not accepted:
        return True
    if action == "create":
        if await session.scalar(_table_holder(row, row.primary_dataset_id)) is not None:
            return False
        if _digest(await _parts_of(session, row.id)) != requested.get("parts_digest"):
            return False
        row.status = "active"
    elif action == "retire":
        if await _in_use(session, row):
            return False
        row.status = "retired"
    elif action == "parts":
        return await _apply_parts(session, row, requested, waiting.get("requested_by"), reviewer)
    else:
        after = requested["after"]
        if row.updated_at != datetime.datetime.fromisoformat(requested["base_updated_at"]):
            return False
        if GRAIN & after.keys() and await _in_use(session, row):
            return False
        if "primary_dataset_id" in after:
            after = {**after, "primary_dataset_id": uuid.UUID(str(after["primary_dataset_id"]))}
            if await session.scalar(_table_holder(row, after["primary_dataset_id"])) is not None:
                return False
        for field, value in after.items():
            setattr(row, field, value)
    return True


def _requested(proposal: dict[str, Any]) -> dict[str, Any]:
    """The diff the module asked for (proposals keep it as evidence[0].requested)."""
    evidence = proposal.get("evidence")
    if isinstance(evidence, list) and evidence and isinstance(evidence[0], dict):
        requested = evidence[0].get("requested")
        if isinstance(requested, dict):
            return requested
    return {}


async def business_condition_submitted(event: Event) -> None:
    """A submitted business-condition version (DF-28): open a proposal for a second person to
    certify. Unlike a synonym or relationship, no standard set is run — a condition scopes nothing
    until a metric references it, so there is nothing to evaluate until then."""
    version_id = uuid.UUID(str(event.payload["version_id"]))
    submitted_by = uuid.UUID(str(event.payload["submitted_by"]))
    async with scoped_session(ROLE, event.org_id) as session:
        version = await session.get(context.BusinessConditionVersion, version_id)
        if version is None or version.status != "pending_review":
            return
        bc = await session.get(context.BusinessCondition, version.business_condition_id)
        if bc is None:
            return
        space_id, code, vno, tree = bc.data_space_id, bc.code, version.version, version.tree
        # Four-eyes (BR-100): the proposer is the definition's AUTHOR, so the inbox refuses an
        # author who approves their own condition — not merely whoever submitted it for review.
        author = version.created_by or submitted_by
    await _open(
        event,
        space_id=space_id,
        kind="business_condition",
        target_ref=version_id,
        title=f"Hạn định nghiệp vụ “{code}” v{vno}",
        diff={
            "business_condition_id": str(version.business_condition_id),
            "code": code,
            "version": vno,
            "tree": tree,
        },
        proposed_by=author,
        eval_run_id=None,
    )


async def _apply_business_condition(
    session: Any,
    version: context.BusinessConditionVersion,
    reviewer: uuid.UUID,
    now: datetime.datetime,
    accepted: bool,
) -> bool:
    if not accepted:
        version.status = "draft"
        return True
    superseded = (
        await session.scalars(
            select(context.BusinessConditionVersion)
            .where(
                context.BusinessConditionVersion.business_condition_id
                == version.business_condition_id,
                context.BusinessConditionVersion.status == "certified",
            )
            .with_for_update()
        )
    ).all()
    for old in superseded:
        old.status, old.valid_to = "superseded", now
    version.status = "certified"
    version.certified_by, version.certified_at, version.valid_from = reviewer, now, now
    bc = await session.get(
        context.BusinessCondition, version.business_condition_id, with_for_update=True
    )
    if bc is not None:
        bc.current_version = version.version
        bc.updated_by, bc.updated_at = reviewer, now
    return True


async def release(event: Event, proposal: dict[str, Any]) -> None:
    """An entity proposal whose apply raised still ends the change it carries: left set, the
    marker names a proposal that will never be decided again and the entity stays locked."""
    if proposal["kind"] != "entity" or not proposal.get("target_ref"):
        return
    async with scoped_session(ROLE, event.org_id) as session:
        await session.execute(
            update(context.SemanticEntity)
            .where(marked(uuid.UUID(str(proposal["target_ref"])), "proposal_id", proposal["id"]))
            .values(pending_change=None)
        )


async def apply(event: Event, proposal: dict[str, Any]) -> bool:
    """Apply a decided semantic proposal; False when its object is gone or has moved on."""
    accepted = event.payload.get("status") == "accepted"
    reviewer = uuid.UUID(str(event.payload["reviewer_id"]))
    ref = proposal["target_ref"]
    kind = proposal["kind"]
    now = _now()
    async with scoped_session(ROLE, event.org_id, reviewer) as session:
        if kind == "entity":
            entity = await session.get(context.SemanticEntity, ref, with_for_update=True)
            if entity is None:
                return False
            if not await _apply_entity(
                session, entity, proposal["id"], _requested(proposal), accepted, reviewer
            ):
                return False
            if accepted:
                entity.updated_by, entity.updated_at = reviewer, now
            return True
        if kind == "business_condition":
            version = await session.get(context.BusinessConditionVersion, ref, with_for_update=True)
            if version is None or version.status != "pending_review":
                return False
            return await _apply_business_condition(session, version, reviewer, now, accepted)
        model: Any
        model, waiting, yes, no = {
            "synonym": (context.Synonym, "pending_review", "active", "rejected"),
            "relationship": (context.Relationship, "pending_review", "active", "rejected"),
            "example": (context.ExampleQuery, "pending_review", "active", "rejected"),
            "glossary": (context.GlossaryTerm, "pending_review", "active", "retired"),
        }[kind]
        requested = _requested(proposal)
        if kind == "relationship" and requested.get("action") == "retire":
            # A retirement: accepted, the active join stops; rejected, it simply stays.
            waiting, yes, no = "active", "rejected", "active"
        row = await session.get(model, ref, with_for_update=True)
        if row is None or row.status != waiting:
            return False
        row.status = yes if accepted else no
        if hasattr(row, "updated_by"):
            row.updated_by = reviewer
        if hasattr(row, "updated_at"):
            row.updated_at = now
        return True


HANDLERS: dict[str, Handler] = {
    SYNONYM: synonym_created,
    RELATIONSHIP: relationship_created,
    RELATIONSHIP_RETIRE: relationship_retire_requested,
    EXAMPLE_CREATED: example_changed,
    EXAMPLE_UPDATED: example_changed,
    TERM: term_created,
    ENTITY_CREATED: entity_created,
    ENTITY_CHANGE: entity_change_requested,
    ENTITY_RETIRE: entity_retire_requested,
    BUSINESS_CONDITION_SUBMITTED: business_condition_submitted,
}

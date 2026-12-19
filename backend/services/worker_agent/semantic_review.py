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

proposal.decided (proposals.decided routes these kinds here): accepted, the item becomes active;
rejected, it goes back to draft or rejected.
"""

from __future__ import annotations

import datetime
import decimal
import logging
import uuid
from dataclasses import replace
from typing import Any

from sqlalchemy import select, update

from libs import clock
from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog, context
from libs.dataagent_db.models import org as org_models
from services.worker_agent.eval_jobs import launch
from services.worker_agent.eval_jobs.done import NO_SET, Done
from services.worker_agent.events import Event, Handler
from services.worker_agent.query.executor import run_query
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
KINDS = ("synonym", "relationship", "example", "glossary")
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
        replace(event, payload={"proposal_id": run.context["proposal_id"]}),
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


async def _unique_keys(
    event: Event,
    space_id: uuid.UUID,
    actor: uuid.UUID,
    sides: list[tuple[uuid.UUID, list[str]]],
) -> dict[str, Any]:
    """Each side the cardinality says is a key holds every value once; a duplicated key value
    would multiply the rows a join reads (fan-out). A side that cannot be read fails."""
    from sqlglot import exp

    from libs.sql_guard import dialect_of
    from services.worker_agent.quality import _source
    from services.worker_agent.questions import secrets

    for dataset_id, columns in sides:
        async with scoped_session("svc_catalog", event.org_id, actor) as session:
            dataset = await session.get(catalog.Dataset, dataset_id)
            source = await _source(session, dataset, event.org_id) if dataset else None
            if source is not None:
                session.expunge(source)
        if dataset is None or source is None or not columns:
            return _failed("Không đọc được bảng của quan hệ để kiểm khoá.")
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
        outcome = await run_query(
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
        if not outcome.ok or not outcome.rows:
            return _failed(f"Không kiểm được khoá {dataset.table_name}({', '.join(columns)}).")
        duplicated = int(outcome.rows[0][0] or 0)
        if duplicated:
            return _failed(
                f"Khoá {dataset.display_name or dataset.table_name}({', '.join(columns)}) có"
                f" {duplicated} giá trị lặp: nối theo quan hệ này sẽ nhân dòng."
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


def _requested(proposal: dict[str, Any]) -> dict[str, Any]:
    """The diff the module asked for (proposals keep it as evidence[0].requested)."""
    evidence = proposal.get("evidence")
    if isinstance(evidence, list) and evidence and isinstance(evidence[0], dict):
        requested = evidence[0].get("requested")
        if isinstance(requested, dict):
            return requested
    return {}


async def apply(event: Event, proposal: dict[str, Any]) -> bool:
    """Apply a decided semantic proposal; False when its object is gone or has moved on."""
    accepted = event.payload.get("status") == "accepted"
    reviewer = uuid.UUID(str(event.payload["reviewer_id"]))
    ref = proposal["target_ref"]
    kind = proposal["kind"]
    now = _now()
    async with scoped_session(ROLE, event.org_id, reviewer) as session:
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
}

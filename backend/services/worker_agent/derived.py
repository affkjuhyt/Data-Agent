"""Derived datasets saved from Explore and the SQL editor (UC-06-05).

The api registers the dataset, disabled, and emits on catalog.outbox:
- dataset.derive_requested: a table's rows under Explore's column filters, optionally without
  duplicate rows;
- dataset.sql_derived_requested: the rows of the editor's read-only SQL, on the one source of
  the Data Space that holds every table it reads (query_runs.sql_source).

Either way the rows are read through the query executor as the person who saved (the Data Space
boundary, the read-only guard and their column masks apply); read from a personal dataset or one
under an active access policy, it is `personal` (its maker's) until a data admin opens it, written
to a workspace table whose
physical name is the server's (pipelines.physical_name), and the dataset is pointed at it,
enabled, with lineage edges from what it was read from. A dataset is built once, when saved: a
redelivered event finds it enabled and leaves it. write_mode merge needs a key the request does
not carry and is refused; replace and append both start the new table. A dataset that cannot be
built stays disabled, its description saying why.

The SQL is not stored with the dataset, so a `refresh` after the build at save time (and append
or replace on it) waits for a definition column on catalog.dataset.
"""

from __future__ import annotations

import datetime
import json
import logging
import uuid
from typing import Any

from sqlalchemy import exists, or_, select, text
from sqlglot import exp

from libs import tabular
from libs.dataagent_db import scoped_session, uuid7, versioning
from libs.dataagent_db.models import catalog
from libs.dataagent_db.models import pipeline as pl
from libs.dataagent_db.outbox_relay import Event, Handler
from libs.dataagent_db.policies import PolicyInForce
from libs.sql_guard import SqlRejected, check_read_only, dialect_of, tables_of
from services.worker_agent import column_edges
from services.worker_agent.pipelines import _TYPES, MATERIALIZE_ROWS, physical_name
from services.worker_agent.query.executor import ROLE as QUERY_ROLE
from services.worker_agent.query.executor import run_query
from services.worker_agent.query.scope import datasets_read

logger = logging.getLogger(__name__)

DERIVE = "dataset.derive_requested"
SQL_DERIVED = "dataset.sql_derived_requested"


class _Refused(Exception):
    """The dataset cannot be built; the message is what its description says."""


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


async def _fail(org_id: uuid.UUID, dataset_id: uuid.UUID, actor: uuid.UUID, why: str) -> None:
    logger.info("worker-agent | derived dataset %s not built: %s", dataset_id, why)
    async with scoped_session("svc_catalog", org_id, actor) as session:
        row = await session.get(catalog.Dataset, dataset_id)
        if row is not None and not row.enabled:
            row.description = f"Chưa tạo được bảng: {why}"[:2000]
            row.updated_by, row.updated_at = actor, _now()


async def _inputs(
    session: Any, space: uuid.UUID, actor: uuid.UUID, source: catalog.Source, sql: str
) -> list[uuid.UUID]:
    """The datasets the SQL reads, resolved as the executor resolves them, so the policies it
    applied are the ones the result is judged by; a table that is no dataset is refused."""
    tables = tables_of(check_read_only(sql, dialect_of(source.kind)), dialect_of(source.kind))
    read = await datasets_read(
        session, data_space_id=space, principal_id=actor, source=source, tables=set(tables)
    )
    return [d.id for d in read]


async def _build(
    event: Event,
    *,
    source: catalog.Source,
    sql: str,
    inputs: list[uuid.UUID],
) -> None:
    from services.worker_agent.questions import secrets

    p = event.payload
    dataset_id = uuid.UUID(str(p["dataset_id"]))
    space = uuid.UUID(str(p["data_space_id"]))
    actor = uuid.UUID(str(p["requested_by"]))
    out = await run_query(
        org_id=event.org_id,
        data_space_id=space,
        principal_id=actor,
        caller_kind="ad_hoc",
        caller_id=dataset_id,
        source=source,
        sql=sql,
        secrets=secrets(),
        limit=MATERIALIZE_ROWS,
    )
    if not out.ok:
        raise _Refused(out.error or out.status)
    if out.truncated:
        raise _Refused(f"hơn {MATERIALIZE_ROWS} dòng, chưa lưu thành bảng được")
    if not out.columns:
        raise _Refused("câu truy vấn không trả cột nào")
    columns = [
        # A result column may be "Doanh thu" or "Order Date": the table takes physical names.
        {"name": name, "type": _TYPES.get(c["type"], "text")}
        for name, c in zip(
            tabular.physical_names([c["name"] for c in out.columns]), out.columns, strict=True
        )
    ]
    rows = [[None if v is None else str(v) for v in row] for row in out.rows]
    async with scoped_session(QUERY_ROLE, event.org_id, actor) as session:
        # A personal input is read under its maker's rights too: its rows must not reach the
        # Data Space through a table derived from it.
        guarded = await session.scalar(
            select(catalog.Dataset.id)
            .where(
                catalog.Dataset.id.in_(inputs),
                or_(
                    catalog.Dataset.scope == "personal",
                    exists().where(
                        PolicyInForce.dataset_id == catalog.Dataset.id,
                        PolicyInForce.status == "active",
                    ),
                ),
            )
            .limit(1)
        )
    async with scoped_session("svc_catalog", event.org_id, actor) as session:
        dataset = await session.get(catalog.Dataset, dataset_id)
        if dataset is None or dataset.data_space_id != space or dataset.origin != "derived":
            return
        if dataset.enabled:
            return  # built already
        name = str(dataset.display_name or dataset.table_name)
    # The workspace schema is shared by every organisation: the table is the dataset's own.
    table = physical_name(name.split(".")[-1], dataset_id)
    # DF-03: the table is its first version behind the view readers name, like every workspace
    # table, so a later write keeps it.
    start: versioning.Current | None = None
    version: int | None = None
    write_to, legacy = table, None
    async with scoped_session("svc_ingest", event.org_id, actor) as session:
        if versioning.ENABLED:
            # Not built yet: its row counts version 1, which no table holds.
            start = versioning.Current(version=None, physical=None, latest=0)
            version = await versioning.next_version(session, table, start)
            write_to = versioning.physical_name(table, version)
        await session.execute(
            text(
                "SELECT public.da_materialize_upload(:t, CAST(:c AS jsonb), CAST(:r AS jsonb), true)"
            ),
            {"t": write_to, "c": json.dumps(columns), "r": json.dumps(rows)},
        )
        if start is not None:
            legacy = await versioning.publish(session, table, write_to, start)
    async with scoped_session("svc_catalog", event.org_id, actor) as session:
        dataset = await session.get(catalog.Dataset, dataset_id)
        if dataset is None:
            return
        if version is not None and start is not None:
            await versioning.record(
                session,
                org_id=event.org_id,
                dataset_id=dataset_id,
                version=version,
                physical=write_to,
                columns=columns,
                start=start,
                legacy=legacy,
                actor=actor,
                kind="derive",
                run_id=None,
            )
        dataset.schema_name, dataset.table_name = "workspace", table
        dataset.row_estimate, dataset.enabled = len(rows), True
        if guarded is not None:
            # The policies and scope of what it was read from do not follow its rows: it stays
            # its maker's until a data admin gives it its own and opens it.
            dataset.scope = "personal"
            dataset.description = (
                f"{dataset.description or ''} Chỉ người tạo xem được: bảng gốc có chính sách"
                " truy cập hoặc là bảng riêng; quản trị dữ liệu gắn chính sách cho bảng này"
                " rồi mở cho Data Space."
            ).strip()[:2000]
        dataset.updated_by, dataset.updated_at = actor, _now()
    # DF-16: each column of the table linked to the source columns it was computed from.
    try:
        await column_edges.record(
            org_id=event.org_id,
            data_space_id=space,
            actor=actor,
            source=source,
            sql=sql,
            inputs=inputs,
            target_id=dataset_id,
            result_names=[str(c["name"]) for c in out.columns],
            columns=columns,
            via="derive",
            via_ref=dataset_id,
        )
    except Exception:
        logger.exception("column lineage of derived dataset %s not recorded", dataset_id)
    async with scoped_session("svc_pipeline", event.org_id, actor) as session:
        for from_id in inputs:
            known = await session.scalar(
                select(pl.LineageEdge.id).where(
                    pl.LineageEdge.from_id == from_id,
                    pl.LineageEdge.to_id == dataset_id,
                    pl.LineageEdge.valid_to.is_(None),
                )
            )
            if known is None:
                session.add(
                    pl.LineageEdge(
                        id=uuid7(),
                        org_id=event.org_id,
                        data_space_id=space,
                        from_kind="dataset",
                        from_id=from_id,
                        to_kind="dataset",
                        to_id=dataset_id,
                        via="derive",
                        via_ref=dataset_id,
                    )
                )
    logger.info(
        "worker-agent | derived dataset %s saved as workspace.%s (%d rows)",
        dataset_id,
        table,
        len(rows),
    )


async def derive_requested(event: Event) -> None:
    from services.worker_agent.query_runs import Unbuildable, dataset_sql

    p = event.payload
    dataset_id, actor = uuid.UUID(str(p["dataset_id"])), uuid.UUID(str(p["requested_by"]))
    space = uuid.UUID(str(p["data_space_id"]))
    try:
        async with scoped_session(QUERY_ROLE, event.org_id, actor) as session:
            source, sql = await dataset_sql(
                session,
                space,
                {"dataset_id": p["source_dataset_id"], "filters": p.get("filters") or []},
            )
        if p.get("drop_duplicates"):
            sql = (
                exp.select(exp.Star())
                .distinct()
                .from_(exp.paren(exp.maybe_parse(sql, dialect=dialect_of(source.kind))).as_("d"))
                .sql(dialect=dialect_of(source.kind))
            )
        await _build(
            event,
            source=source,
            sql=sql,
            inputs=[uuid.UUID(str(p["source_dataset_id"]))],
        )
    except (_Refused, Unbuildable, SqlRejected, KeyError) as exc:
        await _fail(event.org_id, dataset_id, actor, str(exc) or type(exc).__name__)


async def sql_derived_requested(event: Event) -> None:
    from services.worker_agent.query_runs import Unbuildable, sql_source

    p = event.payload
    dataset_id, actor = uuid.UUID(str(p["dataset_id"])), uuid.UUID(str(p["requested_by"]))
    space = uuid.UUID(str(p["data_space_id"]))
    sql = str(p["sql"]).strip().rstrip(";")
    try:
        if p.get("write_mode") == "merge":
            raise _Refused("ghi gộp (merge) cần khoá dòng; hãy chọn thay thế hoặc nối thêm")
        async with scoped_session(QUERY_ROLE, event.org_id, actor) as session:
            source = await sql_source(session, space, sql)
            inputs = await _inputs(session, space, actor, source, sql)
        await _build(event, source=source, sql=sql, inputs=inputs)
    except (_Refused, Unbuildable, SqlRejected) as exc:
        await _fail(event.org_id, dataset_id, actor, str(exc) or type(exc).__name__)


HANDLERS: dict[str, Handler] = {DERIVE: derive_requested, SQL_DERIVED: sql_derived_requested}

"""Executing an approved writeback (UC-06-04 steps 4-5, SD-06; AC-06-04-01, -02, -04): the
`writeback.execute_requested` handler.

The api records the request, writeback_diffs.py previews it, a second person approves it; the
approval schedules it (proposals._apply_writeback) and this runs it when its write window opens
(the event's next_attempt_at), never after the window closes. Only a PostgreSQL source, only a
table its owner listed in writeback_tables, only through the writeback account (writeback_secret_
ref), never the read account (p06-design-decisions, 13/12/2026). In order:

1. Both tables are read again as the requester may read them (writeback_diffs.read_both) and
   compared with the fingerprints the approved diff was made from. Either one changed since: the
   write is cancelled before anything is written, the request goes back to draft and its diff is
   computed again (writeback.diff_requested): a person approves what is written, nothing else.
2. The target's rows, as read, are kept as the snapshot an undo restores from (MinIO).
3. In one transaction on the source, as the writeback account: a temporary staging table shaped
   like the target is filled in batches of BATCH_ROWS; its row count and the total of each numeric
   column must equal the derived table's. Any difference (a value the target's type rounds or cuts)
   rolls the transaction back: the target is unchanged and the request is cancelled_mismatch, with
   what differed. Then each staged row updates the target row with its key or is inserted; nothing
   is deleted (BR-113). The rows the target holds for those keys are checked against staging once
   more before the commit.

The snapshot's place is on the request before the customer's table is touched. A request found
executing again (the worker before stopped) is written again when the target is still as approved,
is executed (totals_check.recovered) when the target already holds the derived rows, and fails for a
person to check against the snapshot otherwise.

The request ends executed (totals_check: rows, batches, totals, inserted, updated), or
cancelled_mismatch, or failed with why; never left executing.
"""

from __future__ import annotations

import datetime
import decimal
import json
import logging
import os
import uuid
from dataclasses import dataclass, field
from typing import Any

import asyncpg

from libs import source_drivers
from libs.dataagent_db import scoped_session, uuid7
from libs.dataagent_db.models import catalog
from libs.dataagent_db.models import pipeline as pl
from libs.dataagent_db.outbox_relay import Event, Handler
from services.worker_agent import storage, writeback_diffs

logger = logging.getLogger(__name__)

EVENT_TYPE = "writeback.execute_requested"
ROLE = "svc_pipeline"
BATCH_ROWS = 5_000
TIMEOUT_S = 300
SNAPSHOT_BUCKET = os.environ.get("WRITEBACK_SNAPSHOT_BUCKET", "da-results")
SSL_MODES = ("disable", "allow", "prefer", "require", "verify-ca", "verify-full")


class Stop(Exception):
    """Ends the request with `status` and `detail` (a reason in Vietnamese, and what differed)."""

    def __init__(self, status: str, detail: dict[str, Any]) -> None:
        super().__init__(detail.get("reason"))
        self.status, self.detail = status, detail


@dataclass
class Written:
    rows: int
    batches: list[int] = field(default_factory=list)
    totals: dict[str, str] = field(default_factory=dict)
    inserted: int = 0
    updated: int = 0
    recovered: bool = False


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


def _ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def schedule(row: pl.WritebackRequest, session: Any) -> None:
    """The approved request scheduled: its execute event, due when its window opens."""
    window = row.write_window
    opens = getattr(window, "lower", None) if window is not None else None
    row.status = "scheduled"
    session.add(
        pl.Outbox(
            id=uuid7(),
            org_id=row.org_id,
            aggregate_type="writeback_request",
            aggregate_id=row.id,
            event_type=EVENT_TYPE,
            payload={"writeback_request_id": str(row.id)},
            next_attempt_at=opens if opens is not None and opens > _now() else None,
        )
    )


async def execute_requested(event: Event) -> None:
    request_id = uuid.UUID(str(event.payload["writeback_request_id"]))
    org = event.org_id
    async with scoped_session(ROLE, org) as session:
        row = await session.get(pl.WritebackRequest, request_id, with_for_update=True)
        # `executing` here means the worker that claimed it stopped (its event's lease expired).
        if row is None or row.status not in ("scheduled", "executing"):
            return
        recovering = row.status == "executing"
        window = row.write_window
        closes = getattr(window, "upper", None) if window is not None else None
        # A recovery first finds out whether the write before committed; writing again is
        # still refused past the window (_within).
        if not recovering and closes is not None and _now() >= closes:
            row.status, row.totals_check = (
                "failed",
                {"reason": "Đã quá cửa sổ ghi; tạo lại yêu cầu."},
            )
            row.updated_at = _now()
            return
        row.status, row.updated_at = "executing", _now()
        requester, source_id, target_table = row.requested_by, row.source_id, row.target_table
        approved = dict(row.diff_summary or {}).get("fingerprint") or {}
    status, snapshot = "failed", None
    detail: dict[str, Any] = {"reason": "Lỗi khi ghi ngược."}
    try:
        snapshot, written = await _execute(
            org, request_id, requester, source_id, target_table, approved, closes, recovering
        )
        status = "executed"
        detail = {
            **({"recovered": True} if written.recovered else {}),
            "matched": True,
            "rows": written.rows,
            "batches": written.batches,
            "totals": written.totals,
            "inserted": written.inserted,
            "updated": written.updated,
        }
    except Stop as stop:
        status, detail = stop.status, stop.detail
    except writeback_diffs.PreviewFailed as exc:
        status, detail = "failed", {"reason": str(exc)}
    except Exception:
        logger.exception("writeback %s: execution failed", request_id)
    async with scoped_session(ROLE, org) as session:
        row = await session.get(pl.WritebackRequest, request_id, with_for_update=True)
        if row is None or row.status != "executing":
            return
        row.totals_check, row.updated_at = detail, _now()
        if status == "draft":
            # AC-06-04-04: a table moved since the approved diff; computed again, approved again.
            row.status, row.approved_by, row.diff_summary = "draft", None, {}
            session.add(
                pl.Outbox(
                    id=uuid7(),
                    org_id=org,
                    aggregate_type="writeback_request",
                    aggregate_id=row.id,
                    event_type=writeback_diffs.EVENT_TYPE,
                    payload={"writeback_request_id": str(row.id)},
                )
            )
        else:
            row.status = status
        if status == "executed":
            row.executed_at, row.snapshot_ref = _now(), snapshot or row.snapshot_ref
        elif status == "cancelled_mismatch":
            row.snapshot_ref = None  # rolled back: the target is as it was, nothing to undo
    logger.info("writeback %s: %s", request_id, status)


async def _execute(
    org: uuid.UUID,
    request_id: uuid.UUID,
    requester: uuid.UUID,
    source_id: uuid.UUID,
    target_table: str,
    approved: dict[str, str],
    closes: datetime.datetime | None,
    recovering: bool = False,
) -> tuple[str | None, Written]:
    async with scoped_session(ROLE, org) as session:
        source = await session.get(catalog.Source, source_id)
    if source is None or source.deleted_at is not None:
        raise Stop("failed", {"reason": "Nguồn của bảng đích không còn."})
    if source.kind != "postgresql":
        raise Stop("failed", {"reason": "Ghi ngược mới hỗ trợ nguồn PostgreSQL."})
    allowed = {str(t).lower() for t in (source.writeback_tables or [])}
    if not source.writeback_secret_ref or target_table.lower() not in allowed:
        raise Stop(
            "failed",
            {"reason": f"Bảng {target_table} không nằm trong các bảng nguồn cho phép ghi ngược."},
        )
    read = await writeback_diffs.read_both(org, requester, request_id)
    now = writeback_diffs.fingerprints(read)
    if recovering and approved and now != approved:
        return None, _recovered(read, now, approved)
    if not approved or now != approved:
        moved = [side for side in ("target", "derived") if now.get(side) != approved.get(side)]
        raise Stop(
            "draft",
            {
                "reason": "Bảng "
                + ("đích" if "target" in moved else "dẫn xuất")
                + " đã đổi sau lúc xem trước: lần ghi bị huỷ, diff được tính lại để duyệt lại.",
                "changed": moved,
            },
        )
    _within(closes)
    snapshot = await _snapshot(org, request_id, read)
    # Before the customer's table is touched: a worker stopped from here on leaves the undo.
    async with scoped_session(ROLE, org) as session:
        row = await session.get(pl.WritebackRequest, request_id, with_for_update=True)
        if row is None or row.status != "executing":
            raise Stop("failed", {"reason": "Yêu cầu không còn ở trạng thái đang ghi."})
        row.snapshot_ref, row.updated_at = snapshot, _now()
    written = await _write(org, source, read, closes)
    return snapshot, written


def _recovered(
    read: writeback_diffs.Read, now: dict[str, str], approved: dict[str, str]
) -> Written:
    """The worker before stopped during the write. Its write committed when the target now holds
    every derived row as approved (nothing left to insert or update); otherwise the target moved
    for another reason or the outcome is unknown, and a person checks it against the snapshot."""
    diff = writeback_diffs.compare(
        read.key,
        read.columns,
        [dict(zip(read.columns, r, strict=True)) for r in read.new_rows],
        [dict(zip(read.columns, r, strict=True)) for r in read.old_rows],
        numeric=read.numeric,
        hidden=read.hidden,
    )
    if now.get("derived") == approved.get("derived") and not diff.inserts and not diff.updates:
        return Written(rows=len(read.new_rows), recovered=True)
    raise Stop(
        "failed",
        {
            "reason": "Worker dừng giữa lúc ghi và bảng đích đã khác lúc duyệt: đối chiếu bảng"
            " đích, ảnh chụp trước khi ghi ở snapshot_ref.",
        },
    )


def _within(closes: datetime.datetime | None) -> float:
    """Seconds left in the write window (TIMEOUT_S without one); Stop once it has closed: the
    window is checked before the write starts and again before it commits, never only at claim."""
    if closes is None:
        return float(TIMEOUT_S)
    left = (closes - _now()).total_seconds()
    if left <= 0:
        raise Stop("failed", {"reason": "Đã quá cửa sổ ghi; không có gì được ghi."})
    return left


async def _snapshot(org: uuid.UUID, request_id: uuid.UUID, read: writeback_diffs.Read) -> str:
    key = f"writeback/{org}/{request_id}/snapshot.json"
    body = json.dumps(
        {"columns": read.columns, "key": read.key, "rows": read.old_rows},
        ensure_ascii=False,
        default=str,
    ).encode()
    await storage.store().put(SNAPSHOT_BUCKET, key, body, "application/json")
    return f"s3://{SNAPSHOT_BUCKET}/{key}"


async def _connect(org: uuid.UUID, source: catalog.Source) -> asyncpg.Connection:
    from services.worker_agent.questions import secrets

    assert source.writeback_secret_ref is not None
    credentials = await secrets().read(org, source.writeback_secret_ref)
    options = source.conn_options or {}
    sslmode = str(options.get("sslmode") or "verify-full")
    if sslmode not in SSL_MODES:
        raise Stop("failed", {"reason": "Cấu hình TLS của nguồn không hợp lệ."})
    conn: asyncpg.Connection = await asyncpg.connect(
        host=source.host,
        port=source.port or 5432,
        database=source.database_name,
        user=credentials.user,
        password=credentials.password,
        ssl=source_drivers.postgres_tls(sslmode, options),
        timeout=30,
        statement_cache_size=0,
        server_settings={"application_name": "dataagent-writeback"},
    )
    return conn


def _number(value: Any) -> decimal.Decimal | None:
    if value is None:
        return None
    try:
        return decimal.Decimal(str(value))
    except decimal.InvalidOperation:
        return None


async def _write(
    org: uuid.UUID,
    source: catalog.Source,
    read: writeback_diffs.Read,
    closes: datetime.datetime | None,
) -> Written:
    target = read.target
    qualified = (_ident(target.schema) + "." if target.schema else "") + _ident(target.name)
    columns, key = read.columns, read.key
    numeric = [c for c in columns if c in read.numeric]
    expected = {
        c: sum(
            (n for n in (_number(r[columns.index(c)]) for r in read.new_rows) if n is not None),
            decimal.Decimal(0),
        )
        for c in numeric
    }
    conn = await _connect(org, source)
    try:
        async with conn.transaction():
            # No statement may run past the window's end, whatever TIMEOUT_S allows.
            budget = min(float(TIMEOUT_S), _within(closes))
            await conn.execute(f"SET LOCAL statement_timeout = {max(int(budget * 1000), 1)}")
            types = dict(
                await conn.fetch(
                    "SELECT attname, format_type(atttypid, atttypmod) FROM pg_attribute"
                    " WHERE attrelid = to_regclass($1) AND attnum > 0 AND NOT attisdropped",
                    qualified,
                )
            )
            if not types:
                raise Stop("failed", {"reason": f"Không tìm thấy bảng đích {target.name}."})
            shape = ", ".join(f"{_ident(c)} {types[c]}" for c in columns if c in types)
            if len(shape.split(", ")) != len(columns):
                raise Stop("failed", {"reason": "Bảng đích không còn đủ các cột của diff."})
            await conn.execute(
                f"CREATE TEMP TABLE writeback_staging (LIKE {qualified} INCLUDING DEFAULTS)"
                " ON COMMIT DROP"
            )
            names = ", ".join(_ident(c) for c in columns)
            written = Written(rows=len(read.new_rows))
            for start in range(0, len(read.new_rows), BATCH_ROWS):
                batch = read.new_rows[start : start + BATCH_ROWS]
                body = json.dumps([dict(zip(columns, r, strict=True)) for r in batch], default=str)
                await conn.execute(
                    f"INSERT INTO pg_temp.writeback_staging ({names}) SELECT {names}"
                    f" FROM jsonb_to_recordset($1::jsonb) AS x({shape})",
                    body,
                )
                written.batches.append(len(batch))
            sums = ", ".join(f"sum({_ident(c)})" for c in numeric)
            staged = await conn.fetchrow(
                "SELECT count(*)"
                + (f", {sums}" if sums else "")
                + " FROM pg_temp.writeback_staging"
            )
            assert staged is not None
            differs = _differences(staged, numeric, expected, len(read.new_rows))
            if differs:
                raise Stop(
                    "cancelled_mismatch",
                    {
                        "reason": "Tổng hoặc số dòng của staging lệch bảng dẫn xuất: bảng đích"
                        " không đổi.",
                        "matched": False,
                        "columns": differs,
                    },
                )
            on = " AND ".join(f"t.{_ident(k)} IS NOT DISTINCT FROM s.{_ident(k)}" for k in key)
            values = [c for c in columns if c not in key]
            if values:
                written.updated = _count(
                    await conn.execute(
                        f"UPDATE {qualified} AS t SET "
                        + ", ".join(f"{_ident(c)} = s.{_ident(c)}" for c in values)
                        + f" FROM pg_temp.writeback_staging AS s WHERE {on}"
                    )
                )
            written.inserted = _count(
                await conn.execute(
                    f"INSERT INTO {qualified} ({names}) SELECT {names}"
                    " FROM pg_temp.writeback_staging AS s"
                    f" WHERE NOT EXISTS (SELECT 1 FROM {qualified} AS t WHERE {on})"
                )
            )
            after = await conn.fetchrow(
                "SELECT count(*)"
                + ("".join(f", sum(t.{_ident(c)})" for c in numeric))
                + f" FROM {qualified} AS t WHERE EXISTS"
                f" (SELECT 1 FROM pg_temp.writeback_staging AS s WHERE {on})"
            )
            assert after is not None
            late = _differences(after, numeric, expected, len(read.new_rows))
            if late:
                raise Stop(
                    "cancelled_mismatch",
                    {
                        "reason": "Bảng đích sau khi ghi lệch staging: lần ghi được hoàn lại.",
                        "matched": False,
                        "columns": late,
                    },
                )
            written.totals = {c: str(expected[c]) for c in numeric}
            # The window still open as the transaction commits; else it rolls back.
            _within(closes)
            return written
    finally:
        await conn.close()


def _differences(
    row: Any, numeric: list[str], expected: dict[str, decimal.Decimal], rows: int
) -> list[dict[str, str]]:
    found = []
    if int(row[0]) != rows:
        found.append({"column": "*", "expected": str(rows), "found": str(row[0])})
    for index, column in enumerate(numeric, start=1):
        got = _number(row[index]) or decimal.Decimal(0)
        if got != expected[column]:
            found.append({"column": column, "expected": str(expected[column]), "found": str(got)})
    return found


def _count(status: str) -> int:
    """The row count of an asyncpg command tag ("UPDATE 3", "INSERT 0 2")."""
    try:
        return int(status.rsplit(" ", 1)[-1])
    except (ValueError, IndexError):
        return 0


HANDLERS: dict[str, Handler] = {EVENT_TYPE: execute_requested}

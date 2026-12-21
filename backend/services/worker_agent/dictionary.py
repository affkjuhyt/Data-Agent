"""The data dictionary drafted by the model after a schema scan, for a steward to accept (AN-07).

An agent reads a table best when someone has said what it holds: which column is the amount,
which the order date, what a status code means. Writing that for every table is the chore nobody
does, so after `scan.completed` the model drafts it from what the scan saw: the table's and the
columns' names and types and, for a column that holds no personal data, the profile's most
frequent values. Personal columns are described from their name and type alone.

A draft never reaches the catalogue nor the agent's prompts on its own (invariant 5): each table
opens one `data_dictionary` proposal in the inbox, its id derived from the table and the columns it
describes, so a second scan does not open it twice and a table that gained columns opens a new
one. Accepted, the descriptions still empty are written, approved; one a person wrote meanwhile is
kept. The server's checks over the model's text: a column the table does not have, an empty or
overlong text, or a run of 8+ digits (an identifier) is dropped.
"""

from __future__ import annotations

import datetime
import hashlib
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select

from libs.dataagent_db import scoped_session
from libs.dataagent_db.models import catalog, inbox
from libs.dataagent_db.outbox_relay import Event, Handler
from services.worker_agent import proposals
from services.worker_agent.agentic.prompts import BOUNDARY
from services.worker_agent.llm import Gateway, ModelUnavailable

logger = logging.getLogger(__name__)

ROLE = "svc_catalog"
SCANNED = "scan.completed"
KIND = "data_dictionary"
_NAMESPACE = uuid.UUID("6d1f3c5e-8a0b-4c2d-9e7f-1a2b3c4d5e6f")
# Model calls a scan may spend, and how much of a wide table is read.
MAX_TABLES = 10
# A scan older than this is not drafted: the first deploy of this handler found every scan.completed
# ever written still unconsumed and spent the model on all of them while questions waited (03/12).
STALE = datetime.timedelta(hours=1)
MAX_COLUMNS = 80
SAMPLES = 5
MAX_TEXT = 300
_IDENTIFIER = re.compile(r"\d{8,}")

DRAFT = f"""# Vai trò
Bạn viết từ điển dữ liệu: mô tả nghiệp vụ ngắn của một bảng và các cột của nó, để người làm
nghiệp vụ và trợ lý phân tích hiểu bảng chứa gì.

{BOUNDARY}

# Cách viết
- table: một câu, bảng ghi lại điều gì, mỗi dòng là gì ("Mỗi dòng là một dòng hàng của đơn bán
  qua Internet").
- columns: với mỗi cột đoán được nghĩa, một câu ngắn: cột chứa gì, đơn vị nếu thấy rõ, ý nghĩa
  mã nếu giá trị mẫu cho thấy. Khoá ngoại: nói nó trỏ tới gì.
- Chỉ dựa trên tên, kiểu và giá trị mẫu; không đoán khi không rõ, bỏ cột đó. Không chép giá trị
  mẫu dài, không đưa số liệu.
- Viết bằng tiếng Việt.

Trả về JSON: {{"table": "...", "columns": [{{"name": "<tên cột đúng như cho>", "description": "..."}}]}}"""


class ColumnText(BaseModel):
    name: str
    description: str = Field(max_length=1000)


class Draft(BaseModel):
    table: str = Field(default="", max_length=1000)
    columns: list[ColumnText] = Field(default_factory=list)


@dataclass
class Table:
    dataset_id: uuid.UUID
    qualified: str
    described: bool
    # name → (type, samples); only the columns without a description.
    columns: dict[str, tuple[str, list[str]]] = field(default_factory=dict)

    def prompt(self) -> str:
        lines = [f"Bảng: {self.qualified}"]
        for name, (kind, samples) in list(self.columns.items())[:MAX_COLUMNS]:
            shown = f" — mẫu: {', '.join(samples)}" if samples else ""
            lines.append(f"- {name} ({kind}){shown}")
        return "\n".join(lines)


def _clean(text: str) -> str | None:
    text = " ".join(text.split())
    if not 3 <= len(text) <= MAX_TEXT or _IDENTIFIER.search(text):
        return None
    return text


def checked(draft: Draft, table: Table) -> dict[str, Any]:
    """What of the model's draft the server keeps: the proposal's diff."""
    columns: dict[str, str] = {}
    for c in draft.columns:
        text = _clean(c.description)
        if c.name in table.columns and text is not None and c.name not in columns:
            columns[c.name] = text
    out: dict[str, Any] = {"dataset_id": str(table.dataset_id), "table_name": table.qualified}
    if not table.described:
        text = _clean(draft.table)
        if text is not None:
            out["table"] = text
    if columns:
        out["columns"] = columns
    return out


def proposal_key(org_id: uuid.UUID, table: Table) -> uuid.UUID:
    """One proposal per table and set of undescribed columns."""
    names = hashlib.sha256("\n".join(sorted(table.columns)).encode()).hexdigest()[:16]
    return uuid.uuid5(_NAMESPACE, f"{org_id}:{table.dataset_id}:{names}")


def _samples(top: Any) -> list[str]:
    out: list[str] = []
    for item in top if isinstance(top, list) else []:
        value = item.get("value") if isinstance(item, dict) else item
        if value is not None and len(out) < SAMPLES:
            out.append(str(value)[:40])
    return out


async def _tables(
    org_id: uuid.UUID, source_id: uuid.UUID
) -> tuple[catalog.Source | None, list[Table]]:
    async with scoped_session(ROLE, org_id) as session:
        source = await session.get(catalog.Source, source_id)
        if source is None or source.org_id != org_id:
            return None, []
        datasets = (
            await session.scalars(
                select(catalog.Dataset)
                .where(catalog.Dataset.org_id == org_id, catalog.Dataset.source_id == source_id)
                .order_by(catalog.Dataset.schema_name, catalog.Dataset.table_name)
            )
        ).all()
        ids = [d.id for d in datasets]
        metas = (
            await session.scalars(
                select(catalog.ColumnMeta)
                .where(
                    catalog.ColumnMeta.dataset_id.in_(ids),
                    catalog.ColumnMeta.removed_in_version.is_(None),
                )
                .order_by(catalog.ColumnMeta.ordinal)
            )
        ).all()
        # The latest profile of each column that holds no personal data.
        profiles = (
            await session.execute(
                select(catalog.ColumnProfile.column_id, catalog.ColumnProfile.top_values)
                .join(catalog.ColumnMeta, catalog.ColumnMeta.id == catalog.ColumnProfile.column_id)
                .where(
                    catalog.ColumnMeta.dataset_id.in_(ids),
                    catalog.ColumnMeta.pii_label.is_(None),
                )
                .order_by(catalog.ColumnProfile.created_at)
            )
        ).all()
    top: dict[uuid.UUID, Any] = {row[0]: row[1] for row in profiles}
    by_dataset: dict[uuid.UUID, Table] = {
        d.id: Table(d.id, f"{d.schema_name}.{d.table_name}", bool((d.description or "").strip()))
        for d in datasets
    }
    for m in metas:
        if (m.description or "").strip():
            continue
        samples = [] if m.pii_label else _samples(top.get(m.id))
        by_dataset[m.dataset_id].columns[m.name] = (m.normalized_type or m.data_type, samples)
    tables = [t for t in by_dataset.values() if t.columns or not t.described]
    return source, tables[:MAX_TABLES]


async def _fresh(event: Event) -> bool:
    """Whether the scan ended recently enough to be drafted now."""
    run_id = event.payload.get("scan_run_id")
    if not run_id:
        return False
    async with scoped_session(ROLE, event.org_id) as session:
        finished = await session.scalar(
            select(catalog.ScanRun.finished_at).where(catalog.ScanRun.id == uuid.UUID(str(run_id)))
        )
    now = datetime.datetime.now(datetime.UTC)
    return finished is not None and now - finished <= STALE


async def _opened(org_id: uuid.UUID, ids: list[uuid.UUID]) -> set[uuid.UUID]:
    if not ids:
        return set()
    async with scoped_session("svc_inbox", org_id) as session:
        found = await session.scalars(select(inbox.Proposal.id).where(inbox.Proposal.id.in_(ids)))
        return set(found.all())


async def draft_table(model: Gateway, table: Table) -> dict[str, Any] | None:
    try:
        reply = await model.json_chat("planner", DRAFT, table.prompt(), Draft, max_tokens=1600)
    except ModelUnavailable:
        return None
    diff = checked(reply.content, table)
    return diff if ("table" in diff or "columns" in diff) else None


async def scanned(event: Event) -> None:
    from services.worker_agent.questions import gateway

    if event.payload.get("status") not in ("succeeded", "partial"):
        return
    if not await _fresh(event):
        return
    model = gateway()
    if model is None:
        return
    source, tables = await _tables(event.org_id, uuid.UUID(str(event.payload["source_id"])))
    if source is None or source.created_by is None:
        return
    # A table whose proposal exists (a redelivered or repeated scan) costs no model call.
    opened = await _opened(event.org_id, [proposal_key(event.org_id, t) for t in tables])
    for table in tables:
        pid = proposal_key(event.org_id, table)
        if pid in opened:
            continue
        try:
            diff = await draft_table(model, table)
        except Exception:
            # One table's draft never stops the others.
            logger.exception("dictionary | table %s not drafted", table.qualified)
            continue
        if diff is None:
            continue
        await proposals._open(
            Event(
                event_id=pid,
                org_id=event.org_id,
                event_type=SCANNED,
                aggregate_type="dataset",
                aggregate_id=table.dataset_id,
                payload={"proposal_id": str(pid)},
            ),
            data_space_id=source.data_space_id,
            kind=KIND,
            target_service="catalog",
            target_ref=table.dataset_id,
            title=f"Mô tả bảng “{table.qualified}” do AI soạn",
            diff=diff,
            proposed_by=source.created_by,
            eval_run_id=None,
            impact={"columns": len(diff.get("columns", {}))},
            impact_level="low",
        )


async def apply(event: Event, proposal: dict[str, Any]) -> bool:
    """Accepted: the descriptions still empty are written, approved; a rejection changes nothing.
    What is applied is the draft as the server checked it (evidence) or, accepted with edits, the
    reviewer's text: only descriptions, of this table's current columns, checked again here."""
    if event.payload.get("status") != "accepted":
        return True
    evidence = proposal.get("evidence") or []
    requested = evidence[0].get("requested") if evidence and isinstance(evidence[0], dict) else None
    if event.payload.get("edited") and isinstance(proposal.get("diff"), dict):
        requested = proposal["diff"]
    if not isinstance(requested, dict):
        return False
    dataset_id = proposal["target_ref"]
    actor = event.payload.get("reviewer_id")
    async with scoped_session(ROLE, event.org_id, actor) as session:
        dataset = await session.get(catalog.Dataset, dataset_id, with_for_update=True)
        if dataset is None:
            return False
        table_text = requested.get("table")
        if (
            isinstance(table_text, str)
            and _clean(table_text)
            and not (dataset.description or "").strip()
        ):
            dataset.description = _clean(table_text)
            dataset.description_status = "approved"
        raw = requested.get("columns")
        wanted: dict[str, Any] = raw if isinstance(raw, dict) else {}
        metas = (
            await session.scalars(
                select(catalog.ColumnMeta).where(
                    catalog.ColumnMeta.dataset_id == dataset_id,
                    catalog.ColumnMeta.removed_in_version.is_(None),
                    catalog.ColumnMeta.name.in_(list(wanted)),
                )
            )
        ).all()
        for m in metas:
            text = _clean(str(wanted[m.name]))
            if text and not (m.description or "").strip():
                m.description = text
                m.description_status = "approved"
    return True


HANDLERS: dict[str, Handler] = {SCANNED: scanned}

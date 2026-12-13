"""A collection's document tables as one dataset of the Data Space (DA-12, RG-05).

A question of one cell ("doanh thu quý 2 theo báo cáo") is answered from that cell (table_query.py,
DI-12). A question across tables and documents ("tổng chi phí các dự án trong mọi báo cáo năm
2024", "so sánh doanh thu thực hiện giữa các chi nhánh") needs the cells as rows, so SQL adds,
groups and compares them as it does any table. The survey reads a document's tables into a
relational form for that (§3.2, table extraction then SQL); here the tables worker-document
already reads (document.doc_table, document.table_cell, with each cell's figure parsed and scaled)
become one long table per collection, workspace.bang_<code>_<id>, a derived dataset of the Data Space:

- one row per figure: a body cell holding a number, named by its row label (the row's first text
  cell) and its column's header path ("Năm 2024 > Thực hiện"), as table_query reads it; a table
  continued on the next pages is one table, its rows numbered on;
- `is_total`: the row is a sum of the rows above it, found by addition (libs/tabular/layout's
  `totals`, as for a sheet), never by its word, so a sum over a table leaves it out;
- every row says where it came from: the document, its number and title, the table, its caption,
  the page and the cell's box, so an answer cites the cell; and the document's validity, so a
  question at a date reads the tables then in force;
- `origin`: a figure read from a chart (worker-document's charts.py, DA-16) says so, and whether
  it was printed on the chart or estimated against its axis.

Only documents in scope (ready, not deleted, in force today, not replaced) are read. Cells are
stored masked by worker-document (BR-46, `_masker`), so nothing here is unmasked. Who may read the
table is who may read the collection (BR-59): `extracted_dataset.hidden` leaves it out of a
question of another purpose. The table is rebuilt whole when a document of the collection arrives or
leaves, a new version each time (versioning), the one before kept.
"""

from __future__ import annotations

import datetime
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from libs import tabular
from libs.dataagent_db import scoped_session, versioning
from libs.dataagent_db.models import catalog
from libs.dataagent_db.models import document as doc
from libs.tabular import layout
from services.worker_agent.documents import extracted_dataset as ed
from services.worker_agent.documents.table_query import (
    Cell,
    Grid,
    column_labels,
    row_labels,
)

log = logging.getLogger(__name__)

# A collection's tables read at most, its first documents first: past it the table is partial and
# says so (quality warning).
MAX_TABLES = 2_000
MAX_PARTS = 20
CELL_BATCH = 500

COLUMNS: tuple[ed.Column, ...] = tuple(
    ed.Column(name, kind, label)
    for name, kind, label in (
        ("document_id", "text", "Mã tài liệu"),
        ("doc_no", "text", "Số hiệu tài liệu"),
        ("document_title", "text", "Tên tài liệu"),
        ("table_id", "text", "Mã bảng"),
        ("table_no", "numeric", "Số thứ tự bảng trong tài liệu"),
        ("caption", "text", "Tiêu đề bảng"),
        ("row_no", "numeric", "Số thứ tự dòng trong bảng"),
        ("row_label", "text", "Tên dòng (ô chữ đầu dòng)"),
        ("column_label", "text", "Tên cột (đường tiêu đề, cấp trên > cấp dưới)"),
        ("value", "numeric", "Số trong ô, đã quy đổi đơn vị"),
        ("unit", "text", "Đơn vị của số"),
        ("cell_text", "text", "Chữ gốc của ô"),
        ("is_total", "boolean", "Dòng là tổng của các dòng trên nó (kiểm bằng phép cộng)"),
        (
            "origin",
            "text",
            "Số đọc từ đâu: layout (lưới của bảng), chart_labels (biểu đồ, số in trên hình),"
            " chart_axis (biểu đồ, số ước lượng theo trục)",
        ),
        ("page", "numeric", "Trang"),
        ("bbox", "jsonb", "Khung của ô trên trang"),
        ("effective_from", "date", "Hiệu lực từ"),
        ("effective_to", "date", "Hiệu lực đến"),
    )
)


# --- reading the tables --------------------------------------------------------------------------


def assemble(tables: Sequence[Any], cells: Sequence[Any]) -> list[Grid]:
    """doc_table rows and their table_cell rows as logical grids, as table_query.load_grids reads
    one, but in memory from two queries: a table and the tables that continue it on the next pages
    are one grid, rows renumbered after the first part's, a continuation's header rows dropped."""
    by_id = {t.id: t for t in tables}
    following = {t.continues_table_id: t for t in tables if t.continues_table_id is not None}
    by_table: dict[uuid.UUID, list[Any]] = {}
    for c in cells:
        by_table.setdefault(c.table_id, []).append(c)
    grids: list[Grid] = []
    for head in tables:
        if head.continues_table_id is not None and head.continues_table_id in by_id:
            continue  # read with its head
        parts = [head]
        seen = {head.id}
        while len(parts) < MAX_PARTS:
            nxt = following.get(parts[-1].id)
            if nxt is None or nxt.id in seen:
                break
            parts.append(nxt)
            seen.add(nxt.id)
        grid = Grid(
            head.id,
            head.document_id,
            head.caption,
            head.header_rows,
            origin=getattr(head, "origin", "layout"),
        )
        offset = 0
        for n, part in enumerate(parts):
            skip = part.header_rows if n > 0 else 0
            for c in by_table.get(part.id, []):
                if c.row_idx < skip:
                    continue
                grid.cells.append(
                    Cell(
                        row=c.row_idx - skip + offset,
                        col=c.col_idx,
                        row_span=c.row_span,
                        col_span=c.col_span,
                        text=c.text,
                        value=c.numeric_value,
                        unit=c.unit,
                        header=c.is_header and n == 0,
                        page=c.page_no,
                        bbox=c.bbox,
                    )
                )
            offset += part.n_rows - skip
        grids.append(grid)
    return grids


def total_rows(grid: Grid) -> set[int]:
    """The body rows that add up the rows above them, by the sheet's rule (libs/tabular/layout)."""
    body_cells = [c for c in grid.cells if c.row >= grid.header_rows]
    if not body_cells:
        return set()
    height = max(c.row for c in body_cells) + 1
    width = max(c.col for c in body_cells) + 1
    nums: layout.Numbers = [[None] * width for _ in range(height)]
    for c in body_cells:
        if c.value is not None:
            nums[c.row][c.col] = float(c.value)
    body = sorted({c.row for c in body_cells})
    figures = sorted({c.col for c in body_cells if c.value is not None})
    return set(layout.totals(nums, body, figures))


def rows_of(grid: Grid, table_no: int, document: Any) -> list[list[Any]]:
    """One row per figure of the grid's body, in COLUMNS' order."""
    rows_label = row_labels(grid)
    columns_label = column_labels(grid)
    totals = total_rows(grid)
    first_body = grid.header_rows
    out = []
    for c in sorted(grid.cells, key=lambda c: (c.row, c.col)):
        if c.row < grid.header_rows or c.value is None:
            continue
        values = {
            "document_id": str(grid.document_id),
            "doc_no": document.doc_no,
            "document_title": document.title or document.file_name,
            "table_id": str(grid.table_id),
            "table_no": table_no,
            "caption": grid.caption,
            "row_no": c.row - first_body + 1,
            "row_label": rows_label.get(c.row),
            "column_label": columns_label.get(c.col),
            "value": c.value,
            "unit": c.unit,
            "cell_text": c.text,
            "is_total": c.row in totals,
            "origin": grid.origin,
            "page": c.page,
            "bbox": c.bbox,
            "effective_from": document.effective_from,
            "effective_to": document.effective_to,
        }
        out.append([ed.plain(values[col.name]) for col in COLUMNS])
    return out


async def _rows(
    session: AsyncSession, collection_id: uuid.UUID, day: datetime.date
) -> tuple[list[list[Any]], list[str], bool]:
    """The collection's figures today, the tables they come from by name (document: caption), and
    whether the cap cut it."""
    d, t = doc.Document, doc.DocTable
    found = (
        await session.execute(
            select(t, d)
            .join(d, d.id == t.document_id)
            .where(ed.documents_in_scope(collection_id, day))
            .order_by(d.created_at, d.id, t.page_from.nulls_last(), t.id)
            .limit(MAX_TABLES + 1)
        )
    ).all()
    cut = len(found) > MAX_TABLES
    found = found[:MAX_TABLES]
    documents = {document.id: document for _, document in found}
    tables = [table for table, _ in found]
    cells: list[Any] = []
    ids = [table.id for table in tables]
    for start in range(0, len(ids), CELL_BATCH):
        cells += (
            await session.scalars(
                select(doc.TableCell).where(
                    doc.TableCell.table_id.in_(ids[start : start + CELL_BATCH])
                )
            )
        ).all()
    rows: list[list[Any]] = []
    names: list[str] = []
    numbered: dict[uuid.UUID, int] = {}
    for grid in assemble(tables, cells):
        numbered[grid.document_id] = numbered.get(grid.document_id, 0) + 1
        document = documents[grid.document_id]
        figures = rows_of(grid, numbered[grid.document_id], document)
        if figures:
            rows += figures
            title = document.title or document.file_name
            name = f"{title}: {grid.caption}" if grid.caption else title
            names.append(name + (" (biểu đồ)" if grid.origin != "layout" else ""))
    return rows, names, cut


# --- writing -------------------------------------------------------------------------------------


PREFIX = "bang_"


def table_name(collection_code: str, target: uuid.UUID) -> str:
    """Not an extraction table's `trich_` name: extracted_dataset.made_here refuses this one, so an
    extraction schema pointed (through the api) at another collection's tables cannot write rows
    of its own purpose into a table read under that collection's (security review of 31b551aa)."""
    stem = tabular.physical_name(collection_code, "bo_suu_tap")[:30].rstrip("_")
    return f"{PREFIX}{stem}_{target.hex[-8:]}"


def made_here(dataset: catalog.Dataset, collection_id: uuid.UUID, space_id: uuid.UUID) -> bool:
    """The collection's own table dataset, made by this module: its id, derived, in the workspace,
    named for that id."""
    return (
        dataset.id == ed.tables_id(collection_id)
        and dataset.origin == "derived"
        and dataset.schema_name == "workspace"
        and dataset.source_id is None
        and dataset.data_space_id == space_id
        and dataset.table_name.startswith(PREFIX)
        and dataset.table_name.endswith(f"_{dataset.id.hex[-8:]}")
    )


async def load(
    org_id: uuid.UUID,
    collection_id: uuid.UUID,
    *,
    today: datetime.date | None = None,
    actor: uuid.UUID | None = None,
) -> str | None:
    """Bring the collection's table dataset to what its documents' tables hold. Returns rebuilt,
    disabled or None (no tables and no dataset yet, or a dataset it may not write)."""
    day = today or datetime.date.today()
    target = ed.tables_id(collection_id)
    async with scoped_session(ed.DOCUMENT_ROLE, org_id) as session:
        collection = await session.get(doc.Collection, collection_id)
        gone = collection is None or collection.deleted_at is not None
        if not gone:
            assert collection is not None
            rows, names, cut = await _rows(session, collection_id, day)
            space_id, code, title = (
                collection.data_space_id,
                collection.code,
                collection.name,
            )
    if gone:
        # Who may read the collection decided who may read its tables: they go with it.
        async with scoped_session(ed.CATALOG_ROLE, org_id) as session:
            done = await session.execute(
                update(catalog.Dataset)
                .where(
                    catalog.Dataset.id == target,
                    catalog.Dataset.enabled.is_(True),
                    catalog.Dataset.table_name.startswith(PREFIX),
                )
                .values(enabled=False, updated_at=datetime.datetime.now(datetime.UTC))
            )
            return "disabled" if getattr(done, "rowcount", 0) else None
    async with scoped_session(ed.CATALOG_ROLE, org_id) as session:
        dataset = await session.get(catalog.Dataset, target)
        if dataset is not None and not made_here(dataset, collection_id, space_id):
            log.warning("table_dataset | dataset %s is not a document table dataset", target)
            return None
        if dataset is None and not rows:
            return None
        name = dataset.table_name if dataset is not None else table_name(code, target)
    payload_columns = [{"name": c.name, "type": c.type} for c in COLUMNS]
    start: versioning.Current | None = None
    version: int | None = None
    write_to = name
    legacy: str | None = None
    async with scoped_session(ed.INGEST_ROLE, org_id, actor) as session:
        if versioning.ENABLED:
            start = await versioning.current(session, target)
            version = await versioning.next_version(session, name, start)
            write_to = versioning.physical_name(name, version)
        await ed.write(session, write_to, payload_columns, rows, upsert=False)
        if start is not None and write_to != name:
            legacy = await versioning.publish(session, name, write_to, start)
    async with scoped_session(ed.CATALOG_ROLE, org_id, actor) as session:
        await _catalogue(
            session, org_id, space_id, target, name, title, names, len(rows), cut, actor
        )
        if version is not None and start is not None:
            await versioning.record(
                session,
                org_id=org_id,
                dataset_id=target,
                version=version,
                physical=write_to,
                columns=payload_columns,
                start=start,
                legacy=legacy,
                actor=actor,
                kind="derive",
                run_id=collection_id,
            )
        await ed.catalogue_columns(session, org_id, target, COLUMNS, actor, keyed=False)
    log.info(
        "table_dataset | collection %s: %d figures from %d tables%s",
        collection_id,
        len(rows),
        len(names),
        " (cut)" if cut else "",
    )
    return "rebuilt"


# Tables named in the dataset's description, at most.
LISTED = 12


def _listed(names: list[str]) -> str:
    if not names:
        return ""
    shown = "; ".join(f"“{n[:100]}”" for n in names[:LISTED])
    more = f" và {len(names) - LISTED} bảng khác" if len(names) > LISTED else ""
    return f" Gồm {len(names)} bảng: {shown}{more}."


async def _catalogue(
    session: AsyncSession,
    org_id: uuid.UUID,
    space_id: uuid.UUID,
    target: uuid.UUID,
    name: str,
    title: str,
    names: list[str],
    row_count: int,
    cut: bool,
    actor: uuid.UUID | None,
) -> None:
    now = datetime.datetime.now(datetime.UTC)
    dataset = await session.get(catalog.Dataset, target)
    if dataset is None:
        dataset = catalog.Dataset(
            id=target,
            org_id=org_id,
            source_id=None,
            data_space_id=space_id,
            origin="derived",
            schema_name="workspace",
            table_name=name,
            object_kind="table",
            display_name=f"Bảng trong tài liệu: {title}"[:200],
            # Read by everyone of the Data Space, as the collection is; a question of another
            # purpose does not see it (extracted_dataset.hidden).
            scope="data_space",
            current_version=1,
            created_by=actor,
        )
        session.add(dataset)
    dataset.row_estimate = row_count
    dataset.description = (
        f"Các bảng số trong tài liệu của bộ sưu tập “{title}”, dạng dài: mỗi dòng một ô số, gọi"
        " tên bằng row_label (tên dòng) và column_label (tiêu đề cột, cấp trên > cấp dưới), số"
        " ở value (đơn vị ở unit). Các bảng khác nhau đo những thứ khác nhau: lọc theo caption,"
        " table_id hoặc document_title trước khi cộng; is_total = true là dòng tổng, bỏ đi khi"
        " cộng các dòng chi tiết. Chỉ gồm tài liệu đang hiệu lực; trang và khung ô để dẫn nguồn."
        " origin khác layout là số đọc từ biểu đồ (chart_axis: ước lượng theo trục, gần đúng)."
        " Cộng, so sánh, xếp hạng bằng công cụ sum_document_tables." + _listed(names)
        # The tables by name: what the planner reads (<corpus>) to know a report holds the
        # figures asked, not only that a collection has tables (DS-AW, 13/12/2026).
    )
    dataset.enabled = True
    # Past the cap the table holds the first documents' tables only: known to be partial.
    dataset.quality_state = "warning" if cut else "ok"
    dataset.updated_by, dataset.updated_at = actor, now
    await session.flush()


# --- reading -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    """A collection's table dataset a question may read."""

    dataset_id: uuid.UUID
    table: str
    collection_id: uuid.UUID
    collection_code: str
    collection_name: str


async def readable(session: AsyncSession, space_id: uuid.UUID, purpose: str | None) -> list[Target]:
    """The table datasets of the collections a question of `purpose` may read (BR-59), as
    extracted_dataset.readable for the extracted rows."""
    query = select(doc.Collection).where(
        doc.Collection.data_space_id == space_id, doc.Collection.deleted_at.is_(None)
    )
    if purpose is not None:
        query = query.where(doc.Collection.purpose == purpose)
    collections = {ed.tables_id(c.id): c for c in (await session.scalars(query)).all()}
    if not collections:
        return []
    datasets = (
        await session.scalars(
            select(catalog.Dataset).where(
                catalog.Dataset.id.in_(list(collections)),
                catalog.Dataset.enabled.is_(True),
                catalog.Dataset.deleted_at.is_(None),
            )
        )
    ).all()
    out = []
    for d in datasets:
        c = collections[d.id]
        if made_here(d, c.id, space_id):
            out.append(Target(d.id, d.table_name, c.id, c.code, c.name))
    return sorted(out, key=lambda t: t.collection_name)

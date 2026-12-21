"""DA-12: a collection's document tables as one long dataset of the Data Space, one row per figure
named by its row label and header path, a continued table read as one, its total row found by
addition; only documents in force; read as the collection is; on the V3 DDL."""

from __future__ import annotations

import datetime
import decimal
import json
import types
import uuid
from typing import Any

import pytest
from psycopg2.extras import Json

from libs.dataagent_db import scoped_session
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent.agentic.tools.base import ToolContext
from services.worker_agent.agentic.tools.doc_tables import SumDocumentTables, SumDocumentTablesArgs
from services.worker_agent.agentic.workspace import Workspace
from services.worker_agent.documents import extracted_dataset as ed
from services.worker_agent.documents import table_dataset
from services.worker_agent.sqlgen.space import load_space

from .conftest import Seed
from .test_document_answers import Library, library

pytestmark = [pytest.mark.integration, pytest.mark.req("DA-12")]

PURPOSE = "báo cáo tín dụng"
HEADER = [
    (0, 0, 1, "Chi nhánh", None),
    (0, 1, 2, "Năm 2024", None),
    (1, 1, 1, "Kế hoạch", None),
    (1, 2, 1, "Thực hiện", None),
]


def _report(
    seed: Seed,
    lib: Library,
    title: str,
    pages: list[list[tuple[int, int, int, str, int | None]]],
    *,
    effective_to: str | None = None,
    origin: str = "layout",
) -> uuid.UUID:
    """A document whose table runs over `pages`, each part with the two header rows repeated."""
    document = seed.row(
        "document.document",
        org_id=lib.org,
        collection_id=lib.collection,
        sha256=uuid.uuid4().hex,
        media="pdf",
        file_name=f"{title}.pdf",
        object_key="k",
        size_bytes=10,
        title=title,
        doc_no=title.upper(),
        status="ready",
        page_count=len(pages) + 1,
        effective_from="2026-01-01",
        effective_to=effective_to,
    )
    previous = None
    for n, body in enumerate(pages):
        page = n + 2
        element = seed.row(
            "document.element",
            org_id=lib.org,
            document_id=document,
            page_no=page,
            order_idx=n,
            kind="table",
            extractor="docling",
            extractor_version="docling-2.150.0+adapter-1",
        )
        table = seed.row(
            "document.doc_table",
            org_id=lib.org,
            document_id=document,
            element_id=element,
            page_from=page,
            page_to=page,
            n_rows=2 + len({r for r, *_ in body}),
            n_cols=3,
            header_rows=2,
            caption="Bảng 3. Dư nợ theo chi nhánh" if n == 0 else None,
            continues_table_id=previous,
            origin=origin,
        )
        for row, col, span, text, value in HEADER + body:
            seed.row(
                "document.table_cell",
                org_id=lib.org,
                table_id=table,
                row_idx=row,
                col_idx=col,
                col_span=span,
                text=text,
                numeric_value=value,
                unit="VND" if value else None,
                is_header=row < 2,
                page_no=page,
                bbox=json.dumps(
                    {"l": 10 * col, "t": 20 * row, "r": 10 * col + 9, "b": 20 * row + 9}
                ),
            )
        previous = table
    return document


def _branch(
    row: int, name: str, plan: int, actual: int
) -> list[tuple[int, int, int, str, int | None]]:
    return [(row, 0, 1, name, None), (row, 1, 1, f"{plan}", plan), (row, 2, 1, f"{actual}", actual)]


def _dataset(seed: Seed, lib: Library) -> tuple[str, bool, int, str]:
    return seed.one(  # type: ignore[return-value]
        "SELECT table_name, enabled, row_estimate, quality_state FROM catalog.dataset WHERE id = %s",
        ed.tables_id(lib.collection),
    )


async def test_a_collections_tables_become_rows_of_figures(seed: Seed) -> None:
    lib = library(seed, purpose=PURPOSE)
    # Nothing to read yet: no dataset is made.
    assert await table_dataset.load(lib.org, lib.collection) is None
    report = _report(
        seed,
        lib,
        "Báo cáo quý",
        [
            _branch(2, "Hà Nội", 1200, 1300) + _branch(3, "Đà Nẵng", 400, 420),
            # The next page goes on: its header rows repeat the first page's, its total adds up
            # every branch above it.
            _branch(2, "TP.HCM", 800, 900) + _branch(3, "Tổng", 2400, 2620),
        ],
    )
    # A report no longer in force is not read.
    _report(seed, lib, "Báo cáo cũ", [_branch(2, "Hà Nội", 1, 2)], effective_to="2026-02-01")

    assert await table_dataset.load(lib.org, lib.collection) == "rebuilt"
    table, enabled, estimate, quality = _dataset(seed, lib)
    assert (enabled, estimate, quality) == (True, 8, "ok")
    # The tables are named in the description the planner reads: the old report is not.
    description = seed.one(
        "SELECT description FROM catalog.dataset WHERE id = %s", ed.tables_id(lib.collection)
    )
    assert "Gồm 1 bảng: “Báo cáo quý: Bảng 3. Dư nợ theo chi nhánh”." in str(description)
    assert table.startswith("bang_") and table.endswith(ed.tables_id(lib.collection).hex[-8:])
    rows = seed.all(
        f"SELECT row_no, row_label, column_label, value, unit, is_total, page, document_title,"
        f' table_no, caption, cell_text FROM workspace."{table}" ORDER BY row_no, column_label'
    )
    assert [(r[0], r[1], r[2], r[3], r[5], r[6]) for r in rows] == [
        (1, "Hà Nội", "Năm 2024 > Kế hoạch", 1200, False, 2),
        (1, "Hà Nội", "Năm 2024 > Thực hiện", 1300, False, 2),
        (2, "Đà Nẵng", "Năm 2024 > Kế hoạch", 400, False, 2),
        (2, "Đà Nẵng", "Năm 2024 > Thực hiện", 420, False, 2),
        (3, "TP.HCM", "Năm 2024 > Kế hoạch", 800, False, 3),
        (3, "TP.HCM", "Năm 2024 > Thực hiện", 900, False, 3),
        (4, "Tổng", "Năm 2024 > Kế hoạch", 2400, True, 3),
        (4, "Tổng", "Năm 2024 > Thực hiện", 2620, True, 3),
    ]
    assert {(r[4], r[7], r[8], r[9]) for r in rows} == {
        ("VND", "Báo cáo quý", 1, "Bảng 3. Dư nợ theo chi nhánh")
    }
    # SQL adds the details without the total: the sum the table itself gives.
    actual = seed.one(
        f'SELECT sum(value) FROM workspace."{table}" WHERE NOT is_total' " AND column_label = %s",
        "Năm 2024 > Thực hiện",
    )
    assert actual == decimal.Decimal(2620)
    labels = dict(
        seed.all(
            "SELECT name, display_name FROM catalog.column_meta WHERE dataset_id = %s",
            ed.tables_id(lib.collection),
        )
    )
    assert labels["is_total"].startswith("Dòng là tổng") and len(labels) == len(
        table_dataset.COLUMNS
    )

    # Read as the collection is (BR-59): a question of another purpose does not see the table.
    async with scoped_session("svc_qa", lib.org, lib.user) as session:
        assert ed.tables_id(lib.collection) in await ed.hidden(session, lib.space, "marketing")
        assert ed.tables_id(lib.collection) not in await ed.hidden(session, lib.space, PURPOSE)
        shown = await load_space(session, lib.space, lib.user, purpose=PURPOSE)
        assert ed.tables_id(lib.collection) in {t.dataset_id for t in shown.schema.tables}
        other = await load_space(session, lib.space, lib.user, purpose="marketing")
        assert ed.tables_id(lib.collection) not in {t.dataset_id for t in other.schema.tables}

    # The report removed: its figures leave with it, a new version of the table.
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE document.document SET deleted_at = now() WHERE id = %s", (str(report),))
    await ed.collection_changed(
        Event(
            uuid.uuid4(),
            lib.org,
            ed.REMOVED,
            "document",
            report,
            {"document_id": str(report), "collection_id": str(lib.collection)},
        )
    )
    table, enabled, estimate, _ = _dataset(seed, lib)
    assert (enabled, estimate) == (True, 0)
    assert seed.one(f'SELECT count(*) FROM workspace."{table}"') == 0

    # The collection deleted: the table goes with it.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE document.collection SET deleted_at = now() WHERE id = %s",
            (str(lib.collection),),
        )
    assert await table_dataset.load(lib.org, lib.collection) == "disabled"
    assert _dataset(seed, lib)[1] is False


async def test_an_extraction_schema_pointed_at_a_collections_tables_writes_nothing(
    seed: Seed,
) -> None:
    """Through the api a schema's target_dataset_id can name any dataset: pointed at another
    collection's tables it would have written its rows into a table read under that collection's
    purpose (security review of 31b551aa). The two kinds of table are told apart by name."""
    tables = library(seed, purpose=PURPOSE)
    _report(seed, tables, "Báo cáo", [_branch(2, "Hà Nội", 1, 2)])
    assert await table_dataset.load(tables.org, tables.collection) == "rebuilt"
    before = _dataset(seed, tables)
    other = seed.row(
        "document.collection",
        org_id=tables.org,
        data_space_id=tables.space,
        code="hop-dong",
        name="Hợp đồng",
        purpose="marketing",
        qdrant_collection=f"doc_{uuid.uuid4().hex}",
        embed_model="bge-m3",
    )
    schema = seed.row(
        "document.extraction_schema",
        org_id=tables.org,
        collection_id=other,
        version=1,
        fields=Json([{"name": "so_hop_dong", "type": "text"}]),
        sample_accuracy=Json({"so_hop_dong": 1.0}),
        status="active",
        target_dataset_id=ed.tables_id(tables.collection),
    )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE document.collection SET extraction_schema_id = %s WHERE id = %s",
            (str(schema), str(other)),
        )
    assert await ed.load(tables.org, other) is None
    assert _dataset(seed, tables) == before
    # And the reverse: the tables of the other collection never take an extraction table.
    assert await table_dataset.load(tables.org, other) is None


async def test_a_dataset_of_another_kind_under_its_id_is_never_written(seed: Seed) -> None:
    lib = library(seed, purpose=PURPOSE)
    _report(seed, lib, "Báo cáo", [_branch(2, "Hà Nội", 1, 2)])
    seed.row(
        "catalog.dataset",
        id=ed.tables_id(lib.collection),
        org_id=lib.org,
        data_space_id=lib.space,
        origin="derived",
        schema_name="workspace",
        table_name="someone_elses_table",
        object_kind="table",
    )
    assert await table_dataset.load(lib.org, lib.collection) is None


async def _sum(lib: Library, args: SumDocumentTablesArgs, *, purpose: str | None) -> Any:
    ws = Workspace()
    ctx = ToolContext(
        org_id=lib.org,
        space_id=lib.space,
        user_id=lib.user,
        question_id=uuid.uuid4(),
        question="tổng dư nợ thực hiện các chi nhánh",
        today=datetime.date.today(),
        as_of=None,
        purpose=purpose,
        layer=types.SimpleNamespace(),  # type: ignore[arg-type]
        model=types.SimpleNamespace(),  # type: ignore[arg-type]
        ws=ws,
    )
    return await SumDocumentTables().run(ctx, args), ws


async def test_the_agent_adds_up_a_documents_table_without_its_total(seed: Seed) -> None:
    lib = library(seed, purpose=PURPOSE)
    _report(
        seed,
        lib,
        "Báo cáo quý",
        [
            _branch(2, "Hà Nội", 1200, 1300) + _branch(3, "Đà Nẵng", 400, 420),
            _branch(2, "TP.HCM", 800, 900) + _branch(3, "Tổng", 2400, 2620),
        ],
    )
    assert await table_dataset.load(lib.org, lib.collection) == "rebuilt"

    # By branch, the actual column only, highest first; the total row left out.
    result, ws = await _sum(lib, SumDocumentTablesArgs(columns=["thuc hien 2024"]), purpose=PURPOSE)
    assert result.ok, result.observation
    ds = ws.get(result.datasets[0])
    assert ds is not None and ds.trust == "document" and ds.tool == "sum_document_tables"
    assert ds.columns == ["Dòng", "Tổng", "Số ô"]
    assert [(r[0], int(float(r[1]))) for r in ds.rows] == [
        ("Hà Nội", 1300),
        ("TP.HCM", 900),
        ("Đà Nẵng", 420),
    ]
    assert result.detail["left_totals"] == 1 and "bỏ 1 dòng tổng" in result.observation
    assert [c["source"] for c in ws.citations] == ["Báo cáo quý"]
    assert ws.citations[0]["page"] == 2

    # One number: the details add up to the table's own total.
    one, ws = await _sum(
        lib, SumDocumentTablesArgs(columns=["Thực hiện"], group_by=[]), purpose=PURPOSE
    )
    assert int(float(ws.get(one.datasets[0]).rows[0][0])) == 2620  # type: ignore[union-attr]

    # A row asked by name is read, a total too; a year the table does not hold is said, with
    # the columns it has.
    named, ws = await _sum(
        lib,
        SumDocumentTablesArgs(rows=["Tổng"], columns=["Kế hoạch"], group_by=["row"]),
        purpose=PURPOSE,
    )
    assert [int(float(r[1])) for r in ws.get(named.datasets[0]).rows] == [2400]  # type: ignore[union-attr]
    missing, _ = await _sum(lib, SumDocumentTablesArgs(columns=["Năm 2025"]), purpose=PURPOSE)
    assert not missing.ok and missing.failure == "arguments"
    assert "Năm 2024 > Thực hiện" in missing.observation

    # Another purpose does not read the collection's tables.
    refused, _ = await _sum(lib, SumDocumentTablesArgs(), purpose="marketing")
    assert not refused.ok and refused.failure == "unavailable"


@pytest.mark.req("DA-16")
async def test_figures_read_from_a_chart_say_so_in_the_dataset_and_the_sum(seed: Seed) -> None:
    """A chart worker-document read into a table (DA-16): its figures carry the origin, the
    description marks the table, and a sum over it says the figures were estimated."""
    lib = library(seed, purpose=PURPOSE)
    _report(
        seed,
        lib,
        "Báo cáo quý",
        [_branch(2, "Hà Nội", 1200, 1300) + _branch(3, "Đà Nẵng", 400, 420)],
        origin="chart_axis",
    )
    assert await table_dataset.load(lib.org, lib.collection) == "rebuilt"
    table, *_ = _dataset(seed, lib)
    origins = seed.one(f'SELECT array_agg(DISTINCT origin) FROM workspace."{table}"')
    assert list(origins) == ["chart_axis"]  # type: ignore[arg-type]
    description = seed.one(
        "SELECT description FROM catalog.dataset WHERE id = %s", ed.tables_id(lib.collection)
    )
    assert "Bảng 3. Dư nợ theo chi nhánh (biểu đồ)" in str(description)
    result, ws = await _sum(lib, SumDocumentTablesArgs(columns=["Thực hiện"]), purpose=PURPOSE)
    assert result.ok, result.observation
    assert "ước lượng theo trục" in result.observation
    assert ws.citations[0]["origin"] == "chart_axis"

"""DA-09: a list field's rows (an invoice's lines) are read cell by cell, each checked against its
quote like a field, and become a dataset of their own beside the record's, on the V3 DDL."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from psycopg2.extras import Json

from libs.dataagent_db import scoped_session
from services.worker_agent.documents import extracted_dataset as ed
from services.worker_agent.documents import extraction
from services.worker_agent.llm import Reply

from .conftest import Seed
from .test_document_answers import add_document, library

pytestmark = [pytest.mark.integration, pytest.mark.req("DA-09")]

FIELDS = [
    {"name": "invoice_no", "type": "text", "required": True},
    {
        "name": "lines",
        "type": "list",
        "description": "Dòng hàng",
        "items": [
            {"name": "item", "type": "text"},
            {"name": "qty", "type": "number"},
            {"name": "amount", "type": "number"},
        ],
    },
]
INVOICE = (
    "Hoá đơn số HĐ-77. Dòng 1: Xe đạp Mountain, số lượng 2, thành tiền 30.000.000. "
    "Dòng 2: Mũ bảo hiểm, số lượng 5, thành tiền 2.500.000. "
    "Dòng 3: Bình nước, số lượng 10, thành tiền 900.000."
)


def _cell(value: str, quote: str) -> dict[str, Any]:
    return {"value": value, "passage": 1, "quote": quote}


class Model:
    async def json_chat(
        self, role: str, system: str, user: str, output: type[Any], **_: Any
    ) -> Any:
        assert '"items"' in user  # the list field is asked with its columns
        values = [
            {"field": "invoice_no", "value": "HĐ-77", "passage": 1, "quote": "Hoá đơn số HĐ-77"},
            {
                "field": "lines",
                "rows": [
                    {
                        "item": _cell("Xe đạp Mountain", "Dòng 1: Xe đạp Mountain"),
                        "qty": _cell("2", "số lượng 2"),
                        "amount": _cell("30.000.000", "thành tiền 30.000.000"),
                    },
                    {
                        "item": _cell("Mũ bảo hiểm", "Dòng 2: Mũ bảo hiểm"),
                        "qty": _cell("5", "số lượng 5"),
                        "amount": _cell("2.500.000", "thành tiền 2.500.000"),
                    },
                    {
                        "item": _cell("Bình nước", "Dòng 3: Bình nước"),
                        "qty": _cell("10", "số lượng 10"),
                        # A figure the document does not write: unchecked, NULL in the table.
                        "amount": _cell("950.000", "thành tiền 950.000"),
                    },
                ],
            },
        ]
        return Reply(output.model_validate({"values": values}), "responder", 40, 3)


async def test_a_list_fields_lines_are_a_dataset_of_their_own(seed: Seed) -> None:
    lib = library(seed, purpose="kế toán")
    schema = seed.row(
        "document.extraction_schema",
        org_id=lib.org,
        collection_id=lib.collection,
        version=1,
        fields=Json(FIELDS),
        sample_accuracy=Json({"invoice_no": 1.0}),
        status="active",
    )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE document.collection SET extraction_schema_id = %s WHERE id = %s",
            (str(schema), str(lib.collection)),
        )
    document, _ = add_document(seed, lib, INVOICE, title="Hoá đơn HĐ-77", doc_no="HĐ-77")
    await extraction.extract_document(Model(), lib.org, document)
    values, confidence = seed.one(  # type: ignore[misc]
        "SELECT values, confidence FROM document.extracted_record WHERE document_id = %s", document
    )
    assert [line["item"] for line in values["lines"]] == [
        "Xe đạp Mountain",
        "Mũ bảo hiểm",
        "Bình nước",
    ]
    assert confidence["lines[0].amount"] == 1.0 and confidence["lines[2].amount"] == 0.5
    # The field's own confidence is its lowest cell's: a person confirms the lines.
    assert confidence["lines"] == 0.5

    assert await ed.load(lib.org, lib.collection) == "rebuilt"
    target = seed.one(
        "SELECT target_dataset_id FROM document.extraction_schema WHERE id = %s", schema
    )
    record_table = seed.one("SELECT table_name FROM catalog.dataset WHERE id = %s", target)
    # The record's table has no column for the list.
    columns = {
        r[0]
        for r in seed.all(
            "SELECT column_name FROM information_schema.columns WHERE table_name = %s", record_table
        )
    }
    assert "invoice_no" in columns and "lines" not in columns

    lines = ed.lines_id(uuid.UUID(str(target)), "lines")
    table, origin, enabled, rows_estimate = seed.one(  # type: ignore[misc]
        "SELECT table_name, origin, enabled, row_estimate FROM catalog.dataset WHERE id = %s", lines
    )
    assert (origin, enabled, rows_estimate) == ("derived", True, 3)
    rows = seed.all(
        f'SELECT line_no, item, qty, amount, document_id FROM workspace."{table}" ORDER BY line_no'
    )
    assert [(r[0], r[1], r[2], r[3]) for r in rows] == [
        (1, "Xe đạp Mountain", 2, 30_000_000),
        (2, "Mũ bảo hiểm", 5, 2_500_000),
        (3, "Bình nước", 10, None),
    ]
    assert {r[4] for r in rows} == {str(document)}
    assert (
        seed.one("SELECT bool_or(is_key) FROM catalog.column_meta WHERE dataset_id = %s", lines)
        is False
    )

    # A question of another purpose reads neither table; one of the collection's purpose both.
    async with scoped_session("svc_qa", lib.org) as session:
        other = await ed.hidden(session, lib.space, "thẩm định tín dụng")
        same = await ed.hidden(session, lib.space, "kế toán")
    assert {uuid.UUID(str(target)), lines} <= other
    assert not {uuid.UUID(str(target)), lines} & same

    # The schema no longer active: the lines go with the record's table.
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE document.extraction_schema SET status = 'superseded' WHERE id = %s",
            (str(schema),),
        )
    assert await ed.load(lib.org, lib.collection) == "disabled"
    assert seed.one("SELECT enabled FROM catalog.dataset WHERE id = %s", lines) is False


async def test_a_pii_list_is_masked_cell_by_cell_and_a_dropped_list_takes_its_lines(
    seed: Seed,
) -> None:
    """The security review of DA-09: items under a list marked pii were read in clear, and a list
    field a new schema version dropped left its lines table enabled."""
    lib = library(seed, purpose="kế toán")
    personal = [FIELDS[0], {**FIELDS[1], "pii": True}]
    first = seed.row(
        "document.extraction_schema",
        org_id=lib.org,
        collection_id=lib.collection,
        version=1,
        fields=Json(personal),
        sample_accuracy=Json({"invoice_no": 1.0}),
        status="active",
    )
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE document.collection SET extraction_schema_id = %s WHERE id = %s",
            (str(first), str(lib.collection)),
        )
    document, _ = add_document(seed, lib, INVOICE, title="Hoá đơn HĐ-77", doc_no="HĐ-77")
    await extraction.extract_document(Model(), lib.org, document)
    values, spans = seed.one(  # type: ignore[misc]
        "SELECT values, source_spans FROM document.extracted_record WHERE document_id = %s",
        document,
    )
    assert (
        values["lines"][0]["item"].startswith("•")
        and values["lines"][0]["item"] != "Xe đạp Mountain"
    )
    assert all(s["quote"] is None for s in spans if s["field"].startswith("lines["))
    assert await ed.load(lib.org, lib.collection) == "rebuilt"
    target = seed.one(
        "SELECT target_dataset_id FROM document.extraction_schema WHERE id = %s", first
    )
    lines = ed.lines_id(uuid.UUID(str(target)), "lines")
    assert (
        seed.one(
            "SELECT bool_and(pii_confirmed) FROM catalog.column_meta WHERE dataset_id = %s"
            " AND name IN ('item', 'qty', 'amount')",
            lines,
        )
        is True
    )

    # Version 2 keeps the record's table and drops the list: its lines table is disabled.
    second = seed.row(
        "document.extraction_schema",
        org_id=lib.org,
        collection_id=lib.collection,
        version=2,
        fields=Json([FIELDS[0]]),
        sample_accuracy=Json({"invoice_no": 1.0}),
        status="draft",
        target_dataset_id=target,
    )
    with seed.conn.cursor() as cur:
        # One active schema per collection: the first steps down before the second is active.
        cur.execute(
            "UPDATE document.extraction_schema SET status = 'superseded' WHERE id = %s",
            (str(first),),
        )
        cur.execute(
            "UPDATE document.extraction_schema SET status = 'active' WHERE id = %s",
            (str(second),),
        )
        cur.execute(
            "UPDATE document.collection SET extraction_schema_id = %s WHERE id = %s",
            (str(second), str(lib.collection)),
        )
    await ed.load(lib.org, lib.collection)
    assert seed.one("SELECT enabled FROM catalog.dataset WHERE id = %s", lines) is False
    assert seed.one("SELECT enabled FROM catalog.dataset WHERE id = %s", target) is True

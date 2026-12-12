"""DA-09: a collection with no extraction schema gets a draft one proposed from its own documents,
on the V3 DDL as svc_document. The model is a script; under test are the checks (a field quoted
word for word from two documents at least, a valid name and type), the draft status, one proposal
per collection, and nothing for a collection that has a schema or too few documents."""

from __future__ import annotations

from typing import Any

import pytest
from psycopg2.extras import Json

from services.worker_agent.documents import schema_proposals
from services.worker_agent.llm import Reply

from .conftest import Seed
from .test_document_answers import Library, add_document, library

pytestmark = [pytest.mark.integration, pytest.mark.req("DA-09")]

CONTRACTS = [
    "Hợp đồng tín dụng số HD-2026-001 ký ngày 05/03/2026. Số tiền vay: 500.000.000 đồng.",
    "Hợp đồng tín dụng số HD-2026-002 ký ngày 12/04/2026. Số tiền vay: 1.200.000.000 đồng.",
    "Hợp đồng tín dụng số HD-2026-003 ký ngày 20/05/2026. Số tiền vay: 80.000.000 đồng."
    " Tài sản bảo đảm: xe ô tô.",
]

PROPOSAL = {
    "fields": [
        {
            "name": "so_hop_dong",
            "type": "text",
            "description": "Số hợp đồng",
            "required": True,
            "seen": [
                {"doc": 1, "quote": "Hợp đồng tín dụng số HD-2026-003"},
                {"doc": 2, "quote": "Hợp đồng tín dụng số HD-2026-002"},
                {"doc": 3, "quote": "Hợp đồng tín dụng số HD-2026-001"},
            ],
        },
        {
            "name": "so_tien_vay",
            "type": "number",
            "seen": [
                {"doc": 1, "quote": "Số tiền vay: 80.000.000 đồng"},
                {"doc": 2, "quote": "Số tiền vay: 1.200.000.000 đồng"},
            ],
        },
        # Seen in one document only: that document's, not the template's.
        {"name": "tai_san_bao_dam", "type": "text", "seen": [{"doc": 1, "quote": "xe ô tô"}]},
        # Quotes the documents do not hold.
        {
            "name": "lai_suat",
            "type": "number",
            "seen": [{"doc": 1, "quote": "lãi suất 9%"}, {"doc": 2, "quote": "lãi suất 8%"}],
        },
        # A name the schema API would refuse, and a type extraction does not read.
        {"name": "Ngày ký", "type": "date", "seen": [{"doc": 1, "quote": "ký ngày 20/05/2026"}]},
        {
            "name": "ngay_ky",
            "type": "datetime-ish",
            "seen": [
                {"doc": 1, "quote": "ký ngày 20/05/2026"},
                {"doc": 2, "quote": "ký ngày 12/04/2026"},
            ],
        },
    ]
}


class Script:
    def __init__(self) -> None:
        self.calls = 0

    async def json_chat(
        self, role: str, system: str, user: str, output: type[Any], **_: Any
    ) -> Any:
        self.calls += 1
        assert user.count("<tai_lieu") == 3
        return Reply(output.model_validate(PROPOSAL), "responder", 40, 3)


def _documents(seed: Seed, lib: Library, n: int) -> list[Any]:
    return [
        add_document(seed, lib, text, title=f"HĐ {i}", doc_no=f"HD-{i}")[0]
        for i, text in enumerate(CONTRACTS[:n], 1)
    ]


def _schemas(seed: Seed, lib: Library) -> list[tuple[Any, ...]]:
    with seed.conn.cursor() as cur:
        cur.execute(
            "SELECT version, status, fields, created_by FROM document.extraction_schema"
            " WHERE collection_id = %s",
            (str(lib.collection),),
        )
        return cur.fetchall()


async def test_a_draft_holds_only_the_fields_two_documents_bear_out(seed: Seed) -> None:
    lib = library(seed, purpose="thẩm định tín dụng")
    docs = _documents(seed, lib, 3)
    model = Script()
    made = await schema_proposals.propose(model, lib.org, docs[-1])  # type: ignore[arg-type]
    assert made is not None
    [(version, status, fields, author)] = _schemas(seed, lib)
    assert (version, status, author) == (1, "draft", None)
    assert fields == [
        {
            "name": "so_hop_dong",
            "type": "text",
            "required": True,
            "pii": False,
            "description": "Số hợp đồng",
        },
        {"name": "so_tien_vay", "type": "number", "required": False, "pii": False},
    ]
    assert (
        seed.one(
            "SELECT count(*) FROM document.outbox WHERE aggregate_id = %s"
            " AND event_type = 'extraction_schema.created'",
            made,
        )
        == 1
    )
    # Once a schema is there, in any status, the collection is not proposed for again.
    assert await schema_proposals.propose(model, lib.org, docs[0]) is None  # type: ignore[arg-type]
    assert model.calls == 1


async def test_too_few_documents_or_a_written_schema_ask_no_model(seed: Seed) -> None:
    lib = library(seed, purpose="thẩm định tín dụng")
    docs = _documents(seed, lib, 2)
    model = Script()
    assert await schema_proposals.propose(model, lib.org, docs[-1]) is None  # type: ignore[arg-type]
    other = library(seed, purpose="thẩm định tín dụng")
    seed.row(
        "document.extraction_schema",
        org_id=other.org,
        collection_id=other.collection,
        version=1,
        fields=Json([{"name": "so_hop_dong", "type": "text"}]),
        status="draft",
    )
    written = _documents(seed, other, 3)
    assert await schema_proposals.propose(model, other.org, written[-1]) is None  # type: ignore[arg-type]
    assert model.calls == 0

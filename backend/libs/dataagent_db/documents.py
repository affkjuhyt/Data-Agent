"""Adding a document: at most one live document per file in a collection (partial unique index)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.sql.dml import ReturningInsert

from libs.dataagent_db.models import document as doc


def add_live_document(**values: Any) -> ReturningInsert[tuple[Any, Any]]:
    """The insert of a document that yields (id, status), or no row when a live document of the
    collection already holds the file: a concurrent upload or sync won the race."""
    return (
        insert(doc.Document)
        .values(**values)
        .on_conflict_do_nothing(
            index_elements=[doc.Document.collection_id, doc.Document.sha256],
            index_where=doc.Document.deleted_at.is_(None),
        )
        .returning(doc.Document.id, doc.Document.status)
    )

"""A quote is held to its passage (documents/quotes.py, UC-05-04 tab 5), and retrieval's overlap
ignores the words every question has. The rule path's document answer, which composed the claims,
was deleted in wave 2 (25/11/2026)."""

from __future__ import annotations

import datetime
import uuid
from typing import Any

import pytest

from services.worker_agent.documents.quotes import quote_match
from services.worker_agent.documents.retrieve import Passage, overlap

pytestmark = [pytest.mark.unit]

QUESTION = "Lãi suất huy động kỳ hạn 12 tháng là bao nhiêu?"


def passage(text: str, **kw: Any) -> Passage:
    values: dict[str, Any] = {
        "chunk_id": uuid.uuid4(),
        "document_id": uuid.uuid4(),
        "title": "Quyết định 123",
        "doc_no": "123/QĐ-NH",
        "section_path": "Điều 5",
        "page_from": 3,
        "page_to": 3,
        "text": text,
        "effective_from": datetime.date(2026, 1, 1),
        "effective_to": None,
        "superseded_by": None,
        "score": 0.9,
    }
    values.update(kw)
    return Passage(**values)


RATE = passage("Kỳ hạn 12 tháng: lãi suất huy động 5,8%/năm. Kỳ hạn 6 tháng: 5,2%/năm.")


def test_quote_match_is_exact_or_close() -> None:
    assert quote_match("lãi suất huy động 5,8%/năm", RATE.text) == 1.0
    assert quote_match("lai suat huy dong 5,8%/nam", RATE.text) < 0.9
    assert quote_match("lãi suất huy động 5,8% /năm", RATE.text) >= 0.9


def test_overlap_ignores_words_every_question_has() -> None:
    assert overlap(QUESTION, RATE.text) == 1.0
    assert overlap("Phí là bao nhiêu?", RATE.text) == 0.0

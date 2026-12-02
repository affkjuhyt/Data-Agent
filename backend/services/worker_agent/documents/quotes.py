"""Whether a quote is in a passage (UC-05-04 tab 5: approximate match from 0.9): the check a claim
cited to a document is held to, for the claims of a decision (claims.py) and the fields extracted
from a document (extraction.py).

The rule path's document answer (the passages composed into an answer by the model, or the best
one quoted) was deleted in wave 2 (25/11/2026): the agent's search_documents gives the passages,
its reporter writes the answer and cites them.
"""

from __future__ import annotations

import re
import unicodedata

from rapidfuzz import fuzz

QUOTE_MATCH = 0.9


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFC", text).lower()
    text = re.sub(r"[\u201c\u201d\"'\u2018\u2019\u00ab\u00bb]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def quote_match(quote: str, passage: str) -> float:
    """How well the quote occurs in the passage, 0..1: 1 when it is there word for word, else
    the best similarity of the quote to a window of the passage of the quote's own length.

    rapidfuzz's partial_ratio finds that window exactly (Indel similarity, 2·LCS / total); the
    difflib loop it replaced stepped over windows and stopped at the first good one. Measured on
    the DS-AW passages with 1,880 perturbed quotes, no quote the loop accepted is refused, 1% at
    the edge (eight random edits) now pass, and a quote stripped of its Vietnamese marks is still
    refused; it is 30 times faster on long passages."""
    q, t = _norm(quote), _norm(passage)
    if not q:
        return 0.0
    if q in t:
        return 1.0
    if len(q) > len(t):
        return float(fuzz.ratio(q, t)) / 100
    return float(fuzz.partial_ratio(q, t)) / 100

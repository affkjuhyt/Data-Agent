"""The keyword side of document search, one for the api and the worker (AN-07).

/v1/search/documents (and the MCP tool search_documents through it) ANDed every word of the
query, so a passage that lacked one word ("chính sách đổi trả" without "chính") was not found,
while the agent's retrieval (worker_agent/documents/retrieve.py) ORs the subject words and reads
them folded too. Both build their keyword query here, so they cannot drift apart again.
"""

from __future__ import annotations

import re
import unicodedata

from libs.language import fold

# Words that carry no subject: a question shares them with any passage.
STOP = frozenset(
    "là gì của và các những cho với theo trong tại về được có không nào bao nhiêu thế như này "
    "đó khi thì mà hay hoặc hiện nay áp dụng quy định hỏi bạn tôi ai đâu sao vậy một".split()
)
WORD = re.compile(r"\w+", re.UNICODE)
# The function words a question typed without diacritics holds, chosen by hand: folding the list
# above would make "vậy" a stop word as "vay", which is the "vay" of "cho vay" (and "the" is
# "thẻ", "ban" is "bán"). Only words that fold to no subject word are here.
STOP_FOLDED = frozenset("la gi cua va cac nhung voi khong nao nhieu thi hoac ai sao".split())


def subject_words(text: str, folded: bool = False) -> list[str]:
    """The subject words, as written or, with `folded`, without their diacritics ("lai" and
    "lãi" one word)."""
    out = []
    for w in WORD.findall(unicodedata.normalize("NFC", text).lower()):
        if w in STOP:
            continue
        if not folded:
            out.append(w)
            continue
        if (f := fold(w)) not in STOP_FOLDED:
            out.append(f)
    return out


def or_tsquery(question: str, extra: list[str] | None = None) -> str | None:
    """The words as written, OR'd: the whole question ANDed would almost never match one
    passage. `extra` are the phrases synonyms bring."""
    words = sorted(
        {
            w
            for text in [question, *(extra or [])]
            for w in WORD.findall(unicodedata.normalize("NFC", text).lower())
            if len(w) > 1 and w not in STOP
        }
    )
    return " | ".join(words) if words else None


def folded_or_tsquery(question: str, extra: list[str] | None = None) -> str | None:
    """The same words without diacritics, for the folded branch."""
    words = sorted(
        {w for text in [question, *(extra or [])] for w in subject_words(text, True) if len(w) > 1}
    )
    return " | ".join(words) if words else None


def typed_without_marks(text: str) -> bool:
    """Whether a question was typed without diacritics: then its words are read folded. A
    question typed with them is read as written, since folding would make "bảo" (security) the
    "báo" (report) of another passage (DI-11, measured on ret-155)."""
    return fold(text) == unicodedata.normalize("NFC", text).lower()


# The other phrases one synonym brings into the keyword query, at most (retrieve.expand).
MAX_EXPANSION = 5


def expand(question: str, synonyms: list[tuple[str, tuple[str, str, str | None]]]) -> list[str]:
    """The other phrases of each target a phrase of the question names, at most MAX_EXPANSION.
    `synonyms` are (phrase, target) pairs; matched folded, on word boundaries. The api's
    search and the agent's retrieve both widen the keyword query here, so the two cannot
    drift apart again."""
    asked = f" {' '.join(WORD.findall(fold(question)))} "
    named = {
        target
        for phrase, target in synonyms
        if (norm := " ".join(WORD.findall(fold(phrase)))) and f" {norm} " in asked
    }
    out: list[str] = []
    for phrase, target in synonyms:
        norm = " ".join(WORD.findall(fold(phrase)))
        if target in named and f" {norm} " not in asked and phrase not in out:
            out.append(phrase)
        if len(out) >= MAX_EXPANSION:
            break
    return out


def overlap(question: str, text: str) -> float:
    """Share of the question's subject words the passage contains; a question typed without
    diacritics is compared folded."""
    folded = typed_without_marks(question)
    asked = set(subject_words(question, folded))
    if not asked:
        return 0.0
    return len(asked & set(subject_words(text, folded))) / len(asked)

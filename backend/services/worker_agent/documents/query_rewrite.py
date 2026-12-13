"""One retrieval sentence for a document question (RG-07).

The documents specialist is asked to write `search_documents.query` as a sentence that stands
on its own. When it still hands the raw follow-up ("Còn điều 5 thì sao?", "Nó áp dụng từ khi
nào?"), this joins that fragment to the subject of the previous user turn. A question that
pins a date or a place the heading is unlikely to repeat is shortened to the clause those
details hang on: one step back, not a second paraphrase.
"""

from __future__ import annotations

import re

# A follow-up that does not name its subject. "còn" opens one; a pronoun inside a short
# question does too.
_OPENING = re.compile(
    r"^(còn về|còn|vậy|thế|tiếp theo|nó|cái đó|cái này|điều đó|phần đó|tài liệu đó|văn bản đó)\b",
    re.IGNORECASE,
)
_PRONOUN = re.compile(
    r"\b(nó|cái đó|cái này|điều đó|phần đó|văn bản đó|tài liệu đó)\b",
    re.IGNORECASE,
)
_FRAME = re.compile(
    r"^(còn về|còn|vậy|thế|tiếp theo)\s+",
    re.IGNORECASE,
)
_TAIL = re.compile(r"\s*(thì sao|thế nào|như thế nào|ra sao)\??$", re.IGNORECASE)
_QUESTION_TAIL = re.compile(
    r"\s*(là gì|nói gì|là bao nhiêu|bao nhiêu|thế nào|như thế nào)\b.*$",
    re.IGNORECASE,
)
# A date or a trailing place: the words a heading usually does not repeat.
_DATE = re.compile(
    r"\b(?:ngày\s+)?\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b"
    r"|\bngày\s+\d{1,2}\b"
    r"|\btháng\s+\d{1,2}(?:\s+năm\s+\d{4})?\b"
    r"|\bnăm\s+\d{4}\b",
    re.IGNORECASE,
)
_PLACE = re.compile(r"\s+(?:tại|ở)\s+.+$", re.IGNORECASE)
_FROM = re.compile(r"\s+áp dụng từ\b.+$", re.IGNORECASE)
_USER = re.compile(r"^Người dùng:\s*(.+)$")


def retrieval_query(query: str, *, question: str, history: str) -> str:
    """The sentence `retrieve` should see.

    A query the specialist already rewrote (different from the question, and not itself a
    follow-up fragment) is kept. Otherwise a follow-up is resolved against the previous user
    turn, and a question that names a date or a place loses that tail."""
    text = " ".join((query or question).split())
    asked = " ".join(question.split())
    if not text:
        return asked
    if text != asked and not _is_follow_up(text):
        return text
    previous = _previous_user(history)
    if previous and _is_follow_up(text):
        return _resolve(previous, text)
    if _too_specific(text):
        return _step_back(text)
    return text


def _is_follow_up(text: str) -> bool:
    if _OPENING.match(text):
        return True
    words = text.split()
    return len(words) <= 8 and _PRONOUN.search(text) is not None


def _previous_user(history: str) -> str:
    found = ""
    for line in history.splitlines():
        match = _USER.match(line.strip())
        if match:
            found = " ".join(match.group(1).split())
    return found


def _subject(question: str) -> str:
    subject = _QUESTION_TAIL.sub("", question).strip(" ?.!")
    return subject or question.strip(" ?.!")


def _resolve(previous: str, follow_up: str) -> str:
    subject = _subject(previous)
    fragment = _TAIL.sub("", _FRAME.sub("", follow_up)).strip(" ?.!")
    fragment = _PRONOUN.sub(subject, fragment).strip()
    if not fragment or fragment.casefold() == subject.casefold():
        return subject
    if subject.casefold() in fragment.casefold():
        return fragment
    return f"{subject} {fragment}".strip()


def _too_specific(text: str) -> bool:
    return (
        _DATE.search(text) is not None
        or _PLACE.search(text) is not None
        or _FROM.search(text) is not None
    )


def _step_back(text: str) -> str:
    shortened = _FROM.sub("", text)
    shortened = _PLACE.sub("", shortened)
    shortened = _DATE.sub("", shortened)
    shortened = " ".join(shortened.split()).strip(" ,.;")
    if not shortened or shortened.casefold() == text.casefold():
        return text
    return shortened

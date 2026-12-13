"""What a person reads when two versions of a document are compared section by section."""

from __future__ import annotations

import pytest

from services.worker_agent.documents.changes import section_diff

pytestmark = [pytest.mark.unit]


def test_equal_sections_are_not_a_change() -> None:
    rows = [("Điều 1", "Giữ nguyên."), ("Điều 2", "Cũng vậy.")]
    assert section_diff(rows, rows) == []


def test_a_heading_can_be_added_removed_or_rewritten() -> None:
    before = [("Điều 1", "Bản cũ."), ("Điều 2", "Bỏ mục này.")]
    after = [("Điều 1", "Bản mới."), ("Điều 3", "Mục mới.")]
    assert section_diff(before, after) == [
        {
            "section": "Điều 1",
            "kind": "changed",
            "before": "Bản cũ.",
            "after": "Bản mới.",
        },
        {
            "section": "Điều 2",
            "kind": "removed",
            "before": "Bỏ mục này.",
            "after": "",
        },
        {
            "section": "Điều 3",
            "kind": "added",
            "before": "",
            "after": "Mục mới.",
        },
    ]


def test_chunks_of_one_heading_are_one_section() -> None:
    before = [("Điều 1", "Câu một."), ("Điều 1", "Câu hai.")]
    after = [("Điều 1", "Câu khác.")]
    assert section_diff(before, after) == [
        {
            "section": "Điều 1",
            "kind": "changed",
            "before": "Câu một.\nCâu hai.",
            "after": "Câu khác.",
        }
    ]

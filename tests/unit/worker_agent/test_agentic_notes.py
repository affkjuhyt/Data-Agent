"""The Data Space's business notes (worker_agent/agentic/notes.py): which notes a question reads
and how they reach the planner and the reporter."""

from __future__ import annotations

import datetime

import pytest

from services.worker_agent.agentic import notes, verify
from services.worker_agent.agentic.workspace import Workspace

pytestmark = pytest.mark.unit

NOW = datetime.datetime(2026, 12, 3, tzinfo=datetime.UTC)


def _n(content: str, kind: str = "domain_context", scope: str = "data_space") -> notes.Note:
    return notes.Note(kind, content, scope, NOW - datetime.timedelta(days=3))


def test_a_space_with_few_notes_reads_every_one_even_those_the_question_does_not_name() -> None:
    written = [
        _n("Mục tiêu doanh thu Internet năm 2013 là 15 triệu USD"),
        _n("Tháng 4 chi phí thường cao vì là tháng nộp thuế hằng năm"),
    ]
    assert notes.choose("Doanh thu 2013 thế nào?", written, NOW) == written


def test_past_the_limit_only_the_notes_sharing_words_with_the_question_are_read() -> None:
    target = _n("Mục tiêu doanh thu Internet năm 2013 là 15 triệu USD")
    layout = _n("Luôn trình bày bằng bảng", kind="preference")
    filler = [_n(f"Kho số {i} đóng cửa vào chủ nhật") for i in range(20)]
    chosen = notes.choose(
        "Doanh thu Internet 2013 đạt mục tiêu chưa?", [*filler, target, layout], NOW
    )
    assert target in chosen
    assert layout in chosen
    assert len(chosen) <= notes.CHOSEN
    assert not any(n in chosen for n in filler)


def test_the_block_says_whose_note_it_is_and_how_a_note_may_be_used() -> None:
    text = notes.render(
        [
            _n("Mùa cao điểm là tháng 11 và 12", kind="domain_context"),
            _n("Tôi quen xem bảng", kind="preference", scope="user"),
        ]
    )
    assert text.startswith("<business_notes>") and text.endswith("</business_notes>")
    assert "[bối cảnh] Mùa cao điểm là tháng 11 và 12" in text
    assert "[cách trình bày, của riêng người hỏi] Tôi quen xem bảng" in text
    assert "không tự tính" in text
    assert notes.render([]) == ""


def test_a_notes_own_target_may_be_written_but_not_a_number_computed_from_it() -> None:
    written = [_n("Mục tiêu reach mỗi bài là 100.000")]
    allowed = verify.allowed_numbers(
        "Bài viết tháng này đạt KPI chưa?", Workspace(), notes.texts(written)
    )
    assert "100.000" in allowed
    assert "87" not in allowed

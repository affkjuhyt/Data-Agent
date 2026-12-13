"""RG-07: one standalone retrieval sentence, not a second paraphrase."""

from __future__ import annotations

import pytest

from services.worker_agent.documents.query_rewrite import retrieval_query

pytestmark = [pytest.mark.unit]

HISTORY = "Người dùng: Lãi suất cho vay doanh nghiệp là gì?\nTrả lời: 8,5%/năm [1]."


def test_a_follow_up_takes_the_previous_subject() -> None:
    assert (
        retrieval_query("Còn điều 5 thì sao?", question="Còn điều 5 thì sao?", history=HISTORY)
        == "Lãi suất cho vay doanh nghiệp điều 5"
    )


def test_a_pronoun_is_replaced() -> None:
    assert (
        retrieval_query(
            "Nó áp dụng từ khi nào?",
            question="Nó áp dụng từ khi nào?",
            history=HISTORY,
        )
        == "Lãi suất cho vay doanh nghiệp áp dụng từ khi nào"
    )


def test_a_specialist_sentence_is_kept() -> None:
    written = "Điều kiện giải ngân của hợp đồng tín dụng"
    assert retrieval_query(written, question="thế còn giải ngân?", history=HISTORY) == written


def test_a_date_and_a_place_step_back_one_clause() -> None:
    asked = "Lãi suất cho vay tại Hà Nội năm 2024 là bao nhiêu?"
    assert retrieval_query(asked, question=asked, history="") == "Lãi suất cho vay"

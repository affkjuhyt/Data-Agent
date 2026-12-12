"""The business glossary as the planner reads it (agentic/glossary.py): the terms the question
names first, each meaning listed, and which reading holds (the asker's, the default, or none, when
the planner asks back: prompts.PLANNER rule 9)."""

from __future__ import annotations

import pytest

from services.worker_agent.agentic import glossary
from services.worker_agent.agentic.glossary import Term

pytestmark = pytest.mark.unit

VALID = Term(
    term="hợp lệ",
    term_norm="hop le",
    definition="Không có một định nghĩa chung.",
    meanings=("Quãng đường lớn hơn 0 — trip_distance > 0", "Tổng tiền không âm"),
)
CASH = Term(term="tip tiền mặt", term_norm="tip tien mat", definition="Không được ghi.")


def test_a_term_the_question_names_comes_first_with_its_meanings_and_no_default() -> None:
    block = glossary.render("Có bao nhiêu chuyến HỢP LỆ?", [CASH, VALID])
    lines = block.splitlines()
    assert lines[0] == "<glossary>" and lines[-1] == "</glossary>"
    assert lines[1].startswith("- hợp lệ (câu hỏi dùng thuật ngữ này): Không có một định nghĩa")
    assert "1) Quãng đường lớn hơn 0 — trip_distance > 0; 2) Tổng tiền không âm" in lines[1]
    assert lines[1].endswith("[không có nghĩa mặc định]")
    assert lines[2] == "- tip tiền mặt: Không được ghi."


def test_the_asker_s_choice_stands_over_the_default() -> None:
    chosen = Term(**{**VALID.__dict__, "default": 0, "chosen": 1})
    assert "[người hỏi đã chọn nghĩa 2]" in glossary.render("x", [chosen])
    default = Term(**{**VALID.__dict__, "default": 0})
    assert "[mặc định nghĩa 1]" in glossary.render("x", [default])


def test_a_term_is_named_by_whole_words_only() -> None:
    assert glossary.named("chuyến hợp lệ tháng 1", [VALID]) == [VALID]
    assert glossary.named("hợp lệ hoá", [VALID]) == [VALID]
    assert glossary.named("hợp lệnh", [VALID]) == []
    assert glossary.render("x", []) == ""


def test_a_meaning_reads_whichever_keys_its_route_wrote() -> None:
    assert (
        glossary.meaning_text({"label": "Internet", "note": "Theo nhóm"}) == "Internet — Theo nhóm"
    )
    assert glossary.meaning_text({"label": "a", "expression": "x > 0"}) == "a — x > 0"
    assert (
        glossary.meaning_text({"target_kind": "value", "target_id": "1", "target_value": "USA"})
        == "USA — value"
    )
    assert glossary.meaning_text(None) == ""


NPL = Term(
    term="nợ xấu",
    term_norm="no xau",
    definition="Nợ có khả năng mất vốn.",
    meanings=("Nhóm 3 đến 5 — group_code >= 3", "Nhóm 2 đến 5 — group_code >= 2"),
    default=0,
)


@pytest.mark.req("AC-07-09-01")
def test_the_default_meaning_of_a_term_is_read_and_shown_as_a_chip() -> None:
    # The planner is told to read it with the default (rule 9)...
    assert "[mặc định nghĩa 1]" in glossary.render("Nợ xấu tháng 9/2026?", [NPL])
    # ...and the plan says so: one chip naming the meaning used.
    assert glossary.readings("Nợ xấu tháng 9/2026?", [NPL]) == [
        {
            "kind": "term",
            "label": "nợ xấu: Nhóm 3 đến 5 — group_code >= 3",
            "value": "Nhóm 3 đến 5 — group_code >= 3",
            "source": "default",
        }
    ]
    # The asker's own choice is the chip's, said as theirs; no default and no choice: no chip
    # (the planner asks back instead).
    chosen = Term(**{**NPL.__dict__, "chosen": 1})
    assert glossary.readings("nợ xấu", [chosen])[0]["source"] == "chosen"
    assert glossary.readings("chuyến hợp lệ", [VALID]) == []
    assert glossary.readings("dư nợ", [NPL]) == []

"""DA-15: a passage of a recording is cited by the moment it was said, not its stored page."""

from __future__ import annotations

import types

import pytest

from services.worker_agent.agentic.tools import documents

pytestmark = [pytest.mark.unit, pytest.mark.req("DA-15")]


def _passage(start: int | None, end: int | None) -> object:
    return types.SimpleNamespace(page_from=3, time_from_ms=start, time_to_ms=end)


def test_a_recording_is_cited_by_its_moment_a_document_by_its_page() -> None:
    assert documents._where(_passage(725_000, 820_400)) == {"at": "12:05-13:40"}
    assert documents._where(_passage(3_725_000, 3_790_000)) == {"at": "1:02:05-1:03:10"}
    assert documents._where(_passage(None, None)) == {"page": 3}
    # A passage read before times existed carries none.
    assert documents._where(types.SimpleNamespace(page_from=1)) == {"page": 1}


def test_a_number_quoted_verbatim_from_its_passage_may_be_written_where_it_is_cited() -> None:
    """A meeting's "thêm 15%" quoted from the transcript was dropped as untraced and the answer
    refused (DS-AW, 13/12/2026): a figure of a quote found in its passage is the document's, in a
    sentence that cites that passage and in no other (security review)."""
    from services.worker_agent.agentic import verify

    shown = {
        1: "Về kế hoạch, Ban giám đốc quyết định tăng ngân sách quảng cáo cho châu Âu thêm 15%."
    }
    quoted = verify.quoted_numbers([(1, "tăng ngân sách quảng cáo cho châu Âu thêm 15%")], shown)
    assert quoted == {1: {"15"}}
    # A quote the passage does not hold, or of a passage never found, backs no number.
    assert verify.quoted_numbers([(1, "thêm 40% cho Bắc Mỹ năm 2015")], shown) == {}
    assert verify.quoted_numbers([(2, "thêm 15%")], shown) == {}
    cited = verify.fill(
        "Ban giám đốc tăng ngân sách quảng cáo châu Âu thêm 15% [1].", {}, set(), quoted
    )
    assert "15%" in cited.text and cited.dropped == 0
    # The same figure in a sentence that cites nothing traces to nothing.
    bare = verify.fill("Doanh thu tăng 15%.", {}, set(), quoted)
    assert bare.dropped == 1 and not bare.text.strip()

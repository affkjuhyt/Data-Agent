"""The server's trust code (AE-04): every sentence the worker writes maps to one code, and an
answer is only as trusted as its weakest figure or block."""

from __future__ import annotations

import pytest

from libs.contracts.v1 import TrustCode
from libs.contracts.v1.trust import LABELS, code_of, trust
from services.worker_agent.agentic.workspace import FORECAST_LABEL, TRUST_LABEL

pytestmark = pytest.mark.unit

# The sentences of the rule path's answers (deleted in wave 2, 25/11/2026): stored answers still
# carry them, so they keep their code.
STANDARD = "Theo chỉ số chuẩn"
NOT_STANDARD = "chưa có định nghĩa chuẩn"
OUT_OF_SCOPE = "Ngoài phạm vi data product, không có biên nhận"
TRUST = "Khám phá (truy vấn do mô hình viết)"
TRUST_VERIFIED = TRUST_LABEL["verified"]


def test_every_sentence_the_worker_writes_has_one_code() -> None:
    sentences = [
        STANDARD,
        NOT_STANDARD,
        OUT_OF_SCOPE,
        TRUST,
        FORECAST_LABEL,
        *TRUST_LABEL.values(),
    ]
    assert set(sentences) == set(LABELS)
    assert code_of(STANDARD) is TrustCode.GOVERNED
    assert code_of(TRUST_VERIFIED) is TrustCode.VERIFIED
    assert code_of(TRUST) is TrustCode.EXPLORATORY
    assert code_of(TRUST_LABEL["document"]) is TrustCode.DOCUMENT
    assert code_of(FORECAST_LABEL) is TrustCode.EXPLORATORY
    assert code_of("") is None
    assert code_of("một câu lạ") is None


def test_one_exploratory_number_makes_the_answer_exploratory() -> None:
    code, envelope = trust(
        "agentic",
        "data",
        figures=[
            {"key": "doanh_thu", "trust": STANDARD, "display_state": "shown"},
            {"key": "ty_le", "trust": TRUST, "display_state": "shown"},
        ],
        blocks=[{"trust_label": TRUST_LABEL["certified"]}],
        stopped="budget",
    )
    assert code is TrustCode.EXPLORATORY
    assert envelope == {
        "version": 1,
        "path": "agentic",
        "trust_code": "EXPLORATORY",
        "figures": {"doanh_thu": "GOVERNED", "ty_le": "EXPLORATORY"},
        "blocks": ["GOVERNED"],
        "stopped": "budget",
    }


def test_a_share_of_a_governed_figure_is_derived() -> None:
    code, _ = trust(
        "governed",
        "data",
        figures=[{"trust": STANDARD, "source": {"expr": "a / b"}, "display_state": "shown"}],
    )
    assert code is TrustCode.DERIVED


def test_a_share_of_an_exploratory_figure_stays_exploratory() -> None:
    code, _ = trust(
        "explore",
        "data",
        figures=[{"trust": TRUST, "source": {"expr": "a / b"}}],
    )
    assert code is TrustCode.EXPLORATORY


def test_a_masked_figure_is_insufficient() -> None:
    code, envelope = trust(
        "governed",
        "data",
        figures=[{"key": "npl", "trust": STANDARD, "display_state": "masked"}],
    )
    assert code is TrustCode.INSUFFICIENT
    assert envelope["figures"] == {"npl": "INSUFFICIENT"}


def test_a_refusal_is_insufficient_even_when_a_figure_is_governed() -> None:
    code, _ = trust("governed", "refusal", figures=[{"trust": STANDARD}])
    assert code is TrustCode.INSUFFICIENT


def test_a_document_answer_needs_a_citation() -> None:
    cited, _ = trust("document", "document", cited=True)
    bare, _ = trust("document", "document", cited=False)
    assert cited is TrustCode.DOCUMENT
    assert bare is TrustCode.INSUFFICIENT


# AE-21: a table read with a quality warning caps the answer, whatever its figures say.


@pytest.mark.req("AE-21")
def test_a_quality_warning_caps_a_governed_answer_at_exploratory() -> None:
    figures = [{"key": "F1", "value": "10", "trust": STANDARD}]
    code, envelope = trust(
        "governed",
        "data",
        figures=figures,
        ceiling=TrustCode.EXPLORATORY,
        why=["Dư nợ"],
    )
    assert code is TrustCode.EXPLORATORY
    assert envelope["ceiling"] == {"trust_code": "EXPLORATORY", "why": ["Dư nợ"]}
    # The figure's own code stays what its source says; the answer is capped.
    assert envelope["figures"] == {"F1": "GOVERNED"}
    assert trust("governed", "data", figures=figures)[0] is TrustCode.GOVERNED


@pytest.mark.req("AE-21")
def test_a_ceiling_never_raises_an_answer() -> None:
    document = [{"key": "F1", "value": "10", "trust": TRUST_LABEL["document"]}]
    code, _ = trust("agentic", "data", figures=document, ceiling=TrustCode.EXPLORATORY)
    assert code is TrustCode.DOCUMENT
    # Nothing to cap: a refusal stays insufficient.
    assert trust("governed", "refusal", ceiling=TrustCode.EXPLORATORY)[0] is TrustCode.INSUFFICIENT


@pytest.mark.req("AE-21")
def test_a_verified_answer_over_a_warned_table_is_exploratory() -> None:
    figures = [{"key": "F1", "value": "10", "trust": TRUST_VERIFIED}]
    assert trust("verified", "data", figures=figures)[0] is TrustCode.VERIFIED
    capped, envelope = trust(
        "verified", "data", figures=figures, ceiling=TrustCode.EXPLORATORY, why=["Khoản vay"]
    )
    assert capped is TrustCode.EXPLORATORY and envelope["ceiling"]["why"] == ["Khoản vay"]

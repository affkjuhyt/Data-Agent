"""The object a proposal is about: the page that lists its pending requests."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from services.worker_agent.proposals import subject_of

pytestmark = [pytest.mark.unit]

TARGET = uuid.UUID(int=1)
OBJECT = uuid.UUID(int=2)


@pytest.mark.parametrize(
    ("kind", "diff", "expected"),
    [
        ("metric_change", {"metric_id": str(OBJECT)}, ("metric", OBJECT)),
        ("schema_change", {}, ("dataset", TARGET)),
        ("data_dictionary", {}, ("dataset", TARGET)),
        ("data_product", {}, ("data_product", TARGET)),
        ("document_validity", {}, ("document", TARGET)),
        ("knowledge_page", {"page_id": str(OBJECT)}, ("knowledge_page", OBJECT)),
        ("skill_publish", {"skill_id": str(OBJECT)}, ("skill", OBJECT)),
        ("pipeline_steps", {}, ("pipeline", TARGET)),
        ("forecast_model", {"model_id": str(OBJECT)}, ("forecast_model", OBJECT)),
    ],
)
def test_a_proposal_of_an_object_names_it(
    kind: str, diff: dict[str, Any], expected: tuple[str, uuid.UUID]
) -> None:
    assert subject_of(kind, TARGET, diff) == expected


@pytest.mark.parametrize(
    "kind",
    [
        "synonym",
        "relationship",
        "example",
        "glossary",
        "source_authority",
        "writeback",
        "feedback_fix",
    ],
)
def test_a_proposal_with_no_page_has_no_subject(kind: str) -> None:
    assert subject_of(kind, TARGET, {"metric_id": str(OBJECT)}) is None


@pytest.mark.parametrize("kind", ["metric_change", "knowledge_page", "forecast_model"])
def test_a_proposal_whose_object_id_is_missing_or_malformed_has_no_subject(kind: str) -> None:
    assert subject_of(kind, TARGET, {}) is None
    assert subject_of(kind, TARGET, {"metric_id": "x", "page_id": "x", "model_id": "x"}) is None

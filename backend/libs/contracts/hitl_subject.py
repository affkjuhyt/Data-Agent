"""The objects a pending human request can be about: each has a page that takes its id in the URL."""

from __future__ import annotations

from typing import Literal

SubjectKind = Literal[
    "agent_run",
    "metric",
    "dataset",
    "data_product",
    "document",
    "knowledge_page",
    "skill",
    "pipeline",
    "forecast_model",
    "period_close",
    "source",
    "report_schedule",
    "agent",
]

SUBJECT_KINDS: tuple[str, ...] = (
    "agent_run",
    "metric",
    "dataset",
    "data_product",
    "document",
    "knowledge_page",
    "skill",
    "pipeline",
    "forecast_model",
    "period_close",
    "source",
    "report_schedule",
    "agent",
)

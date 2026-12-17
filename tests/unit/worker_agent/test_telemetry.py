"""ADR-40: the worker traces its model calls over OTLP only when an endpoint is set, and never with
the prompt or the answer in a span (BR-193). Each case runs in its own interpreter: the tracer
provider and pydantic-ai's instrumentation are process-wide."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

pytestmark = [pytest.mark.unit]

PROBE = """
import json
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from pydantic_ai import Agent
from services.worker_agent import telemetry
on = telemetry.setup()
settings = Agent._instrument_default
print(json.dumps({
    "on": on,
    "sdk": isinstance(trace.get_tracer_provider(), TracerProvider),
    "content": getattr(settings, "include_content", None),
}))
"""


def _probe(env: dict[str, str]) -> dict[str, object]:
    import json

    base = {k: v for k, v in os.environ.items() if not k.startswith("OTEL_")}
    done = subprocess.run(
        [sys.executable, "-c", PROBE],
        # The suite's own import paths: CI runs it from a checkout, not an image with PYTHONPATH.
        env={**base, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p), **env},
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return json.loads(done.stdout.strip().splitlines()[-1])  # type: ignore[no-any-return]


def test_nothing_is_traced_without_an_endpoint() -> None:
    assert _probe({}) == {"on": False, "sdk": False, "content": None}
    disabled = {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:9", "OTEL_SDK_DISABLED": "true"}
    assert _probe(disabled)["on"] is False


def test_with_an_endpoint_model_calls_are_traced_without_their_content() -> None:
    found = _probe({"OTEL_EXPORTER_OTLP_ENDPOINT": "http://127.0.0.1:9"})
    assert found == {"on": True, "sdk": True, "content": False}

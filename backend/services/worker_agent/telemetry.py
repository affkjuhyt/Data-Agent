"""Traces of the worker's model calls over OpenTelemetry, off unless an OTLP endpoint is set.

ADR-40 carries traces in OTLP; what receives them (Tempo for the request path, Langfuse for LLM
calls) is a deploy decision, and the local cluster runs neither (enable_langfuse is false, the VM
has 6 GB). With OTEL_EXPORTER_OTLP_ENDPOINT set, every pydantic-ai agent emits a span per run and
per model request, with token usage and timing but never the prompt or the answer
(include_content=False): a private question's text is kept out of every store (BR-193), and the
turn's own trace (turn_trace.py, agent_run/agent_step) stays the product's record.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)


def setup() -> bool:
    """Install the tracer provider and instrument pydantic-ai; False (nothing installed) without an
    endpoint or with OTEL_SDK_DISABLED."""
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return False
    if os.environ.get("OTEL_SDK_DISABLED", "").strip().lower() == "true":
        return False
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from pydantic_ai import Agent
    from pydantic_ai.models.instrumented import InstrumentationSettings

    provider = TracerProvider(
        resource=Resource.create(
            {"service.name": os.environ.get("OTEL_SERVICE_NAME", "worker-agent")}
        )
    )
    # The exporter reads the endpoint, headers and timeout from the standard OTEL_EXPORTER_OTLP_*
    # variables, so a collector or Langfuse's /api/public/otel is chosen in the manifest alone.
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    Agent.instrument_all(
        InstrumentationSettings(
            tracer_provider=provider, include_content=False, include_binary_content=False
        )
    )
    log.info("worker-agent | model calls traced over OTLP")
    return True

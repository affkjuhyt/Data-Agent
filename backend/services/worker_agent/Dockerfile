# syntax=docker/dockerfile:1
# The `worker-agent` block of ADR-28. Python 3.12 per ADR-29. Build context is the repo root.
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app
WORKDIR /app
# Before any COPY: a code change then reuses this layer instead of rerunning it.
RUN addgroup --system app && adduser --system --ingroup app app
COPY backend/services/worker_agent/requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.txt
# The V3 ORM and the wire contracts (Plan IR, coded refusals) are the only libs it needs.
COPY backend/libs/__init__.py ./libs/__init__.py
COPY backend/libs/dataagent_db/ ./libs/dataagent_db/
COPY backend/libs/metrics/ ./libs/metrics/
COPY backend/libs/sql_guard/ ./libs/sql_guard/
COPY backend/libs/quality_vocab/ ./libs/quality_vocab/
COPY backend/libs/cron/ ./libs/cron/
COPY backend/libs/clock/ ./libs/clock/
COPY backend/libs/language/ ./libs/language/
COPY backend/libs/shared/ ./libs/shared/
# DI-10: what a document file is, by its content (magic, zip directory), then its name.
COPY backend/libs/document_intake/ ./libs/document_intake/
COPY backend/libs/forecast_release/ ./libs/forecast_release/
COPY backend/libs/tabular/ ./libs/tabular/
COPY backend/libs/source_drivers/ ./libs/source_drivers/
COPY backend/libs/code_sandbox/ ./libs/code_sandbox/
COPY backend/libs/pii/ ./libs/pii/
COPY backend/libs/rest_source/ ./libs/rest_source/
# Only the client and the shapes are imported here; statsforecast stays in the ml-forecast image.
COPY backend/libs/forecast_fit/ ./libs/forecast_fit/
COPY backend/libs/contracts/ ./libs/contracts/
COPY backend/libs/openbao/ ./libs/openbao/
COPY backend/libs/vectors/ ./libs/vectors/
COPY backend/libs/mart_model/ ./libs/mart_model/
COPY backend/libs/metric_tree/ ./libs/metric_tree/
COPY backend/libs/snapshot/ ./libs/snapshot/
COPY backend/libs/calibration/ ./libs/calibration/
COPY backend/services/__init__.py ./services/__init__.py
COPY backend/services/worker_agent/ ./services/worker_agent/
USER app

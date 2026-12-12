# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app
WORKDIR /app
# Before any COPY: a code change then reuses this layer instead of rerunning it.
RUN addgroup --system app && adduser --system --ingroup app app
COPY backend/services/worker_ingest/requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.txt
COPY backend/libs/__init__.py ./libs/__init__.py
COPY backend/libs/dataagent_db/ ./libs/dataagent_db/
COPY backend/libs/metrics/ ./libs/metrics/
COPY backend/libs/tabular/ ./libs/tabular/
COPY backend/libs/language/ ./libs/language/
COPY backend/libs/source_drivers/ ./libs/source_drivers/
COPY backend/libs/pii/ ./libs/pii/
COPY backend/libs/rest_source/ ./libs/rest_source/
COPY backend/libs/openbao/ ./libs/openbao/
COPY backend/libs/snapshot/ ./libs/snapshot/
COPY backend/services/__init__.py ./services/__init__.py
COPY backend/services/worker_ingest/ ./services/worker_ingest/
USER app

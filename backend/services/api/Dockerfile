# syntax=docker/dockerfile:1
# The `api` block of ADR-28. Python 3.12 per ADR-29. Build context is the repo root.
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app
WORKDIR /app
# Before any COPY: a code change then reuses this layer instead of rerunning it.
RUN addgroup --system app && adduser --system --ingroup app app
COPY backend/services/api/requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip pip install -r requirements.txt
# /app mirrors backend/: `libs.*` and `services.api.*` resolve as root packages.
# Only the V3 ORM from libs/: the legacy libs carry dependencies the api never uses.
COPY backend/libs/__init__.py ./libs/__init__.py
COPY backend/libs/dataagent_db/ ./libs/dataagent_db/
COPY backend/libs/metrics/ ./libs/metrics/
COPY backend/libs/sql_guard/ ./libs/sql_guard/
COPY backend/libs/quality_vocab/ ./libs/quality_vocab/
COPY backend/libs/cron/ ./libs/cron/
COPY backend/libs/tabular/ ./libs/tabular/
COPY backend/libs/pii/ ./libs/pii/
COPY backend/libs/language/ ./libs/language/
# Document search probes TEI /embed_sparse through the same client worker-document writes with.
COPY backend/libs/shared/__init__.py ./libs/shared/__init__.py
COPY backend/libs/shared/embeddings.py ./libs/shared/embeddings.py
# DI-10: what a document file is, by its content (magic, zip directory), then its name.
COPY backend/libs/document_intake/ ./libs/document_intake/
# The shared wire shapes: TrustCode and the answer's trust rule (AE-06) the answers are served with.
COPY backend/libs/contracts/ ./libs/contracts/
# DF-12: the driver registry (connector cards, kinds); the drivers load lazily, none is used here.
COPY backend/libs/source_drivers/ ./libs/source_drivers/
COPY backend/libs/openbao/ ./libs/openbao/
COPY backend/libs/vectors/ ./libs/vectors/
COPY backend/libs/forecast_release/ ./libs/forecast_release/
COPY backend/libs/mart_model/ ./libs/mart_model/
COPY backend/libs/metric_tree/ ./libs/metric_tree/
# A skill's step limits (skill/schemas.py) are the sandbox's own (code_sandbox.local.SKILL_LIMITS).
COPY backend/libs/code_sandbox/ ./libs/code_sandbox/
COPY backend/services/__init__.py ./services/__init__.py
COPY backend/services/api/ ./services/api/
USER app

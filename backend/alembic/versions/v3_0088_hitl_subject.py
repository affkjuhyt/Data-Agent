"""inbox.hitl_request records the object it is about (subject_kind, subject_id).

The page of each object lists its open requests, so the request has to say which object that is.
The requests open now get their subject from the same rules the creators apply from here on
(spec 2026-12-19-needs-you-to-object-pages §2): the request's source_ref or context, and for an
approve_proposal the proposal row. A request whose proposal or context key is gone keeps both
columns null (it stays in the bell); closed requests are left alone.

Idempotent: a fresh install's baseline already has the columns, constraints and index, and
the constraints are named as PostgreSQL names the baseline's.

Revision ID: v3_0088
Revises: v3_0087
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0088"
down_revision = "v3_0087"
branch_labels = None
depends_on = None

SUBJECT_KINDS = (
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

SCHEMA = f"""
SET LOCAL ROLE da_owner;
ALTER TABLE inbox.hitl_request
  ADD COLUMN IF NOT EXISTS subject_kind text,
  ADD COLUMN IF NOT EXISTS subject_id uuid;
COMMENT ON COLUMN inbox.hitl_request.subject_kind IS 'Loại đối tượng của yêu cầu (trang hiện nó); rỗng khi không có trang đối tượng';
COMMENT ON COLUMN inbox.hitl_request.subject_id IS 'logic → bảng của đối tượng theo subject_kind';
ALTER TABLE inbox.hitl_request
  DROP CONSTRAINT IF EXISTS hitl_request_subject_kind_check,
  DROP CONSTRAINT IF EXISTS hitl_request_check2;
ALTER TABLE inbox.hitl_request
  ADD CONSTRAINT hitl_request_subject_kind_check
    CHECK (subject_kind IN ({",".join(f"'{kind}'" for kind in SUBJECT_KINDS)})),
  ADD CONSTRAINT hitl_request_check2 CHECK ((subject_kind IS NULL) = (subject_id IS NULL));
CREATE INDEX IF NOT EXISTS hitl_request_subject_kind_subject_id_status_idx
  ON inbox.hitl_request (subject_kind, subject_id, status) WHERE status = 'open';
RESET ROLE;
"""

UUID_PATTERN = "'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'"
LIVE = "h.status IN ('open','reassigned') AND h.subject_kind IS NULL"

# (request kind, extra condition, subject kind, where its id is)
FROM_REQUEST = (
    ("checkpoint", "TRUE", "agent_run", "h.source_ref::text"),
    ("budget", "TRUE", "agent_run", "h.source_ref::text"),
    ("period_exception", "TRUE", "period_close", "h.context->>'period_close_id'"),
    ("schema_drift", "h.source_service = 'acquire'", "source", "h.context->>'source_id'"),
    ("report_publish", "TRUE", "report_schedule", "h.context->>'report_schedule_id'"),
    ("knowledge_finding", "TRUE", "knowledge_page", "h.context->>'page_id'"),
    ("data_review", "h.source_service = 'ingest'", "dataset", "h.context->>'dataset_id'"),
    ("clarification", "h.source_service = 'task'", "agent", "h.context->>'agent_id'"),
)

# (proposal kind, subject kind, where its id is)
FROM_PROPOSAL = (
    ("metric_change", "metric", "p.diff->>'metric_id'"),
    ("data_dictionary", "dataset", "p.target_ref::text"),
    ("schema_change", "dataset", "p.target_ref::text"),
    ("data_product", "data_product", "p.target_ref::text"),
    ("document_validity", "document", "p.target_ref::text"),
    ("skill_publish", "skill", "p.diff->>'skill_id'"),
    ("pipeline_steps", "pipeline", "p.target_ref::text"),
)

# These proposals' target_ref is a version; the page or model it belongs to is the subject.
# (proposal kind, subject kind, version table, the version's column holding the subject)
FROM_VERSION = (
    ("knowledge_page", "knowledge_page", "context.knowledge_page_version", "page_id"),
    ("forecast_model", "forecast_model", "forecast.model_version", "model_id"),
)


def backfill_statements() -> list[str]:
    statements = [
        f"""
UPDATE inbox.hitl_request h SET subject_kind = '{subject}', subject_id = ({expr})::uuid
 WHERE {LIVE} AND h.kind = '{kind}' AND {condition}
   AND ({expr}) ~ {UUID_PATTERN}
"""
        for kind, condition, subject, expr in FROM_REQUEST
    ]
    statements += [
        f"""
UPDATE inbox.hitl_request h SET subject_kind = '{subject}', subject_id = ({expr})::uuid
  FROM inbox.proposal p
 WHERE {LIVE} AND h.kind = 'approve_proposal' AND p.kind = '{kind}'
   AND p.id = h.source_ref AND p.org_id = h.org_id AND ({expr}) ~ {UUID_PATTERN}
"""
        for kind, subject, expr in FROM_PROPOSAL
    ]
    statements += [
        f"""
UPDATE inbox.hitl_request h SET subject_kind = '{subject}', subject_id = v.{column}
  FROM inbox.proposal p
  JOIN {table} v ON v.id = p.target_ref AND v.org_id = p.org_id
 WHERE {LIVE} AND h.kind = 'approve_proposal' AND p.kind = '{kind}'
   AND p.id = h.source_ref AND p.org_id = h.org_id
"""
        for kind, subject, table, column in FROM_VERSION
    ]
    return statements


def upgrade() -> None:
    op.execute(sa.text(SCHEMA))
    op.execute("SET LOCAL ROLE da_owner")
    for statement in backfill_statements():
        op.execute(sa.text(statement))
    op.execute("RESET ROLE")


DOWN = """
SET LOCAL ROLE da_owner;
DROP INDEX IF EXISTS inbox.hitl_request_subject_kind_subject_id_status_idx;
ALTER TABLE inbox.hitl_request
  DROP CONSTRAINT IF EXISTS hitl_request_check2,
  DROP CONSTRAINT IF EXISTS hitl_request_subject_kind_check,
  DROP COLUMN IF EXISTS subject_kind,
  DROP COLUMN IF EXISTS subject_id;
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

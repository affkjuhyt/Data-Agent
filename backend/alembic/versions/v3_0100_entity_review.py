"""A semantic entity is created, edited and retired through review (UI-30).

context.semantic_entity gains check_result (the last key and table check, written by the worker when
a proposal is evaluated) and pending_change (the change waiting for a decision, set by the api in the
transaction that emits the event, cleared when the proposal is decided). inbox.proposal.kind and
inbox.hitl_request.subject_kind gain `entity`. No rows are written.

Idempotent: a fresh install's baseline already has the columns and the kinds.

Revision ID: v3_0100
Revises: v3_0099
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0100"
down_revision = "v3_0099"
branch_labels = None
depends_on = None

# A migration stays frozen: the lists are copied from the contract and the generated DDL, not imported.
PROPOSAL_KINDS = (
    "metric_change",
    "synonym",
    "relationship",
    "example",
    "glossary",
    "schema_change",
    "skill_publish",
    "source_authority",
    "writeback",
    "document_validity",
    "feedback_fix",
    "knowledge_page",
    "data_product",
    "forecast_model",
    "pipeline_steps",
    "measure_additivity",
    "data_dictionary",
    "entity",
)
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
    "feedback",
    "entity",
)


def _in_list(kinds: tuple[str, ...]) -> str:
    return ",".join(f"'{kind}'" for kind in kinds)


def _checks(proposal_kinds: tuple[str, ...], subject_kinds: tuple[str, ...]) -> str:
    return f"""
ALTER TABLE inbox.proposal DROP CONSTRAINT IF EXISTS proposal_kind_check;
ALTER TABLE inbox.proposal ADD CONSTRAINT proposal_kind_check
  CHECK (kind IN ({_in_list(proposal_kinds)}));
ALTER TABLE inbox.hitl_request DROP CONSTRAINT IF EXISTS hitl_request_subject_kind_check;
ALTER TABLE inbox.hitl_request ADD CONSTRAINT hitl_request_subject_kind_check
  CHECK (subject_kind IN ({_in_list(subject_kinds)}));
"""


UP = f"""
SET LOCAL ROLE da_owner;
ALTER TABLE context.semantic_entity ADD COLUMN IF NOT EXISTS check_result jsonb;
ALTER TABLE context.semantic_entity ADD COLUMN IF NOT EXISTS pending_change jsonb;
COMMENT ON COLUMN context.semantic_entity.check_result IS
  'kết quả kiểm khoá và bảng lần gửi duyệt gần nhất: passed, reason, checked_at; null khi chưa kiểm';
COMMENT ON COLUMN context.semantic_entity.pending_change IS
  'thay đổi đang chờ duyệt: action, fields, requested_by, requested_at, request_id, proposal_id; null khi không có';
{_checks(PROPOSAL_KINDS, SUBJECT_KINDS)}
RESET ROLE;
"""

# A proposal or request of the new kind must be gone first, or the CHECK refuses.
DOWN = f"""
SET LOCAL ROLE da_owner;
ALTER TABLE context.semantic_entity DROP COLUMN IF EXISTS pending_change;
ALTER TABLE context.semantic_entity DROP COLUMN IF EXISTS check_result;
{_checks(PROPOSAL_KINDS[:-1], SUBJECT_KINDS[:-1])}
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text(DOWN))

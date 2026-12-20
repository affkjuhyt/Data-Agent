"""qa.feedback keeps one current vote per person per answer; a feedback can be an inbox request subject.

A reader changing a vote supersedes the old one (spec 2026-12-20 quick feedback): status gains
`superseded`, and a partial unique index allows one open up/down row per (answer, person). A vote
in review or decided is never superseded: a feedback that opened a review still pending in the
inbox is put in review first, then open votes already duplicated keep the newest and are marked
superseded before the index is built. Downgrade leaves those in review (a status it knows).
`feedback` joins the kinds of inbox.hitl_request.subject_kind.

Idempotent: a fresh install's baseline already has the status, the index and the subject kind.

Revision ID: v3_0097
Revises: v3_0096
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0097"
down_revision = "v3_0096"
branch_labels = None
depends_on = None

# A migration stays frozen: the list is copied from libs/contracts/hitl_subject.py, not imported.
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
)


def _subject_check(kinds: tuple[str, ...]) -> str:
    quoted = ",".join(f"'{kind}'" for kind in kinds)
    return f"CHECK (subject_kind IN ({quoted}))"


UP = f"""
SET LOCAL ROLE da_owner;
ALTER TABLE qa.feedback DROP CONSTRAINT IF EXISTS feedback_status_check;
ALTER TABLE qa.feedback ADD CONSTRAINT feedback_status_check
  CHECK (status IN ('open','in_review','confirmed','rejected','superseded'));
COMMENT ON COLUMN qa.feedback.status IS 'open, in_review, confirmed, rejected, superseded (phiếu bị lá phiếu mới của cùng người thay)';
UPDATE qa.feedback f SET status = 'in_review'
 WHERE f.rating IN ('down','wrong') AND f.status = 'open'
   AND EXISTS (
     SELECT 1 FROM inbox.hitl_request r
      WHERE r.source_ref = f.id AND r.source_service = 'qa' AND r.kind = 'data_review'
        AND r.status IN ('open','reassigned'));
UPDATE qa.feedback f SET status = 'superseded'
 WHERE f.rating IN ('up','down') AND f.status = 'open'
   AND EXISTS (
     SELECT 1 FROM qa.feedback n
      WHERE n.answer_id = f.answer_id AND n.user_id = f.user_id
        AND n.rating IN ('up','down') AND n.status = 'open'
        AND (n.created_at, n.id) > (f.created_at, f.id));
CREATE UNIQUE INDEX IF NOT EXISTS feedback_answer_id_user_id_idx ON qa.feedback (answer_id, user_id)
  WHERE rating IN ('up','down') AND status = 'open';
ALTER TABLE inbox.hitl_request DROP CONSTRAINT IF EXISTS hitl_request_subject_kind_check;
ALTER TABLE inbox.hitl_request ADD CONSTRAINT hitl_request_subject_kind_check
  {_subject_check(SUBJECT_KINDS)};
RESET ROLE;
"""

DOWN = f"""
SET LOCAL ROLE da_owner;
DROP INDEX IF EXISTS qa.feedback_answer_id_user_id_idx;
UPDATE qa.feedback SET status = 'open' WHERE status = 'superseded';
ALTER TABLE qa.feedback DROP CONSTRAINT IF EXISTS feedback_status_check;
ALTER TABLE qa.feedback ADD CONSTRAINT feedback_status_check
  CHECK (status IN ('open','in_review','confirmed','rejected'));
COMMENT ON COLUMN qa.feedback.status IS 'open, in_review, confirmed, rejected';
ALTER TABLE inbox.hitl_request DROP CONSTRAINT IF EXISTS hitl_request_subject_kind_check;
UPDATE inbox.hitl_request SET subject_kind = NULL, subject_id = NULL WHERE subject_kind = 'feedback';
ALTER TABLE inbox.hitl_request ADD CONSTRAINT hitl_request_subject_kind_check
  {_subject_check(SUBJECT_KINDS[:-1])};
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text(DOWN))

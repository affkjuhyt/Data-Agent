"""A deleted document no longer blocks adding the same file again; four queried keys get an index.

`UNIQUE (collection_id, sha256)` counted deleted documents, so an upload or a folder sync of a file
deleted before failed; it becomes a unique index over live documents. Idempotent; PL-36 hand-edit.

Revision ID: v3_0108
Revises: v3_0107
"""

from alembic import op

revision = "v3_0108"
down_revision = "v3_0107"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;
ALTER TABLE document.document DROP CONSTRAINT IF EXISTS document_collection_id_sha256_key;
CREATE UNIQUE INDEX IF NOT EXISTS document_collection_id_sha256_key
  ON document.document (collection_id, sha256) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS dlq_record_job_run_id_idx ON ingest.dlq_record (job_run_id);
CREATE INDEX IF NOT EXISTS quality_issue_document_id_idx ON document.quality_issue (document_id);
CREATE INDEX IF NOT EXISTS agent_checkpoint_hit_run_id_idx ON agent.agent_checkpoint_hit (run_id);
CREATE INDEX IF NOT EXISTS eval_item_eval_set_id_idx ON eval.eval_item (eval_set_id);
RESET ROLE;
"""

# Down fails while two live-or-deleted rows share a file, as the old constraint would.
DOWN = """
SET LOCAL ROLE da_owner;
DROP INDEX IF EXISTS eval.eval_item_eval_set_id_idx;
DROP INDEX IF EXISTS agent.agent_checkpoint_hit_run_id_idx;
DROP INDEX IF EXISTS document.quality_issue_document_id_idx;
DROP INDEX IF EXISTS ingest.dlq_record_job_run_id_idx;
DROP INDEX IF EXISTS document.document_collection_id_sha256_key;
ALTER TABLE document.document
  ADD CONSTRAINT document_collection_id_sha256_key UNIQUE (collection_id, sha256);
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)

"""A scheduled pipeline run is skipped when a pipeline it depends on has not succeeded for the
same period (UC-06-03, BR-112, AC-06-03-04).

pipeline.pipeline_run.status takes skipped_upstream: the run is recorded, never started, saying
which pipeline it waited for (schedules/targets._pipeline).

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0074
Revises: v3_0073
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0074"
down_revision = "v3_0073"
branch_labels = None
depends_on = None

SQL = r"""
SET LOCAL ROLE da_owner;
ALTER TABLE pipeline.pipeline_run DROP CONSTRAINT IF EXISTS pipeline_run_status_check;
ALTER TABLE pipeline.pipeline_run ADD CONSTRAINT pipeline_run_status_check
  CHECK (status IN ('running','succeeded','failed','skipped_overlap','skipped_upstream'));
COMMENT ON COLUMN pipeline.pipeline_run.status IS 'running, succeeded, failed, skipped_overlap, skipped_upstream (pipeline gốc cùng kỳ chưa thành công, BR-112)';
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


DOWN = r"""
SET LOCAL ROLE da_owner;
UPDATE pipeline.pipeline_run SET status = 'failed', error = coalesce(error, 'skipped_upstream')
  WHERE status = 'skipped_upstream';
ALTER TABLE pipeline.pipeline_run DROP CONSTRAINT IF EXISTS pipeline_run_status_check;
ALTER TABLE pipeline.pipeline_run ADD CONSTRAINT pipeline_run_status_check
  CHECK (status IN ('running','succeeded','failed','skipped_overlap'));
COMMENT ON COLUMN pipeline.pipeline_run.status IS 'running, succeeded, failed, skipped_overlap';
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

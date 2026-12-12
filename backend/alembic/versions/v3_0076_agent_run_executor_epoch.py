"""An agent run has one executor at a time, and a run its executor left is taken up again (C1, C2).

agent.agent_run.executor_epoch counts the times the run was taken up to run
(worker_agent/runs.Run.claim). An executor holding an older count stops at its next step
boundary: a resume while the first executor was still inside a step no longer runs the remaining
steps twice. A queued event delivered again, which happens only once its executor is gone
(crash, lost database), takes the run up from its last recorded step instead of leaving it
planning or running forever.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0076
Revises: v3_0075
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0076"
down_revision = "v3_0075"
branch_labels = None
depends_on = None

SQL = r"""
SET LOCAL ROLE da_owner;
ALTER TABLE agent.agent_run ADD COLUMN IF NOT EXISTS executor_epoch integer NOT NULL DEFAULT 0;
COMMENT ON COLUMN agent.agent_run.executor_epoch IS 'Số lần lượt được nhận để chạy; executor mang số cũ dừng ở ranh giới bước, nên một lượt chỉ có một executor và một lượt bỏ dở được nhận lại (C1, C2, thêm 13/12/2026)';
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


DOWN = r"""
SET LOCAL ROLE da_owner;
ALTER TABLE agent.agent_run DROP COLUMN IF EXISTS executor_epoch;
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

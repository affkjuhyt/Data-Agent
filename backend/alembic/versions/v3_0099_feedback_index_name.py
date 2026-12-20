"""qa.feedback: one current vote per person per answer takes the generator's name for a unique index
(feedback_answer_id_user_id_key), so gen_ddl and the committed DDL agree. No rows are written.

Idempotent: a fresh install's baseline already has the _key index, and v3_0097 then adds the _idx one,
which this drops.

Revision ID: v3_0099
Revises: v3_0098
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0099"
down_revision = "v3_0098"
branch_labels = None
depends_on = None

CURRENT_VOTE = (
    "ON qa.feedback (answer_id, user_id) WHERE rating IN ('up','down') AND status = 'open'"
)

UP = f"""
SET LOCAL ROLE da_owner;
DROP INDEX IF EXISTS qa.feedback_answer_id_user_id_idx;
CREATE UNIQUE INDEX IF NOT EXISTS feedback_answer_id_user_id_key {CURRENT_VOTE};
RESET ROLE;
"""

DOWN = f"""
SET LOCAL ROLE da_owner;
DROP INDEX IF EXISTS qa.feedback_answer_id_user_id_key;
CREATE UNIQUE INDEX IF NOT EXISTS feedback_answer_id_user_id_idx {CURRENT_VOTE};
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text(DOWN))

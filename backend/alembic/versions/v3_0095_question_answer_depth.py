"""qa.question.answer_depth: the asker's Nhanh (fast) or Kỹ (careful), read by the worker on every
run of the question, an edited plan's included. Questions asked before it are fast, but for the
reports /report asked deep through purpose = 'deep', which keep their depth.

Idempotent: a fresh install's baseline already has the column and its check.

Revision ID: v3_0095
Revises: v3_0093
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0095"
down_revision = "v3_0093"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;
ALTER TABLE qa.question ADD COLUMN IF NOT EXISTS answer_depth text NOT NULL DEFAULT 'fast'
  CHECK (answer_depth IN ('fast','careful'));
COMMENT ON COLUMN qa.question.answer_depth IS 'Nhanh (fast) hoặc Kỹ (careful), người hỏi chọn';
UPDATE qa.question SET answer_depth = 'careful' WHERE purpose = 'deep' AND answer_depth = 'fast';
RESET ROLE;
"""

DOWN = """
SET LOCAL ROLE da_owner;
ALTER TABLE qa.question DROP COLUMN IF EXISTS answer_depth;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text(DOWN))

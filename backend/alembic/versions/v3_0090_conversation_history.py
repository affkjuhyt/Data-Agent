"""qa.conversation serves the chat history: pinned_at, a required last_question_at, a live-rows index.

The history lists a person's live conversations in a Data Space by their last question, pinned ones
first (spec 2026-12-19 chat history). A conversation with no question yet takes its created_at.

Idempotent: a fresh install's baseline already has the column, the default and the index.

Revision ID: v3_0090
Revises: v3_0089
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0090"
down_revision = "v3_0089"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;
ALTER TABLE qa.conversation ADD COLUMN IF NOT EXISTS pinned_at timestamptz;
COMMENT ON COLUMN qa.conversation.pinned_at IS 'Ghim lúc; rỗng là không ghim';
UPDATE qa.conversation SET last_question_at = created_at WHERE last_question_at IS NULL;
ALTER TABLE qa.conversation
  ALTER COLUMN last_question_at SET DEFAULT now(),
  ALTER COLUMN last_question_at SET NOT NULL;
DROP INDEX IF EXISTS qa.conversation_user_id_last_question_at_idx;
CREATE INDEX IF NOT EXISTS conversation_user_id_data_space_id_last_question_at_i_idx
  ON qa.conversation (user_id, data_space_id, last_question_at DESC, id) WHERE deleted_at IS NULL;
RESET ROLE;
"""

DOWN = """
SET LOCAL ROLE da_owner;
DROP INDEX IF EXISTS qa.conversation_user_id_data_space_id_last_question_at_i_idx;
CREATE INDEX IF NOT EXISTS conversation_user_id_last_question_at_idx
  ON qa.conversation (user_id, last_question_at DESC);
ALTER TABLE qa.conversation
  ALTER COLUMN last_question_at DROP NOT NULL,
  ALTER COLUMN last_question_at DROP DEFAULT,
  DROP COLUMN IF EXISTS pinned_at;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text(DOWN))

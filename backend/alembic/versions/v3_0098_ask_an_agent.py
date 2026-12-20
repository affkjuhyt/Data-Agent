"""agent.agent_def.suggested_questions, the owner's starter questions (at most 6, outside the config
version), and qa.question.agent_id + agent_config_version, the agent and serving version that
answered a question (UI-29). No rows are written.

Idempotent: a fresh install's baseline already has the columns and their checks.

Revision ID: v3_0098
Revises: v3_0097
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0098"
down_revision = "v3_0097"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;
ALTER TABLE agent.agent_def ADD COLUMN IF NOT EXISTS suggested_questions jsonb NOT NULL DEFAULT '[]';
ALTER TABLE agent.agent_def DROP CONSTRAINT IF EXISTS agent_def_suggested_questions_check;
ALTER TABLE agent.agent_def ADD CONSTRAINT agent_def_suggested_questions_check
  CHECK (jsonb_typeof(suggested_questions) = 'array');
ALTER TABLE qa.question ADD COLUMN IF NOT EXISTS agent_id uuid;
ALTER TABLE qa.question ADD COLUMN IF NOT EXISTS agent_config_version integer;
ALTER TABLE qa.question DROP CONSTRAINT IF EXISTS question_check1;
ALTER TABLE qa.question ADD CONSTRAINT question_check1
  CHECK ((agent_id IS NULL) = (agent_config_version IS NULL));
COMMENT ON COLUMN agent.agent_def.suggested_questions IS
  'câu hỏi gợi ý do chủ agent viết, tối đa 6; không theo phiên bản cấu hình';
COMMENT ON COLUMN qa.question.agent_id IS 'logic → agent.agent_def: agent đã trả lời';
COMMENT ON COLUMN qa.question.agent_config_version IS 'phiên bản cấu hình đã trả lời';
RESET ROLE;
"""

DOWN = """
SET LOCAL ROLE da_owner;
ALTER TABLE qa.question DROP COLUMN IF EXISTS agent_config_version;
ALTER TABLE qa.question DROP COLUMN IF EXISTS agent_id;
ALTER TABLE agent.agent_def DROP COLUMN IF EXISTS suggested_questions;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text(DOWN))

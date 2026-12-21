"""agent.agent_template, the org's agent templates (no data scope), and agent.agent_run.goal, the
unsaved goal a Prompt Studio test run tries (UI-14). The three built-in templates live in code.

Idempotent: a fresh install's baseline already has both and the checks' names.

Revision ID: v3_0096
Revises: v3_0095
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0096"
down_revision = "v3_0095"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;
CREATE TABLE IF NOT EXISTS agent.agent_template (
  id uuid NOT NULL,
  org_id uuid NOT NULL,
  name text NOT NULL,
  description text,
  kind text NOT NULL,
  config jsonb NOT NULL,
  from_agent_id uuid,
  use_count integer NOT NULL DEFAULT 0,
  deleted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  created_by uuid,
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  CONSTRAINT agent_template_pkey PRIMARY KEY (id),
  CHECK (kind IN ('analysis','monitor','report','reconcile','data_prep','data_quality','document','custom')),
  CHECK (NOT (config ? 'data_scope')),
  CHECK (use_count >= 0)
);
COMMENT ON TABLE agent.agent_template IS 'Mẫu agent của tổ chức: bản chụp cấu hình để tạo agent mới, không có phạm vi dữ liệu. Ba mẫu dựng sẵn nằm trong mã, không có dòng ở đây. Use case: UC-08-01, UC-13-01.';
COMMENT ON COLUMN agent.agent_template.name IS 'Tên mẫu';
COMMENT ON COLUMN agent.agent_template.kind IS 'analysis, monitor, report, reconcile, data_prep, data_quality, document, custom';
COMMENT ON COLUMN agent.agent_template.config IS 'Bản chụp cấu hình: goal, skill_ids, autonomy, checkpoints, denied_actions, limits, model_by_task, tools; không có data_scope';
COMMENT ON COLUMN agent.agent_template.from_agent_id IS 'Agent mà mẫu được lưu từ đó; không có khoá ngoại';
COMMENT ON COLUMN agent.agent_template.use_count IS 'Số agent đã tạo từ mẫu';
COMMENT ON COLUMN agent.agent_template.deleted_at IS 'Xoá mềm';
CREATE INDEX IF NOT EXISTS agent_template_org_id_created_at_idx ON agent.agent_template (org_id, created_at) WHERE deleted_at IS NULL;
ALTER TABLE agent.agent_template ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS org_isolation ON agent.agent_template;
CREATE POLICY org_isolation ON agent.agent_template USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid) WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON agent.agent_template TO svc_agent;
GRANT SELECT ON agent.agent_template TO agent_read;
ALTER TABLE agent.agent_run ADD COLUMN IF NOT EXISTS goal text;
ALTER TABLE agent.agent_run DROP CONSTRAINT IF EXISTS agent_run_check2;
ALTER TABLE agent.agent_run ADD CONSTRAINT agent_run_check2 CHECK (goal IS NULL OR is_test);
COMMENT ON COLUMN agent.agent_run.goal IS 'Mục tiêu chưa lưu của lượt chạy thử (Prompt Studio)';
RESET ROLE;
"""

DOWN = """
SET LOCAL ROLE da_owner;
ALTER TABLE agent.agent_run DROP COLUMN IF EXISTS goal;
DROP TABLE IF EXISTS agent.agent_template;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text(DOWN))

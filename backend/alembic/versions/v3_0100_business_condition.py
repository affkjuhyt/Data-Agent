"""context.business_condition + business_condition_version, and metric_version.business_condition_codes.

Hạn định nghiệp vụ (DF-28): bộ lọc có tên, có phiên bản, là cây điều kiện AND/OR/NOT trên lá định kiểu;
nhiều chỉ số tham chiếu bằng code, trình biên dịch nối AND. Soi gương context.metric / metric_version.

Idempotent (IF NOT EXISTS): chạy được trên cài mới (baseline chưa có hai bảng) và cài đã có. Nguồn thiết
kế ở backend/schema/csdl/source/tab3b.md; definitions.json + alembic/sql/dataagent.sql tạm chưa sinh lại
vì lệch PL-36 — xem spec DF-28.

Revision ID: v3_0100
Revises: v3_0099
"""

from alembic import op

revision = "v3_0100"
down_revision = "v3_0099"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;

CREATE TABLE IF NOT EXISTS context.business_condition (
  id uuid NOT NULL,
  org_id uuid NOT NULL,
  data_space_id uuid NOT NULL,
  code text NOT NULL,
  display_name text NOT NULL,
  description text,
  current_version integer,
  status text NOT NULL DEFAULT 'draft',
  created_at timestamptz NOT NULL DEFAULT now(),
  created_by uuid,
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  CONSTRAINT business_condition_pkey PRIMARY KEY (id),
  UNIQUE (data_space_id, code),
  CHECK (status IN ('draft','active','retired'))
);

CREATE TABLE IF NOT EXISTS context.business_condition_version (
  id uuid NOT NULL,
  org_id uuid NOT NULL,
  business_condition_id uuid NOT NULL,
  version integer NOT NULL,
  display_name text,
  tree jsonb NOT NULL DEFAULT '{}',
  status text NOT NULL DEFAULT 'draft',
  certified_by uuid,
  certified_at timestamptz,
  valid_from timestamptz,
  valid_to timestamptz,
  proposal_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT business_condition_version_pkey PRIMARY KEY (id),
  UNIQUE (business_condition_id, version),
  CHECK (status IN ('draft','testing','pending_review','certified','superseded','broken')),
  CHECK (status NOT IN ('certified','superseded')
         OR (certified_by IS NOT NULL AND certified_at IS NOT NULL AND valid_from IS NOT NULL)),
  FOREIGN KEY (business_condition_id) REFERENCES context.business_condition(id)
);

CREATE UNIQUE INDEX IF NOT EXISTS business_condition_version_business_condition_id_key
  ON context.business_condition_version (business_condition_id) WHERE status = 'certified';

ALTER TABLE context.metric_version
  ADD COLUMN IF NOT EXISTS business_condition_codes text[] NOT NULL DEFAULT '{}';

ALTER TABLE context.business_condition ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS org_isolation ON context.business_condition;
CREATE POLICY org_isolation ON context.business_condition
  USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
  WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);
ALTER TABLE context.business_condition_version ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS org_isolation ON context.business_condition_version;
CREATE POLICY org_isolation ON context.business_condition_version
  USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
  WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

GRANT SELECT, INSERT, UPDATE, DELETE ON context.business_condition TO svc_context;
GRANT SELECT ON context.business_condition TO context_read;
GRANT SELECT, INSERT, UPDATE, DELETE ON context.business_condition_version TO svc_context;
GRANT SELECT ON context.business_condition_version TO context_read;

RESET ROLE;
"""

DOWN = """
SET LOCAL ROLE da_owner;
ALTER TABLE context.metric_version DROP COLUMN IF EXISTS business_condition_codes;
DROP TABLE IF EXISTS context.business_condition_version;
DROP TABLE IF EXISTS context.business_condition;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)

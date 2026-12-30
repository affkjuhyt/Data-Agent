"""catalog.dataset.origin_dataset_id and the view governance.policy_in_force: an access policy holds
for every dataset of its table, in other Data Spaces and on loaded copies. Idempotent.

The datasets there before get their root: a shared table by its name in the source's Data Space, a
loaded copy by the table its job reads, deleted jobs included.

Revision ID: v3_0114
Revises: v3_0113
"""

from alembic import op

revision = "v3_0114"
down_revision = "v3_0113"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;
ALTER TABLE catalog.dataset ADD COLUMN IF NOT EXISTS origin_dataset_id uuid;
COMMENT ON COLUMN catalog.dataset.origin_dataset_id IS 'logic → catalog.dataset: bảng quét ở Data Space của nguồn mà dataset này đọc lại, qua gán bảng hoặc bản sao đã nạp; null là chính nó. Chính sách truy cập đi theo bảng gốc này (view governance.policy_in_force)';
CREATE OR REPLACE VIEW governance.policy_in_force WITH (security_invoker = true) AS
SELECT p.id, p.org_id, d.data_space_id, d.id AS dataset_id, p.name, p.kind, p.applies_to,
  p.condition_expr, p.columns, p.mask_method, p.version, p.status, p.updated_at,
  p.dataset_id AS from_dataset_id, p.data_space_id AS from_data_space_id,
  held.data_space_id = COALESCE(home.data_space_id, held.data_space_id) AS from_home
FROM governance.access_policy p
JOIN catalog.dataset held ON held.id = p.dataset_id
JOIN catalog.dataset d ON d.org_id = held.org_id
  AND COALESCE(d.origin_dataset_id, d.id) = COALESCE(held.origin_dataset_id, held.id)
LEFT JOIN catalog.dataset home ON home.id = held.origin_dataset_id
WHERE p.status IN ('draft','active')
  AND (d.data_space_id = held.data_space_id
    OR held.data_space_id = COALESCE(home.data_space_id, held.data_space_id));
COMMENT ON VIEW governance.policy_in_force IS 'Chính sách truy cập (nháp và đang bật) theo từng dataset mà nó áp. Đặt ở Data Space của nguồn thì áp cho mọi dataset của bảng, đặt ở Data Space khác thì chỉ áp trong Data Space đó. Mọi nơi tra chính sách để đọc dữ liệu đều đọc view này.';
GRANT SELECT ON governance.policy_in_force TO svc_governance, governance_read;

UPDATE catalog.dataset d SET origin_dataset_id = home.id
FROM ingest.ingestion_job j
JOIN catalog.source s ON s.id = j.source_id
JOIN catalog.dataset home ON home.source_id = s.id AND home.data_space_id = s.data_space_id
WHERE j.target_dataset_id = d.id AND home.id <> d.id AND d.origin_dataset_id IS NULL
  AND j.source_object IN (
    home.schema_name || '.' || home.table_name,
    CASE WHEN home.schema_name = COALESCE(
      NULLIF(s.conn_options->>'schema', ''),
      CASE s.kind WHEN 'postgresql' THEN 'public' WHEN 'sqlserver' THEN 'dbo' END,
      s.database_name, 'public') THEN home.table_name END);

UPDATE catalog.dataset d SET origin_dataset_id = home.id
FROM catalog.source s
JOIN catalog.dataset home ON home.source_id = s.id AND home.data_space_id = s.data_space_id
WHERE d.source_id = s.id AND d.data_space_id <> s.data_space_id
  AND d.schema_name = home.schema_name AND d.table_name = home.table_name
  AND d.origin_dataset_id IS NULL AND home.origin_dataset_id IS NULL;
RESET ROLE;
"""

DOWN = """
SET LOCAL ROLE da_owner;
DROP VIEW IF EXISTS governance.policy_in_force;
ALTER TABLE catalog.dataset DROP COLUMN IF EXISTS origin_dataset_id;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)

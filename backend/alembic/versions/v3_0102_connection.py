"""catalog.connection: how a database is reached, a row of its own; catalog.source.connection_id (N1).

Each live source of a kind with a driver gets a connection with the source's own id, so the accounts
it stored in OpenBao (tenants/<org>/sources/<id>/) are already in the connection's folder. The
source keeps its columns as a copy the triggers hold equal.

Idempotent: a fresh install's baseline already has the table, the column and the triggers. The
downgrade loses connections no source uses; every source keeps its copy.

Revision ID: v3_0102
Revises: v3_0101
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0102"
down_revision = "v3_0101"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;
CREATE TABLE IF NOT EXISTS catalog.connection (
  id uuid NOT NULL,
  org_id uuid NOT NULL,
  data_space_id uuid NOT NULL,
  shared boolean NOT NULL DEFAULT false,
  name text NOT NULL,
  kind text NOT NULL,
  host text,
  port integer,
  database_name text,
  config jsonb NOT NULL DEFAULT '{}',
  secret_ref text NOT NULL DEFAULT '',
  status text NOT NULL DEFAULT 'untested',
  status_reason text,
  last_checked_at timestamptz,
  db_version text,
  last_test jsonb,
  deleted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  created_by uuid,
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  CONSTRAINT connection_pkey PRIMARY KEY (id),
  CHECK (status IN ('untested','testing','ok','failed'))
);
COMMENT ON TABLE catalog.connection IS 'Cách kết nối tới một CSDL: máy chủ, tài khoản, kết quả kiểm tra. Nơi duy nhất được ghi; nguồn dùng nó giữ bản sao để đọc (trigger source_connection_copy). Use case: UC-04-01.';
COMMENT ON COLUMN catalog.connection.data_space_id IS 'Data Space sở hữu; logic → org.data_space';
COMMENT ON COLUMN catalog.connection.shared IS 'true: Data Space khác trong tổ chức cũng chọn được; sửa và xoá vẫn ở Data Space sở hữu';
COMMENT ON COLUMN catalog.connection.name IS 'Tên kết nối, ví dụ MySQL bán lẻ';
COMMENT ON COLUMN catalog.connection.kind IS 'Loại có driver (libs/source_drivers/registry.py); api kiểm tra, không có CHECK để thêm loại không cần migration';
COMMENT ON COLUMN catalog.connection.config IS 'Tham số riêng của từng loại, ví dụ sslmode; không có bí mật';
COMMENT ON COLUMN catalog.connection.secret_ref IS 'Đường dẫn OpenBao (BR-14); không lưu mật khẩu; rỗng là chưa có tài khoản';
COMMENT ON COLUMN catalog.connection.status IS 'untested, testing, ok, failed';
COMMENT ON COLUMN catalog.connection.status_reason IS 'Lý do của lần kiểm tra gần nhất; không có thông báo của driver';
COMMENT ON COLUMN catalog.connection.db_version IS 'Phiên bản CSDL đọc được khi kiểm tra';
COMMENT ON COLUMN catalog.connection.last_test IS 'Kết quả lần kiểm tra gần nhất, cùng dạng với source.last_test';
COMMENT ON COLUMN catalog.connection.deleted_at IS 'Xoá mềm';
CREATE UNIQUE INDEX IF NOT EXISTS connection_data_space_id_name_key ON catalog.connection (data_space_id, name) WHERE deleted_at IS NULL;
ALTER TABLE catalog.connection ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS org_isolation ON catalog.connection;
CREATE POLICY org_isolation ON catalog.connection USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid) WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);
GRANT SELECT, INSERT, UPDATE, DELETE ON catalog.connection TO svc_catalog;
GRANT SELECT ON catalog.connection TO catalog_read;
ALTER TABLE catalog.source ADD COLUMN IF NOT EXISTS connection_id uuid;
COMMENT ON COLUMN catalog.source.connection_id IS 'Kết nối nguồn dùng; các cột kind, host, port, database_name, conn_options, secret_ref là bản sao của nó; null với REST API và tệp';
ALTER TABLE catalog.source DROP CONSTRAINT IF EXISTS source_connection_id_fkey;
ALTER TABLE catalog.source ADD CONSTRAINT source_connection_id_fkey FOREIGN KEY (connection_id) REFERENCES catalog.connection(id);
CREATE INDEX IF NOT EXISTS source_connection_id_idx ON catalog.source (connection_id) WHERE deleted_at IS NULL;
CREATE OR REPLACE FUNCTION catalog.source_connection_copy() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  c catalog.connection%ROWTYPE;
BEGIN
  SELECT * INTO c FROM catalog.connection WHERE id = NEW.connection_id;
  IF NOT FOUND OR c.org_id <> NEW.org_id THEN
    RAISE EXCEPTION 'Không tìm thấy kết nối trong tổ chức' USING ERRCODE = 'foreign_key_violation';
  END IF;
  NEW.kind := c.kind;
  NEW.host := c.host;
  NEW.port := c.port;
  NEW.database_name := c.database_name;
  NEW.conn_options := c.config;
  NEW.secret_ref := c.secret_ref;
  RETURN NEW;
END
$$;
DROP TRIGGER IF EXISTS source_connection_copy ON catalog.source;
CREATE TRIGGER source_connection_copy
  BEFORE INSERT OR UPDATE OF connection_id, kind, host, port, database_name, conn_options, secret_ref
  ON catalog.source FOR EACH ROW WHEN (NEW.connection_id IS NOT NULL)
  EXECUTE FUNCTION catalog.source_connection_copy();

CREATE OR REPLACE FUNCTION catalog.connection_to_sources() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  UPDATE catalog.source SET connection_id = NEW.id
   WHERE connection_id = NEW.id AND deleted_at IS NULL;
  RETURN NULL;
END
$$;
DROP TRIGGER IF EXISTS connection_to_sources ON catalog.connection;
CREATE TRIGGER connection_to_sources
  AFTER UPDATE OF kind, host, port, database_name, config, secret_ref ON catalog.connection
  FOR EACH ROW EXECUTE FUNCTION catalog.connection_to_sources();

INSERT INTO catalog.connection (
  id, org_id, data_space_id, name, kind, host, port, database_name, config, secret_ref, status,
  status_reason, last_checked_at, db_version, last_test, created_by, updated_by
)
SELECT id, org_id, data_space_id, name, kind, host, port, database_name, conn_options, secret_ref,
  CASE
    WHEN last_checked_at IS NULL THEN 'untested'
    WHEN jsonb_path_exists(last_test, '$.checks[*] ? (@.ok == false && @.blocking == true)') THEN 'failed'
    ELSE 'ok'
  END,
  CASE WHEN jsonb_path_exists(last_test, '$.checks[*] ? (@.ok == false && @.blocking == true)')
    THEN status_reason END,
  last_checked_at, db_version, last_test, created_by, updated_by
FROM catalog.source
WHERE connection_id IS NULL AND deleted_at IS NULL
  AND kind IN ('postgresql','mysql','sqlserver','clickhouse')
ON CONFLICT (id) DO NOTHING;
UPDATE catalog.source s SET connection_id = c.id
FROM catalog.connection c
WHERE c.id = s.id AND s.connection_id IS NULL AND s.deleted_at IS NULL;
RESET ROLE;
"""

DOWN = """
SET LOCAL ROLE da_owner;
DROP TRIGGER IF EXISTS source_connection_copy ON catalog.source;
DROP FUNCTION IF EXISTS catalog.source_connection_copy();
ALTER TABLE catalog.source DROP COLUMN IF EXISTS connection_id;
DROP TABLE IF EXISTS catalog.connection;
DROP FUNCTION IF EXISTS catalog.connection_to_sources();
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(UP))


def downgrade() -> None:
    op.execute(sa.text(DOWN))

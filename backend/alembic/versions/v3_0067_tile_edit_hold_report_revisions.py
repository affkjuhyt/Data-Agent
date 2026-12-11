"""A tile held while someone edits it, and a published session report that stays as it was sent.

UC-02-06 (AC-02-06-07): workspace.tile gets editing_by and editing_until, the person editing it
and when their hold ends (5 minutes from their last change); another editor is refused until then.
UC-02-07 (AC-02-07-05): workspace.session_report gets revision_of and revision_reason, a new
version that changes a published one names it and says why; a trigger refuses any UPDATE or DELETE
of a published row, whoever sends it.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0067
Revises: v3_0066
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0067"
down_revision = "v3_0066"
branch_labels = None
depends_on = None

SQL = r"""
SET LOCAL ROLE da_owner;

ALTER TABLE workspace.tile ADD COLUMN IF NOT EXISTS editing_by uuid;
ALTER TABLE workspace.tile ADD COLUMN IF NOT EXISTS editing_until timestamptz;
COMMENT ON COLUMN workspace.tile.editing_by IS 'logic → org.app_user; người đang sửa ô, giữ ô 5 phút từ lần thao tác cuối (UC-02-06, thêm 11/12/2026)';
COMMENT ON COLUMN workspace.tile.editing_until IS 'Hết giữ ô; sau mốc này người khác sửa được (UC-02-06, thêm 11/12/2026)';

ALTER TABLE workspace.session_report ADD COLUMN IF NOT EXISTS revision_of uuid;
ALTER TABLE workspace.session_report ADD COLUMN IF NOT EXISTS revision_reason text;
ALTER TABLE workspace.session_report DROP CONSTRAINT IF EXISTS session_report_check1;
ALTER TABLE workspace.session_report ADD CONSTRAINT session_report_check1
  CHECK (revision_of IS NULL OR revision_reason IS NOT NULL);
COMMENT ON COLUMN workspace.session_report.revision_of IS 'Bản đã phát hành mà phiên bản này sửa; bản đó giữ nguyên (UC-02-07, thêm 11/12/2026)';
COMMENT ON COLUMN workspace.session_report.revision_reason IS 'Lý do sửa bản đã phát hành; bắt buộc khi có revision_of (UC-02-07, thêm 11/12/2026)';

CREATE OR REPLACE FUNCTION workspace.session_report_published_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status = 'published' THEN
    RAISE EXCEPTION 'Báo cáo đã phát hành không sửa hay xoá được; tạo phiên bản mới kèm lý do'
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
DROP TRIGGER IF EXISTS session_report_published_guard ON workspace.session_report;
CREATE TRIGGER session_report_published_guard BEFORE UPDATE OR DELETE ON workspace.session_report
  FOR EACH ROW EXECUTE FUNCTION workspace.session_report_published_guard();

RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


DOWN = r"""
SET LOCAL ROLE da_owner;
DROP TRIGGER IF EXISTS session_report_published_guard ON workspace.session_report;
DROP FUNCTION IF EXISTS workspace.session_report_published_guard();
ALTER TABLE workspace.session_report DROP CONSTRAINT IF EXISTS session_report_check1;
ALTER TABLE workspace.session_report DROP COLUMN IF EXISTS revision_reason;
ALTER TABLE workspace.session_report DROP COLUMN IF EXISTS revision_of;
ALTER TABLE workspace.tile DROP COLUMN IF EXISTS editing_until;
ALTER TABLE workspace.tile DROP COLUMN IF EXISTS editing_by;
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

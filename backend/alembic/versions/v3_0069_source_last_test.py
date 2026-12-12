"""A source keeps its last connection test check by check (UC-04-01, AC-04-01-01/03).

catalog.source.last_test holds what worker_agent/source_tests.py found: each check (network and
login, TLS, catalog, SELECT, read-only, version) with whether it passed and a detail written by
the worker, never the driver's message; the statement that fixes a failed read-only check; and
the round trip in milliseconds. The source's status and status_reason stay as they were.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0069
Revises: v3_0068
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0069"
down_revision = "v3_0068"
branch_labels = None
depends_on = None

SQL = r"""
SET LOCAL ROLE da_owner;
ALTER TABLE catalog.source ADD COLUMN IF NOT EXISTS last_test jsonb;
COMMENT ON COLUMN catalog.source.last_test IS 'Kết quả lần kiểm tra kết nối gần nhất theo từng mục {checks: [{key, title, ok, detail}], fix: {reason, sql}, latency_ms}; không có thông báo của driver (UC-04-01, thêm 12/12/2026)';
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


DOWN = r"""
SET LOCAL ROLE da_owner;
ALTER TABLE catalog.source DROP COLUMN IF EXISTS last_test;
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

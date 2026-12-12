"""A broken metric version says why (UC-04-03, AC-04-03-05).

A certified version whose column a schema change removed, with no column guessed to replace it,
is marked broken (worker_agent/schema_changes.mark_versions_broken); context.metric_version
.broken_reason now keeps which column of which table went, so an answer that asks for the metric
says it cannot run and why instead of the metric vanishing.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0070
Revises: v3_0069
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0070"
down_revision = "v3_0069"
branch_labels = None
depends_on = None

SQL = r"""
SET LOCAL ROLE da_owner;
ALTER TABLE context.metric_version ADD COLUMN IF NOT EXISTS broken_reason text;
COMMENT ON COLUMN context.metric_version.broken_reason IS 'Vì sao phiên bản không chạy được khi status broken (cột bị xoá chưa có cột thay); câu trả lời nêu lại (UC-04-03, thêm 12/12/2026)';
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


DOWN = r"""
SET LOCAL ROLE da_owner;
ALTER TABLE context.metric_version DROP COLUMN IF EXISTS broken_reason;
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

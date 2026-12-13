"""A knowledge lint run that reaches its 30 minutes stops partial and names the last page it
checked; the next lint run starts after it (UC-07-11, AC-07-11-06).

context.knowledge_run gets resume_after_page_id, written by worker_agent/knowledge_lint.py.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0079
Revises: v3_0078
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0079"
down_revision = "v3_0078"
branch_labels = None
depends_on = None

COMMENT = (
    "logic → context.knowledge_page; lượt rà soát dừng ở giới hạn thời gian ghi trang cuối đã"
    " kiểm, lượt sau bắt đầu sau trang này (AC-07-11-06)"
)

SQL = f"""
SET LOCAL ROLE da_owner;
ALTER TABLE context.knowledge_run ADD COLUMN IF NOT EXISTS resume_after_page_id uuid;
COMMENT ON COLUMN context.knowledge_run.resume_after_page_id IS '{COMMENT}';
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


DOWN = """
SET LOCAL ROLE da_owner;
ALTER TABLE context.knowledge_run DROP COLUMN IF EXISTS resume_after_page_id;
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

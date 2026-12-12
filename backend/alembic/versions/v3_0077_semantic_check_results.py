"""A relationship or example that fails its deterministic check records why and is not sent for
review (UC-07-02, AC-07-02-02).

context.relationship and context.example_query get check_result (jsonb: passed, reason,
checked_at), written by worker_agent/semantic_review.py before it opens a proposal.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0077
Revises: v3_0076
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0077"
down_revision = "v3_0076"
branch_labels = None
depends_on = None

COMMENT = (
    "Kết quả kiểm tra tất định trước khi gửi duyệt: passed, reason, checked_at; trượt thì không"
    " mở đề xuất (AC-07-02-02)"
)

SQL = f"""
SET LOCAL ROLE da_owner;
ALTER TABLE context.relationship ADD COLUMN IF NOT EXISTS check_result jsonb;
ALTER TABLE context.example_query ADD COLUMN IF NOT EXISTS check_result jsonb;
COMMENT ON COLUMN context.relationship.check_result IS '{COMMENT}';
COMMENT ON COLUMN context.example_query.check_result IS '{COMMENT}';
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


DOWN = """
SET LOCAL ROLE da_owner;
ALTER TABLE context.relationship DROP COLUMN IF EXISTS check_result;
ALTER TABLE context.example_query DROP COLUMN IF EXISTS check_result;
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

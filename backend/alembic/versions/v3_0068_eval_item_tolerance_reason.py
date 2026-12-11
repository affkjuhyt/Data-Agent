"""An eval case's tolerance says why (UC-03-04, AC-03-04-05).

A number of a case matches within BR-95's default unless the case sets its own tolerance; a
wider one is a decision about what "right" means, so the api now refuses a tolerance without
its reason, kept in eval.eval_item.tolerance_reason. The column carries no CHECK: cases saved
before it have a tolerance and no reason, and stay as they are until edited.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0068
Revises: v3_0067
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0068"
down_revision = "v3_0067"
branch_labels = None
depends_on = None

SQL = r"""
SET LOCAL ROLE da_owner;
ALTER TABLE eval.eval_item ADD COLUMN IF NOT EXISTS tolerance_reason text;
COMMENT ON COLUMN eval.eval_item.tolerance_reason IS 'Lý do đặt dung sai cho ca; bắt buộc khi đặt dung sai (UC-03-04, thêm 12/12/2026)';
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


def downgrade() -> None:
    op.execute(
        sa.text(
            "SET LOCAL ROLE da_owner;"
            " ALTER TABLE eval.eval_item DROP COLUMN IF EXISTS tolerance_reason; RESET ROLE;"
        )
    )

"""context.business_condition_version.created_by — the definition's author (DF-28 four-eyes).

The review proposal names the author as proposer, so the inbox refuses an author who approves their
own definition (BR-100), matching how metric versions exclude their author. Idempotent; PL-36 hand-edit.

Revision ID: v3_0107
Revises: v3_0106
"""

from alembic import op

revision = "v3_0107"
down_revision = "v3_0106"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;
ALTER TABLE context.business_condition_version ADD COLUMN IF NOT EXISTS created_by uuid;
RESET ROLE;
"""

DOWN = """
SET LOCAL ROLE da_owner;
ALTER TABLE context.business_condition_version DROP COLUMN IF EXISTS created_by;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)

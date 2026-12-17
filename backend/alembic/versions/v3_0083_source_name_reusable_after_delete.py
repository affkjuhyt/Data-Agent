"""A deleted source's name can be used again.

A source is deleted softly (deleted_at), so UNIQUE (data_space_id, name) kept its name taken for
good. The name is now unique among the sources not deleted only: a partial unique index under the
constraint's old name.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0083
Revises: v3_0082
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0083"
down_revision = "v3_0082"
branch_labels = None
depends_on = None

SQL = r"""
SET LOCAL ROLE da_owner;
ALTER TABLE catalog.source DROP CONSTRAINT IF EXISTS source_data_space_id_name_key;
CREATE UNIQUE INDEX IF NOT EXISTS source_data_space_id_name_key
  ON catalog.source (data_space_id, name) WHERE deleted_at IS NULL;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


# Fails while a deleted source shares a live one's name: rename or purge it first.
DOWN = r"""
SET LOCAL ROLE da_owner;
DROP INDEX IF EXISTS catalog.source_data_space_id_name_key;
ALTER TABLE catalog.source ADD CONSTRAINT source_data_space_id_name_key UNIQUE (data_space_id, name);
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

"""The document search route reads the Data Space's synonyms (RG-07).

POST /v1/search/documents widens a query with the active phrases of context.synonym, as the
agent's retrieval does, and runs as svc_document, which held no read on the context schema:
every search answered 403. svc_document gets context_read.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0080
Revises: v3_0079
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0080"
down_revision = "v3_0079"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("GRANT context_read TO svc_document"))


def downgrade() -> None:
    op.execute(sa.text("REVOKE context_read FROM svc_document"))

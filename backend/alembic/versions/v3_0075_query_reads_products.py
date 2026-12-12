"""The query executor reads which Data Spaces consume a published data product (UC-06-06,
AC-06-06-05).

svc_query gets pipeline_read: a Data Space listed in a published product's consumers may query
that product's dataset, read-only and under the providing Data Space's column and mask policies
(worker_agent/query/scope.datasets_read).

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0075
Revises: v3_0074
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0075"
down_revision = "v3_0074"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("GRANT pipeline_read TO svc_query"))


def downgrade() -> None:
    op.execute(sa.text("REVOKE pipeline_read FROM svc_query"))

"""A new ingest job asks before taking a source's new columns (UC-04-06, AC-04-06-03).

ingest.ingestion_job.on_schema_change now defaults to pause_and_ask: when the source gains columns
mid-run, writing stops, the batch waits in the DLQ as schema_mismatch and the source's owner is
asked in Cần bạn (worker_ingest.worker._paused_for_new_columns). Jobs made before keep the value
they have (accept_new_columns), as does a job that asks for it.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0071
Revises: v3_0070
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0071"
down_revision = "v3_0070"
branch_labels = None
depends_on = None

SQL = r"""
SET LOCAL ROLE da_owner;
ALTER TABLE ingest.ingestion_job ALTER COLUMN on_schema_change SET DEFAULT 'pause_and_ask';
COMMENT ON COLUMN ingest.ingestion_job.on_schema_change IS 'accept_new_columns, pause_and_ask, continue_and_notify; mặc định pause_and_ask: cột mới dừng ghi, bản ghi vào DLQ, hỏi chủ nguồn (AC-04-06-03, đổi 12/12/2026)';
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


DOWN = r"""
SET LOCAL ROLE da_owner;
ALTER TABLE ingest.ingestion_job ALTER COLUMN on_schema_change SET DEFAULT 'accept_new_columns';
COMMENT ON COLUMN ingest.ingestion_job.on_schema_change IS 'accept_new_columns, pause_and_ask, continue_and_notify';
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

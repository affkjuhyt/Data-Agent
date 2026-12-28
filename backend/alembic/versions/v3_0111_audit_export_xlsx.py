"""An audit export can be an Excel workbook: audit.export_job.format takes xlsx.

The baseline's CHECK is unnamed, so PostgreSQL named it export_job_format_check; it is dropped and
added again under that name, so a migrated cluster and a fresh install end equal. Idempotent.

Revision ID: v3_0111
Revises: v3_0110
"""

import psycopg
from alembic import op

revision = "v3_0111"
down_revision = "v3_0110"
branch_labels = None
depends_on = None

FORMATS = """
SET LOCAL ROLE da_owner;
ALTER TABLE audit.export_job DROP CONSTRAINT IF EXISTS export_job_format_check;
ALTER TABLE audit.export_job ADD CONSTRAINT export_job_format_check CHECK (format IN ({formats}));
COMMENT ON COLUMN audit.export_job.format IS '{comment}';
RESET ROLE;
"""
UP = FORMATS.format(formats="'csv','jsonl','xlsx'", comment="csv, jsonl, xlsx")
DOWN = FORMATS.format(formats="'csv','jsonl'", comment="csv, jsonl")


def _audit(statement: str) -> None:
    url = op.get_bind().engine.url
    server = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    with psycopg.connect(**server, dbname=f"{url.database}_audit") as audit:
        audit.execute(statement)


def upgrade() -> None:
    _audit(UP)


def downgrade() -> None:
    # Refused (check violation) while an xlsx job exists: deleting someone's export is not ours.
    _audit(DOWN)

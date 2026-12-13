"""A document table read from a chart says so (DA-16).

document.doc_table gets origin: layout (a table's grid, as every table so far), chart_labels (a
chart read by the vision model, its figures printed on the picture) or chart_axis (figures the
model estimated against the axis). worker-document writes it (charts.py); the table dataset of a
collection and sum_document_tables tell the reader which figures came from a chart.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0078
Revises: v3_0077
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0078"
down_revision = "v3_0077"
branch_labels = None
depends_on = None

COMMENT = (
    "layout: đọc theo lưới của bảng (Docling, DOCX, openpyxl); chart_labels: đọc từ biểu đồ bằng"
    " model thị giác, số in trên hình; chart_axis: đọc từ biểu đồ, số ước lượng theo trục (DA-16)"
)

SQL = f"""
SET LOCAL ROLE da_owner;
ALTER TABLE document.doc_table ADD COLUMN IF NOT EXISTS origin text NOT NULL DEFAULT 'layout';
ALTER TABLE document.doc_table DROP CONSTRAINT IF EXISTS doc_table_origin_check;
ALTER TABLE document.doc_table ADD CONSTRAINT doc_table_origin_check
  CHECK (origin IN ('layout','chart_labels','chart_axis'));
COMMENT ON COLUMN document.doc_table.origin IS '{COMMENT}';
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


DOWN = """
SET LOCAL ROLE da_owner;
ALTER TABLE document.doc_table DROP COLUMN IF EXISTS origin;
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

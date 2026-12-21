"""DF-28 pha 2: qa.answer_receipt.business_condition_version_ids (truy vết phiên bản hạn định đã áp).

Cột uuid[] lineage trên biên nhận. **Loại khỏi receipt_digest** (CREATE OR REPLACE bên dưới) để biên nhận
đã khoá trước migration vẫn verify đúng, và vì cột bất biến sau INSERT nhờ answer_receipt_guard (không nằm
trong allow-list UPDATE) nên không cần nằm trong hash toàn vẹn — phạm vi số đã được compiled_sql_sha256 niêm.
OCC của hạn định dùng ETag + updated_at + khóa dòng như mọi context asset (kernel/etag.py, DF-18), không cột
version riêng. Idempotent; hand-edit theo PL-36.

Revision ID: v3_0106
Revises: v3_0105
"""

from alembic import op

revision = "v3_0106"
down_revision = "v3_0105"
branch_labels = None
depends_on = None

_DIGEST_NEW = """
CREATE OR REPLACE FUNCTION qa.receipt_digest(r qa.answer_receipt) RETURNS text
LANGUAGE sql STABLE SET TimeZone = 'UTC' AS $$
  SELECT encode(sha256(convert_to(jsonb_build_object(
    'receipt', to_jsonb(r) - ARRAY['receipt_sha256', 'sealed_at', 'retain_until', 'created_at', 'business_condition_version_ids'],
    'figures', coalesce((SELECT jsonb_agg(to_jsonb(f) ORDER BY f.figure_key)
                         FROM qa.answer_receipt_figure f WHERE f.receipt_id = r.id), '[]'::jsonb)
  )::text, 'UTF8')), 'hex')
$$;
"""

_DIGEST_OLD = """
CREATE OR REPLACE FUNCTION qa.receipt_digest(r qa.answer_receipt) RETURNS text
LANGUAGE sql STABLE SET TimeZone = 'UTC' AS $$
  SELECT encode(sha256(convert_to(jsonb_build_object(
    'receipt', to_jsonb(r) - ARRAY['receipt_sha256', 'sealed_at', 'retain_until', 'created_at'],
    'figures', coalesce((SELECT jsonb_agg(to_jsonb(f) ORDER BY f.figure_key)
                         FROM qa.answer_receipt_figure f WHERE f.receipt_id = r.id), '[]'::jsonb)
  )::text, 'UTF8')), 'hex')
$$;
"""

_KINDS = (
    "'metric_change','synonym','relationship','example','glossary','schema_change',"
    "'skill_publish','source_authority','writeback','document_validity','feedback_fix',"
    "'knowledge_page','data_product','forecast_model','pipeline_steps','measure_additivity',"
    "'data_dictionary','entity'"
)

UP = f"""
SET LOCAL ROLE da_owner;
ALTER TABLE qa.answer_receipt
  ADD COLUMN IF NOT EXISTS business_condition_version_ids uuid[] NOT NULL DEFAULT '{{}}';
ALTER TABLE inbox.proposal DROP CONSTRAINT IF EXISTS proposal_kind_check;
ALTER TABLE inbox.proposal ADD CONSTRAINT proposal_kind_check
  CHECK (kind IN ({_KINDS},'business_condition'));
{_DIGEST_NEW}
RESET ROLE;
"""

DOWN = f"""
SET LOCAL ROLE da_owner;
{_DIGEST_OLD}
ALTER TABLE inbox.proposal DROP CONSTRAINT IF EXISTS proposal_kind_check;
ALTER TABLE inbox.proposal ADD CONSTRAINT proposal_kind_check CHECK (kind IN ({_KINDS}));
ALTER TABLE qa.answer_receipt DROP COLUMN IF EXISTS business_condition_version_ids;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)

"""Three column comments a fresh install now has: the design's source is whole again (PL-36).

The parser cut `knowledge_figure.token` at its first `|`, `answer_receipt.business_condition_version_ids`
had none, and `quality_rule.kind` predated the two DF-29 kinds. Comments only; idempotent.

Revision ID: v3_0109
Revises: v3_0108
"""

from alembic import op

revision = "v3_0109"
down_revision = "v3_0108"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;
COMMENT ON COLUMN context.knowledge_figure.token IS 'Nguyên văn chỗ giữ số, ví dụ {{metric:lai_suat_huy_dong_12t_tb|period=2026-W41}}';
COMMENT ON COLUMN qa.answer_receipt.business_condition_version_ids IS 'Phiên bản hạn định nghiệp vụ đã áp cho số của câu trả lời (DF-28)';
COMMENT ON COLUMN ingest.quality_rule.kind IS 'not_null, range, unique, in_list, sum_matches, freshness, custom_sql, compound_unique, match_regex, decimal_precision, time_order (mỗi kind một expectation GX, libs/quality_vocab; DF-29 thêm hai kind cuối)';
RESET ROLE;
"""

DOWN = """
SET LOCAL ROLE da_owner;
COMMENT ON COLUMN context.knowledge_figure.token IS 'Nguyên văn chỗ giữ số, ví dụ {{metric:lai_suat_huy_dong_12t_tb';
COMMENT ON COLUMN qa.answer_receipt.business_condition_version_ids IS NULL;
COMMENT ON COLUMN ingest.quality_rule.kind IS 'not_null, range, unique, in_list, sum_matches, freshness, custom_sql, compound_unique, match_regex (DF-07: mỗi kind một expectation GX, libs/quality_vocab)';
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)

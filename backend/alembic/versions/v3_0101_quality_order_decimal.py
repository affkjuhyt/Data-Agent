"""Two more quality-rule kinds: decimal_precision and time_order (DF-29).

qData has eight kinds of quality check; we were missing two (docs/research/qdata/data-quality.md):
decimal_precision (a numeric column's decimal places at most `scale`) and time_order (two columns
in order, e.g. end_date >= start_date). Both are one more value of ingest.quality_rule.kind; the
CHECK is widened to admit them. decimal_precision has no Great Expectations Core equivalent and
keeps GX's result shape as an extension (libs/quality_vocab, docs/design/data.md §8.1, DECISIONS D108).

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0101
Revises: v3_0100
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0101"
down_revision = "v3_0100"
branch_labels = None
depends_on = None

SQL = """
SET LOCAL ROLE da_owner;

ALTER TABLE ingest.quality_rule DROP CONSTRAINT IF EXISTS quality_rule_kind_check;
ALTER TABLE ingest.quality_rule ADD CONSTRAINT quality_rule_kind_check
  CHECK (kind IN ('not_null','range','unique','in_list','sum_matches','freshness','custom_sql',
                  'compound_unique','match_regex','decimal_precision','time_order'));

RESET ROLE;
"""

# The CHECK as v3_0044 left it (nine kinds), so a downgrade reverses cleanly. Rows holding one of
# the two new kinds would fail the narrower CHECK, so drop them first: they cannot exist before this
# migration ran, and a downgrade is undoing it.
DOWN = """
SET LOCAL ROLE da_owner;

DELETE FROM ingest.quality_rule WHERE kind IN ('decimal_precision','time_order');
ALTER TABLE ingest.quality_rule DROP CONSTRAINT IF EXISTS quality_rule_kind_check;
ALTER TABLE ingest.quality_rule ADD CONSTRAINT quality_rule_kind_check
  CHECK (kind IN ('not_null','range','unique','in_list','sum_matches','freshness','custom_sql',
                  'compound_unique','match_regex'));

RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


def downgrade() -> None:
    op.execute(sa.text(DOWN))

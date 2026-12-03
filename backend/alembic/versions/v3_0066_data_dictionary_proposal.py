"""A table's description drafted by the model waits for its steward as a proposal (AN-07).

After a schema scan the worker (worker_agent/dictionary.py) drafts what each new table and its
columns hold, from their names, types and the profile's non-personal values, and opens one
proposal of the new kind data_dictionary per table. Nothing reaches the catalogue, nor the agent's
prompts, until a person accepts it; accepted, the descriptions still empty are written approved.

Revision ID: v3_0066
Revises: v3_0065
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0066"
down_revision = "v3_0065"
branch_labels = None
depends_on = None

SQL = """
SET LOCAL ROLE da_owner;
ALTER TABLE inbox.proposal DROP CONSTRAINT IF EXISTS proposal_kind_check;
ALTER TABLE inbox.proposal ADD CONSTRAINT proposal_kind_check
  CHECK (kind IN ('metric_change','synonym','relationship','example','glossary','schema_change',
                  'skill_publish','source_authority','writeback','document_validity',
                  'feedback_fix','knowledge_page','data_product','forecast_model',
                  'pipeline_steps','measure_additivity','data_dictionary'));
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


# The kind list before: a proposal of the new kind must be gone first, or the CHECK refuses.
DOWN = """
SET LOCAL ROLE da_owner;
ALTER TABLE inbox.proposal DROP CONSTRAINT IF EXISTS proposal_kind_check;
ALTER TABLE inbox.proposal ADD CONSTRAINT proposal_kind_check
  CHECK (kind IN ('metric_change','synonym','relationship','example','glossary','schema_change',
                  'skill_publish','source_authority','writeback','document_validity',
                  'feedback_fix','knowledge_page','data_product','forecast_model',
                  'pipeline_steps','measure_additivity'));
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

"""semantic_measure/dimension.data_element_id → context.data_element (DF-36b).

A measure or a dimension may name the reusable value-domain it carries (DF-36): a nullable FK to
context.data_element. Additive; the agent and a future FE read it, the compiler does not depend on it.

Idempotent and reversible.

Revision ID: v3_0105
Revises: v3_0104
"""

from alembic import op

revision = "v3_0105"
down_revision = "v3_0104"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;

ALTER TABLE context.semantic_measure ADD COLUMN IF NOT EXISTS data_element_id uuid;
ALTER TABLE context.semantic_measure DROP CONSTRAINT IF EXISTS semantic_measure_data_element_id_fkey;
ALTER TABLE context.semantic_measure ADD CONSTRAINT semantic_measure_data_element_id_fkey
  FOREIGN KEY (data_element_id) REFERENCES context.data_element(id);

ALTER TABLE context.semantic_dimension ADD COLUMN IF NOT EXISTS data_element_id uuid;
ALTER TABLE context.semantic_dimension DROP CONSTRAINT IF EXISTS semantic_dimension_data_element_id_fkey;
ALTER TABLE context.semantic_dimension ADD CONSTRAINT semantic_dimension_data_element_id_fkey
  FOREIGN KEY (data_element_id) REFERENCES context.data_element(id);

RESET ROLE;
"""

DOWN = """
SET LOCAL ROLE da_owner;
ALTER TABLE context.semantic_measure DROP CONSTRAINT IF EXISTS semantic_measure_data_element_id_fkey;
ALTER TABLE context.semantic_measure DROP COLUMN IF EXISTS data_element_id;
ALTER TABLE context.semantic_dimension DROP CONSTRAINT IF EXISTS semantic_dimension_data_element_id_fkey;
ALTER TABLE context.semantic_dimension DROP COLUMN IF EXISTS data_element_id;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)

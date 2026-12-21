"""context.data_element — reusable business value-domain standard (DF-36).

A "data element" declares a business value-domain once (base type, unit, decimals, format, regex,
min/max, length, example) at the Data Space level; dimensions, measures and the glossary can share
it, and the agent's planner reads it as value-domain vocabulary. Mirrors context.business_condition
(DF-28). No FK to the hot semantic tables in v1 (DF-36b adds the measure/dimension references).

Idempotent (IF NOT EXISTS): runs on a fresh install (baseline without the table) and an existing one.

Revision ID: v3_0104
Revises: v3_0103
"""

from alembic import op

revision = "v3_0104"
down_revision = "v3_0103"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;

CREATE TABLE IF NOT EXISTS context.data_element (
  id uuid NOT NULL,
  org_id uuid NOT NULL,
  data_space_id uuid NOT NULL,
  code text NOT NULL,
  name text NOT NULL,
  description text,
  base_type text NOT NULL,
  unit text,
  decimals smallint,
  format text,
  min_value numeric,
  max_value numeric,
  min_length integer,
  max_length integer,
  validation_pattern text,
  allowed_values text[] NOT NULL DEFAULT '{}',
  example_value text,
  status text NOT NULL DEFAULT 'draft',
  created_at timestamptz NOT NULL DEFAULT now(),
  created_by uuid,
  updated_at timestamptz NOT NULL DEFAULT now(),
  updated_by uuid,
  CONSTRAINT data_element_pkey PRIMARY KEY (id),
  CHECK (base_type IN ('text','integer','decimal','boolean','date','timestamp','enum')),
  CHECK (status IN ('draft','active','retired'))
);

CREATE UNIQUE INDEX IF NOT EXISTS data_element_data_space_id_code_key
  ON context.data_element (data_space_id, code) WHERE status <> 'retired';

ALTER TABLE context.data_element ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS org_isolation ON context.data_element;
CREATE POLICY org_isolation ON context.data_element
  USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
  WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);

GRANT SELECT, INSERT, UPDATE, DELETE ON context.data_element TO svc_context;
GRANT SELECT ON context.data_element TO context_read;

RESET ROLE;
"""

DOWN = """
SET LOCAL ROLE da_owner;
DROP TABLE IF EXISTS context.data_element;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)

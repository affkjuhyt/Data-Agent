"""The copy of a job's table version with renamed columns (UC-04-07, AC-04-07-01).

public.da_copy_version_renamed(name, from, to, renames) copies the current version of a workspace
table to a new version table with the columns a source renamed under their new names, through the
SECURITY DEFINER boundary worker-ingest writes the workspace by (svc_ingest has no DDL there).
worker-ingest then points the view at it (da_swap_version) and loads the rows held in the DLQ.

Fresh installs get the same from the generated dataagent.sql; every statement is idempotent.

Revision ID: v3_0072
Revises: v3_0071
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0072"
down_revision = "v3_0071"
branch_labels = None
depends_on = None

SQL = r"""
SET LOCAL ROLE da_owner;
CREATE OR REPLACE FUNCTION public.da_copy_version_renamed(
  p_name text,
  p_from text,
  p_to text,
  p_renames jsonb
) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $fn$
DECLARE
  org uuid;
  base text;
  version_name text;
  old_name text;
  new_name text;
BEGIN
  IF p_name !~ '^[a-z][a-z0-9_]{0,62}$' OR p_name ~ '__v[0-9]+$' THEN
    RAISE EXCEPTION 'invalid workspace name';
  END IF;
  org := NULLIF(current_setting('app.org_id', true), '')::uuid;
  IF org IS NULL THEN
    RAISE EXCEPTION 'no organisation set for this session';
  END IF;
  IF EXISTS (SELECT 1 FROM catalog.dataset d WHERE d.schema_name = 'workspace'
             AND d.table_name = p_name AND d.org_id <> org) THEN
    RAISE EXCEPTION 'workspace.% belongs to another organisation', p_name;
  END IF;
  base := CASE WHEN length(p_name) <= 54 THEN p_name
               ELSE left(p_name, 38) || '_' || left(encode(sha256(convert_to(p_name, 'UTF8')), 'hex'), 16)
          END;
  version_name := '^' || base || '__v[0-9]{1,5}$';
  IF p_to !~ version_name OR to_regclass(format('workspace.%I', p_to)) IS NOT NULL THEN
    RAISE EXCEPTION 'invalid new version table name';
  END IF;
  IF (p_from <> p_name AND p_from !~ version_name)
     OR to_regclass(format('workspace.%I', p_from)) IS NULL THEN
    RAISE EXCEPTION 'invalid source version table';
  END IF;
  IF jsonb_typeof(p_renames) <> 'object' OR p_renames = '{}'::jsonb THEN
    RAISE EXCEPTION 'no columns to rename';
  END IF;
  EXECUTE format('CREATE TABLE workspace.%I AS SELECT * FROM workspace.%I', p_to, p_from);
  FOR old_name, new_name IN SELECT key, value #>> '{}' FROM jsonb_each(p_renames)
  LOOP
    IF old_name !~ '^[a-z][a-z0-9_]{0,62}$' OR new_name !~ '^[a-z][a-z0-9_]{0,62}$' THEN
      RAISE EXCEPTION 'invalid column name';
    END IF;
    EXECUTE format('ALTER TABLE workspace.%I RENAME COLUMN %I TO %I', p_to, old_name, new_name);
  END LOOP;
  EXECUTE format('GRANT SELECT ON TABLE workspace.%I TO svc_query', p_to);
END
$fn$;
ALTER FUNCTION public.da_copy_version_renamed(text, text, text, jsonb) OWNER TO da_owner;
GRANT EXECUTE ON FUNCTION public.da_copy_version_renamed(text, text, text, jsonb) TO svc_ingest;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


DOWN = r"""
SET LOCAL ROLE da_owner;
DROP FUNCTION IF EXISTS public.da_copy_version_renamed(text, text, text, jsonb);
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

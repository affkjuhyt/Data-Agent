"""An appended row is read as the table's own column type, not the payload's.

v3_0082's set-based insert cast each value to the type the caller sent. A DLQ row held for a
renamed column comes back with every column as text, so loading it into the job's typed table
failed (text into numeric), where the row-by-row INSERT it replaced read a quoted literal as the
column's type. Same signature, owner and grants; fresh installs get it from dataagent.sql.

Revision ID: v3_0085
Revises: v3_0084
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0085"
down_revision = "v3_0084"
branch_labels = None
depends_on = None

SQL = r"""
SET LOCAL ROLE da_owner;
CREATE OR REPLACE FUNCTION public.da_materialize_upload(
  p_table_name text,
  p_columns jsonb,
  p_rows jsonb,
  p_replace boolean DEFAULT false,
  p_schema text DEFAULT 'workspace'
) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $fn$
DECLARE
  sch text;
  column_def text := '';
  column_names text := '';
  select_list text;
  item jsonb;
  first_column boolean := true;
BEGIN
  sch := public.da_checked_schema(p_schema);
  IF p_table_name !~ '^[a-z][a-z0-9_]{0,62}$' THEN
    RAISE EXCEPTION 'invalid upload table name';
  END IF;
  IF jsonb_array_length(p_columns) = 0 OR jsonb_array_length(p_columns) > 2000 THEN
    RAISE EXCEPTION 'invalid upload columns';
  END IF;
  FOR item IN SELECT column_item FROM jsonb_array_elements(p_columns) AS elements(column_item)
  LOOP
    IF (item->>'name') !~ '^[a-z][a-z0-9_]{0,62}$' THEN
      RAISE EXCEPTION 'invalid upload column name';
    END IF;
    IF (item->>'type') NOT IN ('text', 'numeric', 'boolean', 'date', 'timestamptz', 'jsonb') THEN
      RAISE EXCEPTION 'invalid upload column type';
    END IF;
    IF NOT first_column THEN
      column_def := column_def || ', ';
      column_names := column_names || ', ';
    END IF;
    first_column := false;
    column_def := column_def || format('%I %s', item->>'name', item->>'type');
    column_names := column_names || format('%I', item->>'name');
  END LOOP;
  IF p_replace OR to_regclass(format('%I.%I', sch, p_table_name)) IS NULL THEN
    EXECUTE format('DROP TABLE IF EXISTS %I.%I', sch, p_table_name);
    EXECUTE format('CREATE TABLE %I.%I (%s)', sch, p_table_name, column_def);
    EXECUTE format('GRANT SELECT ON TABLE %I.%I TO svc_query', sch, p_table_name);
  ELSE
    -- RES-18: an append whose source gained a column adds it (earlier rows hold NULL); a column
    -- the source dropped stays and is NULL from now on. A retyped column is refused by the caller.
    FOR item IN SELECT column_item FROM jsonb_array_elements(p_columns) AS elements(column_item)
    LOOP
      IF NOT EXISTS (
        SELECT 1 FROM pg_attribute
        WHERE attrelid = to_regclass(format('%I.%I', sch, p_table_name))
          AND attname = item->>'name' AND attnum > 0 AND NOT attisdropped
      ) THEN
        EXECUTE format('ALTER TABLE %I.%I ADD COLUMN %I %s',
                       sch, p_table_name, item->>'name', item->>'type');
      END IF;
    END LOOP;
  END IF;
  -- Every row is an array of one value per column, as a row-by-row INSERT required.
  IF EXISTS (
    SELECT 1 FROM jsonb_array_elements(p_rows) AS r(row_item)
    WHERE jsonb_typeof(row_item) <> 'array'
       OR jsonb_array_length(row_item) <> jsonb_array_length(p_columns)
  ) THEN
    RAISE EXCEPTION 'invalid upload row';
  END IF;
  -- One INSERT ... SELECT for the batch: each value is its JSON element's text, '' or null is
  -- NULL, read as the table's own column type, as a quoted literal of a row-by-row INSERT was.
  -- Not the payload's type: a held DLQ row comes back all text into a typed table.
  SELECT string_agg(
           format('NULLIF(r.row_item->>%s, '''')::%s', i - 1,
                  format_type(a.atttypid, a.atttypmod)),
           ', ' ORDER BY i)
    INTO select_list
    FROM jsonb_array_elements(p_columns) WITH ORDINALITY AS t(c, i)
    JOIN pg_attribute a
      ON a.attrelid = to_regclass(format('%I.%I', sch, p_table_name))
     AND a.attname = c->>'name' AND a.attnum > 0 AND NOT a.attisdropped;
  EXECUTE format(
    'INSERT INTO %I.%I (%s) SELECT %s FROM jsonb_array_elements($1) WITH ORDINALITY'
    ' AS r(row_item, n) ORDER BY r.n',
    sch, p_table_name, column_names, select_list
  ) USING p_rows;
END
$fn$;
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(sa.text(SQL))


DOWN = r"""
SET LOCAL ROLE da_owner;
CREATE OR REPLACE FUNCTION public.da_materialize_upload(
  p_table_name text,
  p_columns jsonb,
  p_rows jsonb,
  p_replace boolean DEFAULT false,
  p_schema text DEFAULT 'workspace'
) RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $fn$
DECLARE
  sch text;
  column_def text := '';
  column_names text := '';
  select_list text;
  item jsonb;
  first_column boolean := true;
BEGIN
  sch := public.da_checked_schema(p_schema);
  IF p_table_name !~ '^[a-z][a-z0-9_]{0,62}$' THEN
    RAISE EXCEPTION 'invalid upload table name';
  END IF;
  IF jsonb_array_length(p_columns) = 0 OR jsonb_array_length(p_columns) > 2000 THEN
    RAISE EXCEPTION 'invalid upload columns';
  END IF;
  FOR item IN SELECT column_item FROM jsonb_array_elements(p_columns) AS elements(column_item)
  LOOP
    IF (item->>'name') !~ '^[a-z][a-z0-9_]{0,62}$' THEN
      RAISE EXCEPTION 'invalid upload column name';
    END IF;
    IF (item->>'type') NOT IN ('text', 'numeric', 'boolean', 'date', 'timestamptz', 'jsonb') THEN
      RAISE EXCEPTION 'invalid upload column type';
    END IF;
    IF NOT first_column THEN
      column_def := column_def || ', ';
      column_names := column_names || ', ';
    END IF;
    first_column := false;
    column_def := column_def || format('%I %s', item->>'name', item->>'type');
    column_names := column_names || format('%I', item->>'name');
  END LOOP;
  IF p_replace OR to_regclass(format('%I.%I', sch, p_table_name)) IS NULL THEN
    EXECUTE format('DROP TABLE IF EXISTS %I.%I', sch, p_table_name);
    EXECUTE format('CREATE TABLE %I.%I (%s)', sch, p_table_name, column_def);
    EXECUTE format('GRANT SELECT ON TABLE %I.%I TO svc_query', sch, p_table_name);
  ELSE
    -- RES-18: an append whose source gained a column adds it (earlier rows hold NULL); a column
    -- the source dropped stays and is NULL from now on. A retyped column is refused by the caller.
    FOR item IN SELECT column_item FROM jsonb_array_elements(p_columns) AS elements(column_item)
    LOOP
      IF NOT EXISTS (
        SELECT 1 FROM pg_attribute
        WHERE attrelid = to_regclass(format('%I.%I', sch, p_table_name))
          AND attname = item->>'name' AND attnum > 0 AND NOT attisdropped
      ) THEN
        EXECUTE format('ALTER TABLE %I.%I ADD COLUMN %I %s',
                       sch, p_table_name, item->>'name', item->>'type');
      END IF;
    END LOOP;
  END IF;
  -- Every row is an array of one value per column, as a row-by-row INSERT required.
  IF EXISTS (
    SELECT 1 FROM jsonb_array_elements(p_rows) AS r(row_item)
    WHERE jsonb_typeof(row_item) <> 'array'
       OR jsonb_array_length(row_item) <> jsonb_array_length(p_columns)
  ) THEN
    RAISE EXCEPTION 'invalid upload row';
  END IF;
  -- One INSERT ... SELECT for the batch (13/12/2026): each value is its JSON element's text, ''
  -- or null is NULL, and the column's type reads the text as the quoted literal of the earlier
  -- row-by-row INSERTs was read: the same table, 6.5x faster on 5 000 rows of 8 columns
  -- (tests/integration/migrate/test_materialize_upload.py holds both to the same rows).
  SELECT string_agg(format('NULLIF(r.row_item->>%s, '''')::%s', i - 1, c->>'type'), ', ' ORDER BY i)
    INTO select_list
    FROM jsonb_array_elements(p_columns) WITH ORDINALITY AS t(c, i);
  EXECUTE format(
    'INSERT INTO %I.%I (%s) SELECT %s FROM jsonb_array_elements($1) WITH ORDINALITY'
    ' AS r(row_item, n) ORDER BY r.n',
    sch, p_table_name, column_names, select_list
  ) USING p_rows;
END
$fn$;
RESET ROLE;
"""


def downgrade() -> None:
    op.execute(sa.text(DOWN))

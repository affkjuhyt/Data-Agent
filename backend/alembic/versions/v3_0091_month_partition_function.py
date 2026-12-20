"""Monthly partitions survive rows that reached the default partition first (PL-30).

da_ensure_month_partitions ran only at install, and CREATE … PARTITION OF fails once the default
partition holds a row of that month. The function now builds such a month apart, moves its rows out
of the default partition and attaches it; the CronJob partition-maintenance calls it daily. EXECUTE
leaves PUBLIC. Applied to dataagent and its audit database, then called once in each.

A fresh install gets the same from the generated DDL (backend/schema/csdl/gen_ddl.py).

Revision ID: v3_0091
Revises: v3_0090
"""

import psycopg
from alembic import op

revision = "v3_0091"
down_revision = "v3_0090"
branch_labels = None
depends_on = None

NEW = r"""
-- D5.3: monthly partitions for the current month and the next `months_ahead`, for every table
-- partitioned by month; the CronJob partition-maintenance calls it daily (deploy/k8s/*/job/).
-- Rows that reached the default partition before their month existed would make CREATE … PARTITION
-- OF fail, so that month is built apart, the rows moved into it, then attached. Built apart, the
-- table has none of the parent's triggers yet: audit.chain_hash would rewrite a moved row's hash.
-- The default partition's own triggers are off for the move: a guard that refuses DELETE
-- (governance.model_route_decision_guard) would otherwise stop every table's month.
CREATE OR REPLACE FUNCTION public.da_ensure_month_partitions(months_ahead integer DEFAULT 3)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $fn$
DECLARE
  parent record;
  m date;
  part text;
  lo timestamptz;
  hi timestamptz;
  moved_rows boolean;
  created integer := 0;
BEGIN
  FOR parent IN
    SELECT n.nspname AS schema_name, c.relname AS table_name, a.attname AS key_column,
           (SELECT d.relname FROM pg_inherits i JOIN pg_class d ON d.oid = i.inhrelid
            WHERE i.inhparent = c.oid AND pg_get_expr(d.relpartbound, d.oid) = 'DEFAULT') AS default_part,
           (SELECT string_agg(quote_ident(attname), ', ' ORDER BY attnum) FROM pg_attribute
            WHERE attrelid = c.oid AND attnum > 0 AND NOT attisdropped AND attgenerated = '') AS columns
    FROM pg_partitioned_table p
    JOIN pg_class c ON c.oid = p.partrelid
    JOIN pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = p.partattrs[0]
    WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
  LOOP
    FOR i IN 0..months_ahead LOOP
      m := (date_trunc('month', now() AT TIME ZONE 'UTC') + make_interval(months => i))::date;
      part := format('%s_%s', parent.table_name, to_char(m, 'YYYYMM'));
      CONTINUE WHEN to_regclass(format('%I.%I', parent.schema_name, part)) IS NOT NULL;
      lo := m::timestamp AT TIME ZONE 'UTC';
      hi := (m + interval '1 month')::timestamp AT TIME ZONE 'UTC';
      moved_rows := false;
      IF parent.default_part IS NOT NULL THEN
        EXECUTE format('SELECT EXISTS (SELECT 1 FROM %I.%I WHERE %I >= %L AND %I < %L)',
          parent.schema_name, parent.default_part, parent.key_column, lo, parent.key_column, hi)
          INTO moved_rows;
      END IF;
      IF moved_rows THEN
        EXECUTE format('CREATE TABLE %I.%I (LIKE %I.%I INCLUDING DEFAULTS INCLUDING CONSTRAINTS'
          ' INCLUDING GENERATED)', parent.schema_name, part, parent.schema_name, parent.table_name);
        EXECUTE format('ALTER TABLE %I.%I DISABLE TRIGGER USER', parent.schema_name, parent.default_part);
        EXECUTE format('WITH moved AS (DELETE FROM %I.%I WHERE %I >= %L AND %I < %L RETURNING %s)'
          ' INSERT INTO %I.%I (%s) SELECT %s FROM moved',
          parent.schema_name, parent.default_part, parent.key_column, lo, parent.key_column, hi,
          parent.columns, parent.schema_name, part, parent.columns, parent.columns);
        EXECUTE format('ALTER TABLE %I.%I ENABLE TRIGGER USER', parent.schema_name, parent.default_part);
        EXECUTE format('ALTER TABLE %I.%I ATTACH PARTITION %I.%I FOR VALUES FROM (%L) TO (%L)',
          parent.schema_name, parent.table_name, parent.schema_name, part, lo, hi);
      ELSE
        EXECUTE format('CREATE TABLE %I.%I PARTITION OF %I.%I FOR VALUES FROM (%L) TO (%L)',
          parent.schema_name, part, parent.schema_name, parent.table_name, lo, hi);
      END IF;
      created := created + 1;
    END LOOP;
  END LOOP;
  RETURN created;
END
$fn$;
"""

OLD = r"""
-- D5.3: monthly partitions for the current month and the next `months_ahead`, for every table
-- partitioned by month (default partitions catch rows before a month exists).
CREATE OR REPLACE FUNCTION public.da_ensure_month_partitions(months_ahead integer DEFAULT 3)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $fn$
DECLARE
  parent record;
  m date;
  part text;
  created integer := 0;
BEGIN
  FOR parent IN
    SELECT n.nspname AS schema_name, c.relname AS table_name
    FROM pg_partitioned_table p
    JOIN pg_class c ON c.oid = p.partrelid
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
  LOOP
    FOR i IN 0..months_ahead LOOP
      m := (date_trunc('month', now() AT TIME ZONE 'UTC') + make_interval(months => i))::date;
      part := format('%s_%s', parent.table_name, to_char(m, 'YYYYMM'));
      IF to_regclass(format('%I.%I', parent.schema_name, part)) IS NULL THEN
        EXECUTE format(
          'CREATE TABLE %I.%I PARTITION OF %I.%I FOR VALUES FROM (%L) TO (%L)',
          parent.schema_name, part, parent.schema_name, parent.table_name,
          m::timestamptz, (m + interval '1 month')::timestamptz);
        created := created + 1;
      END IF;
    END LOOP;
  END LOOP;
  RETURN created;
END
$fn$;
"""

REVOKE = "REVOKE EXECUTE ON FUNCTION public.da_ensure_month_partitions(integer) FROM PUBLIC;"
GRANT = "GRANT EXECUTE ON FUNCTION public.da_ensure_month_partitions(integer) TO PUBLIC;"


def _both(sql: str) -> None:
    op.execute(sql)
    url = op.get_bind().engine.url
    server = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    with psycopg.connect(**server, dbname=f"{url.database}_audit") as audit:
        audit.execute(sql)


def upgrade() -> None:
    _both(
        f"SET LOCAL ROLE da_owner; {NEW}\n{REVOKE}\n"
        "SELECT public.da_ensure_month_partitions(3); RESET ROLE;"
    )


def downgrade() -> None:
    _both(f"SET LOCAL ROLE da_owner; {OLD}\n{GRANT}\nRESET ROLE;")

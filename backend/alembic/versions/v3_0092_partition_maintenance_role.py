"""svc_partition_maint: the CronJob partition-maintenance's own login, EXECUTE on one function.

The job called public.da_ensure_month_partitions as the cluster admin. The function runs as
da_owner (SECURITY DEFINER), so its caller needs nothing but EXECUTE and CONNECT; db-init gives the
role its password and CONNECT (deploy/docker/sql/grant-roles.sql). Both databases.

A fresh install gets the same from the generated DDL (backend/schema/csdl/gen_ddl.py).

Revision ID: v3_0092
Revises: v3_0091
"""

import psycopg
from alembic import op

revision = "v3_0092"
down_revision = "v3_0091"
branch_labels = None
depends_on = None

ROLE = """
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'svc_partition_maint') THEN
    CREATE ROLE svc_partition_maint NOLOGIN NOSUPERUSER NOBYPASSRLS;
  END IF;
END $$;
"""
FUNCTION = "public.da_ensure_month_partitions(integer)"


def _both(sql: str) -> None:
    op.execute(sql)
    url = op.get_bind().engine.url
    server = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    with psycopg.connect(**server, dbname=f"{url.database}_audit") as audit:
        audit.execute(sql)


def upgrade() -> None:
    op.execute(ROLE)
    _both(f"GRANT EXECUTE ON FUNCTION {FUNCTION} TO svc_partition_maint")


def downgrade() -> None:
    _both(f"REVOKE EXECUTE ON FUNCTION {FUNCTION} FROM svc_partition_maint")

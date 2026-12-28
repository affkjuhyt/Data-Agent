"""A module only appends to its outbox: svc_<schema> loses UPDATE and DELETE on <schema>.outbox (PL-37).

The relay alone marks an event published or failed; until now the module that wrote an event, an
`audit.requested` among them, could still edit or delete it first. Both databases, every outbox
whose service role exists; REVOKE of a privilege not held is a no-op, so this is idempotent.

Revision ID: v3_0110
Revises: v3_0109
"""

import psycopg
from alembic import op

revision = "v3_0110"
down_revision = "v3_0109"
branch_labels = None
depends_on = None

EACH_OUTBOX = """
SET LOCAL ROLE da_owner;
DO $$
DECLARE s text;
BEGIN
  FOR s IN
    SELECT t.schemaname FROM pg_tables t JOIN pg_roles r ON r.rolname = 'svc_' || t.schemaname
    WHERE t.tablename = 'outbox'
  LOOP
    EXECUTE format('{verb} UPDATE, DELETE ON %I.outbox {direction} %I', s, 'svc_' || s);
  END LOOP;
END $$;
RESET ROLE;
"""
UP = EACH_OUTBOX.format(verb="REVOKE", direction="FROM")
DOWN = EACH_OUTBOX.format(verb="GRANT", direction="TO")


def _audit(statement: str) -> None:
    url = op.get_bind().engine.url
    server = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    with psycopg.connect(**server, dbname=f"{url.database}_audit") as audit:
        audit.execute(statement)


def upgrade() -> None:
    op.execute(UP)
    _audit(UP)


def downgrade() -> None:
    op.execute(DOWN)
    _audit(DOWN)

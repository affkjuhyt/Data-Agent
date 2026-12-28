"""org.organization_count(): the api assigns an agent role to a provider's model only while the
installation has one organisation, since one LiteLLM serves them all (D116). Idempotent.

Revision ID: v3_0111
Revises: v3_0109
"""

from alembic import op

revision = "v3_0111"
down_revision = "v3_0109"
branch_labels = None
depends_on = None

UP = """
SET LOCAL ROLE da_owner;
CREATE OR REPLACE FUNCTION org.organization_count() RETURNS bigint
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM org.organization
$$;
REVOKE EXECUTE ON FUNCTION org.organization_count() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION org.organization_count() TO svc_governance;
RESET ROLE;
"""

DOWN = """
SET LOCAL ROLE da_owner;
DROP FUNCTION IF EXISTS org.organization_count();
RESET ROLE;
"""


def upgrade() -> None:
    op.execute(UP)


def downgrade() -> None:
    op.execute(DOWN)

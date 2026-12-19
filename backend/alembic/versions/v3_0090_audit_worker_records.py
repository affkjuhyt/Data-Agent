"""svc_audit_worker appends audit.requested events to the audit log (PL-27).

The api, worker and triggers wrote audit.requested to their outboxes and nothing consumed it;
worker-agent now copies each into audit.audit_log (services/worker_agent/audit_requests.py). The
role gets INSERT only: chain_hash sets seq and hash, and it still never updates or deletes a row.

A fresh install gets the same grant from the generated dataagent_audit.sql (routines/audit.sql).

Revision ID: v3_0090
Revises: v3_0089
"""

import psycopg
from alembic import op

revision = "v3_0090"
down_revision = "v3_0089"
branch_labels = None
depends_on = None


def _audit(statement: str) -> None:
    url = op.get_bind().engine.url
    server = {"host": url.host, "port": url.port, "user": url.username, "password": url.password}
    with psycopg.connect(**server, dbname=f"{url.database}_audit") as audit:
        audit.execute(f"SET LOCAL ROLE da_owner; {statement}; RESET ROLE;")


def upgrade() -> None:
    _audit("GRANT INSERT ON audit.audit_log TO svc_audit_worker")


def downgrade() -> None:
    _audit("REVOKE INSERT ON audit.audit_log FROM svc_audit_worker")

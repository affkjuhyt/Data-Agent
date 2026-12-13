"""Remove the executive vault (decided 13/12/2026: P16, Lớp riêng lãnh đạo, is dropped outright).

What a cluster migrated before this revision still has, and the generated dataagent.sql no
longer does:
- schema exec (10 tables, its outbox and its functions) and the roles svc_exec, svc_exec_worker,
  exec_read;
- exec.outbox in integration.v_outbox_dead, which is rebuilt first from the outboxes that stay,
  so dropping the schema does not take the view with it;
- the knowledge layer's P16 values: page kind 'hypothesis' (and its pairing with subject_kind
  'exec_publication'), version origin 'exec_publish', source kind 'exec_publication', the
  {{hyp:…}} token context.knowledge_strip_tokens let through, and the source guard's
  hypothesis-only rule;
- the five exec.* tools of agent.tool_def and UC-16-* in the use cases of the others;
- the capability exec_vault in the roles that carry it.

No code path wrote a hypothesis page or an exec_* knowledge row (the drafter of
exec.publication.requested was never built), so no row holds one; if one does, adding the
narrower CHECK fails and the migration stops rather than rewriting the row. The constraints are
named as the baseline's routines named them, which is also what PostgreSQL names the generated
ones of a fresh install. Idempotent: on a fresh install, whose baseline never had exec, only the
CHECKs, the two functions and the view are written again, unchanged.

The api's Transit keys (exec-cond-*) stay in OpenBao until an operator removes them: deploy no
longer enables the transit mount nor lets the api use it.

Revision ID: v3_0086
Revises: v3_0085
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0086"
down_revision = "v3_0085"
branch_labels = None
depends_on = None

# As v3_0038 builds it, with v3_0039's security_invoker, from every outbox but exec's.
DEAD_VIEW = r"""
DO $$
DECLARE body text;
BEGIN
  SELECT string_agg(format(
           'SELECT %L AS schema_name, id, org_id, aggregate_type, aggregate_id, event_type,'
           ' attempts, last_error, created_at, dead_at FROM %I.outbox WHERE dead_at IS NOT NULL'
           ' AND org_id = NULLIF(current_setting(''app.org_id'', true), '''')::uuid',
           table_schema, table_schema), ' UNION ALL ' ORDER BY table_schema)
    INTO body
    FROM information_schema.tables
   WHERE table_name = 'outbox' AND table_type = 'BASE TABLE' AND table_schema <> 'exec';
  EXECUTE 'CREATE OR REPLACE VIEW integration.v_outbox_dead WITH (security_invoker = true) AS '
          || body;
END $$;
"""

KNOWLEDGE = r"""
ALTER TABLE context.knowledge_page DROP CONSTRAINT IF EXISTS knowledge_page_kind_check;
ALTER TABLE context.knowledge_page ADD CONSTRAINT knowledge_page_kind_check
  CHECK (kind IN ('metric','entity','source','topic'));
ALTER TABLE context.knowledge_page DROP CONSTRAINT IF EXISTS knowledge_page_kind_subject_check;
ALTER TABLE context.knowledge_page ADD CONSTRAINT knowledge_page_kind_subject_check CHECK (
  (kind = 'metric' AND subject_kind = 'metric')
  OR (kind = 'entity' AND subject_kind IN ('organization','product','segment','branch','channel'))
  OR (kind = 'source' AND subject_kind IN ('dataset','document_collection','crawl_source'))
  OR (kind = 'topic' AND subject_kind = 'topic')
);
ALTER TABLE context.knowledge_page_version
  DROP CONSTRAINT IF EXISTS knowledge_page_version_origin_check;
ALTER TABLE context.knowledge_page_version ADD CONSTRAINT knowledge_page_version_origin_check
  CHECK (origin IN ('ingest','lint_fix','saveback','manual'));
ALTER TABLE context.knowledge_source_link
  DROP CONSTRAINT IF EXISTS knowledge_source_link_source_kind_check;
ALTER TABLE context.knowledge_source_link ADD CONSTRAINT knowledge_source_link_source_kind_check
  CHECK (source_kind IN ('conflict_claim','dataset_version','document_version','document_chunk',
                         'metric_version','answer','glossary_term','knowledge_page'));

-- The text left once every allowed token is removed: {{claim:a}}, {{metric:…}}, {{agg:…}} and
-- [[slug]]. Any digit or brace left over is a hand-written number or a malformed placeholder
-- (BR-162).
CREATE OR REPLACE FUNCTION context.knowledge_strip_tokens(content text)
RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT regexp_replace(content,
    '\{\{(?:metric|agg):[a-z0-9_]+(?:\|[a-z_]+=[^|{}]+)*\}\}'
    '|\{\{claim:[a-z][a-z0-9_]{0,31}\}\}'
    '|\[\[[a-z0-9][a-z0-9-]{1,79}\]\]',
    '', 'g')
$$;

-- Sources are fixed once the version leaves draft (BR-164); a document or page source is kept at
-- least as classified as what it cites (BR-163), as v3_0083 wrote it, less the P16 rule.
CREATE OR REPLACE FUNCTION context.knowledge_source_link_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_status text; v_floor text;
BEGIN
  IF NEW.source_kind = 'document_version' THEN
    SELECT CASE WHEN c.pii_policy = 'keep_for_authorized' THEN 'confidential' ELSE 'internal' END
      INTO v_floor
      FROM document.document d JOIN document.collection c ON c.id = d.collection_id
     WHERE d.id = NEW.source_ref;
  ELSIF NEW.source_kind = 'knowledge_page' THEN
    SELECT classification INTO v_floor FROM context.knowledge_page WHERE id = NEW.source_ref;
  END IF;
  IF v_floor IS NOT NULL
     AND context.classification_rank(v_floor) > context.classification_rank(NEW.classification) THEN
    NEW.classification := v_floor;
  END IF;
  SELECT v.status INTO v_status
    FROM context.knowledge_page_version v
   WHERE v.id = NEW.page_version_id;
  IF FOUND AND v_status <> 'draft' THEN
    RAISE EXCEPTION 'Chỉ thêm nguồn vào phiên bản còn draft (BR-164)' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
"""

TOOLS_AND_CAPABILITIES = r"""
DELETE FROM agent.tool_def WHERE code LIKE 'exec.%';
UPDATE agent.tool_def
   SET use_cases = ARRAY(SELECT u FROM unnest(use_cases) AS u WHERE u NOT LIKE 'UC-16-%'),
       updated_at = now()
 WHERE EXISTS (SELECT 1 FROM unnest(use_cases) AS u WHERE u LIKE 'UC-16-%');
UPDATE org.role SET capabilities = array_remove(capabilities, 'exec_vault')
 WHERE 'exec_vault' = ANY (capabilities);
"""

# The roles are cluster-wide: what they own or were granted in this database goes first. A
# deploy that still lists svc_exec would only recreate an empty login role.
ROLES = """
DO $$
DECLARE r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['svc_exec', 'svc_exec_worker', 'exec_read'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('DROP OWNED BY %I', r);
      EXECUTE format('DROP ROLE %I', r);
    END IF;
  END LOOP;
END $$;
"""


def upgrade() -> None:
    sql = [
        "SET LOCAL ROLE da_owner;",
        DEAD_VIEW,
        "DROP SCHEMA IF EXISTS exec CASCADE;",
        KNOWLEDGE,
        TOOLS_AND_CAPABILITIES,
        "RESET ROLE;",
        ROLES,
    ]
    # op.execute wraps a string in text(), where a colon reads as a bind parameter.
    op.execute(sa.text("\n".join(sql).replace(":", "\\:")))


def downgrade() -> None:
    # The exec schema and its data are gone for good; the revisions below write nothing to them,
    # so going back leaves the narrower knowledge CHECKs and no schema, and upgrading again is safe.
    pass

"""A document or page source is kept at least as classified as what it cites (18/12/2026).

The guard trigger of context.knowledge_source_link now raises a document source to its
collection's floor (keep_for_authorized: confidential, else internal) and a page source to that
page's classification, whoever writes it (BR-163): the api took the writer's label, and the lint
fix and the composer copy labels forward. BACKFILL raises the links written before, pages citing
pages until nothing moves; each update re-scopes its page through knowledge_source_link_policy.
tests/integration/migrate/test_context.py runs BACKFILL on under-labelled links.

Fresh installs get the function from the generated dataagent.sql.

Revision ID: v3_0083
Revises: v3_0082
"""

import sqlalchemy as sa
from alembic import op

revision = "v3_0083"
down_revision = "v3_0082"
branch_labels = None
depends_on = None

GUARD = r"""
CREATE OR REPLACE FUNCTION context.knowledge_source_link_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_status text; v_kind text; v_floor text;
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
  SELECT v.status, p.kind INTO v_status, v_kind
    FROM context.knowledge_page_version v JOIN context.knowledge_page p ON p.id = v.page_id
   WHERE v.id = NEW.page_version_id;
  IF FOUND AND v_status <> 'draft' THEN
    RAISE EXCEPTION 'Chỉ thêm nguồn vào phiên bản còn draft (BR-164)' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.source_kind = 'exec_publication' AND v_kind IS DISTINCT FROM 'hypothesis' THEN
    RAISE EXCEPTION 'Nguồn exec_publication chỉ dùng cho trang hypothesis (BR-194)' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
"""

BACKFILL = r"""
DO $backfill$
DECLARE moved integer;
BEGIN
  UPDATE context.knowledge_source_link l
     SET classification = f.floor, policy_updated_at = now()
    FROM (SELECT d.id,
                 CASE WHEN c.pii_policy = 'keep_for_authorized' THEN 'confidential' ELSE 'internal' END
                   AS floor
            FROM document.document d JOIN document.collection c ON c.id = d.collection_id) f
   WHERE l.source_kind = 'document_version' AND l.source_ref = f.id
     AND context.classification_rank(f.floor) > context.classification_rank(l.classification);
  -- A page raised above re-scopes, so a page citing it may now sit under it: repeat.
  FOR attempt IN 1..50 LOOP
    UPDATE context.knowledge_source_link l
       SET classification = p.classification, policy_updated_at = now()
      FROM context.knowledge_page p
     WHERE l.source_kind = 'knowledge_page' AND l.source_ref = p.id
       AND context.classification_rank(p.classification) > context.classification_rank(l.classification);
    GET DIAGNOSTICS moved = ROW_COUNT;
    EXIT WHEN moved = 0;
  END LOOP;
END $backfill$;
"""


def upgrade() -> None:
    op.execute(sa.text("SET LOCAL ROLE da_owner;\n" + GUARD + BACKFILL + "RESET ROLE;"))


OLD_GUARD = r"""
CREATE OR REPLACE FUNCTION context.knowledge_source_link_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_status text; v_kind text;
BEGIN
  SELECT v.status, p.kind INTO v_status, v_kind
    FROM context.knowledge_page_version v JOIN context.knowledge_page p ON p.id = v.page_id
   WHERE v.id = NEW.page_version_id;
  IF FOUND AND v_status <> 'draft' THEN
    RAISE EXCEPTION 'Chỉ thêm nguồn vào phiên bản còn draft (BR-164)' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.source_kind = 'exec_publication' AND v_kind IS DISTINCT FROM 'hypothesis' THEN
    RAISE EXCEPTION 'Nguồn exec_publication chỉ dùng cho trang hypothesis (BR-194)' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
"""


def downgrade() -> None:
    # The raised labels stay: lowering them would widen who reads those pages.
    op.execute(sa.text("SET LOCAL ROLE da_owner;\n" + OLD_GUARD + "RESET ROLE;"))

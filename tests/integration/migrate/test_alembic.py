"""The Alembic chain the migrate Job runs: dataagent, then the audit database apart from it."""

import hashlib
import os
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg2
import psycopg2.errors
import pytest

from alembic.script import ScriptDirectory

pytestmark = pytest.mark.integration

ALEMBIC = Path(__file__).resolve().parents[3] / "backend" / "alembic"


def _db(dsn: str, name: str) -> str:
    return urlunsplit(urlsplit(dsn)._replace(path=f"/{name}"))


def _fresh(admin: str, *names: str) -> None:
    conn = psycopg2.connect(admin)
    conn.autocommit = True
    with conn.cursor() as cur:
        for name in names:
            cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        cur.execute(f'CREATE DATABASE "{names[0]}"')
    conn.close()


def _alembic(dsn: str, *args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ALEMBIC / "alembic.ini"), *args],
        env={**os.environ, "DATABASE_URL": dsn},
        check=True,
        cwd=ALEMBIC,
    )


def _one(dsn: str, query: str):
    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(query)
            return cur.fetchone()[0]
    finally:
        conn.close()


@pytest.fixture
def admin(ddl_server) -> str:
    return _db(ddl_server["dataagent"], "postgres")


def test_a_fresh_install_runs_the_whole_chain_and_puts_audit_apart(admin):
    # Every revision must apply on a database that never saw the legacy schema or its roles.
    _fresh(admin, "chain_fresh", "chain_fresh_audit")
    _alembic(_db(admin, "chain_fresh"), "upgrade", "head")
    head = ScriptDirectory(str(ALEMBIC)).get_current_head()
    assert _one(_db(admin, "chain_fresh"), "SELECT version_num FROM alembic_version") == head
    assert _one(_db(admin, "chain_fresh"), "SELECT to_regnamespace('audit') IS NULL") is True
    assert (
        _one(_db(admin, "chain_fresh_audit"), "SELECT to_regclass('audit.audit_log') IS NOT NULL")
        is True
    )


def test_a_cluster_with_audit_inside_dataagent_is_moved(admin):
    # The first baseline also applied the audit DDL to dataagent; v3_0002 moves it out.
    _fresh(admin, "chain_old", "chain_old_audit")
    old = _db(admin, "chain_old")
    _alembic(old, "upgrade", "v3_0001")
    conn = psycopg2.connect(old)
    with conn, conn.cursor() as cur:
        cur.execute((ALEMBIC / "sql" / "dataagent_audit.sql").read_text())
    conn.close()
    _alembic(old, "upgrade", "v3_0002")
    assert _one(old, "SELECT to_regnamespace('audit') IS NULL") is True
    assert (
        _one(_db(admin, "chain_old_audit"), "SELECT to_regclass('audit.audit_log') IS NOT NULL")
        is True
    )


def test_an_existing_audit_database_gets_the_export_job(admin):
    # A cluster upgraded before 12/10/2026 has the audit database without audit.export_job.
    _fresh(admin, "chain_export", "chain_export_audit")
    _alembic(_db(admin, "chain_export"), "upgrade", "v3_0005")
    audit = _db(admin, "chain_export_audit")
    conn = psycopg2.connect(audit)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DROP TABLE audit.export_job")
    conn.close()
    _alembic(_db(admin, "chain_export"), "upgrade", "head")
    assert _one(audit, "SELECT to_regclass('audit.export_job') IS NOT NULL") is True
    assert (
        _one(audit, "SELECT relrowsecurity FROM pg_class WHERE oid = 'audit.export_job'::regclass")
        is True
    )
    assert (
        _one(audit, "SELECT has_table_privilege('svc_audit', 'audit.export_job', 'INSERT')") is True
    )


def test_the_decisions_of_12_10_apply_to_a_migrated_cluster(admin):
    _fresh(admin, "chain_1210", "chain_1210_audit")
    db, audit = _db(admin, "chain_1210"), _db(admin, "chain_1210_audit")
    _alembic(db, "upgrade", "v3_0008")
    # Put back what a cluster migrated before 12/10/2026 has (the baseline is generated today).
    for dsn, sql in (
        (audit, "DROP TABLE audit.outbox"),
        (db, "ALTER TABLE catalog.source DROP COLUMN writeback_tables"),
        (db, "ALTER TABLE pipeline.data_product DROP COLUMN owner_id"),
        (db, "ALTER TABLE ingest.quality_result DROP COLUMN acknowledged_note"),
        (db, "DROP INDEX conflict.source_authority_data_space_id_data_kind_key_2"),
    ):
        conn = psycopg2.connect(dsn)
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.close()
    _alembic(db, "upgrade", "head")
    assert _one(audit, "SELECT to_regclass('audit.outbox') IS NOT NULL") is True
    assert _one(audit, "SELECT has_table_privilege('svc_outbox_relay', 'audit.outbox', 'SELECT')")
    for schema, table, name in (
        ("catalog", "source", "writeback_tables"),
        ("pipeline", "data_product", "owner_id"),
        ("ingest", "quality_result", "acknowledged_note"),
    ):
        assert (
            _one(
                db,
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = "
                f"'{schema}' AND table_name = '{table}' AND column_name = '{name}'",
            )
            == 1
        )
    assert _one(
        db,
        "SELECT to_regclass('conflict.source_authority_data_space_id_data_kind_key_2') IS NOT NULL",
    )


def test_the_endpoint_batches_of_12_10_apply_to_a_migrated_cluster(admin):
    # v3_0011: what the A2 endpoints added on 12/10/2026 need, on a cluster at v3_0010.
    _fresh(admin, "chain_ep1210", "chain_ep1210_audit")
    db, audit = _db(admin, "chain_ep1210"), _db(admin, "chain_ep1210_audit")
    _alembic(db, "upgrade", "v3_0010")
    # Put back what a cluster migrated before v3_0011 has (the baseline is generated today).
    # Dropping a column also drops the CHECKs and the FK that name it.
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(
            """
            DROP TABLE agent.tool_def;
            ALTER TABLE agent.agent_def DROP COLUMN status_before_lock;
            ALTER TABLE agent.agent_def DROP CONSTRAINT agent_def_status_check,
              ADD CONSTRAINT agent_def_status_check
                CHECK (status IN ('draft','testing','running','paused','retired'));
            ALTER TABLE agent.agent_run DROP COLUMN retry_of;
            ALTER TABLE skill.skill_run DROP COLUMN mode;
            ALTER TABLE query.query_run DROP CONSTRAINT query_run_caller_kind_check,
              ADD CONSTRAINT query_run_caller_kind_check
                CHECK (caller_kind IN ('question','tile','skill_run','agent_run','pipeline',
                                       'period','eval','receipt_replay'));
            ALTER TABLE pipeline.data_mart DROP COLUMN suggested_dimensions;
            """
        )
    conn.close()
    _alembic(db, "upgrade", "head")
    for schema, table, name in (
        ("agent", "agent_def", "status_before_lock"),
        ("agent", "agent_run", "retry_of"),
        ("skill", "skill_run", "mode"),
        ("pipeline", "data_mart", "suggested_dimensions"),
    ):
        assert (
            _one(
                db,
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = "
                f"'{schema}' AND table_name = '{table}' AND column_name = '{name}'",
            )
            == 1
        ), (schema, table, name)
    assert _one(db, "SELECT count(*) FROM agent.tool_def") > 0
    assert _one(db, "SELECT has_table_privilege('svc_skill', 'agent.tool_def', 'SELECT')") is True
    assert _one(db, "SELECT has_table_privilege('svc_agent', 'agent.tool_def', 'INSERT')") is False

    def checks(table: str) -> str:
        return _one(
            db,
            "SELECT string_agg(pg_get_constraintdef(oid), ' | ') FROM pg_constraint"
            f" WHERE conrelid = '{table}'::regclass AND contype = 'c'",
        )

    assert "'locked'" in checks("agent.agent_def")
    assert "status_before_lock IS NOT NULL" in checks("agent.agent_def")
    assert "'ad_hoc'" in checks("query.query_run")
    assert "'try'" in checks("skill.skill_run")
    # The CHECKs are replaced, not added next to the old ones.
    assert _one(db, "SELECT count(*) FROM pg_constraint WHERE conname = 'agent_def_check'") == 1
    # The audit worker releases an approved export and writes it (v3_0034): it reads the log,
    # never changes it.
    assert (
        _one(audit, "SELECT has_table_privilege('svc_audit_worker', 'audit.export_job', 'SELECT')")
        is True
    )
    assert (
        _one(
            audit,
            "SELECT has_column_privilege('svc_audit_worker', 'audit.export_job', 'status',"
            " 'UPDATE')",
        )
        is True
    )
    assert (
        _one(audit, "SELECT has_table_privilege('svc_audit_worker', 'audit.audit_log', 'SELECT')")
        is True
    )
    assert (
        _one(audit, "SELECT has_table_privilege('svc_audit_worker', 'audit.audit_log', 'UPDATE')")
        is False
    )
    assert _one(audit, "SELECT count(*) FROM pg_policy WHERE polname = 'worker_decision_only'") == 0
    # RESTRICTIVE worker_export_steps and the trigger export_job_worker_step: the worker moves a
    # waiting export to queued (approved) or failed, a queued one to running, a running one to
    # ready with its file; nothing else of a job is its to change.
    org, requester, approver = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    waiting, waiting_too, queued = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    conn = psycopg2.connect(audit)
    try:
        with conn.cursor() as cur:
            for job, status in (
                (waiting, "waiting_approval"),
                (waiting_too, "waiting_approval"),
                (queued, "queued"),
            ):
                # The queued one is under BR-138's threshold: it runs without an approver.
                cur.execute(
                    "INSERT INTO audit.export_job (id, org_id, status, requested_by, row_count)"
                    " VALUES (%s, %s, %s, %s, %s)",
                    (str(job), str(org), status, str(requester), 10 if job == queued else 200000),
                )
            cur.execute("SET ROLE svc_audit_worker")
            cur.execute("SELECT set_config('app.org_id', %s, false)", (str(org),))
            cur.execute(
                "UPDATE audit.export_job SET status = 'queued', approved_by = %s,"
                " approved_at = now() WHERE id = %s",
                (str(approver), str(waiting)),
            )
            assert cur.rowcount == 1
            cur.execute("SAVEPOINT s")
            with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                cur.execute(  # a queued export is not ready before it was written
                    "UPDATE audit.export_job SET status = 'ready', object_key = 'k',"
                    " signature = 's', expires_at = now() WHERE id = %s",
                    (str(queued),),
                )
            cur.execute("ROLLBACK TO SAVEPOINT s")
            with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                cur.execute(  # the writer does not change who approved it
                    "UPDATE audit.export_job SET status = 'running', approved_by = %s"
                    " WHERE id = %s",
                    (str(approver), str(queued)),
                )
            cur.execute("ROLLBACK TO SAVEPOINT s")
            cur.execute(
                "UPDATE audit.export_job SET status = 'running' WHERE id = %s", (str(queued),)
            )
            cur.execute(
                "UPDATE audit.export_job SET status = 'ready', object_key = 'k',"
                " signature = 's', expires_at = now() WHERE id = %s RETURNING id",
                (str(queued),),
            )
            assert cur.fetchone() == (queued,)
            # A finished export is no longer the worker's to change.
            cur.execute(
                "UPDATE audit.export_job SET status = 'failed' WHERE id = %s", (str(queued),)
            )
            assert cur.rowcount == 0
            with pytest.raises(psycopg2.errors.InsufficientPrivilege):
                cur.execute(
                    "UPDATE audit.export_job SET status = 'queued' WHERE id = %s",
                    (str(waiting_too),),
                )
    finally:
        conn.rollback()
        conn.close()


def test_the_industry_packs_are_removed_from_a_migrated_cluster(admin):
    # v3_0017 (01/11/2026): a cluster migrated before it has schema pack, its roles, the columns
    # pointing into it and the pack values of a few CHECKs; the baseline is generated without them.
    _fresh(admin, "chain_packs", "chain_packs_audit")
    db = _db(admin, "chain_packs")
    _alembic(db, "upgrade", "v3_0016")
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE ROLE svc_pack NOLOGIN;
            CREATE ROLE pack_read NOLOGIN;
            GRANT pack_read TO svc_context;
            CREATE SCHEMA pack AUTHORIZATION da_owner;
            CREATE TABLE pack.industry_pack (id uuid PRIMARY KEY, org_id uuid NOT NULL);
            CREATE TABLE pack.pack_install (
              id uuid PRIMARY KEY, pack_id uuid REFERENCES pack.industry_pack(id));
            ALTER TABLE pack.industry_pack OWNER TO da_owner;
            ALTER TABLE pack.pack_install OWNER TO da_owner;
            GRANT USAGE ON SCHEMA pack TO svc_pack, pack_read;
            GRANT SELECT, INSERT ON pack.industry_pack TO svc_pack;
            GRANT SELECT ON pack.industry_pack TO pack_read;
            GRANT SELECT ON org.data_space TO svc_pack;
            ALTER TABLE org.organization ADD COLUMN industry_code text;
            ALTER TABLE org.data_space ADD COLUMN pack_install_id uuid;
            ALTER TABLE context.metric ADD COLUMN pack_metric_id uuid;
            ALTER TABLE eval.error_book_entry
              ADD COLUMN pack_contribution text NOT NULL DEFAULT 'none',
              ADD COLUMN pack_proposal_ref text,
              ADD CHECK (pack_contribution IN ('none','proposed','accepted','rejected'));
            ALTER TABLE skill.skill DROP CONSTRAINT skill_origin_check,
              ADD CHECK (origin IN ('manual','from_session','agent_suggested','pack'));
            ALTER TABLE inbox.proposal DROP CONSTRAINT proposal_kind_check,
              ADD CHECK (kind IN ('metric_change','synonym','relationship','example','glossary',
                'schema_change','skill_publish','pack_activate','pack_upgrade','metric_override',
                'source_authority','writeback','document_validity','feedback_fix',
                'knowledge_page','data_product'));
            INSERT INTO agent.tool_def (id, code, permission_level, owner_service, endpoints,
              model_description, execution_kinds, default_checkpoint, use_cases)
            VALUES (gen_random_uuid(), 'pack.suggest_mappings', 'write_derived', 'Pack service',
              '{}', 'd', '{plan}', 'always', '{UC-09-02}');
            INSERT INTO org.role (id, org_id, code, name, capabilities)
            VALUES ('a0000000-0000-0000-0000-0000000000a1', gen_random_uuid(), 'author', 'Author',
              '{ask,pack_author}');
            """
        )
    conn.close()
    _alembic(db, "upgrade", "head")
    assert _one(db, "SELECT to_regnamespace('pack') IS NULL") is True
    assert _one(db, "SELECT count(*) FROM pg_roles WHERE rolname IN ('svc_pack', 'pack_read')") == 0
    for schema, table, name in (
        ("org", "organization", "industry_code"),
        ("org", "data_space", "pack_install_id"),
        ("context", "metric", "pack_metric_id"),
        ("eval", "error_book_entry", "pack_contribution"),
        ("eval", "error_book_entry", "pack_proposal_ref"),
    ):
        assert (
            _one(
                db,
                "SELECT count(*) FROM information_schema.columns WHERE table_schema = "
                f"'{schema}' AND table_name = '{table}' AND column_name = '{name}'",
            )
            == 0
        ), (schema, table, name)

    def checks(table: str) -> str:
        return _one(
            db,
            "SELECT string_agg(pg_get_constraintdef(oid), ' | ') FROM pg_constraint"
            f" WHERE conrelid = '{table}'::regclass AND contype = 'c'",
        )

    # The narrower CHECK replaces the old one, it is not added next to it.
    assert "'pack'" not in checks("skill.skill") and "'from_session'" in checks("skill.skill")
    assert "'pack_activate'" not in checks("inbox.proposal")
    assert "'data_product'" in checks("inbox.proposal")
    assert _one(db, "SELECT count(*) FROM agent.tool_def WHERE code LIKE 'pack.%'") == 0
    assert _one(db, "SELECT count(*) FROM agent.tool_def") > 0
    assert (
        _one(
            db,
            "SELECT capabilities::text FROM org.role"
            " WHERE id = 'a0000000-0000-0000-0000-0000000000a1'",
        )
        == "{ask}"
    )


def test_the_ingest_profile_reaches_a_migrated_cluster(admin):
    # v3_0018 (01/11/2026, GEN-11): a cluster migrated before it has no ingest_profile; the
    # baseline is generated with it, so the test takes it away before the upgrade.
    _fresh(admin, "chain_profile", "chain_profile_audit")
    db = _db(admin, "chain_profile")
    _alembic(db, "upgrade", "v3_0017")
    tables = ("org.data_space", "document.collection", "acquire.crawl_source")
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        for table in tables:
            cur.execute(f"ALTER TABLE {table} DROP COLUMN ingest_profile")
    conn.close()
    _alembic(db, "upgrade", "head")
    for table in tables:
        schema, name = table.split(".")
        assert (
            _one(
                db,
                "SELECT column_default FROM information_schema.columns WHERE table_schema = "
                f"'{schema}' AND table_name = '{name}' AND column_name = 'ingest_profile'"
                " AND is_nullable = 'NO'",
            )
            == "'{}'::jsonb"
        ), table
        assert "jsonb_typeof(ingest_profile)" in _one(
            db,
            "SELECT string_agg(pg_get_constraintdef(oid), ' | ') FROM pg_constraint"
            f" WHERE conrelid = '{table}'::regclass AND contype = 'c'",
        ), table


def test_the_calendar_the_time_dimension_and_one_normal_form_reach_a_migrated_cluster(admin):
    # v3_0019 to v3_0021 (01/11/2026, GEN-21/22/31): a cluster migrated before them has no
    # calendar columns, no time_dimension_id, the narrow time_grain CHECK, and phrases stored
    # with their punctuation. The baseline is generated with the new shape, so the test takes it
    # back before the upgrade, as the cluster would have it.
    _fresh(admin, "chain_gen", "chain_gen_audit")
    db = _db(admin, "chain_gen")
    _alembic(db, "upgrade", "v3_0018")
    org, space, target = (str(uuid.uuid4()) for _ in range(3))
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        for column in ("week_start", "fiscal_year_start_month", "fiscal_year_named_by"):
            cur.execute(f"ALTER TABLE org.work_calendar DROP COLUMN {column}")
        cur.execute("ALTER TABLE context.metric_version DROP COLUMN time_dimension_id")
        cur.execute(
            "ALTER TABLE context.metric_version DROP CONSTRAINT metric_version_time_grain_check"
        )
        cur.execute(
            "ALTER TABLE context.metric_version ADD CHECK (time_grain IN ('day','month','quarter','year'))"
        )
        cur.execute(
            "INSERT INTO context.synonym (id, org_id, data_space_id, phrase, phrase_norm,"
            " target_kind, target_id) VALUES (%s, %s, %s, 'Doanh-thu (thuần)', 'doanh-thu (thuan)',"
            " 'metric', %s)",
            (str(uuid.uuid4()), org, space, target),
        )
        cur.execute(
            "INSERT INTO context.glossary_term (id, org_id, data_space_id, term, term_norm,"
            " definition) VALUES (%s, %s, %s, 'Tỷ lệ (%%)', 'ty le (%%)', 'x')",
            (str(uuid.uuid4()), org, space),
        )
    conn.close()
    _alembic(db, "upgrade", "head")
    assert (
        _one(
            db,
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'org'"
            " AND table_name = 'work_calendar' AND column_name IN"
            " ('week_start', 'fiscal_year_start_month', 'fiscal_year_named_by')",
        )
        == 3
    )
    checks = _one(
        db,
        "SELECT string_agg(pg_get_constraintdef(oid), ' | ') FROM pg_constraint"
        " WHERE conrelid = 'context.metric_version'::regclass AND contype = 'c'"
        " AND pg_get_constraintdef(oid) LIKE '%time_grain%'",
    )
    # One CHECK, the wide one: the narrow one is not left beside it to refuse a week.
    assert checks.count("time_grain") == 1 and "'fiscal_year'" in checks, checks
    assert _one(db, "SELECT phrase_norm FROM context.synonym") == "doanh thu thuan"
    assert _one(db, "SELECT term_norm FROM context.glossary_term") == "ty le %"


# The ten approval tables of v3_0024 and audit.export_job, before it: the person-inequality
# CHECKs (unnamed in the baseline, so found by definition), the old certifier CHECK, no switch,
# no trigger, no self_approved, no sql_changed_by (v3_0026).
_BEFORE_SELF_APPROVAL = """
DROP FUNCTION org.two_people() CASCADE;
DROP FUNCTION org.self_approval_allowed(uuid);
ALTER TABLE org.organization DROP COLUMN allow_self_approval;
ALTER TABLE context.example_query DROP COLUMN sql_changed_by;
ALTER TABLE catalog.dataset_version DROP CONSTRAINT dataset_version_certifier_created_check;
ALTER TABLE catalog.dataset_version
  ADD CHECK (certified_by IS NULL OR (created_by IS NOT NULL AND certified_by <> created_by));
ALTER TABLE context.knowledge_page_version ADD CHECK (reviewed_by IS NULL OR reviewed_by <> created_by);
ALTER TABLE context.knowledge_page_version DROP CONSTRAINT knowledge_page_version_certifier_check;
ALTER TABLE context.knowledge_page_version ADD CONSTRAINT knowledge_page_version_certifier_check CHECK (
  (certified_by IS NULL) = (certified_at IS NULL)
  AND (status <> 'certified' OR certified_by IS NOT NULL)
  AND (certified_by IS NULL OR (certified_by IS DISTINCT FROM created_by
                                AND certified_by IS DISTINCT FROM reviewed_by)));
ALTER TABLE context.data_product ADD CHECK (owner_id <> steward_id);
ALTER TABLE context.data_product ADD CHECK (activated_by IS NULL OR activated_by <> created_by);
ALTER TABLE pipeline.writeback_request ADD CHECK (approved_by IS NULL OR approved_by <> requested_by);
ALTER TABLE acquire.crawl_source ADD CHECK (legal_reviewed_by IS NULL OR legal_reviewed_by <> owner_id);
ALTER TABLE forecast.model_version ADD CHECK (approved_by IS NULL OR approved_by <> created_by);
ALTER TABLE forecast.formula_component ADD CHECK (certified_by IS NULL OR certified_by <> created_by);
DO $$
DECLARE c record;
BEGIN
  FOR c IN SELECT conname FROM pg_constraint
            WHERE conrelid = 'governance.model_provider'::regclass AND contype = 'c'
              AND pg_get_constraintdef(oid) ~ 'zero_retention AND'
  LOOP
    EXECUTE format('ALTER TABLE governance.model_provider DROP CONSTRAINT %I', c.conname);
  END LOOP;
END $$;
ALTER TABLE governance.model_provider ADD CHECK (NOT (kind = 'frontier' AND enabled)
  OR (zero_retention AND enabled_by IS NOT NULL AND approved_by IS NOT NULL
      AND approved_at IS NOT NULL AND approved_by <> enabled_by));
"""

_AUDIT_BEFORE_SELF_APPROVAL = """
ALTER TABLE audit.export_job DROP CONSTRAINT export_job_self_approved_check;
ALTER TABLE audit.export_job DROP COLUMN self_approved;
ALTER TABLE audit.export_job ADD CHECK (approved_by IS NULL OR approved_by <> requested_by);
"""

_APPROVAL_TABLES = (
    "catalog.dataset_version",
    "context.knowledge_page_version",
    "context.data_product",
    "pipeline.writeback_request",
    "acquire.crawl_source",
    "forecast.model_version",
    "forecast.formula_component",
    "governance.model_provider",
)


def _rows(dsn: str, query: str) -> list[tuple]:
    conn = psycopg2.connect(dsn)
    try:
        with conn.cursor() as cur:
            cur.execute(query)
            return sorted(cur.fetchall())
    finally:
        conn.close()


def _self_approval_shape(dataagent: str, audit: str) -> dict[str, list[tuple]]:
    """What v3_0024 to v3_0026 change, by definition (an unnamed CHECK's name is the server's)."""
    tables = ", ".join(f"'{t}'::regclass" for t in _APPROVAL_TABLES)
    return {
        "checks": _rows(
            dataagent,
            "SELECT conrelid::regclass::text, pg_get_constraintdef(oid) FROM pg_constraint"
            f" WHERE conrelid IN ({tables}) AND contype = 'c'",
        ),
        "named": _rows(
            dataagent,
            "SELECT conrelid::regclass::text, conname FROM pg_constraint"
            " WHERE conname IN ('dataset_version_certifier_created_check',"
            " 'knowledge_page_version_certifier_check')",
        ),
        "triggers": _rows(
            dataagent,
            "SELECT pg_get_triggerdef(t.oid) FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid"
            " WHERE p.pronamespace = 'org'::regnamespace AND p.proname = 'two_people'"
            " AND NOT t.tgisinternal",
        ),
        "functions": _rows(
            dataagent,
            "SELECT proname, prosrc, prosecdef, proconfig::text, proacl::text FROM pg_proc"
            " WHERE pronamespace = 'org'::regnamespace"
            " AND proname IN ('two_people', 'self_approval_allowed')",
        ),
        "columns": _rows(
            dataagent,
            "SELECT table_schema, table_name, column_name, data_type, column_default, is_nullable"
            " FROM information_schema.columns WHERE (table_schema, table_name, column_name) IN"
            " (('org', 'organization', 'allow_self_approval'),"
            " ('context', 'example_query', 'sql_changed_by'))",
        ),
        "audit_checks": _rows(
            audit,
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conrelid = 'audit.export_job'::regclass AND contype = 'c'"
            " AND pg_get_constraintdef(oid) ~ 'requested_by'",
        ),
        "audit_columns": _rows(
            audit,
            "SELECT column_name, data_type, column_default, is_nullable"
            " FROM information_schema.columns WHERE table_schema = 'audit'"
            " AND table_name = 'export_job' AND column_name = 'self_approved'",
        ),
        "audit_grants": _rows(
            audit,
            "SELECT column_name, privilege_type FROM information_schema.column_privileges"
            " WHERE table_schema = 'audit' AND table_name = 'export_job'"
            " AND grantee = 'svc_audit_worker' AND privilege_type = 'UPDATE'",
        ),
    }


def _same_shape(got: dict[str, list[tuple]], want: dict[str, list[tuple]]) -> None:
    for key in want:
        extra = sorted(set(got[key]) - set(want[key]))
        missing = sorted(set(want[key]) - set(got[key]))
        assert (key, extra, missing) == (key, [], []) and got[key] == want[key]


def test_self_approval_reaches_a_migrated_cluster_as_a_fresh_install_has_it(admin):
    # v3_0024 to v3_0026 (02/11/2026): a cluster migrated before them has the person-inequality
    # CHECKs, no switch, no trigger, the old export CHECK and grant. The baseline is generated
    # with the new shape, so the test puts the old one back before the upgrade.
    _fresh(admin, "chain_sa_fresh", "chain_sa_fresh_audit")
    _alembic(_db(admin, "chain_sa_fresh"), "upgrade", "head")
    fresh = _self_approval_shape(_db(admin, "chain_sa_fresh"), _db(admin, "chain_sa_fresh_audit"))

    _fresh(admin, "chain_sa", "chain_sa_audit")
    db, audit = _db(admin, "chain_sa"), _db(admin, "chain_sa_audit")
    _alembic(db, "upgrade", "v3_0023")
    for dsn, sql in ((db, _BEFORE_SELF_APPROVAL), (audit, _AUDIT_BEFORE_SELF_APPROVAL)):
        conn = psycopg2.connect(dsn)
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(sql)
        conn.close()
    before = _self_approval_shape(db, audit)
    assert before["triggers"] == [] and before["columns"] == [] and before["audit_columns"] == []
    assert ("context.data_product", "CHECK ((owner_id <> steward_id))") in before["checks"]

    _alembic(db, "upgrade", "head")
    migrated = _self_approval_shape(db, audit)
    _same_shape(migrated, fresh)
    pairs = (
        "certified_by <> created_by",
        "reviewed_by <> created_by",
        "owner_id <> steward_id",
        "activated_by <> created_by",
        "approved_by <> requested_by",
        "legal_reviewed_by <> owner_id",
        "approved_by <> created_by",
        "approved_by <> enabled_by",
        "DISTINCT FROM",
    )
    assert sum(p in d for p in pairs for _, d in before["checks"]) >= len(pairs)
    assert [d for _, d in migrated["checks"] if any(p in d for p in pairs)] == []
    assert len(migrated["triggers"]) == len(_APPROVAL_TABLES)

    # Each revision is idempotent: run again over what it already did, nothing changes.
    _alembic(db, "stamp", "v3_0023")
    _alembic(db, "upgrade", "head")
    _same_shape(_self_approval_shape(db, audit), fresh)


def test_the_conversations_of_a_migrated_cluster_are_titled_by_their_first_question(admin):
    # v3_0028 (03/11/2026): conversations were created untitled, so the Ask history listed every
    # one as "Hội thoại không tiêu đề". It titles them as services/api/modules/qa title_of does.
    _fresh(admin, "chain_title", "chain_title_audit")
    db = _db(admin, "chain_title")
    _alembic(db, "upgrade", "v3_0027")
    org, space, user = (str(uuid.uuid4()) for _ in range(3))
    short, long, named, empty = (str(uuid.uuid4()) for _ in range(4))
    words = "Tỷ lệ nợ xấu " + "của các chi nhánh miền Bắc " * 6
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        for conversation, title in ((short, None), (long, None), (named, "Đã đặt"), (empty, None)):
            cur.execute(
                "INSERT INTO qa.conversation (id, org_id, data_space_id, user_id, title)"
                " VALUES (%s, %s, %s, %s, %s)",
                (conversation, org, space, user, title),
            )
        for conversation, seq, text in (
            (short, 2, "còn tháng 8 thì sao?"),
            (short, 1, "  Doanh thu\n tháng 9   theo vùng?  "),
            (long, 1, words),
            (named, 1, "Câu khác"),
        ):
            cur.execute(
                "INSERT INTO qa.question (id, org_id, conversation_id, seq, text)"
                " VALUES (%s, %s, %s, %s, %s)",
                (str(uuid.uuid4()), org, conversation, seq, text),
            )
    conn.close()
    _alembic(db, "upgrade", "head")

    def title(conversation: str):
        return _one(db, f"SELECT title FROM qa.conversation WHERE id = '{conversation}'")

    assert title(short) == "Doanh thu tháng 9 theo vùng?"
    # What title_of gives for the same words: cut at the last space within 80 characters.
    assert (
        title(long)
        == "Tỷ lệ nợ xấu của các chi nhánh miền Bắc của các chi nhánh miền Bắc của các chi…"
    )
    assert title(named) == "Đã đặt" and title(empty) is None


def test_an_existing_cluster_gains_the_forecast_model_proposal_and_the_label_grant(admin):
    """v3_0030 clusters predate the forecast_model kind and the experimental-label grant."""
    _fresh(admin, "chain_forecast_model", "chain_forecast_model_audit")
    db = _db(admin, "chain_forecast_model")
    _alembic(db, "upgrade", "v3_0030")
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE inbox.proposal DROP CONSTRAINT IF EXISTS proposal_kind_check")
        cur.execute(
            "ALTER TABLE inbox.proposal ADD CONSTRAINT proposal_kind_check CHECK (kind IN ("
            "'metric_change','synonym','relationship','example','glossary','schema_change',"
            "'skill_publish','source_authority','writeback','document_validity','feedback_fix',"
            "'knowledge_page','data_product'))"
        )
        cur.execute("REVOKE UPDATE (is_experimental) ON forecast.prediction FROM svc_forecast")
    conn.close()
    _alembic(db, "upgrade", "head")
    definition = _one(
        db,
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
        " WHERE conrelid = 'inbox.proposal'::regclass AND conname = 'proposal_kind_check'",
    )
    assert "forecast_model" in definition
    assert (
        _one(
            db,
            "SELECT has_column_privilege('svc_forecast', 'forecast.prediction',"
            " 'is_experimental', 'UPDATE')",
        )
        is True
    )


def test_an_eval_item_carries_what_a_golden_case_needs_on_a_migrated_cluster(admin):
    # v3_0037 (19/11/2026, EV-08): a cluster migrated before it has no expected_action, rubric,
    # failure_category, verification_status or snapshot_ref; the baseline is generated with them,
    # so the test takes them away before the upgrade.
    _fresh(admin, "chain_golden", "chain_golden_audit")
    db = _db(admin, "chain_golden")
    _alembic(db, "upgrade", "v3_0036")
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(
            "ALTER TABLE eval.eval_item DROP COLUMN expected_action, DROP COLUMN failure_category,"
            " DROP COLUMN rubric, DROP COLUMN verification_status, DROP COLUMN snapshot_ref"
        )
    conn.close()
    _alembic(db, "upgrade", "head")
    checks = _one(
        db,
        "SELECT string_agg(conname, ',' ORDER BY conname) FROM pg_constraint"
        " WHERE conrelid = 'eval.eval_item'::regclass AND contype = 'c'",
    )
    for name in ("expected_action", "failure_category", "rubric", "verification_status"):
        assert f"eval_item_{name}_check" in checks, name
    org, item_set = str(uuid.uuid4()), str(uuid.uuid4())
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO eval.eval_set (id, org_id, subject_type, subject_id, name)"
            " VALUES (%s, %s, 'skill', %s, 'g')",
            (item_set, org, str(uuid.uuid4())),
        )
        insert = (
            "INSERT INTO eval.eval_item (id, org_id, eval_set_id, input, expected, rubric)"
            " VALUES (%s, %s, %s, '{}', '{}', %s)"
        )
        # An item written before EV-08 keeps what it was: an exact answer, a draft.
        cur.execute(
            "INSERT INTO eval.eval_item (id, org_id, eval_set_id, input, expected)"
            " VALUES (%s, %s, %s, '{}', '{}') RETURNING expected_action, rubric, verification_status",
            (str(uuid.uuid4()), org, item_set),
        )
        assert cur.fetchone() == ("answer", "exact", "draft")
        for rubric in ("numeric_tolerance(0.5)", "judge(why-v1)", "set_equality"):
            cur.execute(insert, (str(uuid.uuid4()), org, item_set, rubric))
        for rubric in ("numeric_tolerance", "fuzzy", "judge()"):
            with pytest.raises(psycopg2.errors.CheckViolation):
                cur.execute(insert, (str(uuid.uuid4()), org, item_set, rubric))
    conn.close()


def test_the_dead_outbox_view_reads_with_its_readers_rights(admin):
    # v3_0039 (19/11/2026): integration.v_outbox_dead must not let a service role read another
    # schema's outbox (exec's per-owner rows included) past its own grants.
    _fresh(admin, "chain_dead_view", "chain_dead_view_audit")
    db = _db(admin, "chain_dead_view")
    _alembic(db, "upgrade", "head")
    options = _one(
        db,
        "SELECT reloptions::text FROM pg_class WHERE oid = 'integration.v_outbox_dead'::regclass",
    )
    assert "security_invoker=true" in options
    for role in ("svc_integration", "integration_read"):
        assert (
            _one(db, f"SELECT has_table_privilege('{role}', 'integration.v_outbox_dead', 'SELECT')")
            is False
        ), role


def test_a_version_keeps_its_table_and_snapshot_and_a_dataset_has_a_contract(admin):
    # v3_0040 (19/11/2026, DF-01): a cluster migrated before it has neither table nor the two
    # version columns; the baseline is generated with them, so the test takes them away first.
    _fresh(admin, "chain_df01", "chain_df01_audit")
    db = _db(admin, "chain_df01")
    _alembic(db, "upgrade", "v3_0039")
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DROP TABLE catalog.dataset_snapshot, catalog.dataset_contract")
        cur.execute(
            "ALTER TABLE catalog.dataset_version DROP COLUMN physical_table,"
            " DROP COLUMN retained_until"
        )
    conn.close()
    _alembic(db, "upgrade", "head")
    # Append-only: the owning service may not rewrite a snapshot.
    for verb, held in (("INSERT", True), ("UPDATE", False), ("DELETE", False)):
        assert (
            _one(
                db,
                f"SELECT has_table_privilege('svc_catalog', 'catalog.dataset_snapshot', '{verb}')",
            )
            is held
        ), verb
    assert (
        _one(
            db,
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'catalog'"
            " AND table_name = 'dataset_version' AND column_name IN ('physical_table', 'retained_until')",
        )
        == 2
    )
    org, steward, space, dataset = (str(uuid.uuid4()) for _ in range(4))
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org.organization (id, code, name) VALUES (%s, %s, 'o')", (org, org[:8])
        )
        cur.execute(
            "INSERT INTO org.app_user (id, org_id, external_id, username, display_name)"
            " VALUES (%s, %s, 'kc', 'u', 'U')",
            (steward, org),
        )
        cur.execute(
            "INSERT INTO org.data_space (id, org_id, code, name, steward_id)"
            " VALUES (%s, %s, 'DS-1', 'S', %s)",
            (space, org, steward),
        )
        cur.execute(
            "INSERT INTO catalog.dataset (id, org_id, data_space_id, origin, schema_name, table_name)"
            " VALUES (%s, %s, %s, 'derived', 'silver', 't')",
            (dataset, org, space),
        )
        snapshot = (
            "INSERT INTO catalog.dataset_snapshot (id, org_id, dataset_id, version, status,"
            " object_key, sha256, row_count, byte_size, columns, available_at, created_by_kind)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, 10, %s, '[]', now(), 'upload')"
        )
        cur.execute(snapshot, (str(uuid.uuid4()), org, dataset, 1, "ok", "k", "a" * 64, 100))
        cur.execute(snapshot, (str(uuid.uuid4()), org, dataset, 2, "skipped", None, None, None))
        for bad in (
            (3, "ok", None, None, None),  # an ok snapshot has its file
            (4, "ok", "k", "A" * 64, 100),  # a sha256 is lowercase hex
        ):
            with pytest.raises(psycopg2.errors.CheckViolation):
                cur.execute(snapshot, (str(uuid.uuid4()), org, dataset, *bad))
        with pytest.raises(psycopg2.errors.UniqueViolation):
            cur.execute(snapshot, (str(uuid.uuid4()), org, dataset, 1, "ok", "k", "b" * 64, 1))
        contract = "INSERT INTO catalog.dataset_contract (id, org_id, dataset_id, status, broken_reason) VALUES (%s, %s, %s, %s, %s)"
        with pytest.raises(psycopg2.errors.CheckViolation):
            cur.execute(contract, (str(uuid.uuid4()), org, dataset, "broken", None))
        cur.execute(contract, (str(uuid.uuid4()), org, dataset, "broken", "schema changed"))
    conn.close()


def test_a_migrated_cluster_swaps_versions_and_takes_a_reload(admin):
    # v3_0041 (19/11/2026, DF-02): da_swap_version and the `reload` change kind.
    _fresh(admin, "chain_df02", "chain_df02_audit")
    db = _db(admin, "chain_df02")
    _alembic(db, "upgrade", "v3_0040")
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        # The generated DDL has the function as v3_0073 left it (with a schema argument).
        cur.execute("DROP FUNCTION IF EXISTS public.da_swap_version(text, text, text)")
        cur.execute("DROP FUNCTION IF EXISTS public.da_swap_version(text, text, text, text)")
        cur.execute(
            "ALTER TABLE catalog.dataset_version DROP CONSTRAINT dataset_version_change_kind_check"
        )
        cur.execute(
            "ALTER TABLE catalog.dataset_version ADD CONSTRAINT dataset_version_change_kind_check"
            " CHECK (change_kind IN ('initial','additive','breaking'))"
        )
    conn.close()
    _alembic(db, "upgrade", "head")
    assert "'reload'" in _one(
        db,
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
        " WHERE conname = 'dataset_version_change_kind_check'",
    )
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        # As da_materialize_upload makes them: da_owner's.
        cur.execute("SET ROLE da_owner")
        cur.execute("CREATE TABLE workspace.sales__v1 (n int)")
        cur.execute("INSERT INTO workspace.sales__v1 VALUES (1), (2)")
        cur.execute("RESET ROLE")
        with pytest.raises(psycopg2.errors.RaiseException, match="organisation"):
            cur.execute("SELECT public.da_swap_version('sales', 'sales__v1')")
        # v3_0043: the caller's organisation is set, as scoped_session sets it.
        cur.execute("SELECT set_config('app.org_id', %s, false)", (str(uuid.uuid4()),))
        cur.execute("SELECT public.da_swap_version('sales', 'sales__v1')")
        cur.execute("SELECT count(*) FROM workspace.sales")
        assert cur.fetchone() == (2,)
        for physical in ("other__v1", "sales__v123456", "sales"):
            with pytest.raises(psycopg2.errors.RaiseException):
                cur.execute("SELECT public.da_swap_version('sales', %s)", (physical,))
        # A name shaped like a version table would put its view on another dataset's version.
        with pytest.raises(psycopg2.errors.RaiseException, match="invalid workspace name"):
            cur.execute("SELECT public.da_swap_version('sales__v1', 'sales__v1__v1')")
        # v3_0042, v3_0043: a name past 54 characters keeps its identity in its versions' base, so
        # the name cut to 55, shared by every job whose stem starts alike, is refused.
        long = "ingest_" + "a" * 45 + "_deadbeef"
        base = long[:38] + "_" + hashlib.sha256(long.encode()).hexdigest()[:16]
        cur.execute("SET ROLE da_owner")
        cur.execute(f"CREATE TABLE workspace.{long[:55]}__v1 (n int)")
        cur.execute(f"CREATE TABLE workspace.{base}__v1 (n int)")
        cur.execute("RESET ROLE")
        with pytest.raises(psycopg2.errors.RaiseException):
            cur.execute("SELECT public.da_swap_version(%s, %s)", (long, f"{long[:55]}__v1"))
        cur.execute("SELECT public.da_swap_version(%s, %s)", (long, f"{base}__v1"))
    conn.close()


def test_a_migrated_cluster_takes_the_new_expectations(admin):
    # v3_0044 (20/11/2026, DF-07): two new kinds and a GX-shaped result.
    _fresh(admin, "chain_df07", "chain_df07_audit")
    db = _db(admin, "chain_df07")
    _alembic(db, "upgrade", "v3_0043")
    # The generated DDL is already at head: put back what a cluster at v3_0043 has.
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE ingest.quality_rule DROP CONSTRAINT quality_rule_kind_check")
        cur.execute(
            "ALTER TABLE ingest.quality_rule ADD CONSTRAINT quality_rule_kind_check CHECK (kind IN"
            " ('not_null','range','unique','in_list','sum_matches','freshness','custom_sql'))"
        )
        cur.execute("ALTER TABLE ingest.quality_result DROP COLUMN result")
    conn.close()
    _alembic(db, "upgrade", "head")
    definition = _one(
        db,
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
        " WHERE conname = 'quality_rule_kind_check'",
    )
    assert "'compound_unique'" in definition and "'match_regex'" in definition
    assert (
        _one(
            db,
            "SELECT data_type FROM information_schema.columns"
            " WHERE table_schema = 'ingest' AND table_name = 'quality_result'"
            " AND column_name = 'result'",
        )
        == "jsonb"
    )


def test_a_migrated_cluster_keeps_an_answers_trust_code(admin):
    # v3_0045 (19/11/2026, AE-04): qa.answer.trust_code and envelope.
    _fresh(admin, "chain_ae04", "chain_ae04_audit")
    db = _db(admin, "chain_ae04")
    _alembic(db, "upgrade", "v3_0044")
    # The generated DDL is already at head: put back what a cluster at v3_0044 has.
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE qa.answer DROP COLUMN trust_code, DROP COLUMN envelope")
    conn.close()
    _alembic(db, "upgrade", "head")
    conn = psycopg2.connect(db)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conrelid = 'qa.answer'::regclass AND conname IN"
            " ('answer_trust_code_check', 'answer_envelope_check')"
        )
        checks = dict(cur.fetchall())
    conn.close()
    assert "'INSUFFICIENT'" in checks["answer_trust_code_check"]
    assert "jsonb_typeof(envelope)" in checks["answer_envelope_check"]


def test_a_migrated_cluster_takes_pipeline_steps_proposals(admin):
    # v3_0046 (21/11/2026, DF-17): an agent's steps for an active pipeline wait in the inbox.
    _fresh(admin, "chain_df17", "chain_df17_audit")
    db = _db(admin, "chain_df17")
    _alembic(db, "upgrade", "v3_0045")
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE inbox.proposal DROP CONSTRAINT proposal_kind_check")
        cur.execute(
            "ALTER TABLE inbox.proposal ADD CONSTRAINT proposal_kind_check CHECK (kind IN"
            " ('metric_change','data_product'))"
        )
    conn.close()
    _alembic(db, "upgrade", "head")
    assert "'pipeline_steps'" in _one(
        db,
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'proposal_kind_check'",
    )


def test_a_migrated_cluster_keeps_deleted_uploads(admin):
    # v3_0047 (23/11/2026, DF-19): an upload is deleted softly.
    _fresh(admin, "chain_df19", "chain_df19_audit")
    db = _db(admin, "chain_df19")
    _alembic(db, "upgrade", "v3_0046")
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE ingest.file_upload DROP COLUMN deleted_at")
    conn.close()
    _alembic(db, "upgrade", "head")
    assert (
        _one(
            db,
            "SELECT data_type FROM information_schema.columns WHERE table_schema = 'ingest'"
            " AND table_name = 'file_upload' AND column_name = 'deleted_at'",
        )
        == "timestamp with time zone"
    )


def test_a_migrated_cluster_records_an_answers_computations(admin):
    # v3_0048 (23/11/2026, AL-01): qa.compute_run, append-only.
    _fresh(admin, "chain_al01", "chain_al01_audit")
    db = _db(admin, "chain_al01")
    _alembic(db, "upgrade", "v3_0047")
    # The generated DDL is already at head: put back what a cluster at v3_0047 has.
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DROP TABLE qa.compute_run")
        cur.execute("DROP FUNCTION qa.compute_run_guard()")
    conn.close()
    _alembic(db, "upgrade", "head")
    _alembic(db, "upgrade", "head")
    assert _one(db, "SELECT relrowsecurity FROM pg_class WHERE oid = 'qa.compute_run'::regclass")
    assert (
        _one(
            db,
            "SELECT count(*) FROM pg_trigger WHERE tgname = 'compute_run_guard' AND NOT tgisinternal",
        )
        == 1
    )
    assert not _one(db, "SELECT has_table_privilege('svc_qa', 'qa.compute_run', 'UPDATE')")
    assert _one(db, "SELECT has_table_privilege('svc_qa', 'qa.compute_run', 'INSERT')")


def test_a_migrated_cluster_seals_receipts_outside_a_data_product(admin):
    # v3_0049 (23/11/2026, AE-05): a receipt may name no data product.
    _fresh(admin, "chain_ae05", "chain_ae05_audit")
    db = _db(admin, "chain_ae05")
    _alembic(db, "upgrade", "v3_0048")
    # The generated DDL is already at head: put back what a cluster at v3_0048 has.
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE qa.answer_receipt DROP CONSTRAINT answer_receipt_check4")
        for column in ("data_product_id", "data_product_code", "data_product_version"):
            cur.execute(f"ALTER TABLE qa.answer_receipt ALTER COLUMN {column} SET NOT NULL")
    conn.close()
    _alembic(db, "upgrade", "head")
    _alembic(db, "upgrade", "head")
    assert (
        _one(
            db,
            "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'qa'"
            " AND table_name = 'answer_receipt' AND is_nullable = 'YES'"
            " AND column_name IN ('data_product_id', 'data_product_code', 'data_product_version')",
        )
        == 3
    )
    assert _one(
        db,
        "SELECT count(*) FROM pg_constraint WHERE conname = 'answer_receipt_check4'"
        " AND conrelid = 'qa.answer_receipt'::regclass",
    )
    assert "a_scope = 'in_scope'" in _one(
        db, "SELECT prosrc FROM pg_proc WHERE oid = 'qa.answer_receipt_guard'::regproc"
    )


def test_a_migrated_cluster_writes_timestamp_and_json_columns(admin):
    # v3_0050 (23/11/2026, DF-13): the workspace functions take timestamptz and jsonb.
    _fresh(admin, "chain_df13", "chain_df13_audit")
    db = _db(admin, "chain_df13")
    _alembic(db, "upgrade", "head")
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(
            "SELECT public.da_materialize_upload('df13_t', %s::jsonb, %s::jsonb, true)",
            (
                '[{"name": "at", "type": "timestamptz"}, {"name": "meta", "type": "jsonb"}]',
                '[["2026-09-30T08:00:00+07:00", "{\\"k\\": 1}"]]',
            ),
        )
        cur.execute("SELECT at, meta->>'k' FROM workspace.df13_t")
        at, k = cur.fetchone()
    conn.close()
    assert at.isoformat().startswith("2026-09-30T01:00:00") and k == "1"


def test_a_migrated_cluster_holds_a_documents_elements_tables_and_cells(admin):
    # v3_0054 (23/11/2026, DI-06): document.element, doc_table, table_cell and the chunk columns.
    _fresh(admin, "chain_di06", "chain_di06_audit")
    db = _db(admin, "chain_di06")
    _alembic(db, "upgrade", "v3_0053")
    # The generated DDL is already at head: put back what a cluster at v3_0053 has.
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        for column in ("table_id", "parent_chunk_id", "element_ids", "kind"):
            cur.execute(f"ALTER TABLE document.chunk DROP COLUMN {column}")
        cur.execute("DROP TABLE document.table_cell, document.doc_table, document.element")
    conn.close()
    _alembic(db, "upgrade", "head")
    _alembic(db, "upgrade", "head")
    # Down and up again (DI-06's rollback): nothing of it is left, then all of it is back.
    _alembic(db, "downgrade", "v3_0053")
    assert _one(db, "SELECT to_regclass('document.element')") is None
    assert not _one(
        db,
        "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'document'"
        " AND table_name = 'chunk' AND column_name IN ('kind', 'element_ids')",
    )
    _alembic(db, "upgrade", "head")
    for table in ("element", "doc_table", "table_cell"):
        assert _one(
            db, f"SELECT relrowsecurity FROM pg_class WHERE oid = 'document.{table}'::regclass"
        )
        assert _one(db, f"SELECT has_table_privilege('svc_document', 'document.{table}', 'INSERT')")
    assert (
        _one(
            db,
            "SELECT count(*) FROM pg_constraint WHERE conrelid = 'document.chunk'::regclass"
            " AND conname IN ('chunk_kind_check', 'chunk_check2', 'chunk_check3',"
            " 'chunk_parent_chunk_id_fkey', 'chunk_table_id_fkey')",
        )
        == 5
    )
    assert (
        _one(
            db,
            "SELECT column_default FROM information_schema.columns WHERE table_schema = 'document'"
            " AND table_name = 'chunk' AND column_name = 'kind'",
        )
        == "'section'::text"
    )


def test_a_migrated_cluster_takes_workbooks_and_text_files(admin):
    # v3_0058 (23/11/2026, DI-10): document.media takes xlsx and text, element.extractor openpyxl.
    _fresh(admin, "chain_di10", "chain_di10_audit")
    db = _db(admin, "chain_di10")
    _alembic(db, "upgrade", "v3_0057")
    # The generated DDL is already at head: put back what a cluster at v3_0057 has.
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE document.document DROP CONSTRAINT document_media_check")
        cur.execute(
            "ALTER TABLE document.document ADD CONSTRAINT document_media_check"
            " CHECK (media IN ('pdf','image','docx','email','audio','html'))"
        )
    conn.close()
    _alembic(db, "upgrade", "head")
    _alembic(db, "upgrade", "head")
    for table, name, word in (
        ("document.document", "document_media_check", "xlsx"),
        ("document.document", "document_media_check", "text"),
        ("document.element", "element_extractor_check", "openpyxl"),
    ):
        assert word in _one(
            db,
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
            f" WHERE conrelid = '{table}'::regclass AND conname = '{name}'",
        )


def test_a_migrated_cluster_searches_passages_without_diacritics(admin):
    # v3_0060 (23/11/2026, DI-11): unaccent, public.da_fold and the folded GIN index of chunks.
    _fresh(admin, "chain_di11", "chain_di11_audit")
    db = _db(admin, "chain_di11")
    _alembic(db, "upgrade", "v3_0059")
    # The generated DDL is already at head: put back what a cluster at v3_0059 has.
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute("DROP INDEX document.chunk_text_folded_idx")
        cur.execute("DROP FUNCTION public.da_fold(text)")
    conn.close()
    _alembic(db, "upgrade", "head")
    _alembic(db, "upgrade", "head")
    assert _one(db, "SELECT public.da_fold('Lãi Suất Đồng')") == "lai suat dong"
    assert _one(db, "SELECT to_regclass('document.chunk_text_folded_idx')") is not None


@pytest.mark.req("AC-04-06-05")
def test_ingested_tables_move_to_their_data_spaces_schema(admin):
    """v3_0073: an ingested dataset's view and version tables, written in the shared schema
    before, move to the schema of its Data Space, and the dataset says where it is; the
    downgrade puts them back."""
    import uuid

    _fresh(admin, "chain_spaces", "chain_spaces_audit")
    db = _db(admin, "chain_spaces")
    _alembic(db, "upgrade", "head")
    org, space, source, dataset = (uuid.uuid4() for _ in range(4))
    schema = f"ws_{space.hex}"
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO org.organization (id, code, name) VALUES (%s, 'o', 'O')", (str(org),)
        )
        steward = uuid.uuid4()
        cur.execute(
            "INSERT INTO org.app_user (id, org_id, external_id, username, display_name)"
            " VALUES (%s, %s, 'kc-s', 's', 'S')",
            (str(steward), str(org)),
        )
        cur.execute(
            "INSERT INTO org.data_space (id, org_id, code, name, steward_id)"
            " VALUES (%s, %s, 'DS', 'DS', %s)",
            (str(space), str(org), str(steward)),
        )
        cur.execute(
            "INSERT INTO catalog.source (id, org_id, data_space_id, name, kind, secret_ref, mode)"
            " VALUES (%s, %s, %s, 'Core', 'postgresql', 'secret/x', 'ingest')",
            (str(source), str(org), str(space)),
        )
        cur.execute(
            "INSERT INTO catalog.dataset (id, org_id, data_space_id, source_id, origin,"
            " schema_name, table_name) VALUES (%s, %s, %s, %s, 'source', 'workspace',"
            " 'ingest_rates_0a1b2c3d')",
            (str(dataset), str(org), str(space), str(source)),
        )
        cur.execute("SET ROLE da_owner")
        cur.execute("CREATE TABLE workspace.ingest_rates_0a1b2c3d__v1 (n int)")
        cur.execute("INSERT INTO workspace.ingest_rates_0a1b2c3d__v1 VALUES (1), (2)")
        cur.execute(
            "CREATE VIEW workspace.ingest_rates_0a1b2c3d AS"
            " SELECT * FROM workspace.ingest_rates_0a1b2c3d__v1"
        )
        cur.execute("RESET ROLE")
    conn.close()
    # The cluster as v3_0072 left it, then the move.
    _alembic(db, "downgrade", "v3_0072")
    _alembic(db, "upgrade", "head")
    assert _one(db, f"SELECT schema_name FROM catalog.dataset WHERE id = '{dataset}'") == schema
    assert _one(db, f'SELECT count(*) FROM "{schema}".ingest_rates_0a1b2c3d') == 2
    assert _one(db, f'SELECT count(*) FROM "{schema}".ingest_rates_0a1b2c3d__v1') == 2
    assert _one(db, "SELECT to_regclass('workspace.ingest_rates_0a1b2c3d')") is None
    assert _one(db, f"SELECT has_schema_privilege('svc_query', '{schema}', 'USAGE')")
    _alembic(db, "downgrade", "v3_0072")
    assert _one(db, f"SELECT schema_name FROM catalog.dataset WHERE id = '{dataset}'") == (
        "workspace"
    )
    assert _one(db, "SELECT count(*) FROM workspace.ingest_rates_0a1b2c3d") == 2


def test_a_migrated_cluster_names_the_inbox_in_its_comments(admin):
    # v3_0089: a cluster brought to head has a fresh install's comments, and downgrade restores
    # the ones a v3_0088 cluster had.
    _fresh(admin, "chain_inbox", "chain_inbox_audit")
    db = _db(admin, "chain_inbox")
    old_names = "SELECT count(*) FROM pg_description WHERE description LIKE '%Cần bạn%'"
    _alembic(db, "upgrade", "head")
    assert _one(db, old_names) == 0
    _alembic(db, "downgrade", "v3_0088")
    assert _one(db, old_names) == 5
    _alembic(db, "upgrade", "head")
    assert _one(db, old_names) == 0


def test_a_migrated_cluster_records_audit_requests_and_keeps_its_partitions(admin):
    # v3_0090: the audit worker may append to the log; v3_0091: the partition function moves
    # rows out of the default partition and leaves PUBLIC.
    _fresh(admin, "chain_pl", "chain_pl_audit")
    db, audit = _db(admin, "chain_pl"), _db(admin, "chain_pl_audit")
    insert = "SELECT has_table_privilege('svc_audit_worker', 'audit.audit_log', 'INSERT')"
    public = (
        "SELECT has_function_privilege('svc_query', 'public.da_ensure_month_partitions(integer)',"
        " 'EXECUTE')"
    )
    moves = "SELECT prosrc LIKE '%ATTACH PARTITION%' FROM pg_proc WHERE proname = 'da_ensure_month_partitions'"
    job = public.replace("svc_query", "svc_partition_maint")
    _alembic(db, "upgrade", "head")
    assert _one(audit, insert) is True
    assert (
        _one(audit, "SELECT has_table_privilege('svc_audit_worker', 'audit.audit_log', 'DELETE')")
        is False
    )
    for target in (db, audit):
        assert _one(target, moves) is True
        assert _one(target, public) is False
        assert _one(target, job) is True
    _alembic(db, "downgrade", "v3_0091")
    for target in (db, audit):
        assert _one(target, job) is False
    _alembic(db, "downgrade", "v3_0089")
    assert _one(audit, insert) is False
    for target in (db, audit):
        assert _one(target, moves) is False
    _alembic(db, "upgrade", "head")
    assert _one(audit, insert) is True
    for target in (db, audit):
        assert _one(target, moves) is True


def test_a_migrated_cluster_has_a_fresh_installs_column_comments(admin):
    # v3_0109: three column comments the design's source gives again; downgrade restores v3_0108's.
    _fresh(admin, "chain_comments", "chain_comments_audit")
    db = _db(admin, "chain_comments")
    comment = (
        "SELECT col_description('{}'::regclass, attnum) FROM pg_attribute "
        "WHERE attrelid = '{}'::regclass AND attname = '{}'"
    ).format
    token = comment("context.knowledge_figure", "context.knowledge_figure", "token")
    receipt = comment("qa.answer_receipt", "qa.answer_receipt", "business_condition_version_ids")
    _alembic(db, "upgrade", "head")
    assert _one(db, token).endswith("|period=2026-W41}}")
    assert _one(db, receipt) is not None
    _alembic(db, "downgrade", "v3_0108")
    assert _one(db, token).endswith("12t_tb")
    assert _one(db, receipt) is None
    _alembic(db, "upgrade", "head")
    assert _one(db, token).endswith("|period=2026-W41}}")


def test_a_migrated_cluster_only_appends_to_its_outboxes(admin):
    # v3_0110: no svc_<schema> keeps UPDATE or DELETE on its outbox, in either database;
    # downgrade gives both back to every one of the 22.
    _fresh(admin, "chain_outbox", "chain_outbox_audit")
    db, audit = _db(admin, "chain_outbox"), _db(admin, "chain_outbox_audit")
    edits = (
        "SELECT count(*) FROM information_schema.table_privileges WHERE table_name = 'outbox' "
        "AND left(grantee, 4) = 'svc_' AND privilege_type IN ('UPDATE', 'DELETE')"
    )
    _alembic(db, "upgrade", "head")
    assert (_one(db, edits), _one(audit, edits)) == (0, 0)
    _alembic(db, "downgrade", "v3_0109")
    assert (_one(db, edits), _one(audit, edits)) == (21 * 2, 2)
    _alembic(db, "upgrade", "head")
    assert (_one(db, edits), _one(audit, edits)) == (0, 0)


def test_a_migrated_cluster_takes_xlsx_audit_exports(admin):
    # v3_0112: the format CHECK keeps the name a fresh install gives it and takes xlsx.
    _fresh(admin, "chain_xlsx", "chain_xlsx_audit")
    db, audit = _db(admin, "chain_xlsx"), _db(admin, "chain_xlsx_audit")
    check = (
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
        " WHERE conname = 'export_job_format_check'"
    )
    _alembic(db, "upgrade", "head")
    assert "xlsx" in _one(audit, check)
    _alembic(db, "downgrade", "v3_0111")
    assert "xlsx" not in _one(audit, check) and "jsonl" in _one(audit, check)
    _alembic(db, "upgrade", "head")
    assert "xlsx" in _one(audit, check)


def test_a_migrated_cluster_counts_its_organisations_for_the_model_gateway(admin):
    # v3_0113: org.organization_count(), for svc_governance only; downgrade drops it.
    _fresh(admin, "chain_orgs", "chain_orgs_audit")
    db = _db(admin, "chain_orgs")
    callable_by = "SELECT has_function_privilege('{}', 'org.organization_count()', 'EXECUTE')"
    exists = "SELECT to_regprocedure('org.organization_count()') IS NOT NULL"
    _alembic(db, "upgrade", "head")
    assert _one(db, callable_by.format("svc_governance")) is True
    assert _one(db, callable_by.format("svc_qa")) is False
    _alembic(db, "downgrade", "v3_0112")
    assert _one(db, exists) is False
    _alembic(db, "upgrade", "head")
    assert _one(db, exists) is True
    assert _one(db, "SELECT org.organization_count()") is not None


def test_a_migrated_cluster_gives_each_dataset_the_table_it_reads(admin):
    # v3_0114: a shared table and the loaded copies, a deleted job's too, get the scan in the
    # source's Data Space as their root; a policy there then holds for all of them.
    import uuid

    _fresh(admin, "chain_origin", "chain_origin_audit")
    db = _db(admin, "chain_origin")
    _alembic(db, "upgrade", "head")
    _alembic(db, "downgrade", "v3_0113")
    assert _one(db, "SELECT to_regclass('governance.policy_in_force') IS NULL") is True
    ids = {
        name: str(uuid.uuid4())
        for name in "org user home here source scan shared copy old_copy rest_copy".split()
    }
    rows = [
        ("org.organization (id, code, name)", (ids["org"], "o", "O")),
        (
            "org.app_user (id, org_id, external_id, username, display_name)",
            (ids["user"], ids["org"], "kc-s", "s", "S"),
        ),
        *(
            (
                "org.data_space (id, org_id, code, name, steward_id)",
                (ids[space], ids["org"], space.upper(), space, ids["user"]),
            )
            for space in ("home", "here")
        ),
        (
            "catalog.source (id, org_id, data_space_id, name, kind, database_name, secret_ref, mode)",
            (ids["source"], ids["org"], ids["home"], "Shop", "mysql", "shop", "secret/x", "ingest"),
        ),
        *(
            (
                "catalog.dataset (id, org_id, data_space_id, source_id, origin, schema_name, table_name)",
                (ids[name], ids["org"], ids[space], ids["source"], "source", schema, table),
            )
            for name, space, schema, table in (
                ("scan", "home", "shop", "customers"),
                ("shared", "here", "shop", "customers"),
                ("copy", "home", "ws_home", "ingest_customers_1"),
                ("old_copy", "here", "ws_here", "ingest_customers_2"),
                ("rest_copy", "home", "ws_home", "ingest_orders"),
            )
        ),
        *(
            (
                "ingest.ingestion_job (id, org_id, data_space_id, source_id, name, mode,"
                " source_object, target_dataset_id, deleted_at)",
                (
                    str(uuid.uuid4()),
                    ids["org"],
                    ids[space],
                    ids["source"],
                    name,
                    "full",
                    source_object,
                    ids[name],
                    deleted_at,
                ),
            )
            for name, space, source_object, deleted_at in (
                ("copy", "home", "shop.customers", None),
                # A bare name is the source's default schema's, here the MySQL database.
                ("old_copy", "here", "customers", "2026-12-01"),
                ("rest_copy", "home", "/v1/orders", None),
            )
        ),
        (
            "governance.access_policy (id, org_id, data_space_id, dataset_id, name, kind, columns)",
            (str(uuid.uuid4()), ids["org"], ids["home"], ids["scan"], "P", "column", ["phone"]),
        ),
    ]
    conn = psycopg2.connect(db)
    conn.autocommit = True
    with conn.cursor() as cur:
        for into, values in rows:
            cur.execute(f"INSERT INTO {into} VALUES ({', '.join(['%s'] * len(values))})", values)
    conn.close()
    _alembic(db, "upgrade", "head")
    origin = "SELECT origin_dataset_id::text FROM catalog.dataset WHERE id = '{}'"
    assert {
        name: _one(db, origin.format(ids[name])) for name in ("shared", "copy", "old_copy")
    } == (dict.fromkeys(("shared", "copy", "old_copy"), ids["scan"]))
    assert _one(db, origin.format(ids["scan"])) is None
    assert _one(db, origin.format(ids["rest_copy"])) is None
    assert _one(db, "SELECT count(*) FROM governance.policy_in_force") == 4

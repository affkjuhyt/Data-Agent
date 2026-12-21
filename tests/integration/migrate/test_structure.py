"""The generated V3 database matches the counts of the design (tab 3 D5.1) and isolates organisations."""

import pytest

from tests.integration.migrate._ddl import as_role, fails, new_org, one

pytestmark = pytest.mark.integration


def test_object_counts_match_the_design(db):
    tables = one(
        db,
        "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE c.relkind IN ('r','p') AND NOT c.relispartition "
        "AND n.nspname NOT IN ('pg_catalog','information_schema','public')",
    )
    # 183 tables of 21 schemas (context.data_element since 21/12/2026 DF-36,
    # context.business_condition and business_condition_version since
    # 21/12/2026 DF-28, catalog.connection since 21/12/2026, agent.agent_template since 20/12/2026,
    # agent.tool_def since 12/10/2026, schema pack gone 01/11/2026, qa.memory_fact since 03/11/2026,
    # ingest.job_sample since 11/11/2026, catalog.dataset_snapshot and catalog.dataset_contract since
    # 19/11/2026, qa.compute_run since 23/11/2026, document.element, doc_table and table_cell since
    # 23/11/2026, schema exec's 10 gone 13/12/2026) plus one outbox per schema (D5.1).
    assert tables == 183 + 21
    fks = one(
        db,
        "SELECT count(*) FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace "
        "WHERE c.contype = 'f' AND c.conparentid = 0 "
        "AND n.nspname NOT IN ('pg_catalog','information_schema','public')",
    )
    # agent_run.retry_of (12/10/2026); the 21 of schema pack went with it (01/11/2026); the
    # dataset of catalog.dataset_snapshot and of catalog.dataset_contract (19/11/2026); the answer of
    # qa.compute_run (23/11/2026); DI-06's eight (two of element, three of doc_table, one of table_cell, two of chunk,
    # 23/11/2026); the 10 of schema exec went with it (13/12/2026); catalog.connection's source
    # (21/12/2026); the business_condition of context.business_condition_version (21/12/2026, DF-28);
    # the data_element of semantic_measure and semantic_dimension (21/12/2026, DF-36b).
    assert fks == 189


def test_rows_of_another_organisation_are_invisible(db):
    mine, theirs = new_org(db), new_org(db)
    as_role(db, "svc_org", mine)
    assert one(db, "SELECT count(*) FROM org.organization") == 1
    fails(
        db,
        "INSERT INTO org.role (id, org_id, code, name) VALUES (gen_random_uuid(), %s, 'x', 'x')",
        (str(theirs),),
        code="42501",
    )

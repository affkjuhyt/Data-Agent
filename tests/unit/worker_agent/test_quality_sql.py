"""The query each quality rule counts its violations with (UC-06-07)."""

from __future__ import annotations

import pytest

from libs.dataagent_db.models import ingest
from libs.sql_guard import check_read_only
from services.worker_agent.quality import violation_sql

pytestmark = [pytest.mark.unit]


def _rule(kind: str, column: str | None, params: dict[str, object]) -> ingest.QualityRule:
    return ingest.QualityRule(kind=kind, column_name=column, params=params)


def test_not_null_counts_every_row_by_default() -> None:
    sql = violation_sql(_rule("not_null", "gioi_tinh", {}), '"ws"."kh"')
    assert sql == 'SELECT count(*) AS n FROM "ws"."kh" WHERE "gioi_tinh" IS NULL'


def test_not_null_with_where_counts_only_those_groups() -> None:
    # A company has no gender: the column is required of individuals only.
    sql = violation_sql(
        _rule("not_null", "gioi_tinh", {"where": {"customer_segment": ["Cá nhân", "Hộ KD"]}}),
        '"ws"."kh"',
    )
    assert sql == (
        'SELECT count(*) AS n FROM "ws"."kh" WHERE "gioi_tinh" IS NULL'
        " AND CAST(\"customer_segment\" AS text) IN ('Cá nhân', 'Hộ KD')"
    )


def test_a_where_without_values_is_refused() -> None:
    with pytest.raises(ValueError):
        violation_sql(_rule("not_null", "gioi_tinh", {"where": {"segment": []}}), "t")


def test_a_quote_in_a_value_stays_a_literal() -> None:
    sql = violation_sql(_rule("in_list", "x", {"values": ["a'; DROP TABLE t; --"]}), "t")
    assert "'a''; DROP TABLE t; --'" in sql


@pytest.mark.parametrize(
    ("dialect", "quoted"),
    [
        ("mysql", "`gioi_tinh` IS NULL"),
        ("tsql", "[gioi_tinh] IS NULL"),
        ("postgres", '"gioi_tinh" IS NULL'),
    ],
)
def test_a_check_is_written_in_its_sources_dialect(dialect: str, quoted: str) -> None:
    # GEN-12: sent as PostgreSQL to MySQL, "gioi_tinh" is a string literal: IS NULL counted 0.
    sql = violation_sql(_rule("not_null", "gioi_tinh", {}), '"ws"."kh"', dialect)
    assert quoted in sql


def test_freshness_has_a_cutoff_every_dialect_can_run() -> None:
    rule = _rule("freshness", "loaded_at", {"max_age_hours": 6})
    assert "DATEADD(HOUR, -6, GETDATE())" in violation_sql(rule, '"ws"."kh"', "tsql")
    assert "DATE_ADD(CURRENT_TIMESTAMP(), INTERVAL -6 HOUR)" in violation_sql(
        rule, '"ws"."kh"', "mysql"
    )
    assert "INTERVAL '-6 HOUR'" in violation_sql(rule, '"ws"."kh"', "postgres")


def test_a_custom_rule_runs_as_its_author_wrote_it() -> None:
    rule = _rule("custom_sql", None, {"sql": "SELECT 1 FROM `t` WHERE x = 1;"})
    assert (
        violation_sql(rule, "t", "mysql")
        == "SELECT count(*) AS n FROM (SELECT 1 FROM `t` WHERE x = 1) v"
    )


def test_decimal_precision_counts_values_past_its_scale() -> None:
    # DF-29: a value with more than 2 decimal places breaks a scale-2 rule.
    sql = violation_sql(_rule("decimal_precision", "gia", {"scale": 2}), '"ws"."t"')
    assert sql == (
        'SELECT count(*) AS n FROM "ws"."t" WHERE ("gia" IS NOT NULL'
        ' AND CAST("gia" AS numeric) <> round(CAST("gia" AS numeric), 2))'
    )
    # mostly adds the total it looks at, and the same broken condition.
    counted = violation_sql(_rule("decimal_precision", "gia", {"scale": 0, "mostly": 0.99}), "t")
    assert 'count("gia") AS total' in counted
    assert 'round(CAST("gia" AS numeric), 0)' in counted


def test_time_order_compares_two_columns() -> None:
    # DF-29: end_date >= start_date by default; a row with end < start breaks it.
    sql = violation_sql(_rule("time_order", "ngay_ket", {"other": "ngay_bat_dau"}), '"ws"."t"')
    assert sql == (
        'SELECT count(*) AS n FROM "ws"."t" WHERE ("ngay_ket" IS NOT NULL'
        ' AND "ngay_bat_dau" IS NOT NULL AND "ngay_ket" < "ngay_bat_dau")'
    )
    # op "<=" means the column must be the earlier one: it breaks when it is the later.
    le = violation_sql(_rule("time_order", "a", {"other": "b", "op": "<="}), "t")
    assert '"a" > "b"' in le


@pytest.mark.parametrize(
    ("kind", "column", "params"),
    [
        ("decimal_precision", "gia", {"scale": 2}),
        ("decimal_precision", "gia", {"scale": 2, "mostly": 0.9}),
        ("decimal_precision", "gia", {"scale": 2, "row_condition": "loai = 'A'"}),
        ("time_order", "ket", {"other": "bat_dau"}),
        ("time_order", "ket", {"other": "bat_dau", "op": ">", "mostly": 0.95}),
    ],
)
def test_df29_checks_stay_one_read_only_query_in_each_dialect(
    kind: str, column: str, params: dict[str, object]
) -> None:
    for dialect in ("postgres", "mysql", "tsql"):
        sql = violation_sql(_rule(kind, column, params), '"ws"."t"', dialect)
        # The guard parses it the way the engine does: it must stay one read-only query.
        check_read_only(sql, dialect)

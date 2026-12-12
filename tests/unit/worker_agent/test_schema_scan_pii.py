"""The schema scan keeps personal data out of the catalogue by name and by value (GEN-14), and a
column named like a product or an amount is sampled."""

from __future__ import annotations

import pytest

from services.worker_agent.schema_scans import _is_sensitive_column, _redact_personal

pytestmark = [pytest.mark.unit]


@pytest.mark.parametrize(
    "name",
    [
        "email",
        "phone_number",
        "customer_name",
        "FullName",
        "ho_ten",
        "ten_khach",
        "account_no",
        "tax_id",
        "tax_code",
        "ma_so_thue",
        "cccd",
        "home_address",
        "date_of_birth_dob",
        "name",
        "ten",
        "account",
        "so_tai_khoan",
        "ten_kh",
        "ten_nv",
        "customer_type_name",
        # A person's word beside "account" keeps it personal, description or not.
        "customer_account_description",
    ],
)
def test_a_name_that_says_personal_is_never_sampled(name: str) -> None:
    assert _is_sensitive_column(name)


@pytest.mark.parametrize(
    "name",
    [
        "product_name",
        "account_type",
        "tax_amount",
        "invoice_no",
        "region_name",
        "ten_san_pham",
        "loai_tai_khoan",
        "tien_thue",
        # AdventureWorks' general-ledger accounts ("Trade Sales", "Salaries"): a description of
        # what an account is. Its values are still checked for personal data (_redact_personal).
        "account_description",
    ],
)
def test_a_name_that_does_not_is_sampled(name: str) -> None:
    assert not _is_sensitive_column(name)


def test_values_that_hold_personal_data_are_masked_and_labelled() -> None:
    profiles: dict[tuple[str, str, str], dict[str, object]] = {
        ("s", "t", "ma_kh"): {
            "top_values": [
                {"value": "079203001234", "count": 1},
                {"value": "001185000123", "count": 1},
            ],
            "category_values": [{"value": "079203001234", "count": 1}],
            "min_value": "001185000123",
            "max_value": "079203001234",
        },
        ("s", "t", "so_hoa_don"): {
            "top_values": [{"value": "123456789012", "count": 1}],
            "category_values": [{"value": "123456789012", "count": 1}],
            "min_value": "123456789012",
            "max_value": "123456789012",
        },
    }
    _redact_personal(profiles, ("GLOBAL", "VN"))
    ids, invoices = profiles[("s", "t", "ma_kh")], profiles[("s", "t", "so_hoa_don")]
    assert ids["pii_label"] == "national_id"
    assert ids["top_values"] == [{"value": "***", "count": 1}] * 2
    assert ids["category_values"] == [] and ids["min_value"] is None
    assert "pii_label" not in invoices and invoices["max_value"] == "123456789012"


@pytest.mark.parametrize(
    "values",
    [
        # One email repeated: too few distinct values for a label, still masked.
        ["lan@example.com", "lan@example.com", "lan@example.com"],
        # Half the values personal, split across types none of which carries the column alone.
        ["lan@example.com", "0912345678", "INV-0001", "INV-0002"],
    ],
)
def test_masking_does_not_wait_for_a_label(values: list[str]) -> None:
    profiles: dict[tuple[str, str, str], dict[str, object]] = {
        ("s", "t", "c"): {
            "top_values": [{"value": v, "count": 1} for v in values],
            "category_values": [{"value": v, "count": 1} for v in values],
            "min_value": "a",
            "max_value": "z",
        }
    }
    _redact_personal(profiles, ("GLOBAL", "VN"))
    column = profiles[("s", "t", "c")]
    assert all(v["value"] == "***" for v in column["top_values"])  # type: ignore[index, union-attr]
    assert column["category_values"] == [] and column["min_value"] is None


@pytest.mark.req("DF-11")
def test_a_label_keeps_the_evidence_it_rests_on() -> None:
    ids = [f"0792030012{i:02d}" for i in range(20)]
    profiles: dict[tuple[str, str, str], dict[str, object]] = {
        ("s", "t", "ma_kh"): {
            "top_values": [{"value": v, "count": 1} for v in ids[:10]],
            "category_values": [{"value": v, "count": 1} for v in ids],
            "min_value": ids[0],
            "max_value": ids[-1],
        }
    }
    _redact_personal(profiles, ("GLOBAL", "VN"))
    column = profiles[("s", "t", "ma_kh")]
    assert column["pii_label"] == "national_id"
    evidence = column["pii_evidence"]
    assert evidence == {
        "pii_type": evidence["pii_type"],  # type: ignore[index]
        "share": 1.0,
        "distinct_hits": 20,
        "samples_checked": 30,
    }
    # Counts only: no value of the column is in its evidence.
    assert not any(v in str(evidence) for v in ids)


@pytest.mark.parametrize(
    ("column", "table", "personal"),
    [
        # DS-TLC's lookups (11/12/2026): a bare "name" labels a code, and its cut needs the values.
        ("name", "payment_type_code", False),
        ("name", "rate_code", False),
        ("name", "vendor", False),
        ("name", "trip_type_code", False),
        # A person's table, or one whose name says nothing, keeps a bare "name" personal.
        ("name", "customer", True),
        ("name", "employee_type", True),
        ("name", "contacts", True),
        ("name", "", True),
        ("name", "t1", True),
        # A lookup word counts in the table's name only: a tax code says nothing of whose.
        ("tax_code", "invoice", True),
        ("tax_code", "vendor", False),
        ("email", "vendor", True),
    ],
)
def test_a_bare_name_is_read_with_its_tables_name(column: str, table: str, personal: bool) -> None:
    assert _is_sensitive_column(column, table) is personal

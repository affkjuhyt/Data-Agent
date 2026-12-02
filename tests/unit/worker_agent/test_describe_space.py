"""What the Data Space holds, as the agent's describe_space tool reads it (ask/describe.py): the
asker's readable tables once each, the disabled ones not also readable, the metrics by shelf, the
cuts by name with time first. The answer's words are the agent's since wave 2 (25/11/2026)."""

from __future__ import annotations

import uuid

import pytest

from services.worker_agent.agentic.corpus import CorpusBrief, CorpusDoc, CorpusMetric, CorpusTable
from services.worker_agent.ask.describe import TIME_CUT, cut_names, overview_of
from services.worker_agent.understand.resolver import DimensionEntry, Vocabulary

pytestmark = [pytest.mark.unit]


def _brief(tables: list[str]) -> CorpusBrief:
    return CorpusBrief(
        tables=tuple(CorpusTable(t, t, None, ()) for t in tables),
        joins=(),
        metrics=(
            CorpusMetric("DOANH_THU", "Doanh thu", True),
            CorpusMetric("SO_DON", "Số đơn Internet", True),
            CorpusMetric("TIP", "Tiền tip", False),
        ),
        dimensions=(),
        documents=(CorpusDoc("Chính sách và báo cáo kinh doanh", ("pdf",)),),
        pages=(),
    )


def test_each_table_is_counted_once_and_a_readable_one_is_not_also_disabled() -> None:
    # 25/11: "bộ dữ liệu này đang nói về gì" listed 46 table names, each twice.
    tables = ["public.fact_internet_sales", "public.dim_product", "public.fact_internet_sales"]
    space = overview_of(
        _brief(tables),
        ("public.dim_currency", "public.dim_product"),
        name="AdventureWorks",
        description="Kho dữ liệu mẫu",
        dimensions=(TIME_CUT, "Nhóm sản phẩm", "Nhóm sản phẩm"),
    )
    assert space.readable == ("public.fact_internet_sales", "public.dim_product")
    assert space.disabled == ("public.dim_currency",)
    assert space.certified == ("Doanh thu", "Số đơn Internet")
    assert space.drafts == ("Tiền tip",)
    assert space.documents == ("Chính sách và báo cáo kinh doanh",)
    assert space.dimensions == (TIME_CUT, "Nhóm sản phẩm")
    assert (space.name, space.description) == ("AdventureWorks", "Kho dữ liệu mẫu")


def test_the_time_cuts_are_one_way_of_asking_and_come_first() -> None:
    dims = [
        DimensionEntry(uuid.uuid4(), "nhom_hang", "Nhóm sản phẩm"),
        DimensionEntry(uuid.uuid4(), "ngay_dat", "Ngày đặt hàng", is_time=True),
        DimensionEntry(uuid.uuid4(), "ngay_giao", "Ngày giao hàng", is_time=True),
    ]
    assert cut_names(Vocabulary([], dims, [], {})) == (TIME_CUT, "Nhóm sản phẩm")

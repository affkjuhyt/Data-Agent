"""The semantic model as YAML, in and out (R1-06, D4) against PostgreSQL as svc_context: a file
imported into one Data Space exports back to the same file, importing it again changes nothing, a
changed formula is a new draft version, and nothing is approved by an import."""

from __future__ import annotations

import datetime
import pathlib
from typing import Any

import pytest
import yaml
from psycopg2.extras import Json

from libs.dataagent_db import engine_for, scoped_session
from services.api.kernel.auth import Principal
from services.api.modules.context import semantic_yaml as sy

from .conftest import Seed

pytestmark = [pytest.mark.integration]

MODEL = """
version: 1
semantic_models:
  - name: khoan_vay
    label: Khoản vay
    model: silver.loan
    primary_key: [loan_id]
    dimensions:
      - {name: ngay, label: Ngày, type: time, expr: as_of_date}
      - {name: san_pham, label: Sản phẩm, type: categorical, expr: product_code}
    measures:
      - {name: du_no, label: Dư nợ, agg: sum, expr: balance, additivity: semi, unit: tỷ đồng}
      - name: no_xau
        label: Nợ xấu
        agg: sum
        expr: CASE WHEN group_code >= 3 THEN balance ELSE 0 END
        additivity: semi
      # Two aggregates: no single agg over a column says it, so it is kept whole.
      - {name: du_no_rong, label: Dư nợ ròng, agg: sum, expr: SUM(balance) - SUM(provision)}
  - name: chi_nhanh
    label: Chi nhánh
    model: silver.branch
    primary_key: [code]
    dimensions:
      - {name: vung, label: Vùng, type: categorical, expr: region_name}
relationships:
  - {from: silver.loan, from_columns: [branch_code], to: silver.branch, to_columns: [code],
     cardinality: many_to_one}
metrics:
  - name: NPL_RATIO
    label: Tỷ lệ nợ xấu
    expr: no_xau / du_no * 100
    period_semantics: end_of_period
    time_grain: month
    unit: "%"
    decimals: 2
    direction: lower_better
    dimensions: [san_pham, vung]
    filters: [{dimension: san_pham, op: "!=", values: [NOI_BO]}]
  - name: DU_NO
    label: Dư nợ
    expr: du_no
    period_semantics: end_of_period
    unit: tỷ đồng
"""


class Space:
    def __init__(self, seed: Seed) -> None:
        self.seed = seed
        self.org = seed.org()
        self.user = seed.row(
            "org.app_user",
            org_id=self.org,
            external_id="kc-steward",
            username="steward",
            display_name="Steward",
            status="active",
        )
        self.id = seed.row(
            "org.data_space", org_id=self.org, code="DS-TD", name="Tín dụng", steward_id=self.user
        )
        for table in ("loan", "branch"):
            seed.row(
                "catalog.dataset",
                org_id=self.org,
                data_space_id=self.id,
                origin="derived",
                schema_name="silver",
                table_name=table,
                enabled=True,
            )
        self.principal = Principal(
            user_id=self.user, org_id=self.org, external_id="kc-steward", data_space_id=self.id
        )

    async def load(self, text: str) -> sy.ImportReport:
        async with scoped_session("svc_context", self.org, self.user) as session:
            return await sy.import_model(session, self.principal, self.id, sy.parse(text))

    async def export(self) -> dict[str, Any]:
        async with scoped_session("svc_context", self.org, self.user) as session:
            return await sy.export_model(session, self.id)

    def all(self, sql: str) -> list[tuple[Any, ...]]:
        with self.seed.conn.cursor() as cur:
            cur.execute(sql, (str(self.id),))
            return list(cur.fetchall())

    def approve_all(self) -> None:
        # What review does (UC-07-03); the import itself never does it.
        with self.seed.conn.cursor() as cur:
            cur.execute(
                "UPDATE context.relationship SET status = 'active', updated_by = %s"
                " WHERE data_space_id = %s",
                (str(self.user), str(self.id)),
            )


async def test_a_model_imports_unapproved_and_exports_back_the_same(seed: Seed) -> None:
    space = Space(seed)
    report = await space.load(MODEL)
    assert report.created == {
        "semantic_model": 2,
        "dimension": 3,
        "measure": 3,
        "relationship": 1,
        "metric": 2,
    }
    # Nothing is approved by an import: review (UC-07-03) acts on the events.
    assert space.all("SELECT status FROM context.relationship WHERE data_space_id = %s") == [
        ("pending_review",)
    ]
    assert sorted(
        space.all(
            "SELECT m.code, m.status, v.version, v.status FROM context.metric m JOIN"
            " context.metric_version v ON v.metric_id = m.id WHERE m.data_space_id = %s"
        )
    ) == [("DU_NO", "draft", 1, "draft"), ("NPL_RATIO", "draft", 1, "draft")]
    events = [
        e
        for (e,) in space.all(
            "SELECT o.event_type FROM context.outbox o JOIN context.metric m ON m.id ="
            " o.aggregate_id WHERE m.data_space_id = %s"
        )
    ]
    assert sorted(events) == ["metric.created", "metric.created"]
    # A measure written as agg over a column is stored aggregated, and exported back as written.
    assert space.all(
        "SELECT expression FROM context.semantic_measure WHERE data_space_id = %s AND code = 'du_no'"
    ) == [("SUM(balance)",)]
    assert space.all(
        "SELECT expression FROM context.semantic_measure WHERE data_space_id = %s"
        " AND code IN ('no_xau', 'du_no_rong') ORDER BY code"
    ) == [
        ("SUM(balance) - SUM(provision)",),
        ("SUM(CASE WHEN group_code >= 3 THEN balance ELSE 0 END)",),
    ]

    space.approve_all()
    exported = await space.export()
    wanted = yaml.safe_load(MODEL)
    for metric in wanted["metrics"]:
        metric.setdefault("time_grain", "day")
        metric.setdefault("decimals", 2)
        metric.setdefault("direction", "neutral")
        metric.setdefault("additivity", "none")
        metric.setdefault("filters", [])
        metric["dimensions"] = sorted(metric.get("dimensions", []))
    exported_metrics = {m["name"]: m for m in exported["metrics"]}
    for metric in wanted["metrics"]:
        got = exported_metrics[metric["name"]]
        assert {k: got.get(k) for k in metric} == metric
    # Exported in code order, defaults written out; otherwise each model as the file wrote it.
    for model in wanted["semantic_models"]:
        model.setdefault("measures", [])
        for measure in model["measures"]:
            measure.setdefault("additivity", "full")
        model["measures"].sort(key=lambda m: m["name"])
        model["dimensions"].sort(key=lambda d: d["name"])
    by_name = {m["name"]: m for m in exported["semantic_models"]}
    assert [by_name[m["name"]] for m in wanted["semantic_models"]] == wanted["semantic_models"]
    assert exported["relationships"] == wanted["relationships"]


async def test_importing_again_changes_nothing_and_a_new_formula_is_a_draft_version(
    seed: Seed,
) -> None:
    space = Space(seed)
    await space.load(MODEL)
    again = await space.load(MODEL)
    assert again.created == {} and again.updated == {}
    assert again.unchanged["metric"] == 2 and again.unchanged["relationship"] == 1

    changed = MODEL.replace("expr: no_xau / du_no * 100", "expr: no_xau / du_no * 1000")
    report = await space.load(changed)
    assert report.updated == {"metric": 1}
    assert sorted(
        space.all(
            "SELECT v.version, v.status, v.expression FROM context.metric_version v JOIN"
            " context.metric m ON m.id = v.metric_id WHERE m.data_space_id = %s"
            " AND m.code = 'NPL_RATIO'"
        )
    ) == [(1, "draft", "no_xau / du_no * 100"), (2, "draft", "no_xau / du_no * 1000")]


def _pending(seed: Seed, space: Space, age: datetime.timedelta) -> None:
    requested_at = (datetime.datetime.now(datetime.UTC) - age).isoformat()
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.semantic_entity SET pending_change = %s"
            " WHERE data_space_id = %s AND code = 'khoan_vay'",
            (Json({"action": "update", "requested_at": requested_at}), str(space.id)),
        )


async def test_import_skips_an_entity_with_a_pending_change(seed: Seed) -> None:
    """A change of the entity waits for review: the import does not overwrite what the reviewer
    is looking at, nor the entity's dimensions."""
    space = Space(seed)
    await space.load(MODEL)
    _pending(seed, space, datetime.timedelta(minutes=1))
    changed = MODEL.replace("label: Khoản vay", "label: Khoản vay mới").replace(
        "label: Sản phẩm,", "label: Dòng sản phẩm,"
    )
    report = await space.load(changed)
    assert report.skipped_pending == {"semantic_model": 1}
    assert report.pending_entities == ["khoan_vay"] and "dimension" not in report.updated
    assert space.all(
        "SELECT name FROM context.semantic_entity WHERE data_space_id = %s AND code = 'khoan_vay'"
    ) == [("Khoản vay",)]
    assert space.all(
        "SELECT name FROM context.semantic_dimension WHERE data_space_id = %s"
        " AND code = 'san_pham'"
    ) == [("Sản phẩm",)]


async def test_import_overwrites_a_change_no_proposal_answered_in_an_hour(seed: Seed) -> None:
    space = Space(seed)
    await space.load(MODEL)
    _pending(seed, space, datetime.timedelta(hours=2))
    report = await space.load(MODEL.replace("label: Khoản vay", "label: Khoản vay mới"))
    assert report.updated.get("semantic_model") == 1 and not report.skipped_pending
    assert space.all(
        "SELECT name, pending_change FROM context.semantic_entity WHERE data_space_id = %s"
        " AND code = 'khoan_vay'"
    ) == [("Khoản vay mới", None)]


async def test_a_draft_above_the_certified_version_the_file_holds_is_no_change(
    seed: Seed,
) -> None:
    # SO_CHUYEN_XANH (11/12/2026): an empty draft made on the screen sat above the certified
    # version, and every import of ds-tlc.yaml added a version equal to the certified one.
    space = Space(seed)
    await space.load(MODEL)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE context.metric_version v SET status = 'certified', certified_by = %s,"
            " certified_at = now(), valid_from = now() FROM context.metric m"
            " WHERE m.id = v.metric_id AND m.data_space_id = %s AND m.code = 'NPL_RATIO'",
            (str(space.user), str(space.id)),
        )
        cur.execute(
            "INSERT INTO context.metric_version (id, org_id, metric_id, version, status,"
            " display_name, expression, period_semantics, change_note)"
            " SELECT gen_random_uuid(), v.org_id, v.metric_id, 2, 'draft', v.display_name,"
            " 'no_xau', v.period_semantics, 'Bản nháp mới' FROM context.metric_version v JOIN"
            " context.metric m ON m.id = v.metric_id WHERE m.data_space_id = %s"
            " AND m.code = 'NPL_RATIO'",
            (str(space.id),),
        )
    again = await space.load(MODEL)
    assert again.updated == {} and again.unchanged["metric"] == 2
    # A formula that is neither the draft nor the certified one is a new version still.
    report = await space.load(MODEL.replace("no_xau / du_no * 100", "no_xau / du_no * 1000"))
    assert report.updated == {"metric": 1}


async def test_a_file_that_does_not_resolve_writes_nothing(seed: Seed) -> None:
    space = Space(seed)
    broken = MODEL.replace("model: silver.branch", "model: silver.khong_co").replace(
        "expr: du_no\n", "expr: du_no + phi\n"
    )
    with pytest.raises(sy.ImportProblem) as caught:
        await space.load(broken)
    assert any("silver.khong_co" in p for p in caught.value.problems)
    assert any("phi" in p for p in caught.value.problems)
    assert space.all("SELECT count(*) FROM context.semantic_entity WHERE data_space_id = %s") == [
        (0,)
    ]


async def test_a_personal_table_is_refused_as_an_entity(seed: Seed) -> None:
    # BR-111: an entity is the whole Data Space's context, a personal table its owner's alone.
    space = Space(seed)
    with seed.conn.cursor() as cur:
        cur.execute(
            "UPDATE catalog.dataset SET scope = 'personal' WHERE data_space_id = %s"
            " AND table_name = 'branch'",
            (str(space.id),),
        )
    with pytest.raises(sy.ImportProblem) as caught:
        await space.load(MODEL)
    assert any("silver.branch là bảng cá nhân" in p for p in caught.value.problems)


async def test_a_name_two_datasets_share_is_refused_and_an_id_resolves(seed: Seed) -> None:
    # GEN-22: two sources of one space may each have silver.loan; the name fits neither.
    space = Space(seed)
    source = seed.row(
        "catalog.source",
        org_id=space.org,
        data_space_id=space.id,
        name="Kho thứ hai",
        kind="postgresql",
        secret_ref=f"secret/tenants/{space.org}/second",
        status="active",
    )
    other = seed.row(
        "catalog.dataset",
        org_id=space.org,
        data_space_id=space.id,
        source_id=source,
        origin="source",
        schema_name="silver",
        table_name="loan",
        enabled=True,
    )
    with pytest.raises(sy.ImportProblem) as caught:
        await space.load(MODEL)
    assert any("nhiều nguồn" in p and str(other) in p for p in caught.value.problems)

    by_id = MODEL.replace("model: silver.loan", f"model: {other}").replace(
        "from: silver.loan", f"from: {other}"
    )
    by_id = by_id.replace(
        "    time_grain: month\n", "    time_grain: month\n    time_dimension: ngay\n", 1
    )
    await space.load(by_id)
    space.approve_all()
    exported = await space.export()
    loan = next(m for m in exported["semantic_models"] if m["name"] == "khoan_vay")
    assert loan["model"] == str(other)
    assert exported["relationships"][0]["from"] == str(other)
    npl = next(m for m in exported["metrics"] if m["name"] == "NPL_RATIO")
    assert npl["time_dimension"] == "ngay"


async def test_functions_and_literals_in_a_metric_are_not_taken_for_measures(seed: Seed) -> None:
    space = Space(seed)
    guarded = MODEL.replace("expr: no_xau / du_no * 100", 'expr: "no_xau / NULLIF(du_no, 0) * 100"')
    await space.load(guarded)
    wrong = MODEL.replace(
        "expr: no_xau / du_no * 100",
        'expr: "CASE WHEN du_no > 0 THEN no_xau / du_no ELSE phi END"',
    )
    with pytest.raises(sy.ImportProblem) as caught:
        await space.load(wrong)
    # Only the measure that does not exist is named, not CASE, WHEN, THEN, ELSE or END.
    assert [p for p in caught.value.problems if "measure chưa định nghĩa" in p] == [
        "metrics.NPL_RATIO: expr nêu measure chưa định nghĩa phi"
    ]


async def test_a_time_dimension_that_is_not_one_is_refused(seed: Seed) -> None:
    space = Space(seed)
    wrong = MODEL.replace(
        "    time_grain: month\n", "    time_grain: week\n    time_dimension: san_pham\n", 1
    )
    with pytest.raises(sy.ImportProblem) as caught:
        await space.load(wrong)
    assert any("time_dimension san_pham" in p for p in caught.value.problems)


def test_the_command_line_exports_and_dry_runs(
    seed: Seed, tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    space = Space(seed)
    path = tmp_path / "model.yaml"
    path.write_text(MODEL, encoding="utf-8")
    args = ["--org", str(space.org), "--space", "DS-TD"]

    def main(argv: list[str]) -> int:
        # Each run is a process of its own in use: its own event loop, so no pooled connection
        # of another loop.
        engine_for.cache_clear()
        try:
            return sy.main(argv)
        finally:
            engine_for.cache_clear()

    assert main(["import", str(path), *args, "--as", "steward", "--dry-run"]) == 0
    out = yaml.safe_load(capsys.readouterr().out)
    assert out["dry_run"] is True and out["created"]["metric"] == 2
    assert space.all("SELECT count(*) FROM context.metric WHERE data_space_id = %s") == [(0,)]
    assert main(["import", str(path), *args, "--as", "steward"]) == 0
    capsys.readouterr()
    assert main(["export", *args]) == 0
    exported = yaml.safe_load(capsys.readouterr().out)
    assert [m["name"] for m in exported["metrics"]] == ["DU_NO", "NPL_RATIO"]


@pytest.mark.parametrize(
    ("file", "database"), [("ds-aw.yaml", "adventureworks_dw"), ("ds-tlc.yaml", "tlc_trips")]
)
async def test_the_demo_models_import_whole(seed: Seed, file: str, database: str) -> None:
    # deploy/docker/semantic/: the models DS-AW (AdventureWorksDW) and DS-TLC (the NYC TLC trip
    # records) are tested with, on their tables as a scan of the source catalogues them.
    space = Space(seed)
    text = (pathlib.Path(__file__).parents[3] / "deploy/docker/semantic" / file).read_text(
        encoding="utf-8"
    )
    model = yaml.safe_load(text)
    source = seed.row(
        "catalog.source",
        org_id=space.org,
        data_space_id=space.id,
        name=database,
        kind="postgresql",
        database_name=database,
        secret_ref=f"secret/tenants/{space.org}/demo-postgres",
    )
    for sm in model["semantic_models"]:
        schema, table = sm["model"].split(".")
        seed.row(
            "catalog.dataset",
            org_id=space.org,
            data_space_id=space.id,
            source_id=source,
            origin="source",
            schema_name=schema,
            table_name=table,
            enabled=True,
        )
    report = await space.load(text)
    assert report.created["semantic_model"] == len(model["semantic_models"])
    assert report.created["metric"] == len(model["metrics"])
    assert report.created["relationship"] == len(model["relationships"])
    # The demo's synonyms are proposals: every one pending review, none active (BR-100).
    assert report.created["synonym"] == len(model["synonyms"])
    assert space.all(
        "SELECT status, count(*) FROM context.synonym WHERE data_space_id = %s GROUP BY status"
    ) == [("pending_review", len(model["synonyms"]))]
    # Its glossary terms too: proposals, each with the event POST /v1/terms emits.
    terms = model.get("glossary", [])
    assert report.created.get("glossary_term", 0) == len(terms)
    if terms:
        assert space.all(
            "SELECT status, count(*) FROM context.glossary_term WHERE data_space_id = %s"
            " GROUP BY status"
        ) == [("pending_review", len(terms))]
    exported = await space.export()
    assert "synonyms" not in exported  # the export writes the active ones only
    assert "glossary" not in exported
    assert sorted(m["name"] for m in exported["metrics"]) == sorted(
        m["name"] for m in model["metrics"]
    )
    if terms:
        # Once reviewed, a term exports as it was written, meanings and default included.
        space.all(
            "UPDATE context.glossary_term SET status = 'active' WHERE data_space_id = %s"
            " RETURNING id"
        )
        again = await space.export()
        assert [t["term"] for t in again["glossary"]] == sorted(t["term"] for t in terms)
        valid = next(t for t in again["glossary"] if t["term"] == "hợp lệ")
        assert [m["label"] for m in valid["meanings"]] == [
            "Quãng đường lớn hơn 0",
            "Tổng tiền không âm",
            "Không tính chuyến Flex Fare",
        ]
        assert "default_meaning" not in valid
        assert (await space.load(text)).unchanged.get("glossary_term") == len(terms)


async def test_a_glossary_default_outside_its_meanings_is_refused(seed: Seed) -> None:
    space = Space(seed)
    with pytest.raises(sy.ImportProblem) as problem:
        await space.load(
            "version: 1\nglossary:\n  - {term: hợp lệ, definition: x,"
            " meanings: [{label: a}], default_meaning: 1}\n"
        )
    assert "default_meaning" in str(problem.value)


MODEL_BC = """
version: 1
semantic_models:
  - name: khoan_vay
    label: Khoản vay
    model: silver.loan
    primary_key: [loan_id]
    dimensions:
      - {name: san_pham, label: Sản phẩm, type: categorical, expr: product_code}
    measures:
      - {name: du_no, label: Dư nợ, agg: sum, expr: balance, additivity: semi}
business_conditions:
  - code: CHI_BAN_LE
    label: Chỉ bán lẻ
    tree: {op: leaf, leaf: {dimension: san_pham, op: "=", values: [RETAIL]}}
metrics:
  - name: DU_NO_BL
    label: Dư nợ bán lẻ
    expr: du_no
    period_semantics: end_of_period
    dimensions: [san_pham]
    business_conditions: [CHI_BAN_LE]
"""


async def test_a_business_condition_imports_as_draft_and_a_metric_references_it(seed: Seed) -> None:
    space = Space(seed)
    report = await space.load(MODEL_BC)
    assert report.created.get("business_condition") == 1
    assert space.all(
        "SELECT bc.code, bc.status, v.status, v.tree FROM context.business_condition bc"
        " JOIN context.business_condition_version v ON v.business_condition_id = bc.id"
        " WHERE bc.data_space_id = %s"
    ) == [
        (
            "CHI_BAN_LE",
            "active",
            "draft",
            {"op": "leaf", "leaf": {"dimension": "san_pham", "op": "=", "values": ["RETAIL"]}},
        )
    ]
    # The metric's version carries the condition code; nothing is approved by the import.
    assert space.all(
        "SELECT v.business_condition_codes FROM context.metric_version v"
        " JOIN context.metric m ON m.id = v.metric_id"
        " WHERE m.data_space_id = %s AND m.code = 'DU_NO_BL'"
    ) == [(["CHI_BAN_LE"],)]
    events = [
        e
        for (e,) in space.all(
            "SELECT event_type FROM context.outbox WHERE event_type LIKE 'business_condition%%'"
            " AND org_id IN (SELECT org_id FROM org.data_space WHERE id = %s)"
        )
    ]
    assert events == ["business_condition.created"]
    # Importing the same file again adds no version.
    again = await space.load(MODEL_BC)
    assert again.unchanged.get("business_condition") == 1
    # It exports back, condition and reference both.
    exported = await space.export()
    assert exported.get("business_conditions") == [
        {
            "code": "CHI_BAN_LE",
            "label": "Chỉ bán lẻ",
            "tree": {
                "op": "leaf",
                "leaf": {"dimension": "san_pham", "op": "=", "values": ["RETAIL"]},
            },
        }
    ]
    metric = next(m for m in exported["metrics"] if m["name"] == "DU_NO_BL")
    assert metric["business_conditions"] == ["CHI_BAN_LE"]


MODEL_DE = """
version: 1
semantic_models:
  - name: khoan_vay
    label: Khoản vay
    model: silver.loan
    primary_key: [loan_id]
    dimensions:
      - {name: san_pham, label: Sản phẩm, type: categorical, expr: product_code}
    measures:
      - {name: du_no, label: Dư nợ, agg: sum, expr: balance, additivity: semi, data_element: TIEN_VND}
data_elements:
  - code: TIEN_VND
    name: Số tiền (VND)
    description: Số tiền bằng đồng, không âm
    base_type: decimal
    unit: đồng
    decimals: 0
    min_value: 0
    example_value: "1000000"
  - code: MA_TRANG_THAI
    name: Mã trạng thái
    base_type: enum
    allowed_values: [MO, DONG, HUY]
"""


async def test_a_data_element_imports_active_and_exports_back_the_same(seed: Seed) -> None:
    # DF-36: a reusable value-domain is written as read (like a dimension/measure), active at once.
    space = Space(seed)
    report = await space.load(MODEL_DE)
    assert report.created.get("data_element") == 2
    assert space.all(
        "SELECT code, status, base_type, unit, decimals, min_value FROM context.data_element"
        " WHERE data_space_id = %s ORDER BY code"
    ) == [
        ("MA_TRANG_THAI", "active", "enum", None, None, None),
        ("TIEN_VND", "active", "decimal", "đồng", 0, 0),
    ]
    # DF-36b: the measure that named TIEN_VND carries its id.
    assert space.all(
        "SELECT m.data_element_id IS NOT NULL FROM context.semantic_measure m"
        " JOIN context.data_element de ON de.id = m.data_element_id"
        " WHERE m.data_space_id = %s AND m.code = 'du_no' AND de.code = 'TIEN_VND'"
    ) == [(True,)]
    # Importing the same file again writes nothing.
    again = await space.load(MODEL_DE)
    assert again.unchanged.get("data_element") == 2
    # It exports back, both elements, only the fields they set.
    exported = await space.export()
    assert exported.get("data_elements") == [
        {
            "code": "MA_TRANG_THAI",
            "name": "Mã trạng thái",
            "base_type": "enum",
            "allowed_values": ["MO", "DONG", "HUY"],
        },
        {
            "code": "TIEN_VND",
            "name": "Số tiền (VND)",
            "description": "Số tiền bằng đồng, không âm",
            "base_type": "decimal",
            "unit": "đồng",
            "decimals": 0,
            "min_value": 0.0,
            "example_value": "1000000",
        },
    ]
    du_no = next(
        m for sm in exported["semantic_models"] for m in sm["measures"] if m["name"] == "du_no"
    )
    assert du_no["data_element"] == "TIEN_VND"


async def test_a_measure_naming_an_undefined_data_element_is_refused(seed: Seed) -> None:
    space = Space(seed)
    bad = MODEL_DE.replace("data_element: TIEN_VND}", "data_element: KHONG_CO}")
    with pytest.raises(sy.ImportProblem):
        await space.load(bad)


async def test_a_data_element_with_min_above_max_is_refused(seed: Seed) -> None:
    space = Space(seed)
    bad = MODEL_DE.replace("min_value: 0", "min_value: 9\n    max_value: 1")
    with pytest.raises((sy.ImportProblem, ValueError)):
        await space.load(bad)


async def test_a_metric_naming_an_undefined_business_condition_is_refused(seed: Seed) -> None:
    space = Space(seed)
    bad = MODEL_BC.replace("business_conditions: [CHI_BAN_LE]", "business_conditions: [KHONG_CO]")
    with pytest.raises(sy.ImportProblem):
        await space.load(bad)

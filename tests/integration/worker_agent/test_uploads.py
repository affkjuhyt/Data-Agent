"""A committed upload becomes a workspace table and a catalogued dataset (UC-04-08)."""

from __future__ import annotations

import json
import uuid

import pytest

from libs.dataagent_db import versioning
from libs.dataagent_db.outbox_relay import Event
from services.worker_agent import uploads

from .conftest import Seed

pytestmark = [pytest.mark.integration]


async def test_a_committed_upload_catalogues_its_columns_with_their_types(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Upload test")
    user = seed.row("org.app_user", org_id=org, external_id="kc-u", username="u", display_name="U")
    space = seed.row("org.data_space", org_id=org, code="DS-UP", name="Up", steward_id=user)
    dataset = uuid.uuid4()
    upload = seed.row(
        "ingest.file_upload",
        org_id=org,
        data_space_id=space,
        uploader_id=user,
        file_name="doanh_thu.csv",
        object_key="k",
        size_bytes=1,
        column_map=json.dumps(
            [
                {"name": "region", "type": "string"},
                {"name": "net_revenue", "type": "number"},
                {"name": "month", "type": "string"},
                {"name": "day", "type": "date"},
            ]
        ),
        target_dataset_id=dataset,
        error_ratio=0,
        status="committed",
    )

    async def _read(_key: str) -> bytes:
        return b"region,net_revenue,month,day\nHN,95,2026-09,2026-09-30\n"

    monkeypatch.setattr(uploads, "_read_object", _read)
    await uploads.handle(
        Event(
            uuid.uuid4(),
            org,
            uploads.COMMITTED,
            "file_upload",
            upload,
            {"uploader_id": str(user)},
        )
    )

    # The semantic compiler reads the text month as text and the date as a date.
    with seed.conn.cursor() as cur:
        cur.execute(
            "SELECT name, data_type, normalized_type FROM catalog.column_meta "
            "WHERE dataset_id = %s ORDER BY ordinal",
            (str(dataset),),
        )
        assert cur.fetchall() == [
            ("region", "text", "string"),
            ("net_revenue", "numeric", "decimal"),
            ("month", "text", "string"),
            ("day", "date", "date"),
        ]


async def test_a_vietnamese_csv_lands_with_its_numbers_dates_and_header_row(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    # GEN-02: "1.234,5" became "1.234.5" and failed, "02/03/2024" went to the server's DateStyle
    # (MDY: 3 February), and the saved header row and encoding were ignored.
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Upload VN")
    user = seed.row("org.app_user", org_id=org, external_id="kc-v", username="v", display_name="V")
    space = seed.row("org.data_space", org_id=org, code="DS-VN", name="VN", steward_id=user)
    upload = seed.row(
        "ingest.file_upload",
        org_id=org,
        data_space_id=space,
        uploader_id=user,
        file_name="bao_cao.csv",
        object_key="k",
        size_bytes=1,
        header_row=2,
        encoding="utf-16",
        column_map=json.dumps(
            [
                {"name": "chi_nhanh", "type": "string"},
                {"name": "doanh_thu", "type": "number"},
                {"name": "ty_le", "type": "percent"},
                {"name": "ngay", "type": "date"},
            ]
        ),
        target_dataset_id=uuid.uuid4(),
        error_ratio=0,
        status="committed",
    )
    body = (
        "Báo cáo doanh thu quý 1\n"
        "Chi nhánh;Doanh thu;Tỷ lệ;Ngày\n"
        "Hà Nội;1.234,5;12,5%;02/03/2024\n"
        "Đà Nẵng;(2.000);7%;13/02/2024\n"
    ).encode("utf-16")

    async def _read(_key: str) -> bytes:
        return body

    monkeypatch.setattr(uploads, "_read_object", _read)
    event = Event(
        uuid.uuid4(), org, uploads.COMMITTED, "file_upload", upload, {"uploader_id": str(user)}
    )
    await uploads.handle(event)

    table = seed.one(
        "SELECT validation->>'table_name' FROM ingest.file_upload WHERE id = %s", upload
    )
    rows = seed.all(
        f'SELECT chi_nhanh, doanh_thu, ty_le, ngay FROM workspace."{table}" ORDER BY ngay'
    )
    labels = seed.all(
        "SELECT name, display_name FROM catalog.column_meta c JOIN ingest.file_upload u"
        " ON u.target_dataset_id = c.dataset_id WHERE u.id = %s ORDER BY ordinal",
        upload,
    )
    # The mapped names are physical already; the headers as written are kept as labels.
    assert labels == [
        ("chi_nhanh", "Chi nhánh"),
        ("doanh_thu", "Doanh thu"),
        ("ty_le", "Tỷ lệ"),
        ("ngay", "Ngày"),
    ]
    assert [(r[0], str(r[1]), str(r[2]), r[3].isoformat()) for r in rows] == [
        ("Đà Nẵng", "-2000", "7", "2024-02-13"),
        ("Hà Nội", "1234.5", "12.5", "2024-03-02"),
    ]


async def test_an_ambiguous_column_reads_by_its_data_spaces_ingest_profile(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    # GEN-11: "1,234" and "02/03/2024" fit both conventions; an en-US space reads them its way.
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Upload US")
    user = seed.row(
        "org.app_user", org_id=org, external_id="kc-us", username="us", display_name="U"
    )
    space = seed.row(
        "org.data_space",
        org_id=org,
        code="DS-US",
        name="US",
        steward_id=user,
        ingest_profile=json.dumps({"locale": "en-US"}),
    )
    upload = seed.row(
        "ingest.file_upload",
        org_id=org,
        data_space_id=space,
        uploader_id=user,
        file_name="sales.csv",
        object_key="k",
        size_bytes=1,
        column_map=json.dumps(
            [{"name": "amount", "type": "number"}, {"name": "day", "type": "date"}]
        ),
        target_dataset_id=uuid.uuid4(),
        error_ratio=0,
        status="committed",
    )

    async def _read(_key: str) -> bytes:
        return b'amount,day\n"1,234",02/03/2024\n'

    monkeypatch.setattr(uploads, "_read_object", _read)
    event = Event(
        uuid.uuid4(), org, uploads.COMMITTED, "file_upload", upload, {"uploader_id": str(user)}
    )
    await uploads.handle(event)
    table = seed.one(
        "SELECT validation->>'table_name' FROM ingest.file_upload WHERE id = %s", upload
    )
    [(amount, day)] = seed.all(f'SELECT amount, day FROM workspace."{table}"')
    assert (str(amount), day.isoformat()) == ("1234", "2024-02-03")


def _upload(
    seed: Seed, org: uuid.UUID, space: uuid.UUID, user: uuid.UUID, **extra: object
) -> uuid.UUID:
    return seed.row(
        "ingest.file_upload",
        org_id=org,
        data_space_id=space,
        uploader_id=user,
        file_name="chi_nhanh.csv",
        size_bytes=1,
        column_map=json.dumps(
            [{"name": "branch", "type": "string"}, {"name": "n", "type": "number"}]
        ),
        error_ratio=0,
        status="committed",
        **extra,
    )


async def _commit(org: uuid.UUID, upload: uuid.UUID, user: uuid.UUID) -> None:
    await uploads.handle(
        Event(
            uuid.uuid4(), org, uploads.COMMITTED, "file_upload", upload, {"uploader_id": str(user)}
        )
    )


def _relkind(seed: Seed, name: str) -> object:
    return seed.one(
        "SELECT c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
        " WHERE n.nspname = 'workspace' AND c.relname = %s",
        name,
    )


@pytest.mark.parametrize("before_versioning", [False, True])
async def test_an_upload_into_a_table_writes_its_next_version_and_keeps_the_one_before(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, before_versioning: bool
) -> None:
    # DF-03: the second upload used to land in a table of its own that nothing pointed at, and a
    # replace dropped what an answer had read. Now `replace` writes v2 and keeps v1 as it was,
    # `keep` appends to the current version; a table uploaded before versioning becomes v1.
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Versions")
    user = seed.row("org.app_user", org_id=org, external_id="kc-v", username="v", display_name="V")
    space = seed.row("org.data_space", org_id=org, code="DS-V", name="V", steward_id=user)
    files = {
        "v1": b"branch,n\nHN,1\nSG,2\n",
        "v2": b"branch,n\nDN,3\n",
        "v3": b"branch,n\nHP,4\n",
    }

    async def _read(key: str) -> bytes:
        return files[key]

    monkeypatch.setattr(uploads, "_read_object", _read)
    dataset = uuid.uuid4()
    monkeypatch.setattr(versioning, "ENABLED", not before_versioning)
    await _commit(
        org, _upload(seed, org, space, user, object_key="v1", target_dataset_id=dataset), user
    )
    monkeypatch.setattr(versioning, "ENABLED", True)
    name = seed.one("SELECT table_name FROM catalog.dataset WHERE id = %s", dataset)
    v1, v2 = versioning.physical_name(name, 1), versioning.physical_name(name, 2)

    await _commit(
        org,
        _upload(
            seed,
            org,
            space,
            user,
            object_key="v2",
            target_dataset_id=dataset,
            replace_mode="replace",
        ),
        user,
    )
    assert _relkind(seed, name) == "v" and _relkind(seed, v1) == "r"
    assert seed.one(f'SELECT count(*) FROM workspace."{v1}"') == 2
    assert seed.all(f'SELECT branch FROM workspace."{name}"') == [("DN",)]
    assert seed.one("SELECT current_version FROM catalog.dataset WHERE id = %s", dataset) == 2
    assert seed.all(
        "SELECT version, change_kind, physical_table, valid_to IS NOT NULL"
        " FROM catalog.dataset_version WHERE dataset_id = %s ORDER BY version",
        dataset,
    ) == [(1, "initial", v1, True), (2, "reload", v2, False)]

    await _commit(
        org,
        _upload(
            seed, org, space, user, object_key="v3", target_dataset_id=dataset, replace_mode="keep"
        ),
        user,
    )
    assert seed.all(f'SELECT branch FROM workspace."{name}" ORDER BY n') == [("DN",), ("HP",)]
    assert seed.one(f'SELECT count(*) FROM workspace."{v1}"') == 2
    assert seed.one("SELECT current_version FROM catalog.dataset WHERE id = %s", dataset) == 2


@pytest.mark.req("DF-19")
async def test_a_deleted_upload_disables_the_table_it_made(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Xoá")
    user = seed.row("org.app_user", org_id=org, external_id="kc-x", username="x", display_name="X")
    space = seed.row("org.data_space", org_id=org, code="DS-X", name="X", steward_id=user)

    async def _read(_key: str) -> bytes:
        return b"branch,n\nHN,1\n"

    monkeypatch.setattr(uploads, "_read_object", _read)
    dataset = uuid.uuid4()
    made = _upload(seed, org, space, user, object_key="v1", target_dataset_id=dataset)
    await _commit(org, made, user)
    later = _upload(
        seed, org, space, user, object_key="v2", target_dataset_id=dataset, replace_mode="replace"
    )
    await _commit(org, later, user)
    # The upload that only added a version leaves the table on.
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE ingest.file_upload SET deleted_at = now() WHERE id = %s", (str(later),))
    await uploads.deleted(
        Event(uuid.uuid4(), org, uploads.DELETED, "file_upload", later, {"uploader_id": str(user)})
    )
    assert seed.one("SELECT enabled FROM catalog.dataset WHERE id = %s", dataset) is True
    await uploads.deleted(
        Event(uuid.uuid4(), org, uploads.DELETED, "file_upload", made, {"uploader_id": str(user)})
    )
    assert seed.one("SELECT enabled FROM catalog.dataset WHERE id = %s", dataset) is False


async def test_a_commit_retried_after_the_delete_registers_nothing(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Outbox retries reorder: a committed event handled after file_upload.deleted must not make
    # (or turn back on) the deleted upload's table.
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Muộn")
    user = seed.row("org.app_user", org_id=org, external_id="kc-m", username="m", display_name="M")
    space = seed.row("org.data_space", org_id=org, code="DS-M", name="M", steward_id=user)

    async def _read(_key: str) -> bytes:
        return b"branch,n\nHN,1\n"

    monkeypatch.setattr(uploads, "_read_object", _read)
    dataset = uuid.uuid4()
    made = _upload(seed, org, space, user, object_key="v1", target_dataset_id=dataset)
    with seed.conn.cursor() as cur:
        cur.execute("UPDATE ingest.file_upload SET deleted_at = now() WHERE id = %s", (str(made),))
    await _commit(org, made, user)
    assert seed.one("SELECT count(*) FROM catalog.dataset WHERE id = %s", dataset) == 0


@pytest.mark.req("DA-06")
async def test_a_report_sheet_loads_as_the_table_its_review_showed(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The layout the review kept (validation.layout) is the load's: the title, the totals and
    the note are not rows, the region is filled down, the months are rows."""
    import io

    from openpyxl import Workbook

    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Upload layout")
    user = seed.row("org.app_user", org_id=org, external_id="kc-l", username="l", display_name="L")
    space = seed.row("org.data_space", org_id=org, code="DS-LY", name="LY", steward_id=user)
    book = Workbook()
    for row in [
        ["BÁO CÁO DOANH THU QUÝ 1/2024"],
        [],
        ["Vùng", "Sản phẩm", "Doanh thu", None, None, "Cả quý"],
        [None, None, "T1", "T2", "T3"],
        ["Miền Bắc", "Xe đạp", 10, 20, 30, 60],
        [None, "Phụ kiện", 1, 2, 3, 6],
        ["Miền Nam", "Xe đạp", 40, 50, 60, 150],
        [None, "Phụ kiện", 4, 5, 6, 15],
        ["TỔNG CỘNG", None, 55, 77, 99, 231],
    ]:
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    content = out.getvalue()
    upload = seed.row(
        "ingest.file_upload",
        org_id=org,
        data_space_id=space,
        uploader_id=user,
        file_name="doanh_thu_q1.xlsx",
        object_key="k",
        size_bytes=1,
        header_row=4,
        column_map=json.dumps(
            [
                {"header": "Vùng", "name": "vung", "type": "string"},
                {"header": "Sản phẩm", "name": "san_pham", "type": "string"},
                {"header": "Kỳ", "name": "ky", "type": "string"},
                {"header": "Doanh thu", "name": "doanh_thu", "type": "number"},
            ]
        ),
        validation=json.dumps(
            {"layout": {"apply": {"drop_totals": True, "fill_down": True, "unpivot": True}}}
        ),
        target_dataset_id=uuid.uuid4(),
        error_ratio=0,
        status="committed",
    )

    async def _read(_key: str) -> bytes:
        return content

    monkeypatch.setattr(uploads, "_read_object", _read)
    await uploads.handle(
        Event(
            uuid.uuid4(), org, uploads.COMMITTED, "file_upload", upload, {"uploader_id": str(user)}
        )
    )
    table = seed.one(
        "SELECT validation->>'table_name' FROM ingest.file_upload WHERE id = %s", upload
    )
    schema = seed.one(
        "SELECT table_schema FROM information_schema.tables WHERE table_name = %s", table
    )
    rows = seed.all(
        f'SELECT vung, san_pham, ky, doanh_thu FROM "{schema}"."{table}" ORDER BY vung, san_pham, ky'
    )
    assert len(rows) == 12
    assert [(r[0], r[1], r[2], int(r[3])) for r in rows[:3]] == [
        ("Miền Bắc", "Phụ kiện", "T1", 1),
        ("Miền Bắc", "Phụ kiện", "T2", 2),
        ("Miền Bắc", "Phụ kiện", "T3", 3),
    ]
    # Nothing counted twice: the rows add up to the sheet's grand total.
    assert sum(int(r[3]) for r in rows) == 231


@pytest.mark.req("DA-13")
async def test_a_json_files_child_list_loads_as_the_table_chosen(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Upload json")
    user = seed.row("org.app_user", org_id=org, external_id="kc-j", username="j", display_name="J")
    space = seed.row("org.data_space", org_id=org, code="DS-JS", name="JS", steward_id=user)
    content = (
        b'{"data": [{"so_don": "DH-1", "dong_hang": [{"sp": "Xe", "sl": 2}, {"sp": "Mu", "sl": 1}]},'
        b' {"so_don": "DH-2", "dong_hang": [{"sp": "Binh", "sl": 5}]}]}'
    )
    upload = seed.row(
        "ingest.file_upload",
        org_id=org,
        data_space_id=space,
        uploader_id=user,
        file_name="don_hang.json",
        object_key="k",
        size_bytes=1,
        header_row=1,
        column_map=json.dumps(
            [
                {"header": "dong_cha", "name": "dong_cha", "type": "number"},
                {"header": "sp", "name": "san_pham", "type": "string"},
                {"header": "sl", "name": "so_luong", "type": "number"},
            ]
        ),
        validation=json.dumps({"layout": {"markup": True, "apply": {"table": 1}}}),
        target_dataset_id=uuid.uuid4(),
        error_ratio=0,
        status="committed",
    )

    async def _read(_key: str) -> bytes:
        return content

    monkeypatch.setattr(uploads, "_read_object", _read)
    await uploads.handle(
        Event(
            uuid.uuid4(), org, uploads.COMMITTED, "file_upload", upload, {"uploader_id": str(user)}
        )
    )
    table = seed.one(
        "SELECT validation->>'table_name' FROM ingest.file_upload WHERE id = %s", upload
    )
    schema = seed.one(
        "SELECT table_schema FROM information_schema.tables WHERE table_name = %s", table
    )
    rows = seed.all(
        f'SELECT dong_cha, san_pham, so_luong FROM "{schema}"."{table}" ORDER BY san_pham'
    )
    assert [(int(r[0]), r[1], int(r[2])) for r in rows] == [
        (2, "Binh", 5),
        (1, "Mu", 1),
        (1, "Xe", 2),
    ]


def _analysed(seed: Seed) -> tuple[uuid.UUID, uuid.UUID]:
    org = seed.row("org.organization", code=f"org-{uuid.uuid4().hex[:8]}", name="Upload")
    user = seed.row("org.app_user", org_id=org, external_id="kc-u", username="u", display_name="U")
    space = seed.row("org.data_space", org_id=org, code="DS-UP", name="Up", steward_id=user)
    upload = seed.row(
        "ingest.file_upload",
        org_id=org,
        data_space_id=space,
        uploader_id=user,
        file_name="chi_nhanh.csv",
        object_key="k",
        size_bytes=1,
        column_map=json.dumps(
            [{"name": "branch", "type": "string"}, {"name": "n", "type": "number"}]
        ),
        status="analyzed",
    )
    return org, upload


@pytest.mark.parametrize(
    "meanwhile",
    [
        "UPDATE ingest.file_upload SET status = 'committed', error_ratio = 0,"
        " target_dataset_id = gen_random_uuid() WHERE id = %s",
        'UPDATE ingest.file_upload SET column_map = \'[{"name": "n", "type": "string"}]\''
        " WHERE id = %s",
    ],
    ids=["committed", "remapped"],
)
async def test_a_check_is_written_only_for_the_upload_it_read(
    seed: Seed, monkeypatch: pytest.MonkeyPatch, meanwhile: str
) -> None:
    org, upload = _analysed(seed)

    async def _read(_key: str) -> bytes:
        # The person commits, or maps again, while the worker reads the file.
        seed.one(meanwhile + " RETURNING id", upload)
        return b"branch,n\nHN,x\n"

    monkeypatch.setattr(uploads, "_read_object", _read)
    await uploads.handle(Event(uuid.uuid4(), org, uploads.MAPPED, "file_upload", upload, {}))
    # Nothing of the check landed: neither its result nor a status over the person's.
    assert seed.one(
        "SELECT row(status, validation ? 'inputs') FROM ingest.file_upload WHERE id = %s", upload
    ) in ("(committed,f)", "(analyzed,f)")


async def test_a_check_records_the_choices_it_was_made_for(
    seed: Seed, monkeypatch: pytest.MonkeyPatch
) -> None:
    org, upload = _analysed(seed)

    async def _read(_key: str) -> bytes:
        return b"branch,n\nHN,1\nHCM,x\n"

    monkeypatch.setattr(uploads, "_read_object", _read)
    await uploads.handle(Event(uuid.uuid4(), org, uploads.MAPPED, "file_upload", upload, {}))
    status, ratio, inputs = seed.one(
        "SELECT status, error_ratio, validation->>'inputs' FROM ingest.file_upload WHERE id = %s",
        upload,
    )  # type: ignore[misc]
    assert (status, float(ratio)) == ("mapped", 0.5)
    assert inputs and len(inputs) == 64

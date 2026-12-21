"""UC-04-08 worker boundary: validate uploaded rows and register committed tables."""

from __future__ import annotations

import asyncio
import datetime
import decimal
import io
import json
import os
import re
import uuid
from typing import Any
from urllib.parse import urlparse

import aioboto3
from sqlalchemy import select, text

from libs import tabular
from libs.dataagent_db import scoped_session, versioning
from libs.dataagent_db.models import catalog, ingest
from libs.dataagent_db.outbox_relay import Event, Handler
from libs.tabular import layout as tabular_layout
from libs.tabular import markup as tabular_markup
from libs.tabular import profile as ingest_profile
from libs.tabular.inputs import upload_inputs

ROLE = "svc_ingest"
CATALOG_ROLE = "svc_catalog"
BUCKET = "da-ingest"
UPLOADED = "file_upload.uploaded"
MAPPED = "file_upload.mapped"
COMMITTED = "file_upload.committed"
DELETED = "file_upload.deleted"
# How the catalog names a workspace column type (catalog.column_meta.normalized_type).
_NORMALIZED = {"text": "string", "numeric": "decimal", "boolean": "boolean", "date": "date"}
# A table is as wide as its header; one this wide is not a table someone means to query, and the
# per-column work below must not scale with whatever a single malformed row claims.
MAX_COLUMNS = 2_000


def store_config() -> tuple[str, str, str]:
    parsed = urlparse(os.environ.get("MINIO_URL", ""))
    if not parsed.hostname or not parsed.username or not parsed.password:
        raise RuntimeError("MINIO_URL is not configured")
    endpoint = f"{parsed.scheme}://{parsed.hostname}:{parsed.port or 9000}"
    return endpoint, parsed.username, parsed.password


async def _read_object(key: str) -> bytes:
    endpoint, access_key, secret_key = store_config()
    async with aioboto3.Session().client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
    ) as client:
        response = await client.get_object(Bucket=BUCKET, Key=key)
        # Typed: aioboto3 is untyped, so the body read is Any to mypy.
        data: bytes = await response["Body"].read()
        return data


def _rows(
    content: bytes,
    file_name: str,
    sheet: str | None,
    *,
    encoding: str | None = None,
    header_row: int | None = None,
    layout: Any = None,
) -> list[list[Any]]:
    """The sheet's rows from its header row on (1-based, as the review screen counts them). A
    sheet whose layout the review read (validation.layout, DA-06) is its table instead, header
    first, made by the operations the review kept: the rows the preview showed."""
    suffix = os.path.splitext(file_name)[1].lower()
    csv = suffix == ".csv"
    if suffix in (".json", ".xml"):
        # DA-13: the file's records as the review read them, the table it chose; no layout step.
        chosen_layout = layout.get("apply") if isinstance(layout, dict) else None
        index = chosen_layout.get("table") if isinstance(chosen_layout, dict) else None
        found = tabular_markup.tables(content, suffix)
        pick = index if isinstance(index, int) and 0 <= index < len(found) else 0
        return found[pick].grid
    if isinstance(layout, dict):
        grid = (
            tabular.csv_rows(tabular.decode_text(content, encoding)[0], from_header=False)
            if csv
            else _sheet_rows(content, file_name, sheet)
        )
        raw = layout.get("apply")
        chosen: dict[str, Any] = raw if isinstance(raw, dict) else {}
        table = chosen.get("table")
        names, body, _ = tabular_layout.apply(
            grid,
            **{k: bool(chosen.get(k, True)) for k in ("drop_totals", "fill_down", "unpivot")},
            table=table if isinstance(table, int) and not isinstance(table, bool) else None,
        )
        return [names, *body]
    if csv:
        return tabular.csv_rows(tabular.decode_text(content, encoding)[0], header_row)
    rows = _sheet_rows(content, file_name, sheet)
    return rows[max((header_row or 1) - 1, 0) :]


def _layout(validation: Any) -> Any:
    return validation.get("layout") if isinstance(validation, dict) else None


def _sheet_rows(content: bytes, file_name: str, sheet: str | None) -> list[list[Any]]:
    extension = os.path.splitext(file_name)[1].lower()
    if extension in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook

        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        sheet_name = sheet or workbook.sheetnames[0]
        rows = [list(row) for row in workbook[sheet_name].iter_rows(values_only=True)]
        workbook.close()
        return rows
    if extension == ".xls":
        import xlrd

        workbook = xlrd.open_workbook(file_contents=content, on_demand=True)
        sheet_name = sheet or workbook.sheet_names()[0]
        worksheet = workbook.sheet_by_name(sheet_name)
        rows = [
            tabular.xls_row(worksheet, index, workbook.datemode) for index in range(worksheet.nrows)
        ]
        workbook.release_resources()
        return rows
    raise ValueError("unsupported upload format")


class _Reader:
    """How each column's cells are read: its mapped kind, decimal mark and date order, settled
    once over the whole column (libs/tabular), so validation and the table agree. A column its
    values do not settle, that neither its mapping nor the upload names, reads by the Data
    Space's ingest profile (GEN-11)."""

    def __init__(
        self,
        width: int,
        data: list[list[Any]],
        column_map: list[dict[str, Any]],
        decimal_sep: str | None,
        profile: ingest_profile.Profile,
    ) -> None:
        """`width` is the header's (or the mapping's): cells past it are not read, a row that
        long is an invalid row, so a malformed one cannot widen the work."""
        if width > MAX_COLUMNS:
            raise ValueError(f"the upload has more than {MAX_COLUMNS} columns")
        self.kinds: list[str] = []
        self.marks: list[str] = []
        self.orders: list[tabular.DateOrder] = []
        columns: list[list[Any]] = [[] for _ in range(width)]
        for row in data:  # one pass: linear in the cells read
            for index, value in enumerate(row[:width]):
                columns[index].append(value)
        for index, values in enumerate(columns):
            mapped = column_map[index] if index < len(column_map) else {}
            self.kinds.append(str(mapped.get("type", "string")))
            self.marks.append(
                mapped.get("decimal_sep")
                or decimal_sep
                or tabular.decimal_mark(values)
                or profile.decimal_mark
            )
            self.orders.append(
                mapped.get("date_order") or tabular.date_order(values) or profile.date_order
            )

    def kind(self, index: int) -> str:
        return self.kinds[index] if index < len(self.kinds) else "string"

    def value(self, raw: Any, index: int) -> Any:
        """The cell as its column's type. Raises ValueError when it is not one."""
        if raw in (None, ""):
            return None
        kind = self.kind(index)
        if kind == "number":
            return tabular.to_number(raw, self.marks[index])
        if kind == "percent":
            return tabular.to_percent(raw, self.marks[index])
        if kind == "boolean":
            return tabular.to_boolean(raw)
        if kind == "date":
            return tabular.to_date(raw, self.orders[index])
        return raw

    def matches(self, raw: Any, index: int) -> bool:
        try:
            self.value(raw, index)
        except ValueError:
            return False
        return True


def _validate(
    rows: list[list[Any]],
    column_map: list[dict[str, Any]],
    decimal_sep: str | None = None,
    profile: ingest_profile.Profile | None = None,
) -> tuple[dict[str, Any], float]:
    if not rows:
        raise ValueError("the upload has no readable rows")
    expected = max(len(rows[0]), len(column_map))
    # The first uploaded event can arrive before the user saves a mapping: an unmapped column is
    # read as a string, so validation still produces a result for the review screen.
    reader = _Reader(
        expected, rows[1:], column_map, decimal_sep, profile or ingest_profile.resolve(None)
    )
    invalid = 0
    for row in rows[1:]:
        if len(row) != expected or any(
            not reader.matches(row[index] if index < len(row) else None, index)
            for index in range(expected)
        ):
            invalid += 1
    total = max(0, len(rows) - 1)
    ratio = invalid / total if total else 0.0
    return {
        "row_count": total,
        "sample_rows": min(total, 1000),
        "error_rows": invalid,
        "error_ratio": ratio,
        "checked": True,
    }, ratio


def _table_name(file_name: str, upload_id: uuid.UUID) -> str:
    stem = re.sub(r"[^a-z0-9]+", "_", os.path.splitext(file_name)[0].lower()).strip("_")
    return f"upload_{stem[:40] or 'file'}_{upload_id.hex[-8:]}"


def _column_names(header: list[Any], column_map: list[dict[str, Any]]) -> list[str]:
    """The table's column names: the mapped name, else the header, made physical (GEN-13)."""
    return tabular.physical_names(
        [
            (column_map[index].get("name") if index < len(column_map) else None) or value
            for index, value in enumerate(header)
        ]
    )


def _label(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _postgres_type(column_map: list[dict[str, Any]], index: int) -> str:
    kind = str(column_map[index].get("type", "string")) if index < len(column_map) else "string"
    return {"number": "numeric", "percent": "numeric", "boolean": "boolean", "date": "date"}.get(
        kind, "text"
    )


async def _materialize(
    session: Any,
    table_name: str,
    rows: list[list[Any]],
    column_map: list[dict[str, Any]],
    decimal_sep: str | None = None,
    profile: ingest_profile.Profile | None = None,
    append: bool = False,
) -> list[dict[str, str | None]]:
    """Writes the workspace table, a new one unless `append`; returns its columns as created
    (name, PostgreSQL type, label)."""
    if not rows:
        raise ValueError("the upload has no readable rows")
    names = _column_names(rows[0], column_map)
    # The header as written is the column's label; the materialiser reads name and type only.
    columns = [
        {"name": name, "type": _postgres_type(column_map, index), "label": _label(rows[0][index])}
        for index, name in enumerate(names)
    ]
    reader = _Reader(
        len(names), rows[1:], column_map, decimal_sep, profile or ingest_profile.resolve(None)
    )
    rows_json = [
        [
            reader.value(row[index] if index < len(row) else None, index)
            for index in range(len(names))
        ]
        for row in rows[1:]
    ]
    for start in range(0, len(rows_json), 1_000):
        await session.execute(
            text(
                "SELECT public.da_materialize_upload(:table_name, CAST(:columns AS jsonb), CAST(:rows AS jsonb), :replace)"
            ),
            {
                "table_name": table_name,
                "columns": json.dumps(columns),
                "rows": json.dumps(rows_json[start : start + 1_000], default=_json_value),
                "replace": start == 0 and not append,
            },
        )
    return columns


def _json_value(value: Any) -> str:
    # The materialiser inserts every cell as a quoted literal the column type parses: a Decimal
    # stays exact as text, and an ISO date reads the same under any DateStyle.
    if isinstance(value, datetime.datetime | datetime.date):
        return value.isoformat()
    return str(value)


async def _validate_upload(event: Event) -> None:
    """Read, check outside any transaction, then write under the row's lock only if the upload
    is not committed and its choices are still the ones checked: a newer mapping's own event
    writes its result, and a commit is never undone (invariant 5)."""
    actor = event.payload.get("uploader_id")
    async with scoped_session(ROLE, event.org_id, actor) as session:
        row = await session.scalar(
            select(ingest.FileUpload).where(ingest.FileUpload.id == event.aggregate_id)
        )
        if row is None or row.deleted_at is not None or row.status == "committed":
            return
        checked = upload_inputs(row)
        profile = await ingest_profile.load(session, row.data_space_id)
        layout = _layout(row.validation)
        read = (row.object_key, row.file_name, row.sheet, row.encoding, row.header_row)
        column_map, decimal_sep = row.column_map or [], row.decimal_sep
    object_key, file_name, sheet, encoding, header_row = read
    content = await _read_object(object_key)
    validation, ratio = await asyncio.to_thread(
        lambda: _validate(
            _rows(
                content, file_name, sheet, encoding=encoding, header_row=header_row, layout=layout
            ),
            column_map,
            decimal_sep,
            profile,
        )
    )
    async with scoped_session(ROLE, event.org_id, actor) as session:
        row = await session.scalar(
            select(ingest.FileUpload)
            .where(ingest.FileUpload.id == event.aggregate_id)
            .with_for_update()
        )
        if row is None or row.deleted_at is not None or row.status == "committed":
            return
        if upload_inputs(row) != checked:
            return
        # The layout the review chose stays: the load reads the file with it.
        row.validation = {
            **validation,
            **({"layout": layout} if layout else {}),
            "inputs": checked,
        }
        row.error_ratio = decimal.Decimal(str(ratio))
        row.status = "mapped" if event.event_type == MAPPED else "analyzed"


async def _register_dataset(event: Event) -> None:
    async with scoped_session(ROLE, event.org_id, event.payload.get("uploader_id")) as session:
        # Locked, as DELETE /v1/uploads/{id} locks it: a delete either lands first and is seen
        # here, or waits. A committed event retried after the upload was deleted registers
        # nothing (security review of 1579e9c0: it would have enabled the table again).
        row = await session.scalar(
            select(ingest.FileUpload)
            .where(ingest.FileUpload.id == event.aggregate_id)
            .with_for_update()
        )
        if row is None or row.target_dataset_id is None or row.deleted_at is not None:
            return
        dataset_id = row.target_dataset_id
        target = await session.get(catalog.Dataset, dataset_id)
        if target is not None and target.schema_name != "workspace":
            return  # the API only lets an upload join a manual table of the workspace
        # An upload into a table that exists writes that table's next version (DF-03): `replace`
        # (the default) a version of its own rows, the one before kept as it was; `keep` appends
        # to the current version. It used to write a table of its own that nothing pointed at.
        table_name = target.table_name if target is not None else _table_name(row.file_name, row.id)
        append = target is not None and row.replace_mode == "keep"
        start: versioning.Current | None = None
        version: int | None = None
        write_to = table_name
        if versioning.ENABLED:
            start = await versioning.current(session, dataset_id)
            if append:
                write_to = start.physical or table_name
            else:
                version = await versioning.next_version(session, table_name, start)
                write_to = versioning.physical_name(table_name, version)
        data_space_id = row.data_space_id
        expires_at = row.expires_at
        row_count = (row.validation or {}).get("row_count", 0)
        quality_state = "ok" if (row.error_ratio or 0) == 0 else "warning"
        content = await _read_object(row.object_key)
        upload_rows = _rows(
            content,
            row.file_name,
            row.sheet,
            encoding=row.encoding,
            header_row=row.header_row,
            layout=_layout(row.validation),
        )
        columns = await _materialize(
            session,
            write_to,
            upload_rows,
            row.column_map or [],
            row.decimal_sep,
            await ingest_profile.load(session, data_space_id),
            append=append,
        )
        legacy: str | None = None
        if start is not None and write_to != table_name:
            legacy = await versioning.publish(session, table_name, write_to, start)
        row.validation = {**(row.validation or {}), "materialized": True, "table_name": table_name}
    async with scoped_session(
        CATALOG_ROLE, event.org_id, event.payload.get("uploader_id")
    ) as session:
        dataset = await session.get(catalog.Dataset, dataset_id)
        if dataset is None:
            session.add(
                catalog.Dataset(
                    id=dataset_id,
                    org_id=event.org_id,
                    source_id=None,
                    data_space_id=data_space_id,
                    origin="upload",
                    schema_name="workspace",
                    table_name=table_name,
                    object_kind="table",
                    display_name=row.file_name,
                    row_estimate=row_count,
                    enabled=True,
                    scope="data_space",
                    expires_at=expires_at,
                    quality_state=quality_state,
                    current_version=version or 1,
                    created_by=row.uploader_id,
                    updated_by=row.uploader_id,
                )
            )
            await session.flush()
        elif not append:
            dataset.row_estimate, dataset.quality_state = row_count, quality_state
            dataset.updated_by, dataset.updated_at = (
                row.uploader_id,
                datetime.datetime.now(datetime.UTC),
            )
        if version is not None and start is not None:
            await versioning.record(
                session,
                org_id=event.org_id,
                dataset_id=dataset_id,
                version=version,
                physical=write_to,
                columns=columns,
                start=start,
                legacy=legacy,
                actor=row.uploader_id,
                kind="upload",
                run_id=row.id,
            )
        # The columns as materialized, so the semantic layer knows a text month from a date; a
        # later version adds the columns it brought.
        known = set(
            (
                await session.scalars(
                    select(catalog.ColumnMeta.name).where(
                        catalog.ColumnMeta.dataset_id == dataset_id
                    )
                )
            ).all()
        )
        await session.flush()
        session.add_all(
            catalog.ColumnMeta(
                id=uuid.uuid4(),
                org_id=event.org_id,
                dataset_id=dataset_id,
                dataset_version=version or 1,
                name=column["name"],
                ordinal=len(known) + ordinal,
                data_type=str(column["type"]),
                normalized_type=_NORMALIZED[str(column["type"])],
                display_name=column["label"] if column["label"] != column["name"] else None,
                created_by=row.uploader_id,
                updated_by=row.uploader_id,
            )
            for ordinal, column in enumerate(c for c in columns if c["name"] not in known)
        )


async def handle(event: Event) -> None:
    if event.event_type == COMMITTED:
        await _register_dataset(event)
    else:
        await _validate_upload(event)


async def deleted(event: Event) -> None:
    """DF-19: a deleted upload's dataset is disabled when the upload made it (its first table);
    an upload that added a version to an existing table leaves that table as it is. The raw file
    stays in da-ingest until the bucket's retention ends."""
    async with scoped_session(ROLE, event.org_id, event.payload.get("uploader_id")) as session:
        row = await session.scalar(
            select(ingest.FileUpload).where(ingest.FileUpload.id == event.aggregate_id)
        )
        if row is None or row.target_dataset_id is None:
            return
        made = _table_name(row.file_name, row.id)
        dataset_id = row.target_dataset_id
    async with scoped_session(CATALOG_ROLE, event.org_id) as session:
        dataset = await session.get(catalog.Dataset, dataset_id)
        if dataset is not None and dataset.origin == "upload" and dataset.table_name == made:
            dataset.enabled = False
            dataset.updated_at = datetime.datetime.now(datetime.UTC)


HANDLERS: dict[str, Handler] = {
    UPLOADED: handle,
    MAPPED: handle,
    COMMITTED: handle,
    DELETED: deleted,
}

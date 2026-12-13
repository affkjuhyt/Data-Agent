# Cơ sở dữ liệu V3: từ thiết kế tới DDL, ORM và kiểm thử

Thiết kế CSDL ở tài liệu phân tích thiết kế (tab 3 “Thiết kế cơ sở dữ liệu” và tab 3b “Chi tiết bảng
(D4)”) là chuẩn. Repo dựng lại đúng thiết kế đó bằng một chuỗi sinh tự động: tab 3/3b → `definitions.json`
→ DDL (`dataagent.sql`, `dataagent_audit.sql`) và model SQLAlchemy. Không sửa tay tệp sinh ra.

| Bước | Tệp | Việc |
| --- | --- | --- |
| Nguồn | `backend/schema/csdl/source/tab3.md`, `tab3b.md` | Bản xuất markdown của tab 3 và 3b |
| Đọc thiết kế | `backend/schema/csdl/parse_d4.py` → `definitions.json`, `parse_report.md` | Cột, CHECK, UNIQUE, FK, chỉ mục, phân vùng; phần D4 viết bằng lời thành `notes` của từng bảng |
| Phần viết bằng lời | `backend/schema/csdl/routines/<schema>.sql` (và `<schema>.pre.sql` cho hàm mà CHECK gọi) | Trigger, RLS ngoài `org_isolation`, quyền cột, CHECK và chỉ mục viết bằng lời; mỗi ghi chú có dấu `-- covers: <schema.bảng>#<n>` |
| Độ phủ | `backend/schema/csdl/coverage.md` | Ghi chú chưa có routine nào phủ; phải là “None.” |
| DDL | `backend/schema/csdl/gen_ddl.py` → `backend/alembic/sql/dataagent.sql`, `dataagent_audit.sql` | Vai trò, schema, bảng, outbox, chỉ mục, FK, RLS, quyền, routines, phân vùng tháng |
| ORM | `backend/schema/csdl/gen_orm.py` → `backend/libs/dataagent_db/models/<schema>.py` | Một module mỗi schema, một lớp mỗi bảng (PascalCase) và `Outbox` |
| Migration | `backend/alembic/versions/` | Revision áp tệp SQL sinh ra |
| Dữ liệu khởi tạo | `backend/alembic/seed/` | Dòng dùng chung cho mọi tổ chức mà thiết kế bảo nạp bằng migration, ví dụ `tool_def.json` (52 công cụ của tab 5 G2, nạp ở v3_0011; hai công cụ `pack.*` bỏ ở v3_0017, năm công cụ `exec.*` bỏ ở v3_0083) |
| Kiểm thử | `tests/integration/migrate/` | Số lượng đối tượng, cách ly tổ chức, ORM khớp DDL, các phép thử D5.4 theo từng schema, `scoped_session` |

Sinh lại sau khi thiết kế đổi (từ `backend/schema`):

```bash
python3 -m csdl.parse_d4 && python3 -m csdl.gen_ddl && python3 -m csdl.gen_orm
```

Bản xuất tab 3/3b được cập nhật bằng công cụ xuất markdown của Claude Docs. Thiết kế thêm câu bằng lời thì
`coverage.md` liệt kê nó cho tới khi có routine phủ.

## Kết nối từ ứng dụng

`libs.dataagent_db.scoped_session(role, org_id, user_id=None, **settings)` mở một giao dịch bằng vai trò
`svc_<schema>` và đặt các biến phiên mà RLS đọc bằng `set_config(…, true)` có tham số. URL của mỗi vai trò
lấy từ biến môi trường `DATAAGENT_DB_URL__SVC_<SCHEMA>`; cache prepared statement tắt vì đi qua PgBouncer
chế độ transaction (ADR-31).

| Biến phiên | Kiểu | Ai đọc |
| --- | --- | --- |
| `app.org_id` | uuid | `org_isolation` trên mọi bảng có `org_id` |
| `app.user_id` | uuid | Người gọi; không chính sách nào đọc từ khi bỏ schema `exec` (13/12/2026) |
| `app.knowledge_reader` | `'on'` | `svc_context` đọc trang tri thức như người đọc (BR-163) |
| `app.data_space_ids` | literal `uuid[]`, ví dụ `'{…,…}'` | Chính sách người đọc trang tri thức |
| `app.clearance` | số 0–3 (public, internal, confidential, restricted) | Chính sách người đọc trang tri thức |
| `app.caller_id` | uuid | `svc_qa`, `svc_agent` đọc quyết định định tuyến mô hình của chính lượt gọi |

Biến thiếu thì chính sách từ chối, không báo lỗi.

Relay outbox tạm (`svc_outbox_relay`, `unscoped_session`): Debezium đọc outbox từ WAL, không qua RLS
(ADR-06). Khi chưa có Kafka Connect, một relay thăm dò publish thay: nó thấy outbox của mọi tổ chức, chỉ được
đặt `published_at` của dòng chưa publish, không có quyền trên bảng nào khác. Revision `v3_0004` thêm vai trò
này cho cụm đã chạy baseline; bỏ khi Debezium chạy. `scoped_session` từ chối tên biến ngoài danh sách này.

## Những chỗ thiết kế viết bằng lời đã được diễn giải

Mỗi routine ghi diễn giải của mình trong chú thích cạnh dấu `covers`. Một số điểm cần biết khi viết dịch vụ:

- Ghi `audit.audit_log` từ trigger: audit nằm ở CSDL riêng (D1.1), nên trigger phát sự kiện outbox
  `audit.requested`; Audit service ghi.
- `audit.export_job` (thêm 12/10/2026, revision `v3_0006`) nằm trong CSDL audit cùng các dòng nó xuất; quá
  100.000 dòng thì `approved_by` khác `requested_by` mới chạy được (CHECK, BR-138). Từ revision `v3_0034`
  (11/11/2026) `svc_audit_worker` của worker-agent viết tệp (`worker_agent/audit_exports.py`): đọc
  `audit_log` (không ghi), ghi `object_key`, `signature`, `expires_at`, và trigger
  `audit.export_job_worker_step` chỉ cho các bước waiting_approval → queued/failed, queued → running/failed,
  running → ready/failed. `signature` là HMAC-SHA256 trên SHA-256 của tệp, khoá theo tổ chức dẫn từ
  `AUDIT_EXPORT_SIGNING_KEY` (chưa có cặp khoá ký tệp trong hệ thống); thiếu khoá thì bản xuất `failed`.
- `governance.dsr_request.subject_hash` là HMAC-SHA256 theo tổ chức (khoá dẫn từ `DSR_SUBJECT_KEY`, deploy đọc từ
  OpenBao), không phải SHA-256 trần: số CCCD 12 chữ số dò ngược được. Thiếu khoá thì `POST /v1/dsr` trả 503.
- Không cấp được `audit_read` trên `governance.model_route_decision` từ `dataagent.sql`: vai trò này thuộc CSDL
  audit; đọc qua Audit service.
- Quyết định 12/10/2026 (revision `v3_0009`): mọi schema có outbox, kể cả `audit.outbox` trong CSDL audit (relay
  `svc_outbox_relay` đọc cả hai CSDL); `conflict.source_authority` giữ một bản active và một bản nháp mỗi loại dữ
  liệu, duyệt bản nháp thì trigger chuyển bản cũ thành `superseded` (UC-07-05); `catalog.source.writeback_tables`
  là danh sách bảng đích được ghi ngược; `pipeline.writeback_request` có trạng thái `undo_requested`;
  `pipeline.data_product.owner_id` là người duyệt phát hành (CHECK `approved_by = owner_id`);
  `ingest.quality_result` lưu `acknowledged_at`, `acknowledged_note` (BR-116).
- Quyết định 01/11/2026 (revision `v3_0017`): bỏ gói ngành. Schema `pack`, vai trò `svc_pack`, `pack_read`, các cột
  chỉ trỏ vào nó (`org.organization.industry_code`, `org.data_space.pack_install_id`,
  `context.semantic_entity.canonical_entity_id`, `context.metric.pack_metric_id`, `context.metric_version.override_id`,
  `context.data_product.pack_version_id`, `eval.error_book_entry.pack_contribution`, `pack_proposal_ref`), giá trị
  `pack` của các CHECK nguồn gốc, loại đề xuất `pack_activate`, `pack_upgrade`, `metric_override` và hai công cụ
  `pack.*` đã xoá khỏi nguồn tab 3/3b và khỏi cụm đã triển khai. Tab 3/3b của tài liệu thiết kế vẫn mô tả chúng.
- Revision `v3_0033`, `v3_0035` (11/11/2026, job CDC): `svc_pipeline` đọc `context` (quan hệ đã duyệt để dựng data
  mart); `ingest.ingestion_job` có `retry_policy`, `on_schema_change`, `on_invalid_record`, `skip_today`,
  `merge_key_columns`; bảng mới `ingest.job_sample` giữ mẫu chạy thử của job chưa tạo; hàm
  `public.da_materialize_upsert` (routines/workspace.sql) upsert theo khoá của job. Hai revision này ban đầu chỉ
  sửa migration và ORM; nguồn tab 3/3b và `routines/` đã được bổ sung sau (17/11), để `dataagent.sql` dựng mới
  giống cụm.
- Quyết định 13/12/2026 (revision `v3_0083`): bỏ kho riêng cho lãnh đạo (P16). Schema `exec` (10 bảng, outbox, `routines/exec.sql`), vai
  trò `svc_exec`, `svc_exec_worker`, `exec_read`, biến phiên `app.exec_workflow`, `app.exec_admin`, trang tri thức
  kind `hypothesis` với subject_kind `exec_publication`, origin `exec_publish`, source_kind `exec_publication`, thẻ
  `{{hyp:…}}`, năm công cụ `exec.*` của `agent.tool_def` và năng lực `exec_vault` đã xoá khỏi nguồn tab 3/3b và
  khỏi cụm đã triển khai (`v3_0083`, idempotent; `v3_0007` không còn làm gì vì baseline không có schema `exec`).
  Tab 3/3b của tài liệu thiết kế vẫn mô tả chúng.

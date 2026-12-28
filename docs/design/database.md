# Cơ sở dữ liệu V3: bộ sinh, vai trò, RLS và migration

Repo dựng CSDL từ một nguồn: bản thiết kế bảng ở `backend/schema/csdl/source/` sinh ra DDL và model SQLAlchemy.
Không sửa tay tệp sinh ra. Route và lỗi CSDL thành problem+json ở [api](api.md); dataset có phiên bản và snapshot
ở [data](data.md); outbox và ranh giới khối ở [ARCHITECTURE](../ARCHITECTURE.md); backup và khôi phục ở
[RUNBOOK](../RUNBOOK.md).

## 1. Chuỗi sinh

| Bước | Tệp | Việc |
| --- | --- | --- |
| Nguồn | `backend/schema/csdl/source/tab3.md`, `tab3b.md` | Thiết kế CSDL (tab 3 và 3b) dạng markdown; sửa bảng là sửa ở đây |
| Đọc | `parse_d4.py` → `definitions.json`, `parse_report.md` | Cột, CHECK, UNIQUE, FK, EXCLUDE, chỉ mục, phân vùng, quyền đọc chéo; câu viết bằng lời thành `notes` của từng bảng |
| Phần viết bằng lời | `routines/<schema>.sql`, `routines/<schema>.pre.sql` | Trigger, RLS ngoài `org_isolation`, quyền cột, CHECK viết bằng lời; `.pre.sql` cho hàm mà CHECK gọi (chạy trước bảng) |
| Độ phủ | `coverage.md` | Ghi chú chưa có routine nào phủ; phải là "None." |
| DDL | `gen_ddl.py` → `backend/alembic/sql/dataagent.sql`, `dataagent_audit.sql` | Vai trò, schema, bảng, outbox, chỉ mục, FK, RLS, quyền, routines, phân vùng tháng |
| ORM | `gen_orm.py` → `backend/libs/dataagent_db/models/<schema>.py` | Một module mỗi schema, một lớp mỗi bảng (PascalCase) và `Outbox`; chỉ map cột, khoá, FK cùng schema |
| Migration | `backend/alembic/versions/` | Revision áp thay đổi lên cụm đã chạy (§8) |
| Dữ liệu khởi tạo | `backend/alembic/seed/` | Dòng dùng chung mọi tổ chức mà thiết kế bảo nạp bằng migration (`tool_def.json` của `agent.tool_def`) |

Sinh lại sau khi sửa nguồn hoặc routine (từ `backend/schema`):

```bash
python3 -m csdl.parse_d4 && python3 -m csdl.gen_ddl && python3 -m csdl.gen_orm
```

`definitions.json`, `parse_report.md`, `coverage.md`, hai DDL và các module ORM là tệp sinh: `make schema-check` (và
bước "schema" của job `python-lint` trong CI) sinh lại từ nguồn rồi trượt nếu có tệp nào khác bản commit. Vì vậy một
sửa tay vào tệp sinh không qua được cổng; sửa nguồn rồi sinh lại. `gen_orm` format bằng ruff 0.6.9 có trên `PATH`
(image dev-tools có sẵn). Trong ô bảng của nguồn, `\|` là một dấu `|` thật, không phải biên ô. Generator đặt cột riêng
trước các cột chung (`created_at`…`updated_by`). Trên cụm cũ, một cột thêm bằng `ALTER TABLE … ADD COLUMN` nằm sau
chúng, nên thứ tự cột có thể khác bản cài mới; tên, kiểu và ràng buộc thì không khác.

Mỗi ghi chú của D4 được một routine phủ, đánh dấu `-- covers: <schema.bảng>#<n>` cạnh chú thích diễn giải câu đó.
Thêm câu bằng lời vào nguồn thì `coverage.md` liệt kê nó cho tới khi có routine phủ. Luật nằm trong CSDL, không
trong ORM: Alembic không bao giờ autogenerate từ các lớp model. Schema `pack` và `exec` của thiết kế hệ thống đã bỏ
([D13](../DECISIONS.md), [D14](../DECISIONS.md), [D95](../DECISIONS.md)).

## 2. Hai CSDL, schema và vai trò

- `dataagent`: một schema mỗi module (`definitions.json` → `schemas`), mỗi schema một `outbox`. Dữ liệu nạp của
  một Data Space nằm ở schema riêng `ws_<id>` do `public.da_checked_schema` tạo lúc ghi lần đầu; upload, pipeline,
  bảng dẫn xuất ở schema `workspace` ([data](data.md) §3.5).
- `dataagent_audit`: schema `audit` (`audit_log`, `security_event`, `export_job`) và `audit.outbox`, CSDL riêng
  có URL riêng; vai trò của ứng dụng chỉ chèn được vào nhật ký (§6).

Mọi đối tượng thuộc `da_owner`, nên không vai trò dịch vụ nào sở hữu bảng và RLS luôn áp. Vai trò (tạo ở đầu tệp
DDL, `NOLOGIN NOBYPASSRLS`; Job `db-init` cấp `LOGIN` và mật khẩu từ vault cho mỗi `svc_*`):

| Vai trò | Việc |
| --- | --- |
| `svc_<schema>` | Module sở hữu schema đó đọc và ghi nó, trừ outbox của nó: ở đó chỉ SELECT, INSERT; đọc schema khác qua `<schema>_read` theo `cross_reads` của `definitions.json` |
| `<schema>_read` | Quyền đọc một schema, cấp cho vai trò khác |
| `svc_outbox_relay` | Ở cả hai CSDL (khoá kết nối thứ hai `svc_outbox_relay_audit` cho CSDL audit): đọc mọi outbox, chỉ được đánh dấu đã phát hoặc ghi lần thử lỗi, và chỉ chèn `outbox.dead_letter` vào `integration.outbox` |
| `svc_audit` | Chỉ chèn `audit.audit_log`; trigger chuỗi băm đánh số |
| `svc_audit_worker` | Đọc `audit_log`, chuyển bước `export_job` (§4.2), chèn sự kiện `audit.requested` vào `audit_log` (§6) |
| `svc_partition_maint` | Ở cả hai CSDL: chỉ gọi được `public.da_ensure_month_partitions`; đăng nhập của CronJob `partition-maintenance` (§6.1), mật khẩu suy từ vault như của `store-backup` |
| `audit_read` | Đọc nhật ký, chỉ có trong CSDL audit |

URL kết nối mỗi vai trò là `DATAAGENT_DB_URL__SVC_<SCHEMA>`; api cần một URL cho mỗi `svc_<schema>` nó dùng và
`__SVC_AUDIT`, worker-agent thêm `__SVC_OUTBOX_RELAY` và `__SVC_OUTBOX_RELAY_AUDIT` (`deploy/k8s/create-secrets.sh`).

## 3. Kết nối: scoped_session, biến phiên, RLS

### 3.1 scoped_session

`libs.dataagent_db.scoped_session(role, org_id, user_id=None, **settings)` mở một giao dịch bằng vai trò `role` và
đặt biến phiên mà RLS đọc bằng `set_config(…, true)` có tham số, nên một kết nối trong pool không mang tổ chức của
request trước. Cùng câu `set_config` đặt hai trần cho mọi giao dịch: `statement_timeout` và
`idle_in_transaction_session_timeout`, mặc định 900 giây (`DATAAGENT_DB_STATEMENT_TIMEOUT_S`,
`DATAAGENT_DB_IDLE_IN_TX_TIMEOUT_S`). Đây không phải ngân sách: chỗ cần ít hơn hay nhiều hơn tự `SET LOCAL`
(executor theo `query_timeout_s` của nguồn, COPY của snapshot 3600 giây). Commit khi khối kết thúc, rollback khi lỗi. Một engine mỗi vai trò; cache prepared statement của
asyncpg tắt vì đi qua PgBouncer chế độ transaction; cấm `SET` mức phiên. Api mở giao dịch qua
`kernel/db.transaction(role, principal)`, gắn tổ chức và người gọi của token.

`unscoped_session(role)` chỉ cho vai trò hành động qua mọi tổ chức theo thiết kế (`UNSCOPED_ROLES`): relay outbox
và `svc_eval` khi lịch đêm gọi `eval.nightly_eval_sets()` (`SECURITY DEFINER`).

### 3.2 Biến phiên

| Biến | Kiểu | Ai đọc |
| --- | --- | --- |
| `app.org_id` | uuid | `org_isolation` trên mọi bảng có `org_id` (`org.organization` theo `id`) |
| `app.user_id` | uuid | Người gọi; không chính sách nào đọc |
| `app.knowledge_reader` | `'on'` | `svc_context` đọc trang tri thức như người đọc |
| `app.data_space_ids` | literal `uuid[]`, ví dụ `'{…,…}'` | Chính sách người đọc trang tri thức |
| `app.clearance` | số 0–3 (public, internal, confidential, restricted) | Chính sách người đọc trang tri thức |
| `app.caller_id` | uuid | `svc_qa`, `svc_agent` đọc quyết định định tuyến mô hình của chính lượt gọi |

`scoped_session` từ chối tên biến ngoài danh sách (`EXTRA_SETTINGS`). Biến thiếu thì chính sách từ chối, không
báo lỗi. Ba biến của người đọc tri thức do `reader_settings_for(space_ids)` dựng; danh sách rỗng thì không thấy gì.

### 3.3 RLS

`gen_ddl.rls_sql` sinh cho mọi bảng có `org_id`:

```sql
ALTER TABLE <schema>.<table> ENABLE ROW LEVEL SECURITY;
CREATE POLICY org_isolation ON <schema>.<table>
  USING (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid)
  WITH CHECK (org_id = NULLIF(current_setting('app.org_id', true), '')::uuid);
```

Chính sách hẹp hơn (`AS RESTRICTIVE`, theo người đọc, theo chủ sở hữu) viết ở `routines/`. Bảng mới có `org_id`
thì có `org_isolation` mà không cần làm gì; `tests/integration/migrate/test_cross_org_sweep.py` sinh từ catalogue
nên phủ cả bảng mới (§9).

## 4. Luật viết bằng lời

Mỗi routine ghi diễn giải của mình cạnh dấu `covers`. Các luật cần biết khi viết dịch vụ:

### 4.1 Hai người khác nhau và tự duyệt

`org.organization.allow_self_approval` (mặc định `false`) là công tắc tự duyệt của tổ chức; chỉ admin đổi, và đổi
nó ghi một dòng kiểm toán (`organization.updated`, trước/sau). Luật "hai người khác nhau" của các bảng duyệt là
trigger `org.two_people(cột, cột, …)` (`routines/org.sql`): mỗi cặp cột phải là hai người khác nhau khi tổ chức
chưa bật tự duyệt; vế `NULL` không bị từ chối; khi UPDATE chỉ xét cặp đã đổi. Hàm `SECURITY DEFINER`, chỉ gắn được
vào các bảng có trong danh sách của nó: `catalog.dataset_version`, `context.knowledge_page_version`,
`context.data_product`, `pipeline.writeback_request`, `acquire.crawl_source`, `forecast.model_version`,
`forecast.formula_component`, `governance.model_provider`. Vi phạm raise `check_violation`, api trả 422
`business_rule_violated` kèm câu của trigger.

Ở api, `kernel/approval.two_people(principal, *người_không_được_là, message=…)` trả `True` khi người gọi tự duyệt
và tổ chức cho phép, `False` khi không phải họ, và raise khi không được. Khi `True`, route ghi dòng kiểm toán
`action = self_approval` bằng `audit.public.record_self_approval` trong giao dịch của bước duyệt, nên ghi kiểm toán
lỗi thì bước duyệt cũng rollback.

### 4.2 Bản xuất kiểm toán

`audit.export_job` nằm trong CSDL audit cùng các dòng nó xuất. Quá 100.000 dòng thì cần `approved_by` mới chạy
được (`running`/`ready`); `approved_by` khác `requested_by` trừ khi `self_approved`. CSDL audit không đọc được
`org.organization`, nên api là người gác công tắc và đặt `self_approved`. `svc_audit_worker` của worker-agent
(`worker_agent/audit_exports.py`) đọc `audit_log`, viết tệp và chỉ chuyển bước qua trigger
`audit.export_job_worker_step`: `waiting_approval` → `queued`/`failed`, `queued` → `running`/`failed`, `running` →
`ready`/`failed`; không đổi người duyệt, chỉ bản `ready` mới ghi `object_key`, `signature`, `expires_at`.
`signature` là HMAC-SHA256 trên SHA-256 của tệp, khoá theo tổ chức dẫn từ `AUDIT_EXPORT_SIGNING_KEY`; thiếu khoá
thì bản xuất `failed`.
`format` là `csv`, `jsonl` hoặc `xlsx` (một sheet `audit_log`, ô qua `exports.safe`; quá 1.048.575 dòng thì
`failed`, xuất CSV). Tệp tải qua `GET /v1/audit/exports/{id}/file`: chỉ người yêu cầu, job `ready`; api stream tệp
(`kernel/export_files.py`, chung với bản xuất câu trả lời; khoá phải nằm dưới `{org_id}/`) và ghi
`export.downloaded` mỗi lần tải; job quá `expires_at` đọc là `expired` và trả 410.

### 4.3 Chủ thể DSR

`governance.dsr_request.subject_hash` là HMAC-SHA256 của định danh đã chuẩn hoá (NFKC, bỏ khoảng trắng, chữ
thường) với khoá theo tổ chức dẫn từ `DSR_SUBJECT_KEY` (deploy đọc từ OpenBao), không phải SHA-256 trần: số CCCD 12
chữ số dò ngược được. Thiếu khoá thì `POST /v1/dsr` trả 503 (`governance/dsr.py`).

### 4.4 Quyết định định tuyến mô hình

`governance.model_route_decision` chỉ `svc_governance` đọc toàn bộ; `svc_qa`, `svc_agent` đọc qua chính sách
`RESTRICTIVE` chỉ dòng có `caller_id = app.caller_id`. `audit_read` thuộc CSDL audit nên không cấp được trên bảng
này; người kiểm đọc qua route của module `governance`.

### 4.5 Yêu cầu HITL gắn đối tượng

`inbox.hitl_request.subject_kind` và `subject_id` nêu đối tượng mà yêu cầu nói về, để trang của đối tượng đó liệt
kê yêu cầu đang mở. `subject_kind` thuộc `libs/contracts/hitl_subject.SubjectKind` (`agent_run`, `metric`,
`dataset`, `data_product`, `document`, `knowledge_page`, `skill`, `pipeline`, `forecast_model`, `period_close`,
`source`, `report_schedule`, `agent`, `feedback`); CHECK buộc hai cột cùng rỗng hoặc cùng có; chỉ mục một phần
`(subject_kind, subject_id, status) WHERE status = 'open'`. Yêu cầu không có trang đối tượng để cả hai rỗng.
Bên mở yêu cầu tính đối tượng (với đề xuất: `worker_agent/proposals.SUBJECT_OF_PROPOSAL`) và gửi nó trong payload
`hitl.requested`; `worker_agent/hitl.open_request` ghi hai cột.
Module mở yêu cầu qua `inbox/public.hitl_requested`, không tự ghi `inbox.*` ([api](api.md) §8).

## 5. Bảng có phiên bản và snapshot

Ở mức schema: `catalog.dataset_version` (một dòng mỗi phiên bản, `physical_table`, `retained_until`),
`catalog.dataset_snapshot` (một Parquet mỗi phiên bản, chỉ INSERT), `catalog.dataset_contract` (OCC theo
`version`). Bảng vật lý là `<schema>.<base>__v<n>`, view `<schema>.<tên>` trỏ phiên bản hiện hành, đổi bằng
`public.da_swap_version` trong giao dịch ghi; bản cũ không bị `DROP` bởi writer. Routine ở `routines/workspace.sql`
và `routines/catalog.sql`; cách ghi, giữ lại và đọc lại ở [data](data.md) §4, §5.

## 6. Kiểm toán

`audit.audit_log` là chuỗi băm theo tổ chức: trigger `audit.chain_hash` đánh `seq` tăng dần, `prev_hash` và `hash`
(SHA-256 của dòng), khoá advisory theo tổ chức để hai người ghi không lấy cùng `seq`; `audit.verify_chain` tìm mắt
xích hỏng đầu tiên. Bảng phân vùng theo tháng (§6.1).

Ba đường ghi:

- `audit.public.append(...)` của module `audit` ở api: thao tác phải có nhật ký thì gọi nó trong giao dịch của
  mình, lỗi ghi thì thao tác rollback;
- `kernel/access_log.py`: một dòng `api.<operation_id>` mỗi lời gọi `/v1` sau khi có mã phản hồi ([api](api.md) §5.7);
- sự kiện `audit.requested` mà module api, worker và trigger (`routines/qa.sql`, `routines/governance.sql`)
  ghi vào outbox của mình trong giao dịch thay đổi dữ liệu: `worker_agent/audit_requests.py` chép từng sự
  kiện thành một dòng bằng `svc_audit_worker`, vai trò chỉ được INSERT trên `audit_log`. Dòng mang `id` của
  sự kiện và `occurred_at` là lúc sự kiện được ghi, nên giao lại không thêm dòng. `actor_kind` là `client`
  khi payload có `client_id` (`actor_id` là người client chạy thay, như access log), `user` khi chỉ có
  `actor_id`, `system` khi không có ai (trigger); `service` là schema của outbox.

`append` ghi bằng `svc_audit` trước khi thao tác commit, nên ghi lỗi thì thao tác không xong; access log ghi
sau khi trả lời và bỏ qua lỗi; `audit.requested` được chép sau commit, giao lại đến khi chép được. Không có
dịch vụ kiểm toán riêng.

### 6.1 Phân vùng tháng

Bảng phân vùng theo tháng có một partition mỗi tháng (`<bảng>_YYYYMM`) và một `<bảng>_default`.
`public.da_ensure_month_partitions(n)` (SECURITY DEFINER, của `da_owner`; chỉ `svc_partition_maint` được gọi) tạo tháng
này và `n` tháng sau ở cả hai CSDL; lúc cài và CronJob `partition-maintenance` hằng ngày gọi nó với
`n = 3` ([RUNBOOK](../RUNBOOK.md) §9a). Một tháng mà `_default` đã giữ dòng thì được dựng riêng, nhận các
dòng đó rồi mới gắn vào bảng cha: chưa gắn thì chưa có trigger của bảng cha, nên `audit.chain_hash` không
tính lại `seq`, `hash` của dòng được chuyển.

## 7. Outbox ở mức bảng

`gen_ddl.outbox(schema)` sinh `<schema>.outbox` cho mọi schema: `id`, `org_id`, `aggregate_type`, `aggregate_id`,
`event_type`, `payload`, `created_at`, `published_at`, `attempts`, `last_error`, `next_attempt_at`, `dead_at`; chỉ mục
một phần cho dòng chưa phát và chưa chết; `org_isolation`; quyền của `svc_outbox_relay` (§2). Module của schema chỉ
đọc và chèn: sự kiện đã ghi thì không ai ngoài relay đổi được, kể cả `audit.requested` trước khi nó vào nhật ký kiểm toán. Đổi cột outbox là đổi
generator, không sửa tay từng schema. `integration.v_outbox_dead` gộp sự kiện chết của mọi outbox. Claim, thử lại và
sự kiện chết ở [ARCHITECTURE](../ARCHITECTURE.md) §4; danh mục sự kiện ở [api](api.md) §8.

## 8. Migration

### 8.1 Image và Job

Image `migrate` (`backend/alembic/Dockerfile`) chỉ chứa `backend/alembic` và chạy `alembic upgrade heads` bằng
psycopg, một giao dịch mỗi revision (`env.py`). Job `migrate` của cụm chạy nó; api, worker-agent, worker-ingest
và crawler có init container `wait-for-migrations` đợi `alembic_version` bằng head trong image. Revision
`v3_0001` áp toàn bộ `dataagent.sql`, `v3_0002` dựng CSDL audit; một cài mới có ngay hiện trạng từ hai revision đó.

### 8.2 Thêm một thay đổi

1. Sửa `source/tab3.md`/`tab3b.md` (bảng, cột, ràng buộc, chú thích) hoặc `routines/<schema>.sql` (luật viết bằng
   lời), sinh lại (§1); `coverage.md` vẫn "None.", `parse_report.md` không có vấn đề nào, `make schema-check` xanh.
2. Viết revision `backend/alembic/versions/v3_00NN_<việc>.py` (`down_revision` = head hiện tại) áp đúng phần đổi
   lên cụm đã chạy: `SET LOCAL ROLE da_owner;` rồi DDL, `RESET ROLE;`. Revision **idempotent** (`IF NOT EXISTS`,
   `DROP … IF EXISTS` rồi tạo lại, ràng buộc đặt đúng tên PostgreSQL đặt cho bản cài mới), vì baseline của cài mới
   đã có thay đổi đó. Không viết hàm hay trigger chỉ có trong migration: mọi hàm ở `routines/`.
3. Thêm test vào `tests/integration/migrate/test_alembic.py`: cụm đi qua revision mới giống một cài mới.
4. Commit nguồn, `definitions.json`, DDL, ORM, revision và test cùng nhau. Không sửa revision đã phát hành.

`downgrade` làm thật (bỏ cột, bảng, ràng buộc mới); revision xoá dữ liệu hoặc không đảo được thì nói lý do trong
`downgrade`. Bảng mới có `org_id uuid NOT NULL` và nhận `org_isolation` từ generator.

### 8.3 Thứ tự khi đổi một cột đang dùng

Mở rộng rồi thu hẹp, mỗi bước một release: thêm cột hoặc bảng mới (nullable hoặc có mặc định) → mã ghi cả cũ lẫn
mới → backfill → mã đọc cái mới → bỏ cái cũ. Đổi tên bảng mà người đọc đang dùng thì tạo view tên cũ trước khi đổi
người ghi.

## 9. Kiểm thử

`tests/integration/migrate/` chạy trên CSDL thật: số đối tượng khớp thiết kế và cô lập tổ chức
(`test_structure.py`), ORM khớp DDL (`test_orm.py`), chuỗi Alembic và từng revision trên cụm cũ
(`test_alembic.py`), `scoped_session` (`test_session.py`), quét mọi bảng có `org_id` với mọi vai trò `svc_*` của
tổ chức khác (`test_cross_org_sweep.py`), relay outbox, luật hai người, kiểm toán và các routine theo schema. Lệnh
chạy ở `CLAUDE.md` §1.

# Nền dữ liệu: nguồn, nạp, phiên bản, chất lượng, lineage

Dữ liệu có cấu trúc từ nguồn của khách tới bảng mà câu trả lời đọc. Agent đọc dữ liệu ở [agent](agent.md); route và
ETag ở [api](api.md); DDL, RLS ở [database](database.md); bucket, backup ở [RUNBOOK](../RUNBOOK.md).

## 1. Phạm vi và nguyên tắc

```text
Nguồn → quét (cấu trúc, hồ sơ) → truy vấn tại chỗ, hoặc nạp → phiên bản __v<n> → snapshot Parquet
      → luật chất lượng → cổng chất lượng → số trong câu trả lời, báo cáo, tile, data product
```

Mọi bước là mã tất định; LLM chỉ đề xuất bước pipeline (§10), người quyết mọi đề xuất.

- **Raw không bị sửa.** Không có endpoint UPDATE dữ liệu. Sửa một giá trị là thêm bước pipeline (`compute` có điều
  kiện) ghi ra dataset dẫn xuất có phiên bản mới (§10). Bảng `__v<n>` đã ghi không bị UPDATE.
- **Truy vấn tại chỗ là mặc định.** Kind có driver đọc tại chỗ thì nguồn mặc định `federated`
  (`catalog/rules.default_mode`); nạp là lựa chọn của job. Bất biến: [PRODUCT](../PRODUCT.md) §9.

## 2. Nguồn và connector

### 2.1 Sổ driver

`libs/source_drivers/registry.py` là nơi duy nhất biết một kind làm được gì. `REGISTRY` có bốn driver: `postgresql`,
`mysql`, `sqlserver`, `clickhouse`. Mỗi `Driver` mang thẻ connector (tên, nhóm, cổng mặc định, ghi chú quyền, câu
GRANT mẫu) và `Capabilities`: `federated` / `ingest` (đọc tại chỗ / nạp được), `dialect` (sqlglot), `scan` / `profile`
/ `cursor` (cách đọc catalog, lập hồ sơ, đọc biên cursor), `stream` (`asyncpg` hoặc `driver`), `quoted` và
`columns_sql` (cách viết tên bảng, câu đọc cột và kiểu từ catalog của engine).

- `GET /v1/connectors` sinh một thẻ cho mỗi driver, thêm `rest_api` (`libs/rest_source`: chỉ https, chỉ host công
  khai, không theo redirect, key từ OpenBao) và `file` (CSV/XLSX).
- `POST /v1/sources` chỉ nhận `REGISTRABLE_KINDS` = `REGISTRY` ∪ `{rest_api}`; worker-ingest và schema scan hỏi
  `registry.driver(kind)`, không rẽ nhánh theo `kind ==`. Kind không có driver không đăng ký được, không hiện trong
  picker, không tới đường mã không có.

### 2.2 Kiểu cột

Kiểu đi từ catalog của nguồn, không suy từ giá trị. `registry.normalized_type` gom tên kiểu của bốn engine
(`Nullable(…)`, `datetime2`, `tinyint(1)`, …) về từ vựng `catalog.column_meta.normalized_type`; `WORKSPACE_TYPE` chọn
kiểu workspace: `string`, `binary` → `text`; `integer`, `decimal` → `numeric`; `boolean`; `date`; `timestamp` →
`timestamptz`; `json` → `jsonb`. Cột catalog không nêu (biểu thức của view) lấy kiểu từ lô đầu, các lô sau phải khớp.

### 2.3 Quét, khám phá, dùng chung bảng

`scan_run.created` ("Quét ngay", hoặc `scan_cron` / `profile_cron` của nguồn) chạy `schema_scans.scan_schema`. Quét
`schema` ghi bảng, cột, kiểu, PK (`is_key`), quyền SELECT của tài khoản đọc (`can_select`); FK khai báo thành
`context.relationship` ở `pending_review`. Quét `profile` lập hồ sơ cột (§7). PostgreSQL đọc qua `pg_catalog`; MySQL
và SQL Server qua `INFORMATION_SCHEMA` (`source_meta.py`, câu viết một lần, sqlglot render theo dialect); ClickHouse
qua HTTP. `GET /v1/datasets/{id}` trả `cursor_candidates` (`registry.cursor_candidates`), xếp tất định, mỗi ứng viên
kèm gợi ý: thời điểm sửa dòng, thời điểm tạo, mốc thời gian khác, khoá nguyên tăng dần, cuối cùng ngày hạn; không ngày
sinh.

Một bảng nguồn có thể là một `catalog.dataset` riêng ở mỗi Data Space dùng nó. Kích hoạt bảng
(`POST /v1/sources/{id}:activate`) cho Data Space khác một dataset của riêng nó (`catalog/routes._share_table`), tự
bật, tự che cột, tự mô tả. Quét lại cấu trúc thì các dataset ấy đi theo bảng gốc (`schema_changes.py`).

Chính sách truy cập (ẩn cột, che cột, lọc dòng) là của bảng, không của một dataset (D118). Dataset gán chéo và bản sao đã
nạp giữ bảng gốc của mình ở `origin_dataset_id`: bảng quét ở Data Space của nguồn. View `governance.policy_in_force` cho
mỗi dataset các chính sách đang áp lên nó: đặt ở Data Space của nguồn thì áp ở mọi nơi đọc bảng, đặt ở nơi khác thì chỉ
áp trong Data Space đó. Mọi nơi tra chính sách để đọc dữ liệu đi qua `libs/dataagent_db/policies.py`
(`tests/unit/repo/test_policy_lookups.py` giữ điều này). Module này còn đổi tên cột theo dataset được đọc, vì bản sao ghi
"Order Date" thành `order_date`. Cột bản sao nhận trước khi lần quét nào thấy (`AWAITING_SCAN`) có thể là một cột đã
che vừa đổi tên: khi bảng có chính sách ẩn hoặc che cột, cột đó bị ẩn hoặc để trống tới lượt nạp đầu tiên sau khi quét. Lọc dòng nhắc cột không có trong bản sao thì truy vấn lỗi, không trả dòng chưa lọc. Bản
sao từ REST API không có bảng gốc, nên chính sách đặt thẳng trên bản sao.

### 2.4 Kết nối dùng chung

`catalog.connection` giữ cách tới một CSDL: máy chủ, cổng, database, `config` (tham số riêng của loại, như `sslmode`),
đường dẫn tài khoản trong OpenBao, kết quả kiểm tra gần nhất. Nguồn có driver trỏ tới nó bằng `connection_id`; REST API
và tệp thì không có.

- **Một nơi ghi, nguồn giữ bản sao.** Địa chỉ và tài khoản chỉ ghi ở kết nối. Trigger `source_connection_copy` và
  `connection_to_sources` (`routines/catalog.sql`) chép sang các cột cùng nghĩa của `catalog.source`, nên người đọc
  nguồn không cần biết tới kết nối và không câu ghi nào làm hai bên lệch nhau.
- **Phạm vi.** Kết nối thuộc một Data Space; `shared` cho Data Space khác trong tổ chức dùng. Sửa, xoá, kiểm tra chỉ ở
  Data Space sở hữu.
- **Đổi địa chỉ hay tài khoản** đưa các nguồn dùng nó về `draft` (`testing` vẫn truy vấn được), rồi tự kiểm tra lại
  nguồn đang chạy. Worker bỏ kết quả của lượt kiểm tra hay quét schema chạy trên địa chỉ cũ; nguồn còn `draft` thì
  không quét, không nạp, lịch nạp của nó dừng tới khi kiểm tra đạt.
- **Kiểm tra nguồn cũng là kiểm tra kết nối của nó:** kết quả ghi vào cả hai, trừ khi nguồn chọn schema riêng
  (`scan_schemas`), vì lúc đó chỉ một phần của database được xét.
- **Tài khoản** nằm ở `tenants/<org>/sources/<id kết nối>/account-…`, tài khoản ghi ngược ở thư mục của nguồn
  (`writeback-…`). Xoá nguồn giữ lại kết nối và tài khoản của nó; xoá kết nối, chỉ khi không còn nguồn nào dùng, mới dọn,
  trừ đường dẫn mà nguồn hay kết nối khác còn dùng. `GET /v1/secret-refs` không đưa đường dẫn của kết nối thuộc Data
  Space khác.
- `POST /v1/sources` nhận `connection_id`, hoặc địa chỉ và tài khoản: khi đó api tạo kết nối cùng tên. Đổi tài khoản hay
  TLS từ nguồn chỉ được khi kết nối không dùng chung.
- **Tài khoản đi theo máy chủ.** Đổi `host` hay `port` thì phải gửi lại `credentials` (422), và bị từ chối (409) khi còn
  nguồn giữ tài khoản ghi ngược. Đường dẫn api tự lưu (`sources/<id>/account-…`, `writeback-…`) không nhận từ người gọi và
  không có trong `GET /v1/secret-refs`, nên không gắn được vào máy khác (`rules.is_stored_account`). Đường dẫn do người vận
  hành tạo trong OpenBao gắn với máy chủ đầu tiên dùng nó: kết nối hay nguồn nào còn ghi đường dẫn ấy, kể cả đã xoá, thì
  gắn nó vào `host` khác bị từ chối (422 `other_server`, `common._refuse_other_server`); cổng và database khác trên cùng
  máy thì được. Đường dẫn chưa ai dùng, hoặc đã được thay bằng đường dẫn khác ở mọi kết nối, thì chưa gắn với máy nào.
- **Lý do kiểm tra không đạt** là một câu chỉ chỗ cần xem (`source_tests._login_reason`): sai tài khoản, không mở được
  database, không tìm thấy máy chủ, không tới được máy chủ, TLS. Câu của driver không được lưu vì có thể chứa tên tài khoản.
  SQL Server không phân biệt được sai mật khẩu với sai tên database.
- **Form theo loại.** Mỗi loại khai báo các ô của mình trong `source_drivers/registry.py` (`FormField`); `GET /v1/connectors`
  trả danh sách ô ở `form`, và `ConnectionFields.tsx` vẽ chúng trên trang Tạo kết nối. Lựa chọn TLS lấy từ
  `ssl_modes`. Ô bí mật tên là `secret`, chỉ đi vào OpenBao. `category` là nhóm của loại trên trang đó (`database`: Cơ sở
  dữ liệu SQL, gồm cả ClickHouse; `warehouse`: Kho đám mây).
- **Trang Tạo kết nối** (`ConnectionSetupPage`, `/data/connection_setup`, sửa là `/data/connection_setup/<id>`): bên trái
  các loại chia nhóm có ô tìm, bên phải form của loại đang chọn và phần gập "Cần chuẩn bị gì" (`prep_notes`, `sample_sql`).
  Đổi loại giữ ô đã gõ, cổng và TLS về mặc định của loại mới; sửa thì khoá loại. "Lưu và kiểm tra" chờ kết quả ngay trên
  trang: đạt thì đi tiếp, không đạt thì ở lại trên chính kết nối đó (địa chỉ chuyển sang `/<id>`), nên lần sau là sửa, không
  sinh kết nối thứ hai. Mở từ "Thêm nguồn" (`?from=connect`) thì đạt sẽ quay lại bước 2 với kết nối vừa tạo.
- **"Thêm nguồn" kiểm tra kết nối trước, tạo nguồn sau** (`ConnectPage`). Bước 1 (`/data/connect`, `AddSourceStart`): ba lối
  (cơ sở dữ liệu, tệp, REST API) và các kết nối vẽ thành thẻ (`ConnectionCard`: loại, địa chỉ, trạng thái, số nguồn đang
  dùng), có tìm và lọc theo loại, thẻ đầu là "Tạo kết nối mới"; bấm một thẻ sang bước 2
  (`/data/connect/<id kết nối>`): tên nguồn (mặc định tên kết nối) và cách dùng. Bước 3 kiểm tra kết nối rồi mới tạo nguồn
  qua `connection_id`, kiểm tra nguồn và quét. Kết nối dùng chung của Data Space khác chưa kiểm tra đạt thì không chọn được ở
  bước 1, và không kiểm tra được từ đây: bước 3 hiện kết quả gần nhất của nó. Nháp khi tải lại trang nằm trong
  sessionStorage theo id kết nối (`connectDraft.ts`), không bao giờ có mật khẩu.
- **Chọn schema** (PostgreSQL, SQL Server; `Driver.schemas`): `last_test.schemas` liệt kê schema tài khoản đọc được kèm số bảng;
  lựa chọn nằm ở nguồn (`scan_schemas`), để trống thì đọc `public` hoặc `dbo`. Khi chưa chọn, quyền ghi được xét trên mọi schema
  tài khoản thấy; đổi `scan_schemas` đưa nguồn về `draft` (`schemas_changed`) vì tài khoản có thể ghi được ở schema mới.
- **Màn Nguồn dữ liệu** (`SourcesPage`) là một danh sách phẳng. Tab trên bảng chia theo cách đọc: Tất cả, Cơ sở dữ liệu,
  Tệp, REST API (`?loai=`, theo `doorOf`). Dưới tên mỗi nguồn là loại, rồi "qua kết nối <tên>" (link mở kết nối đó) hoặc địa chỉ
  của tệp, API. Trạng thái là nhãn ngắn, lý do ở dòng dưới. Nguồn cần sửa có Notice đầu trang để lọc nhanh. Ở tab Cơ sở
  dữ liệu có thêm bộ lọc Kết nối và link "Quản lý N kết nối".
- **Màn Kết nối** (`ConnectionsPage`, `/data/connections[/<id>]`) không có mục riêng ở menu: mở từ danh sách nguồn, nằm dưới
  Nguồn dữ liệu trong breadcrumb. Trang này dùng để tìm, lọc, kiểm tra, xoá; tạo và sửa mở trang Tạo kết nối; menu ⋯ có "Thêm
  nguồn từ kết nối này" (vào thẳng bước 2). Kết nối dùng chung của Data Space khác chỉ xem, và thêm nguồn được khi đã đạt.
- **`:activate` gọi lại được:** nó bật, tắt các bảng quét của nguồn, không đụng bản sao đã nạp (`space_schema.platform_dataset`).
  Bảng còn cột cá nhân chưa xác nhận che thì không bật được (422), ở Data Space của nguồn cũng như ở Data Space khác.
- **"Chọn lại bảng và Data Space"** (`ReconfigureSource`, `/data/connect/<id kết nối>?nguon=<id nguồn>`, menu ⋯ của nguồn qua
  kết nối đang `active` hoặc `needs_fix`): bước 4 và 5 của "Thêm nguồn", điền sẵn cấu hình đang có, không có nháp. Pattern
  Reconciliation (`lib/v1/sourceSetup.ts`): `readSourceSetup` đọc bảng và job ở từng Data Space người dùng có `admin_data`,
  `sourceChanges` chỉ trả phần người dùng đã đổi so với lúc mở (và với lần lưu dở trước đó), giữ nguyên phần người khác vừa đổi, `writeSourceChanges` ghi lần lượt: xác nhận che, `:activate`, phần bỏ,
  rồi bản sao và job. Lúc lưu đọc lại server, nên lưu lại sau khi lỗi giữa chừng thì làm nốt, không tạo trùng.
  Bỏ một bảng ở một Data Space: job tạm dừng, bảng quét và bản sao bị tắt, dữ liệu giữ nguyên; thêm lại thì bật lại và job
  chạy tiếp từ mốc cũ. Bảng đang nạp lần đầu chưa bỏ được, vì bản sao sinh ra khi nạp xong và tự bật.
- **Khoá:** kết nối trước, rồi các nguồn theo id.

## 3. Nạp dữ liệu (worker-ingest)

### 3.1 Kích hoạt

Temporal chỉ giữ lịch: mỗi job `active` có một Schedule (`worker_agent/schedules/clock.py`); `FireSchedule` tạo
`job_run` và `job_run.backfill_requested`, như nút "Chạy lại ngay". worker-ingest không dùng Temporal, nó nhận sự kiện
từ `ingest.outbox`: `ingestion_job.created` và `job_run.backfill_requested` chạy một lượt (`handle`);
`ingestion_job.sample_requested` chạy thử 1 000 dòng; `dlq_record.replay_requested` nạp lại một bản ghi DLQ;
`ingestion_job.mapping_accepted` áp bảng đổi tên cột (§3.3).

**Nguồn tạm dừng, lưu trữ, đã xoá, hoặc có kết nối chưa kiểm tra đạt thì job ngừng:** không có lịch, API trả 409 cho chạy bù, chạy tiếp và nạp lại; worker-ingest
từ chối lượt đã xếp hàng. `GET /v1/jobs` trả `source_name` và `source_state` (`in_use`, `untested`, `paused`, `archived`,
`deleted`), màn Lượt nạp
ghi "Đã ngừng" kèm lý do. Khôi phục nguồn và kiểm tra đạt thì job chạy lại.

**Xoá job** (`DELETE /v1/jobs/{id}`): xoá mềm, sự kiện `ingestion_job.deleted`; chỉ job nháp, đã tạm dừng, hoặc có nguồn
đang ngừng. Bảng đã nạp và `job_run` giữ nguyên. `GET /v1/jobs?deleted=true` liệt kê job đã xoá: "Chọn lại bảng và Data
Space" dùng nó để tắt bản sao còn lại khi bỏ bảng; thêm lại bảng thì tạo job và bản sao mới.

### 3.2 Chế độ và cửa sổ

- `full`: mọi lô ghi vào bảng của phiên bản mới (§4). `rebuild_full` trong payload: dựng lại bảng của job incremental, kể
  cả job `paused`.
- Job `incremental`, `cdc` chưa có `cursor_value`, hoặc chạy `rebuild_full`: đọc tới max của cột cursor và cả dòng
  để trống cột đó, **thay** bảng bằng phiên bản mới (có `merge_key_columns` thì upsert vào nó). Mốc ghi sau cùng, khi catalog
  đã ghi xong: worker chết giữa chừng thì lượt sau nạp lại từ đầu, không nối trùng.
- `PATCH /v1/jobs/{id}` đổi `mode` (`full`, `incremental`) hay `cursor_column` thì xoá `cursor_value` và xếp ngay một lượt
  nạp lại; job tạm dừng hay có nguồn đang ngừng thì nạp lại ở lượt đầu sau khi chạy tiếp. Lượt gần nhất còn `running` thì 409.
  `cdc` sang `incremental` cùng cột thì giữ mốc, không nạp lại.
- `incremental`, `cdc` (poll, Temporal bắn dày): cửa sổ `(cursor_value, upto]`, `upto` là max của cột cursor lúc bắt
  đầu lượt; `cursor_value` cập nhật trong giao dịch ghi dòng; `skip_today` không đọc ngày UTC hiện tại. Có
  `merge_key_columns` thì upsert (`public.da_materialize_upsert`), không thì append.
- Backfill có `cursor_from` / `cursor_to`: cửa sổ `[from, to]`, không đổi `cursor_value`. Job `full` bỏ qua khoảng ngày
  và nạp lại cả bảng: mỗi lượt của nó thay bảng, nạp vài ngày là mất các dòng còn lại.

Lô `INGEST_BATCH_ROWS` (5 000) dòng, quá `INGEST_MAX_ROWS` (2 000 000) thì lượt thất bại. PostgreSQL đọc bằng cursor
phía server trong giao dịch read-only, driver khác bằng `source_drivers.stream`.

### 3.3 Cấu trúc nguồn đổi giữa các lượt

Ở lượt incremental, cột của lô đầu được so với bảng workspace. Cột đổi kiểu: lượt dừng `schema_drift` (`check_drift`),
người dựng lại bằng lượt full hoặc sửa nguồn. Cột nguồn bỏ: giữ, NULL từ nay. Cột mới: theo `on_schema_change` của
job.

- `pause_and_ask` (mặc định): không ghi gì (giao dịch rollback), job `paused`, lô đầu vào DLQ với
  `error_kind=schema_mismatch`, chủ nguồn nhận yêu cầu `schema_drift` ở thẻ Chờ bạn của chuông (`_paused_for_new_columns`).
  Chủ nguồn là người đăng ký nguồn, không có thì steward của Data Space, không có nữa thì người tạo job
  (`libs/dataagent_db/owners.source_owner`, chung cho `pause_and_ask`, `continue_and_notify` và `job.failed` ở §3.4).
  `suggested_renames` đề xuất cặp cột bị đổi tên (cùng kiểu, chỉ một cặp); chủ nguồn chấp nhận thì `handle_mapping`
  ghi phiên bản mới với tên mới, nạp dòng DLQ vào và bật lại job từ cursor cũ.
- `accept_new_columns`: thêm cột, dòng cũ NULL, không báo ai.
- `continue_and_notify`: như `accept_new_columns`, và trong giao dịch của lượt ghi `job.columns_added` (`ingest.outbox`:
  `job_id`, `source_id`, `data_space_id`, `dataset_id`, `job_run_id`, `columns`); lượt rollback thì không báo.
  `worker_agent/ingest_notices.py` gửi chủ nguồn một cảnh báo ưu tiên thường, một lần mỗi sự kiện, link tới nguồn.

### 3.4 Dòng không hợp kiểu, lỗi và thử lại

`_filter_batch` kiểm từng giá trị theo kiểu cột, theo `on_invalid_record`: `quarantine_30d` (mặc định) ghi dòng vào
`da-ingest` (`dlq/<org>/<job>/<uuid>.json`) và `ingest.dlq_record`; `skip_and_log` bỏ; `stop` dừng lượt.
Lượt nạp lại cả bảng đọc lại mọi dòng, nên bản ghi DLQ của các lượt trước (`pending`, `locked`) chuyển `discarded` trong
cùng giao dịch: nạp lại chúng nữa thì trùng dòng.
`job_run.rows_written` = đọc − DLQ. Lỗi nào cũng kết thúc lượt là `failed`. `failure_kind`: `config` (người phải sửa),
`transient` (timeout, mất kết nối, nguồn bận, database của nền tảng ngắt hay khoá chéo) hoặc `system` (lỗi của nền tảng); sai tên bảng, đăng nhập hay quyền là `config` ở mọi driver, không thử lại. `retry_policy=backoff_3` thử lại lỗi transient sau 5, 15, 60 phút qua `next_attempt_at` của outbox; trong lúc chờ,
`GET /v1/jobs` trả lượt đã lỗi và `retry_at`. Lỗi
thứ ba liên tiếp phát `job.failed` một lần; `worker_agent/ingest_notices.py` cảnh báo chủ nguồn (thứ tự ở §3.3), ưu tiên cao, và chuyển nguồn
sang `needs_fix`.

### 3.5 Schema theo Data Space, dọn dẹp

Bảng nạp nằm trong schema của Data Space, `ws_<id hex>` (`libs/dataagent_db/space_schema.schema_for`), tạo lần ghi đầu
bởi `public.da_checked_schema` (`backend/schema/csdl/routines/workspace.sql`), cổng mọi writer đi qua. Upload,
pipeline, bảng dẫn xuất vẫn ở schema chung `workspace`. `space_schema.platform_dataset` phân biệt bảng nền tảng ghi
với bảng quét được ở nguồn có schema trùng tên. Dọn dẹp theo giờ (`worker_agent/housekeeping.py`): xoá bản ghi DLQ quá
hạn (mặc định 30 ngày, ghi `dlq.expired`); bảng upload tay sống 90 ngày rồi bị tắt, 30 ngày sau bị xoá như §6; job quá
SLA độ tươi đưa nguồn về `needs_fix`.

## 4. Dataset có phiên bản

### 4.1 Tên vật lý và view

Mỗi writer ghi bảng `<schema>.<base>__v<n>`; view `<schema>.<table_name>` trỏ phiên bản hiện hành.
`catalog.dataset.current_version` là nguồn sự thật, view chỉ cho SQL tay và pipeline. `version_base` giữ tên ≤ 54 ký
tự; dài hơn thì 38 ký tự đầu, `_` và 16 hex sha256 của cả tên, để hai job tên dài (kể cả của hai tổ chức) không dùng
chung bảng. `physical_name` ≤ 63 ký tự, `n` ≤ 99 999; `da_swap_version` dựng lại cùng stem và từ chối tên khác.
`next_version` lớn hơn mọi phiên bản catalog biết và mọi bảng `__v<n>` đang có: dữ liệu và catalog ghi ở hai giao
dịch. `INGEST_VERSIONED=0` giữ đường ghi thay tại chỗ cũ.

### 4.2 Ai ghi phiên bản

| Writer | Ghi trọn (phiên bản mới) | Ghi thêm (bảng hiện hành) |
| --- | --- | --- |
| `worker_ingest/worker.py` | `full`, `rebuild_full`, `handle_mapping`; `incremental`, `cdc` chưa có mốc | `incremental`, `cdc`, backfill |
| `worker_agent/uploads.py` | `replace_mode=replace` (mặc định) | `keep` |
| `worker_agent/pipelines.py` | lưu kết quả pipeline (≤ 200 000 dòng) | |
| `worker_agent/derived.py` | `POST /v1/datasets/{id}:derive`, lưu kết quả truy vấn | |
| `worker_agent/documents/table_dataset.py` | bảng trích từ tài liệu ([documents](documents.md)) | |

Ghi trọn: ghi `__v<n+1>`, rồi trong giao dịch đã ghi nó `da_swap_version` trỏ view sang. Lỗi giữa chừng thì view và
`current_version` giữ phiên bản trước, không có bảng nửa vời. Bảng ghi trước khi có phiên bản (đứng đúng chỗ của view)
được đổi tên thành phiên bản nó giữ (`publish`). Ghi thêm thì làm mới view để hiện cột mới.

### 4.3 Catalog, sự kiện, giữ lại

`versioning.record` (vai `svc_catalog`), một giao dịch: đóng phiên bản trước (`valid_to`); ghi
`catalog.dataset_version` với `schema_hash` (sha256 của cặp tên–kiểu đã sắp), `diff`, `physical_table`, `change_kind`
(`initial` lần đầu, `additive` khi chỉ thêm cột, `reload` còn lại); đặt `current_version`; đánh dấu retention;
ghi `dataset.version_created` vào `catalog.outbox` (`dataset_id`, `version`, `physical_table`, `created_by_kind` ∈
`job_run` `pipeline_run` `upload` `derive`, `run_id`, `available_at`). Ghi thêm không phát sự kiện: snapshot của phiên
bản là bản chụp lúc nó được ghi trọn.

Ba phiên bản mới nhất (`KEEP_VERSIONS`) không có hạn giữ. Phiên bản cũ hơn còn bảng được đặt
`retained_until = valid_to + 90 ngày` (`KEEP_DAYS`, `mark_retention`). Không writer nào xoá bảng phiên bản; xoá là
việc của một job phải kiểm snapshot của phiên bản đó trước.

### 4.4 Cấu trúc đổi khi quét

`schema_changes.py` so hash chuẩn (tên, kiểu nguồn, kiểu chuẩn, nullable, khoá; theo thứ tự tên) với phiên bản hiện
hành. Thêm cột hoặc cột nay cho phép NULL: `additive`, ghi phiên bản mới ngay. Mất cột, đổi kiểu, cột hết cho phép
NULL: `breaking`, không ghi gì, mở proposal `schema_change` (một cho mỗi bảng và cấu trúc mới); chấp nhận thì áp như
additive, cột bỏ và cột đổi kiểu đóng bằng `removed_in_version`, nếu bảng còn ở phiên bản lúc đề xuất, không thì
`apply_failed`. Breaking trên dataset có hợp đồng `active` làm hợp đồng `broken` ngay (§8.3).

### 4.5 Đọc theo thời điểm

`catalog.dataset.history_kind` (`none`, `scd2`, `snapshot`, `temporal`) và `knowledge_time_col` (cột thời điểm ghi
nhận) quyết định cách compiler (`worker_agent/semantic/compiler.py`) đọc theo thời điểm. Câu hỏi có `at`: bảng
`temporal` hay `scd2` chỉ lấy dòng ghi nhận ≤ `at`; bảng có lịch sử mà chưa khai cột ghi nhận thì từ chối
(`CONTRACT_MISMATCH`). Bảng nối giữ nhiều phiên bản một khoá chỉ góp phiên bản ghi nhận mới nhất (tới `at` nếu có), để
dòng sự kiện không bị đếm một lần cho mỗi phiên bản. Câu hỏi về một kỳ kết thúc trước phiên bản hiện hành đọc phiên
bản hiệu lực khi đó, từ bảng `__v<k>` của nó, theo tên cột lúc ấy (`_as_of`).

## 5. Snapshot Parquet

### 5.1 Ghi

worker-agent nhận `dataset.version_created` (`snapshots.version_created`, đọc bằng `svc_query`) và gọi
`libs/snapshot/writer.write`. PostgreSQL gửi bảng dạng CSV (`COPY … TO STDOUT`) ra file tạm; pyarrow đọc theo khối 1
MiB với kiểu catalog của Postgres, ghi row group 131 072 dòng (`SNAPSHOT_ROW_GROUP_ROWS`, lý do ở
`model/eval/snapshot-poc2.md`); không dòng nào qua object Python. Parquet zstd, `write_page_checksum`, provenance
(org, dataset, version, run, `available_at`) trong metadata; cùng dòng và provenance cho cùng byte. `NUMERIC` không
scale thành `decimal128(38, scale lớn nhất)`; giá trị quá 38 chữ số, NaN, ±Infinity và kiểu không có bản Arrow chính
xác (interval, json, uuid, money) giữ text. Key `<org>/<dataset>/v<n>/<sha256[:12]>.parquet` trong `da-snapshots`, put
với If-None-Match. `catalog.dataset_snapshot` (`version`, `object_key`, `sha256`, `row_count`, `byte_size`, `columns`,
`available_at`, `created_by_run_id`) ghi `ok`, hoặc `skipped` khi quá `SNAPSHOT_MAX_ROWS` (20 000 000), khi
`SNAPSHOT_ENABLED=0`, khi có giá trị Arrow không giữ được, khi store từ chối. Sự kiện giao lại thấy dòng đã có và
không làm gì. Cùng handler ghi cạnh lineage
`source → dataset` của lượt nạp (§9).

### 5.2 Đọc theo quyền

Snapshot chứa mọi cột như bảng phiên bản. Policy áp lúc **đọc**, để file giữ đúng dữ liệu.
`libs/snapshot/reader.query` kiểm sha256 của từng file với catalog (`SnapshotMismatch`); chép vào một DuckDB tạm theo
quyền người đọc (cột ẩn bị bỏ, cột che thay bằng `hash`, `partial`, `last4` hay `null`, như `query/scope._masked`);
rồi chạy SQL trên DuckDB đó mở read-only, `enable_external_access` tắt, không tự cài extension, cấu hình bị khoá. SQL
chỉ gọi được tên bảng: không đọc được file Parquet gốc, file khác hay mạng. Một deadline bao cả chép lẫn chạy; tối đa
10 000 dòng, 2 luồng, 512 MB.

### 5.3 Tải file

`GET /v1/datasets/{id}/versions/{version}/snapshot` trả 302 tới URL ký 10 phút (`catalog/snapshot_links.py`); 404 khi
`skipped` hoặc chưa chụp; 403 khi dataset có cột mang `pii_label` hoặc có access policy (file chưa che, chỉ đọc qua
đường truy vấn). Mỗi link phát ra ghi `dataset.snapshot_downloaded` vào audit.

### 5.4 Phát lại receipt

`receipt_replay.requested` (`worker_agent/replay.py`) chạy lại mọi truy vấn của receipt với quyền người hỏi và so từng
số: sha256 SQL, sha256 kết quả, giá trị. Dataset workspace đã sang phiên bản khác được đọc ở phiên bản receipt ghi
(`dataset_versions`): từ bảng `__v<k>` khi mọi bảng còn, không thì từ snapshot trong DuckDB
(`query/executor.at_versions`, route `history`). Policy đã viết vào SQL trước khi đổi tên bảng, nên giới hạn của người
hỏi giữ nguyên. Nguồn ngoài workspace đọc như hiện tại; nguồn đổi thì `differs` kèm nguyên nhân. Kết quả: `identical`,
`differs`, `not_reproducible`.

## 6. Raw bất biến và xoá mềm

`deploy/k8s/*/job/minio-init.yaml` tạo có object lock: `raw`, `da-raw-crawl`, `da-period-close` (file gốc, trang
crawl, sổ khoá kỳ); `da-ingest`, `da-raw-docs` (upload, DLQ, tài liệu gốc) và `da-snapshots`, cả ba giữ
`SNAPSHOT_RETENTION_DAYS`. Chế độ `RAW_RETENTION_MODE` (production `COMPLIANCE`). Object lock chỉ đặt được lúc tạo
bucket; bucket tạo trước vẫn không khoá tới khi chuyển ([RUNBOOK](../RUNBOOK.md) §9b). `DELETE /v1/uploads/{id}` chỉ
đặt `deleted_at` và phát `file_upload.deleted`; file gốc ở lại tới hết retention; worker-agent tắt dataset của upload.

Kết quả kiểm tra một upload (`validation`, `error_ratio`) ghi kèm `validation.inputs`, dấu vân tay các lựa chọn nó được
tính cho (`libs/tabular/inputs.upload_inputs`: `column_map`, `sheet`, `header_row`, `encoding`, `decimal_sep`,
`validation.layout`). `worker_agent/uploads.py` đọc dòng, kiểm file ngoài transaction (trong thread), rồi khoá dòng và
chỉ ghi khi upload chưa `committed` và lựa chọn vẫn như lúc đọc; lần đổi mapping mới hơn tự có sự kiện và kết quả riêng.
`:commit` trả 409 khi `validation.inputs` khác lựa chọn hiện tại (đang kiểm lại), nên ngưỡng 5% xét đúng mapping sẽ
ghi; upload chưa có `inputs` (trước 22/12/2026) được nhận như cũ.

## 7. Hồ sơ cột và PII

Quét `profile` đọc thống kê có giới hạn vào `catalog.column_profile`, không trả dòng thô. Mọi engine: đếm, null, distinct, min, max, giá trị hay
gặp, giá trị của cột danh mục (cho value index). Riêng PostgreSQL (`_profile_pg_table`), trên mẫu `TABLESAMPLE SYSTEM`
khi bảng ước tính quá `PROFILE_SAMPLE_ABOVE` (200 000) dòng, thêm: `quantiles` 0,05 / 0,25 / 0,5 / 0,75 / 0,95;
`histogram` 20 bin cho số; `length_stats` cho chuỗi; `value_patterns` từ 200 giá trị (chữ số → `\d{n}`, chữ hoa →
`[A-Z]{n}`, chữ thường → `[a-z]{n}`, chữ khác → lớp chữ) và `pattern_hint` là mẫu phủ ≥ 80 %; độ tươi từ
`pg_stat_user_tables`. PII (`libs/pii`, theo country pack của Data Space): cột có tên chỉ dữ liệu cá nhân không bao
giờ được lấy mẫu. `pii.column_decision` trên giá trị mẫu cho nhãn đề xuất và `pii_evidence` (lưu vào `column_meta`);
nhãn chờ steward xác nhận (`pii_confirmed=false`). Cột có nhãn, hoặc ≥ 50 % giá trị là dữ liệu cá nhân, chỉ giữ số đếm
(giá trị thành `***`, bỏ min, max, quantile, histogram), giữ mẫu hình dạng để steward xác nhận nhãn.
`GET /v1/datasets/{id}` bỏ cả `value_patterns`, `pattern_hint` của cột có nhãn.

## 8. Chất lượng dữ liệu

### 8.1 Từ vựng luật

`libs/quality_vocab`, dùng chung cho api (hình dạng luật) và worker-agent (kiểm). Mỗi `kind` của `ingest.quality_rule`
là một expectation của Great Expectations Core 1.x, **chỉ lấy tên và hình dạng kết quả**; GX không được cài.

| `kind` | Expectation | `kind` | Expectation |
| --- | --- | --- | --- |
| `not_null` | `…_values_to_not_be_null` | `match_regex` | `…_values_to_match_regex` (≤ 500 ký tự) |
| `range` | `…_values_to_be_between` | `compound_unique` | `expect_compound_columns_to_be_unique` (≥ 2 cột) |
| `unique` | `…_values_to_be_unique` | `sum_matches` | `…_sum_to_be_between` |
| `in_list` | `…_values_to_be_in_set` | `freshness` | `…_max_to_be_between` (cận `now − max_age_hours`) |
| `custom_sql` | `expect_query_to_return_no_rows` | `decimal_precision` | `…_values_decimal_places_to_be_at_most` (DF-29, ngoài GX Core) |
| `time_order` | `expect_column_pair_values_a_to_be_greater_than_b` (DF-29, so hai cột theo `op`/`other`) | | |

`…` là `expect_column`. GX Core 1.x **cộng** hai kind DF-29 giữ hình dạng kết quả GX mà Core chưa có: `decimal_precision`
(`{scale}`, giá trị vi phạm khi có hơn `scale` chữ số thập phân) và `time_order` (`{other, op}` mặc định `>=`, vi phạm
khi hai cột sai thứ tự). Tám kind đếm dòng (bốn đầu cột trái, `match_regex`, `compound_unique`, `decimal_precision`,
`time_order`) nhận `mostly` và `row_condition`. `mostly` (0 < mostly ≤ 1): luật đạt khi tỉ lệ dòng vi phạm ≤ 1 − mostly; không có thì một vi phạm là
trượt. `row_condition`: chỉ so sánh cột trần với hằng (`=`, `<>`, `<`, `<=`, `>`, `>=`, `IN` danh sách hằng,
`IS [NOT] NULL`) nối bằng `AND`, sqlglot phân tích và dựng lại, không dán chuỗi. Kết quả theo hình dạng GX trong
`quality_result.result`: `expectation`, `success`, `element_count`, `unexpected_count`, `unexpected_percent`,
`mostly`.

### 8.2 Chạy luật và quality_state

`worker_agent/quality.py` biến mỗi luật thành một câu read-only đếm vi phạm, chạy qua executor trên nguồn của dataset
(ranh giới Data Space và guard read-only vẫn áp). Luật chạy khi tạo (`quality_rule.created`, chạy thử), khi sửa lúc
`active`, khi pipeline lưu bảng, và trong lượt kiểm theo giờ cho luật chưa kiểm 24 giờ qua. Luật `high` vừa trượt mở
yêu cầu trên trang của bảng cho steward của bảng (hoặc của Data Space). `refresh_state` đặt `catalog.dataset.quality_state`
từ kết quả mới nhất của từng luật `active`: `blocked` khi luật `high` trượt, `warning` khi luật khác trượt, `unknown`
khi có luật chưa kiểm hoặc không có luật, `ok` khi mọi luật đạt.

### 8.3 Hợp đồng dữ liệu

`catalog.dataset_contract`: `schema_hash_expected`, `freshness_sla`, `required_rules`, `status`, `version`.
`GET /v1/datasets/{id}/contract` trả ETag là `version`; `PUT` bắt buộc `If-Match` ([api](api.md) §5.4). Lên `active` cần
người thứ hai, trừ khi tổ chức cho tự duyệt ([database](database.md) §4.1). Thay đổi breaking khi quét làm hợp đồng
`broken` (§4.4), ghi `broken_reason`, tăng `version`; thêm cột không làm hỏng hợp đồng. Data product chỉ lên `active`
khi mọi dataset thành viên có hợp đồng `active` (`reviews._still_at_the_bar`).

### 8.4 Cổng chất lượng

`quality_gate.check(org, dataset_ids)` trả `Gate(blocked, warnings)`. `blocked`: hợp đồng `broken`, hoặc
`quality_state=blocked` chưa được xác nhận (§8.5). `warnings`: `quality_state=warning`, hoặc `blocked` đã xác nhận; đi
ra kèm caveat và câu trả lời bị hạ trần tin cậy về `EXPLORATORY` ([agent](agent.md)). `Gate.message` chỉ nêu tên bảng
người hỏi đọc được. `QUALITY_GATE=warn` biến mọi chặn thành caveat.

| Nơi gọi | Khi bị chặn |
| --- | --- |
| lượt agent: `agentic/turn/compose.py` → `agentic/signals.read` | bảng vào `out_of_time`; `agentic/present_gate.py` từ chối lượt, nêu tên bảng |
| `query/executor.run_query(quality_gate=True)` từ `tiles.py`, `report_runs.py`, `agentic/tools/verified.py` | run ghi `failed` kèm lý do, trước khi hỏi nguồn |
| `reviews.py`, duyệt data product | product không lên `active` |
| `monitor_backtests.py` | backtest dừng `Blocked` |
| kiểm chất lượng, replay, eval, pipeline | không bật cổng |

### 8.5 Xác nhận

Steward gọi `POST /v1/quality-results/{id}:acknowledge`. Xác nhận phủ các lần kiểm sau còn trượt với số vi phạm không
tăng, tối đa `QUALITY_ACK_HOURS` (7 ngày). Lần kiểm đạt chấm dứt xác nhận; lần kiểm nhiều vi phạm hơn là vấn đề mới,
bị chặn lại. Hợp đồng `broken` không xác nhận được.

### 8.6 Luật đề xuất từ hồ sơ

`rule_proposals.py`, tất định, không LLM, đề xuất các luật mà mẫu đã đạt: `not_null` khi tỉ lệ null < 0,001; `unique`
cho chuỗi hay số nguyên với distinct = số dòng trên ≥ 20 dòng mẫu; `in_list` khi ≤ 20 giá trị trên ≥ 10 dòng mẫu;
`match_regex` khi một mẫu phủ ≥ 99 % và regex đọc giống nhau ở Python và PostgreSQL; `range {min: 0}` cho số không bao
giờ âm, trừ cột khoá (`…_id`, `…Key`). Mỗi đề xuất là `quality_rule` với `origin=agent_suggested`, `status=draft`,
không chạy tới khi steward bật (`PATCH /v1/quality-rules/{id}`). Luật steward đã tắt, hoặc đã có luật cùng kind trên
cột, không được đề xuất lại.

## 9. Lineage cột

`libs/sql_guard/lineage.column_lineage`: câu qua guard read-only, được `qualify` theo schema của catalog (mở `*`, tìm
bảng cho cột không tiền tố), rồi mỗi cột đầu ra được lần ngược qua CTE, subquery và mọi nhánh UNION bằng
`sqlglot.lineage`. Cột không lần được vào `unresolved`; bảng đã đọc luôn có, để người gọi ghi cạnh mức bảng. Quá 2
giây (`TIMEOUT_S`) thì chỉ trả bảng. `worker_agent/column_edges.py` ghi `pipeline.lineage_edge`. Pipeline và dataset
dẫn xuất, sau khi lưu: cột của bảng vào `column_meta`, mỗi cặp cột → cột một cạnh (`via` là pipeline hoặc dataset dẫn
xuất); cạnh lần lưu này không còn lần ra được đóng bằng `valid_to`; cạnh cột thêm vào cạnh mức bảng, không thay. Lượt
nạp: cạnh `source → dataset` (`source_edge`) từ `dataset.version_created`.

## 10. Chuẩn bị dữ liệu

Pipeline là danh sách bước SQL trên dataset đầu vào (`worker_agent/pipelines.py`): bước 1 đọc đầu vào theo tên bảng,
bước sau đọc bước trước là `t`; tất cả chạy một SELECT read-only (mỗi bước một CTE) qua executor trên nguồn của đầu
vào. `filter` và `dedupe` được làm giảm tổng cột tiền và phải nêu điều kiện bỏ dòng; bước khác giữ mọi tổng, không thì
`totals_check` nêu cột lệch và api không lưu kết quả.

Agent chuẩn bị dữ liệu (`prep.py`, sự kiện `pipeline.steps_requested`, `pipeline.message_requested`) chỉ thấy cột,
không thấy dòng; trả toàn bộ danh sách bước, hoặc câu hỏi lại khi yêu cầu mơ hồ. Bước đề xuất phải qua `check_steps`
(kind đã biết, SQL read-only, điều kiện bỏ dòng, quy ước `t`) và chạy được trên nguồn (`LIMIT 0`). Có người sửa bước
trong lúc model nghĩ thì bước của người đó giữ nguyên. Pipeline chưa `active` (đang soạn): agent ghi thẳng
`pipeline.steps`. Pipeline `active` (chạy theo lịch): mở proposal `pipeline_steps` trên trang của pipeline,
`diff={steps, base_steps}`; chấp nhận thì `reviews._apply_steps` áp nếu bước hiện tại còn đúng `base_steps`, không thì
`apply_failed` (OCC; PATCH cũng đòi `If-Match`, [api](api.md) §5.4).

## 11. Danh tính thực thi và phạm vi đọc

Truy vấn trên nguồn chạy bằng tài khoản ở `secret_ref`, trong giao dịch luôn rollback, với `query_timeout_s` của
nguồn; policy của Data Space được viết vào SQL (`query/scope.py`). PostgreSQL và MySQL: giao dịch `READ ONLY`. SQL
Server không có giao dịch read-only: guard, rollback và tài khoản chỉ đọc (`db_datareader`). ClickHouse: HTTP
`readonly=1`. Workspace nội bộ (`internal://workspace`): `scoped_session` của chính người hỏi (RLS), cũng `READ
ONLY` và `statement_timeout` theo `query_timeout_s`. Khoá thứ hai này (READ ONLY cộng timeout phía server) đi qua
`libs/sql_guard/second_lock.py` ở mọi nhánh chạy SQL do người hay model viết, kể cả replay của policy backtest
(thêm trần `MAX_ROWS`). Slot đồng thời của một nguồn khoá theo (tổ chức, nguồn), nên các tổ chức không giành slot
của nhau trên nguồn workspace dùng chung một id.

Đường dẫn bí mật người dùng gọi tên cho connection hay source phải thuộc Data Space của họ: mọi source và connection
từng dùng nó (kể cả đã xoá; source trên một connection thì tính connection) ở Data Space đó và cùng server. Đường
dẫn chưa ai dùng chỉ quản trị tổ chức (`admin`) gọi tên được (`catalog/common.py`). Dataset dẫn xuất (`derived.py`)
đọc từ một dataset `personal` hoặc có access policy đang bật thì `scope = personal` cho tới khi người có
`admin_data` (quyền của route `PATCH /v1/datasets/{id}`) mở; các bảng đọc được giải như executor
(`query/scope.datasets_read`), bảng không phải dataset thì từ chối. Policy backtest
(`policy_backtests.py`) replay run `succeeded` trên mọi dataset policy có hiệu lực (`policy_in_force`: bảng ở các Data
Space và bản sao đã nạp), chạy lại `sql_executed` của run cộng thêm policy đang thử, với role `executed_as` của run.

`query/identity.role_for` đọc `catalog.source.role_mapping = {"users": {id: role}, "groups": {id: role}}`: mục của
người hỏi thắng, không có thì role của nhóm; hai nhóm cho hai role khác nhau thì từ chối. Role đặt bằng `SET LOCAL ROLE`
trong giao dịch chỉ đọc; tài khoản dịch vụ phải là
thành viên của mọi role được map. Mapping chỉ áp trên PostgreSQL, đặt trên kind khác thì từ chối. Người không có trong
mapping chạy bằng tài khoản dịch vụ, giới hạn bằng policy trong SQL. Mọi `query.query_run` ghi `executed_as`, và khoá
cache kết quả gồm `executed_as`.

Đọc chéo Data Space: Data Space có tên trong `consumers` của một data product `published` ở Data Space khác được đọc
dataset của product đó (`query/scope.consumed_products`; bản `deprecated` còn phục vụ tới khi retire). Column và mask
policy của bên cung cấp vẫn áp. Chỉ bảng nền tảng, không bảng nguồn; mọi đường ghi (pipeline, writeback, upload) kiểm
bảng thuộc Data Space của chính nó.

## 12. Ghi ngược về nguồn

Chỉ nguồn PostgreSQL (kind khác: "chưa hỗ trợ"), chỉ bảng trong `writeback_tables`, chỉ qua tài khoản
`writeback_secret_ref`, không bao giờ tài khoản đọc.

1. `POST /v1/writebacks` ghi `draft`. `writeback_diffs.py` đọc bảng dẫn xuất (chỉ bảng nền tảng vật chất hoá cho
   dataset này trong Data Space của yêu cầu) và bảng đích theo khoá, read-only, với quyền người yêu cầu, tối đa 50 000
   dòng; ra `previewed` với `diff_summary` (mẫu không cột PII) và dấu vân tay hai bảng. `:submit` từ chối delete.
2. Người thứ hai duyệt; khi cửa sổ ghi mở, `writeback_exec.py` đọc lại hai bảng; lệch dấu vân tay thì huỷ, về `draft`,
   tính lại diff. Dòng của đích được chụp vào MinIO và `snapshot_ref` ghi lên yêu cầu **trước** khi chạm bảng đích.
   Một giao dịch trên nguồn: staging tạm, lô 5 000 dòng; số dòng và tổng từng cột số phải bằng bảng dẫn xuất, lệch thì
   rollback (`cancelled_mismatch`, `snapshot_ref` bỏ vì đích không đổi); rồi upsert theo khoá, không xoá; staging luôn
   bị bỏ. Kết thúc `executed`, `cancelled_mismatch` hoặc `failed`. `:undo` trả "chưa hỗ trợ" (DF-24).
3. Sự kiện được giao lại mà yêu cầu còn `executing` (worker trước dừng giữa chừng) thì phục hồi: đích còn đúng dấu vân
   tay đã duyệt thì ghi lại; đích đã chứa đủ dòng dẫn xuất (diff không còn gì) thì `executed` với
   `totals_check.recovered`; khác đi thì `failed`, giữ `snapshot_ref`, người đối chiếu. Không tự ghi lại khi không rõ.

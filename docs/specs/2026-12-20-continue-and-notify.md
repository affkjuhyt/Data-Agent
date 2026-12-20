# DF-21: `continue_and_notify` nạp tiếp và báo người phụ trách

Trạng thái: chờ duyệt

Ngày 20/12/2026. Lỗi BACKLOG DF-21.

## 1. Hiện trạng (đo trên main, 20/12)

- Job nạp có `on_schema_change`, quyết định phải làm gì khi nguồn thêm cột giữa hai lượt incremental. Có ba giá
  trị: `accept_new_columns`, `pause_and_ask` (mặc định) và `continue_and_notify`.
- Màn tạo job (`ConnectPage.tsx:848`, `JobSetupPage.tsx:68`) gọi lựa chọn thứ ba là "Nạp tiếp và báo người phụ
  trách". Route tạo nguồn (`catalog/schemas.py:157`) chỉ cho chọn `pause_and_ask` hoặc `continue_and_notify`.
- `worker_ingest/worker.py` (khoảng dòng 965–981) chỉ xét `pause_and_ask`:
  - với `pause_and_ask`, lượt rollback, job chuyển `paused`, lô đầu vào DLQ, và chủ nguồn nhận yêu cầu
    `schema_drift` (`_paused_for_new_columns`);
  - mọi giá trị khác đi tiếp như `accept_new_columns`: thêm cột, dòng cũ để NULL, ghi một phiên bản
    `additive` cho dataset.

  Vậy `continue_and_notify` nạp tiếp nhưng không báo ai. `docs/design/data.md` §3.3 có ghi điều này.
- Đã có sẵn đường báo cho chủ nguồn. worker-ingest ghi `job.failed` vào `ingest.outbox`, và
  `worker_agent/ingest_failures.py` gửi một `notify.notification` cho người phụ trách. Người phụ trách được tìm
  theo thứ tự: người tạo nguồn, rồi steward của Data Space, rồi người tạo job. Thông báo không lặp lại khi sự kiện
  được giao lại, vì nó mang `source_ref` là id của sự kiện.

## 2. Thiết kế

Mẫu: **outbox event và consumer** (ADR-06), giống hệt `job.failed`. Lượt nạp không phải chờ ai, nên dùng một thông
báo chứ không mở yêu cầu HITL.

**worker-ingest.** Ở nhánh kiểm drift, khi `on_schema == "continue_and_notify"`, bảng đã có cột và lô có cột mới,
lượt vẫn đi tiếp như `accept_new_columns`. Ngoài ra nó thêm một dòng `ingest.outbox` loại `job.columns_added`,
trong chính giao dịch của lượt:

```json
{"job_id": "…", "source_id": "…", "data_space_id": "…", "dataset_id": "…",
 "job_run_id": "…", "columns": ["discount_code", "channel"]}
```

Ghi trong giao dịch của lượt nên lượt lỗi thì không có thông báo. Như `pause_and_ask`, việc này chỉ áp cho lượt
incremental hay CDC (`cursor_mode`): lượt full vốn nạp lại cả bảng và đã ghi phiên bản `reload`.

**worker-agent.** `ingest_failures.py` đổi tên thành `ingest_notices.py`, vì giờ nó báo hai việc về job cho cùng
một người. Hai việc dùng chung hai hàm:

- `_owner(org, source_id, job)`: thứ tự tìm người phụ trách như hôm nay;
- `_tell(org, owner, space, event_id, …)`: ghi thông báo, và không ghi lần hai cho cùng một sự kiện.

`job_failed` giữ nguyên hành vi. Handler mới `columns_added` ghi một thông báo với:

- `kind = 'alert'`, `priority = 'normal'` (lỗi job dùng `high`);
- tiêu đề: `Job “<tên>”: nguồn thêm cột a, b; đã nạp tiếp`;
- nội dung: `Cột mới có giá trị từ lượt này, dòng cũ để trống. Xem lại mô tả cột và các chỉ số dùng bảng này.`;
- link: trang của nguồn, như `job.failed` đang dùng (`/data/sources/<id>`). Lúc làm sẽ kiểm route này còn đúng
  với frontend hiện tại không, và sửa cả hai nếu đã đổi.

Thiết lập thông báo của người nhận quyết định có gửi thêm sang Teams, email hay điện thoại không, như mọi thông báo
khác.

**Khác biệt cần biết.** Hôm nay `pause_and_ask` (trong worker-ingest) gửi yêu cầu cho người tạo nguồn, nếu không có
thì người tạo job, và không xét steward. Spec này không đổi nhánh đó. Nếu anh muốn hai nhánh cùng một thứ tự tìm
người, tôi sửa luôn trong lần này.

## 3. File

- `backend/services/worker_ingest/worker.py`: thêm nhánh `continue_and_notify` và hàm `_columns_added(...)`, khoảng
  15 dòng;
- `backend/services/worker_agent/ingest_failures.py` đổi tên thành `ingest_notices.py`: tách `_owner` và `_tell`,
  thêm `columns_added` và đưa vào `HANDLERS`;
- `worker_agent/main.py`: import mới; `sources()` của schema `ingest` đã lấy mọi loại trong `HANDLERS` của module
  này nên chỉ đổi tên;
- test: đổi tên `tests/integration/worker_agent/test_ingest_failures.py` thành `test_ingest_notices.py`, thêm ca
  mới, và thêm ca ở `tests/integration/worker_ingest/test_worker.py`;
- docs: `docs/design/data.md` §3.3 (bỏ câu "hiện được xử lý như…"); bảng sự kiện của `docs/design/api.md` (thêm
  `job.columns_added`); xoá dòng DF-21 trong BACKLOG.

Không cần migration: `ingest.outbox` và `notify.notification` đã có đủ cột, và `alert` là một `kind` hợp lệ.

## 4. Bất biến

- **Ghi sự kiện cùng giao dịch với dữ liệu** (ADR-06): có thông báo khi và chỉ khi lượt đã commit.
- **Báo một lần:** một sự kiện giao lại không tạo thông báo thứ hai.
- **Không chứa dữ liệu:** thông báo chỉ có tên job và tên cột, không có giá trị nào của nguồn.
- **`accept_new_columns` và `pause_and_ask` không đổi hành vi.**

## 5. Kiểm thử

- **worker-ingest** (`tests/integration/worker_ingest/test_worker.py`, cạnh
  `test_by_default_a_new_source_column_stops_writing_holds_the_rows_and_asks_the_owner`):
  - job `continue_and_notify` có lượt sau thêm cột: các dòng được ghi, dataset có phiên bản `additive`, và
    `ingest.outbox` có đúng một `job.columns_added` mang đúng tên cột;
  - cùng kịch bản với `accept_new_columns` thì không có sự kiện nào;
  - lượt không thêm cột thì không có sự kiện nào.
- **worker-agent** (`tests/integration/worker_agent/test_ingest_notices.py`):
  - người tạo nguồn nhận đúng một thông báo `alert` `normal` có tên cột, kể cả khi sự kiện được giao hai lần;
  - nguồn không ghi người tạo thì steward của Data Space nhận;
  - test hiện có của `job.failed` vẫn qua sau khi tách hàm.
- **Cổng:** `make test-related`, `make lint`, `make type`, design checklist.

## 6. Xoá gì

Câu "`continue_and_notify` hiện được xử lý như `accept_new_columns` (DF-21)" ở `data.md` §3.3, dòng DF-21 trong
BACKLOG, và tên module `ingest_failures.py` (đổi tên, không còn bản cũ). Tách hàm dùng chung nên phần tìm người và
ghi thông báo không bị chép lại.

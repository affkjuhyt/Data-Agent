# Toàn vẹn dữ liệu: tài liệu thêm lại, kiểm tra upload, writeback dở dang, index còn thiếu

Trạng thái: chờ duyệt

Ngày: 21/12/2026. Nền: main 0c2d09a70. Nguồn: đợt rà soát toàn bộ code 21/12, đợt C (dữ liệu).

## 1. Ý định

Sửa bốn chỗ mà dữ liệu bị ghi sai, bị kẹt hoặc không ghi được, và thêm bốn index mà truy vấn đang cần:

1. **Tài liệu đã xoá không thêm lại được.** Upload lại trả về id của bản đã xoá, và mở bản đó thì bị 404. Với một
   nguồn thư mục đang đồng bộ, file từng xoá xuất hiện lại sẽ vấp unique index và **làm hỏng cả lượt đồng bộ**.
2. **Kết quả kiểm tra upload bị ghi đè hoặc đã cũ.**
   - Worker đọc dòng upload mà không khoá, parse file ngay trong transaction, rồi ghi lại `status` và `validation`.
     Nếu người dùng bấm ghi trong lúc đó, `committed` bị đè thành `analyzed`. Một lần đổi mapping mới hơn cũng có
     thể bị kết quả của mapping cũ đè lên.
   - Route ghi nhận `status = mapped` ngay khi mapping vừa đổi, lúc worker chưa kiểm lại. Vì vậy nó xét ngưỡng lỗi
     5% (BR, UC-04-08 E2) trên `error_ratio` của mapping cũ.
3. **Writeback kẹt ở `executing` sau khi worker chết.** Sự kiện được giao lại (lease của đợt A) gặp `executing` thì
   bỏ qua, nên yêu cầu nằm đó mãi. `snapshot_ref` (ảnh chụp để hoàn tác) chỉ được ghi ở bước cuối, nên khi worker
   chết sau khi đã ghi vào DB khách hàng thì không còn dấu vết ảnh chụp ở đâu.
4. **Bốn khoá ngoại được truy vấn nhưng không có index:** `ingest.dlq_record(job_run_id)`,
   `document.quality_issue(document_id)`, `agent.agent_checkpoint_hit(run_id)` và `eval.eval_item(eval_set_id)`.

Đã kiểm lại và **bỏ khỏi đợt này** lỗi #7 của báo cáo (backfill trên job full thay cả bảng). Commit a8c2d651a đã
sửa: một job `full` không lấy khoảng ngày, còn `rebuild_full` không mang `cursor_from/to`.

## 2. Hiện trạng (main 0c2d09a70)

| Lỗi | Chỗ |
|---|---|
| Bước dedup của upload tìm theo `(collection_id, sha256)` mà không lọc `deleted_at`. Bảng có `UNIQUE (collection_id, sha256)` gồm cả dòng đã xoá. Hai upload cùng file chạy đồng thời thì bản sau gặp `IntegrityError` và trả 500 | [document/routes.py:636](../../backend/services/api/modules/document/routes.py), `alembic/sql/dataagent.sql` (bảng `document.document`) |
| Đồng bộ thư mục có lọc `deleted_at` khi dedup, nhưng lệnh insert vẫn vấp unique của dòng đã xoá. Cả transaction đồng bộ rollback, sự kiện chạy lại tới khi vào DLQ | [documents/sync.py:528](../../backend/services/worker_agent/documents/sync.py) |
| `_validate_upload` đọc không `FOR UPDATE`, parse file trong transaction, rồi đặt `status` khi dòng chưa `committed` theo bản đọc cũ | [worker_agent/uploads.py:307](../../backend/services/worker_agent/uploads.py) |
| `PATCH /v1/uploads/{id}` đặt `mapped` và phát `file_upload.mapped`. `_commit_upload_impl` nhận `analyzed` và `mapped` (`COMMITTABLE_UPLOAD`) nhưng không biết `error_ratio` được tính cho mapping nào | [ingest/routes.py:1840](../../backend/services/api/modules/ingest/routes.py), [ingest/routes.py:1926](../../backend/services/api/modules/ingest/routes.py) |
| Bước claim đặt `executing` rồi commit. Bước cuối chỉ ghi khi dòng còn `executing`. Sự kiện giao lại thấy khác `scheduled` thì `return`. Ảnh chụp được lưu vào MinIO trước khi ghi, nhưng chỉ ghi vào dòng ở bước cuối | [writeback_exec.py:100-162](../../backend/services/worker_agent/writeback_exec.py) |
| Thiếu bốn index. `dlq_record.job_run_id` được lọc ở [ingest/routes.py:1116](../../backend/services/api/modules/ingest/routes.py). `quality_issue.document_id` được lọc ở [worker_document/handler.py:352](../../backend/services/worker_document/handler.py) (ba chỗ). `agent_checkpoint_hit.run_id` được đếm theo trang danh sách run ở [agent/routes.py:384](../../backend/services/api/modules/agent/routes.py). `eval_item.eval_set_id` được đếm theo trang danh sách ở [eval/routes.py:155](../../backend/services/api/modules/eval/routes.py). Hai bảng sau còn là đích của FK, nên mỗi lần xoá dòng cha phải quét cả bảng | `alembic/sql/dataagent.sql` |

## 3. Thiết kế

### 3.1 Tài liệu: unique chỉ trên bản còn sống, insert idempotent (mẫu: partial unique index + Idempotent Receiver)

- **Index.** Thay `UNIQUE (collection_id, sha256)` bằng một partial unique index
  `document_collection_sha256_live_key ON document.document (collection_id, sha256) WHERE deleted_at IS NULL`.
  Quy tắc "tối đa một bản còn sống" là partial unique index, đúng quy ước của repo (CLAUDE.md §7).
- **Upload** (`upload_document`).
  - Dedup lọc thêm `deleted_at IS NULL`.
  - Lệnh insert là `INSERT … ON CONFLICT (collection_id, sha256) WHERE deleted_at IS NULL DO NOTHING RETURNING id`.
  - Nếu không có id trả về, nghĩa là một upload song song đã thắng: đọc bản đó và trả 200 kèm `Location`, như
    nhánh trùng hôm nay. Sự kiện `document.received` chỉ được thêm khi insert thắng.
- **Đồng bộ thư mục** (`documents/sync.py`) dùng cùng lệnh insert đó. Một file trùng thì bỏ qua, phần còn lại của
  lượt đồng bộ vẫn chạy.
- Bản đã xoá vẫn nằm nguyên để audit. Upload lại tạo **một tài liệu mới**, nên worker-document đọc và index lại từ
  đầu. Object trong MinIO vẫn dùng chung key theo sha, như hôm nay.

### 3.2 Kiểm tra upload ghi theo đúng đầu vào nó đã đọc (mẫu: read, compute, lock, compare-and-set)

`file_upload.validation` thêm khoá `inputs`: một dấu vân tay của những gì quyết định kết quả kiểm tra. Đó là
`column_map`, `sheet`, `header_row`, `encoding`, `decimal_sep`, `layout` và `target_dataset_id`, dạng JSON
chuẩn hoá rồi băm sha256. Một hàm `upload_inputs(row) -> str` duy nhất đặt trong `libs`, để api và worker tính
giống hệt nhau.

- **Worker** (`_validate_upload`) chạy ba bước:
  1. Transaction 1: đọc dòng, hồ sơ ingest và `inputs`, rồi đóng transaction.
  2. Đọc và kiểm tra file **ngoài transaction**, trong `asyncio.to_thread`. Việc này cũng gỡ một phần lỗi #4 của
     báo cáo: không giữ transaction và không chặn event loop trong lúc parse.
  3. Transaction 2: `SELECT … FOR UPDATE`. Chỉ ghi `validation`, `error_ratio` và `status` khi dòng chưa xoá,
     chưa `committed`, và `upload_inputs(row)` vẫn bằng dấu vân tay ở bước 1. Nếu khác, một lần đổi mapping mới
     hơn đã phát sự kiện riêng và kết quả của nó sẽ thắng, nên kết quả cũ bị bỏ.
- **Route ghi** (`_commit_upload_impl`, dòng đã được khoá) trả 409 `invalid_state` với câu "đang kiểm lại theo
  mapping mới" khi `validation.inputs` khác `upload_inputs(row)`. Khi đó ngưỡng 5% luôn xét trên kết quả của đúng
  mapping sẽ được ghi.
- Upload đang dở trước lần deploy này không có `validation.inputs`. Route coi đó là khớp, để không chặn upload
  đang dở; worker ghi `inputs` từ lần kiểm tra kế tiếp.

### 3.3 Writeback: ghi dấu ảnh chụp trước khi ghi, phục hồi khi được giao lại (mẫu: write-ahead marker + recovery)

- **Ghi dấu trước.** Ngay sau khi ảnh chụp đã vào MinIO và trước khi mở kết nối ghi vào DB khách hàng, một
  transaction ngắn ghi `snapshot_ref` vào dòng (vẫn `executing`). Sau mốc này, mọi khả năng chết giữa chừng đều còn
  ảnh chụp để hoàn tác.
- **Phục hồi.** Sự kiện được giao lại mà thấy `executing` (worker trước đã chết, vì lease chỉ hết khi heartbeat
  dừng) thì không bỏ qua nữa, mà đọc lại hai bảng (`writeback_diffs.read_both`):
  - **Bảng đích còn đúng dấu vân tay đã duyệt.** Lần ghi chưa commit, vì kết nối của worker chết làm transaction ở
    DB khách hàng rollback. Chạy lại `_execute` như lần đầu; ảnh chụp ghi đè cùng key.
  - **Diff không còn dòng nào cần ghi.** Lần ghi đã commit. Đặt `executed`, giữ `snapshot_ref`, và ghi
    `totals_check.recovered = true`.
  - **Trường hợp khác.** Bảng đã đổi do người khác hoặc ghi dở không rõ. Đặt `failed` với lý do "worker dừng giữa lúc
    ghi; đối chiếu bảng đích, ảnh chụp ở snapshot_ref", và giữ `snapshot_ref`. Không tự ghi lại.
- Cửa sổ ghi vẫn được kiểm như hôm nay (`_within`): phục hồi sau khi cửa sổ đã đóng thì `failed`.
- Nếu sự kiện bị chôn (chết 5 lần, đợt A), dòng vẫn `executing` và đã có dead letter trên
  `integration.outbox`. RUNBOOK §10b thêm một truy vấn liệt kê writeback `executing` quá một giờ.

### 3.4 Bốn index

Thêm `dlq_record (job_run_id)`, `quality_issue (document_id)`, `agent_checkpoint_hit (run_id)` và
`eval_item (eval_set_id)`, mỗi cái là một B-tree thường. Hiện các bảng còn nhỏ nên `CREATE INDEX` thường trong
migration là đủ. Không dùng `CONCURRENTLY` vì alembic chạy trong transaction.

## 4. File

| File | Đổi |
|---|---|
| `backend/alembic/versions/v3_0108_data_integrity.py` (mới) | partial unique của `document`, bốn index; idempotent (`IF NOT EXISTS`/`IF EXISTS`), có downgrade |
| `backend/alembic/sql/dataagent.sql`, `backend/schema/csdl/definitions.json`, `backend/schema/csdl/source/tab3b.md` | cùng thay đổi, sửa tay ba nơi theo bẫy PL-36 |
| `backend/services/api/modules/document/routes.py` | dedup lọc `deleted_at`, insert `ON CONFLICT DO NOTHING` |
| `backend/services/worker_agent/documents/sync.py` | cùng lệnh insert |
| `backend/libs/…/upload_inputs` (một hàm, đặt cạnh mã upload dùng chung) | dấu vân tay đầu vào |
| `backend/services/worker_agent/uploads.py` | `_validate_upload` tách hai transaction, parse trong thread, compare-and-set |
| `backend/services/api/modules/ingest/routes.py` | route ghi so `validation.inputs` |
| `backend/services/worker_agent/writeback_exec.py` | ghi `snapshot_ref` trước, nhánh phục hồi |
| `docs/design/data.md`, `docs/design/database.md`, `docs/RUNBOOK.md` §10b | quy tắc mới; spec này bị xoá khi xong |

## 5. Bất biến

- Mỗi `(collection_id, sha256)` có tối đa một tài liệu còn sống. Bản đã xoá không chặn việc thêm lại.
- Một upload chỉ được ghi (`committed`) theo kết quả kiểm tra của đúng đầu vào sẽ được ghi. Worker không bao giờ đè
  `committed`, cũng không đè kết quả của đầu vào mới hơn.
- Một writeback đã chạm vào DB khách hàng luôn có `snapshot_ref` trên dòng. Không writeback nào nằm ở `executing`
  sau khi sự kiện của nó được xử lý xong.
- Invariant 5 (OCC thay vì last-write-wins) đứng vững ở cả ba chỗ.

## 6. Test

- **Integration api.**
  - Xoá một tài liệu rồi upload lại cùng file: trả 201 với id mới, mở được, có `document.received`.
  - Hai upload cùng file chạy đồng thời (`asyncio.gather`): một cái 201, một cái 200, cùng id, một sự kiện.
  - Đổi mapping rồi ghi ngay: trả 409. Sau khi worker kiểm lại thì ghi được.
- **Integration worker_agent.**
  - Đồng bộ thư mục có file trùng một bản đã xoá: lượt đồng bộ vẫn xong, các file khác vẫn được thêm.
  - `_validate_upload` khi dòng đã `committed`, hoặc khi mapping đổi giữa hai transaction (mô phỏng bằng cách cập
    nhật dòng giữa hai bước): không ghi đè.
  - Writeback chết sau khi ghi dấu: chạy lại thì `executed`. Chết sau khi DB khách hàng đã commit: `executed` kèm
    `recovered`. Bảng bị người khác đổi: `failed`, còn `snapshot_ref`.
- **Property test (Hypothesis):** `upload_inputs` không đổi khi thứ tự khoá JSON đổi, và đổi khi bất kỳ trường nào
  trong danh sách đổi.
- **Migrate suite:** `test_structure` (đếm index nếu có) và `test_orm`. Migration chạy hai lần không lỗi.
- **Gate:** `make lint`, `make type`, `make test-related`, rồi các suite unit và integration của api, worker_agent
  và migrate.

## 7. Xoá

- Ràng buộc `UNIQUE (collection_id, sha256)`, được thay bằng partial index.
- Dòng `if row.status != "committed"` đặt `status` theo bản đọc cũ trong `_validate_upload`, được thay bằng
  compare-and-set.
- Nhánh `return` câm của `execute_requested` khi gặp `executing`, được thay bằng phục hồi.

Ước tính: khoảng +150 dòng code và +200 dòng test. Đợt này thêm hành vi mới nên không giảm một nửa số dòng được;
phần gọn lại là một lệnh insert idempotent dùng chung cho hai đường thêm tài liệu.

## 8. Cần bạn quyết (mặc định trong ngoặc)

1. Upload lại một tài liệu đã xoá: **(tạo tài liệu mới, bản cũ giữ để audit)** hay khôi phục bản cũ?
2. Writeback không xác định được đã ghi hay chưa: **(đặt `failed`, giữ `snapshot_ref`, người kiểm tra)** hay tự
   ghi lại?
3. Writeback đang kẹt `executing` trên cluster trước lần deploy này: **(tôi đếm sau khi deploy và báo bạn, không tự
   sửa dòng nào)** hay viết thêm một lệnh `make` để phục hồi chúng?

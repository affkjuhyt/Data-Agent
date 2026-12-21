# qData-mdm — Vòng đời thay đổi master & phiên bản (Master Change Request / Versioning)

Nguồn: `qdata-mdm-module-master` (change/, data/) + `qdata-mdm-module-model` (base/, materialization/),
qData-mdm v1.0.5. Đọc ngày 21/12/2026. Giấy phép Apache-2.0 kèm attribution qData — chỉ tham chiếu ý tưởng.

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Mọi thay đổi master đi qua "đơn thay đổi" maker-checker** (`MasterChangeRequestDO`: applicant/applyReason/flowInstanceId/status, không ghi thẳng) | **Lấy (ý tưởng)** | Trùng chính xác bất biến 3 + maker-checker của ta (writeback `data.md` §12, correction F11). Tốt hơn hẳn qData (ghi thẳng). Là bằng chứng mẫu đơn-duyệt-thực thi nên là chuẩn cho mọi ghi của ta. |
| **Đơn chứa `beforeData` + `proposedData` theo từng item** (`MasterChangeRequestItemDO`) | **Lấy (ý tưởng)** | Diff trước/sau ở cấp bản ghi là thứ người duyệt cần. Mẫu sạch cho màn duyệt writeback/correction. |
| **Thực thi ghi bằng worker lease-based, tách khỏi duyệt** (`MasterExecuteTaskServiceImpl.claimPending(workerId, leaseUntil)`, retry/maxRetry=3, markSuccess/markFailure) | **Lấy (ý tưởng)** | Đúng tinh thần outbox + relay (ADR-06): duyệt xong đẩy task, worker nhận lease, idempotent, retry. Ta có outbox mạnh hơn nhưng mẫu lease + nextExecuteTime đáng đối chiếu. |
| **Phiên bản master bất miễn, một "current" tại một thời điểm** (`MasterDataVersionDO`: versionSeq, snapshotData, currentFlag, generateType, đóng current cũ rồi mở current mới trong 1 giao dịch) | **Lấy (ý tưởng)** | Bản sao-bất-miễn + "chỉ một current" ↔ bất biến raw bất miễn + point-in-time `available_at` + "tối đa một active" (partial unique index) của ta. Mẫu rõ, áp được cho writeback snapshot. |
| **Phục hồi về phiên bản cũ bằng cách tạo phiên bản mới** (`restoreVersionId`, `generateType`) | **Tham chiếu** | Undo không xoá lịch sử mà ghi tiến tới — hợp "không last-write-wins". Đối chiếu nếu writeback cần rollback. |
| **OCC qua `currentVersionNo`/`targetVersionNo` khi nộp đơn** (so phiên bản hiện tại lúc nộp, phát hiện đổi giữa chừng) | **Tham chiếu** | Cùng mục tiêu If-Match/OCC của ta (bất biến 5). Họ so versionNo thay vì ETag; ta đã có OCC chuẩn — chỉ đối chiếu. |
| **Vật chất hoá mô hình = kế hoạch DDL có bước, trạng thái, xác thực, bù trừ** (`ModelDdlPlanServiceImpl`, enums `ModelPublishStage/ModelSqlStepStatus/ModelCompensationStatus/ModelValidationStage`) | **Tham chiếu** | Agent sinh DDL là "không làm" (§5.2). Nhưng mẫu "kế hoạch gồm các bước có trạng thái + xác thực + bù trừ khi lỗi" rất giống **plan DAG tĩnh** của ta (bất biến 17). Đối chiếu thiết kế plan, không lấy phần DDL. |
| **Cột hệ thống + auto-encoding sinh khi hiệu lực, không nhận giá trị nguồn** (`ModelColumnCategoryEnum.SYSTEM`, `encodingVersionId`) | **Tham chiếu** | Giống "cột kiểm toán hệ thống bơm, người không sửa" — mẫu tốt cho mọi bảng người-ghi. |
| **Thực thi ghi trực tiếp lên bảng vật lý master** (`executeMaintenance`) | **Bỏ** | Là ghi dữ liệu khách — ngoài phạm vi; writeback của ta (`data.md` §12) chặt hơn (staging, kiểm tổng cột, không xoá, chụp MinIO). |

## 1. Kiến trúc mô-đun

- **`-module-master/change/`**: quy trình thay đổi master. `MasterChangeRequestServiceImpl` (2263 dòng) lo
  validate (`validateMaintenance`/`validateBatch`), nộp (`submitSingle`/`submitBatch`), rút
  (`withdrawMyRequest`), nộp lại (`reapplyMyRequest`), và các màn duyệt (`getApprovalPage`/`getApprovalDetail`,
  trạng thái duyệt 0–4). `MasterExecuteTaskServiceImpl` là **động cơ thực thi** tách riêng.
- **`-module-master/data/`**: `MasterDataVersionServiceImpl` quản phiên bản bất miễn mỗi bản ghi master.
- **`-module-model/base/`**: vòng đời *định nghĩa* mô hình: `ModelBaseServiceImpl` (model + column + version) và
  `ModelDdlPlanServiceImpl` (2007 dòng) dựng/kiểm/chạy/bù kế hoạch DDL khi phát hành.
- **`-module-model/encoding/`**: quy tắc sinh mã nghiệp vụ có phiên bản (`ModelEncoding*`, `sequence`).

Phân tách cốt lõi: **định nghĩa (model/column/version/ddl-plan)** ≠ **dữ liệu (change-request/execute/version)**.
Đơn thay đổi được duyệt (đồng bộ) rồi *thực thi ghi được đẩy cho worker bất đồng bộ* — người duyệt không chờ ghi.

## 2. Mô hình dữ liệu (DO chính)

- **`MASTER_CHANGE_REQUEST` (`MasterChangeRequestDO`)**: `requestNo`, `modelId`+`modelVersionId`, `executionId`
  (UUID idempotency), `sourceRequestId` (đơn gốc khi nộp lại), `changeType` (`CREATE`/`UPDATE`/`STATUS_CHANGE`/
  `BATCH_IMPORT`), `changeSource` (`MANUAL`/ từ merge), `applicantId`+`applyReason`, `flowInstanceId` (phiên duyệt),
  `status` (duyệt: 0–4), `executeStatus`, `itemCount`/`successItemCount`/`failItemCount`, `submitTime`/`finishTime`.
- **`MASTER_CHANGE_REQUEST_ITEM` (`MasterChangeRequestItemDO`)**: mỗi bản ghi trong đơn — `beforeData`,
  `proposedData`, `beforeStatus`→`targetStatus`, `currentVersionId`+`currentVersionNo` (chụp lúc nộp, để OCC),
  `targetVersionNo`, `resultMasterRecordId`+`resultVersionId`, `executeStatus`/`executeMessage`.
- **`MASTER_EXECUTE_TASK` (`MasterExecuteTaskDO`)**: một đơn → một task; `taskStatus`, `totalCount/success/fail`,
  `retryCount`/`maxRetryCount`(=3), `nextExecuteTime`, `workerId`+`leaseUntil` (lease chống hai worker), `errorMessage`.
- **`MASTER_DATA_VERSION` (`MasterDataVersionDO`)**: phiên bản bất miễn của một bản ghi master —
  `masterRecordId`, `versionSeq` (tăng), `versionNo`, `snapshotData` (JSON toàn bản ghi), `generateType`
  (create/update/status/restore), `changeId` (đơn sinh ra nó), `restoreVersionId`, `currentFlag` ("1" = hiện hành),
  `generateTime`. Có đầy đủ metadata truy nguyên (`operatorName`, `requestNo`, `changeType`).
- Mô-đun model: `ModelBaseDO`/`ModelColumnDO`/`ModelVersionDO` + `ModelMaterializedTableDO`/`ColumnDO` (bảng thật
  đã phát hành). Enums materialization: `ModelPublishStatus/Stage/ChangeStatus`, `ModelSqlStepStatus`,
  `ModelDdlTransactionStatus`, `ModelCompensationStatus`, `ModelValidationStage`, `ModelVerificationType/Status`,
  `ModelSchemaChangeKind`, `ModelTableRole`, `ModelSystemField`.

## 3. Luồng/logic chính

### 3.1 Nộp đơn thay đổi (`submitSingle`/`submitBatch`)
1. Validate: `validateMaintenance`/`validateBatch` kiểm cột, khoá nghiệp vụ, trùng, trạng thái.
2. Dựng `proposedData` (merge `before` + `values`, bơm mặc định khi `CREATE`, parent cho model CATEGORY), chụp
   `currentVersionNo` của các bản ghi (`submissionCurrentVersions` → `dataVersionService.getCurrentVersionNumbers`).
3. Insert request + items trong một `TransactionTemplate`. **Bản này tạm miễn duyệt tay**: `status="1"` (coi như
   đã duyệt) ngay khi落库 — nhưng toàn bộ khung duyệt (flowInstanceId, màn duyệt, trạng thái 0–4) đã dựng sẵn.
4. `executeTaskService.createPendingTask(requestId)` — tạo task chờ; ghi *chính thức* do worker làm sau.

### 3.2 Worker thực thi (`MasterExecuteTaskServiceImpl.executeTask`)
1. `claimPending(taskId, workerId, leaseUntil=+5 phút)` — chỉ một worker giành được (update có điều kiện trả 1).
2. `executeMaintenance`: kiểm model version khớp (`request.modelVersionId`), với mỗi item ghi bản ghi master
   thật rồi **sinh phiên bản**: `selectMaxVersionSeq+1`, `selectCurrentVersionIds` (nếu >1 → lỗi "nhiều current"),
   **đóng mọi current cũ** (`currentFlag`→"0") rồi **insert version mới** `currentFlag="1"` với `snapshotData`.
   Ghi `changeId`, cập nhật item `resultVersionId`/`targetVersionNo`.
3. `markSuccess`/`markFailure` (giao dịch riêng): lỗi tăng `retryCount`, đặt `nextExecuteTime`; quá `maxRetryCount`
   thành thất bại hẳn. Một số lỗi đánh dấu "pending confirmation" để người xử lý.

### 3.3 Phát hành định nghĩa mô hình (`ModelDdlPlanServiceImpl`)
Khi phát hành model, dựng **kế hoạch DDL** gồm các bước (`ModelSqlStepStatus`), chạy trong giao dịch DDL
(`ModelDdlTransactionStatus`), có giai đoạn **xác thực** (`ModelValidationStage`/`ModelVerificationType`) và
**bù trừ** (`ModelCompensationStatus`) khi hỏng — tức "plan có trạng thái + rollback", không phải chạy SQL mù.
`ModelPublishStage` chia phát hành thành các chặng rõ ràng.

## 4. Ánh xạ sang Data-Agent

- **Maker-checker + đơn thay đổi có diff before/proposed** ↔ writeback (`data.md` §12) và correction gate (F11,
  `correction_gate.py`). qData-mdm tuy "tạm miễn duyệt tay" nhưng khung của họ khớp mô hình của ta; ta đã bắt
  buộc người thứ hai duyệt (BR-119). Lấy *mẫu item-level diff* cho màn duyệt. Kích cỡ: khớp cấu trúc proposal
  hiện có, chủ yếu là UI/response.
- **Worker lease + idempotency key (`executionId`) + retry/nextExecuteTime** ↔ outbox relay của ta
  (`worker_agent/events.py`). Đối chiếu: ta claim outbox row thay vì lease time; mẫu lease dùng cho job ngoài
  giao dịch đáng tham khảo cho writeback-exec.
- **Phiên bản bất miễn + một current + restore-tiến-tới** ↔ bất biến raw bất miễn, point-in-time `available_at`,
  OCC (không last-write-wins), và partial unique index "tối đa một active" (CLAUDE.md §7). Mẫu
  "đóng current cũ + mở current mới trong 1 giao dịch, lỗi nếu >1 current" là cách thực thi rõ ràng bất biến đó —
  áp được cho snapshot writeback. Kích cỡ: ~1 bảng version + 1 partial unique index + logic đóng/mở.
- **Kế hoạch DDL có bước/trạng thái/xác thực/bù trừ** ↔ **plan DAG tĩnh** (bất biến 17) và hợp đồng đầu ra trước
  khi chạy (F5/AGC-07). Dù ta không sinh DDL, mẫu "plan là dữ liệu có trạng thái từng bước, validate trước, bù
  khi lỗi" củng cố thiết kế plan của ta. Chỉ lấy khung, bỏ phần DDL.
- **Thực thi ghi lên bảng master** nằm ngoài phạm vi (§5.2); writeback của ta đã chặt hơn.

## 5. Rủi ro & giới hạn (ghi để không lặp lại)

- **"Bản này miễn duyệt tay" (`status="1"` khi nộp)**: khung maker-checker có nhưng bước duyệt người bị tắt trong
  v1.0.5 — tức mặc định *không có người duyệt thật*. Ta KHÔNG được lùi về đây: bất biến 3 + BR-119 bắt buộc người quyết.
- **OCC theo `versionNo` chụp lúc nộp**: cửa sổ giữa "chụp" và "worker ghi" vẫn có; cần kiểm lại version ngay
  trước khi ghi (họ có `selectCurrentVersionIds` kiểm ">1 current" nhưng không chắc chặn mọi ghi đè). Ta dùng
  If-Match/OCC chuẩn, đừng dựa versionNo lỏng.
- **Lease theo thời gian (5 phút)**: worker treo quá lease có thể bị worker khác giành → double-write nếu ghi
  không idempotent. `executionId` giúp nhưng phải thực sự idempotent ở tầng ghi.
- **Thực thi ghi thẳng bảng vật lý, không staging/kiểm tổng cột/chụp**: thua writeback của ta; đừng bắt chước phần này.
- **`ModelDdlPlanServiceImpl` 2007 dòng**: phức tạp cao cho một tác vụ "sinh DDL" ta vốn không làm — chỉ đọc để
  lấy *mẫu plan*, không nhân bản độ phức tạp.

## Kết luận

Phần thay đổi master của qData-mdm cho thấy một **khung maker-checker + phiên bản bất miễn + worker thực thi
bất đồng bộ** đúng hướng Data-Agent muốn cho writeback/correction: đơn có diff before/proposed, duyệt tách khỏi
ghi, ghi bằng worker lease idempotent có retry, và mỗi lần ghi sinh một phiên bản bất miễn với đúng một "current".
Vật chất hoá mô hình là một "plan DDL có bước/trạng thái/xác thực/bù trừ" — soi chiếu tốt cho plan DAG tĩnh của
ta dù ta không sinh DDL. Hạn chế lớn nhất là v1.0.5 **tắt bước duyệt người** (`status="1"` khi nộp) và ghi thẳng
bảng vật lý không staging — hai điều ta tuyệt đối không lùi về (bất biến 3, BR-119; writeback §12 chặt hơn). Lấy ý
tưởng, không lấy mã/SQL/thương hiệu (giấy phép).

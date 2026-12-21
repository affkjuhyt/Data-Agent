# qData-mdm — Nạp dữ liệu & Phân phối (Ingest / Distribution + Data Service API)

Nguồn: `qdata-mdm-module-ingest` + `qdata-mdm-module-dist`, qData-mdm v1.0.5. Đọc ngày 21/12/2026.
Giấy phép Apache-2.0 kèm attribution qData — chỉ tham chiếu ý tưởng/thiết kế.

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Nguồn có điểm tin cậy** (`IngestSourceDO.trustScore`) truyền suốt tới gộp/survivorship | **Lấy (ý tưởng)** | Là mảnh ghép cho nhãn tin cậy + provenance (PRODUCT.md §3). "Độ tin cậy gắn ở nguồn, chảy vào quyết định" là mẫu gọn, không đụng ghi dữ liệu khách. |
| **Nạp tăng dần theo cursor/watermark** (`IngestTaskDbConfigDO.incrementField`/`currentIncrementValue`; instance `cursorBefore`/`cursorAfter`) | **Tham chiếu** | Ingest của ta (`worker_ingest`) đã có; đối chiếu mẫu "lưu con trỏ trước/sau mỗi lần chạy" để chạy lại an toàn. Không lấy mã. |
| **Một lần chạy đang hoạt động duy nhất + heartbeat** (`IngestTaskDO.activeRunId`/`runHeartbeatTime`) | **Lấy (ý tưởng)** | Chống chạy chồng (giống "tối đa một active" của ta). Heartbeat phát hiện run chết — mẫu tốt cho mọi job dài. |
| **Chiến lược lỗi/null khai báo** (`errorStrategy`/`nullStrategy`, retry/interval) | **Tham chiếu** | "Gặp lỗi/null thì làm gì" là tham số cấu hình, không hardcode. Đối chiếu cho ingest/writeback của ta (P04: cột mới = DLQ+HITL). |
| **Instance + log theo dòng thời gian cho mỗi lần chạy** (`IngestTaskInstance(Log)DO`, `DistTaskInstance(Log)DO`, `eventSeq`/`stage`/`logLevel`) | **Lấy (ý tưởng)** | Tách "cấu hình tác vụ / lần chạy / log từng bước" là mẫu quan sát sạch — dùng lại cho run của report/monitor/ingest của ta. |
| **Data Service: xuất bản *API đọc* trên một mô hình, có field queryable/output + log gọi + ủy quyền** (`DistServiceDO`, `DistServiceFieldDO.queryableFlag`/`outputFlag`, `DistServiceCallLogDO` với authorizationId/subjectType/traceId) | **Lấy (ý tưởng)** | Đây là phần *đọc* hiếm hoi trùng hướng ta. "Published read API + kiểm soát cột được hỏi/được trả theo subject + nhật ký gọi có trace" rất gần cổng dữ liệu + RLS/CLS + receipt của ta. |
| **Phân phối đẩy (push) ra hệ đích qua HTTP + mapping cột + filter + retry** (`DistTaskDO`/`DistTaskFieldMappingDO`/`DistTaskFilterDO`) | **Tham chiếu (có điều kiện)** | Distribution "bán/đẩy dữ liệu ra ngoài" ta đã loại ([D8] Publisher). Chỉ đối chiếu mẫu mapping+filter+instance+log nếu mở outbound sau này. |
| **`datasourceConfig` lưu JSON cấu hình kết nối (gồm thông tin đăng nhập?)** trong bảng (`IngestDatasourceDO`) | **Bỏ** | Bí mật kết nối phải ở OpenBao (CLAUDE.md §6), không nằm trong bảng/cột. Ta không lùi về đây. |

## 1. Kiến trúc mô-đun

- **`-module-ingest`**: đưa dữ liệu *vào* mô hình master. `IngestSource` (nguồn logic, có `trustScore`) ↔
  `IngestDatasource` (kết nối vật lý: DB/API/FILE) qua bảng quan hệ `IngestSourceDatasourceRel`.
  `IngestTask` cấu hình một luồng nạp (`type` DB/API/FILE, `ingestMode`, `triggerType`+`cron`), ba cấu hình
  con tách bảng (`IngestTaskDbConfig`/`ApiConfig`/`FileConfig`), và `IngestTaskFieldMapping` (nguồn→cột đích,
  `uniqueKeyFlag`, `transformType`/`transformConfig`). Thực thi tách thành
  `IngestTaskSubmit/Read/Execute/ScheduleServiceImpl`; mỗi lần chạy là `IngestTaskInstance` + `...Log`.
- **`-module-dist`**: đưa dữ liệu master *ra ngoài*, hai kiểu:
  - **Push (`DistTask`)**: chủ động đẩy tới `DistTargetSystem` qua HTTP; có `DistTaskFieldMapping`,
    `DistTaskFilter` (operator + value), `dataMode` (toàn bộ/tăng dần), retry, `successCondition`, instance+log.
  - **Service (`DistService`)**: **xuất bản một API đọc** trên mô hình (`servicePath`, `httpMethod`, `apiType`,
    `publishStatus`), khai từng cột `DistServiceField` là `queryableFlag` (được dùng làm điều kiện) và/hoặc
    `outputFlag` (được trả về), có `fieldAlias`/`exampleValue`; mọi lời gọi ghi `DistServiceCallLog`.

Mẫu chung xuyên suốt cả hai mô-đun: **"định nghĩa (source/task/service) — lần chạy (instance) — log từng dòng/bước"**
và tách bảng cấu hình theo loại (DB/API/FILE) thay vì nhồi một bảng rộng.

## 2. Mô hình dữ liệu (DO chính)

- **`IngestSourceDO`**: `code`/`name`, `responsibleUserId`, **`trustScore`** (điểm tin cậy nguồn, số nguyên),
  `validFlag`. Nguồn *logic* (vd "CRM", "ERP") tách khỏi kết nối vật lý.
- **`IngestDatasourceDO`**: `datasourceType`, `datasourceConfig` (JSON), `ip`/`port`, thống kê
  `listCount`/`syncCount`/`dataSize`.
- **`IngestTaskDO`**: `type`, `ingestMode`, `triggerType`/`cronExpression`, **`activeRunId`+`runHeartbeatTime`**
  (một run sống tại một thời điểm), `status`/`schedulerStatus`, `errorStrategy`/`nullStrategy`,
  `retryCount`/`retryIntervalSeconds`.
- **`IngestTaskDbConfigDO`**: `datasourceId`, `sourceSchema`/`sourceObject`, **`incrementField`**,
  `initialIncrementValue`/`currentIncrementValue` (watermark cho nạp tăng dần).
- **`IngestTaskFieldMappingDO`**: `sourceFieldName`/`Type`→`targetFieldId`, `uniqueKeyFlag`+`uniqueKeyOrder`
  (khoá nghiệp vụ để upsert), `transformType`/`transformConfig`.
- **`IngestTaskInstanceDO`**: `batchNo`, `status`, đếm total/success/failure/skip, **`cursorBefore`/`cursorAfter`**.
- **`DistServiceDO`** + **`DistServiceFieldDO`** (`queryableFlag`/`outputFlag`/`fieldAlias`) +
  **`DistServiceCallLogDO`**: `authorizationId`/`authorizationNo`/`subjectType`/`subjectId`,
  `callerSystem`/`callerIp`, `requestPath`/`requestMethod`/`requestSummary`, `httpStatusCode`/`callResult`,
  `responseDataCount`, `durationMs`, `requestId`/`traceId`. Nhật ký gọi API đọc rất đầy đủ.
- **`DistTaskDO`**/`DistTaskFieldMappingDO`/`DistTaskFilterDO`/`DistTaskInstance(Log)DO`: đẩy push có mapping +
  filter + ủy quyền (`authType`/`authConfig`) + retry.

## 3. Luồng/logic chính

### 3.1 Nạp (ingest)
Lịch (`IngestTaskScheduleServiceImpl`, cron) hoặc tay kích một run; `activeRunId` chặn chạy chồng, `runHeartbeatTime`
báo sống. `IngestTaskReadServiceImpl` đọc theo loại nguồn: DB dùng `incrementField > currentIncrementValue`
(tăng dần theo watermark), API theo cấu hình header/param, FILE theo file tải lên. `IngestTaskExecuteServiceImpl`
ánh xạ cột (`FieldMapping`), áp `transformType`, upsert theo `uniqueKeyFlag`, áp `nullStrategy`/`errorStrategy`
khi gặp null/lỗi; kết thúc ghi `cursorAfter` + đếm + log theo `eventSeq`/`stage`.

### 3.2 Phân phối push (dist task)
`DistTaskInstanceServiceImpl` lấy bản ghi master theo `dataMode` (toàn bộ/tăng dần từ `incrementalStartTime`) +
`DistTaskFilter`, ánh xạ sang `targetFieldName`, gói body theo `requestBodyMode`, gọi `apiUrl` với
`authType`/`authConfig`, đánh giá `successCondition`; mỗi dòng ghi `DistTaskInstanceLog`
(`distributeStatus`/`responseCode`/`failReason`/`retryCount`).

### 3.3 Dịch vụ dữ liệu đọc (dist service)
`DistServiceServiceImpl` + `DistServiceRuntimeServiceImpl`: publish một endpoint (`servicePath`) cho phép hệ ngoài
*truy vấn* mô hình master. Chỉ cột `queryableFlag` được dùng làm điều kiện, chỉ cột `outputFlag` được trả — tức
**kiểm soát cột ở mức dịch vụ (CLS)**. Mỗi lời gọi được ủy quyền (`authorizationId` liên kết `-module-auth`,
`subjectType`/`subjectId`) và ghi `DistServiceCallLog` đầy đủ trace.

## 4. Ánh xạ sang Data-Agent

- **`trustScore` theo nguồn** ↔ nhãn tin cậy + provenance. Nếu ta muốn xếp hạng độ tin cậy nguồn (feed receipt,
  hoặc tie-break khi nhiều nguồn), mẫu "điểm ở nguồn → chảy vào quyết định" (xem `merge-golden-record.md` §3.2)
  là cách rẻ. Kích cỡ: 1 cột trên bảng source + truyền vào ngữ cảnh.
- **Watermark + một-run-sống + heartbeat + chiến lược lỗi/null** ↔ `worker_ingest` của ta. Đối chiếu để đảm bảo
  chạy lại idempotent và không chồng run; `nullStrategy`/`errorStrategy` khai báo khớp P04 (cột mới = DLQ+HITL).
- **Data Service (published read API + queryable/output per field + call log có trace)** ↔ đây là phần **gần nhất
  với Data-Agent** trong toàn qData-mdm: ta là nền *đọc*, và một "cổng dữ liệu đọc có kiểm soát cột theo subject +
  nhật ký gọi" chính là CLS + RLS + receipt/audit. Mẫu `queryableFlag`/`outputFlag` tách rõ "được lọc theo" vs
  "được trả về" đáng đối chiếu với cách ta phơi cột cho agent và cho câu trả lời. `DistServiceCallLog` với
  `authorizationId`/`subjectType`/`traceId`/`durationMs` là mẫu audit đáng tham khảo cho log truy cập của ta.
- **Push distribution** nằm trong vùng đã loại ([D8] Publisher); chỉ giữ mẫu mapping+filter+instance+log làm đối
  chứng nếu sau này mở outbound/webhook.

## 5. Rủi ro & giới hạn (ghi để không lặp lại)

- **`datasourceConfig` JSON trong bảng**: nếu chứa mật khẩu/kết nối thì sai — bí mật phải ở OpenBao (CLAUDE.md §6).
  Ta không được lưu credential trong cột.
- **Watermark một trường (`incrementField`)**: chỉ đúng khi trường tăng đơn điệu, không bắt được bản ghi sửa lùi
  thời gian hoặc xoá; cần CDC/log thực sự cho chính xác. Đối chiếu khi ta làm nạp tăng dần.
- **Lease/heartbeat bằng thời gian**: run chết trong cửa sổ heartbeat vẫn bị coi là sống; cần ngưỡng + dọn rác run treo.
- **Push nuốt lỗi theo dòng**: mẫu dist-push ghi `failReason` nhưng không hàng đợi bền như outbox — nếu ta từng
  làm outbound, dùng outbox, không publish trực tiếp (bài học từ qData push).
- **Ủy quyền dịch vụ dựa `-module-auth` riêng của qData**: ta đã có Keycloak + mô hình quyền A2; chỉ lấy *ý tưởng*
  CLS theo field + call log, không lấy cơ chế auth của họ.

## Kết luận

Ingest và distribution của qData-mdm theo một khuôn nhất quán: *định nghĩa → lần chạy (instance) → log từng
bước*, tách cấu hình theo loại nguồn (DB/API/FILE), nạp tăng dần theo watermark với một-run-sống + heartbeat +
chiến lược lỗi/null khai báo. Điểm giá trị nhất cho Data-Agent là hai thứ *đọc*: **điểm tin cậy theo nguồn**
(nuôi nhãn trust/provenance) và **Data Service** — một API đọc xuất bản trên mô hình với kiểm soát cột
queryable/output theo subject và nhật ký gọi có trace, rất gần CLS/RLS/receipt của ta. Phần push distribution
thuộc vùng đã loại ([D8]); lưu credential trong cột và watermark một-trường là mức ta không lùi về. Lấy ý tưởng,
không lấy mã/SQL/thương hiệu qData (giấy phép).

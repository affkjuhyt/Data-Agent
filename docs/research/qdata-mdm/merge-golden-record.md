# qData-mdm — Gộp trùng & bản ghi vàng (Merge / Golden Record)

Nguồn: `qdata-mdm-module-merge` + `qdata-mdm-module-rule` (RULE_MATCH, RULE_SURVIVOR), qData-mdm v1.0.5
(Java 17 / Spring Boot + MyBatis-Plus), tác giả `chentangwen`, `@date 2026-09-22`. Đọc ngày 21/12/2026.
Giấy phép Apache-2.0 kèm điều khoản attribution qData — chỉ tham chiếu ý tưởng/thiết kế, **không** bê mã/SQL/thương hiệu.

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Toàn bộ năng lực gộp bản ghi vàng (entity resolution + survivorship + ghi master)** | **Bỏ / Ngoài phạm vi** | Data-Agent là nền *phân tích đọc*; "agent ghi dữ liệu khách hoặc DDL" là "không làm" (PRODUCT.md §5.2). Gộp master tạo bản ghi mới ghi vào kho — khác bản chất. Không bê vào core. |
| **Matching engine:규칙 compile → so khớp cặp → gom cụm bằng union-find** (`MergeMatchEngine.cluster`, liên thông A~B, B~C ⇒ cùng cụm) | **Lấy (ý tưởng)** | Thuật toán gọn, dễ kiểm chứng (property test được). Hữu ích *nếu* ta cần khử trùng thực thể trong một lớp catalog/metadata, hoặc gợi ý "các câu hỏi/metric trùng nhau". Không liên quan ghi dữ liệu khách. |
| **Survivorship rules khai báo** (`RuleSurvivorDO` + `MergeValueDecider`: `SOURCE_PRIORITY`, `CREDIBILITY_PRIORITY`, `LATEST_VALUE`, `NON_EMPTY_PRIORITY`; hoà → conflict → người quyết) | **Lấy (ý tưởng)** | Mẫu "quy tắc xác định thắng, không xác định thì đánh dấu xung đột cho người" đúng tinh thần bất biến 3 (LLM/quy tắc đề xuất, người quyết). Dùng được cho writeback khi nhiều nguồn chọi nhau, và cho "độ tin cậy nguồn" của nhãn trust. |
| **Trust score theo nguồn chảy vào quyết định giá trị** (`IngestSourceDO.trustScore` → `MergeValueInputBO.trust` → `CREDIBILITY_PRIORITY`) | **Lấy (ý tưởng)** | Ta đã có nhãn tin cậy trên câu trả lời; "điểm tin cậy theo nguồn dữ liệu" là mảnh ghép tự nhiên cho receipt và cho `available_at`/provenance. |
| **Snapshot bất biến của mọi yếu tố đầu vào** (task config, rule, source data, survivor rule — `instance.*Snapshot`, `MergeRecordDO.survivorRuleSnapshot`, `matchDetail.ruleSnapshot`) | **Lấy (ý tưởng)** | "Cố định mọi thứ đã dùng để ra kết quả, để truy nguyên" = chính là receipt + point-in-time của ta. Mẫu rõ ràng, đáng đối chiếu với `answer`/`receipt`. |
| **recommendedValue vs finalValue + conflictFlag/resolvedFlag + valueSourceType** (`MergePendingMasterFieldDO`) | **Tham chiếu** | Tách "máy gợi ý" khỏi "giá trị chốt", ghi rõ nguồn gốc từng ô (survivor/fallback/manual/auto-code). Mẫu minh bạch cho bất kỳ ô người-ghi-đè; soi chiếu writeback. |
| **Vòng đời pending 10 trạng thái có kiểm chất lượng chèn giữa** (`MergeCodes.PENDING_*`: wait_confirm→wait_quality→quality_fail/wait_submit→approving→rejected/effective) | **Tham chiếu** | Máy trạng thái chi tiết, cổng chất lượng *trước* khi nộp duyệt. Đối chiếu khi thiết kế vòng đời writeback/correction. |
| **Khoá theo thứ tự id để nối tiếp hoá** (`validateSources` khoá source theo thứ tự `TreeSet`, tránh deadlock ngược) | **Tham chiếu** | Kỹ thuật chống deadlock khi khoá nhiều dòng — áp dụng ở mọi nơi ta `FOR UPDATE` nhiều aggregate. |
| **So khớp mờ bằng Levenshtein tự cài, cắt 128 ký tự** (`MergeMatchEngine.similarity`) | **Bỏ** | Tự cài thuật toán chuỗi khi có thư viện mở tốt hơn (rapidfuzz…) đi ngược "ưu tiên thư viện mở" (engineering-rules). Nếu cần fuzzy, dùng lib, không tự viết. |

## 1. Kiến trúc mô-đun

Ba mô-đun phối hợp quanh một mô hình dữ liệu chủ (`modelId` + `modelVersionId`):

- **`-module-rule`** giữ **cấu hình quy tắc** (không chạy): `RULE_MATCH` (quy tắc so khớp để tìm trùng),
  `RULE_SURVIVOR` (quy tắc chọn giá trị sống sót), `RULE_QUALITY` (xem `quality-and-rules.md`). Mỗi quy tắc là
  `ruleType` + `ruleConfig` (JSON) + `modelFieldId` (cột áp dụng) + `priority` + `validFlag`.
- **`-module-merge`** là **động cơ + quy trình**: phát hiện trùng (`detect/`), quản lý kết quả chờ
  (`manage/`), phức hợp复核 (`review/`), chất lượng (`quality/`). Lõi tính toán nằm ở `support/`
  (`MergeMatchEngine`, `MergeMatchStrategyRegistry`, `MergeValueDecider`, `MergeResultFactory`,
  `MergeQualityChecker`) — toàn hàm tĩnh thuần/không trạng thái, tách khỏi service có giao dịch.
- Dữ liệu nguồn nằm ở bảng vật lý ngoài, đọc qua `IMergeSourceTableService` (`lock`, `transition` trạng thái
  governance: `PENDING`→`PROCESSING`→`MERGED`).

Mẫu đáng chú ý: **tính toán nặng chạy ngoài giao dịch, chỉ ghi kết quả trong giao dịch mới** (`run()` của
`MergeDetectExecuteServiceImpl`): tạo instance trong giao dịch người gọi → `registerSynchronization.afterCommit`
mới đẩy sang `Executor` → so khớp ngoài giao dịch → mở `PROPAGATION_REQUIRES_NEW` để lưu nhóm. Lỗi thì lưu
terminal "failed" bằng giao dịch riêng, giữ nguyên instance + snapshot để truy nguyên.

## 2. Mô hình dữ liệu (DO chính)

- **`RULE_MATCH` (`RuleMatchDO`)**: `ruleType` (`EXACT`/`FUZZY`/`WEIGHTED`/`STD_EXACT`), `ruleConfig` JSON
  (`fieldList[{modelFieldId, matchMethod, weight, fieldThreshold}]`, `finalThreshold`, `similarityThreshold`,
  `standardOptions`), `priority`, `ruleScore`, `modelId`+`modelVersion`. `ruleConfig` được **compile** sang
  `MergeCompiledRuleBO` (validate chặt: thiếu field/sai kiểu → `ServiceException`).
- **`RULE_SURVIVOR` (`RuleSurvivorDO`)**: `ruleType` (`SOURCE_PRIORITY`/`CREDIBILITY_PRIORITY`/`LATEST_VALUE`/
  `NON_EMPTY_PRIORITY`), `ruleConfig` (vd `sourcePriorityList`), `modelFieldId` (nhiều cột, phẩy ngăn).
- **`MERGE_DUPLICATE_TASK` / `_INSTANCE`**: cấu hình tác vụ phát hiện trùng và mỗi lần chạy; instance giữ
  `taskConfigSnapshot`, `matchRuleSnapshot`, `sourceDataSnapshot`, `sourceSnapshotTime`, đếm
  `sourceCount/groupCount/singleCount/historySourceCount`.
- **`MERGE_CANDIDATE_GROUP` (`MergeCandidateGroupDO`)**: nhóm ứng viên; `type` (candidate/single), `status`
  (wait/review/suspend/confirmed/split/single), `maxMatchScore`, `parentGroupId` (dấu vết khi tách nhóm).
- **`MERGE_CANDIDATE_GROUP_MEMBER`**: thành viên; `memberRole` (target = cần trị, history = chỉ tham chiếu/so),
  `joinType` (auto/manual), `sourceRecordId`+`sourceVersionId`.
- **`MERGE_CANDIDATE_MATCH_DETAIL` (`MergeCandidateMatchDetailDO`)**: mỗi cạnh命中 giữa hai thành viên —
  `matchRuleId`, `matchScore`, `matchFields`, `matchReason`, `ruleSnapshot`. Lưu *vì sao* hai bản ghi bị coi là trùng.
- **`MERGE_RECORD` (`MergeRecordDO`)**: một lần sinh kết quả gộp; `processType` (single/multi),
  `survivorRuleSnapshot`, `recommendationData` (JSON cột→giá trị gợi ý).
- **`MERGE_PENDING_MASTER` (`MergePendingMasterDO`)**: bản ghi vàng *chờ xác nhận*; `status` (10 trạng thái),
  `resultData`, `resultVersionNo`, `qualityStatus`, `qualityLogId`, `flowInstanceId` (duyệt), `confirmerId`+`confirmTime`.
- **`MERGE_PENDING_MASTER_FIELD` (`MergePendingMasterFieldDO`)**: từng ô — `recommendedValue`, `finalValue`,
  `valueSourceType` (single/survivor/fallback/pick_source/manual/auto_code), `sourceVersionId`, `survivorRuleId`,
  `conflictFlag`, `resolvedFlag`, `manualOverrideFlag`.

## 3. Luồng/logic chính

### 3.1 Phát hiện trùng (`MergeDetectExecuteServiceImpl` + `MergeMatchEngine`)
1. `scopeService.prepareDetection` cố định phạm vi: model version, danh sách rule, cột, và **snapshot từng dòng
   nguồn** (target = dòng cần trị, history = dòng đã là master để so). Bỏ qua dòng không parse được (đếm `skippedCount`).
2. `compile()` đổi `ruleConfig` JSON thành `MergeCompiledRuleBO` (ánh xạ `modelFieldId`→`columnCode`, validate
   method/weight/threshold theo `ruleType`).
3. `MergeMatchEngine.cluster()`: so khớp **mọi cặp** (O(n²)), mỗi cặp chạy tất cả rule qua
   `MergeMatchStrategyRegistry.get(type).match(...)`; cặp命中 tạo một cạnh (`MergeMatchEdgeBO` gồm score, fields,
   reason, snapshot). Dùng **union-find** gom các dòng liên thông thành cụm; dòng không命中 thành "nhóm đơn".
   Giá trị rỗng không tham gia so bằng (tránh "rỗng khớp rỗng").
4. `saveGroups()`: chỉ lưu cụm chứa ≥1 target. Nhóm đơn (1 target) → đi thẳng `MergeResultFactory.create(... single)`
   vào quản lý gộp; cụm nhiều → trạng thái `review` chờ người复核. Chuyển governance source `PENDING→PROCESSING`.

### 3.2 Chọn giá trị sống sót (`MergeValueDecider.decide`)
Với mỗi cột, gom các giá trị khác rỗng theo *giá trị*. Nếu chỉ 1 giá trị phân biệt → chốt luôn. Nhiều giá trị →
duyệt survivor rule áp dụng cho cột theo thứ tự:
- **`SOURCE_PRIORITY`**: duyệt `sourcePriorityList`, lấy nguồn hạng cao nhất mà *chỉ có một* giá trị.
- **`CREDIBILITY_PRIORITY`**: chọn giá trị có `trust` (điểm tin cậy nguồn) cao nhất; **hoà thì bỏ qua** (null).
- **`LATEST_VALUE`**: giá trị có `receiveTime` mới nhất; hoà thì bỏ qua.
- **`NON_EMPTY_PRIORITY`**: chỉ quyết khi còn đúng một giá trị khác rỗng.

Mọi rule hoà/không áp được → `MergeValueDecisionBO.conflict = true` → ô để **trống `finalValue`**, cắm cờ
`conflictFlag`, chờ người chọn/nhập tay. Cột hệ thống và cột auto-code **không lấy giá trị nguồn** (sinh khi
chính thức hiệu lực). Mọi quyết định ghi kèm `survivorRuleId` + `sourceVersionId` để truy nguyên.

### 3.3 Cổng chất lượng rồi mới nộp duyệt
`MergeManageQualityServiceImpl.check` chạy `RULE_QUALITY` trên `finalValue` của bản ghi vàng (xem
`quality-and-rules.md`): pass → `PENDING_WAIT_SUBMIT`, fail → `PENDING_QUALITY_FAIL` + thông điệp lỗi. Chỉ bản
ghi qua chất lượng mới được nộp (`flowInstanceId`) và cuối cùng hiệu lực (`PENDING_EFFECTIVE`), tạo phiên bản
master mới (xem `master-change-lifecycle.md`).

## 4. Ánh xạ sang Data-Agent

- **Năng lực gộp master thuộc phạm vi ta không? → KHÔNG** (PRODUCT.md §5.2). Nhưng đây là nơi qData-mdm **mạnh
  nhất** và là "sàn" về entity resolution ta cần biết để không coi nhẹ.
- **Điểm tin cậy theo nguồn** (`IngestSourceDO.trustScore` → survivorship) ↔ nhãn tin cậy + provenance của ta
  (PRODUCT.md §3, receipt). Nếu ta cần xếp hạng nguồn khi nhiều nguồn chọi nhau (writeback, hoặc hợp nhất
  metadata/semantic), mẫu "trust theo nguồn + quy tắc tie-break + hoà thì để người quyết" dùng lại được.
- **Snapshot đầu vào bất miễn** (task/rule/source/survivor snapshot) ↔ **receipt + point-in-time `available_at`**:
  cùng triết lý "cố định mọi yếu tố đã dùng để ra kết quả". Đối chiếu: receipt của ta đã làm điều này cho câu
  trả lời; mẫu của họ là biến thể cho một tiến trình ghi.
- **recommended vs final + valueSourceType + conflictFlag** ↔ mẫu tốt cho bất kỳ **ô người ghi đè** (writeback
  `data.md` §12, correction gate F11): tách "máy gợi ý" khỏi "người chốt", ghi rõ nguồn từng ô, bắt buộc người
  giải xung đột. Kích cỡ: nếu áp cho writeback, ~1 bảng field-decision + 1 enum nguồn-giá-trị.
- **Union-find clustering** ↔ nếu cần khử trùng *catalog/metadata* nội bộ (bảng, cột, metric trùng tên/nghĩa)
  hoặc gợi ý "câu hỏi tương tự" — nhưng dùng thư viện cho fuzzy, không tự viết Levenshtein.
- **Chống deadlock khoá theo thứ tự id** ↔ áp ở mọi nơi ta khoá nhiều aggregate `FOR UPDATE` (ADR layout §7).

## 5. Rủi ro & giới hạn (ghi để không lặp lại)

- **So khớp O(n²) toàn cặp**: `cluster()` so mọi cặp, không blocking/indexing. Với n lớn sẽ nổ. Entity
  resolution thật cần "blocking key" để cắt không gian so sánh — họ chưa có. Nếu ta làm khử trùng, phải blocking.
- **Levenshtein tự cài + cắt 128 ký tự**: đi ngược "ưu tiên thư viện mở"; cắt 128 ký tự âm thầm đổi ngữ nghĩa.
- **Survivorship hoà luôn đẩy sang người**: an toàn nhưng có thể tạo nhiều xung đột thủ công; không có tie-break
  cuối (vd theo id nhỏ nhất) — ta nên có một tie-break tất định để giảm tải người.
- **`MergeValueDecider` dựa `receiveTime`/`trust` là số nguyên**: hoà bằng nhau rất dễ xảy ra → nhiều conflict.
- **Phụ thuộc trạng thái governance của bảng nguồn ngoài**: logic đúng chỉ khi `IMergeSourceTableService`
  khoá/chuyển trạng thái chuẩn; đây là ghi vào kho ngoài — đúng ranh giới ta cố ý không bước qua ở core.

## Kết luận

Merge/golden-record là phần **chín và đáng học nhất** của qData-mdm: một động cơ entity resolution khai báo
(match rule → compile → union-find cluster), survivorship khai báo bốn chiến lược với tie-break "hoà thì người
quyết", cổng chất lượng chèn trước duyệt, và **snapshot bất miễn toàn bộ đầu vào** để truy nguyên. Về sản phẩm,
toàn bộ nằm **ngoài phạm vi** Data-Agent (ta không ghi/gộp dữ liệu khách). Giá trị lấy được là *ý tưởng thiết kế*:
điểm tin cậy theo nguồn nuôi nhãn trust, mẫu recommended-vs-final cho writeback/correction, snapshot-để-truy-nguyên
soi chiếu receipt, và chống-deadlock-khoá-theo-thứ-tự. Phần tự cài Levenshtein và so khớp O(n²) không blocking là
mức ta không nên lặp lại. Không đưa mã/SQL/thương hiệu qData vào sản phẩm (giấy phép).

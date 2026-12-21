# qData-mdm — Chất lượng dữ liệu & Quy tắc khai báo (Data Quality / Rule Engine)

Nguồn: `qdata-mdm-module-quality` + `qdata-mdm-module-rule` (RULE_QUALITY) + `MergeQualityChecker`
(trong `-module-merge/support`), qData-mdm v1.0.5. Đọc ngày 21/12/2026. Giấy phép Apache-2.0 kèm attribution qData.

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Quy tắc chất lượng khai báo, tách cấu hình khỏi động cơ** (`RuleQualityDO` = `ruleType`+`ruleConfig` JSON + `modelFieldId`; `MergeQualityChecker.check` là hàm tĩnh thuần đánh giá) | **Lấy (ý tưởng)** | Mẫu "luật là dữ liệu, động cơ thuần, kiểm chứng được bằng property test" đúng tinh thần kiểm tra tất định (bất biến 3) + engineering-rules (bug→property test). Áp được cho kiểm tra readiness/semantic của ta. |
| **Bộ loại luật gọn, phủ các chiều chất lượng** (`NOT_EMPTY`, `EXACT`, `LENGTH`, `FORMAT`(regex), `UNIQUE`, `NUMBER_RANGE`, `FIELD_LOGIC`, `REF_DATA_VALID`) | **Tham chiếu** | Danh mục kiểm tra thực dụng cho dữ liệu dạng bảng. Đối chiếu khi ta làm "readiness của Data Space" / kiểm tra dữ liệu trước khi trả lời. |
| **Chất lượng là CỔNG trước khi dữ liệu được dùng** (bản ghi vàng fail → `PENDING_QUALITY_FAIL`, không nộp được; pass → `WAIT_SUBMIT`) | **Lấy (ý tưởng)** | "Không đạt chất lượng thì chặn, kèm thông điệp lỗi cụ thể" ↔ cổng của ta (eval gate kỹ năng F12, hợp đồng đầu ra F5, readiness). Mẫu gate rõ ràng. |
| **Luật tham chiếu dữ liệu chuẩn/từ điển** (`REF_DATA_VALID`: giá trị phải nằm trong tập tham chiếu của cột) | **Tham chiếu** | Giống kiểm "giá trị thuộc danh mục hợp lệ" — hữu ích cho glossary/dimension member của ta (unmatched keys, elton-inspired-work). |
| **Luật liên trường** (`FIELD_LOGIC`/`NUMBER_RANGE` so sánh với trường khác, operator `=,!=,>,>=,<,<=`) | **Tham chiếu** | Kiểm toàn bản ghi (không chỉ một ô) — đối chiếu cho kiểm tra nhất quán khi trả lời/ghi. |
| **Quy trình xử lý vấn đề chất lượng có duyệt + khắc phục** (`QualityIssueTask` trạng thái pending_approval→in_approval→completed/rectifying; `QualityIssue`/`IssueInfo` pending→processing→completed) | **Tham chiếu** | Vòng đời "phát hiện vấn đề → giao khắc phục → duyệt đóng" đối chiếu với correction loop (F11) và monitor điều tra (F9) của ta. Không lấy mô hình issue-tracker riêng. |
| **Điểm/trọng số luật** (`RULE_QUALITY.ruleScore`, `abnormalFlag`) | **Tham chiếu** | Chấm điểm chất lượng tổng hợp — đối chiếu nếu ta muốn "điểm sẵn sàng dữ liệu" cho một Data Space. |
| **`QualityTaskServiceImpl` là CRUD, logic đánh giá nằm rải (ở merge support)** | **Bỏ (anti-pattern tổ chức)** | Động cơ đánh giá chất lượng bị đặt trong `-module-merge/support/MergeQualityChecker` thay vì `-module-quality` — khó tìm, dễ trùng. Ta giữ động cơ ở đúng mô-đun sở hữu. |

## 1. Kiến trúc mô-đun

Ba mảnh, đáng tiếc là phân tán:
- **`-module-rule` (`RULE_QUALITY`)** giữ **cấu hình luật**: mỗi luật gắn `modelId`+`modelFieldId`,
  `ruleType`+`ruleConfig` (JSON), `ruleScore`, `abnormalFlag`, `validFlag`, `responsibleUserId`.
- **`-module-merge/support/MergeQualityChecker`** là **động cơ đánh giá** (hàm tĩnh thuần) — thực tế chất lượng
  được chạy như *cổng của bản ghi vàng* trong `MergeManageQualityServiceImpl` + `MergeQualityTaskExecutor`.
- **`-module-quality`** giữ **vòng đời vấn đề**: `QualityTask`/`QualityTaskInstance` (tác vụ quét), `QualityIssue`/
  `QualityIssueInfo` (vấn đề phát hiện), `QualityIssueTask`/`...Log` (phiếu khắc phục có duyệt). Nhiều service ở
  đây là CRUD (`extends ServiceImpl`), phần "chạy luật" không nằm ở đây.

Tức: *cấu hình luật ở rule, đánh giá ở merge, theo dõi vấn đề/khắc phục ở quality* — một năng lực trải ba mô-đun.

## 2. Mô hình dữ liệu (DO chính)

- **`RULE_QUALITY` (`RuleQualityDO`)**: `ruleCode`/`ruleName`, `modelId`+`modelVersion`, `modelFieldId`
  (cột áp dụng, nhiều cột phẩy ngăn), `ruleType`, `ruleConfig` (JSON tuỳ loại: `regex`, `min/max`, `operator`,
  `targetField`…), `ruleScore`, `abnormalFlag`, `validFlag`.
- **`MergeQualityCheckItemBO`** (kết quả mỗi luật): `passed`, thông điệp, cột liên quan — gộp thành
  `failureMessage` nếu có luật trượt.
- **`MERGE_QUALITY_LOG` (`MergeQualityLogDO`) / `QualityMergeLogDO`**: nhật ký một lần kiểm — `status`
  (`QUALITY_PASS`/`FAIL`), `resultMessage`, chi tiết `passed` từng luật (JSON).
- **`QualityTaskDO`/`QualityTaskInstanceDO`**: tác vụ quét chất lượng định kỳ + mỗi lần chạy.
- **`QualityIssueDO`/`QualityIssueInfoDO`**: vấn đề và chi tiết; trạng thái info `pending(1)/processing(2)/completed(3)`.
- **`QualityIssueTaskDO`/`QualityIssueTaskLogDO`**: phiếu khắc phục; trạng thái
  `pending_approval(1)/in_approval(2)/completed(3)/cancelled(4)/rectifying(5)` (`QualityIssueTaskConstants`).

## 3. Luồng/logic chính

### 3.1 Đánh giá luật (`MergeQualityChecker.check(finals, rules, ...)`)
Nhận map cột→`finalValue` của bản ghi vàng và danh sách `RULE_QUALITY`. Với mỗi luật, đọc `ruleConfig` rồi theo
`ruleType`:
- **`NOT_EMPTY`/`EXACT`**: giá trị phải khác rỗng (EXACT = so khớp đúng cấu hình).
- **`LENGTH`**: độ dài trong khoảng cấu hình.
- **`FORMAT`**: khớp `regex` trong config (vd USCC `^[0-9A-Z]{18}$`).
- **`UNIQUE`**: không trùng trong phạm vi (kiểm tập hợp).
- **`NUMBER_RANGE`**: so số với `min/max` hoặc với trường khác, qua `operator` (`=,==,EQ / !=,<>,NE / >,GT /
  >=,GE / <,LT / <=,LE`).
- **`FIELD_LOGIC`**: ràng buộc liên trường (so cột này với cột kia bằng operator trên).
- **`REF_DATA_VALID`**: giá trị phải thuộc *tập tham chiếu* của cột (`referenceValues` lấy từ cấu trúc mô hình đã
  phát hành) — kiểm "thuộc danh mục hợp lệ".

Giá trị rỗng + luật không bắt buộc → bỏ qua. Kết quả mỗi luật là `MergeQualityCheckItemBO{passed, message}`.

### 3.2 Chất lượng làm cổng (`MergeManageQualityServiceImpl.check` → `saveQualityResult`)
Chạy bộ luật trên bản ghi vàng; nếu **mọi luật pass** (`failureMessage == null`): `qualityLog.status = PASS`,
`pending.qualityStatus = QUALITY_PASS`, `pending.status = PENDING_WAIT_SUBMIT` (được nộp duyệt). Nếu có luật trượt:
`FAIL` + `PENDING_QUALITY_FAIL` + `errorMessage` = tổng hợp lý do. `qualityLogId` được gắn vào pending để truy nguyên.
Trạng thái chất lượng còn có `QUALITY_STALE` (kết quả cũ khi dữ liệu/luật đổi → phải chạy lại).

### 3.3 Vòng đời vấn đề & khắc phục (`-module-quality`)
`QualityTask` quét định kỳ sinh `QualityIssue`; mỗi vấn đề có thể mở `QualityIssueTask` (phiếu khắc phục) đi qua
duyệt (`pending_approval→in_approval`) rồi `rectifying→completed`, kèm `QualityIssueTaskLog` ghi diễn tiến và
ghi chú (`NOTE_MAX_LENGTH=512`).

## 4. Ánh xạ sang Data-Agent

- **Luật khai báo + động cơ thuần + cổng chặn** ↔ nhiều cổng của ta: eval gate kỹ năng (F12,
  `skill_evals.py`), hợp đồng đầu ra trước khi chạy (F5/AGC-07), và kiểm readiness của Data Space. Mẫu
  "ruleType + ruleConfig JSON, đánh giá bằng hàm thuần trả passed+message" rất hợp để viết **property test**
  (engineering-rules: bug→property test) và để hiện "vì sao chưa đạt" cho người. Kích cỡ: 1 bảng rule + 1
  checker thuần + bộ test.
- **Danh mục loại luật** (NOT_EMPTY/LENGTH/FORMAT/UNIQUE/NUMBER_RANGE/FIELD_LOGIC/REF_DATA_VALID) ↔ đối chiếu khi
  ta xây "kiểm tra sẵn sàng dữ liệu" hoặc cảnh báo bất thường (monitor F9). `REF_DATA_VALID` ↔ kiểm member thuộc
  dimension hợp lệ (unmatched keys, elton-inspired-work); `FIELD_LOGIC` ↔ kiểm nhất quán khi trả lời.
- **`QUALITY_STALE`** (kết quả chất lượng cũ khi dữ liệu/luật đổi) ↔ ý "kết quả neo theo point-in-time, đổi nền thì
  phải tính lại" — khớp `available_at` + cache invalidation của ta.
- **Vòng đời vấn đề có duyệt + khắc phục** ↔ correction loop (F11) và monitor điều tra (F9): đối chiếu *trạng thái*,
  không bê mô hình issue-tracker riêng (ta không làm issue tracker).
- Lưu ý: **ta không ghi/sửa dữ liệu khách**, nên "khắc phục" ở ta là đề xuất/sửa *câu trả lời, luật, metric* qua
  duyệt — không phải sửa hàng dữ liệu nguồn như qData-mdm.

## 5. Rủi ro & giới hạn (ghi để không lặp lại)

- **Động cơ đánh giá đặt sai mô-đun** (`MergeQualityChecker` ở `-module-merge/support`, không ở `-module-quality`):
  khó tìm, dễ có hai đường chạy luật. Ta giữ động cơ ở đúng mô-đun sở hữu năng lực.
- **`QualityTaskServiceImpl` chỉ CRUD**: tên gợi "chạy tác vụ chất lượng" nhưng thực ra không chạy — đặt tên sai
  lệch với hành vi. Bài học: tên nói đúng việc (CLAUDE.md §3/§4).
- **`FORMAT` dùng `String.matches(regex)` người nhập**: regex người cấu hình chạy trực tiếp → rủi ro ReDoS với
  regex ác ý; không giới hạn thời gian. Nếu ta cho người cấu hình regex, phải chặn/timeout.
- **Luật rải theo `modelFieldId` chuỗi phẩy**: ánh xạ cột lỏng (so cả `columnCode` lẫn `columnId`), dễ nhầm; ta nên
  tham chiếu cột bằng id tất định.
- **Không có mức độ nghiêm trọng/chặn-mềm rõ ràng ở checker**: mọi luật trượt đều chặn cứng; thực tế cần phân biệt
  "cảnh báo" vs "chặn". Đối chiếu khi ta thiết kế gate.

## Kết luận

Chất lượng của qData-mdm là một **động cơ luật khai báo** (ruleType + ruleConfig JSON, đánh giá bằng hàm thuần) với
danh mục kiểm tra thực dụng (rỗng, độ dài, regex, duy nhất, khoảng số, liên trường, tham chiếu danh mục), dùng làm
**cổng chặn** trước khi bản ghi vàng được nộp, cộng một vòng đời vấn đề/khắc phục có duyệt. Giá trị cho Data-Agent
là *mẫu thiết kế*: luật-là-dữ-liệu + động-cơ-thuần (dễ property-test), gate "không đạt thì chặn kèm lý do", và khái
niệm `STALE` khớp point-in-time của ta — áp được cho eval gate, hợp đồng đầu ra và readiness. Hạn chế: động cơ đặt
sai mô-đun, tên service lệch hành vi, regex người nhập không chặn ReDoS — các điều ta tránh. Không đưa mã/SQL/
thương hiệu qData vào sản phẩm (giấy phép).

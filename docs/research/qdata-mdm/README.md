# qData-mdm — Ghi chú nghiên cứu (ý tưởng & thiết kế, không lấy mã)

**Nguồn:** qData-mdm v1.0.5 (Jiangsu Qiantong Technology), bản sao cục bộ tại `~/Dev/Projects/qData-mdm`,
đọc ngày **21/12/2026**. Backend Java 17 / Spring Boot 2.5 + MyBatis-Plus, frontend Vue 3. Tác giả chính
mô-đun merge: `chentangwen`.

**Giấy phép:** Apache-2.0 **kèm điều khoản bổ sung của qData** (giữ logo/bản quyền/attribution). Phần mã chức năng
là Apache-2.0 nên trích dẫn *ý tưởng/thiết kế* trong ghi chú nội bộ (nêu rõ nguồn mô-đun/lớp) là hợp lệ. **Không**
đưa mã, bảng SQL, prompt hay thương hiệu qData vào bất cứ thứ gì ship ra. Đây là **tham chiếu ý tưởng**, không phải
nguồn mã. Coi qData-mdm là "sàn không được tụt dưới" **và** nguồn vài ý tưởng tốt.

**Khác biệt bản chất với qData (đã nghiên cứu ở `../qdata/`):** qData-mdm là một **nền MDM đầy đủ và chín hơn** —
có maker-checker thật (đơn thay đổi), entity resolution + survivorship khai báo, kiểm chất lượng làm cổng, phiên
bản bất miễn, và một "Data Service" đọc có kiểm soát cột. Nó vẫn **ngoài phạm vi sản phẩm Data-Agent** (ta là nền
*phân tích đọc*; "agent ghi dữ liệu khách hoặc DDL" và "gói Publisher bán dữ liệu" là không làm — PRODUCT.md §5.2),
nhưng cho nhiều mẫu thiết kế soi chiếu writeback/correction/receipt của ta hơn hẳn qData gốc.

## Ma trận năng lực

| File / Lớp | Năng lực qData-mdm | Module đọc |
| --- | --- | --- |
| `MergeMatchEngine`, `MergeMatchStrategyRegistry`, `RuleMatchDO` | Entity resolution: compile rule → so khớp cặp (EXACT/FUZZY/WEIGHTED/STD_EXACT) → gom cụm union-find | `-module-merge/support`, `-module-rule` |
| `MergeValueDecider`, `RuleSurvivorDO` | Survivorship khai báo: SOURCE_PRIORITY / CREDIBILITY_PRIORITY / LATEST_VALUE / NON_EMPTY_PRIORITY; hoà → xung đột → người quyết | `-module-merge/support`, `-module-rule` |
| `MergeResultFactory`, `MergePendingMaster(Field)DO`, `MergeCodes` | Bản ghi vàng chờ: recommended vs final value, valueSourceType, conflict/resolved flag, 10 trạng thái pending, khoá source theo thứ tự chống deadlock | `-module-merge` |
| `MergeDetectExecuteServiceImpl` | Chạy phát hiện trùng: snapshot bất miễn (task/rule/source), tính ngoài giao dịch rồi ghi trong giao dịch mới, log tiến độ | `-module-merge` |
| `MasterChangeRequest(Item)DO`, `MasterChangeRequestServiceImpl` | Đơn thay đổi master maker-checker: before/proposed diff theo item, validate, nộp/rút/nộp-lại, màn duyệt | `-module-master/change` |
| `MasterExecuteTaskServiceImpl`, `MasterExecuteTaskDO` | Worker thực thi ghi lease-based (workerId+leaseUntil), retry/maxRetry, tách khỏi duyệt, idempotency `executionId` | `-module-master/change` |
| `MasterDataVersionDO`, `MasterDataVersionServiceImpl` | Phiên bản master bất miễn: versionSeq, snapshotData, một `currentFlag`, generateType, restore-tiến-tới | `-module-master/data` |
| `ModelDdlPlanServiceImpl` + enums `materialization/*` | Vật chất hoá mô hình = kế hoạch DDL có bước/trạng thái/xác thực/bù trừ | `-module-model/base` |
| `IngestSourceDO.trustScore`, `IngestTaskDO` (activeRunId/heartbeat), `IngestTaskDbConfigDO` (watermark) | Nạp dữ liệu: điểm tin cậy nguồn, một-run-sống + heartbeat, nạp tăng dần theo cursor, chiến lược lỗi/null | `-module-ingest` |
| `DistServiceDO`, `DistServiceFieldDO` (queryable/output), `DistServiceCallLogDO` | **Data Service đọc**: API xuất bản trên mô hình, kiểm soát cột theo subject (CLS), nhật ký gọi có trace/authorization | `-module-dist` |
| `DistTaskDO`/`DistTaskFieldMappingDO`/`DistTaskFilterDO` | Phân phối push ra hệ đích: mapping cột + filter + retry + instance/log | `-module-dist` |
| `RuleQualityDO`, `MergeQualityChecker`, `QualityIssueTaskConstants` | Chất lượng khai báo: NOT_EMPTY/LENGTH/FORMAT/UNIQUE/NUMBER_RANGE/FIELD_LOGIC/REF_DATA_VALID làm cổng; vòng đời vấn đề + khắc phục có duyệt | `-module-rule`, `-module-merge/support`, `-module-quality` |

Ghi chú chi tiết:
- [`merge-golden-record.md`](merge-golden-record.md) — gộp trùng, survivorship, bản ghi vàng.
- [`master-change-lifecycle.md`](master-change-lifecycle.md) — maker-checker, worker thực thi, phiên bản bất miễn.
- [`ingest-and-distribution.md`](ingest-and-distribution.md) — nạp dữ liệu + phân phối + Data Service đọc.
- [`quality-and-rules.md`](quality-and-rules.md) — động cơ luật chất lượng khai báo + cổng chặn.

## Điều Data-Agent hơn (reverse-check, 1 đoạn)

Data-Agent **vượt** qData-mdm ở đúng những nơi an toàn và minh bạch quyết định: (1) maker-checker của ta là **bắt
buộc có người thứ hai** (BR-119, bất biến 3), trong khi qData-mdm v1.0.5 *tắt duyệt tay* (`status="1"` ngay khi nộp);
(2) ghi của ta (writeback `data.md` §12) chạy qua **staging + kiểm tổng từng cột + không xoá + chụp MinIO +
secret-ref OpenBao**, còn qData-mdm ghi thẳng bảng vật lý và có nơi lưu `datasourceConfig`/giá trị người nhập ngay
trong SQL/cột; (3) ta có **outbox + relay** (ADR-06) thay cho publish-trực-tiếp-sau-commit và lease-thời-gian của họ;
(4) **nhãn tin cậy + receipt + point-in-time `available_at` + OCC If-Match** của ta là bất biến hệ thống, còn ở
qData-mdm trust/snapshot/version là tính năng cục bộ từng mô-đun; (5) ta **không tự cài** thuật toán chuỗi hay so
khớp O(n²) không blocking (ưu tiên thư viện mở, engineering-rules). Ngược lại, qData-mdm **hơn ta** về entity
resolution + survivorship khai báo và một Data Service đọc có CLS — những thứ ta chưa làm và chỉ nên lấy *ý tưởng*.

## Ứng viên nên lấy (xếp theo giá trị)

1. **Điểm tin cậy theo nguồn → chảy vào quyết định** (`IngestSourceDO.trustScore` + `MergeValueDecider`
   CREDIBILITY_PRIORITY). Map vào: nhãn tin cậy + provenance trong receipt (PRODUCT.md §3), và tie-break khi nhiều
   nguồn chọi nhau. Cỡ: nhỏ (1 cột nguồn + truyền vào ngữ cảnh/receipt).
2. **Mẫu recommended-vs-final + valueSourceType + conflict/resolved per field** (`MergePendingMasterFieldDO`). Map
   vào: màn duyệt writeback (`data.md` §12) và correction gate (F11) — tách "máy gợi ý" khỏi "người chốt", ghi rõ
   nguồn từng ô, bắt người giải xung đột. Cỡ: trung bình (1 bảng field-decision + 1 enum nguồn-giá-trị + UI).
3. **Data Service đọc có CLS theo field + call log có trace** (`DistServiceFieldDO.queryable/outputFlag`,
   `DistServiceCallLogDO`). Map vào: cách phơi cột cho agent/câu trả lời (CLS/RLS) + log truy cập/receipt. Cỡ:
   trung bình (đối chiếu thiết kế cổng dữ liệu + schema call-log).
4. **Luật khai báo + động cơ thuần làm cổng** (`RuleQualityDO` + `MergeQualityChecker`, trạng thái `STALE`). Map
   vào: eval gate kỹ năng (F12), hợp đồng đầu ra (F5/AGC-07), readiness Data Space; viết dưới dạng property test
   (engineering-rules). Cỡ: trung bình (bảng rule + checker thuần + bộ test).
5. **Phiên bản bất miễn "một current" + restore-tiến-tới + worker lease idempotent** (`MasterDataVersionDO`,
   `MasterExecuteTaskServiceImpl`). Map vào: snapshot writeback (point-in-time `available_at`, partial unique
   "tối đa một active", OCC) và đối chiếu outbox-relay. Cỡ: trung bình (bảng version + partial unique index +
   logic đóng/mở current).

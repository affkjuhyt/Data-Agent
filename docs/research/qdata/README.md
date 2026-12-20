# qData — nghiên cứu tham chiếu

Đọc **code thật** của qData v2.0.0 (Jiangsu Qiantong Technology) để lấy **ý tưởng + thiết kế** cho Data-Agent.
Bản sao cục bộ tại `~/Dev/Projects/qData` (checkout riêng, không phải shallow clone 02/11 nói ở `../README.md`),
đọc ngày **20/12/2026**. Stack qData: Java 17 / Spring Boot / MyBatis-Plus + Vue 3.

**Giấy phép:** Apache-2.0 **kèm điều khoản bổ sung của qData** (bắt buộc giữ logo/attribution; gỡ các dấu hiệu
phải mua giấy phép thương mại). Phần mã chức năng là Apache-2.0 nên trích dẫn trong ghi chú nội bộ (nêu nguồn) là
hợp lệ — xem ma trận ở [`../licences.md`](../licences.md). **Không** đưa mã, prompt nguyên văn hay thương hiệu qData
vào sản phẩm; đây chỉ là tham chiếu. Mỗi file có bảng **lấy / tham chiếu / bỏ** và ánh xạ sang thiết kế của ta.

| File | Năng lực qData | Module đọc |
| --- | --- | --- |
| [`ai-assistant.md`](ai-assistant.md) | Trợ lý AI hỏi đáp dữ liệu: text-to-SQL + biểu đồ trên star-schema khai báo sẵn, auto-match quan hệ, vòng 2 diễn giải | `module-ai`, `service-ai` |
| [`warehouse-modeling.md`](warehouse-modeling.md) | Mô hình hóa kho 5 lớp, logical model, khung chỉ tiêu nguyên tử/phái sinh + hạn định nghiệp vụ, vật chất hóa ra bảng | `module-dm`, `module-dp` (models) |
| [`data-governance.md`](data-governance.md) | Chuẩn dữ liệu (data element), từ điển mã, phân cấp nhạy cảm + che dữ liệu (masking hậu kỳ) | `module-dg`, `module-dp` (data elem) |
| [`data-quality.md`](data-quality.md) | Biên dịch luật chất lượng → SQL kiểm tra trên nguồn (8 loại), 3 câu đếm/dòng-lỗi/dòng-đạt, guard WHERE bằng jsqlparser | `service-quality`, `module-dpp` (quality) |
| [`integration-and-pipelines.md`](integration-and-pipelines.md) | 6 kịch bản đồng bộ (tổ hợp enum), biên dịch sang config SeaTunnel (HOCON), điều phối DolphinScheduler | `module-dpp` (ETL), `api-seatunnel`, `api-ds` |
| [`catalog-metadata.md`](catalog-metadata.md) | Harvest metadata có lịch (McDb/Table/Column), diff schema viết thành câu chữ, discovery → hàng chờ duyệt, cây phân loại + thẻ | `module-mc`, `module-att`, `module-da` (discovery) |
| [`data-assets-api.md`](data-assets-api.md) | Publish bảng thành Data API (route động + OAuth2), SqlBuilderUtil bind an toàn, quy trình xin-duyệt, audit theo lịch | `module-ds`, `module-da` |
| [`master-data-management.md`](master-data-management.md) | Mô hình dữ liệu chủ (nháp→phát hành), maintain CRUD + sinh mã, push downstream sau commit; phụ lục `module-system` | `module-mdm`, `module-system` |

**Tổng kết điều Data-Agent hơn hẳn (đối chứng ngược):** qData không có kiểm quyền trước sinh, nhãn tin cậy, receipt
có nguồn, point-in-time, plan DAG, RLS/CLS, OCC If-Match hay cổng chất lượng gắn vào câu trả lời — nhiều lớp bảo mật
runtime còn bị comment trong mã. Dùng qData làm **mức tối thiểu không được lùi về**, và lấy một số ý tốt: khung chỉ
tiêu nguyên tử/phái sinh, "hạn định nghiệp vụ" first-class, diff-schema-thành-câu, validate SQL bằng AST tĩnh,
pha discovery "dò → hàng chờ → duyệt".

# LLM/Agent-as-Data-Analyst (arXiv 2509.23988v3): đọc phản biện và việc đưa vào sản phẩm

Nguồn: Tang, Wang, Zhou et al., *LLM/Agent-as-Data-Analyst: A Survey*, arXiv 2509.23988v3 (27/10/2025),
SJTU, Tsinghua, Microsoft Research, MIT CSAIL và các nơi khác. Đây là một bài survey, không có mã. Ghi chú
viết lại bằng lời của mình, không trích nguyên văn. Đọc ngày 12/12/2026.

## 1. Cốt lõi của bài

Bài chia kỹ thuật theo hai trục: **dạng dữ liệu** (có cấu trúc: quan hệ, đồ thị, chuỗi thời gian; bán
cấu trúc: markup, bảng bán cấu trúc; phi cấu trúc: chart, video, tài liệu, 3D; dữ liệu hỗn hợp) và **cách
tương tác** (mã → DSL → ngôn ngữ tự nhiên).

Bốn giới hạn của phân tích truyền thống, ứng với bốn cơ hội:

| Giới hạn | Cơ hội | Mục tiêu thiết kế của "agent phân tích" |
| --- | --- | --- |
| L1 thế giới đóng: mỗi hệ một loại dữ liệu | O1 dữ liệu đa dạng | open-world, modality hybrid |
| L2 công cụ gắn cứng | O2 giao diện ngôn ngữ, không phụ thuộc công cụ | tool-assisted, tách công cụ |
| L3 chỉ phân tích literal (lọc, gộp theo chữ) | O3 toán tử ngữ nghĩa (lọc, gộp, nối theo nghĩa) | semantic-aware |
| L4 pipeline viết tay | O4 tự dàn dựng và tự tiến hoá pipeline | autonomous pipeline |

Những kỹ thuật cụ thể đáng giữ:

- **NL2SQL**: schema linking, truy hồi giá trị, sinh nhiều bước, nhiều cách sinh và bỏ phiếu. Phân tích
  nhiều bước gồm tách tĩnh (retrieve → select → reason) và tách lặp (planner → reasoner → cập nhật kế
  hoạch: TAPERA, ReAcTable, Chain-of-Table).
- **Bảng bán cấu trúc**: năm đặc trưng (chỉ mục sai, nội dung phân cấp, ô gộp, header nằm ngang hay dọc,
  nội dung lẫn kiểu). Cách xử lý: mô hình cây (TUTA, HO-Tree của ST-Raptor), chuẩn hoá bằng model
  (TabFormer viết SQL INSERT, Auto-Tables dùng toán tử DSL melt/transpose), nén bảng cho prompt
  (SheetCompressor: anchor cấu trúc, inverted index, gom ô cùng định dạng). ST-Raptor kiểm hai chiều:
  ràng buộc xuôi cho bước trung gian và suy ngược lại câu hỏi từ phép truy vấn.
- **Chart**: caption, QA, chart-to-code. Hướng mở bài nhấn mạnh: hệ thống phải *kiểm* được chart, không
  chỉ đọc (trục bị cắt, thang đo không nhất quán, xu hướng bịa).
- **Tài liệu**: RAG văn bản/ảnh; biến tài liệu thành bảng quan hệ (EVAPORATE, ZenDB, QUEST, DocETL với
  toán tử ngữ nghĩa và tối ưu kế hoạch).
- **Dữ liệu hỗn hợp**: XMODE tách câu hỏi thành SQL + phân tích ảnh; AgenticData có plan validator,
  optimizer, executor, cả toán tử quan hệ và ngữ nghĩa; LOTUS có toán tử ngữ nghĩa khai báo.
- **Dữ liệu cho eval/huấn luyện**: tăng cường hai chiều của CodeS (câu → SQL và SQL → câu), sinh dữ liệu
  có kiểm của ChartLlama/EvoChart.
- **Công nghiệp**: "dặm cuối" là độ đúng 100% cho câu hỏi quan trọng; RAG vướng ở chất lượng truy hồi và
  quyền; bán cấu trúc vướng ở bố cục thay đổi.

## 2. Phản biện: chỗ nào không theo bài

Bài là survey học thuật, đo bằng benchmark; sản phẩm của ta là BI có quản trị với 17 bất biến
([00 §5](../v3/00-product-strategy.md)). Năm chỗ ta cố ý đi khác:

1. **"Open world" không phải mục tiêu tự thân.** Video, 3D, đồ thị tri thức chiếm nửa bài nhưng không
   phải việc của khách doanh nghiệp đang hỏi số. Giá trị nằm ở ba dạng: kho (SQL), tài liệu, và *Excel do
   người gửi*. Neo4j đã bỏ; không mở lại.
2. **"Công cụ tuỳ ý" đi ngược bất biến 7 và 13.** Ta giữ bộ công cụ có đăng ký, có kiểu, kiểm quyền trong
   công cụ; mở rộng bằng skill có duyệt và MCP, không bằng việc để model gọi API tự do.
3. **Toán tử ngữ nghĩa kiểu LOTUS gọi LLM trên từng dòng**: tốn kém, không lặp lại được, và đưa dữ liệu
   dòng vào prompt. Ta làm khác: model **chỉ gán nhãn các giá trị phân biệt** của một cột (vài chục đến
   vài trăm giá trị, như `value_index` vẫn làm), còn cộng gộp là của code và chỉ trên measure cộng được.
   Ánh xạ giá trị → nhóm hiện ra như bằng chứng, nhãn Khám phá. Như vậy giữ bất biến 6 (LLM không tính
   số) và 3 (không đưa bảng kho qua chunk/prompt).
4. **Chuẩn hoá bảng bằng model viết lại nội dung (TabFormer INSERT) bị loại**: model chép số là vi phạm
   bất biến 6. Chỉ nhận cách Auto-Tables: chương trình gồm toán tử DSL (dòng header, điền ô gộp, bỏ dòng
   tổng, unpivot), thực thi tất định, người xem trước rồi mới nạp.
5. **"Tự thiết kế pipeline hoàn toàn" va bất biến 12.** Tự chủ dừng ở đề xuất; thứ ta đầu tư là *kiểm*
   (bỏ phiếu SQL, audit, present_gate, trust label), đúng với "dặm cuối 100%" mà chính bài thừa nhận.
   Fine-tune model bảng (TableGPT2, Table-LLaVA) không làm: ta chạy model mở chung, đòn bẩy là lớp ngữ
   nghĩa và eval.

Hai ý của bài đã có sẵn trong sản phẩm, không làm lại: N-version SQL + bỏ phiếu + audit (01 §3.4),
trích trường tài liệu thành bảng có coverage (`count_documents`, DI-17), bất thường theo robust z
(`insights`, `skills/anomaly.py`), dự báo (`forecast_metric`).

Ý bị gác lại có lý do: **back-translation SQL → câu hỏi** (ST-Raptor kiểm ngược). Đường SQL đã có sáu
ứng viên bỏ phiếu và một lượt LLM soát kết quả theo câu hỏi; một lượt dịch ngược nữa thêm một ý kiến
cùng model, khó tách tác dụng. Chỉ làm khi `make sqlgen-ablation` chỉ ra lỗi sai-ý-định còn lọt qua
audit.

## 3. Đưa vào sản phẩm

Ghi ở backlog [04 §3l](../v3/04-backlog.md). Tóm tắt:

| ID | Ý của bài | Làm gì trong sản phẩm | Khác bài ở đâu |
| --- | --- | --- | --- |
| DA-01 | Kiểm chart gây hiểu nhầm (§7.3) | Chart kết hợp hai đơn vị vẽ trên một trục làm phẳng một chuỗi: trục phải riêng cho chuỗi khác đơn vị; cột/vùng luôn có gốc 0 | Kiểm bằng code, không bằng VLM |
| DA-02 | Toán tử ngữ nghĩa (O3, LOTUS, AOP) | Công cụ `group_by_meaning`: model gán nhóm cho giá trị phân biệt của một cột trong dataset, code cộng lại | Gán nhãn giá trị, không gán nhãn dòng; chỉ cộng measure cộng được |
| DA-03 | Bất thường chuỗi thời gian (§2.1) | Luật monitor `seasonal_anomaly` (đã khai báo, đang trả "unsupported") | Thống kê tất định, LLM chỉ giải thích sau khi báo |
| DA-04 | Nén bảng cho prompt (SheetCompressor) | Preview dataset cho planner: đầu + cuối + dòng cực trị, đếm giá trị phân biệt của cột chữ | Trên kết quả truy vấn, không trên sheet |
| DA-05 | Tăng cường SQL → câu hỏi (CodeS) | Sinh đề xuất case eval từ chỉ số đã chứng nhận: đáp án do compiler tính, câu do model viết, người duyệt trước khi vào eval set | Dùng cho eval, không cho huấn luyện |
| DA-06 | Bảng bán cấu trúc (Auto-Tables) | Tải Excel: nhận khối header nhiều dòng, ô gộp, dòng tổng, bảng ngang → chương trình DSL, xem trước, người nạp | Model không chạm vào giá trị |

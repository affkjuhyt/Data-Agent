# LLM/Agent-as-Data-Analyst (arXiv 2509.23988v3): điểm hay và những gì lấy vào sản phẩm

Nguồn: Tang, Wang, Zhou et al., *LLM/Agent-as-Data-Analyst: A Survey*, arXiv 2509.23988v3 (27/10/2025),
SJTU, Tsinghua, Microsoft Research, MIT CSAIL và các nơi khác. Đây là một bài survey, không có mã. Ghi chú
viết lại bằng lời của mình, không trích nguyên văn. Đọc ngày 12/12/2026.

## 1. Bài nói gì

Bài chia kỹ thuật theo hai trục: **dạng dữ liệu** và **cách tương tác** (mã → DSL → ngôn ngữ tự nhiên).
Các dạng dữ liệu gồm: có cấu trúc (quan hệ, đồ thị, chuỗi thời gian), bán cấu trúc (markup, bảng bán
cấu trúc), phi cấu trúc (chart, video, tài liệu, 3D) và dữ liệu hỗn hợp. Bài rút ra bốn giới hạn của
phân tích truyền thống, ứng với bốn hướng phát triển:

| Giới hạn hôm nay | Hướng phát triển |
| --- | --- |
| Mỗi hệ thống chỉ đọc một loại dữ liệu | Một agent đọc được nhiều loại (open world) |
| Công cụ gắn cứng vào hệ thống | Công cụ tách rời, gọi bằng ngôn ngữ tự nhiên |
| Chỉ lọc, gộp theo chữ (literal) | Toán tử ngữ nghĩa: lọc, gộp, nối theo nghĩa |
| Quy trình phân tích viết tay | Agent tự dựng quy trình, rồi tự cải tiến |

## 2. Điểm hay của bài

1. **Một tấm bản đồ để tự định vị.** Hai trục (loại dữ liệu × cách tương tác) cộng bốn hướng phát triển
   cho thấy sản phẩm đang ở đâu. Sản phẩm của ta đã mạnh ở dữ liệu có cấu trúc (lớp ngữ nghĩa, SQL nhiều
   cách viết), khá ở tài liệu (truy hồi có trích dẫn, trích trường thành bảng), còn yếu ở bảng bán cấu
   trúc (Excel bố cục phức tạp) và ở phân tích theo nghĩa.
2. **Toán tử ngữ nghĩa là năng lực mới thật sự.** Đó là lọc, gộp, nối theo nghĩa chứ không theo chữ.
   Ví dụ nối "Type II Diabetes" với "adult-onset diabetes" như cùng một khoá. SQL không làm được việc
   này, còn khách doanh nghiệp gặp nó hằng ngày: tên sản phẩm, lý do khiếu nại, tên khách hàng viết
   khác nhau giữa hai hệ thống.
3. **Bảng bán cấu trúc được mô tả đúng bệnh.** Bài nêu năm đặc trưng: chỉ mục sai, nội dung phân cấp,
   ô gộp, header nằm ngang hay dọc, nội dung lẫn kiểu. Ba cách xử lý tương ứng là dựng cây (HO-Tree),
   chuẩn hoá bằng toán tử DSL (Auto-Tables: melt, transpose) và nén bảng cho prompt (SheetCompressor).
   Đây đúng là file Excel báo cáo mà khách Việt Nam hay gửi.
4. **Kiểm hai chiều (ST-Raptor).** Ràng buộc xuôi giữ các bước trung gian nhất quán. Suy ngược dựng lại
   câu hỏi từ phép truy vấn rồi so với câu đã hỏi. Đây là một tín hiệu kiểm khác hẳn việc bỏ phiếu
   giữa nhiều câu SQL.
5. **Biến tài liệu thành bảng.** EVAPORATE để model đề xuất schema từ tài liệu mẫu rồi trích. ZenDB
   tận dụng việc nhiều tài liệu dùng chung một mẫu. QUEST và UQE truy vấn văn bản bằng câu kiểu SQL.
   DocETL khai báo pipeline rồi tối ưu nó. Câu hỏi đếm hay tổng trên cả kho tài liệu chỉ đúng khi đi
   theo đường này, không đi bằng top-k đoạn văn.
6. **Kiểm chart, không chỉ đọc chart.** Hướng mở của bài là bắt trục bị cắt, thang đo không nhất quán,
   xu hướng bịa. Đó là "đọc hiểu chart có phê phán".
7. **Sinh dữ liệu đánh giá hai chiều (CodeS).** Từ câu hỏi sinh SQL, và từ SQL sinh câu hỏi. Cách này
   làm bộ đánh giá phủ được các chỉ số chưa ai viết case.
8. **Chuỗi thời gian kèm ngữ cảnh.** CABINET cho agent chọn tin tức làm ngữ cảnh dự báo, một agent khác
   chấm lại lựa chọn đó. TimeXL sinh lời giải thích cho dự báo rồi kiểm lời giải thích với dữ liệu thật.
9. **Bài học từ sản phẩm thật (§6).** Dữ liệu có cấu trúc vướng ở độ đúng 100% cho câu hỏi quan trọng.
   Bán cấu trúc vướng ở bố cục thay đổi. RAG vướng ở chất lượng truy hồi khi lớn lên và ở phân quyền.
   Ba điểm này trùng đúng với những gì đội đã gặp.

## 3. Lấy vào được

Đối chiếu với mã hiện có (12/12/2026):

| Ý của bài | Sản phẩm đã có | Lấy thêm gì | ID |
| --- | --- | --- | --- |
| Gộp theo nghĩa | Chưa có | Công cụ `group_by_meaning`: model gán nhóm cho giá trị phân biệt, code cộng | DA-02 done |
| Lọc theo nghĩa | Chưa có; chỉ có LIKE và từ khoá | Cùng cơ chế với DA-02, giữ các giá trị thuộc một nhóm rồi truy vấn lại với bộ lọc đó | DA-07 |
| Nối theo nghĩa | `semantic/unmatched.py` nêu phần không khớp khoá, chưa đề xuất cách khớp | Đề xuất ánh xạ thành viên giữa hai bảng hoặc hai nguồn viết khác nhau, người duyệt rồi mới dùng | DA-08 |
| Kiểm chart | `chart_check`: 9 lỗi | Lỗi hai đơn vị trên một trục (`MIXED_SCALE`) | DA-01 done |
| Bảng bán cấu trúc | Tải lên luôn coi dòng 1 là header | Nhận bố cục (tiêu đề, header nhiều tầng, ô gộp, dòng tổng, cột theo kỳ) bằng code, xem trước rồi nạp | DA-06 done |
| Nén bảng cho prompt | 12 dòng đầu + min/max | Ai giữ cực trị, số giá trị phân biệt, dòng cuối | DA-04 done |
| Kiểm ngược câu hỏi | Bỏ phiếu 6 câu SQL + LLM soát kết quả | Dựng lại câu hỏi từ SQL thăm dò, so với câu đã hỏi, dùng làm thêm một tín hiệu tin cậy; đo bằng `make sqlgen-ablation` | DA-10 |
| Tài liệu thành bảng | Trích trường theo schema người viết, mỗi tài liệu một dòng (DI-17) | Model đề xuất schema trích từ tài liệu mẫu (EVAPORATE), người duyệt; trích dòng chi tiết (nhiều dòng một tài liệu, như dòng hoá đơn) | DA-09 |
| Sinh dữ liệu đánh giá | Case viết tay | Case nháp từ chỉ số đã chứng nhận: đáp án do compiler tính, câu do model viết | DA-05 done |
| Bất thường chuỗi thời gian | Robust z theo kỳ; luật "bất thường mùa vụ" khai báo mà không chạy | Luật mùa vụ chạy thật | DA-03 done |
| Tóm tắt bảng bằng lời để tìm (Symphony) | Từ điển dữ liệu do model soạn (`dictionary.py`), tìm trên metadata | Đã đủ ý chính; không thêm | — |
| Planner tách bước lặp (TAPERA, ReAcTable) | Graph plan → act → replan → review | Đã có | — |
| Plan validator/optimizer (AgenticData) | Kiểm tĩnh DAG (bất biến 17) | Đã có | — |
| Agent phối hợp SQL + tài liệu (XMODE) | `investigate_numbers` ∥ `investigate_documents` | Đã có | — |
| Ngữ cảnh ngoài cho dự báo (CABINET) | Dự báo có kịch bản, yếu tố ngoài trên màn skill | Có thể nối thêm sự kiện vào dự báo; chưa ưu tiên | — |

## 4. Không lấy được, và vì sao

| Ý của bài | Vì sao không |
| --- | --- |
| Fine-tune model bảng (TableGPT2, Table-LLaVA, PACHINCO), model chuỗi thời gian (TIME-LLM, CALF) | Cần dữ liệu huấn luyện, GPU và vòng đời model riêng. Sản phẩm chạy model mở dùng chung; chất lượng lấy từ lớp ngữ nghĩa và eval. Dự báo thống kê (statsforecast) đã phải thắng seasonal naive mới được dùng |
| Model trả lời thẳng con số từ bảng (end-to-end QA) | Bất biến 6: mọi số phải đến từ truy vấn hay mã đã chạy, để truy được nguồn |
| Đọc bảng dưới dạng ảnh | Bảng của khách nằm trong kho dữ liệu; chuyển thành ảnh mất độ chính xác mà không được gì |
| Video, 3D, protein | Không phải dữ liệu khách của sản phẩm đang hỏi |
| NL2GQL, phân tích đồ thị | Đã bỏ Neo4j (quyết định 01/11/2026) |
| Kiến trúc model tài liệu (LayoutLM, DocOwl) | Là phần bên trong model; sản phẩm dùng Docling và đã có bake-off riêng |
| Agent tự thiết kế lại hệ thống | Bất biến 12: thay đổi production phải qua eval và người duyệt. Phần làm được là đề xuất (skill nháp, case nháp) |

## 5. Đào sâu theo dạng dữ liệu (13/12/2026)

| Dạng | Ý của bài | Sản phẩm | Lấy vào |
| --- | --- | --- | --- |
| Có cấu trúc: đồ thị | Đồ thị nằm trong bảng quan hệ, suy luận nhiều bước (execution-then-reasoning) | Quan hệ tự tham chiếu đã có trong lớp ngữ nghĩa (tài khoản cha, đơn vị cha, quản lý) nhưng không ai dùng: hỏi một nút tổng hợp ra rỗng | DA-11: cộng dồn theo cây, có dấu của cây |
| Có cấu trúc: chuỗi thời gian | TS2NL, bất thường, dự báo có ngữ cảnh | `insights`, `forecast_metric`, luật mùa vụ (DA-03) | Đủ cho bây giờ |
| Bán cấu trúc: markup | Evaporate (tự sinh hàm trích), XPath agent, Text-to-NoSQL | Crawler có schema do model đề xuất, kiểm trên trang giữ lại; tải lên chỉ nhận CSV/Excel | DA-13: tải JSON/XML thành bảng, mảng lồng nhau thành bảng con |
| Bán cấu trúc: bảng | Nhận ranh giới bảng (CoS), nén bảng | DA-06 đọc một bảng mỗi sheet | DA-14: nhiều bảng trong một sheet |
| Phi cấu trúc: tài liệu | Bảng trong tài liệu thành dữ liệu quan hệ (ZenDB, EVAPORATE) | Bảng PDF/DOCX/XLSX lưu theo ô, hỏi từng ô (`table_query`) | DA-12 (xong): bảng trong tài liệu của một bộ sưu tập thành một bảng SQL dạng dài (mỗi dòng một ô số, tên dòng, tên cột, dòng tổng kiểm bằng phép cộng), dẫn nguồn về trang và ô |
| Phi cấu trúc: chart | Đọc chart, chart-to-table, kiểm chart | Kiểm chart do agent vẽ (DA-01) | DA-16 (xong): chart trong tài liệu đọc thành bảng bằng model thị giác, code kiểm hình dạng, bảng ghi rõ số in trên hình hay ước lượng theo trục; chạy khi vLLM bật ảnh |
| Phi cấu trúc: video | Gắn mốc thời gian, chọn khung hình, tóm tắt sự kiện | Tải lên từ chối ghi âm/video | DA-15 (xong): ghi âm và phần tiếng của video chuyển thành văn bản có mốc (faster-whisper), tìm và dẫn nguồn theo mốc. Chọn khung hình và tách người nói chưa làm |
| Phi cấu trúc: 3D | Căn chỉnh 3D-ngôn ngữ | Không có dữ liệu 3D | Không lấy |
| Hỗn hợp | XMODE (SQL + phân tích ảnh), AgenticData, căn chỉnh dạng | Chuyên gia số ∥ tài liệu, đối chiếu số tài liệu với dữ liệu | DA-08 (nối theo nghĩa); DA-12 nối bảng tài liệu với kho |

## 6. Backlog

Ở [04 §3l](../v3/04-backlog.md): DA-01…05 đã xong, DA-06…10 còn làm.

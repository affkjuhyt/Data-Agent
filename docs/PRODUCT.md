# Data Agent: sản phẩm

Kiến trúc ở [ARCHITECTURE.md](ARCHITECTURE.md), quyết định ở [DECISIONS.md](DECISIONS.md), việc mở ở [BACKLOG.md](BACKLOG.md).

## 1. Sản phẩm là gì

Data Agent là nhà phân tích dữ liệu số cho doanh nghiệp. Nó hiểu dữ liệu của tổ chức (kho, data mart, CSDL
nghiệp vụ, file bảng, tài liệu, web), trả lời câu hỏi bằng con số kiểm chứng được, làm việc của data analyst
(phân tích, giải thích biến động, báo cáo, theo dõi, cảnh báo) và chạy cả khi không ai hỏi. Sản phẩm tổng quát,
không có gói hay dữ liệu mẫu theo ngành ([D13](DECISIONS.md), [D21](DECISIONS.md)); mọi thứ, kể cả model, chạy
trong hạ tầng của khách hàng.

## 2. Người dùng và việc của họ

### 2.1 Vai

| Vai | Việc | Bề mặt chính |
| --- | --- | --- |
| Người dùng nghiệp vụ, quản lý | Hỏi nhanh một con số, hiểu vì sao nó đổi, nhận báo cáo định kỳ và cảnh báo | Ask, hộp thư cảnh báo, báo cáo, kênh ngoài (email, Teams) |
| Data analyst | Phân tích nhiều bước, so sánh, phân rã, dự báo; kiểm SQL; biến câu trả lời tốt thành tài sản dùng lại | Workspace: phiên phân tích có ô, báo cáo phiên, chat |
| Data steward, chuyên gia miền | Định nghĩa metric, thuật ngữ, quan hệ; duyệt đề xuất của máy; sửa câu trả lời sai | Mô hình ngữ nghĩa, glossary, "Cần bạn" (Review Inbox) |
| Data engineer, quản trị | Kết nối nguồn, phân quyền, theo dõi độ tươi và chi phí | Nguồn, catalog, cài đặt tổ chức |
| Người dựng agent (phòng ban) | Tạo agent cho một nhóm: Data Space, kỹ năng, kênh, lịch | Trang agent |
| Hệ thống ngoài, developer | Gọi agent hoặc metric qua API và MCP | `/v1`, `POST /mcp` |

### 2.2 Việc của data analyst theo mức

| Mức | Việc | Ví dụ |
| --- | --- | --- |
| Mô tả | KPI, lọc, nhóm, xếp hạng, so kỳ | "Doanh thu Q3 theo vùng, so cùng kỳ" |
| Chẩn đoán | Phân rã đóng góp, tìm yếu tố, giải thích biến động, đối chiếu tài liệu | "Vì sao biên lợi nhuận miền Bắc giảm tháng 9?" |
| Phát hiện | Bất thường, vi phạm ngưỡng, độ tươi | Monitor tự chạy, cảnh báo kèm điều tra |
| Dự đoán | Dự báo có khoảng tin cậy, kịch bản what-if | "Tồn kho cuối quý nếu nhu cầu giảm 10%" |
| Tổng hợp | Báo cáo nhiều phần, có bảng, biểu đồ, trích dẫn, tái lập được | Báo cáo tuần tự sinh và gửi |

## 3. Một câu trả lời nghĩa là gì

Bài toán sản phẩm giải: **một con số đúng, có nguồn, cho người không viết SQL, trên dữ liệu không rời doanh
nghiệp.** Phân tích sâu, monitor và tài liệu chỉ có giá trị khi câu một con số đã đúng.

Một câu trả lời gồm: khối hiển thị (thẻ giá trị, bảng, biểu đồ, đoạn văn) mà mọi số đến từ truy vấn hoặc phép
tính đã chạy, câu chữ chỉ trỏ tới số bằng thẻ server điền (bất biến 6); nhãn tin cậy, là nhãn yếu nhất trong
các số và khối (bất biến 14); biên nhận niêm phong (truy vấn, phiên bản dữ liệu, hash kết quả) để tái lập; trích
dẫn tới trang, đoạn hoặc ô bảng khi số đến từ tài liệu. Không đủ căn cứ thì là lời từ chối có mã hoặc một câu
hỏi lại có lựa chọn.

Mọi câu hỏi do agent trả lời: agent đọc câu hỏi, chọn tool, viết câu trả lời; mã chỉ giữ các chốt an toàn và
số liệu. Model không chạy được thì trả lỗi rõ, không có đường trả lời bằng luật ([D36](DECISIONS.md)).

## 4. Định vị và ba khác biệt

**Data Agent Workspace**: nền tảng phân tích dữ liệu có agent, chạy trong hạ tầng của doanh nghiệp; biến dữ
liệu phân tán (CSDL nghiệp vụ, kho, Excel, Word/PDF tiếng Việt) thành chỉ số được chứng nhận, câu trả lời có
bằng chứng và theo dõi tự động. Khách mục tiêu: tổ chức không được đưa dữ liệu ra ngoài (ngân hàng, bảo hiểm,
nhà nước, sản xuất, bán lẻ chuỗi). Chat với dữ liệu là mặt bằng tối thiểu, không phải giá trị: các nền tảng
cloud lớn đã có sẵn.

| Khác biệt | Nội dung |
| --- | --- |
| Dữ liệu không rời doanh nghiệp | k8s on-prem, model tự host (Qwen trên vLLM) hoặc model ngoài theo chính sách |
| Tài liệu tiếng Việt là dữ liệu | Hợp đồng, báo cáo Word/PDF vào câu trả lời cùng con số; bảng trong tài liệu là ô có cấu trúc, có trang |
| Mỗi con số có hợp đồng | Metric có phiên bản, grain, quan hệ, kiểm thử; câu trả lời có nhãn tin cậy, biên nhận và bằng chứng mở được |

So với chatbot + RAG + text-to-SQL, thêm: lớp ngữ cảnh có quản trị (metric chứng nhận, Data Space, verified
query, quyền trước khi sinh) và hỏi lại thay vì đoán, trong giới hạn đo được.

## 5. Phạm vi

### 5.1 Tính năng F1–F15

"Có" là mã đang làm; "một phần" và "chưa" là việc mở ở [BACKLOG.md](BACKLOG.md).

| # | Tính năng | Cho ai | Hiện trạng |
| --- | --- | --- | --- |
| F1 | Trả lời nhanh: số có nhãn tin cậy, biểu đồ, bằng chứng | Mọi người | Có |
| F2 | Giải thích biến động: phân rã theo chiều, kèm tài liệu liên quan | Quản lý, analyst | Có (tool `explain_change`) |
| F3 | Phân tích sâu: kế hoạch hiện ra, nhiều bước, báo cáo có số neo | Analyst | Một phần: chế độ `depth=deep` (`agentic/deep_skill.py`); báo cáo theo rubric chưa có |
| F4 | Lái kế hoạch: xem DAG, sửa, chạy lại xuôi dòng, lưu thành SOP | Analyst | Một phần: sửa chip kế hoạch rồi hỏi lại (`PATCH /v1/questions/{id}/plan`) |
| F5 | Hợp đồng đầu ra hiện ra và sửa được trước câu dài | Analyst | Chưa |
| F6 | Hỏi lại có lựa chọn: quản lý 1 vòng, 3 lựa chọn; analyst 3 vòng, 5 lựa chọn | Mọi người | Có (`clarify_policy.py`) |
| F7 | Từ câu hỏi thành phiên phân tích có ô, chạy lại được | Analyst | Có (`/v1/workspaces`, ô và snapshot) |
| F8 | Báo cáo theo lịch, gửi kênh | Quản lý | Có (lịch `report:`, `report_runs.py`) |
| F9 | Monitor và cảnh báo có điều tra | Quản lý, analyst | Có (`monitor_runs.py`, `alert_delivery.py`) |
| F10 | Gợi ý chủ động trong màn, xem trước, bỏ qua được | Analyst | Một phần: gợi ý kỹ năng từ chuỗi bước lặp (`skill_suggestions.py`); gợi ý trong màn chưa có |
| F11 | Sửa câu trả lời → đề xuất → duyệt | Steward, analyst | Có (`correction_gate.py`, `edit_patterns.py`) |
| F12 | Kỹ năng có cổng eval và duyệt | Steward | Có (`skill_evals.py`) |
| F13 | Agent từ mô tả + Data Space, eval trước khi triển khai | Phòng ban | Có (`POST /v1/agents:draft-from-text`, `eval_run` bắt buộc khi deploy) |
| F14 | Nhãn mức tự chủ trên agent và trên câu trả lời | Mọi người | Một phần: trên cấu hình agent (`autonomy`); trên câu trả lời chưa |
| F15 | Ngân sách chi phí, dừng hoặc xin thêm khi vượt | Quản trị | Một phần: ngân sách theo lượt và theo agent (bước, token, thời gian), vượt thì chờ người duyệt thêm 50 %; theo Data Space chưa |

### 5.2 Không làm

Agent tự áp kỹ năng hoặc SOP vào production; agent ghi dữ liệu khách hoặc DDL; tinh chỉnh DBMS; tự động hoàn
toàn ngoài vùng an toàn của Monitor; multi-agent swarm (đắt, harness quan trọng hơn số agent); fine-tune model
(chưa có bộ vàng đủ để đo); GraphRAG và đồ thị tri thức (Neo4j đã bỏ, [D16](DECISIONS.md)); pipeline sinh tự
động đầu cuối; ứng dụng di động ([D10](DECISIONS.md)); gói Publisher bán dữ liệu ([D8](DECISIONS.md)).

## 6. Mức tự chủ

### 6.1 Thang L0–L5

| Mức | Ai dàn pipeline | Vai người | Dùng ở đâu |
| --- | --- | --- | --- |
| L1 | Người | Tích hợp, kiểm | Không dùng làm mức mặc định |
| L2 | Người | Dàn pipeline | Workflow cố định do phòng ban dựng; việc của steward (máy đề xuất, người quyết) |
| L3 | Agent | Giám sát kế hoạch và kết quả | **Mức chính**: mọi câu hỏi Ask, phiên phân tích, phân tích sâu |
| L4 | Agent, tự phát hiện việc | Nhận kết quả | Chỉ Monitor, trong vùng an toàn §6.4 |
| L5 | Agent, sáng tạo phương pháp | Không | Ngoài phạm vi |

### 6.2 Theo vai

| Vai | Mức | Người thấy gì, quyết gì |
| --- | --- | --- |
| Quản lý (chỉ hỏi) | L3; L4 giới hạn cho monitor | Câu trả lời trước, nhãn tin cậy, bằng chứng gấp lại, kế hoạch sau một cú bấm; không phải sửa SQL; hỏi lại tối đa 1 vòng, 3 lựa chọn |
| Analyst (được xem chi tiết, quản dữ liệu, dựng agent) | L3 lái được | Kế hoạch khi đang chạy; sửa rồi hỏi lại; tối đa 3 vòng hỏi lại, 5 lựa chọn |
| Steward | L1–L2 có đề xuất | Máy đề xuất (mapping, metric, quan hệ, synonym), người quyết; không có đường tự áp |
| Người dựng agent | Chọn `autonomy` khi tạo agent | `suggest_only`, `propose_approve` (mặc định), `act_then_report`; triển khai cần một lượt eval |
| Monitor | L4 giới hạn | Người nhận cảnh báo có điều tra kèm; không hành động ghi nào tự động |

Vai đọc từ năng lực của người hỏi (`api/modules/qa/questions.py: audience_of`), không từ client.

### 6.3 Theo rủi ro của hành động

Mỗi tool khai một mức; `worker_agent/blast_radius.py` đổi mức × `autonomy` × checkpoint thành `auto`, `hitl`, `forbid`.

| Hành động | Mức | Tự chạy | Cần người |
| --- | --- | --- | --- |
| Đọc dữ liệu trong Data Space, trong quyền người hỏi; tính, vẽ, viết | `read` | Có | |
| Ghi tài sản dẫn xuất (ô, báo cáo, bản nháp) | `write_derived` | Chỉ với `act_then_report` và khi tool, cấu hình không đòi checkpoint | `suggest_only` luôn dừng; còn lại khi tool hoặc cấu hình đòi (BR-70) |
| Gửi ra kênh ngoài | `send_external` | Không | Luôn |
| Vượt ngân sách của lượt | mọi mức | Không | Người duyệt thêm hoặc dừng |
| Ghi tài sản ngữ cảnh (metric, verified query, SOP, kỹ năng) | qua đề xuất | Không | Luôn (steward, maker-checker) |
| Ghi dữ liệu khách, DDL, sửa pipeline nguồn | `write_source` | Không bao giờ | Ngoài phạm vi |

Ghi ngược vào nguồn của khách là quy trình riêng có xem trước và duyệt, không phải tool ([D42](DECISIONS.md)).

### 6.4 Vùng an toàn của Monitor (L4)

Monitor tự chạy khi và chỉ khi: luật tất định quyết có cảnh báo, model chỉ viết lời giải thích từ số đã có
(bất biến 11); dữ liệu trong một Data Space; không hành động ghi; không báo trùng. Điều tra mở từ cảnh báo là
kế hoạch dựng sẵn trong phiên phân tích, chỉ chạy khi người mở hỏi.

## 7. Tự thích nghi: T1–T3

| Tầng | Ai quyết | Cơ chế |
| --- | --- | --- |
| T1. Trong một câu hỏi | Máy, trong giới hạn | Agent lập DAG từ tool đã đăng ký cho từng câu, chạy, lập lại khi thiếu bằng chứng, trong ngân sách của lượt |
| T2. Đề xuất agent mới | Máy đề xuất, người duyệt | Từ mô tả + Data Space sinh cấu hình agent, chạy eval, trình duyệt (F13) |
| T3. Học từ sử dụng | Máy đề xuất, steward duyệt | Phản hồi và sửa lỗi → đề xuất verified query, synonym, metric, kỹ năng → eval → duyệt (F11, F12) |

**Agent** = chỉ dẫn + Data Space + kỹ năng + kênh + lịch + chính sách (model, chi phí, HITL). **Data Space** =
tài sản + mô hình ngữ nghĩa + glossary + verified query + chỉ dẫn + quyền + bộ eval. **Skill** = năng lực có
schema vào/ra: tất định, truy vấn, hoặc ghép.

## 8. Quyết định nền Q1–Q10

| # | Quyết định | Hiện nay |
| --- | --- | --- |
| Q1 | Lớp ngữ cảnh là sản phẩm lõi, không phải model sinh SQL | Mô hình ngữ nghĩa nhiều bảng (entity, dimension, measure, quan hệ, metric) có YAML vào/ra, glossary, synonym, verified query, trang tri thức |
| Q2 | Dữ liệu doanh nghiệp truy vấn tại chỗ | Mặc định; chỉ job nạp của worker-ingest sao chép, vào bảng có phiên bản |
| Q3 | Số đến từ hai loại đường, mỗi câu trả lời mang nhãn tin cậy | Agent chọn đường cho mọi câu: metric chứng nhận qua compiler (`query_metric`), SQL agent viết có kiểm và bỏ phiếu, tài liệu; nhãn theo đường yếu nhất |
| Q4 | Data Space là đơn vị cấu hình | Có; triển khai nhiều khách bằng cấu hình Data Space, không sửa mã |
| Q5 | Agent là cấu hình, kỹ năng là năng lực đã đăng ký | Mọi câu hỏi do agent lập kế hoạch và viết câu trả lời; mã chỉ giữ chốt; T2–T3 luôn qua eval và người duyệt |
| Q6 | Quyền kiểm trước khi sinh | Bất biến 13 |
| Q7 | Phân tích sâu là tính năng hạng nhất | F3, một phần |
| Q8 | Sản phẩm của phân tích là đối tượng bền | Hội thoại lưu ở server; phiên phân tích có ô, snapshot, chia sẻ, báo cáo phiên; monitor; báo cáo theo lịch |
| Q9 | Eval riêng theo Data Space là cổng phát hành | Bộ eval theo Data Space, chạy mỗi đêm; triển khai agent và kỹ năng cần lượt eval đạt ([evaluation](design/evaluation.md)) |
| Q10 | Giữ mười hai bất biến V2, thêm 13–17 | §9 |

## 9. Bất biến

"Có" là mã đang giữ; "một phần" ghi phần chưa giữ, phần ấy là việc mở.

| # | Bất biến | Mã giữ |
| --- | --- | --- |
| 1 | Chat chỉ là một giao diện: monitor, báo cáo theo lịch, API và MCP là công dân hạng nhất | Có: lịch Temporal (`worker_agent/schedules/`), `monitor_runs.py`, `report_runs.py`, `POST /mcp` |
| 2 | Raw bất biến. Dữ liệu nạp vào không bị ghi đè; dữ liệu truy vấn tại chỗ lưu câu truy vấn, thời điểm, hash kết quả | Có: bucket khoá đối tượng (`da-ingest`, `da-raw-docs`, `da-raw-crawl`, `da-snapshots`), bảng nạp theo phiên bản, `query.query_run`, biên nhận |
| 3 | Dữ liệu có cấu trúc không đi chunk hay embedding; chỉ metadata được index | Có: ô bảng tài liệu là `document.table_cell`, số trong bảng đọc bằng SQL |
| 4 | Chunk chỉ phục vụ truy hồi | Có |
| 5 | LLM đề xuất, kiểm tra tất định và người quyết | Có: đề xuất vào "Cần bạn"; người tạo không tự duyệt khi tổ chức chưa bật `allow_self_approval` (mặc định tắt, chỉ quản trị đổi, mỗi lần tự duyệt có dòng audit; trigger `org.two_people` giữ ở CSDL) |
| 6 | LLM không tính số: mọi số từ SQL/Python đã chạy hoặc phép tính tất định | Có: câu chữ chỉ dùng thẻ `{{F<n>}}`, server điền và kiểm |
| 7 | Planner không tưởng tượng tool; viết SQL/Python bên trong tool đã đăng ký là hợp lệ, nhãn EXPLORATORY | Có: `agentic/plan.py` từ chối tool ngoài registry |
| 8 | Provenance bắt buộc mọi nơi | Một phần: biên nhận niêm phong, `query_run`; phép tính của agent chưa ghi `qa.compute_run` (AL-19) |
| 9 | Point-in-time: kết quả kho là "tại thời điểm truy vấn" và ghi ra | Có: `as_of` của lượt, `available_at` của snapshot |
| 10 | Không last-write-wins: OCC cho mọi tài sản ngữ cảnh | Có: ETag và If-Match (`api/kernel/etag.py`: thiếu If-Match 428, lệch 412) |
| 11 | Không gọi LLM cho mọi cập nhật: luật hoặc thống kê lọc trước | Có: monitor quyết bằng luật, model chỉ giải thích |
| 12 | Agent không tự sửa production: agent, kỹ năng, sửa ngữ nghĩa đều qua eval và duyệt | Có: client thay người dùng không bao giờ duyệt (`api/kernel/auth.py`), `write_source` bị cấm |
| 13 | Quyền kiểm trước khi sinh: ngữ cảnh đưa vào model đã lọc theo quyền người hỏi; truy vấn chạy bằng danh tính người hỏi hoặc principal có RLS/CLS | Có: `agentic/turn/prepare.py`, `query/scope.py`, tool catalog chỉ trả metadata được phép |
| 14 | Mỗi câu trả lời có nhãn tin cậy và mở được tới SQL hoặc tài liệu gốc | Có: `libs/contracts/v1/trust.py`, cột `qa.answer.trust_code` |
| 15 | Truy vấn tại chỗ là mặc định; sao chép chỉ khi cần phiên bản hoặc quản trị yêu cầu, và ghi lý do | Một phần: truy vấn tại chỗ có (`query/executor.py`); job nạp không ghi lý do sao chép |
| 16 | Mọi việc có hợp đồng đầu ra trước khi chạy; vật chất hoá là bước tất định | Một phần: code phân tích khai `outputs`, kiểm trước và sau khi chạy (`agentic/tools/output_check.py`); khối số kiểm cột ở `present_gate.py`; bước của kế hoạch chưa có hợp đồng riêng (F5) |
| 17 | Kế hoạch là DAG kiểm tĩnh; không chạy bước chưa qua kiểm | Có: `agentic/plan.py` (≤ 8 bước, tool có trong registry, không chu trình, tham số đúng kiểu, vừa ngân sách) |

Nhãn tin cậy (bất biến 14), mạnh trước yếu sau; nhãn của câu trả lời là nhãn yếu nhất:

| Mã | Nghĩa |
| --- | --- |
| `VERIFIED` | Truy vấn steward đã duyệt cho đúng câu hỏi này |
| `GOVERNED` | Metric chứng nhận đọc qua compiler, trong một data product |
| `DERIVED` | Tính tất định từ các số ít nhất `GOVERNED` (tỷ trọng, mức đổi, tổng) |
| `EXPLORATORY` | SQL model viết, metric chưa chứng nhận hoặc ngoài data product, dự báo thử nghiệm |
| `DOCUMENT` | Tài liệu của Data Space nói, trích từng đoạn |
| `INSUFFICIENT` | Không có căn cứ: từ chối, hỏi lại, số bị che hoặc ngoài thời gian |

## 10. Chỉ số sản phẩm

Mục tiêu khởi đầu, chỉnh sau baseline. Cách đo và ngưỡng của cổng: [design/evaluation.md](design/evaluation.md).

| Nhóm | Chỉ số | Mục tiêu |
| --- | --- | --- |
| Đúng | Độ đúng theo result set trên bộ eval mỗi Data Space, tách theo nhãn | `VERIFIED`/`GOVERNED` ≥ 0,95; `EXPLORATORY` báo cáo, tăng dần |
| Đúng | Số trong câu trả lời không có trong result set hoặc bằng chứng | 0 |
| Trung thực | Từ chối hoặc hỏi lại đúng lúc | ≥ 0,9 |
| Phủ | Tỷ lệ câu đi `VERIFIED` + `GOVERNED` | Tăng theo tuần (đo vòng học) |
| Học | Đề xuất được duyệt / tổng đề xuất | Báo cáo; thấp nghĩa là đề xuất nhiễu |
| An toàn | Truy cập vượt quyền qua agent (test cách ly, red team) | 0 |
| Chủ động | Cảnh báo có hành động / tổng cảnh báo | Báo cáo; hơn 1 cảnh báo cho một sự kiện gốc là lỗi |
| Dùng | Người dùng hoạt động tuần; câu hỏi lặp lại thành verified query | Báo cáo |

Chất lượng đứng trước độ trễ và token: không từ chối thay đổi vì chậm hơn hay tốn hơn ([D37](DECISIONS.md)).

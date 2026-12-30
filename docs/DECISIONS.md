# Sổ quyết định

Mỗi dòng một quyết định của chủ sản phẩm. Dòng chỉ được thêm, không sửa nội dung: quyết định bị thay thì đổi
trạng thái thành `thay bởi D<n>`, quyết định không còn hiệu lực thì `bỏ`. `chờ` là câu hỏi chưa chốt. File
thiết kế ghi kết quả của quyết định và link tới ID ở đây.

## 1. Quyết định

| ID | Ngày | Quyết định | Vì sao | Trạng thái |
| --- | --- | --- | --- | --- |
| D1 | 06/10/2026 | Năng lực model chọn bằng `make bench` + eval theo Data Space, không theo bảng xếp hạng | Model là trần chất lượng | thay bởi D38 |
| D2 | 06/10/2026 | Dời nghiệm thu dầu/vàng 27/10, cả đội vào R0 rồi R1; backlog trên Linear | R0 phải xong trước mọi đo đạc | bỏ: sản phẩm tổng quát (D21), không còn POC dầu/vàng; làm một mình từ 01/11, backlog ở repo, Linear không dùng |
| D3 | 06/10/2026 | Khách thiết kế đầu tiên: tổ chức cấm egress, dữ liệu phân tán, có chủ metric | Data Space và eval đầu tiên phải là dữ liệu thật | chờ |
| D4 | 06/10/2026 | Semantic model là mô hình nội bộ, import/export YAML theo dạng mở, không nhúng engine ngoài | Nhận semantic từ dbt và kho của khách | hiệu lực: YAML dạng MetricFlow (`make semantic-export`, `make semantic-import`) |
| D5 | 06/10/2026 | Quản lý được bật phân tích sâu, kế hoạch dạng mục lục, xác nhận ngân sách một lần | Quản lý cũng cần câu "vì sao" | chờ |
| D6 | 06/10/2026 | Monitor tự gửi kênh ngoài sau khi người nhận duyệt lần đầu | Tránh gửi nhầm ra ngoài | bỏ: mỗi người chọn kênh nhận cảnh báo của mình, thẻ ngoài không mang số (BR-68) |
| D7 | 06/10/2026 | SOP agent tự lưu dùng được cho chính người đó trước khi duyệt, nhãn "cá nhân" | Học nhanh mà không lộ cho người khác | chờ |
| D8 | 06/10/2026 | Hoãn gói Publisher (bán data product, entitlement, API dữ liệu) | Chưa có khách là nhà cung cấp dữ liệu | hiệu lực |
| D9 | 06/10/2026 | Workspace (phiên phân tích có ô, có phiên bản) thay Thread/Notebook/Report | Một bề mặt cho analyst | hiệu lực |
| D10 | 06/10/2026 | Kênh cho quản lý: Zalo, Teams, email trước; mobile sau khi có ít nhất 2 khách trả tiền | Quản lý sống trong kênh chat | hiệu lực: email và Teams có, Zalo chưa |
| D11 | 06/10/2026 | Thử giá theo kết quả cho ingestion ở pilot | Đo tỷ lệ ngoại lệ cần người | chờ: chưa có pilot |
| D12 | 06/10/2026 | Phơi Data Space qua MCP cho coding agent | Chi phí thấp, giá trị sớm cho analyst | hiệu lực: `POST /mcp` |
| D13 | 01/11/2026 | Bỏ hẳn gói ngành (P09, UC-09-01…05): module, schema `pack`, màn | Sản phẩm tổng quát | hiệu lực; thiết kế hệ thống vẫn mô tả, checklist khai `na` |
| D14 | 13/12/2026 | Bỏ hẳn kho riêng cho lãnh đạo (P16, UC-16-01…06), không để endpoint 501: module `exec`, năng lực `exec_vault`, schema `exec`, vai trò, khoá Transit, màn | Không worker, không người dùng | hiệu lực; thiết kế hệ thống vẫn mô tả, checklist khai `na` |
| D15 | 11/10/2026 | `/v1/data-products` là một tài nguyên, trường `layer` = `published` (P06) hoặc `context` (P07); hai dòng `POST /v1/data-products` của A2 là một thao tác | Một sản phẩm dữ liệu, hai lớp | hiệu lực |
| D16 | 21/10/2026 | Bỏ Neo4j và mở rộng truy hồi theo đồ thị (LightRAG) | Không ai đọc; chi phí GPU và vận hành | hiệu lực |
| D17 | 21/10/2026 | Bước LLM của tri thức (xung đột, biên soạn trang, trích có cấu trúc, đề xuất schema thu thập) chạy ở worker-agent, không ở worker-ingest hay crawler | worker-agent giữ cổng model; crawler là khối duy nhất nói chuyện với internet | hiệu lực |
| D18 | 21/10/2026 | Bỏ kiểm duyệt nội dung bằng LLM ở tầng Silver và tóm tắt chunk, tài liệu | Không có giá trị đo được | hiệu lực |
| D19 | 21/10/2026 | Khối `crawler` mới trên schema `acquire` thay web-crawler cũ; connector không LLM vào worker-ingest | Một khối ra internet, có egress proxy | hiệu lực |
| D20 | 01/11/2026 | Xoá mọi service cũ không còn tác dụng (sandbox-executor, platform-workers, model-service, auth_api, MongoDB, Neo4j, Grafana, Jaeger…); giữ Kafka, Langfuse, ClickHouse vì là đích của thiết kế | Không giữ mã chết | hiệu lực |
| D21 | 01/11/2026 | Sản phẩm tổng quát; xoá mọi dữ liệu mẫu theo ngành; AdventureWorksDW (`DS-AW`) là bộ dữ liệu kiểm thử; ví dụ và test mới dùng AdventureWorks | Tập trung vào sản phẩm chung | hiệu lực |
| D22 | 02/11/2026 | Duyệt hai người: người tạo không tự duyệt khi tổ chức chưa bật `allow_self_approval`; mặc định tắt, chỉ quản trị đổi, mỗi lần tự duyệt có audit | Bất biến 5 | hiệu lực |
| D23 | 02/11/2026 | Code model viết chạy trong pod `python-sandbox` (không mạng ra, fs chỉ đọc, không bí mật); không lấy hardening trong tiến trình làm biên | Bốn lượt rà bảo mật phá được sandbox trong tiến trình | hiệu lực |
| D24 | 02/11/2026 | Agent động: kế hoạch cho từng câu, đồ thị node, tool mở, câu trả lời là khối có kiểu với số server điền | Bỏ kế hoạch cố định sáu bước và bố cục cố định | hiệu lực |
| D25 | 12/11/2026 | Governed-first: câu một metric đi đường governed, agent chỉ cho câu nhiều bước (blueprint ADR-50) | Đo: governed đúng hơn, rẻ hơn nhiều trên câu đơn | thay bởi D36 |
| D26 | 12/11/2026 | Dataset theo phiên bản: bảng `__v<n>` + view tên cũ + snapshot Parquet có checksum; không `DROP` (ADR-51) | Bất biến 2 và 9; biên nhận tái lập được | hiệu lực |
| D27 | 12/11/2026 | Mã nhãn tin cậy `trust_code` lưu trên câu trả lời và biên nhận cho mọi đường (ADR-52) | Một shape cho frontend và eval | hiệu lực |
| D28 | 12/11/2026 | Docling là bộ trích tài liệu; bảng là phần tử, bảng, ô; số trong bảng đọc bằng SQL (ADR-53) | Bất biến 3 | hiệu lực: cụm chạy Docling (D78), mặc định trong mã là bộ đọc cũ; bake-off 30 tài liệu chưa chạy |
| D29 | 12/11/2026 | DuckDB trong sandbox và cho snapshot; gVisor RuntimeClass cho sandbox (ADR-54 của blueprint) | Tính trên Parquet/Arrow; cách ly mạnh hơn | hiệu lực: DuckDB có; gVisor chưa |
| D30 | 12/11/2026 | Chất lượng dữ liệu là cổng: `quality_state = blocked` chặn số ra; hợp đồng dataset tối thiểu (ADR-55) | Số từ dữ liệu hỏng không được ra | hiệu lực |
| D31 | 12/11/2026 | Outbox có `attempts`, backoff và dead letter; mỗi sự kiện xử lý riêng (ADR-56) | Một handler lỗi từng chặn cả lô mãi mãi | hiệu lực |
| D32 | 12/11/2026 | Eval chạy mỗi đêm với model thật trên snapshot cố định; ngưỡng chỉ chốt từ lượt chạy thật (ADR-57) | Ngưỡng `provisional` không phải cổng | hiệu lực: lịch `nightly-evals` có; snapshot cố định và ngưỡng chốt chưa |
| D33 | 12/11/2026 | YAML semantic theo `dbt-semantic-interfaces` (ADR-58) | Chuẩn mở có sẵn | bỏ: giữ YAML nội bộ dạng MetricFlow (D4) |
| D34 | 12/11/2026 | Đóng băng bề ngang: không schema, màn, connector mới trước cổng P0 (ADR-59) | Tập trung vào câu một con số | bỏ: hết hiệu lực khi làm checklist thiết kế từ 10/12 |
| D35 | 16/11/2026 | Dữ liệu thật là NYC TLC Trip Record (`DS-TLC`, snapshot `TLC-2024Q1`) thay NYC 311; bộ kiểm thử là `DS-AW` + `DS-TLC` | Cổng NYC 311 trả 403 cho máy dev; TLC có checksum | hiệu lực |
| D36 | 25/11/2026 | Agent trả lời mọi câu hỏi: đọc câu, chọn đường, viết câu trả lời. Mã chỉ giữ chốt: quyền, phạm vi dòng, che cột, mục đích, SQL chỉ đọc và danh sách bảng, thẻ số, nhãn tin cậy, kiểm kế hoạch, cổng chất lượng, ngân sách; compiler là tool. Model hỏng thì lỗi rõ, không có đường luật. Làm theo hai đợt đo bằng `make agent-eval`: đợt 1 mọi câu vào agent, đợt 2 xoá rule reader, mẫu câu, đường governed cũ | Câu trả lời do mã quyết dễ gãy | hiệu lực: cả hai đợt xong |
| D37 | 02/12/2026 | Chất lượng câu trả lời ngang Claude, ChatGPT là mục tiêu; không từ chối thay đổi vì độ trễ hay token | Đánh đổi chất lượng lấy chi phí đã làm hỏng câu trả lời | hiệu lực |
| D38 | 11/12/2026 | Model agent-main là QuantTrio/Qwen3.6-35B-A3B-AWQ trên vLLM, cửa sổ 32k; đổi model là quyết định của chủ sản phẩm (`LLM_ROLE_MODELS` cho một lần deploy) | Model là trần chất lượng | hiệu lực |
| D39 | 12/12/2026 | Cột mới ở nguồn: job nạp mặc định dừng ghi, bản ghi vào DLQ, yêu cầu HITL cho chủ nguồn; job đã chọn `accept_new_columns` giữ nguyên (AC-04-06-03) | Theo thiết kế, không theo lối tắt | hiệu lực |
| D40 | 12/12/2026 | Cùng một bảng nguồn là một dataset riêng trong mỗi Data Space dùng nó, mỗi space tự bật và tự che (AC-04-04-03) | Quyền và che theo space | hiệu lực |
| D41 | 12/12/2026 | Dữ liệu nạp vào schema riêng của từng Data Space thay schema `workspace` chung (AC-04-06-05) | Cách ly theo space | hiệu lực một phần: bảng nạp vào `ws_<id>`; upload, pipeline, bảng dẫn xuất vẫn ở `workspace` |
| D42 | 13/12/2026 | Ghi ngược chỉ cho nguồn PostgreSQL, chỉ bảng trong `writeback_tables`, qua tài khoản `writeback_secret_ref`; snapshot đích vào MinIO, bảng staging ở CSDL khách luôn bị xoá; lô 5 000 dòng, kiểm tổng, upsert theo khoá, không xoá; đích đổi từ lúc xem trước thì huỷ | Phạm vi hẹp, an toàn | hiệu lực |
| D43 | 13/12/2026 | Data Space có tên trong `consumers` của một data product đã xuất bản được đọc dataset của nó, chỉ đọc, chính sách cột và che của bên cung cấp vẫn áp | Dùng chung mà không chép | hiệu lực |
| D44 | 13/12/2026 | Công thức metric đọc cột bị che hoặc ẩn với người chạy `:preview` là lỗi định nghĩa, nêu tên cột, không chứng nhận được (AC-07-01-04) | Metric không được tính khác nhau theo người | hiệu lực |
| D45 | 13/12/2026 | Câu trả lời dùng metric ngoài data product đang hoạt động mang nhãn "Ngoài phạm vi data product" và vẫn có biên nhận | Biên nhận cho mọi câu | hiệu lực |
| D46 | 13/12/2026 | Chênh lệch đáng kể giữa tài liệu và dữ liệu lúc trả lời mở một xung đột có cả hai khẳng định; mất nguồn giữa chừng thì xung đột chờ dữ liệu | Không chọn số âm thầm | hiệu lực |
| D47 | 13/12/2026 | Phiên bản metric mới được chứng nhận thì tạm dừng monitor đọc nó, chủ monitor nhận đề xuất chuyển trong "Cần bạn" | Monitor không đổi nghĩa âm thầm | hiệu lực |
| D48 | 13/12/2026 | Lượt agent chạm ngân sách thì chờ: HITL loại `budget` (+50 %); duyệt thì chạy tiếp, từ chối hoặc hết hạn thì thất bại | Người quyết chi thêm | hiệu lực |
| D49 | 13/12/2026 | `na`: bản tin theo lịch sự kiện (UC-08-08), hợp nhất và liên kết thực thể (UC-14-05), Monte Carlo công thức và sổ dự báo (UC-15-07, UC-15-08); API giữ 501, màn bị gỡ | Đặc thù ngành, không handler | hiệu lực |
| D50 | 13/12/2026 | Kết luận báo cáo ("điều gì đổi, vì sao, cần quyết gì") do server viết tất định, theo nhóm quyền, không khẳng định nhân quả | Bất biến 6 | hiệu lực |
| D51 | 13/12/2026 | Dự báo đa biến có biến ngoại sinh chung (ngày lễ, metric chứng nhận khác), kiểm rò rỉ theo thời điểm biết, xác nhận trong "Cần bạn" | Để what-if là thật | hiệu lực |
| D52 | 13/12/2026 | Cấu hình model lúc chạy (`model_config`): worker đọc cấu hình đang hoạt động theo việc, cổng eval không lùi theo Data Space, model dự phòng, chuyển ra model ngoài theo phân loại dữ liệu có ghi nhận; `LLM_ROLE_MODELS` chỉ là mặc định | Đổi model không cần deploy | hiệu lực |
| D53 | 13/12/2026 | Agent gọi agent bản gọn: allowlist, quyền giao nhau, chặn vòng qua chuỗi cha, sâu tối đa 3, hạn của con thành lỗi có cấu trúc, chi phí con cộng vào cha | Giới hạn rủi ro uỷ quyền | hiệu lực |
| D54 | 13/12/2026 | Giám sát hệ thống bằng luật Prometheus + Alertmanager gọi webhook của api; không Grafana, không Loki | Ít thành phần | hiệu lực |
| D55 | 13/12/2026 | Keycloak là nguồn danh bạ (LDAP, AD, OIDC); job đọc admin API mỗi 15 phút, thu hồi phiên người bị gỡ, cảnh báo sau 10 giờ không đồng bộ, hạ quyền thấp nhất sau 24 giờ | Một nguồn định danh | hiệu lực |
| D56 | 13/12/2026 | Mọi ngưỡng cấu hình được, không viết cứng (trọng yếu hồi tố BR-120, bảng lớn > 1 triệu dòng, hạn DSR 30 ngày, SLA thu thập, nội suy chuỗi ≤ 2 kỳ); thêm mức tự chủ thứ tư "Hỏi khi mơ hồ" bằng migration | Mỗi tổ chức một ngưỡng | hiệu lực; mức thứ tư chưa có (CHECK `autonomy` còn ba giá trị) |
| D57 | 13/12/2026 | Năm quy tắc kỹ thuật: dùng thư viện mở thay vì tự viết; nhắm nhanh hơn nhiều lần; xoá được một nửa mã mà không gãy; mỗi lỗi đã sửa thành property test; bất biến ngầm được viết ra và chứng minh hoặc bác bỏ | Mã tự viết lặp lại thư viện đã cài | hiệu lực; không vượt D37 |
| D58 | 16/12/2026 | Quy tắc làm việc `CLAUDE.md` §8b: nửa số dòng, spec duyệt trước, mẫu thiết kế có tên, agent dọn, agent giám sát, xoá thiết kế cũ cùng commit, frontend theo thiết kế mới trên Tailwind 4 + shadcn/ui (HeroUI gỡ 17/12) | Giữ repo gọn và một thiết kế | hiệu lực |
| D59 | 06/10/2026 | Sàn phát hành: ≥ 20 case đóng băng cho mỗi agent, 100–150 case cho mỗi Data Space pilot, ≥ 20 % case phải từ chối hoặc hỏi lại, `unsupported_number_rate` = 0 | Cổng phải có case thật và có câu không được trả lời | hiệu lực; chỉ tiêu VERIFIED+GOVERNED ≥ 60 % và TTFT đường governed bỏ cùng D36 |
| D60 | 06/10/2026 | Nhãn tin cậy của câu trả lời là nhãn yếu nhất trong các phần nó dùng (bất biến 14) | Một phần yếu làm cả câu yếu | hiệu lực |
| D61 | 12/10/2026 | `subject_hash` của DSR là HMAC theo từng tổ chức, khoá `DSR_SUBJECT_KEY` | Không dò ngược được người, không nối được giữa tổ chức | hiệu lực |
| D62 | 12/10/2026 | Mỗi schema có outbox riêng, kể cả `audit` | Sự kiện đi cùng giao dịch của chính schema đó | hiệu lực |
| D63 | 01/11/2026 | Seed tài liệu DS-AW sinh bằng bộ đọc cũ; xử lý lại một tài liệu thì đọc lại bằng bộ đọc đang chạy | — | hiệu lực |
| D64 | 02/11/2026 | Không hiện SQL trong bước hay khối trả lời; SQL lấy qua `GET /v1/query-runs/{id}/sql` (cần `view_detail`, có ghi kiểm toán) | Xem SQL là một quyền riêng | hiệu lực |
| D65 | 02/11/2026 | Không có nút thích/không thích; chip bộ lọc chỉ để đọc | — | thay bởi D105 |
| D66 | 03/11/2026 | Dự báo huấn luyện dưới danh nghĩa chủ metric; model chỉ được dùng khi MASE < 1 trên ≥ 6 điểm cắt; LLM không chọn thuật toán | Dự báo phải hơn ngây thơ và có người chịu trách nhiệm | hiệu lực |
| D67 | 12/11/2026 | Không xuất PDF; báo cáo mặc định là HTML | — | hiệu lực |
| D68 | 12/11/2026 | Luật chất lượng dùng tên và dạng kết quả của Great Expectations, không cài GX; Soda bị loại vì giấy phép ELv2 | Từ vựng chuẩn, không thêm engine | hiệu lực |
| D69 | 12/11/2026 | Snapshot giữ mọi cột; chính sách cột và che áp lúc đọc | — | hiệu lực |
| D70 | 12/11/2026 | Màn chọn connector chỉ hiện loại đã có driver | — | hiệu lực |
| D71 | 16/11/2026 | Dữ liệu NYC TLC và văn bản vbpl chỉ dùng đánh giá nội bộ, không phân phối lại | Điều khoản của nguồn | hiệu lực |
| D72 | 19/11/2026 | Chống lặp (`Idempotency-Key`) và giới hạn tần suất đóng khi Redis hỏng: trả 503; `API_REDIS_FAIL_OPEN` chỉ cho dev | Mở khi hỏng là cho ghi hai lần | hiệu lực |
| D73 | 23/11/2026 | OCR là Tesseract `vie+eng`; RapidOCR chỉ có trong ảnh để chạy bake-off | — | hiệu lực |
| D74 | 24/11/2026 | SQL khám phá: 6/6 ứng viên cùng kết quả mới trả lời thẳng; 3/6–5/6 trả lời kèm lời nhắc kiểm; ≤ 2/6 không đưa số, hỏi lại | Đo: 4/6 và 5/6 chưa lần nào đúng | hiệu lực |
| D75 | 02/12/2026 | Ngân sách lượt agent: 200 000 token, 600 s, 16 bước; chế độ sâu 400 000 token, 1 200 s, 24 bước | Đủ cho câu nhiều bước (D37) | hiệu lực |
| D76 | 13/12/2026 | Monitor có ba loại luật, chạy thử trên 12 kỳ trước khi bật (UC-08-01); thẻ sao chép ra kênh trong ≤ 10 s p95 (UC-08-06) | — | hiệu lực |
| D77 | 13/12/2026 | Mỗi tool khai `knowledge_modes`; câu hỏi theo số đã nộp hay theo thời điểm chỉ chạy tool đọc đúng cách đó | Không trả số hiện tại cho câu hỏi về kỳ đã chốt | hiệu lực |
| D78 | 13/12/2026 | Docling là bộ đọc chạy ở mọi cụm (`DOC_EXTRACTOR=docling`) trước khi có bake-off DI-05; mặc định trong mã vẫn là bộ đọc cũ | — | hiệu lực |
| D79 | 13/12/2026 | Bộ nối MCP client (`tools/mcp.py`) giữ nhưng không nối vào agent | Chỉ test gọi nó | chờ: nối vào tool của agent hay xoá cùng `tools/plan.py` (AE-25)? |
| D80 | 17/12/2026 | Màu giao diện chỉ lấy từ bảng `--palette-1..8` (tám sắc cùng độ sáng) | Một hệ màu | hiệu lực |
| D81 | 18/12/2026 | Bốn ứng dụng một bản build; host chọn bằng `VITE_APP_HOSTS`, không có thì theo tiền tố đường dẫn; `analysis` là tên khác của `analyst` | Một bản deploy, mỗi ứng dụng một địa chỉ | hiệu lực |
| D82 | 18/12/2026 | Nhãn nhóm của sidebar viết small caps, ngoại lệ của quy tắc chữ | — | chờ: giữ ngoại lệ này không? |
| D83 | 19/12/2026 | `inbox.hitl_request` ghi chủ thể của nó; danh sách yêu cầu lọc theo chủ thể, có `can_decide` (migration v3_0088) | — | hiệu lực |
| D84 | 19/12/2026 | Nghiệm thu R0 bằng eval thật, không bằng biên bản ký | Số đo là bằng chứng | hiệu lực |
| D85 | 19/12/2026 | Icon: bộ `Icon` riêng và `lucide-react` đang cùng dùng | Hai nguồn icon | chờ: chọn một bộ? |
| D86 | 19/12/2026 | `forecast_metric` hiện dự báo của model nháp với nhãn EXPLORATORY, trong khi spec ghi model nháp "không bao giờ hiện" | Mã và spec lệch | chờ: hiện có nhãn hay không hiện? |
| D87 | 19/12/2026 | `AGENT_PYTHON_SANDBOX=local` vẫn còn, trong khi chiến lược ghi bỏ chạy code trong tiến trình (D23) | Mã và quyết định lệch | chờ: xoá chế độ `local`? |
| D88 | 19/12/2026 | Bộ SEC EDGAR (EV-02, EV-04, EV-06, EV-07) | CLI thu đã có, Data Space chưa | chờ: giữ bộ SEC hay bỏ? |
| D89 | 19/12/2026 | Hai người giải mù ≥ 150 case, đánh dấu `human_verified` (EV-17) | Cần người ngoài | chờ: làm hay bỏ? |
| D90 | 19/12/2026 | Analyst Workspace: plan canvas, inspector, cây artifact (IA-02) | — | chờ: làm hay bỏ? |
| D91 | 19/12/2026 | Ba vai (người hỏi, người dựng, quản trị) thay 11 vai mặc định, cùng tab lịch sử (PL-26, UI-16, UI-17) | Spec ba vai và lịch sử | chờ: duyệt spec? |
| D92 | 19/12/2026 | Outbox qua Debezium thay relay của worker-agent (PL-24) | Relay là đường duy nhất đang chạy | chờ: chuyển hay giữ relay? |
| D93 | 19/12/2026 | Lịch sử git còn đoạn chép từ nguồn giấy phép hạn chế (RES-35) | Rủi ro khi giao mã ra ngoài | chờ: viết lại lịch sử hay giữ? |
| D94 | 19/12/2026 | `THIRD-PARTY-NOTICES.md` được giữ trong repo, sinh bằng `make licenses` và commit cùng thay đổi requirements; bản xoá ở `82c1854d` được sinh lại | Danh sách giấy phép đi cùng mã phát hành (PL-15) | hiệu lực |
| D95 | 19/12/2026 | Repo là thiết kế duy nhất; Claude Doc thiết kế hệ thống (Bj37w3AihkBFvQzPZxcrBc) là bản yêu cầu đã chụp (UC/AC/BR/ADR-28…49 qua docs/design/checklist/design-snapshot.json); lệch thì repo đúng, chỗ lệch ghi ở đây | Hai nguồn cùng nhận là chuẩn | hiệu lực |
| D96 | 19/12/2026 | Quy ước tài liệu: một chủ đề một file, thiết kế viết hiện trạng, spec ở docs/specs/ chờ chủ sản phẩm nhận xét rồi mới sửa, xong thì gộp và xoá; quy ước ở docs/README.md §2 | Mỗi lần đổi hướng từng đẻ thêm một bộ tài liệu | hiệu lực |
| D97 | 19/12/2026 | Mọi thay đổi không tầm thường: viết spec, dừng, sửa sau khi chủ sản phẩm nhận xét | Chủ sản phẩm quyết trước khi mã đổi | hiệu lực |
| D98 | 19/12/2026 | Backlog chỉ giữ việc mở; dòng xoá khi xong | Việc xong tra `git log` | hiệu lực |
| D99 | 18/12/2026 | Không có trang việc chờ riêng: yêu cầu HITL ghi đối tượng của nó (`subject_kind`, `subject_id`, do bên mở yêu cầu tính) và hiện trên trang đối tượng cho mọi người đọc được Data Space, nút quyết định theo `can_decide`; danh sách đầy đủ ở chuông và Trang chủ | Việc cần quyết nằm cạnh thứ nó đổi; bên tạo yêu cầu biết rõ đối tượng, lọc và kiểm quyền ở server | hiệu lực |
| D100 | 19/12/2026 | Lịch sử hội thoại (UI-16): không có thư mục (Phiên làm việc đã gom theo chủ đề); xoá là ẩn (`deleted_at`) và khôi phục được, biên nhận giữ nguyên; kênh `api` ẩn mặc định, trang tất cả hội thoại lọc để xem; `PATCH /v1/conversations/{id}` không bắt `If-Match` vì ETag của chi tiết băm cả trạng thái lượt hỏi, nên ghim hay đổi tên lúc đang chạy sẽ luôn lệch | Eval và client API ghi hàng trăm hội thoại không tiêu đề; biên nhận là bằng chứng nên không mất theo hội thoại; ETag lệch làm ghim hỏng khi lượt đang chạy | hiệu lực |
| D101 | 20/12/2026 | Thao tác hàng loạt trên agent không có route riêng: client gọi `:lock`, `:unlock`, `:retire` từng agent, lần lượt, và ghép tên agent với lý do bị từ chối | Mỗi agent có chủ, quyền và lý do từ chối riêng; một route gộp phải trả kết quả từng dòng, đúng thứ client đã có | hiệu lực |
| D102 | 20/12/2026 | Không có thao tác tạm dừng agent; tạm dừng là của lượt chạy | Khoá đã dừng mọi lượt và trigger; hai trạng thái dừng cho agent làm người dùng lẫn lộn | hiệu lực |
| D103 | 20/12/2026 | Đích của trigger `agent_call` là `condition.agent_id`, không thêm cột | Điều kiện đã là chỗ trigger khai tham số; `PUT triggers` và `:retire` kiểm đích ở đó | hiệu lực |
| D104 | 20/12/2026 | `PATCH /v1/agents/{id}` bắt buộc `If-Match` (thiếu thì 428, lệch thì 412) | ETag băm cả agent kèm lượt chạy, nên ghi mù có thể đè thay đổi của người khác | hiệu lực |
| D105 | 20/12/2026 | 👍/👎 trên mọi câu trả lời; mỗi người một đánh giá hiện hành; báo sai không bị thay; phản hồi đã xác nhận vào bộ eval được chấm ngay. Lệch bản yêu cầu: báo sai, và lượt 👎 chạm ngưỡng, bắt đầu ở `in_review` chứ không `open` (AC-01-05-01), vì đó là dòng người duyệt quyết | Phản hồi người dùng là nguồn ca eval thật | hiệu lực |
| D106 | 20/12/2026 | Mẫu agent là bản chụp, không chứa `data_scope`; mẫu builtin nằm trong code, không ghi vào bảng | Mẫu không được mang dữ liệu ra khỏi Data Space hay đổi theo agent gốc; tổ chức mới tạo dưới `svc_org` không ghi được schema `agent` (ADR-28) | hiệu lực: [agent](design/agent.md) §18 |
| D107 | 20/12/2026 | Câu gợi ý của agent không theo phiên bản cấu hình; hỏi theo agent chỉ thu hẹp phạm vi, người hỏi vẫn là người | Câu gợi ý không đổi cách agent làm việc nên không cần phiên bản, đánh giá hay triển khai; phạm vi của agent chỉ giao với quyền người hỏi (bất biến 13) | hiệu lực: [agent](design/agent.md) §19 |
| D108 | 21/12/2026 | DF-29 thêm hai loại luật chất lượng. `time_order` mượn tên expectation so-cặp-cột của GX; `decimal_precision` **không có** trong GX Core 1.x nên giữ hình dạng kết quả GX như một mở rộng (bất biến §8.1 nới từ "GX Core" sang "GX Core cộng hai kind trong hình dạng GX") | qData có 8 loại, ta thiếu hai; so cột↔cột và số chữ số thập phân là kiểm thật, GX Core không phủ hết | hiệu lực: [data](design/data.md) §8.1 |
| D109 | 21/12/2026 | Kết nối CSDL là bản ghi riêng (`catalog.connection`), thuộc một Data Space, có `shared` để dùng chung trong tổ chức; nguồn giữ bản sao do trigger chép | Ai chọn được kết nối thì đọc được mọi thứ tài khoản đó đọc được, nên việc chia sẻ do nơi sở hữu bật; giữ bản sao để các nơi đọc nguồn không phải đổi | hiệu lực |
| D110 | 21/12/2026 | Đổi máy chủ hoặc cổng của kết nối phải nhập lại tài khoản; đường dẫn tài khoản api tự lưu không nhận từ người gọi; đường dẫn do người vận hành tạo chỉ dùng cho một máy chủ | Ai sửa được kết nối có thể trỏ nó sang máy của mình để lấy mật khẩu đang lưu | hiệu lực |
| D111 | 21/12/2026 | Thực thể chỉ đổi qua duyệt: thay đổi chờ trong đề xuất `entity` và trên dòng (`semantic_entity.pending_change`), một thay đổi một lúc; bảng và cột khoá khoá lại khi đã có chiều, measure hay chỉ số dùng; nạp YAML bỏ qua thực thể đang chờ. Thay đổi chờ mang `request_id` của yêu cầu và `proposal_id` của đề xuất: chỉ đúng yêu cầu, đúng đề xuất mới kết thúc nó (quyết định, kiểm trượt, hết hạn), và thay đổi chưa thành đề xuất sau một giờ thì hết chặn; bản nháp ngừng dùng ngay, không qua duyệt | Thực thể quyết định agent nối và đếm theo gì, nên đổi nó phải qua người thứ hai như quan hệ; đổi khoá dưới chỉ số đang dùng làm sai số liệu mà không ai thấy; `svc_context` không đọc được inbox nên trạng thái chờ ghi ngay trên dòng; sự kiện giao ít nhất một lần nên thay đổi cần danh tính, không thì quyết định phát lại mở khoá thay đổi mới, còn đề xuất hết hạn hay sự kiện mất thì khoá thực thể mãi; bản nháp chưa từng tới agent nên bỏ nó không cần người thứ hai | hiệu lực: [api](design/api.md) §8.1 |
| D112 | 21/12/2026 | DF-36 "chuẩn kiểu dữ liệu nghiệp vụ" (`context.data_element`): v1 tác giả qua YAML semantic model (không thêm /v1 endpoint → không đụng catalogue A2/A3), **viết như đọc** giống dimension/measure (import ghi thẳng `active`, không vòng duyệt riêng), planner đọc bản `active` làm từ vựng. REST CRUD + FE + FK `data_element_id` trên measure/dimension tách sang DF-36b | Là metadata agent đọc, không vào đường sinh SQL nên không cần cổng duyệt như quan hệ; thêm /v1 và ALTER bảng ngữ nghĩa đang bị nhiều phiên sửa làm chậm và dễ xung đột, tách ra giữ v1 gọn | hiệu lực: [analytics](design/analytics.md) §3.2 |
| D113 | 21/12/2026 | DF-36b: measure/dimension nêu data element qua FK `data_element_id` nullable (không vào compiler); REST CRUD `/v1/data-elements` ở nhóm "Lớp ngữ cảnh" capability `steward`/`ask`, tạo ghi `active`; `:retire` bị chặn `409 in_use` khi còn measure/dimension tham chiếu (guard tham chiếu). Màn FE là DF-36c | FK nullable additive không phá biên dịch; data element là metadata nên CRUD thẳng không proposal; không cho retire thứ đang bị trỏ để định nghĩa measure/dimension không treo | hiệu lực: [analytics](design/analytics.md) §3.2 |
| D114 | 21/12/2026 | "Thêm nguồn" (trước là "Kết nối nguồn") kiểm tra kết nối trước, đạt rồi mới tạo nguồn; đổi schema của nguồn thì phải kiểm tra lại; SQL Server chưa chọn schema thì xét quyền ghi trên mọi schema | Tạo nguồn trước để lại nguồn nháp và bỏ qua địa chỉ sửa lại; tài khoản ghi được ngoài `dbo` lọt qua kiểm tra | hiệu lực: [data](design/data.md) §2.4 |
| D115 | 22/12/2026 | Chiều và measure đổi qua thực thể: một lần gửi gom mọi op thêm, sửa, bỏ (`POST /v1/entities/{key}/parts`); bản nháp ghi ngay, thực thể `active` chờ đề xuất `entity` `action: "parts"`, worker chạy thử từng biểu thức rồi áp tất cả hoặc không gì. Biểu thức khoá khi chỉ số đã chứng nhận hay đang duyệt dùng (cách A): chỉ đổi tên (measure: cả đơn vị), muốn đổi thì tạo measure mới rồi phiên bản chỉ số mới; phần còn được dùng không bỏ được | Chiều và measure là một phần thực thể agent đọc, nên đổi chúng qua cùng vòng duyệt và cùng `pending_change` với thực thể; đổi biểu thức dưới chỉ số đã chứng nhận làm đổi số liệu mà không qua chứng nhận lại, còn phiên bản chỉ số mới thì có backtest và duyệt riêng; bỏ phần đang dùng làm treo chỉ số, từ đồng nghĩa, điều kiện | hiệu lực: [api](design/api.md) §8.1 |
| D116 | 28/12/2026 | Tệp do server tạo (bản xuất câu trả lời, bản xuất kiểm toán) tải qua api: `GET …/{id}/file` stream tệp từ MinIO cho người yêu cầu và ghi audit mỗi lần tải; không còn `download_url` ký sẵn. A1.1 đổi theo | Link ký của MinIO mang máy trong cụm (`*.svc.cluster.local`) nên trình duyệt ngoài cụm không mở được; stream qua api đi cùng đường Kong, cùng bearer token, và audit theo lượt tải thật chứ không theo mỗi lần đọc trạng thái | hiệu lực: [api](design/api.md) §7.11 |
| D117 | 28/12/2026 | Vai trò của agent (planner, responder, …) đổi model lúc chạy bằng model management của chính LiteLLM: api thêm deployment cùng tên vai trò với `order` 1 (`POST /model/new`, `STORE_MODEL_IN_DB`, lưu ở database `litellm`), router của LiteLLM chỉ phục vụ order nhỏ nhất nên dòng của `config.yaml` đứng ngoài tới khi xoá (`/model/delete`). Trạng thái mong muốn là `ai_setting` `model_roles` của tổ chức, reconcile đưa LiteLLM về nó; provider hay chính sách không còn cho phép thì vai trò bị rút và không tự gán lại. Frontier cần thêm `accept_data_exposure` (ghi vào assignment, nên có trong audit); chỉ tổ chức `LLM_GATEWAY_ORG_ID` được gán, và chỉ khi cài đặt có một tổ chức. Rút fail-closed (503 và rollback khi LiteLLM không nhận), reconcile định kỳ, khoá advisory theo tổ chức. Provider on_prem phải phân giải ra địa chỉ riêng (hoặc `LLM_ONPREM_HOSTS`); không chuỗi nào tới LiteLLM là tham chiếu bí mật của nó. Master key chỉ api và LiteLLM giữ, worker dùng virtual key chỉ gọi suy luận; receipt `frontier_used` theo deployment đã trả lời. BR-180 theo lời gọi (định tuyến theo nhãn ngữ cảnh) còn chờ chủ quyết | Cơ chế có sẵn của framework thay vì định tuyến tự viết; worker giữ tên vai trò, không cần deploy; `model_group_alias` qua `/config/update` ít tài liệu và áp theo vòng poll, sinh lại ConfigMap cần quyền k8s và restart. Một LiteLLM phục vụ cả cài đặt nên vai trò không theo tổ chức | hiệu lực: [spec](specs/2026-12-28-ai-providers.md), [agent](design/agent.md) §16 |
| D118 | 30/12/2026 | Chính sách truy cập (ẩn cột, che cột, lọc dòng) là của bảng nguồn, không của một dataset. Đặt ở Data Space của nguồn thì áp cho mọi dataset của bảng, ở mọi Data Space, cả bản sao đã nạp; đặt ở Data Space nhận thì chỉ áp ở đó, cộng thêm và không gỡ được luật gốc. Hai cách che khác nhau trên một cột: luật gốc thắng, còn trong cùng một Data Space thì từ chối truy vấn. Mọi nơi tra chính sách để đọc dữ liệu đọc view `governance.policy_in_force` | Tra theo `dataset_id` thì bản sao đã nạp và bảng gán sang Data Space khác đọc được cột đã che; chép chính sách sang từng dataset thì bản chép lệch khi luật gốc đổi | hiệu lực: [data](design/data.md) §2.3 |

## 2. Họ ID cũ

Các họ dưới đây đóng băng: không cấp số mới. Việc mới dùng `AE`, `DF`, `AL`, `DI`, `EV`, `PL`, `UI`; quyết định
dùng `D<n>`. Lịch sử một ID tra bằng `git log --grep <ID>`.

| Họ | Nghĩa | Nơi ở bây giờ |
| --- | --- | --- |
| `D1`…`D14` | Quyết định của `docs/v3` | §1 |
| `ADR-50`…`ADR-59` của blueprint | Quyết định 12/11/2026 | D25…D34. Trong mã, `ADR-54` là của thiết kế hệ thống (sổ đăng ký tool `agent.tool_def`), không phải D29 |
| `ADR-01`…`ADR-48`, `ADR-54`; `UC-`, `AC-`, `BR-` | Thiết kế hệ thống | Đang dùng; `design/checklist/design-snapshot.json`, [checklist](design/checklist/README.md) |
| `Q1`…`Q10` | Mười quyết định nền của `v3/00` | [PRODUCT](PRODUCT.md) §8 |
| Câu 1–10 của blueprint STRATEGY §1 | Câu hỏi chiến lược | Gộp vào [PRODUCT](PRODUCT.md) §3, §4, §6, §8 |
| `F1`…`F15` | Tính năng của `v3/01` §4 | [PRODUCT](PRODUCT.md) §5.1 |
| "tab 7 F1", "F7" đi với tab | Mục của tab triển khai trong thiết kế hệ thống | Thiết kế hệ thống |
| `T1`…`T3` | Tầng tự thích nghi | [PRODUCT](PRODUCT.md) §7 |
| `L0`…`L5` | Thang tự chủ | [PRODUCT](PRODUCT.md) §6 |
| `F-01` | Dataset có phiên bản, snapshot Parquet | [data](design/data.md) |
| `F-02` | Cổng chất lượng, hợp đồng dataset | [data](design/data.md) |
| `F-03` | Nhãn tin cậy và biên nhận cho mọi đường | [agent](design/agent.md) |
| `F-04` | Router governed-first và ngân sách lượt (router thay bởi D36) | [agent](design/agent.md) |
| `F-05` | Kiểm luật SQL khám phá (`audit_rules.py`) | [agent](design/agent.md) |
| `F-06` | Không số khác không có dữ liệu (`present_gate`) | [agent](design/agent.md) |
| `F-07` | Bảng tài liệu có cấu trúc (Docling) | [documents](design/documents.md) |
| `F-08` | Tìm không dấu, synonym trong truy hồi | [documents](design/documents.md) |
| `F-09` | Phân tích tất định tối thiểu: `insights`, kiểm biểu đồ, biên nhận sandbox, DuckDB | [analytics](design/analytics.md) |
| `F-10` | Dữ liệu thật, bộ vàng, cổng thật | [evaluation](design/evaluation.md) |
| `F-11` | Vận hành tối thiểu: dead letter outbox, backup, `/metrics` | [ARCHITECTURE](ARCHITECTURE.md) §4, §9 |
| `F-12` | Cứng hoá sandbox (gVisor, kiểm nghĩa đầu ra) | [analytics](design/analytics.md) |
| `F-20` | Monitor theo lịch, cảnh báo → điều tra | [analytics](design/analytics.md) |
| `F-21` | Đa lượt: kế thừa slot, viết lại câu nối tiếp | [agent](design/agent.md) |
| `F-22` | Verified query khớp gần đúng | [agent](design/agent.md) |
| `F-23` | Lineage cột bằng sqlglot | [data](design/data.md) |
| `F-24` | Khám phá nguồn khi nạp, kiểu từ catalog nguồn, staging + swap | [data](design/data.md) |
| `F-25` | Chunk theo cấp tiêu đề, cha con | [documents](design/documents.md) |
| `F-26` | Đối chiếu số tài liệu với số SQL (`SOURCE_CONFLICT`) | [documents](design/documents.md) |
| `F-27` | Data Space SEC EDGAR | [evaluation](design/evaluation.md) |
| `F-28` | Luật của metric: chiều bắt buộc, dấu, dẫn xuất | [agent](design/agent.md) |
| `F-29` | Danh tính chạy truy vấn theo người hỏi | [agent](design/agent.md) |
| `F-30` | Trace theo bước, OCC cho PATCH, bước prep thành bản nháp | [agent](design/agent.md) |
| `F-31` | Độ tin cậy hiệu chỉnh | [evaluation](design/evaluation.md) |
| `R0-n` | Sửa nền R0 của `v3/03` | Xong; `git log --grep R0-` |
| `R1-n`, `RES-n`, `AGC-n`, `AN-n`, `RG-n`, `AUD-n`, `GEN-n`, `DA-n`, `IA-n`, `OP-n`, `TM-n`, `FC-n`, `API-n`, `KB-n` | Việc của `v3/04-backlog.md` | Việc còn mở ở [BACKLOG](BACKLOG.md); việc xong tra `git log` |
| `UI-n` của `v3/05` | Việc giao diện cũ | Việc còn mở ở [BACKLOG](BACKLOG.md); họ `UI` mới đánh số lại |
| `PoC-n`, `E1`…`E3` | Thí nghiệm của blueprint | Việc còn mở ở [BACKLOG](BACKLOG.md) |
| `DF-`, `AE-`, `AL-`, `DI-`, `EV-`, `PL-` | Việc theo miền | Đang dùng; [BACKLOG](BACKLOG.md) |
| `D-n`, `A-n`, `N-n`, `U-n`, `P-n` | Vấn đề hiện trạng của audit 12/11 | Bỏ cùng các file audit |
| `B1`…`B10` | Lỗi gốc của mã 06/10 | Bỏ: mã đó đã xoá |

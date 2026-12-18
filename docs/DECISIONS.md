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
| D28 | 12/11/2026 | Docling là bộ trích tài liệu; bảng là phần tử, bảng, ô; số trong bảng đọc bằng SQL (ADR-53) | Bất biến 3 | hiệu lực: Docling là mặc định; bake-off 30 tài liệu chưa chạy |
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
| D41 | 12/12/2026 | Dữ liệu nạp vào schema riêng của từng Data Space thay schema `workspace` chung (AC-04-06-05) | Cách ly theo space | hiệu lực |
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
| D56 | 13/12/2026 | Mọi ngưỡng cấu hình được, không viết cứng (trọng yếu hồi tố BR-120, bảng lớn > 1 triệu dòng, hạn DSR 30 ngày, SLA thu thập, nội suy chuỗi ≤ 2 kỳ); thêm mức tự chủ thứ tư "Hỏi khi mơ hồ" bằng migration | Mỗi tổ chức một ngưỡng | hiệu lực |
| D57 | 13/12/2026 | Năm quy tắc kỹ thuật: dùng thư viện mở thay vì tự viết; nhắm nhanh hơn nhiều lần; xoá được một nửa mã mà không gãy; mỗi lỗi đã sửa thành property test; bất biến ngầm được viết ra và chứng minh hoặc bác bỏ | Mã tự viết lặp lại thư viện đã cài | hiệu lực; không vượt D37 |
| D58 | 16/12/2026 | Quy tắc làm việc `CLAUDE.md` §8b: nửa số dòng, spec duyệt trước, mẫu thiết kế có tên, agent dọn, agent giám sát, xoá thiết kế cũ cùng commit, frontend theo thiết kế mới trên Tailwind 4 + shadcn/ui (HeroUI gỡ 17/12) | Giữ repo gọn và một thiết kế | hiệu lực |
| D59 | 19/12/2026 | Gateway là Kong; APISIX không dùng | Kong đã chạy ở mọi cụm và qua kiểm đường dẫn `{id}:verb` | hiệu lực |
| D60 | 19/12/2026 | `docs/` là thiết kế duy nhất của repo; tài liệu thiết kế hệ thống (Claude Doc) là bản yêu cầu đã chụp, dùng qua ID UC, AC, BR, ADR; lệch thì repo đúng và chỗ lệch ghi vào sổ này | Ba bộ tài liệu cùng nhận là chuẩn | hiệu lực |
| D61 | 19/12/2026 | Quy ước tài liệu ở `docs/README.md`: một chủ đề một file, thiết kế viết hiện trạng, quyết định vào sổ này, số đo vào `eval/`, spec chờ duyệt rồi mới sửa mã, backlog chỉ việc mở | Mỗi lần đổi hướng từng đẻ thêm một bộ tài liệu | hiệu lực |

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

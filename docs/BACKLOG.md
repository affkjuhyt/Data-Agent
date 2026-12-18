# Backlog

Chỉ có việc mở, mỗi việc một dòng, xếp theo miền. Thiết kế của từng miền ở `design/<miền>.md`; quy ước ở
[README](README.md).

- Xong việc thì xoá dòng trong cùng commit; commit message ghi ID. Lịch sử tra bằng `git log --grep <ID>`.
- Việc mới lấy số kế tiếp của một họ: `AE` (agent), `DF` (dữ liệu), `AL` (phân tích), `DI` (tài liệu),
  `EV` (đánh giá), `PL` (nền tảng), `UI` (giao diện). ID của họ cũ còn trong bảng giữ nguyên, không cấp số mới.
- `TT` là `todo`, `doing` hoặc `chờ quyết định` (chủ sản phẩm chốt giữ hay bỏ trước khi làm).
- Hai việc trùng nhau thì giữ một ID; ghi chú nêu ID đã gộp vào.

## 1. Agent

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| AGC-07 | Output contract (cột, kiểu, đơn vị, shape) trước khi chạy, so lại với câu trả lời | agent | | todo | Bất biến 16; `plan.validate` mới kiểm DAG và cổng |
| AGC-08 | Rà soát câu trả lời bằng một model khác, sau các kiểm theo luật | agent | | todo | `turn/act.py` rà bằng cùng vai `planner` |
| RES-06 | Người hỏi duyệt hoặc sửa kế hoạch trước khi agent chạy câu lớn | agent | | todo | Chạy tiếp từ checkpoint sau khi đồng ý |
| RES-08 | Nghiên cứu sâu: câu hỏi con chạy song song, kiểm đủ thông tin, báo cáo nhiều phần | agent | | todo | `deep_skill.py` mới nạp phương pháp |
| AE-12 | Agent dùng lại tile và dashboard đã lưu trước khi viết truy vấn mới | agent | | todo | Gộp AN-10; khớp mờ câu đã duyệt bỏ, planner tự chọn |
| AE-14 | Lớp ngữ nghĩa giữ quy tắc đọc: chiều bắt buộc, số dư hay phát sinh, dấu theo tài khoản | agent | | todo | Gộp AGC-12, AN-05 (sửa measure trên màn, mô tả measure) |
| AE-19 | Dùng lại kế hoạch cho câu hỏi lặp; đo `consistency_rate` trong `agentic/evaluate.py` | agent | | todo | Viết lại cho agent |
| AE-22 | Trí nhớ dài hạn: gộp định kỳ, đánh dấu mâu thuẫn và đã thay thế | agent | | todo | Gộp RES-10; xem và xoá đã có (`/v1/me/memories`) |
| AE-24 | Hiệu chỉnh độ tin cậy của phiếu `sqlgen_vote`, ngưỡng suy từ rủi ro chấp nhận | agent | | todo | Chỉ còn producer `sqlgen_vote` |
| AE-25 | Nối MCP client (`tools/mcp.py`) vào tool của agent, hoặc xoá nó cùng `tools/plan.py` | agent | | chờ quyết định | Chỉ test gọi; RUNBOOK mục MCP tả đường chưa nối |
| AN-02 | Câu hỏi kèm ngữ cảnh (tile, chart, metric); server đọc lại, không tin client | agent | | todo | `QuestionCreate` chưa có `context[]` |
| AUD-02 | Giá trị chiều gửi model lọc theo chính sách dòng của người hỏi | agent | | todo | Metric bị chặn đã lọc ở `turn/prepare.py` |
| AUD-12 | SQL đã duyệt và lượt chạy lại parse theo dialect của nguồn | agent | | todo | `sqlgen/verified.py`, `query_runs.py` cứng `postgres` |
| DA-10 | Kiểm ngược SQL thăm dò: dựng lại câu hỏi từ SQL rồi so với câu đã hỏi | agent | | todo | Chỉ làm nếu `make sqlgen-ablation` cho thấy bắt thêm lỗi |

## 2. Dữ liệu

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| AN-08 | Kiểm chất lượng giá trị chiều: sai chính tả, trùng gần đúng, đề xuất gộp vào Review Inbox | data | | todo | |
| KB-03 | Crawler áp `value_rules` của schema; `outlier`, `new_category` vào phát hiện drift | data | | todo | `value_rules` có trong API, crawler chưa đọc |
| RES-20 | Agent soạn nháp request và mapping nguồn REST từ tài liệu API, người duyệt | data | | todo | Nguồn REST và nút thử đã có |
| RES-21 | Provider đọc trực tiếp có quản trị: kiểm quyền, giới hạn tốc độ và cỡ, nhãn nguồn sống | data | | todo | Mới có provider quan hệ |
| RES-25 | Gắn thuật ngữ nghiệp vụ vào cột, chỉ số, chiều, giá trị, có nguồn gốc và trạng thái | data | | todo | `glossary_term` chưa nối tới đối tượng |
| RES-26 | Sự cố chất lượng dữ liệu: một sự cố mở mỗi quy tắc, vòng đời, tự đóng khi đạt lại | data | | todo | |
| RES-29 | Chính sách duyệt khai báo theo loại đề xuất và mức rủi ro (N trên M) | data | | todo | |
| RES-31 | Tìm kiếm metadata có trọng số theo trường và mức dùng (FTS, `pg_trgm`, Qdrant) | data | | todo | |
| RES-32 | Nhập dbt (test thành quy tắc chất lượng) và semantic view Snowflake/Databricks | data | | todo | |

## 3. Phân tích

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| AN-11 | Agent lập kế hoạch nhiều ô (N/M) khi dựng bảng, duyệt trước khi ghi | analytics | | todo | Dựng bảng qua phiên đã có |
| AUD-03 | Bản tin: cảnh báo của Data Space chính kiểm `can_ask` và chính sách cột | analytics | | todo | `digests.alerts` không kiểm; `kpis` có kiểm |
| IA-02 | Analyst Workspace: plan canvas, inspector, cây artifact trên Notebook | analytics | AN-11 | chờ quyết định | |

## 4. Tài liệu

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| KB-05 | Xung đột giữa hai tài liệu tự giải theo `resolution_rule` và thẩm quyền nguồn | documents | | todo | Hiện steward chọn; xung đột lúc trả lời đã tự giải |
| AUD-10 | Claim đọc từ element của tài liệu, không từ 64 chunk × 2 000 ký tự | documents | | todo | `documents/claims.py` |
| RES-14 | Tool `read_document` (đoạn lân cận) và `grep_documents`, giữ top-3 cho model | documents | | todo | |
| RES-15 | Làm giàu chunk bằng từ khoá và câu hỏi do model sinh, cache theo hash | documents | | todo | Bỏ header, footer, mục lục đã có |
| DI-01 | Kho bake-off 30 tài liệu và ground truth của hai người gán | documents | | todo | Công cụ đã có; thiếu tài liệu và người gán |
| DI-05 | `make docling-bakeoff` và báo cáo bake-off | documents | DI-01 | todo | |
| DI-15 | `tables.jsonl` ≥ 40 case; 10 bản scan vào `retrieval.jsonl` | evaluation | DI-01 | todo | |
| DI-18 | Ngưỡng truy hồi theo Data Space, chọn bằng `make eval-retrieval` | documents | EV-12 | todo | Gộp RG-03; viết lại câu follow-up đã có |
| DI-19 | Diff phiên bản theo element và ô; mẫu "thay thế" theo gói ngôn ngữ | documents | | todo | Gộp AUD-15; diff theo mục đã có |
| DI-20 | `claim.metric_id` và liên kết tài liệu ↔ chỉ số | documents | | todo | Câu "định nghĩa ở đâu" trả link |
| DI-22 | RapidOCR mặc định nếu thắng bake-off; fine-tune Tesseract | documents | DI-05 | todo | |
| DI-23 | Nguồn crawl đánh dấu là tài liệu: trang của lượt đã công bố vào một collection | documents | | todo | Theo spec dự báo và tài liệu ngành |

## 5. API

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| UI-5 | Trả các trường `PROPOSAL` của Quản trị (`lib/v1/adminAccess.ts`, `adminPlatform.ts`) | api | | todo | Màn đang đọc từ mock |
| UI-6 | Trả các trường `PROPOSAL` của Thu thập (`lib/v1/crawl.ts`) | api | | todo | Màn đang đọc từ mock |
| UI-7 | Trả các trường `PROPOSAL` của agent, lượt chạy, kỹ năng (`types.ts`, `agentBuilder.ts`, `skill*.ts`) | api | | todo | Màn đang đọc từ mock |
| UI-8 | Trả các trường `PROPOSAL` của nguồn, chuẩn bị dữ liệu, tài liệu (`sources.ts`, `dataPrep.ts`, `documents.ts`) | api | | todo | Màn đang đọc từ mock |
| UI-9 | Trả các trường `PROPOSAL` của lớp ngữ cảnh (`dataProducts.ts`, `metric*.ts`, `knowledge.ts`, `authorities.ts`) | api | | todo | Màn đang đọc từ mock |
| UI-10 | Trả các trường `PROPOSAL` của kỳ, báo cáo, phiên, khám phá (`periods.ts`, `reports.ts`, `sessions.ts`, `explore.ts`) | api | | todo | Màn đang đọc từ mock |
| UI-11 | Endpoint cho khối chưa vẽ: `/v1/dashboards`, `/v1/me/home`, thay đổi gần đây, tổng trên trang | api | | todo | Trang liệt kê đang đếm `items` của trang 500 |
| UI-17 | Tab Lịch sử trên mọi trang chi tiết (ai, khi nào, trước/sau) và lịch sử nguồn | api | | chờ quyết định | Theo spec ba vai và lịch sử |

## 6. Cơ sở dữ liệu

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| PL-17 | Migration bỏ `runtime.pending_review` của `v3_0003`; viết lại RUNBOOK §10a | database | | todo | Không khối nào đọc bảng này |

## 7. Giao diện

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| UI-12 | Bỏ trang "Cần bạn"; việc chờ hiện trên đúng trang đối tượng | ui | | doing | Nhánh `feat/needs-you-subjects` |
| UI-13 | Làm sâu từng trang của bốn app (Trang chủ, Agents, Tools, Skills, Chat, Review, Semantic models) | ui | UI-12 | todo | |
| UI-14 | Trang mới: Agent Hub, Prompt Studio, Agent → Agent, Fine-tune | ui | UI-13 | todo | Cần backend |
| UI-15 | Gỡ `EvidencePanel`, `EvidenceStrip`, `answerLayout` khỏi Hỏi đáp | ui | | todo | Timeline và khối câu trả lời đã thay |
| UI-16 | Danh sách hội thoại: đổi tên, xoá mềm và khôi phục, lọc theo Data Space | ui | | chờ quyết định | Gộp AN-12 (nhóm sắp hết hạn); tìm kiếm đã có |
| RES-30 | Màn duyệt hiện nội dung từng câu eval đổi kết quả và diff từng trường | ui | | todo | Hiện chỉ có số câu đổi |

## 8. Đánh giá

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| EV-03 | Chứng nhận 13 metric DS-TLC qua maker-checker | evaluation | | todo | Việc của người duyệt; `make approve-space` |
| EV-09 | Lượt golden 60 case trên cụm; tín hiệu `flag_conflict` từ agent | evaluation | EV-03 | doing | Harness và scorer đã có |
| EV-12 | `gate.py` đọc retrieval, agent-eval, golden, causal; metric vắng là trượt | evaluation | EV-09 | todo | `thresholds.json` chưa có các tier này |
| EV-13 | Nightly chạy golden, retrieval, agent-eval qua Temporal, lưu artifact | evaluation | EV-09 | todo | `nightly_evals.py` chỉ chạy eval set ngữ cảnh |
| EV-14 | Đặt lại ngưỡng từ lượt chạy thật; bỏ `provisional`, ghi `source_run` | evaluation | EV-13, EV-17 | todo | |
| EV-16 | Case tiêm lỗi: tệp hỏng, trùng khoá, drift, injection, tenant chéo | evaluation | | todo | |
| EV-17 | Hai người giải mù ≥ 150 case, đánh dấu `human_verified` | evaluation | | chờ quyết định | Cần người ngoài; gộp R1-12 và phần gán mù của RG-01, AN-13 |
| EV-18 | Scorecard tự sinh từ `eval.eval_run` | evaluation | EV-13 | todo | |
| EV-02 | Thu SEC đủ 20 CIK và commit manifest | evaluation | | chờ quyết định | Giữ bộ SEC hay không; CLI đã có |
| EV-04 | Data Space DS-SEC: iXBRL vào worker-document với `supersedes_id` | evaluation | EV-02 | chờ quyết định | |
| EV-06 | 82 case SEC kèm fact id | evaluation | EV-04 | chờ quyết định | |
| EV-07 | 8 case tiếng Việt từ vbpl.vn | evaluation | | chờ quyết định | Chờ giấy phép |

## 9. Nền tảng

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| PL-04 | Backup OpenBao, cảnh báo khi job backup lỗi, drill khôi phục đè cụm thật | platform | | doing | Postgres, MinIO, Qdrant và `make restore-drill` đã có |
| PL-06 | OTel → collector → Tempo, một câu hỏi là một trace xuyên khối | platform | | todo | |
| PL-10 | gVisor `RuntimeClass` cho `python-sandbox`, kèm escape test | platform | | todo | Preflight chỉ báo có hay không |
| PL-14 | HA tối thiểu: api ×2, worker-agent ×2, PodDisruptionBudget | platform | | todo | Manifest production đang `replicas: 1` |
| AE-16 | Kho thông điệp vi/en; ngày, số, múi giờ theo tổ chức ở api, worker, frontend | platform | | todo | Gộp GEN-43, AUD-13, AUD-14, AUD-16 |
| PL-18 | Job `migrate` chạy bằng vai `migrator` không phải superuser | platform | | todo | |
| PL-19 | Cấu hình Kong khai báo bằng decK, bỏ `kong-setup.sh` | platform | | todo | |
| PL-20 | Secret từ OpenBao qua External Secrets; bỏ `create-secrets.sh`, `gen-secrets-env.sh`, `gen-kafka-jaas-secret.sh` | platform | | todo | Gồm URL CSDL của từng khối |
| PL-21 | vLLM và TEI chạy theo manifest; bỏ `switch-gpu-containers-to-host-network.sh` | platform | | todo | |
| PL-22 | Audience mapper vào `realm-export.json`; bỏ `setup-audience-mappers.sh` | platform | | todo | |
| PL-23 | Bỏ `fix-*.sh`, `ops/disk-alert.sh`, `dev/up.sh` khi phần thay đã chạy | platform | PL-06 | todo | `disk-alert` chờ Alertmanager |
| PL-24 | Outbox qua Debezium thay relay của worker-agent | platform | | chờ quyết định | Relay hiện tại là đường duy nhất |
| PL-25 | Repo test: không còn `WAREHOUSE_PASSWORD__` trong `deploy/`, `backend/` | platform | | todo | |
| PL-26 | Ba vai (người hỏi, người dựng, quản trị) thay 11 vai mặc định | platform | | chờ quyết định | Theo spec ba vai và lịch sử |
| RES-34 | Sinh lại và commit `THIRD-PARTY-NOTICES.md` bằng `make licenses` | platform | | todo | File bị xoá ở `82c1854d` |
| RES-35 | Lịch sử git còn đoạn chép từ nguồn giấy phép hạn chế: viết lại hay giữ | platform | | chờ quyết định | Hỏi pháp chế nếu giao mã ra ngoài |

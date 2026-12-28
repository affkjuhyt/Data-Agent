# Backlog

Chỉ có việc mở, mỗi việc một dòng, xếp theo miền. Thiết kế của từng miền ở `design/<miền>.md`; quy ước ở
[README](README.md).

- Xong việc thì xoá dòng trong cùng commit; commit message ghi ID. Lịch sử tra bằng `git log --grep <ID>`.
- Việc mới lấy số kế tiếp của một họ: `AE` (agent), `DF` (dữ liệu), `AL` (phân tích), `DI` (tài liệu),
  `EV` (đánh giá), `PL` (nền tảng), `UI` (giao diện). ID của họ cũ còn trong bảng giữ nguyên, không cấp số mới.
  Phần còn lại của một việc đã làm một phần giữ ID của việc đó.
- `TT` là `todo`, `doing` hoặc `chờ quyết định` (chủ sản phẩm chốt giữ hay bỏ trước khi làm).
- Lỗi đứng đầu mục của nó, cột Việc bắt đầu bằng "lỗi:". Hai việc trùng nhau thì giữ một ID; ghi chú nêu
  ID đã gộp vào.

## 1. Agent

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| AE-33 | Ép input công cụ/phân tích vào hợp đồng (JSON-Schema) trước khi chạy | agent | | todo | Tham chiếu qModel (`docs/research/qmodel/io-contract-and-tracing.md`: testModelConfig đọc inputSchema.properties); bên cạnh hợp đồng đầu ra F5 |
| AE-34 | Đường tắt catalog tất định trong router: "có chỉ số/bảng nào" trả bằng truy vấn catalog, không tốn lượt LLM | agent | | todo | Tham chiếu qOntology (`docs/research/qontology/ontology-driven-qa-and-mcp.md`: OmQaIntentRouter.catalogRoute) |
| AE-35 | Làm giàu glossary planner: alias, viết tắt, nguồn cho mỗi thuật ngữ | agent | | todo | Tham chiếu qOntology (`docs/research/qontology/object-model-and-rules.md`: OmTermDO enName/alias/abbr/source); `design/agent.md` §5 |
| AE-09 | Phân biệt tổng bằng 0 thật (`GENUINE_ZERO`) với kỳ không có dòng | agent | | todo | `present_gate` coi toàn số 0 như NULL |
| AGC-07 | Output contract từng bước (cột, kiểu, đơn vị, shape) trước khi chạy, so lại với câu trả lời | agent | | todo | Bất biến 16; `plan.validate` mới kiểm DAG và cổng |
| AGC-08 | Rà soát câu trả lời bằng một model khác, sau các kiểm theo luật | agent | | todo | `turn/act.py` rà bằng cùng vai `planner` |
| RES-06 | Người hỏi duyệt hoặc sửa kế hoạch trước khi agent chạy câu lớn | agent | | todo | Chạy tiếp từ checkpoint sau khi đồng ý |
| RES-08 | Nghiên cứu sâu: câu hỏi con song song, kiểm đủ thông tin, báo cáo nhiều phần theo rubric | agent | | todo | F3; `deep_skill.py` mới nạp phương pháp |
| AE-11 | Nén lịch sử hội thoại dài cho planner của agent | agent | | todo | `understand/compaction.py` của đường đọc cũ đã xoá cùng nó (C, 19/12); planner của agent chưa có bản nén nào |
| AE-12 | Agent dùng lại tile và dashboard đã lưu trước khi viết truy vấn mới | agent | | todo | Gộp AN-10; khớp mờ câu đã duyệt bỏ, planner tự chọn |
| AE-13 | Đối chiếu số tài liệu với dữ liệu: dung sai theo loại số, xung đột dạng phát biểu | agent | | todo | `documents/reconcile.py` |
| AE-14 | Lớp ngữ nghĩa giữ quy tắc đọc: chiều bắt buộc, số dư hay phát sinh, dấu theo tài khoản | agent | | todo | Gộp AGC-12, AN-05 (sửa measure trên màn, mô tả measure) |
| AE-17 | Truy vấn SQL Server chạy với SNAPSHOT isolation | agent | | todo | Phần còn của chạy theo danh tính người hỏi |
| AE-18 | Dọn `agent_run` kẹt ở `running` khi pod chết giữa lượt | agent | | todo | |
| AE-19 | Dùng lại kế hoạch cho câu hỏi lặp; đo `consistency_rate` trong `agentic/evaluate.py` | agent | | todo | Viết lại cho agent |
| AE-21 | SQL thăm dò của agent chạy qua quality gate (`run_query(quality_gate=True)`) | agent | | todo | Hiện chỉ câu đã duyệt, tile, báo cáo bật |
| AE-22 | Trí nhớ dài hạn: gộp định kỳ, đánh dấu mâu thuẫn và đã thay thế | agent | | todo | Gộp RES-10; xem và xoá đã có (`/v1/me/memories`) |
| AE-24 | Hiệu chỉnh độ tin cậy của phiếu `sqlgen_vote`, ngưỡng suy từ rủi ro chấp nhận | agent | | todo | Chỉ còn producer `sqlgen_vote` |
| AE-25 | Nối MCP client (`tools/mcp.py`) vào tool của agent, hoặc xoá nó cùng `tools/plan.py` | agent | | chờ quyết định | Chỉ test gọi; RUNBOOK mục MCP tả đường chưa nối |
| AE-27 | Kiểm đơn vị của số với `metric.unit` trước khi trình bày | agent | | todo | |
| AE-28 | Mức tự chủ thứ tư "Hỏi khi mơ hồ" | agent | | todo | D56; CHECK `autonomy` mới có 3 giá trị |
| AE-29 | Nhãn mức tự chủ trên câu trả lời | agent | | todo | F14; mới có trên cấu hình agent |
| AE-30 | Dọn mã chết của agent: action thừa của `turn_trace`, `State.notes`, trường calibration của `evaluate.py` | agent | | todo | Kèm docstring cũ của `vote.py`, `budget.py` |
| AE-31 | Chưa có gì tạo lượt con hay giao việc qua trigger `agent_call`, nên Agent → Agent trống trên dữ liệu thật | agent | | todo | Trang, `has_children` và kiểm đích đã có (UI-13); thiếu runtime ghi và kích trigger |
| AE-32 | Validate SQL người nhập (câu đã duyệt, writeback) bằng AST tĩnh trong `sql_guard` | agent | | todo | Tham chiếu qData (`docs/research/qdata/data-quality.md`, `data-assets-api.md`: jsqlparser/Druid AST); bổ sung bên cạnh parse theo dialect (AUD-12) |
| AN-02 | Câu hỏi kèm ngữ cảnh (tile, chart, metric, trang đang mở); server đọc lại, không tin client | agent | | todo | `QuestionCreate` chưa có `context[]`; AgentPanel chưa gửi trang |
| AUD-02 | Giá trị chiều gửi model lọc theo chính sách dòng của người hỏi | agent | | todo | Metric bị chặn đã lọc ở `turn/prepare.py` |
| AUD-12 | SQL đã duyệt và lượt chạy lại parse theo dialect của nguồn | agent | | todo | `sqlgen/verified.py`, `query_runs.py` cứng `postgres` |
| DA-10 | Kiểm ngược SQL thăm dò: dựng lại câu hỏi từ SQL rồi so với câu đã hỏi | agent | | todo | Chỉ làm nếu `make sqlgen-ablation` cho thấy bắt thêm lỗi |

## 2. Dữ liệu

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| DF-33 | Điểm tin cậy theo nguồn chảy vào receipt + tie-break đa nguồn | data | | todo | Tham chiếu qData-mdm (`docs/research/qdata-mdm/ingest-and-distribution.md`: IngestSourceDO.trustScore, CREDIBILITY_PRIORITY) |
| DF-34 | Màn duyệt writeback tách máy-gợi-ý khỏi người-chốt, ghi nguồn từng ô (recommended/final per field) | data | | todo | Tham chiếu qData-mdm (`docs/research/qdata-mdm/merge-golden-record.md`: MergePendingMasterFieldDO); correction gate F11, `design/data.md` §12 |
| DF-35 | Cột output flag theo field + log truy cập có trace cho Data API đã publish | data | DF-32 | todo | Tham chiếu qData-mdm (`docs/research/qdata-mdm/ingest-and-distribution.md`: DistServiceFieldDO.queryable/outputFlag, DistServiceCallLogDO) |
| DF-37 | Metadata binding ngữ nghĩa→vật lý giàu hơn: cột-nhãn, cột-thời-gian, khoá; khai báo, duyệt được, kiểm tĩnh | data | | todo | Tham chiếu qOntology (`docs/research/qontology/data-binding.md`: AppSchemaMapping/AppAttributeMapping/AppRelationMapping) — KHÔNG lấy materialize Neo4j |
| DF-22 | Job xoá bảng phiên bản quá `retained_until`, sau khi kiểm snapshot Parquet | data | | todo | `versioning.py` chỉ đánh dấu |
| DF-23 | Hợp đồng dataset thành `broken` khi luật mức cao lỗi lặp lại | data | | todo | Hiện chỉ lệch schema làm `broken` |
| DF-24 | Hoàn tác writeback từ snapshot đã giữ (UC-06-04 bước 5a) | data | | todo | `writeback_exec.py` giữ snapshot, chưa có đường hoàn tác |
| DF-25 | Upload và bảng dẫn xuất vào schema riêng `ws_<id>` của Data Space | data | | todo | AC-04-06-05; pipeline đã vào `ws_<id>` |
| DF-26 | Job nạp ghi lý do sao chép dữ liệu | data | | todo | Bất biến 15 |
| DF-10 | Profiling sâu cho MySQL, SQL Server, ClickHouse | data | | todo | PostgreSQL đã có |
| DF-13 | Nạp incremental có `range_start` và lookback | data | | todo | Registry mới gợi ý lookback trong chữ |
| DF-27 | Khung chỉ tiêu nguyên tử/phái sinh: metric nguyên tử = hàm tổng hợp(cột) + caliber, phái sinh = nguyên tử + kỳ thống kê | data | | todo | Tham chiếu qData (`docs/research/qdata/warehouse-modeling.md`); làm giàu metric có phiên bản hiện có |
| DF-30 | Quét nguồn ghi diff schema thành câu chữ và đếm theo từng lượt (instance-per-run) | data | | todo | Tham chiếu qData (`catalog-metadata.md`: McTableLog/McColumnLog); nay chỉ cập nhật trạng thái cột |
| DF-31 | Khám phá dữ liệu theo pha "dò → hàng chờ → steward duyệt" trước khi bảng vào ngữ cảnh | data | | todo | Tham chiếu qData (`catalog-metadata.md` discovery); BR-102 nay bật bảng thủ công |
| DF-32 | Publish bảng thành Data API: route động + hợp đồng tham số bind an toàn, hợp consumer P06 | data | | todo | Tham chiếu qData (`data-assets-api.md`: DsApi/SqlBuilderUtil); P06 là pha thiết kế, không phải ID |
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
| AL-24 | Ghi dùng tài nguyên mỗi lượt chạy (cpu/mem/thời lượng) vào receipt/compute_run | analytics | | todo | Tham chiếu qModel (`docs/research/qmodel/compute-tasks.md`: ProcessResourceMonitor→resourceStatsJson); đọc từ cgroup/pod |
| AL-18 | lỗi: `forecast.scenario.created` không ai nhận, kịch bản what-if không được tính | analytics | | todo | Phát ở `agentic/tools/forecast.py` |
| AL-19 | Phép tính của agent ghi `qa.compute_run` để replay xác nhận được | analytics | | todo | Bất biến 8; `turn/persist.py` chỉ niêm phong truy vấn |
| AL-20 | Dự báo kiểm `scope_policy_hash` với chính sách của người hỏi | analytics | | todo | Hash đã ghi, chưa ai so |
| AL-21 | Mã tin cậy `FORECAST` riêng cho số dự báo | analytics | | chờ quyết định | Hiện `EXPLORATORY` kèm nhãn experimental |
| AL-22 | Bỏ công tắc lùi `AGENT_SANDBOX_TRANSPORT=json`, `CHART_CHECK=off`, `SCIPY_STATS=off` và `ipc.sha256` | analytics | | todo | `ipc.sha256` không ai gọi |
| AL-23 | Bỏ chế độ `AGENT_PYTHON_SANDBOX=local` | analytics | | chờ quyết định | Manifest dev và production dùng `service` |
| AL-24 | Một lượt thành các tile có SQL thật trong Phiên (mỗi khối dữ liệu một tile chạy lại được), thay tile `question` chỉ được liệt kê | analytics | | todo | Mở đường cho "chạy lại đúng kế hoạch cũ trên dữ liệu mới" và báo cáo định kỳ từ chat; báo cáo của lượt (ui.md §5.9) chỉ trình bày câu trả lời |
| AN-11 | Agent lập kế hoạch nhiều ô (N/M) khi dựng bảng, duyệt trước khi ghi | analytics | | todo | Dựng bảng qua phiên đã có |
| AUD-03 | Bản tin: cảnh báo của Data Space chính kiểm `can_ask` và chính sách cột | analytics | | todo | `digests.alerts` không kiểm; `kpis` có kiểm |
| IA-02 | Analyst Workspace: plan canvas, sửa nút DAG và chạy lại xuôi dòng, inspector, cây artifact | analytics | AN-11 | chờ quyết định | Gồm F4 |

## 4. Tài liệu

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| DI-28 | Guard index-ready theo embedding model: từ chối rõ khi vector index chưa rebuild đúng model, thay vì trả âm thầm sai | documents | | todo | Tham chiếu qKnow (`docs/research/qknow/knowledge-base-rag.md`: OmQaVectorReindexService) |
| DI-30 | Quan sát truy hồi: recall log mỗi query + segment enable (tắt một chunk) + hitCount | documents | | todo | Tham chiếu qKnow (`docs/research/qknow/knowledge-base-rag.md`); `design/documents.md` §6 |
| KB-05 | Xung đột giữa hai tài liệu tự giải theo `resolution_rule` và thẩm quyền nguồn | documents | | todo | Hiện steward chọn; xung đột lúc trả lời đã tự giải |
| AUD-10 | Claim đọc từ element của tài liệu, không từ 64 chunk × 2 000 ký tự | documents | | todo | `documents/claims.py` |
| RES-14 | Tool `read_document` (đoạn lân cận) và `grep_documents`, giữ top-3 cho model | documents | | todo | |
| RES-15 | Làm giàu chunk bằng từ khoá và câu hỏi do model sinh, cache theo hash | documents | | todo | Bỏ header, footer, mục lục đã có |
| DI-01 | Kho bake-off 30 tài liệu và ground truth của hai người gán | documents | | todo | Công cụ đã có; thiếu tài liệu và người gán |
| DI-05 | `make docling-bakeoff` và báo cáo bake-off | documents | DI-01 | todo | Chưa có target trong `Makefile` |
| DI-15 | `tables.jsonl` ≥ 40 case; 10 bản scan vào `retrieval.jsonl` | evaluation | DI-01 | todo | |
| DI-18 | Ngưỡng truy hồi và cỡ chunk theo Data Space, chọn bằng `make eval-retrieval` | documents | EV-12 | todo | Gộp RG-03 và phần cỡ chunk của RG-02, RG-06 |
| DI-19 | Diff phiên bản theo element và ô; mẫu "thay thế" theo gói ngôn ngữ | documents | | todo | Gộp AUD-15; diff theo mục đã có |
| DI-20 | `claim.metric_id` và liên kết tài liệu ↔ chỉ số | documents | | todo | Câu "định nghĩa ở đâu" trả link |
| DI-22 | RapidOCR mặc định nếu thắng bake-off; OCR đầy đủ theo ingest profile | documents | DI-05 | todo | |
| DI-13 | Kiểm chất lượng văn bản bằng từ điển của gói ngôn ngữ | documents | | todo | `worker_document/quality.py` chưa có từ điển |
| DI-23 | Nguồn crawl đánh dấu là tài liệu: trang của lượt đã công bố vào một collection | documents | | todo | Theo spec dự báo và tài liệu ngành |
| DI-24 | Trích có cấu trúc đọc ô bảng (`table_cell`), không chỉ văn bản | documents | | todo | `documents/extraction.py` |
| DI-25 | Lược đồ trích do model đề xuất đi qua đề xuất chờ duyệt | documents | | todo | |
| DI-26 | Quét định kỳ văn bản đã hết hiệu lực | documents | | todo | |
| DI-27 | Chỉ số Prometheus riêng của tài liệu: trang, OCR, chunk, lỗi đọc | documents | | todo | Đã có thời gian xử lý event chung |

## 5. API

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| PL-41 | lỗi: duyệt yêu cầu quyền cấp vai trò nhỏ nhất chứa quyền xin, nên xin `view_detail` thành steward (AC03), xin `run_agent` thành AC09; `:decide` không kiểm BR-136 | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` N-1, Q1 |
| PL-42 | lỗi: yêu cầu `view_detail` không ai duyệt được (cần một người giữ cả `steward` và `compliance`, BR-136 cấm); duyệt hai bước steward rồi Tuân thủ | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` N-2, Q2 |
| PL-43 | lỗi: `PUT /v1/data-spaces/{id}/members` thay cả danh sách, không OCC, audit chỉ ghi id dòng đã xoá; thay bằng route từng dòng có `If-Match` | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` N-6, N-16, Q7 |
| PL-44 | lỗi: `rewrite_row_scopes` thêm điều kiện phạm vi dòng lên cả bảng không có cột đó | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` D-1, Q8 |
| PL-45 | lỗi: bốn cờ `data_space.default_policy` (che PII, agent chỉ ghi derived, số đã nộp/hiện tại, kênh ngoài) chỉ được lưu, không nơi nào thực thi | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` D-3, Q9 |
| PL-46 | lỗi: gán nguồn khi tạo Data Space không có tác dụng (`data_space.sources_assigned` không ai nhận) và tạo dở khi admin không là thành viên | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` D-2, Q10; cùng họ PL-28 |
| PL-28 | Sự kiện không ai nhận: `answer.sealed`, `dataset.snapshot_created`; thêm consumer hoặc thôi phát | api | | todo | |
| PL-29 | Hợp đồng import-linter: module api chỉ gọi nhau qua `public.py` | api | | todo | `.importlinter` chưa có hợp đồng này |
| UI-5 | Trả các trường `PROPOSAL` của Quản trị (`lib/v1/adminAccess.ts`, `adminPlatform.ts`) | api | | todo | Màn đang đọc từ mock |
| UI-6 | Trả các trường `PROPOSAL` của Thu thập (`lib/v1/crawl.ts`) | api | | todo | Màn đang đọc từ mock |
| UI-7 | Trả các trường `PROPOSAL` của agent, lượt chạy, kỹ năng (`types.ts`, `agentBuilder.ts`, `skill*.ts`) | api | | todo | Màn đang đọc từ mock |
| UI-8 | Trả các trường `PROPOSAL` của nguồn, chuẩn bị dữ liệu, tài liệu (`sources.ts`, `dataPrep.ts`, `documents.ts`) | api | | todo | Màn đang đọc từ mock |
| UI-9 | Trả các trường `PROPOSAL` của lớp ngữ cảnh (`dataProducts.ts`, `metric*.ts`, `knowledge.ts`, `authorities.ts`) | api | | todo | Màn đang đọc từ mock |
| UI-10 | Trả các trường `PROPOSAL` của kỳ, báo cáo, phiên, khám phá (`periods.ts`, `reports.ts`, `sessions.ts`, `explore.ts`) | api | | todo | Màn đang đọc từ mock |
| UI-11 | Endpoint cho khối chưa vẽ: `/v1/dashboards`, `/v1/me/home`, thay đổi gần đây, tổng trên trang | api | | todo | Trang liệt kê đang đếm `items` của trang 500 |
| UI-17 | Tab Lịch sử trên mọi trang chi tiết (ai, khi nào, trước/sau) và lịch sử nguồn | api | | chờ quyết định | Theo spec ba vai và lịch sử |
| PL-47 | Consumer `access_request.*`: mục Chờ bạn cho steward và dự phòng có `due_at`, báo người xin, hết hạn thành `expired`, `POST :cancel`; cấp quyền luôn hai người | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` N-4, N-15, Q5, Q6; nguồn cho UI-26 |
| PL-48 | Vòng đời người dùng: cấp phát (JIT hoặc đồng bộ), `PATCH /v1/admin/users/{id}`, gán vai trò tổ chức, `GET /v1/admin/group-mappings`, màn truy cập khẩn cấp | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` N-11, Q4; đồng bộ AD và mời đang 501 |
| PL-49 | Chính sách dữ liệu: tạo, sửa, bật từ màn, phiên bản `supersedes_id`, kiểm xung đột, chạy thử có trạng thái, mô phỏng ghép membership và `row_scope` | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` D-5, D-9, D-10, D-11, N-17, Q11, Q12 |
| PL-50 | Tích hợp: adapter Keycloak (`ClientCredentials`) và OpenBao (`SigningKeys`) cho api, thu hồi client không phụ thuộc IdP (qua outbox), `/mcp` qua Kong, job đặt client `expired` | api | | todo | Spec `docs/specs/2026-12-28-admin-audit.md` H-1, H-2, H-3, H-9; mọi thao tác ghi ở Tích hợp đang 503 |
| PL-51 | Webhook đủ vòng: danh sách, sửa, xoá, danh mục sự kiện, bộ gửi qua outbox, `API_WEBHOOK_TARGETS` qua inventory | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` H-4, Q16 |
| PL-55 | Kiểm toán: lọc sự kiện nghiệp vụ/lượt gọi api, `actor_name`, `action_prefix`, `GET /v1/audit/exports`, `PATCH /v1/security-events/{id}`, kiểm chuỗi theo khoảng và job đêm, neo checkpoint ra WORM | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` T-4, T-5, T-7, T-8, T-10, T-11, Q22, Q28 |
| PL-56 | Yêu cầu chủ thể dữ liệu (UC-11-06): tạo, tìm, duyệt hai người, thực hiện, từ chối, sửa, hạn theo loại, tra theo định danh | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` T-6, T-13, T-14, T-15, T-18, Q23–Q25; `POST /v1/dsr` đang 501 |
| PL-57 | Kho dữ liệu cá nhân toàn tổ chức, bằng chứng che, `governance.retention_policy` có job và màn | api | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` T-12, T-16, Q26 |

## 6. Cơ sở dữ liệu

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| PL-37 | Thu UPDATE, DELETE trên `<schema>.outbox` khỏi `svc_<schema>`: module chỉ INSERT, chỉ relay đổi cột trạng thái | database | | todo | Hôm nay grant chung của schema cho cả hai (`dataagent.sql`, vd. `qa.outbox` của `svc_qa`), nên một module sửa được sự kiện, `audit.requested` gồm cả, trước khi relay nhận; grep 20/12 không thấy module nào sửa hay xoá outbox của mình |
| PL-17 | Migration bỏ `runtime.pending_review` của `v3_0003`; viết lại RUNBOOK §10a | database | | todo | Không khối nào đọc bảng này |

## 7. Giao diện

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| UI-15 | Gỡ `resultSets.ts` và trường `resultSets` của tin nhắn Hỏi đáp | ui | | todo | Worker không gửi `__result_set`, không gì gán trường này; `EvidencePanel` (Sổ tay), `EvidenceStrip` (`RefusalCard`) và `answerLayout` (lệnh `/`) còn dùng, giữ |
| UI-19 | Trang danh sách dùng `ManagePage`: CRUD, phân trang, lọc, tìm | ui | | todo | |
| UI-20 | Chọn một bộ icon: `Icon` (svg của repo) hay `lucide-react` | ui | | chờ quyết định | Hai bộ đang dùng song song |
| UI-21 | Gợi ý chủ động ngay trên màn, xem trước, bỏ qua được | ui | | todo | F10; mới có gợi ý kỹ năng |
| UI-22 | Trang Trợ giúp | ui | | todo | |
| UI-23 | Sửa header `components/shell/areas.ts` còn tả sáu khu vực | ui | | todo | Khung hiện là bốn app |
| RES-30 | Màn duyệt hiện nội dung từng câu eval đổi kết quả và diff từng trường | ui | | todo | Hiện chỉ có số câu đổi |
| UI-24 | Màn Bản tin đọc danh sách bản tin từ `GET /v1/me/digests` | ui | | todo | Chưa có route; màn đọc thông báo loại `digest` thay vào |
| UI-25 | Khối "Được hỏi nhiều tuần này" của app Dữ liệu | ui | | todo | Chưa có endpoint; "Thay đổi gần đây" ở UI-11 |
| UI-26 | Khối "Cần để ý" của Quản trị: yêu cầu quyền và yêu cầu của chủ thể dữ liệu đang chờ | ui | | todo | Chưa có route danh sách |
| UI-27 | Màn Kỹ năng: định nghĩa, form chạy, ca thử, lượt thử gần nhất, nháp kỹ năng/agent từ phiên | ui | | todo | Chưa có `/v1/skills/{id}/definition`, `/run-form`, `/test-cases`, `/test-runs/latest`, `/trials/latest`, `/v1/workspaces/{id}/skill-draft`, `/agent-draft` |
| UI-28 | Quản trị · AI: định tuyến model frontier | ui | | todo | Chưa có `PUT /v1/admin/ai-settings/frontier_routing` |
| UI-31 | Trường `domain` của chỉ số | api | | todo | Mọi dòng đang rỗng nên bộ lọc domain đã bỏ |
| UI-32 | `from_session` khi tạo agent | api | UI-27 | todo | Prompt → Agent chưa dựng agent từ phiên |
| UI-33 | `GET /v1/me/onboarding` trả các bước cố định (`org/me.py` `_onboarding`), nên mọi người dùng đang chờ đều thấy 2/4 | api | | chờ quyết định | Bước nào tính là xong cần suy từ dữ liệu thật; thẻ tiến độ trên Trang chủ đã gỡ và chỉ trở lại khi có bước thật |
| UI-35 | Skills và Tools: chưa có route tổng hợp agent dùng công cụ nào | api | | todo | Panel công cụ đang đọc chi tiết từng agent khi mở |
| UI-37 | Quản trị đợt 0: các sửa không cần quyết định (thành viên, yêu cầu quyền, chính sách, tích hợp, giám sát, vận hành agent) | ui | | todo | Spec `docs/specs/2026-12-28-admin-audit.md` §11 đợt 0 |
| UI-38 | Quản trị theo quyền: steward vào được (rail lọc theo capability), yêu cầu quyền ở Chờ bạn và trang ba tab | ui | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` N-3, N-14, Q3 |
| UI-39 | Người dùng, Vai trò & quyền, Thành viên và Cài đặt Data Space theo bố cục mới | ui | | todo | Spec `docs/specs/2026-12-28-admin-audit.md` §9.1, N-7, N-9, N-10, N-18, N-21, D-4; cùng UI-19 |
| UI-40 | Tích hợp sửa được client và form đủ schema; trang Hệ thống thành tổng quan | ui | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` H-10, H-12, H-13, H-16, Q15, Q27 |

## 8. Đánh giá

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| EV-22 | Cổng readiness/chất lượng khai báo bằng luật + động cơ thuần, viết dạng property test | eval | | todo | Tham chiếu qData-mdm (`docs/research/qdata-mdm/quality-and-rules.md`: RuleQualityDO + MergeQualityChecker) |
| EV-03 | Chứng nhận 13 metric DS-TLC qua maker-checker | evaluation | | todo | Việc của người duyệt; `make approve-space` |
| EV-09 | Lượt golden 60 case trên cụm; tín hiệu `flag_conflict` từ agent | evaluation | EV-03 | doing | Harness và scorer đã có |
| EV-12 | `gate.py` đọc retrieval, agent-eval, golden, causal; metric vắng là trượt | evaluation | EV-09 | todo | `thresholds.json` chưa có các tier này |
| EV-13 | Nightly chạy golden, retrieval, agent-eval qua Temporal, lưu artifact | evaluation | EV-09 | todo | `nightly_evals.py` chỉ chạy eval set ngữ cảnh |
| EV-14 | Đặt lại ngưỡng từ lượt chạy thật; bỏ `provisional`, ghi `source_run` | evaluation | EV-13, EV-17 | todo | |
| EV-16 | Case tiêm lỗi: tệp hỏng, trùng khoá, drift, injection, tenant chéo | evaluation | | todo | |
| EV-17 | Hai người giải mù ≥ 150 case, đánh dấu `human_verified` | evaluation | | chờ quyết định | Cần người ngoài; gộp R1-12 và phần gán mù của RG-01, AN-13 |
| EV-18 | Scorecard tự sinh từ `eval.eval_run` | evaluation | EV-13 | todo | Vài chỉ số của scorecard chưa có mã tính |
| EV-20 | `intent_accuracy` đo planner thật của agent | evaluation | | todo | `scorers/intent.py` gọi gateway với hợp đồng riêng |
| EV-21 | Bỏ `governed_share` khỏi scorer golden | evaluation | | todo | Mục tiêu VERIFIED + GOVERNED đã bỏ |
| EV-02 | Thu SEC đủ 20 CIK và commit manifest | evaluation | | chờ quyết định | Giữ bộ SEC hay không; CLI đã có |
| EV-04 | Data Space DS-SEC: iXBRL vào worker-document với `supersedes_id` | evaluation | EV-02 | chờ quyết định | |
| EV-06 | 82 case SEC kèm fact id | evaluation | EV-04 | chờ quyết định | |
| EV-07 | 8 case tiếng Việt từ vbpl.vn | evaluation | | chờ quyết định | Chờ giấy phép |

## 9. Nền tảng

Kế hoạch bỏ từng script ở [ARCHITECTURE](ARCHITECTURE.md) §13; các dòng PL-19…PL-23 là việc của nó.

| ID | Việc | Miền | Phụ thuộc | TT | Ghi chú |
| --- | --- | --- | --- | --- | --- |
| PL-54 | lỗi: link ký tải tệp (Excel câu trả lời, ảnh chụp bảng, bản xuất) trỏ host MinIO nội bộ `*.svc.cluster.local`, máy khác không mở được | platform | | chờ quyết định | Spec `docs/specs/2026-12-28-admin-audit.md` T-2, Q20 |
| PL-38 | Nhãn "đổi gì" (change-digest) tất định trên lịch sử phiên bản semantic model/metric/skill/forecast | platform | | todo | Tham chiếu qModel (`docs/research/qmodel/io-contract-and-tracing.md`: ModelVersionDigestEnum/fillDigest) |
| PL-39 | Công cụ/connector HTTP ngoài có làm mới token động (secret qua OpenBao) | platform | | todo | Tham chiếu qModel (`docs/research/qmodel/io-contract-and-tracing.md`: fetchDynamicToken/extractByPath) |
| PL-04 | Backup OpenBao, cảnh báo khi job backup lỗi, drill khôi phục đè cụm thật | platform | | doing | Postgres, MinIO, Qdrant và `make restore-drill` đã có |
| PL-06 | OTel → collector → Tempo, một câu hỏi là một trace xuyên khối | platform | | todo | |
| PL-10 | gVisor `RuntimeClass` cho `python-sandbox`, kèm escape test | platform | | todo | Preflight chỉ báo có hay không |
| PL-12 | Lượt chạy agent (`runs.py`) tính chi phí và chặn theo `max_cost_per_run` | platform | | todo | Lượt hỏi đáp đã chặn |
| PL-14 | HA tối thiểu: api ×2, worker-agent ×2, PodDisruptionBudget | platform | | todo | Manifest production đang `replicas: 1` |
| AE-16 | Kho thông điệp vi/en; ngày, số, múi giờ theo tổ chức ở api, worker, frontend | platform | | todo | Gộp GEN-43, AUD-13, AUD-14, AUD-16 |
| PL-18 | Job `migrate` chạy bằng vai `migrator` không phải superuser | platform | | todo | |
| PL-19 | Kong khai báo bằng decK thay `kong-setup.sh` | platform | | todo | ARCHITECTURE §13 |
| PL-20 | Secret qua Ansible rồi External Secrets đọc OpenBao, gồm URL CSDL của từng khối | platform | | todo | ARCHITECTURE §13, bộ ba script secret |
| PL-21 | vLLM và TEI chạy theo manifest | platform | | todo | ARCHITECTURE §13, làm trước tiên |
| PL-22 | Audience mapper vào `realm-export.json` | platform | | todo | ARCHITECTURE §13 |
| PL-23 | Xoá `fix-*.sh`, `ops/disk-alert.sh`, `dev/up.sh` khi phần thay đã chạy | platform | PL-31 | todo | ARCHITECTURE §13 |
| PL-31 | Alertmanager và webhook cảnh báo | platform | | todo | D54; chưa có trong `deploy/` |
| PL-32 | Kustomize base chung cho manifest dev và production | platform | | todo | Hai thư mục đang chép tay |
| PL-33 | Kênh Zalo cho cảnh báo và yêu cầu | platform | | todo | D10; `channels/gateway.py` chưa có |
| PL-34 | Ngân sách chi phí theo Data Space, dừng hoặc xin thêm khi vượt | platform | | todo | F15; theo lượt và theo agent đã có |
| PL-24 | Outbox qua Debezium thay relay của worker-agent | platform | | chờ quyết định | Relay hiện tại là đường duy nhất |
| PL-25 | Repo test: không còn `WAREHOUSE_PASSWORD__` trong `deploy/`, `backend/` | platform | | todo | |
| PL-26 | Ba vai (người hỏi, người dựng, quản trị) thay 11 vai mặc định | platform | | chờ quyết định | Theo spec ba vai và lịch sử |
| PL-40 | Policy OpenBao theo Data Space: AppRole đọc `tenants/<org>/spaces/<space>/*` thay vì `tenants/*` | platform | | todo | Hôm nay ranh giới Data Space của đường dẫn bí mật chỉ do api giữ (`catalog/common.py`); cần dời đường dẫn hiện có và đổi role `k8s_openbao` |
| PL-35 | Sửa chú thích trích sai số bất biến hoặc số đếm cũ | platform | | todo | `resolver.py:244`, `document/ports.py:27`, `qa/routes.py:577`, `catalogue/check.py:11` |
| RES-35 | Lịch sử git còn đoạn chép từ nguồn giấy phép hạn chế: viết lại hay giữ | platform | | chờ quyết định | Hỏi pháp chế nếu giao mã ra ngoài |
| PL-52 | Ghi `governance.model_usage` cho mỗi lượt gọi LiteLLM; token và lượt gọi model đang luôn 0 | platform | | todo | Spec `docs/specs/2026-12-28-admin-audit.md` H-14; đối chiếu spec nhà cung cấp AI |
| PL-53 | Giám sát: label `service` theo target, exporter Postgres, PgBouncer, Kafka, Qdrant, MinIO, OpenBao, Keycloak, LiteLLM, vLLM, dcgm, kube-state, blackbox; metric sao lưu; số SLO lên màn | platform | | todo | Spec `docs/specs/2026-12-28-admin-audit.md` H-5, H-6, §9.3; luật cảnh báo ở PL-31 |

# Tài liệu Data Agent

Đây là thiết kế duy nhất của repo. Luật làm việc (lệnh, cổng, test, đặt tên mã) ở [`CLAUDE.md`](../CLAUDE.md).
Người mới và phiên agent mới: đọc [PRODUCT](PRODUCT.md), [ARCHITECTURE](ARCHITECTURE.md), rồi file `design/` của
phần mình làm; việc tiếp theo lấy ở [BACKLOG](BACKLOG.md).

## 1. Mục lục

| File | Nội dung |
| --- | --- |
| [PRODUCT.md](PRODUCT.md) | Sản phẩm, người dùng, câu trả lời, định vị, phạm vi, mức tự chủ, Q1–Q10, bất biến 1–17 |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Khối triển khai, modular monolith, hợp đồng module, outbox, topology, môi trường, sổ tên, kế hoạch bỏ script, rủi ro |
| [DECISIONS.md](DECISIONS.md) | Sổ quyết định D1… và bảng tra các họ ID cũ |
| [BACKLOG.md](BACKLOG.md) | Việc còn mở, theo miền |
| [design/agent.md](design/agent.md) | Agent hỏi đáp: vòng graph, tool, corpus, SQL, nhãn tin cậy, bước và luồng stream |
| [design/data.md](design/data.md) | Nguồn, nạp, dataset có phiên bản, snapshot, chất lượng, lineage, ghi ngược |
| [design/analytics.md](design/analytics.md) | Con số có nguồn, biểu đồ, sandbox Python, theo dõi, dự báo, báo cáo |
| [design/documents.md](design/documents.md) | Nhận, đọc (Docling), bảng và ô, chunk, truy hồi, claim, chất lượng tài liệu |
| [design/api.md](design/api.md) | Khối `api`: kernel, A2/A3, problem+json, ETag, idempotency, hợp đồng JSON, mã lỗi |
| [design/database.md](design/database.md) | Bộ sinh DDL/ORM, routines, vai trò, RLS, `scoped_session`, migration |
| [design/ui.md](design/ui.md) | Hệ thiết kế, khung bốn app, mẫu màn, màn hỏi đáp, khoảng trống API |
| [design/evaluation.md](design/evaluation.md) | Bộ dữ liệu, golden case, rubric, scorer, scorecard, cổng phát hành, hiệu chỉnh |
| [design/checklist/README.md](design/checklist/README.md) | Độ phủ tài liệu thiết kế hệ thống (sinh bởi `make design-checklist`) |
| [RUNBOOK.md](RUNBOOK.md) | Vận hành cụm: URL, đăng nhập, deploy, OpenBao, sao lưu, xử lý sự cố |
| [SECURITY.md](SECURITY.md) | Kiểm soát bảo mật và việc gia cố trước phát hành |
| [AGENT-HOOKS.md](AGENT-HOOKS.md) | Hook của agent lập trình trong repo |
| [eval/README.md](eval/README.md) | Bản ghi đo có ngày (không phải thiết kế) |
| [research/README.md](research/README.md) | Nghiên cứu sản phẩm và mã nguồn bên ngoài |
| `specs/` | Spec và plan đang chờ duyệt hoặc đang làm (§2 mục 5) |

## 2. Quy ước

1. **Một chủ đề, một file.** Trước khi viết, tìm file đang sở hữu chủ đề (mục lục ở §1) và sửa file đó. Không
   tạo bộ tài liệu mới, không tạo file "cập nhật của file X".
2. **Thiết kế viết hiện trạng.** Không có khối "Đã làm (ngày)", "Lỗi thời từ…", "Hiện tại ở HEAD…", nhật ký từng
   đợt hay tên người. Khi mã đổi, câu sai được viết lại trong cùng commit.
3. **Quyết định vào [DECISIONS](DECISIONS.md)**: ID, ngày, quyết định, lý do ngắn, trạng thái (`hiệu lực` /
   `thay bởi D-x` / `bỏ` / `chờ`). Thêm dòng, không sửa lại dòng cũ ngoài trạng thái. Đổi hướng là thêm một dòng
   và viết lại file thiết kế, không dựng bộ mới.
4. **Số đo vào `eval/`**: mỗi file ghi ngày, SHA, lệnh, model đang chạy, rồi không sửa nữa. File thiết kế không
   chép số đo, chỉ link tới bản ghi.
5. **Spec có vòng đời.** Spec và plan nằm ở `docs/specs/YYYY-MM-DD-<slug>.md`, có dòng `Trạng thái: chờ duyệt` hoặc
   `Trạng thái: đang làm`. Mã chỉ được sửa sau khi chủ sản phẩm nhận xét spec. Xong việc, phần còn đúng gộp vào
   `design/<miền>.md` và spec bị xoá trong cùng commit. Mã trích `design/`, không trích spec.
6. **Backlog chỉ có việc mở.** Commit làm xong một việc xoá dòng của nó và ghi ID trong commit message; lịch sử
   tra bằng `git log --grep <ID>`.
7. **Tên file.** Ở `docs/`: `SCREAMING-KEBAB.md`. Trong thư mục con: `kebab-case`, ASCII, không dấu, không khoảng
   trắng. Đề mục đánh số (`## 1.`, `### 1.2`) để mã trích được bằng `docs/design/<file>.md §1.2`.
8. **Ngôn ngữ.** Mỗi file một ngôn ngữ. Sản phẩm, thiết kế, quyết định, backlog viết tiếng Việt; RUNBOOK,
   SECURITY, AGENT-HOOKS và `CLAUDE.md` giữ tiếng Anh. Tên trong mã, lệnh và đường dẫn giữ nguyên.
9. **ID.** Việc mới dùng họ theo miền: `AE` agent, `DF` dữ liệu, `AL` phân tích, `DI` tài liệu, `EV` đánh giá,
   `PL` nền tảng, `UI` giao diện. Quyết định dùng `D<n>`. Các họ cũ đóng băng, tra ở
   [DECISIONS §2](DECISIONS.md). `UC-`, `AC-`, `BR-`, `ADR-28…49` là ID của tài liệu thiết kế hệ thống, giữ nguyên.
10. **Mã trích tài liệu** dạng `docs/design/<file>.md §n`. Migration đã phát hành và file DB sinh tự động
    (`backend/alembic/versions`, `backend/alembic/sql`, `definitions.json`, `dataagent_db/models`,
    `schema/csdl/source`) giữ đường dẫn cũ; tra ở §4.

`tests/unit/repo/test_docs.py` kiểm bằng máy: link và đường dẫn trích trong mã trỏ tới file và mục có thật, mọi
file thiết kế có trong mục lục, tên đúng mục 7, `design/` không chứa dấu vết lịch sử, mỗi spec có trạng thái.

## 3. Thứ bậc nguồn

`CLAUDE.md` là luật làm việc; `docs/` là thiết kế. Tài liệu thiết kế hệ thống trên Claude Doc
(`Bj37w3AihkBFvQzPZxcrBc`) là bản yêu cầu đã chụp: ID UC/AC/BR/ADR-28…49 đọc qua
`design/checklist/design-snapshot.json`. Khi nó lệch repo, repo đúng và chỗ lệch ghi ở [DECISIONS](DECISIONS.md).

## 4. Đường dẫn cũ → mới

Ngày 19/12/2026 ba bộ tài liệu `docs/v3/`, `docs/blueprint/` và `docs/superpowers/` được gộp vào cây này và xoá
(git giữ bản cũ). Mã thường đã trỏ đường dẫn mới; bảng này dành cho file đóng băng (§2 mục 10), commit cũ và trí nhớ.

### 4.1 Theo file

| Cũ | Mới |
| --- | --- |
| `docs/v3/README.md` | §1 của file này; ID quyết định cũ ở [DECISIONS](DECISIONS.md) §2 |
| `docs/v3/00-product-strategy.md` | [PRODUCT](PRODUCT.md) (§0 → §8, §1 → §2, §5 → §9, §6 → §7, §10 → §10) |
| `docs/v3/01-agent-core-and-ui.md` | [PRODUCT](PRODUCT.md) §5, §6, §9; [agent](design/agent.md) §3, §9, §10, §15; [ui](design/ui.md) §1, §4.4, §5; [evaluation](design/evaluation.md) §4 |
| `docs/v3/02-market-solution.md` | [PRODUCT](PRODUCT.md) §4; phần thị trường đã bỏ |
| `docs/v3/03-r0-technical-design.md` | R0 đã xong; adapter MCP ở [agent](design/agent.md) §8.8 |
| `docs/v3/04-backlog.md` | [BACKLOG](BACKLOG.md) |
| `docs/v3/05-ui-v3.md` | [ui](design/ui.md) (§1 → §2, §2 → §3, §3 → §4, §4 → §5–§7) |
| `docs/v3/06-api-v1.md` | §1 → [ARCHITECTURE](ARCHITECTURE.md) §2; §2–§4 → [api](design/api.md) §1–§5 |
| `docs/v3/06-r0-9-model-benchmark.md` | [eval/2026-10-13-model-benchmark.md](eval/2026-10-13-model-benchmark.md) |
| `docs/v3/07-database.md` | [database](design/database.md) |
| `docs/v3/07-r0-13-acceptance.md` | lỗi còn thật ở [BACKLOG](BACKLOG.md); biên bản đã bỏ |
| `docs/v3/08-legacy-cutover.md` | §5 → [ARCHITECTURE](ARCHITECTURE.md) §12; việc dời dịch vụ cũ ở D20 |
| `docs/v3/09-target-deploy-and-cleanup.md` | [ARCHITECTURE](ARCHITECTURE.md) (§1 → §1, §2 → §11, §4 → §6–§8, phụ lục A → §13) |
| `docs/v3/10-design-checklist.md`, `docs/v3/checklist/` | [design/checklist/](design/checklist/README.md) (`coverage.md` là file sinh) |
| `docs/v3/11-asker-big-update.md` | [ui](design/ui.md) §5 |
| `docs/v3/eval/*` | [eval/](eval/README.md) |
| `docs/blueprint/README.md`, `00-ASSESSMENT.md`, `STRATEGY.md` | [PRODUCT](PRODUCT.md), [ARCHITECTURE](ARCHITECTURE.md) §14, [DECISIONS](DECISIONS.md) |
| `docs/blueprint/ARCHITECTURE.md` | [ARCHITECTURE](ARCHITECTURE.md) (§3 → §3, §7 → §4, §8.3 → §9, §9 → §11); ADR của nó ở [DECISIONS](DECISIONS.md) §2 |
| `docs/blueprint/ASK_ENGINE_SPEC.md` | [agent](design/agent.md); §6.1 → [data](design/data.md) §11 |
| `docs/blueprint/CONFIDENCE_SPEC.md` | [evaluation](design/evaluation.md) §9; §4 → [agent](design/agent.md) §9.4 |
| `docs/blueprint/DATA_PIPELINE_SPEC.md` | [data](design/data.md) |
| `docs/blueprint/ANALYTICS_SPEC.md` | [analytics](design/analytics.md); §3 E → [evaluation](design/evaluation.md) §5 |
| `docs/blueprint/DOCUMENT_INTELLIGENCE_SPEC.md` | [documents](design/documents.md); §11 → [evaluation](design/evaluation.md) §11 |
| `docs/blueprint/DATASET_AND_EVALUATION.md` | [evaluation](design/evaluation.md) (§5.4 rubric → §4) |
| `docs/blueprint/API_AND_SCHEMA_CONTRACTS.md` | [api](design/api.md); §2 → [database](design/database.md) |
| `docs/blueprint/CODING_AGENT_INSTRUCTIONS.md` | `CLAUDE.md`; [api](design/api.md) §3, §10; [database](design/database.md) §8 |
| `docs/blueprint/IMPLEMENTATION_BACKLOG.md` | [BACKLOG](BACKLOG.md) |
| `docs/blueprint/OPEN_SOURCE_RESEARCH.md`, `evidence/oss-*.md`, `evidence/datasets.md` | [research/](research/README.md) |
| `docs/blueprint/evidence/baseline.md` | [eval/2026-11-12-baseline.md](eval/2026-11-12-baseline.md) |
| `docs/blueprint/evidence/audit-*.md` | bỏ (ảnh chụp mã ngày 12/11) |
| `docs/superpowers/specs/*`, `plans/*` | phần còn đúng ở `design/` theo miền; việc chưa làm ở [BACKLOG](BACKLOG.md) |
| `docs/reports/`, `docs/research/research_notes/` | [research/holistics/](research/holistics/README.md) |
| `docs/diagrams/*` | bỏ (vẽ đường governed đã xoá) |
| `DESIGN.md` | [ui](design/ui.md) |

### 4.2 Mục được file đóng băng trích

| Trích trong | Mục cũ | Mục mới |
| --- | --- | --- |
| `v3_0003_runtime_reviews.py` | `docs/v3/03` R0-3, `docs/v3/09` | R0 đã xong; [ARCHITECTURE](ARCHITECTURE.md) §1 |
| `v3_0037_eval_item_golden_fields.py` | DATASET_AND_EVALUATION §5.1 | [evaluation](design/evaluation.md) §3.1 |
| `v3_0038_outbox_retry_and_dead_letter.py` | blueprint ARCHITECTURE §7 | [ARCHITECTURE](ARCHITECTURE.md) §4 |
| `v3_0040_dataset_snapshot_and_contract.py` | DATA_PIPELINE_SPEC §2; API_AND_SCHEMA_CONTRACTS §2.1–2.3 | [data](design/data.md) §8.3; [database](design/database.md) §5 |
| `v3_0045`, `dataagent.sql`, `definitions.json`, `tab3b.md`, `models/qa.py` | blueprint ARCHITECTURE §9.5 | [agent](design/agent.md) §11.2 |
| `v3_0054_document_elements.py`, `dataagent.sql`, `definitions.json`, `models/document.py` | DOCUMENT_INTELLIGENCE_SPEC §4.1, §4.3, §4.4; API_AND_SCHEMA_CONTRACTS §2.5, §2.6 | [documents](design/documents.md) §4.1, §4.3, §4.4 |
| `v3_0056_alert_figures.py` | ANALYTICS_SPEC F-20 B.3 | [analytics](design/analytics.md) §9.3 |
| `v3_0059_workspace_from_alert.py` | ANALYTICS_SPEC F-20 B.4 | [analytics](design/analytics.md) §9.6 |
| `v3_0060_document_folded_search.py` | DOCUMENT_INTELLIGENCE_SPEC §6.2 | [documents](design/documents.md) §6.2 |
| `v3_0061_report_formats_html.py` | ANALYTICS_SPEC §7 | [analytics](design/analytics.md) §11.2 |
| `v3_0062_execution_identity.py` | ASK_ENGINE_SPEC §6.1 | [data](design/data.md) §11 |

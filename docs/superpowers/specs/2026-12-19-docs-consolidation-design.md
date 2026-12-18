# Gộp tài liệu về một bộ duy nhất

Ngày 19/12/2026. Trạng thái: **đã duyệt 19/12, chờ `feat/needs-you-subjects` và `refactor/engine-split` merge vào `main`
rồi mới làm** (`chore/deadcode` đã merge). Sáu câu ở §8 lấy theo khuyến nghị (chủ sản phẩm chọn "đợi hai nhánh merge rồi gộp").

## 1. Vấn đề

`docs/` có 89 file, khoảng 53 nghìn dòng. Phần thiết kế viết tay (`docs/v3`, `docs/blueprint`,
`docs/superpowers`) là khoảng 14 300 dòng, chia thành ba bộ cùng nhận là chuẩn, cộng thêm một bộ ở ngoài repo:

| Bộ | Tự nhận | Thực tế |
| --- | --- | --- |
| Claude Doc `Bj37w3AihkBFvQzPZxcrBc` (ngoài repo) | `06-api-v1.md`: "lệch thì tài liệu đúng" | vẫn mô tả gói ngành (D13) và kho lãnh đạo (D14) đã xoá |
| `docs/v3/` (06/10) | "thiết kế duy nhất" (cả `CLAUDE.md`) | khoảng 22 % mục còn đúng với mã; mô tả router, Plan IR, frame và `workflow_runtime` đã không còn |
| `docs/blueprint/` (12/11) | "thắng `04-backlog.md`" | xây trên governed-first; ngày 25/11 chủ sản phẩm đảo hướng, tài liệu chỉ được chèn khối "Lỗi thời từ 25/11" |
| `docs/superpowers/` (theo tính năng) | được mã trích làm thiết kế | 7/9 spec đã làm xong, 2 spec đã bị thay; 8/9 plan không tick ô nào |

Năm agent đã đọc từng mục và đối chiếu với mã. Kết quả dùng cho spec này: mục nào còn đúng, mục nào lỗi thời,
mục nào chỉ còn là lịch sử. Mâu thuẫn tiêu biểu:

- Ngưỡng vote SQL: docs ghi ≥ 4/6, `sqlgen/vote.py:30` là `ANSWER_AT = 6`.
- Số endpoint A2 ghi ở năm chỗ, năm con số khác nhau (379, 383, 431, 448, 455).
- Docs ghi "5 khối"; mã có 7 deployable, thêm `worker_document` và `python_sandbox`.
- Model: docs ghi Qwen3-14B; model đang chạy là Qwen3.6-35B-A3B.
- If-Match thiếu: docs ghi 412; `kernel/etag.py` trả 428.
- `ADR-54` mang hai nghĩa: trong blueprint là DuckDB + gVisor, trong mã là sổ đăng ký tool.
- Ký hiệu D trùng: `D1–D14` là quyết định, `D-n` là lỗi dữ liệu.
- Ký hiệu F trùng ba nghĩa: `F1–F15`, `F-01…F-31` và "tab 7 F1".
- `AGENTS.md` là bản chép cũ của `CLAUDE.md`: vẫn ghi lint đỏ, thiếu khoảng 25 lệnh và thiếu §8b.

Gốc rễ: mỗi lần đổi hướng lại thêm một bộ tài liệu mới. Không lần nào gộp vào bộ cũ hay xoá bộ cũ.

## 2. Mục tiêu và ngoài phạm vi

**Mục tiêu**

1. Mỗi chủ đề có đúng một nơi viết, và nơi đó viết đúng hiện trạng của mã.
2. Có quy ước tài liệu, máy kiểm được, để lần đổi hướng sau không đẻ thêm bộ mới.
3. Mọi chỗ mã, Makefile và `CLAUDE.md` trích tài liệu vẫn dẫn tới đúng chỗ.
4. Tài liệu thiết kế giảm từ khoảng 14 300 dòng xuống ≤ 3 500 dòng, mà không mất điều gì còn đúng.

**Ngoài phạm vi**

- Nội dung bên trong `docs/research/`. Chỉ đổi tên, lập chỉ mục và gom các nghiên cứu đang nằm ở chỗ khác vào.
- README đặt cạnh mã: `deploy/*`, `tests/README.md`, `model/eval/*`.
- Rút gọn bảng lệnh trong `CLAUDE.md`. Việc này tách thành việc riêng.
- Sửa mã. Chỉ sửa chú thích có trích đường dẫn tài liệu.

## 3. Thiết kế

### 3.1 Mẫu áp dụng

- **Single source of truth**: một chủ đề, một file; nơi khác chỉ được link tới.
- **Diátaxis (rút gọn)**: tách bốn loại tài liệu. Thiết kế là giải thích và tham chiếu (`design/`). Vận hành là
  hướng dẫn làm (`RUNBOOK.md`). Số đo là bản ghi (`eval/`). Nghiên cứu là tư liệu bên ngoài (`research/`).
  Lẫn bốn loại trong một file là nguyên nhân chính khiến 05-ui-v3, ASK_ENGINE_SPEC và 04-backlog phình to.
- **Decision log kiểu ADR (Nygard)**: quyết định ghi thêm vào sổ, không sửa lại. Quyết định bị thay thì ghi
  trạng thái "thay bởi D-x". Đổi hướng thì thêm một dòng vào sổ và viết lại file thiết kế, không dựng bộ mới.
- **Living documentation, docs-as-code**: file thiết kế mô tả hiện trạng, lịch sử để git giữ. Một test trong
  suite `repo` kiểm link, tên file và mục lục.

### 3.2 Cây đích

```
docs/
  README.md               mục lục duy nhất + quy ước tài liệu (§3.3) + bảng đường dẫn cũ → mới
  PRODUCT.md              sản phẩm, người dùng, phạm vi, định vị, bất biến 1–17, mức tự chủ theo vai
  ARCHITECTURE.md         khối triển khai (7 deployable), ranh giới schema, outbox, topology, sổ tên, rủi ro
  DECISIONS.md            sổ quyết định D1… (có ngày, trạng thái, thay bởi); bảng ID cũ → nơi ở mới
  BACKLOG.md              chỉ việc todo/doing, mỗi việc một dòng
  RUNBOOK.md              giữ nguyên chỗ cũ (17 file trỏ tới)
  SECURITY.md             giữ
  AGENT-HOOKS.md          giữ, sửa phần lỗi thời (.cursor, .codex, AGENTS.md)
  design/
    agent.md              vòng agent, tool, corpus, bộ nhớ, hỏi lại, sqlgen + vote, nhãn tin cậy, luồng bước
    data.md               nguồn, ingest có phiên bản, snapshot, DQ gate, profiling, lineage, prep
    analytics.md          LLM không tính số, insights, chart check, sandbox, monitor, forecast, report
    documents.md          intake, Docling, element/bảng/ô, chunk, truy hồi, claim, chất lượng
    api.md                kernel /v1, A2/A3, problem+json, ETag, idempotency, SSE, hợp đồng JSON
    database.md           bộ sinh DDL/ORM, routines, RLS, scoped_session, quy ước migration
    ui.md                 hệ thiết kế, khung bốn app, mẫu màn, luồng hỏi đáp, khoảng trống API
    evaluation.md         bộ dữ liệu (AW, TLC, SEC), golden case, rubric, scorer, scorecard, cổng, hiệu chỉnh
    checklist/            README.md, status.tsv, design-snapshot.json, coverage.md (sinh tự động)
  specs/                  spec và plan đang duyệt hoặc đang làm; xoá khi xong (§3.3 mục 5)
  eval/                   bản ghi đo có ngày + SHA: YYYY-MM-DD-<chủ-đề>.md
  research/               nghiên cứu bên ngoài (đã có), thêm holistics/, oss-*, datasets, open-source-research
```

Sẽ biến mất: `docs/v3/`, `docs/blueprint/`, `docs/superpowers/`, `docs/reports/`, `docs/diagrams/`, `DESIGN.md`
ở gốc repo. `AGENTS.md` thành symlink tới `CLAUDE.md`, để Codex và các agent khác đọc đúng một bản.

### 3.3 Quy ước tài liệu (sẽ thành §"Quy ước" của `docs/README.md`; `CLAUDE.md` §3 và §8b.6 trỏ tới)

1. **Một chủ đề, một file.** Trước khi viết, tìm file đang sở hữu chủ đề đó (theo mục lục) và sửa file ấy.
   Không tạo bộ tài liệu mới, không tạo file "cập nhật của file X".
2. **Thiết kế viết hiện trạng.** Không có khối "Đã làm (ngày)", "Lỗi thời từ…", "Hiện tại ở HEAD…", nhật ký từng
   đợt hay tên người. Khi mã đổi, viết lại câu sai trong cùng commit.
3. **Quyết định vào `DECISIONS.md`.** Mỗi dòng gồm ID, ngày, quyết định, lý do ngắn, trạng thái
   (`hiệu lực` / `thay bởi D-x` / `bỏ`). File thiết kế chỉ ghi kết quả của quyết định và link tới ID.
4. **Số đo vào `eval/`.** Mỗi file ghi ngày, SHA, lệnh đã chạy, model đang chạy; sau đó không sửa nữa. File
   thiết kế không chép số đo; chỉ link tới bản ghi gần nhất.
5. **Spec và plan có vòng đời.** Nằm ở `docs/specs/YYYY-MM-DD-<slug>.md`, kèm dòng `Trạng thái: chờ duyệt |
   đang làm`. Spec phải được chủ sản phẩm nhận xét rồi mới sửa mã. Xong việc thì phần còn đúng gộp vào
   `design/<miền>.md`, spec và plan bị xoá trong cùng commit. Mã không trích spec; mã trích `design/`.
6. **Backlog chỉ có việc mở.** Xong việc thì xoá dòng trong cùng commit, commit message ghi ID. Lịch sử tra bằng
   `git log --grep <ID>`.
7. **Tên file.** Ở `docs/`: `SCREAMING-KEBAB.md`. Trong thư mục con: `kebab-case.md`, ASCII, không dấu, không
   khoảng trắng. Mục đánh số `## 1.`, `### 1.2` để mã trích được bằng `§1.2`.
8. **Ngôn ngữ.** Mỗi file viết một ngôn ngữ. Mặc định file mới viết tiếng Việt; tên trong mã, lệnh và đường
   dẫn giữ nguyên tiếng Anh. Xem §8 câu 2 cho file vận hành.
9. **ID.** Việc mới dùng một trong các họ theo miền: `AE` (agent), `DF` (dữ liệu), `AL` (phân tích), `DI` (tài
   liệu), `EV` (đánh giá), `PL` (nền tảng), `UI` (giao diện, họ mới). Quyết định dùng `D<n>`. Các họ còn lại
   (R0, R1, RES, AGC, AN, RG, AUD, GEN, KB, DA, IA, F-nn, Q, ADR-5x của blueprint) đóng băng: không cấp số mới.
   `DECISIONS.md` có bảng tra họ cũ. `UC-`, `AC-`, `BR-`, `ADR-28…49` là ID của tài liệu thiết kế hệ thống,
   giữ nguyên.
10. **Mã trích tài liệu** dạng `docs/design/<miền>.md §n`. Migration đã phát hành và file DB sinh tự động
    (`alembic/versions`, `alembic/sql`, `definitions.json`, `dataagent_db/models`) không sửa; đường dẫn cũ trong
    các file đó tra bằng bảng "đường dẫn cũ → mới" ở `docs/README.md`.

### 3.4 Thứ bậc nguồn (thay mọi câu "X thắng Y" hiện có)

`CLAUDE.md` là luật làm việc. `docs/` là thiết kế duy nhất của repo. Claude Doc thiết kế hệ thống thành **bản
yêu cầu đã chụp**: dùng ID UC/AC/BR/ADR-28…49 qua `design/checklist/design-snapshot.json`. Khi Claude Doc lệch
repo, repo đúng; chỗ lệch ghi vào `DECISIONS.md`, như D13 và D14 đang làm. (Cần duyệt: §8 câu 1.)

### 3.5 Kiểm bằng máy: `tests/unit/repo/test_docs.py`

Chạy trong suite `repo` (ảnh dev-tools), có trong `make test-unit` và CI:

1. Mọi link tương đối trong `docs/**/*.md`, `CLAUDE.md` và `README.md` trỏ tới file có thật. Nếu link có anchor
   `§n` hoặc `#n-…`, đề mục đó phải tồn tại.
2. Mọi chuỗi `docs/<đường dẫn>` trong file tracked ngoài `docs/` trỏ tới file có thật. Trừ các nhóm ở §3.3
   mục 10, và `frontend/src/lib/v1/{openapi.json,schema.ts}` (sinh lại bằng `make api-types`).
3. Mọi file trong `docs/` (trừ `research/`, `eval/`, `specs/`, `design/checklist/`) có tên trong mục lục
   `docs/README.md`.
4. Tên file đúng §3.3 mục 7.
5. `docs/design/` không chứa các cụm "Lỗi thời", "Đã làm (", "HEAD `". Đây là kiểm thô cho §3.3 mục 2.
6. Mỗi file trong `docs/specs/` có dòng `Trạng thái:`.

`tests/design_checklist.py` đổi ba hằng số đường dẫn (`SNAPSHOT`, `STATUS`, `OUTPUT` → `docs/design/checklist/`)
và link ở dòng 289. `--check` của CI phải xanh trong cùng commit.

## 4. Bản đồ nguồn → đích

Dựa trên bảng từng mục của năm agent. Mục "bỏ" là mục lỗi thời hoặc chỉ còn là lịch sử; git vẫn giữ. Mục "giữ"
được **viết lại theo mã**, không chép nguyên: khoảng một nửa phần còn đúng của 00/01 nêu một quy tắc vẫn đúng
nhưng trên cơ chế đã xoá.

| Nguồn | Dòng | Giữ → đích | Bỏ |
| --- | --- | --- | --- |
| v3/README | 66 | bảng D1–D14 → DECISIONS | thứ tự đọc, lịch sử |
| v3/00-product-strategy | 424 | §0 Q1–Q10, §1, §5, §6 T1–T3 → PRODUCT; §10 → evaluation; §2, §11 → research | §3 (ảnh chụp mã 06/10, B1–B10), §4.2 router, §4.3, §7, §9 R0–R4 |
| v3/01-agent-core-and-ui | 522 | §2, §4 F1–F15 (phạm vi), bất biến 16–17 → PRODUCT; §3.2, 3.4, 3.5, 3.10, quy tắc nhãn yếu nhất → agent; §5.1, 5.6 → ui; §6 → evaluation; §0, §1, §3.8, §9 → research | §3.1, 3.3 Plan IR, 3.9, §5.2, 5.5 frame |
| v3/02-market-solution | 267 | §4.1 định vị → PRODUCT (≈ 25 dòng); §1–§3 → research | §4.2–§7 |
| v3/03-r0-technical-design | 342 | §2 MCP adapter → agent (≈ 10 dòng) | còn lại (R0 xong) |
| v3/04-backlog | 419 | việc mở đã kiểm lại → BACKLOG | §0 người và Linear, việc xong, §4–§5 |
| v3/05-ui-v3 | 684 | §1–§3, luồng hỏi đáp, khoảng trống API → ui; action của bước → agent | nhật ký nối API từng màn (≈ 340 dòng), "semantic path", "theo Figma" |
| v3/06-api-v1 | 228 | §1 ADR-28…31 → ARCHITECTURE; §2–§4 → api | §5, phần "SQL khám phá" và "giới hạn" |
| v3/06-r0-9-model-benchmark | 63 | → eval/2026-10-13-model-benchmark.md | |
| v3/07-database | 91 | → database (sửa "Audit service", v3_0083 → v3_0086) | |
| v3/07-r0-13-acceptance | 133 | lỗi còn thật (nếu có) → BACKLOG | toàn bộ |
| v3/08-legacy-cutover | 102 | §5 hạ tầng không được xoá → ARCHITECTURE | còn lại |
| v3/09-target-deploy-and-cleanup | 181 | §1 (viết lại, 7 khối), §2 quy ước tên, §4.1/4.2/4.4, phụ lục A bỏ script → ARCHITECTURE | §3 G0–G5, §5, §6 |
| v3/10-design-checklist + checklist/ | 2 300 | → design/checklist/ (sửa số đếm) | |
| v3/11-asker-big-update | 79 | bố cục lượt trả lời → ui | phần còn lại (đã làm) |
| v3/eval/* | 365 | → eval/ (tách theo ngày) | ds-bh-sqlgen-ablation |
| blueprint/README, 00-ASSESSMENT | 298 | §2.4 phần phải giữ, §10.5 rủi ro → ARCHITECTURE; số baseline → eval; glossary ID → DECISIONS | còn lại |
| blueprint/STRATEGY | 125 | Q1, 2, 6, 9, §5 mục tiêu cổng, §7 → PRODUCT/evaluation; §6 → DECISIONS | §2, §3 (chỉ giữ bảng tra F-nn), §4 |
| blueprint/ARCHITECTURE | 461 | §3, §8.2–8.3, §9 sổ tên (đã sửa) → ARCHITECTURE; §5.x → data/agent/documents; §6 → api; ADR-50…59 → DECISIONS | §1, §4, §8.1, sơ đồ governed |
| blueprint/ASK_ENGINE_SPEC | 910 | đợt 1–2 ngày 25/11, C4, AE-02, §3.3, 4.4, 5, 6, 8.1, 9, 10 → agent (≈ 315 dòng) | §0, 1, 2 A/B, 3.1–3.2, 4.3, 7 B, 13–15 |
| blueprint/CONFIDENCE_SPEC | 315 | §2–§4, §6–§7 → evaluation; số đo → eval | §0, §5 phần resolver/router, §8 |
| blueprint/CODING_AGENT_INSTRUCTIONS | 158 | ý còn thiếu → CLAUDE.md (≈ 10 dòng) | còn lại (trùng CLAUDE.md) |
| blueprint/IMPLEMENTATION_BACKLOG | 298 | 33 việc mở → BACKLOG | còn lại |
| blueprint/DATA_PIPELINE_SPEC | 470 | §0–§7 → data (≈ 200 dòng) | khối "Hiện tại", D/E, §8–§9 |
| blueprint/ANALYTICS_SPEC | 455 | §0, 2, 3 B, 4 B, 5–7 → analytics; §3 E → evaluation | §1 (viết lại), D/E, §8–§10 |
| blueprint/DOCUMENT_INTELLIGENCE_SPEC | 723 | §0–§10 → documents (≈ 400 dòng); §11 → evaluation | khối "Hiện tại", §12–§14 |
| blueprint/DATASET_AND_EVALUATION | 572 | §1–§3, §5, §6.1–6.3 → evaluation (≈ 440 dòng) | §2.8, §6.4 |
| blueprint/API_AND_SCHEMA_CONTRACTS | 963 | §1, §3 (phần còn đúng), §4–§6 → api; §2 → database (≈ 390 dòng) | §7, §8, schema lỗi thời |
| blueprint/OPEN_SOURCE_RESEARCH + evidence/oss-*, datasets | 630 | → research/ | |
| blueprint/evidence/audit-* (5 file) | 516 | | toàn bộ |
| blueprint/evidence/baseline | 16 | → eval/2026-11-12-baseline.md | |
| superpowers/specs (9) + plans (9) | 3 380 | phần còn đúng → agent/ui/analytics/database (≈ 300 dòng); needs-you giữ ở specs/ tới khi xong | còn lại |
| reports/Holistics, research_notes/ | 1 050 | → research/holistics/ (README + 4 file) | thư mục rỗng |
| diagrams/* | 15 600 | | toàn bộ (không ai trỏ tới, vẽ đường governed) |

Ước lượng sau khi gộp và bỏ phần trùng giữa các nguồn (06-api với CONTRACTS, 07 với CONTRACTS §2, trùng với
`CLAUDE.md`): thiết kế viết tay khoảng 3 300–3 500 dòng (hiện khoảng 14 300); `eval/` khoảng 400 dòng;
`research/` thêm khoảng 1 650 dòng. Số thật báo cáo khi xong.

## 5. Việc mở chuyển vào BACKLOG

Hai backlog có 74 việc mở (04-backlog) và 33 việc mở (IMPLEMENTATION_BACKLOG). Theo đối chiếu với mã, khoảng 25
việc thực ra đã xong hoặc không còn nghĩa. Mỗi việc được kiểm lại khi chuyển: việc đã xong thì đóng (commit
message ghi bằng chứng `file:dòng`), việc còn nghĩa thì giữ, ghi lại theo hiện trạng.

- **Có vẻ đã xong**: KB-01, RG-01, RG-02, RG-05, RG-07, AUD-01, AUD-05, RES-34, AGC-04, AGC-14…21, PL-16.
- **Không còn nghĩa sau 25/11**: RES-05 (quy tắc chất lượng trước độ trễ), AE-12, AE-15 bản cũ, phần viết lại
  câu hỏi của DI-18, R0-13 (không còn ai ký).
- **Cần viết lại phạm vi**: AE-24 (chỉ còn `sqlgen_vote`), AE-19 (cho agent).
- **Phụ thuộc quyết định của bạn**: EV-02, EV-04, EV-06 (có giữ SEC không); EV-17 (cần người ngoài đọc mù);
  IA-02 Analyst Workspace; G1, G3, G4, G5 của spec ba vai (chưa làm; còn muốn làm không).

## 6. Các bước triển khai

Làm trên worktree, nhánh `docs/consolidate`. Không đụng checkout chung, vì có phiên khác đang làm ở
`Data-Agent-needs-you`. Mỗi bước là một commit; cổng của từng bước phải xanh trước khi sang bước sau.

| # | Bước | Gồm |
| --- | --- | --- |
| 1 | Khung và luật | `docs/README.md` (mục lục, quy ước, bảng đường dẫn cũ → mới); `test_docs.py` (lúc đầu chỉ cảnh báo); `AGENTS.md` → symlink; xoá `DESIGN.md`; sửa README gốc (bỏ `docs/v2`) |
| 2 | ARCHITECTURE + DECISIONS | quyết định D1–D14, Q1–Q10, ADR-50…59 của blueprint đổi thành D15… (ADR-54 hết trùng), bảng tra họ ID cũ |
| 3 | PRODUCT | |
| 4 | `design/` từng miền | agent → data → analytics → documents → api → database → ui → evaluation, mỗi miền một commit; sửa chú thích trong mã trích miền đó cùng commit; `make api-types` khi docstring api đổi |
| 5 | BACKLOG | kiểm lại từng việc mở (§5) |
| 6 | eval/, research/, checklist | chuyển, đổi tên; sửa `tests/design_checklist.py` |
| 7 | Xoá và chốt | xoá `v3/`, `blueprint/`, `superpowers/` (trừ needs-you), `reports/`, `diagrams/`; viết lại `CLAUDE.md` §1 (các dòng trích), §3, §7, §8b.6, §9; `test_docs.py` chuyển sang chặn |
| 8 | Dọn và giám sát | agent dọn tìm chỗ còn trùng; agent giám sát đối chiếu diff với spec này và các cổng, rồi trả thông báo ngắn cho bạn |

Viết lại nội dung (bước 2–5): mỗi câu khẳng định về mã phải được đối chiếu với đúng `file:dòng` lúc viết, không
chép từ tài liệu cũ. Agent giám sát lấy mẫu kiểm lại.

## 7. Bất biến và cổng

- Không mất điều gì còn đúng. Mọi mục "giữ" ở §4 có chỗ ở mới; agent giám sát dò lại bảng §4.
- Không link gãy: `test_docs.py` xanh, cả mục 1 và mục 2 (đường dẫn trong mã).
- `python tests/design_checklist.py --check` xanh; `make design-checklist` sinh ra file giống hệt, chỉ khác đường dẫn.
- `make lint` (sửa chú thích Python), `make frontend-lint` (sửa chú thích TS), `make test-related`,
  `make test-unit UNIT_SUITES=repo:dataagent/dev-tools:local`.
- `tests/unit/repo/test_run_suites.py:89` đổi ví dụ `docs/v3/04-backlog.md` → `docs/BACKLOG.md`.
- Spec và plan needs-you (đang làm ở worktree khác) giữ nguyên chỗ cũ cho tới khi nhánh đó merge, rồi mới
  chuyển vào `docs/specs/`.
- Không có bước nào chạy deploy hay ghi vào cụm.

## 8. Quyết định (19/12: lấy theo khuyến nghị)

Câu 5 không có khuyến nghị: các việc treo giữ trong BACKLOG, ghi rõ "chờ quyết định", để chủ sản phẩm đóng sau.
Spec và plan needs-you: nhánh đó merge xong thì gộp như mọi spec đã xong (§3.3 mục 5), không chuyển vào `specs/`.

1. **Claude Doc thiết kế hệ thống** (§3.4): đổi thành bản yêu cầu đã chụp, repo thắng khi lệch?
   Khuyến nghị: **có**. Hiện nó đã lệch ở D13 và D14, mà không ai sửa nó.
2. **Ngôn ngữ file vận hành**: `RUNBOOK.md`, `SECURITY.md`, `AGENT-HOOKS.md` và `CLAUDE.md` đang viết tiếng Anh.
   Khuyến nghị: **giữ tiếng Anh**. Dịch hơn 1 000 dòng chỉ thêm rủi ro mà không thêm nội dung. Các file thiết kế
   viết tiếng Việt.
3. **Cách duyệt**: chỉ duyệt spec này rồi để agent giám sát kiểm phần còn lại, hay bạn đọc từng file?
   Khuyến nghị: **bạn đọc 4 file** cần phán đoán sản phẩm (PRODUCT, ARCHITECTURE, DECISIONS, design/agent); các
   file khác do agent giám sát kiểm, bạn xem diff khi muốn.
4. **Backlog bỏ việc đã xong** (§3.3 mục 6, thay quy ước `done <commit>` ở `CLAUDE.md` §9)? Khuyến nghị: **có**.
5. **Các việc treo** ở §5 (SEC, đọc mù hai người, Analyst Workspace, ba vai / lịch sử hội thoại): giữ trong
   BACKLOG hay đóng?
6. **`docs/research/`**: chỉ lập chỉ mục (như spec này) hay rà và xoá luôn các nghiên cứu về thứ đã bỏ
   (ví dụ `openmetadata-skipped.md`, 962 dòng)? Khuyến nghị: **chỉ lập chỉ mục** ở lượt này.

## Phụ lục A. Chỗ ngoài `docs/` phải sửa đường dẫn

Đếm bằng `rg` ngày 19/12: 123 chỗ trích, trong khoảng 70 file.

| Đích cũ | Chỗ trích |
| --- | --- |
| v3/README, 00, 01, 03, 04, 06, 07, 08, 09 | `CLAUDE.md`, `AGENTS.md`, `README.md`, `tests/design_checklist.py`, `.importlinter:48`, `api/catalogue/build_a3.py:23`, `context/{common,routes_products,schemas}.py`, `inbox/public.py:6`, `worker_agent/{hitl,crawl_schemas}.py`, `documents/retrieval_eval.py:1`, `deploy/k8s/{dev,production}/service/worker-agent.yaml:2`, `deploy/k8s/create-secrets.sh:41`, `frontend/src/features/ask/{trust.ts,components/ConfidenceMeter.tsx,components/EvidenceStrip.tsx}`, `frontend/src/features/forecast/fuelParts.tsx`, `backend/schema/csdl/parse_d4.py` |
| v3/05-ui-v3 | `.env.example:100`, `DESIGN.md`, `frontend/src/{components/shell/PageHeader.tsx,design-system/ManagePage.tsx,design-system/tokens.css,features/data-products/QualityRulesPage.tsx,lib/v1/*.ts,mocks/integrated.ts}` |
| v3/11 | `frontend/src/AppStateContext.tsx`, `features/ask/chat/AssistantTurn.tsx` |
| v3/eval, v3/checklist | `sqlgen/{vote,audit_rules}.py`, `deploy/docker/eval/ds-aw-cases.yaml:9`, `tests/conftest.py`, `tests/README.md` |
| blueprint/DATASET_AND_EVALUATION | `CLAUDE.md:25`, `Makefile:308,330`, `model/eval/{scorers/golden.py,run.py}`, `api/modules/eval/{cases_yaml,schemas}.py`, `tests/e2e/{tlc,nyc311,edgar}/*.py`, `deploy/docker/sql/v3-tlc-seed.sql` |
| blueprint/CONFIDENCE_SPEC | `CLAUDE.md:26`, `Makefile:532`, `libs/calibration/__init__.py`, `tests/unit/repo/test_calibration.py` |
| blueprint/DOCUMENT_INTELLIGENCE_SPEC | `worker_document/*` (khoảng 8 file), `libs/document_intake`, `api/modules/document/*`, `frontend/src/features/documents/CorpusHealthPage.tsx`, `model/eval/docs/*`, `tests/data/docs-bakeoff/README.md`, `tests/unit/repo/test_bakeoff_labels.py`, `deploy/k8s/*/worker-document.yaml` |
| blueprint/ANALYTICS, DATA_PIPELINE, ASK_ENGINE, ARCHITECTURE, STRATEGY, API_AND_SCHEMA, OPEN_SOURCE_RESEARCH, evidence/baseline | `libs/{snapshot,quality_vocab,code_sandbox,contracts}`, `worker_agent/{router,quality_gate,rule_proposals,monitor_runs,snapshots,receipts,agentic/*,answer/chart_check,documents/reconcile,sqlgen/audit_rules}.py`, `api/modules/{catalog,monitor,qa}/*`, `model/eval/{scorers/chart.py,snapshot-poc2.md}`, `tests/integration/*` (khoảng 6 file) |
| superpowers/specs | `worker_agent/agentic/__init__.py:1`, `worker_agent/turn_trace.py:56`, `frontend/src/features/ask/{steps.ts,AskDataPage.tsx,chat/StepTimeline.tsx}` |
| research/agent-ops-from-system-prompts | `worker_agent/{blast_radius,clarify_policy}.py`: giữ nguyên, file này không chuyển |

Không sửa (tra bảng đường dẫn cũ ở `docs/README.md`): `backend/alembic/versions/*`, `backend/alembic/sql/*`,
`backend/schema/csdl/definitions.json`, `backend/libs/dataagent_db/models/*`. Ba anchor đang trỏ sai
(`model/eval/docs/cer.py:5`, `agentic/tools/output_check.py:1`, `libs/code_sandbox/duck.py:1`) được sửa theo
số mục mới.

## Phụ lục B. Thay đổi trong `CLAUDE.md`

- §1: các dòng `make calibrate`, `make golden-eval` và Design coverage trỏ tới `docs/design/evaluation.md §n` và
  `docs/design/checklist/`.
- §3, dòng Docs: thêm "thư mục con kebab ASCII, xem `docs/README.md`".
- §5: phụ lục A "Kế hoạch bỏ script" → `docs/ARCHITECTURE.md §n`.
- §7: dòng `docs` mô tả cây mới.
- §8b.6: "`docs/` là thiết kế duy nhất; theo quy ước ở `docs/README.md`: một chủ đề một file, spec ở
  `docs/specs/` chờ duyệt rồi mới sửa, xong thì gộp và xoá".
- §9: viết lại: bắt đầu từ `docs/README.md`; phạm vi ở `PRODUCT.md`; việc ở `BACKLOG.md`; bất biến ở
  `PRODUCT.md §n`; bỏ quy ước `done <commit>`.

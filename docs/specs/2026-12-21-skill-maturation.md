# Skill chín-hoá: "when to use", chế độ gọi (Auto/Manual/Both), danh mục sửa được, đóng hợp đồng soạn

Trạng thái: chờ duyệt

Ngày: 21/12/2026. Nền: main 163927506. Cha: [audit §3.2](2026-12-20-agent-platform-gaps.md), mục #3 của
§6. Quyết định nền: audit §8 **D1 = (a)** — *không* bê "gói chỉ dẫn SKILL.md"; chín-hoá skill-quy-trình đang
có để planner chọn được skill như chọn chuyên gia (§8.5 [agent.md](../design/agent.md)).

## 1. Ý định

Skill của ta là **quy trình phân tích có quản trị** (steps chạy qua Query engine, có version/duyệt/eval),
không phải gói chỉ dẫn tự do. Spec này bổ ba thứ còn thiếu để skill là năng lực hạng nhất của agent:
(1) **"when to use"** để planner biết khi nào dùng; (2) **chế độ gọi** Auto/Manual/Both; (3) **danh mục sửa
được**; và đóng (4) **hợp đồng soạn** còn stub. Việc planner *tự chạy* skill trong lượt là lớp rủi ro riêng
(§5), tách ra.

## 2. Hiện trạng (main 163927506)

- `skill.Skill` ([models/skill.py:41](../../backend/libs/dataagent_db/models/skill.py)): `description` tự do, `category` **đã là cột Text** (enum chỉ ở comment), `scope` personal/data_space/org, `origin`, `current_version`. Không có `invocation`.
- `skill.SkillVersion` ([skill.py:84](../../backend/libs/dataagent_db/models/skill.py)): `params_schema`, `steps`, `template_md`, `sandbox_limits`, `status` (draft→…→published→retired), duyệt/eval. **Không có `when_to_use`.**
- Runtime ([worker_agent/skill_runs.py:128,182-224](../../backend/services/worker_agent/skill_runs.py)): chạy **bất đồng bộ** qua event `skill_run.requested`. `RUNNABLE` = `decompose`, `anomaly`, `external_factors`, mỗi loại kèm **bước `python` nối sau** trong sandbox của `analyze` (gated `AGENT_PYTHON_SANDBOX`). Chỉ fail khi bước *đầu* là `python` thô hay loại lạ (skill_runs.py:222). *→ runtime hẹp hơn audit tưởng: phần lớn đã chạy.*
- "when to use" hôm nay là chuỗi **hard-code** trong `deep_skill.py` (dòng `whenToUse:`), nhét vào system prompt của planner khi hỏi Kỹ ([deep_skill.py:12](../../backend/services/worker_agent/agentic/deep_skill.py)). Skill của người dùng **không** vào ngữ cảnh planner.
- Hợp đồng soạn `SkillDefinition` + `GET /v1/skills/{id}/definition` còn **PROPOSAL** ([lib/v1/skillAuthoring.ts:38-80](../../frontend/src/lib/v1/skillAuthoring.ts)); frontend rơi về version thô. `change_text`/`status_text`/`pending_version_id` cũng PROPOSAL.
- Skill gọi tường minh theo `caller_kind` (`user, tile, agent_run, alert, eval`; [skill.py:144](../../backend/libs/dataagent_db/models/skill.py)). Không có đường planner tự chọn skill.

## 3. Phạm vi

**Làm (R1)**

1. `when_to_use` trên **SkillVersion** (có version, qua cổng duyệt): Text ≤ 400 ký tự. Trường soạn ở trang soạn skill.
2. `invocation` trên **Skill** (owner bật, không version): `manual` (mặc định) / `auto` / `both`. Toggle ở trang skill.
3. **Danh mục sửa được**: nới UI cho nhập nhãn tự do + gợi ý bộ sẵn có; cột đã là Text nên **không đổi schema**.
4. **Đóng hợp đồng soạn**: dựng thật `GET /v1/skills/{id}/definition` trả `SkillDefinition`; gỡ các nhánh
   fallback PROPOSAL ở frontend; đóng `change_text`/`status_text`/`pending_version_id`.
5. **Planner thấy skill**: skill `auto`/`both` trong phạm vi hiện thành **thẻ ngữ cảnh** `<skills>` (tên +
   `when_to_use` + `params_schema`), đúng kiểu `deep_skill`/thẻ chuyên gia (§8.5). Chỉ là ngữ cảnh ở R1.

**Không làm**

- Không loại "skill chỉ dẫn" (gói văn bản tự do) — D1=(a).
- Không để planner **tự chạy** skill trong lượt ở R1 (§5 là lớp riêng, cần wire-into-agent Part A xong).
- Không mở loại bước mới (SQL thô, python-đầu): runtime hiện đủ cho ba category + python nối sau.
- Không đụng vòng đời version/duyệt/chia sẻ/retire (đã mạnh).

**Không được xảy ra**

- Skill `auto` kéo planner ra ngoài phạm vi/quyền người hỏi (bất biến 13): thẻ chỉ liệt kê skill trong phạm vi.
- `when_to_use` đổi mà không qua version mới (nó thuộc nội dung được duyệt).
- Bật `invocation=auto` cho skill chưa `published` (chỉ skill đã duyệt mới vào thẻ planner).

## 4. Thiết kế

### 4.1 Dữ liệu (generator → DDL/ORM, migration v3_00xx)

- `skill.skill_version.when_to_use` Text null được, CHECK ≤ 400 ký tự.
- `skill.skill.invocation` Text, server_default `'manual'`, CHECK ∈ {manual, auto, both}.
- Không cột cho danh mục (đã có). Không bảng mới.

### 4.2 API (module `skill`)

- `create_skill`/sửa version ([routes.py:356](../../backend/services/api/modules/skill/routes.py)) nhận `when_to_use`; đổi nó tạo version mới như đổi `steps`.
- `invocation` qua một PATCH nhỏ trên `skill` (owner), không tạo version.
- Dựng `GET /v1/skills/{id}/definition` trả `SkillDefinition` (gộp skill + version đang làm + `used_by_text`
  từ `run_count_30d`/agent dùng + `quality_text` từ eval + `test_count` + `quick_test`). Đây là **mảng
  backend lớn nhất** của spec; interface đã mô tả đủ ở `skillAuthoring.ts`.
- Validate: `invocation` auto/both chỉ đặt được khi skill có version `published`.

### 4.3 Worker — thẻ skill cho planner

- `prepare.py`/ngữ cảnh planner thêm khối `<skills>`: với mỗi skill `auto`/`both` trong `data_scope` của lượt,
  một thẻ `{name, when_to_use, params_schema}` — không có `steps`, không secret. Tái dùng khuôn `deep_skill.inject`.
- Không thêm tool gọi skill ở R1 (xem §5). Thẻ giúp planner *biết có* skill và mô tả trong câu trả lời rằng
  một quy trình chuẩn áp dụng được; chạy skill vẫn qua đường tường minh hiện có.

### 4.4 Màn hình (câu chữ theo [ui.md](../design/ui.md))

- Trang soạn skill: ô "Khi nào dùng" (when_to_use, đếm ký tự); trang skill: toggle "Cách gọi" (Thủ công / Tự
  động / Cả hai) kèm chú thích "Tự động: agent có thể tự chọn skill này khi câu hỏi khớp 'Khi nào dùng'".
- Danh mục: `Combobox` nhập được nhãn tự do + gợi ý bộ sẵn có.
- Trang soạn hết chạy giả khi `/definition` có thật.

## 5. Lớp sau (R2, spec riêng): planner tự chạy skill

Để planner *gọi* skill trong lượt cần một **tool cổng** `run_skill(skill_id, arguments)` chạy các bước skill
**đồng bộ trong lượt** (tái dùng executor `decompose`/`anomaly`/`external_factors` + python của `skill_runs`,
không enqueue event bất đồng bộ), ghi dataset + trích dẫn lên workspace và trả observation — đúng khuôn tool
cổng của [wire-into-agent](2026-12-19-wire-into-agent.md) Part A và chuyên gia §8.5. Vì nó là **đường thực
thi mới** (hôm nay skill chỉ chạy bất đồng bộ qua event) và nhãn tin cậy/biên nhận phải nối, để **sau khi
Part A lên** rồi dùng chung khuôn cổng. R1 dừng ở "planner thấy skill".

## 6. Tệp và số dòng (ước lượng)

| Tệp | Việc | Dòng |
| --- | --- | --- |
| `backend/schema` + migration | `when_to_use`, `invocation` | ~40 |
| `backend/services/api/modules/skill/routes.py` + `schemas.py` | nhận `when_to_use`, PATCH `invocation`, dựng `/definition` | +180 |
| `backend/services/worker_agent/agentic/` (prepare + ngữ cảnh) | khối `<skills>` thẻ | +50 |
| `frontend/src/lib/v1/skillAuthoring.ts` | gỡ PROPOSAL, nối `/definition` thật | +20/−60 |
| `frontend/src/features/skill-authoring/` + `features/skills/` | ô when_to_use, toggle invocation, combobox category | +90 |
| test (api + worker + frontend) | version mới khi đổi when_to_use; thẻ chỉ skill published/trong phạm vi; `/definition` | +160 |

Ước lượng gộp: thêm ~540, bớt ~60. Mảng nặng nhất là `/definition`.

## 7. Cần chủ sản phẩm quyết

1. **`run_skill` trong lượt (R2)**: làm ngay sau Part A (đề xuất) hay hoãn tới khi có nhu cầu thật? R1 không
   phụ thuộc câu trả lời.
2. **Đóng `/definition` ngay trong spec này** (đề xuất, vì trang soạn đang chạy giả) hay tách spec riêng vì nó
   là mảng backend lớn nhất?
3. **`invocation` ở Skill (không version, owner bật) hay ở SkillVersion (qua duyệt)?** Đề xuất ở Skill cho đơn
   giản; nếu quản trị muốn "bật auto" cũng phải duyệt thì đưa xuống SkillVersion.

## 8. Kiểm thử

- Đổi `when_to_use` → version mới; auto/both chỉ đặt khi có version published.
- Khối `<skills>` chỉ chứa skill auto/both, đã published, trong `data_scope`; không lộ `steps`/secret.
- `GET /definition` khớp interface; frontend không còn nhánh fallback.
- `make type`, `make frontend-lint`, `make test-unit` (api + worker_agent), `make frontend-test`.

## 9. Xoá

- Các nhánh fallback PROPOSAL trong `skillAuthoring.ts` khi `/definition` có thật (không xoá `deep_skill`:
  nó là phương pháp built-in khác, giữ).

Xong và được nhận xét, phần còn đúng gộp vào [agent.md](../design/agent.md) §8 và [ui.md](../design/ui.md);
tiếp theo là audit §6 mục #4 (Tool Library gom nhóm).

# Plan triển khai: Tool Library dùng chung + Agent Builder gắn công cụ/kỹ năng/loại (#2 + #4 gộp)

Trạng thái: chờ duyệt

Ngày: 21/12/2026. Nền: main 3e1377def. Gộp hai spec đã duyệt hướng:
[#2 agent-builder-tools-skills](2026-12-21-agent-builder-tools-skills.md) và
[#4 tool-library-grouping](2026-12-21-tool-library-grouping.md). #4 §5/§7-1 đề xuất **gộp làm một nhánh**:
component `ToolLibrary` chính *là* dialog chọn công cụ của builder, nên không dựng hai lần.

Chưa viết code tới khi plan này được nhận xét (quy ước "spec/plan rồi chờ duyệt"). Plan này cũng là bản
owner xác nhận các quyết định còn treo (§7).

## 1. Kết quả mong muốn

- Một component `ToolLibrary` (chế độ `browse` + `pick`), nhóm theo **nguồn** (Native / MCP / Actions), facet mức
  quyền, tìm, panel chi tiết. Thay `ToolTable` + `ToolsByLevel` + dialog riêng.
- Trang "Kỹ năng & công cụ" dùng `ToolLibrary mode="browse"` (giữ panel "Agent đang dùng").
- Trang cấu hình agent: aside "Quyền và công cụ" từ read-only thành sửa được — gắn/bỏ công cụ (mở `ToolLibrary
  mode="pick"`), chọn kỹ năng Off/All/Selected; lưu = `saveConfig` tạo phiên bản mới.
- Trang tạo agent: ô chọn **loại** (`kind`) lúc tạo.
- `ToolView`/`Tool` thêm field `provider` (R1 mọi công cụ = `native`; nhóm MCP rỗng tới khi wire-into-agent Part A).

## 2. Ràng buộc mang theo từ spec (không được phạm)

- Sửa công cụ/kỹ năng **luôn** đi qua `saveConfig` → phiên bản cấu hình mới (OCC + BR-69). Không PATCH tại chỗ,
  không endpoint mới cho tools/skills.
- Chốt BR-70 ở client, server vẫn là chốt thật: `send_external`/`external_send` ⇒ checkpoint bật và khoá;
  `write_derived` ⇒ checkpoint bật trừ khi autonomy = `act_then_report`.
- Chế độ `pick` lọc bỏ công cụ `restricted_agent_kinds` không chứa `agent.kind`; không nâng `permission_level`
  quá `tool_def.permission_level`.
- "All" kỹ năng chỉ chụp skill **trong phạm vi Data Space + trong quyền** (loại `scope personal` của người khác).
- Không sửa `tool_def` qua API; không dựng hệ HTTP-action (OpenAPI) mới; không làm Part A.
- Không đổi `kind` sau khi tạo; không lộ `model_by_task` (hoãn, audit §8 D2); không File context/Support contact.

## 3. Thứ tự và nhánh

Một nhánh `feat/tool-library-builder`. Backend trước (một field), rồi component, rồi hai nơi tiêu thụ. Mỗi pha
tự xanh gates của nó; đẩy từng commit lên nhánh, gộp vào `main` khi cả loạt xanh (quy ước "commit to main",
"batch deploys" — deploy một lần ở cuối).

## 4. Các pha

### Pha 0 — `provider` trên ToolView (backend, nhỏ)

Mục tiêu: lộ chiều *nguồn* để nhóm, R1 cố định `"native"`.

1. `backend/services/api/modules/skill/schemas.py` (~:179 `ToolView`): thêm `provider: str = "native"`.
2. `backend/services/api/modules/skill/routes.py` (`GET /v1/tools`, ~:1446): đặt `provider="native"` khi dựng
   `ToolView` từ `tool_def`. (Chỗ cho Part A đổ `"mcp:<server>"` sau — chỉ comment ngắn "why", không code.)
3. `frontend/src/lib/v1/skills.ts`: thêm `provider: string` vào type `Tool`; `make api-types` nếu `Tool` sinh
   từ `schema.ts` (kiểm: nếu `Tool` map tay thì sửa tay, nếu từ openapi thì chạy `make api-types`).
4. Test: `tests/unit/api/.../test_tools*.py` (nếu có) khẳng định `provider == "native"` cho mọi dòng.

Gates: `make type` (ToolView), suite api liên quan (`make test-related`), `make lint`.

Lưu ý tên: backend `ToolView.code` ↔ frontend `Tool.name` (client map sẵn). Plan dùng `code` khi nói backend,
`name` khi nói frontend — không nhầm thành field mới.

### Pha 1 — Component `ToolLibrary` (trích + gộp, chưa đổi hành vi trang)

Mục tiêu: một component thay `ToolTable` + `ToolsByLevel`, thêm nhóm nguồn + chế độ `pick`. Trích thuần, hành vi
`browse` giữ nguyên trang hiện tại.

1. Tạo `frontend/src/features/skills/ToolLibrary.tsx`. Props:
   ```
   mode: 'browse' | 'pick'
   tools: Tool[]
   value?: AgentTool[]            // pick: đã chọn
   onChange?: (next: AgentTool[]) => void
   agentKind?: AgentKind          // pick: lọc restricted_agent_kinds
   autonomy?: Autonomy            // pick: luật BR-70 write_derived
   ```
2. Bố cục: cột trái nhóm **Nguồn** (Native / MCP / Actions=`system_action`) + facet mức quyền; phải lưới/bảng
   công cụ + ô tìm; panel chi tiết (`DetailPanel`, như `ToolDetail` hôm nay). Nhóm MCP ẩn khi rỗng.
3. `browse`: giữ `useTableView` + `ManagePage` như `ToolTable`; panel chi tiết giữ "Agent đang dùng"
   (`listToolUsage`). Nhóm nguồn hiện như section; trong mỗi nguồn vẫn thấy chip mức quyền.
4. `pick`: mỗi dòng có nút gắn/bỏ, cập nhật `value` qua `onChange`. Khi gắn: khởi tạo `AgentTool` với
   `permission_level = tool.level`, `requires_checkpoint` theo BR-70 (khoá nếu `external_send`; theo `autonomy`
   nếu `write_derived`). Lọc bỏ `restricted_agent_kinds` không chứa `agentKind`.
5. `SkillsToolsPage.tsx`: thay `<ToolTable>` → `<ToolLibrary mode="browse" tools={page.items} />`, và aside tab
   Kỹ năng `<ToolsByLevel>` → cân nhắc giữ hay thay bằng `ToolLibrary` thu gọn. **Đề xuất**: giữ aside như cũ
   (nó là tóm tắt mức quyền ở tab Kỹ năng, không phải danh mục) — chỉ thay `ToolTable` ở tab Công cụ để giảm rủi
   ro. Xoá `ToolTable`; `ToolsByLevel` giữ hoặc gộp tuỳ quyết §7-2.
6. Test `ToolLibrary.test.tsx`: browse nhóm theo nguồn, facet mức quyền lọc, tìm chạy, panel "Agent đang dùng"
   còn; pick trả `AgentTool[]` đúng, ẩn công cụ sai `agentKind`, `external_send` khoá checkpoint.

Gates: `make frontend-lint`, `make frontend-test`, `make deadcode` (knip — `ToolTable` đã xoá không còn tham chiếu).

### Pha 2 — Agent Builder: aside sửa được (công cụ + kỹ năng)

Mục tiêu: aside "Quyền và công cụ" từ `Fact` read-only thành khối sửa được khi `canManage`; lưu = version mới.

0. **(dời từ Pha 1)** `ToolView` thêm `restricted_agent_kinds: list[str]` (mặc định `[]`, từ `tool_def`);
   `api-types`; `Tool` nhận trường. Thêm chế độ `pick` cho `ToolLibrary`: props `mode`, `value: AgentTool[]`,
   `onChange`, `agentKind`, `autonomy`; lọc công cụ `restricted_agent_kinds` không chứa `agentKind` và công cụ
   `level=system` (không gán được); mỗi dòng nút gắn/bỏ; khởi `AgentTool` với `permission_level` map từ
   `Tool.level`, `requires_checkpoint` theo BR-70.
1. `AgentConfigPage.tsx` aside (~:432-461):
   - Khi `canManage`: "Công cụ" thành danh sách `AgentTool` + nút "Thêm công cụ" mở `Dialog` chứa
     `<ToolLibrary mode="pick" value={tools} onChange={setTools} agentKind={agent.kind} autonomy={autonomy} />`.
   - "Kỹ năng" thành `<Segmented>` ba mục **Off / All / Selected**. Selected mở `SkillPickerDialog`.
   - Người không quản: giữ nhánh `Fact` read-only hiện tại.
2. State cục bộ `tools`, `skillMode`, `skillIds` khởi từ `agent.config` (như state Mục tiêu/Checkpoint đang làm).
   Nút "Lưu" gọi `saveConfig({ ...configInput, tools, skill_ids })` → version mới; dùng chung nút Lưu/"bản nháp
   chưa lưu" sẵn có của trang (không thêm nút Lưu riêng cho aside).
3. Kỹ năng:
   - Off → `skill_ids = []`.
   - Selected → `SkillPickerDialog` (mới, `frontend/src/features/agent-builder-v3/SkillPickerDialog.tsx`, ~90
     dòng): `listSkills` lọc theo Data Space của agent + phạm vi hiển thị (loại `personal` người khác); ghi list.
   - All → **R1 chụp-lúc-lưu** (quyết §7-1 = a): khi lưu, `skill_ids` = mọi skill trong phạm vi tại thời điểm
     đó; UI ghi rõ dòng "Chụp danh sách tại thời điểm lưu". Không thêm cờ schema.
4. Test `agentBuilder.test.tsx`: gắn/bỏ công cụ ra `ConfigInput.tools` đúng; `external_send` khoá checkpoint;
   `write_derived` theo autonomy; công cụ sai `kind` không hiện; ba chế độ skill ghi `skill_ids` đúng (Off=[],
   Selected=list, All=chụp phạm vi); mọi sửa gọi `saveConfig` (không PATCH).

Gates: `make frontend-lint`, `make frontend-test`.

### Pha 3 — Create Agent: ô chọn loại

1. `CreateAgentPage.tsx`: thêm ô chọn `kind` (enum hiện có analysis/monitor/report/…), mặc định theo
   template/draft; gửi `AgentCreate.kind` (đã có schema). Sau tạo, `kind` read-only ở trang cấu hình (không
   `PATCH kind`, quyết §7-3 = chỉ-lúc-tạo).
2. Test: tạo agent gửi `kind` đã chọn; thiếu chọn → mặc định template.

Gates: `make frontend-lint`, `make frontend-test`.

### Pha 4 — Dọn + tài liệu + gates toàn phần

1. Cleanup agent (quy ước rule 4): rà `ToolTable`/`ToolsByLevel`/dialog trùng đã gộp vào `ToolLibrary`; không còn
   import chết (`make deadcode`).
2. Gộp phần còn đúng của #2 §4.5 và #4 §4.3 vào [ui.md](../design/ui.md) §4.5/§3.4; xoá hai spec `#2`,`#4` khỏi
   `docs/specs/` (git giữ lịch sử) — quy ước "no stale design".
3. Supervisor agent (rule 5): soát diff với plan + ràng buộc §2 + gates; trả nhận xét ngắn.
4. Gates toàn phần trước merge: `make frontend-lint`, `make frontend-test`, `make type`, `make lint`,
   `make deadcode`, `make test-related`. Gộp nhánh vào `main`, deploy một lần, rồi review-sau-deploy (quy ước).

## 5. Tệp (gộp hai spec)

| Tệp | Việc | Dòng (ước) |
| --- | --- | --- |
| `backend/.../skill/schemas.py` + `routes.py` | `provider` trên `ToolView` (native) | +10 |
| `frontend/src/lib/v1/skills.ts` | `provider` trên `Tool` | +6 |
| `frontend/src/features/skills/ToolLibrary.tsx` | mới (trích `ToolTable`/`ToolsByLevel` + nhóm nguồn + pick) | ~210 |
| `frontend/src/features/skills/SkillsToolsPage.tsx` | dùng `ToolLibrary` browse | +20/−100 |
| `frontend/src/features/agent-builder-v3/SkillPickerDialog.tsx` | mới | ~90 |
| `frontend/src/features/agent-builder-v3/AgentConfigPage.tsx` | aside sửa được, state + saveConfig | +80/−12 |
| `frontend/src/features/agent-builder-v3/CreateAgentPage.tsx` | ô chọn `kind` | +25 |
| test (`ToolLibrary.test.tsx`, `agentBuilder.test.tsx`) | các ca §4 | ~210 |

Gộp: thêm ~650, bớt ~110. Không bảng mới, không migration. Backend chỉ một field tính được.
(So spec rời: #2 ~455/−12 + #4 ~250/−100, trừ ~140 dòng dialog trùng đã tránh được nhờ gộp.)

## 6. Rủi ro

- **Trích `ToolLibrary` làm trang danh mục đổi hành vi**: giảm bằng cách browse giữ nguyên `useTableView`/
  `ManagePage`/`ToolDetail`; test giữ panel "Agent đang dùng".
- **`provider` sinh từ openapi**: nếu `Tool` map tay ở `skills.ts` thì không cần `make api-types`; kiểm trước.
- **BR-70 ở client lệch server**: test khẳng định client khoá đúng; server `create_config` vẫn là chốt — nếu
  lệch, server từ chối và FE hiện lỗi (không âm thầm lưu sai).

## 7. Quyết định owner (đã chốt 21/12/2026)

1. **Kỹ năng "All"** = **chụp-lúc-lưu** (R1, không đổi schema). "All động" (cờ `all_skills` + nối planner) để sau. ✅
2. **"Actions"** = nhóm con `level=system_action` trong `ToolLibrary` (giữ nhãn), **không** dựng HTTP-action. ✅
3. **Loại agent** = chỉ chọn **lúc tạo**, read-only sau (không `PATCH kind`). ✅
4. **aside tab Kỹ năng** (`ToolsByLevel`): **giữ nguyên** tóm tắt mức quyền, không thay bằng `ToolLibrary`. ✅

## 9. Tiến độ

- **Pha 0 — xong** (gates xanh): `provider: "native"` trên `ToolView` + `GET /v1/tools`, type `Tool` + mock
  frontend, test khẳng định mọi công cụ `native`. mypy V3 sạch, frontend-lint sạch, 9/9 test `/v1/tools`.
- **Pha 1 — xong** (gates xanh): component `ToolLibrary` (trích `ToolTable`/`ToolDetail`) + facet **Nguồn**
  (`providerText`); `SkillsToolsPage` dùng `ToolLibrary`, giữ `ToolsByLevel` (quyết §7-4). Panel chi tiết thêm
  dòng "Nguồn". Test facet nguồn + panel. frontend-lint sạch, 20/20 suite skills.
  - **Điều chỉnh phạm vi**: chế độ `pick` **dời sang Pha 2** (dựng cạnh chỗ nối builder, vì cần `agentKind`,
    `autonomy` và trường `restricted_agent_kinds` chưa lộ ở `ToolView`) — tránh mã suy đoán (rule kỹ thuật).
    Pha 2 vì thế gồm: thêm `restricted_agent_kinds` vào `ToolView`, thêm chế độ `pick` cho `ToolLibrary`, nối
    aside builder. Pha 1 thuần frontend, mọi dòng được dùng (knip sạch).
- **Pha 2 — xong** (gates xanh):
  - Backend: `restricted_agent_kinds` trên `ToolView` (native, từ `tool_def`); `Tool` + mock nhận trường; test
    field-set. mypy V3 sạch, 9/9 test `/v1/tools`.
  - `ToolLibrary` thêm chế độ `pick` (nút Gắn/Bỏ mỗi dòng, `toAgentTool` map mức quyền + BR-70 checkpoint, lọc
    bỏ `system` và `restricted_agent_kinds` sai `agentKind`).
  - `SkillPickerDialog` mới (chọn kỹ năng, tìm; server là chốt phạm vi).
  - `AgentConfigPage` aside sửa được khi `canManage`: `ToolsField` (danh sách + "Thêm công cụ" → Dialog chứa
    `ToolLibrary pick`), `SkillsField` Segmented Off/All/Selected; lưu = `saveConfig` (version mới), `discard`
    khôi phục; All = chụp `allSkillIds` lúc lưu. Không quản → giữ `Fact` read-only.
  - Test: gắn công cụ (ẩn công cụ sai kind) + skills Off → body gửi đúng; Selected qua picker → 2 kỹ năng;
    read-only khi thiếu quyền. frontend-lint sạch, agentBuilder 33/33.
- **Pha 3 — xong** (gates xanh): ô chọn **loại** (`kind`) ở `CreateAgentPage` — `Select` mặc định theo
  draft/template, `kindOverride` thắng, reset khi đổi mô tả/chọn mẫu, gửi `AgentCreate.kind`. Map nhãn loại
  gom vào module dùng chung `features/agents/agentKind.ts` (`KIND_LABEL`/`AGENT_KINDS`), `AgentHubPage` dùng
  chung (bỏ bản map trùng). Test: đổi loại → body `kind` đúng. frontend-lint sạch, agentBuilder+agentHub+skills 54+.
  - **Sửa kèm**: commit Pha 2 lỡ lọt 2 lỗi lint (prettier `AgentConfigPage`, knip export thừa `toAgentTool`) do
    kiểm bằng lệnh ghép che mất mã thoát của `make`; Pha 3 sửa cả hai, main xanh lại.

## 8. Xoá

`ToolTable`/`ToolDetail` → gộp vào `ToolLibrary` (đã làm, Pha 1). `ToolsByLevel` **giữ** (quyết §7-4). Dialog
chọn công cụ riêng của #2 không dựng — builder dùng `ToolLibrary mode="pick"` (Pha 2). Hai spec #2/#4 → gộp vào
`ui.md`, xoá khỏi `docs/specs/` ở Pha 4.

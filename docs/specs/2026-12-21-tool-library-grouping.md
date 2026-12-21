# Tool Library gom nhóm: một component dùng chung cho trang danh mục và dialog của builder

Trạng thái: chờ duyệt

Ngày: 21/12/2026. Nền: main 163927506. Cha: [audit §3.3](2026-12-20-agent-platform-gaps.md), mục #4 của §6.
Gắn với: [agent-builder §3.1](2026-12-21-agent-builder-tools-skills.md) (dialog chọn công cụ) và
[wire-into-agent](2026-12-19-wire-into-agent.md) Part A (công cụ MCP chiều ra).

## 1. Ý định

Gom danh mục công cụ thành **thư viện có nhóm** (theo *nguồn*: Native / MCP) thay vì danh sách phẳng theo mức
quyền, và tách thành **một component dùng chung** để cả trang "Kỹ năng & công cụ" (xem) lẫn dialog của builder
(chọn) dùng một giao diện. Đây là **nền** cho dialog chọn công cụ ở agent-builder §3.1 và là **chỗ công cụ MCP
chiều ra của wire-into-agent hiện ra**.

## 2. Hiện trạng (main 163927506)

- `SkillsToolsPage.tsx` tab "Công cụ": `ToolTable` (ManagePage — tìm, lọc theo mức quyền, sort, panel chi tiết
  có checkpoint + agent đang dùng) và `ToolsByLevel` (nhóm theo mức quyền, ở aside tab Kỹ năng) —
  [SkillsToolsPage.tsx:195-328](../../frontend/src/features/skills/SkillsToolsPage.tsx).
- Nguồn: `GET /v1/tools` → `ToolView` (`code`, `level` ∈ read/write_derived/**external_send/system_action**,
  `description`, `executed_by`, `default_checkpoint`) — [skill/schemas.py:179](../../backend/services/api/modules/skill/schemas.py). **Không có chiều nguồn** (native vs MCP).
- Công cụ **đã** nhóm theo *mức quyền* rồi; thiếu nhóm theo *nguồn*.
- Công cụ MCP chiều ra chưa tồn tại trên main; đến từ wire-into-agent Part A (`integration.mcp_tool`, tool cổng
  `use_external_tool`). Bản này **không** làm Part A; chỉ chừa chỗ cho nhóm MCP.
- Dialog chọn công cụ ở builder (agent-builder §3.1) chưa có — spec này cung cấp component cho nó.

## 3. Phạm vi

**Làm**

- Thêm chiều **nguồn** (`provider`) cho công cụ: `native` (mọi `tool_def` hôm nay) và `mcp:<server>` (khi Part
  A có). R1: mọi công cụ hiện tại là `native`; nhóm MCP rỗng tới khi Part A lên.
- Dựng component dùng chung `ToolLibrary` (nhóm theo `provider`, facet theo mức quyền, tìm, panel chi tiết), hai
  chế độ: **browse** (xem, như trang hiện tại) và **pick** (chọn/bỏ, trả danh sách — cho builder §3.1).
- `SkillsToolsPage` dùng `ToolLibrary` chế độ browse (thay `ToolTable`/`ToolsByLevel`).
- agent-builder §3.1 dùng `ToolLibrary` chế độ pick (thay cho `ToolLibraryDialog` riêng — **gộp làm một**).
- "Actions" của tham chiếu ↔ nhóm công cụ `level=system_action` (ví dụ `notify`, `create_proposal`); hiện như
  một nhóm con, **không** dựng hệ HTTP-action (OpenAPI) mới.

**Không làm**

- Không hệ "Actions" do người dùng khai bằng OpenAPI (net-new, ngoài audit).
- Không Web Search / Artifacts (audit §8 D4, quyết riêng).
- Không sửa `tool_def` qua API (sổ dùng chung, nạp bằng migration).
- Không làm Part A; chỉ định nghĩa nhóm MCP để Part A đổ vào.

**Không được xảy ra**

- Chế độ pick hiện/chọn được công cụ ngoài phạm vi/quyền agent (lọc `restricted_agent_kinds`, mức quyền — như §3.1).
- Công cụ MCP hiện ở Data Space chưa được cấp (khi Part A lên, lọc theo `mcp_server_space`).
- Gộp component làm trang danh mục mất panel "Agent đang dùng" hiện có (giữ ở chế độ browse).

## 4. Thiết kế

### 4.1 Dữ liệu / API

- Thêm `provider: str` vào `ToolView` (mặc định `"native"`). `GET /v1/tools` đặt `native` cho mọi `tool_def`.
  Khi Part A có, hoặc Part A thêm `mcp_tool` vào cùng route với `provider="mcp:<server>"`, hoặc một route
  `GET /v1/tools?provider=mcp` riêng — chốt ở Part A, bản này chỉ định hình trường.
- Không bảng mới, không migration ở R1 (chỉ thêm field tính được vào view).

### 4.2 Component `ToolLibrary`

- Vị trí: `frontend/src/features/skills/ToolLibrary.tsx` (hoặc `design-system/` nếu dùng rộng). Props:
  `mode: 'browse' | 'pick'`, `tools`, (pick) `value: AgentTool[]`, `onChange`, `agentKind` (lọc
  `restricted_agent_kinds`).
- Bố cục mẫu modal Tool Library ở ảnh: cột trái nhóm **Nguồn** (Native / MCP / Actions=system_action) + facet
  mức quyền; phải là lưới/bảng công cụ + tìm; panel chi tiết.
- browse: như `ToolTable` hiện tại (giữ panel "Agent đang dùng" qua `listToolUsage`).
- pick: mỗi công cụ có nút gắn/bỏ; đặt `permission_level` + `requires_checkpoint` theo luật BR-70 (như §3.1);
  trả `AgentTool[]`.

### 4.3 Màn hình

- `SkillsToolsPage`: tab "Công cụ" → `<ToolLibrary mode="browse" …/>`. Nhóm theo nguồn, trong mỗi nguồn vẫn
  thấy mức quyền (chip). Câu chữ theo [ui.md](../design/ui.md).
- Builder (§3.1): nút "Thêm công cụ" mở `<ToolLibrary mode="pick" …/>` trong `Dialog`.

## 5. Phụ thuộc và thứ tự

- **Gộp với agent-builder §3.1**: component này *là* dialog chọn công cụ của builder. Đề xuất làm #4 **cùng** #2
  trong một nhánh, để không dựng hai lần.
- **Nhóm MCP** chỉ có dữ liệu sau wire-into-agent Part A. Trước đó nhóm MCP ẩn (rỗng). Không chặn R1.

## 6. Tệp và số dòng (ước lượng)

| Tệp | Việc | Dòng |
| --- | --- | --- |
| `frontend/src/features/skills/ToolLibrary.tsx` | mới (trích từ `ToolTable`/`ToolsByLevel`, thêm nhóm nguồn + chế độ pick) | ~210 |
| `frontend/src/features/skills/SkillsToolsPage.tsx` | dùng `ToolLibrary` browse | +20/−100 |
| `frontend/src/lib/v1/skills.ts` | `provider` trên `Tool` | +6 |
| `backend/services/api/modules/skill/schemas.py` + `routes.py` | `provider` trên `ToolView` (native) | +10 |
| test | nhóm theo nguồn; pick lọc theo mức quyền/kind; browse giữ panel agent | ~90 |

Thuần trích-và-gộp + một field; **bớt** code trùng (ToolTable/ToolsByLevel/ToolLibraryDialog còn một component).
Ước lượng gộp: thêm ~250, bớt ~100 (và tránh ~140 dòng dialog trùng của §3.1).

## 7. Cần chủ sản phẩm quyết

1. **Gộp #4 vào #2?** Đề xuất có: một component `ToolLibrary` cho cả hai, làm trong cùng nhánh.
2. **"Actions" = nhóm `system_action`** (đề xuất) hay bỏ nhãn "Actions" khỏi UI vì ta không có HTTP-action?

## 8. Kiểm thử

- `ToolLibrary` browse nhóm theo nguồn; mỗi nhóm lọc được mức quyền; tìm chạy; panel "Agent đang dùng" còn.
- pick: trả `AgentTool[]` đúng; không hiện công cụ `restricted_agent_kinds` sai `agentKind`; BR-70 khoá checkpoint.
- `make frontend-lint`, `make frontend-test`, `make type` (ToolView).

## 9. Xoá

- `ToolTable`, `ToolsByLevel` và (nếu đã dựng) `ToolLibraryDialog` riêng của §3.1 → gộp vào `ToolLibrary`.

Xong và được nhận xét, gộp vào [ui.md](../design/ui.md) §4.5; tiếp theo là audit §6 mục #5 (kho tài liệu tạm,
cần D3) hoặc #6 (màn Schedules).

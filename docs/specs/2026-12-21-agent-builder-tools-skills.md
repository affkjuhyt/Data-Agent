# Agent Builder: gắn công cụ, chọn kỹ năng (Off/All/Selected), chọn loại

Trạng thái: chờ duyệt

Ngày: 21/12/2026. Nền: main 163927506. Cha: [audit §3.1](2026-12-20-agent-platform-gaps.md). Mục #2 của
thứ tự §6 trong audit. Tham chiếu: Create-Agent của ClickHouse Agent (Tools +Add, Skills Off/All/Selected,
Category).

## 1. Ý định

Trên trang cấu hình agent, người quản được **gắn/bỏ công cụ** từ sổ công cụ, **chọn kỹ năng** theo ba chế độ
Off/All/Selected, và **chọn loại agent** lúc tạo. Hôm nay ba thứ này đã **lưu được** nhưng builder chỉ *hiện
read-only*. Đây gần như chỉ là việc frontend: backend và client đã có đường ghi.

## 2. Hiện trạng (main 163927506)

Đã lưu và ghi được:

- `agent.agent_config` có `skill_ids` (uuid[]), `model_by_task` (jsonb), `tools` qua bảng `agent_tool`
  (`tool`, `permission_level`, `requires_checkpoint`, `allowed_targets`) — [models/agent.py:151,169,211](../../backend/libs/dataagent_db/models/agent.py).
- Sổ công cụ `agent.tool_def` (`code`, `permission_level`, `model_description`, `toolsets`,
  `execution_kinds`, `restricted_agent_kinds`) — nạp bằng migration, không sửa qua API — [models/agent.py:243](../../backend/libs/dataagent_db/models/agent.py).
- API đọc sổ: `GET /v1/tools` → `Page[ToolView]` ([skill/routes.py:1446](../../backend/services/api/modules/skill/routes.py)).
- API ghi cấu hình: `POST` tạo phiên bản mới nhận `ConfigCreate` (gồm `skill_ids`, `tools`, `model_by_task`) —
  `create_config` ([agent/routes.py:757](../../backend/services/api/modules/agent/routes.py), schema [schemas.py:47,60](../../backend/services/api/modules/agent/schemas.py)).
- Client ghi: `saveConfig(id, body)` ([lib/v1/agentBuilder.ts:658](../../frontend/src/lib/v1/agentBuilder.ts)); `ConfigInput` đã nhận `tools`, `skill_ids`, `model_by_task` ([agentBuilder.ts:602,609,611,652](../../frontend/src/lib/v1/agentBuilder.ts)).

Khoảng trống (UI):

- `AgentConfigPage.tsx` khối aside "Quyền và công cụ" ([AgentConfigPage.tsx:432-445](../../frontend/src/features/agent-builder-v3/AgentConfigPage.tsx)) hiện `tools` và số `skill_ids` bằng `Fact` **chỉ đọc**; không có nút gắn/bỏ/chọn.
- Draft lúc tạo chỉ cho sửa `name`/`goal`/`checkpoints` (`EDITABLE_FIELDS` [agentBuilder.ts:434](../../frontend/src/lib/v1/agentBuilder.ts)); công cụ và kỹ năng là "Sửa sau khi tạo".
- `agent_def.kind` (loại) do draft/template đặt ngầm; không có ô chọn, không có `PATCH kind`.

## 3. Phạm vi

**Làm**

- Màn cấu hình: Section "Công cụ" sửa được — gắn/bỏ công cụ từ `GET /v1/tools`, đặt `permission_level` và
  `requires_checkpoint`. Lưu = tạo phiên bản cấu hình mới qua `saveConfig` (như sửa Mục tiêu hôm nay).
- Màn cấu hình: Section "Kỹ năng" ba chế độ **Off / All / Selected**, ghi `skill_ids`.
- Màn tạo (`CreateAgentPage`): ô chọn **loại** (`kind`) lúc tạo; sau khi tạo loại chỉ đọc.

**Không làm**

- Không lộ chọn **model** theo agent (`model_by_task`): quyết định quản trị riêng (audit §8 D2), hoãn.
- Không **File context**/Support contact: phụ thuộc kho tài liệu tạm (audit §5) / đã bỏ.
- Không sửa `tool_def` qua API (sổ dùng chung, nạp bằng migration — G2.1).
- Không đổi `kind` sau khi tạo (đổi loại có thể phạm `restricted_agent_kinds` của công cụ đã gắn).
- Không đụng runtime planner: công cụ đã gắn vẫn vào `data_scope.GRANTED_TOOLS` như hôm nay.

**Không được xảy ra**

- Gắn được công cụ ngoài quyền người quản, hay công cụ `restricted_agent_kinds` không chứa loại của agent.
- Lưu được công cụ `send_external` mà `requires_checkpoint=false`, hoặc `write_derived` không checkpoint khi
  autonomy chưa phải `act_then_report` có chính sách (BR-70).
- Sửa công cụ/kỹ năng mà **không** tạo phiên bản cấu hình mới (bất biến OCC + BR-69: sửa luôn ra version mới).
- "All" kỹ năng kéo vào skill ngoài phạm vi Data Space / ngoài quyền chủ sở hữu (bất biến 13).

## 4. Thiết kế

### 4.1 Mẫu

Mỗi Section sửa được theo đúng mẫu "sửa = phiên bản mới" của trang: gom state cục bộ, nút "Lưu" gọi
`saveConfig` với toàn bộ cấu hình hiện hành + phần đổi (client đã dựng `ConfigInput` từ `agent.config`). Không
thêm endpoint mới cho tools/skills.

### 4.2 Công cụ — `ToolLibraryDialog`

- Modal (mẫu `Dialog` của design-system, như Tool Library ở ảnh), chia nhóm theo `toolsets`/`permission_level`,
  ô tìm, mỗi dòng: `code`, `model_description`, nhãn mức quyền. Nguồn: `GET /v1/tools`.
- Chọn/bỏ → danh sách `AgentTool` cục bộ. Mỗi công cụ đặt `permission_level` (từ `tool_def.permission_level`,
  không nâng) và `requires_checkpoint`.
- Chặn ở client đúng BR-70, server vẫn là chốt thật (`create_config` đã kiểm): `send_external` ⇒ checkpoint bật,
  khoá; `write_derived` ⇒ checkpoint bật trừ khi autonomy `act_then_report`.
- Lọc bỏ công cụ có `restricted_agent_kinds` không chứa `agent.kind`.
- Lưu: `saveConfig({...config, tools})` → version mới; aside đổi từ `Fact` sang danh sách có nút "Sửa".

### 4.3 Kỹ năng — Off / All / Selected

- `Segmented` ba mục. **Off** → `skill_ids = []`. **Selected** → `SkillPickerDialog` chọn trong các skill
  thuộc phạm vi (scope `personal` của người khác bị loại; như `skipped_skills` ở §18 agent.md), ghi danh sách.
- **All**: *đề xuất R1* = chụp mọi skill trong phạm vi vào `skill_ids` lúc lưu (giải thích rõ "chụp tại thời
  điểm lưu"). "All động" (theo thời gian) cần một cờ mới `all_skills` trên `agent_config` — để owner quyết (§6).
- Nguồn danh sách: `listSkills` lọc theo Data Space của agent + phạm vi hiển thị.

### 4.4 Loại — ô chọn lúc tạo

- `CreateAgentPage`: thêm ô chọn `kind` (giá trị từ enum hiện có: analysis/monitor/report/…), mặc định theo
  template/draft. Gửi kèm `AgentCreate.kind` (đã có ở schema).
- Sau khi tạo: `kind` hiện read-only ở trang cấu hình. Không thêm `PATCH kind`.

### 4.5 Màn hình (câu chữ theo [ui.md](../design/ui.md))

- Aside "Quyền và công cụ" → khi `canManage`: "Công cụ" thành danh sách + nút "Thêm công cụ" (mở dialog),
  "Kỹ năng" thành `Segmented` + (nếu Selected) danh sách + nút "Chọn kỹ năng". Người không quản vẫn thấy read-only.

## 5. Tệp và số dòng (ước lượng)

| Tệp | Việc | Dòng |
| --- | --- | --- |
| `frontend/src/features/agent-builder-v3/ToolLibraryDialog.tsx` | mới | ~140 |
| `frontend/src/features/agent-builder-v3/SkillPickerDialog.tsx` | mới | ~90 |
| `frontend/src/features/agent-builder-v3/AgentConfigPage.tsx` | aside → sửa được, state + saveConfig | +80/−12 |
| `frontend/src/features/agent-builder-v3/CreateAgentPage.tsx` | ô chọn `kind` | +25 |
| `frontend/src/lib/v1/agentBuilder.ts` | (nếu cần) type cờ `all_skills` — chỉ khi owner chọn All-động | +0/+8 |
| mock + test (`agentBuilder.test.tsx`) | ca gắn/bỏ công cụ, ba chế độ skill, chốt BR-70 | ~120 |

Thuần frontend; backend/api **không đổi** ở R1 (trừ khi chọn All-động hoặc PATCH kind). Ước lượng gộp: thêm
~455, bớt ~12.

## 6. Cần chủ sản phẩm quyết

1. **Kỹ năng "All"**: chụp-lúc-lưu (không đổi schema, R1 đề xuất) hay động (thêm cờ `all_skills` trên
   `agent_config` + nối planner đọc mọi skill trong phạm vi)?
2. **Loại agent**: chốt chỉ chọn lúc tạo (đề xuất, rủi ro thấp) hay cần đổi được sau (phải kiểm lại
   `restricted_agent_kinds` của công cụ đã gắn)?

## 7. Kiểm thử

- `agentBuilder.test.tsx`: gắn/bỏ công cụ ra `ConfigInput.tools` đúng; `send_external` khoá checkpoint;
  `write_derived` theo autonomy; công cụ `restricted_agent_kinds` sai loại không hiện.
- Ba chế độ skill ghi `skill_ids` đúng (Off=[], Selected=list, All=chụp phạm vi).
- Sửa công cụ/kỹ năng gọi `saveConfig` (tạo version), không PATCH tại chỗ.
- `make frontend-lint`, `make frontend-test`.

## 8. Xoá

- Hai `Fact` "Công cụ"/"Kỹ năng" read-only ở aside thay bằng khối sửa được (giữ nhánh read-only cho người không quản).

Xong spec này và được nhận xét, tôi gộp phần còn đúng vào [ui.md](../design/ui.md) §4.5/§3.4 và viết mục tiếp
theo của audit §6 (Skill chín-hoá).

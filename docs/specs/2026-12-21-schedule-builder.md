# Màn Schedules: dựng lịch thân thiện (preset giờ/ngày/tuần) thay ô cron thô

Trạng thái: chờ duyệt

Ngày: 21/12/2026. Nền: main 163927506. Cha: [audit §3.4](2026-12-20-agent-platform-gaps.md), mục #6 của §6.
Tham chiếu: form New-schedule của ClickHouse Agent (Trigger Hourly/Daily/Weekdays/Weekly/Custom, Time, Timezone).

## 1. Ý định

Người quản đặt lịch chạy agent bằng **preset** (Mỗi giờ / Hằng ngày / Ngày làm việc / Hằng tuần / Tuỳ chỉnh) +
giờ, thay vì gõ **chuỗi cron thô**. Backend đã đủ: trigger `schedule`, `libs/cron`, Temporal Schedule. Đây gần
như chỉ là một component frontend sinh/đọc cron.

**Khác bản tham chiếu, giữ nguyên (có chủ đích):** lịch của ta chạy **cấu hình hiện hành của agent** (mục tiêu
của agent), *không* gắn một prompt rời. Vậy không bê "Prompt + Insert field" và "Results go to project" — ta
không có prompt-theo-lịch và không có "project".

## 2. Hiện trạng (main 163927506)

- Trigger: `TriggerIn`/`TriggerView` (`kind` ∈ schedule/event/threshold/agent_call/manual, `cron` ≤200, 5
  trường; `work_calendar_id`, `min_interval`, `no_overlap`, `combine`, `enabled`) —
  [agent/schemas.py:236-256](../../backend/services/api/modules/agent/schemas.py).
- `PUT /v1/agents/{id}/triggers` **thay cả tập** (A2 không có GET tập); `AgentView.triggers` mang tập hiện tại.
  Route tính sẵn `next_runs` (5 lần kế) + `fires_per_day` qua `libs.cron` ([agent/routes.py:886-960](../../backend/services/api/modules/agent/routes.py)).
- `libs/cron` = validator cron **5 trường**, từ chối `L`/`W` ([libs/cron/__init__.py:30](../../backend/libs/cron/__init__.py)).
- Worker: `schedules/targets.py` tạo **một Temporal Schedule** mỗi trigger, tôn trọng work_calendar + no_overlap
  + min_interval; **múi giờ ở mức tổ chức** (không theo từng lịch).
- Frontend: `TriggerTable` trong `AgentConfigPage` sửa cron bằng **`Input` thô** ([AgentConfigPage.tsx:637-644](../../frontend/src/features/agent-builder-v3/AgentConfigPage.tsx)); không preset, không chọn giờ, không múi giờ.
- Lịch chạy cấu hình agent; **không** có prompt gắn lịch.

## 3. Phạm vi

**Làm**

- Component `CronBuilder`: 5 preset (Mỗi giờ / Hằng ngày / Ngày làm việc T2–T6 / Hằng tuần / Tuỳ chỉnh) + chọn
  giờ (và thứ cho Hằng tuần) → sinh **cron 5 trường** hợp `libs/cron`.
- **Đọc ngược**: cron sẵn có → preset tương ứng; không khớp preset nào → "Tuỳ chỉnh" với `Input` thô như hôm nay.
- Xem trước `next_runs`/`fires_per_day` (field route đã trả) cạnh builder: "Chạy hằng ngày 09:00 · 5 lần kế…".
- Nhãn **múi giờ của tổ chức** cạnh giờ (đọc, không chọn) để người quản biết giờ theo múi nào.
- Dùng `CronBuilder` trong `TriggerTable` (thay `Input`) và khi tạo agent có trigger schedule.

**Không làm**

- Không prompt-theo-lịch / "Insert field": lịch chạy cấu hình agent (giữ mô hình quản trị).
- Không "Results go to project": ta không có project; kết quả vào lượt chạy của agent + thông báo như hôm nay.
- Không múi giờ theo từng lịch ở R1 (đang ở mức tổ chức; đổi cần schema + `targets.py`). Nêu ở §7.
- Không đụng backend trigger/Temporal/`libs/cron`; không thêm GET tập trigger.

**Không được xảy ra**

- Sinh cron mà `libs/cron` từ chối (L/W, không 5 trường) — builder chỉ sinh cron hợp lệ; Tuỳ chỉnh vẫn để api là chốt.
- Sửa một lịch mà `PUT` làm **mất** trigger khác của agent (PUT thay cả tập): editor luôn gửi nguyên tập +
  phần đổi (như `TriggerTable` hiện làm qua `AgentView.triggers`).
- Lịch chạy bỏ qua `work_calendar`/`no_overlap`/`min_interval` đã đặt (không đụng tới chúng).

## 4. Thiết kế

### 4.1 `CronBuilder`

- Vị trí: `frontend/src/features/agent-builder-v3/CronBuilder.tsx`. Props: `cron`, `onChange(cron|null)`,
  `timezoneLabel`, `nextRuns?`.
- `Segmented` preset → sinh cron:
  - Mỗi giờ: `0 * * * *`; Hằng ngày `m H * * *`; Ngày làm việc `m H * * 1-5`; Hằng tuần `m H * * <d>`; Tuỳ chỉnh:
    `Input` thô (giữ hành vi cũ, api kiểm).
  - Chọn giờ bằng `DateField`/time; Hằng tuần thêm chọn thứ.
- `cronToPreset(cron)` đọc ngược; khớp mẫu trên → preset, else Tuỳ chỉnh.
- Dưới builder: dòng mô tả bằng chữ + `next_runs` (tái dùng `display.trigger_phrase` của api nếu có, hoặc dựng ở client từ preset).

### 4.2 Dùng trong TriggerTable

- Ô cột "Điều kiện" của dòng `schedule`: `Input` → `CronBuilder`. Các loại trigger khác (event/threshold/agent_call)
  giữ nguyên. Nút "Lưu trigger" vẫn `PUT` cả tập như hiện tại.

## 5. Màn Schedules độc lập (tuỳ chọn, §7)

Tham chiếu có trang liệt kê mọi lịch với "chọn agent". Của ta lịch thuộc từng agent, không có GET tập xuyên
agent. Một trang Schedules gộp cần **route tổng hợp mới** (`GET /v1/schedules` đọc trigger schedule của mọi
agent trong Data Space) — backend thêm. Đề xuất **không** làm ở R1: builder in-config đã đủ; trang gộp là R2
nếu người quản cần xem tất cả lịch một chỗ.

## 6. Tệp và số dòng (ước lượng)

| Tệp | Việc | Dòng |
| --- | --- | --- |
| `frontend/src/features/agent-builder-v3/CronBuilder.tsx` | mới (preset ↔ cron, giờ/thứ, preview) | ~160 |
| `frontend/src/features/agent-builder-v3/AgentConfigPage.tsx` | `TriggerTable` dùng `CronBuilder` | +20/−8 |
| `frontend/src/features/agent-builder-v3/cron.ts` (hoặc trong component) | `presetToCron`/`cronToPreset` + test | ~70 |
| test | mỗi preset → cron hợp `libs/cron`; đọc ngược; Tuỳ chỉnh giữ thô; PUT giữ nguyên tập | ~90 |

Thuần frontend; backend **không đổi** ở R1. Ước lượng gộp: thêm ~300, bớt ~8.

## 7. Cần chủ sản phẩm quyết

1. **Trang Schedules độc lập** (gộp lịch mọi agent, cần route `GET /v1/schedules`): làm (R2) hay đủ với builder
   in-config? *Đề xuất đủ với in-config.*
2. **Múi giờ theo từng lịch**: giữ mức tổ chức (đề xuất) hay cho mỗi lịch chọn múi giờ (thêm cột + `targets.py`)?
3. **Lịch chạy một prompt/mục tiêu một lần** thay vì cấu hình agent: ta có cần không? *Đề xuất không* — lịch chạy
   cấu hình agent, đúng mô hình quản trị; prompt rời là việc của Agent Chat.

## 8. Kiểm thử

- `presetToCron` mỗi preset sinh cron 5 trường, qua `libs/cron` (không L/W).
- `cronToPreset` khớp mẫu; cron lạ → Tuỳ chỉnh.
- Sửa cron một dòng rồi `PUT` giữ nguyên các trigger khác của agent.
- `make frontend-lint`, `make frontend-test`.

## 9. Xoá

- Ô `Input` cron thô trong `TriggerTable` (thay bằng `CronBuilder`; nhánh Tuỳ chỉnh vẫn có `Input`).

Xong và được nhận xét, gộp vào [ui.md](../design/ui.md) (mẫu form §4.3) và [agent.md](../design/agent.md) §17
(trigger). Đây là mục cuối trong hàng đợi §6 trừ **#5 kho tài liệu tạm** (chờ D3).

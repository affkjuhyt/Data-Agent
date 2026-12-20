# UI-14: Agent Hub và Prompt Studio

Trạng thái: chờ duyệt

Ngày 20/12/2026. Bước 4 của đợt sắp lại giao diện, sau UI-13. Dòng backlog: UI-14. Agent → Agent đã có trang ở
UI-13. Fine-tune không làm ([PRODUCT §5.2](../PRODUCT.md)).

## 1. Ý định

Chủ sản phẩm chốt ngày 20/12 hai việc:

- **Agent Hub** là nơi xem các mẫu agent và sao chép agent.
- **Prompt Studio** là nơi thử mục tiêu của một agent. Mục tiêu được thử đúng như hiện nay, tức là một việc cần
  làm: agent tự đặt câu hỏi và chạy. Studio không phải là nơi gõ câu hỏi mẫu, cũng không gọi thẳng model.

Hai cách làm đã được chọn: mẫu nằm trong bảng riêng, và lượt chạy thử nhận mục tiêu chưa lưu.

## 2. Hiện trạng (main f6e3ad4d, 20/12)

- **Mẫu agent.**
  - Danh sách "mẫu" là ba dòng viết cứng `_TEMPLATES` trong `backend/services/api/modules/org/me.py`. Màn hình đọc
    chúng qua `GET /v1/me/onboarding` (`listTemplates` trong `frontend/src/lib/v1/agentBuilder.ts`, có dấu
    `PROPOSAL`).
  - Mã của các mẫu này là chuỗi (`analysis`), trong khi `agent_def.template_ref`, `AgentCreate.template_ref` và
    `DraftRequest.template_ref` là uuid. Không có bảng nào để `template_ref` trỏ tới.
- **Sao chép agent.** Không có cách nào làm.
- **Chạy thử.**
  - `POST /v1/agents/{id}/test-runs` tạo một `agent_run` với `is_test = true` và `trigger_kind = 'test'`. Worker chạy
    mọi công cụ ghi hoặc gửi ở chế độ giả lập.
  - Mục tiêu của lượt chạy là `goal_of(run)` (mô tả của việc nền đã sinh ra lượt chạy) hoặc `config.goal`
    (`worker_agent/runs.py:837`).
  - Muốn thử một mục tiêu khác thì phải lưu nó thành một phiên bản cấu hình trước.

## 3. Mục tiêu và giới hạn

**Làm**

- Bảng mẫu agent, các route đọc và ghi mẫu, và route sao chép agent.
- Trang Agent Hub trong app Agents.
- Lượt chạy thử nhận một mục tiêu chưa lưu.
- Trang Prompt Studio, mở từ trang một agent.

**Không làm**

- Không chia sẻ mẫu sang tổ chức khác, không có chợ mẫu công khai.
- Không sao chép agent sang Data Space khác. Muốn mang agent sang chỗ khác thì lưu nó thành mẫu rồi dùng mẫu ở đó.
- Không cho sửa prompt hệ thống của worker (`worker_agent/agentic/prompts.py`). Studio chỉ sửa mục tiêu.
- Không có câu hỏi mẫu. Hỏi qua một agent là UI-29.
- Không đổi cách triển khai: muốn đưa mục tiêu mới vào chạy thật vẫn phải lưu phiên bản, đánh giá, rồi triển khai.

**Điều không được xảy ra**

- Mẫu không được mang dữ liệu ra khỏi Data Space. Mẫu không chứa `data_scope`, bộ nhớ, lượt chạy, ngân sách hay
  tài khoản của agent gốc.
- Lượt chạy thử với mục tiêu chưa lưu không được ghi hay gửi thật. Lượt chạy thử vẫn là `is_test`, như hiện nay.
- Lượt chạy thử không được trở thành phiên bản cấu hình nếu người dùng không bấm lưu.
- Mẫu không được mất hay đổi theo agent gốc. Sửa hoặc cho nghỉ hưu agent gốc không đụng tới mẫu đã lưu.

## 4. Thiết kế

### 4.1 Bảng `agent.agent_template`

Cột chung: id, org_id, created_at, created_by, updated_at, updated_by.

| Cột | Kiểu | Ý nghĩa |
| --- | --- | --- |
| name | text, bắt buộc | |
| description | text | |
| kind | text, bắt buộc | Loại agent, cùng tập giá trị với `agent_def.kind` |
| config | jsonb, bắt buộc | Bản chụp: `goal`, `skill_ids`, `autonomy`, `checkpoints`, `denied_actions`, `limits`, `model_by_task`, `tools` |
| from_agent_id | uuid | Agent gốc; chỉ để hiển thị, không khoá ngoại cứng |
| use_count | integer, bắt buộc, mặc định 0 | Số agent đã tạo từ mẫu |
| deleted_at | timestamptz | Xoá mềm |

Ràng buộc và quyền:

- CHECK `config` không có khoá `data_scope`.
- RLS `org_isolation`, như các bảng `agent.*` khác.

Mẫu `builtin`:

- Ba mẫu của `_TEMPLATES` được viết lại thành cấu hình đầy đủ trong code (`agent/templates.py`). Mỗi mẫu có id cố
  định (uuid5 từ mã mẫu).
- Mẫu `builtin` không được ghi vào bảng. Route danh sách và route chi tiết gộp chúng (từ code) với các dòng `org`
  của bảng. Lý do: tổ chức được tạo trong `org/bootstrap.py` dưới vai `svc_org`; nếu gieo mẫu theo từng tổ chức ở
  đó, module `org` phải ghi vào schema `agent`, trái ADR-28 (mỗi module chỉ ghi schema của mình). Đây là điều
  chỉnh nhỏ của cách H1 đã chọn: bảng vẫn có, nhưng chỉ chứa mẫu do người trong tổ chức lưu.
- Vì vậy bảng chỉ có dòng `source = 'org'`; cột `source` không cần, và CHECK trên `source` bỏ theo. Câu trả lời
  của route vẫn có trường `source` (`builtin` hoặc `org`).
- Không ai sửa hay xoá được mẫu `builtin`: PATCH và DELETE với id của nó trả 409.

**Mẫu và Data Space.** Mẫu thuộc tổ chức, nên mọi Data Space của tổ chức đều thấy. `skill_ids` trong bản chụp có
thể trỏ tới kỹ năng mà Data Space đích không thấy. Khi dùng mẫu, kỹ năng nào không thấy thì bị bỏ, và câu trả lời
liệt kê tên các kỹ năng bị bỏ.

### 4.2 Route

Mọi route mới có dòng trong `catalogue/source/tab4.md` và `a2_endpoints.json` (`docs/design/api.md` §3–4).

| Route | Quyền | Làm gì |
| --- | --- | --- |
| `GET /v1/agent-templates` | `ask` | Phân trang, `q`, `source`. Mỗi dòng có tên, mô tả, nguồn, loại, số kỹ năng, `use_count`, người tạo |
| `GET /v1/agent-templates/{id}` | `ask` | Bản chụp đầy đủ; kỹ năng kèm tên và cờ "thấy trong Data Space này" |
| `POST /v1/agents/{id}:save-as-template` | `create_agent`, chủ agent hoặc steward của Data Space (như `_require_owner`) | Chụp phiên bản đang chạy (hoặc `config_version` được chọn) thành mẫu `org` |
| `PATCH /v1/agent-templates/{id}` | `create_agent`, chỉ người tạo | Chỉ sửa `name` và `description`; bắt buộc If-Match; mẫu `builtin` trả 409 |
| `DELETE /v1/agent-templates/{id}` | `create_agent` của người tạo, hoặc `admin` | Xoá mềm; mẫu `builtin` trả 409 |
| `POST /v1/agents` với `template_ref` | như hiện nay | Khi không gửi `config`, cấu hình lấy từ mẫu. Kỹ năng không thấy bị bỏ, `skipped_skills` có trong câu trả lời. `kind` gửi lên khác `kind` của mẫu trả 422. `use_count` tăng 1 |
| `POST /v1/agents/{id}:copy` | `create_agent`, người đọc được agent | Tạo agent nháp mới trong cùng Data Space, với mã và tên mới, chủ là người sao chép, cấu hình chép từ phiên bản đang chạy kể cả `data_scope`. Kỹ năng `personal` của người khác bị bỏ và liệt kê trong `skipped_skills` (người sao chép không dùng được chúng). Không chép trigger, bộ nhớ, ngân sách hay lượt chạy |
| `POST /v1/agents/{id}/test-runs` | như hiện nay | Nhận thêm `goal` (1–4000 ký tự, giống `ConfigCreate.goal`) |
| `POST /v1/me/onboarding:try-agent` | như hiện nay | Giữ route; `template_ref` thành id mẫu (uuid), agent được tạo với toàn bộ bản chụp của mẫu. `use_count` tăng 1 |

Ghi chú về các route trên:

- `GET /v1/me/onboarding` bỏ trường `templates`. Màn onboarding và Tạo agent đọc `GET /v1/agent-templates`.
- `DraftRequest.template_ref` giữ nguyên ý nghĩa: bản nháp bắt đầu từ cấu hình của mẫu. Tạo bản nháp không tăng
  `use_count`; chỉ tạo agent mới tăng.
- `:copy` chép cả `data_scope` vì nó ở lại đúng Data Space đó.
- Mọi thao tác ghi đều ghi `audit_log` và một sự kiện outbox (`agent_template.saved`, `agent_template.deleted`,
  `agent.copied`), như các route agent khác.

### 4.3 Lượt chạy thử với mục tiêu chưa lưu

- Thêm cột `agent.agent_run.goal` (text, có thể null). Chỉ lượt chạy thử mới được điền cột này: CHECK
  `goal IS NULL OR is_test`.
- Thứ tự worker chọn mục tiêu: `run.goal`, rồi `goal_of(run)`, rồi `config.goal`.
- `RunView` và `RunSummary` có thêm `goal`, để Studio biết lượt nào thử mục tiêu nào.
- Thêm bộ lọc `is_test` cho `GET /v1/runs`, để Studio liệt kê các lượt chạy thử của agent.
- Mỗi agent chỉ có một lượt chạy thử đang chạy tại một thời điểm. Gửi lượt thứ hai trong lúc đó trả 409 kèm id
  lượt đang chạy. "Đang chạy" ở đây là `queued`, `planning`, `running`; lượt chờ người (`waiting_human`) hay tạm
  dừng (`paused`) không chặn, nên tập trạng thái này riêng, không dùng `ACTIVE_RUN`. Lý do: mỗi lần bấm Thử tốn ngân sách.

### 4.4 Agent Hub (mẫu A, danh mục quản lý)

Đường dẫn `/agents/hub`, có một mục trong sidebar của app Agents. Trang có hai tab.

- **Mẫu.**
  - Bảng có các cột tên, nguồn, loại, số kỹ năng, số lần dùng, người tạo.
  - Bên trái là bộ lọc nguồn có số đếm, phía trên là ô tìm kiếm.
  - Bấm một hàng mở panel bên phải. Panel cho xem mục tiêu, kỹ năng (kỹ năng không thấy được đánh dấu), công cụ,
    giới hạn, checkpoint.
  - Panel có nút "Dùng mẫu này". Nút mở form Tạo agent, điền sẵn từ mẫu, rồi đi tiếp như tạo agent bằng tay.
  - Với mẫu `org`, người tạo có thêm "Đổi tên" và "Xoá".
- **Agent trong Data Space.**
  - Danh sách agent của Data Space đang đứng, bỏ qua agent đã nghỉ hưu.
  - Mỗi hàng có hai thao tác: "Sao chép" (hỏi mã và tên mới) và "Lưu thành mẫu" (chỉ hiện cho chủ agent hoặc steward).

Ở trang agent, menu dòng và trang chi tiết của Agents có thêm "Sao chép" và "Lưu thành mẫu".

### 4.5 Prompt Studio (mẫu B, bàn làm việc)

Đường dẫn `/agents/studio/<agent id>`. Mở từ nút "Thử mục tiêu" trên trang agent.

```
Prompt Studio · Báo cáo doanh thu tuần                        [Lưu thành phiên bản]
┌ Lượt thử ───────────┐ ┌ Mục tiêu ─────────────────────────────────────────────┐
│● 14:02 bản đang sửa │ │ Tóm tắt doanh thu tuần theo vùng, nêu 3 điểm cần chú ý │
│  13:40 v3 đang chạy │ │ …                                                       │
│  11:15 bản đang sửa │ └──────────────────────────────────────── [Thử] ─────────┘
└─────────────────────┘ ┌ So sánh: 14:02  ↔  13:40 (v3) ────────────────────────────┐
                        │ Câu agent tự đặt · câu trả lời · nhãn tin cậy · số bước · chi phí │
                        │ Tab: Kết quả · Vết                                          │
                        └─────────────────────────────────────────────────────────────┘
```

- **Trái.** Các lượt chạy thử của agent, mới nhất trước. Mỗi lượt ghi giờ chạy, mục tiêu (bản đang sửa, hoặc số
  phiên bản nếu mục tiêu trùng một phiên bản), trạng thái và chi phí.
- **Giữa, phía trên.** Ô mục tiêu, điền sẵn mục tiêu của phiên bản đang chạy. Nút "Thử" gửi `test-runs` với
  `goal`. Khi đang có một lượt chạy thử, nút bị khoá và hiện lượt đó.
- **Giữa, phía dưới.** So sánh hai lượt đã chọn. Mặc định là lượt mới nhất với lượt gần nhất chạy mục tiêu của
  phiên bản đang chạy. Nếu chưa có lượt nào như vậy, Studio đề nghị chạy nó.
  - Mỗi bên hiện các câu agent đã đặt ra, câu trả lời kèm nhãn tin cậy, số bước, thời gian và chi phí.
  - Tab "Vết" dùng lại `RunTrace` và `useSpanPick`.
  - Kết quả hiện chung cho mọi loại agent, từ các bước và đầu ra của lượt chạy: agent `data_quality` hiện kết quả
    kiểm tra của nó, không có khung riêng theo loại.
- **"Lưu thành phiên bản".** Tạo phiên bản cấu hình mới bằng `POST /v1/agents/{id}/configs`. Mục tiêu là bản đang
  sửa, các trường khác chép từ phiên bản đang chạy, `change_note` bắt buộc. Lưu xong, mở tab "Phiên bản" của agent.
- **Quyền.**
  - Ai đọc được agent thì xem được Studio.
  - "Thử" và "Lưu" cần `create_agent`, và chỉ chủ agent hoặc steward của Data Space làm được, đúng như
    `test-runs` và `configs` hiện nay (`_require_owner`).
  - Người thiếu quyền vẫn thấy các lượt chạy, nhưng không thấy nút.

### 4.6 Mẫu thiết kế đã chọn

- **Prototype** cho mẫu agent: mẫu là bản chụp bất biến, agent mới là một bản sao rồi đi đường riêng. Chọn cách này
  vì mẫu không được đổi theo agent gốc (§3).
- **Strategy** cho thứ tự chọn mục tiêu của worker (§4.3): một hàm duy nhất trả về mục tiêu của một lượt chạy.
- Phần giao diện dùng lại ManagePage, DetailPanel, AsyncRegion, `RunTrace` và `useSpanPick` sẵn có. Không dựng bảng
  hay khung vết mới.

## 5. Tệp

- **Backend**
  - `backend/schema/csdl/source/tab3b.md`: thêm bảng mới, thêm cột `goal`.
  - `definitions.json`, sửa bằng tay (không chạy `parse_d4`), rồi `gen_ddl` và `gen_orm`.
  - Migration `v3_0096_agent_template.py`: tạo bảng, thêm cột. Không ghi mẫu `builtin`.
  - `api/modules/agent/routes.py` và `schemas.py`, `agent/templates.py` mới.
  - `api/modules/org/me.py`: bỏ `_TEMPLATES` và trường `templates`; `:try-agent` đọc mẫu qua `agent/templates.py`.
  - `catalogue/source/tab4.md`, `a2_endpoints.json`, a3 contract.
  - `worker_agent/runs.py`: thứ tự chọn mục tiêu.
- **Frontend**
  - `features/agents/AgentHubPage.tsx` và `features/agents/PromptStudioPage.tsx`, đều mới.
  - Route và sidebar của app Agents.
  - `lib/v1/agentTemplates.ts`; `agentBuilder.ts` bỏ `listTemplates` dựa trên onboarding và dấu `PROPOSAL`.
  - Các thao tác mới trong `AgentTeamPage` và `AgentConfigPage`.
  - Onboarding: `tryOnboardingAgent` trong `lib/v1/explore.ts`, mock trong `mocks/explore.ts` và trang onboarding
    đọc mẫu từ `GET /v1/agent-templates`, gửi id mẫu.
  - MSW mock khớp đúng các route thật.
  - `make api-types`.
- **Tài liệu**
  - `docs/design/ui.md` §4.5, `docs/design/agent.md`.
  - Một dòng DECISIONS cho "mẫu là bản chụp, không chứa `data_scope`".
  - BACKLOG: xoá UI-14.
  - Xoá spec này khi xong.

## 6. Kiểm thử

**Backend** (integration, `tests/integration/api/`)

- **Mẫu**
  - Lưu agent thành mẫu thì bản chụp không có `data_scope`. Sửa agent gốc sau đó không làm mẫu đổi.
  - Dùng mẫu ở Data Space khác thì kỹ năng không thấy bị bỏ và được liệt kê trong `skipped_skills`; `use_count` tăng.
  - Mẫu `builtin` có trong danh sách của mọi tổ chức, kể cả tổ chức mới tạo, mà bảng không có dòng nào. Sửa hay xoá
    một mẫu `builtin` trả 409.
  - Steward của Data Space lưu được agent của người khác thành mẫu.
  - `kind` khác `kind` của mẫu trả 422. Tạo bản nháp từ mẫu không tăng `use_count`.
  - `:try-agent` với id mẫu tạo agent đủ cấu hình của mẫu.
  - Đổi tên hay xoá mẫu của người khác trả 403; `admin` thì xoá được. PATCH không có If-Match trả 428.
  - Mẫu của tổ chức khác không đọc được (RLS).
- **Sao chép**
  - Agent mới là nháp, chủ là người sao chép, chép đủ cấu hình kể cả `data_scope`.
  - Không chép trigger, bộ nhớ hay lượt chạy. Mã trùng trả 409.
  - Kỹ năng `personal` của chủ cũ bị bỏ và có trong `skipped_skills`.
- **Chạy thử với `goal`**
  - Lượt chạy lưu `goal`, và worker dùng `goal` thay cho mục tiêu của cấu hình (integration `worker_agent`).
  - CHECK chặn `goal` trên lượt chạy không phải chạy thử.
  - Lượt chạy thử thứ hai trong lúc lượt đầu `queued`/`planning`/`running` trả 409; lượt đầu `waiting_human` thì không.
  - `GET /v1/runs?is_test=true` chỉ trả lượt chạy thử.
- **Catalogue**: `test_catalogue.py` thấy đủ các route mới.

**Frontend** (vitest + MSW)

- **Hub**
  - Liệt kê mẫu và lọc theo nguồn.
  - Panel đánh dấu kỹ năng không thấy.
  - "Dùng mẫu này" mở form Tạo agent đã điền sẵn.
  - "Sao chép" và "Lưu thành mẫu" bị ẩn khi thiếu quyền; lỗi 403 hiện "Thiếu quyền".
- **Studio**
  - Bấm "Thử" gửi `goal`. Khi đang có một lượt chạy thử, nút bị khoá.
  - So sánh hai lượt đã chọn.
  - "Lưu thành phiên bản" gửi đúng các trường và yêu cầu `change_note`.
  - Người thiếu quyền không thấy nút.
- **Mock**: từ chối đúng những gì route thật từ chối (409, 422, 428).

**Cổng kiểm**: `make lint`, `make type-v3`, `make frontend-lint`, `make frontend-test`, `make deadcode`, bộ repo,
`make test-related`.

## 7. Xoá

- `_TEMPLATES` và trường `OnboardingView.templates`; chuỗi mã mẫu (`analysis`, `reconcile`, `report`) trong
  `:try-agent` và mock của nó.
- `listTemplates` dựa trên onboarding, và dấu `PROPOSAL` của `template_ref` trong `agentBuilder.ts`.
- Dòng UI-14 trong BACKLOG.
- Spec này, khi phần còn đúng đã gộp vào `design/`.

## 8. Cho người làm tự quyết

- Tên chính xác của các sự kiện outbox.
- Studio đọc "các câu agent tự đặt" từ các bước của lượt chạy, với điều kiện dùng đúng dữ liệu mà `GET /v1/runs/{id}`
  và trang lượt chạy đang dùng.
- Câu chữ trên màn hình, theo `docs/design/ui.md`.

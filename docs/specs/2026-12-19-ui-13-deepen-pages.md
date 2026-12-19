# UI-13: làm sâu các trang của Agents, Phân tích và Dữ liệu

Trạng thái: chờ duyệt

Đây là bước 3 của đợt tái cấu trúc giao diện. Bước 1 tạo khung bốn app, bước 2 bỏ trang "Cần bạn". Dòng backlog:
UI-13 trong `docs/BACKLOG.md`. UI-14 (Agent Hub, Prompt Studio) làm sau; Fine-tune không làm (PRODUCT §5.2).

## 1. Ý định

Các trang đã có khung nhưng còn mỏng. Đợt rà ngày 19/12/2026 cho thấy hai kiểu thiếu:

- **API đã có dữ liệu hoặc thao tác mà trang không dùng.** Ví dụ: ngân sách, người sở hữu và lịch sử cấu hình của
  agent; lịch sử lượt đánh giá; agent nào đang dùng công cụ nào.
- **Trang chưa theo mẫu màn của `docs/design/ui.md` §4.1.** Có ba mẫu liên quan:
  - mẫu A: danh sách quản lý có lọc, đếm, thao tác hàng loạt và panel chi tiết;
  - mẫu D: đồ thị có zoom và tìm nút;
  - mẫu E: ba thẻ tóm tắt, bảng theo đối tượng, tab Hiện tại / Dòng thời gian.

Chủ sản phẩm chọn cách C: nối hết những gì API đã có, áp đúng mẫu màn, và chỉ thêm vài route backend nhỏ mà
thiếu chúng trang sẽ vô nghĩa. Mục tiêu là một người vào trang thấy đủ để quyết định và làm được việc ngay tại
đó, không phải sang trang khác.

## 2. Mục tiêu

1. Chín màn dưới đây dùng hết dữ liệu và thao tác liên quan mà API đã có (mục 4).
2. Mỗi màn theo đúng mẫu của `ui.md` §4.1: Agents, Tools và Skills theo mẫu A; Agent Review theo mẫu E; Semantic
   models (thực thể) theo mẫu D.
3. Thêm bốn route backend (mục 5): danh sách triển khai, sửa agent, cho agent nghỉ hưu, đọc một triển khai.
4. Trang của đối tượng có việc chờ hiện khối "Việc chờ bạn ở đây" (`SubjectRequests`, bước 2). Hai trang hôm nay
   còn thiếu khối là Agents (danh sách) và AgentConfigPage (chi tiết).

## 3. Không làm

- Không có trang mới. Agent Hub và Prompt Studio thuộc UI-14; Fine-tune không làm.
- Không thêm backend lớn. Các việc sau để sang bước 3b, mỗi việc ghi một dòng backlog:
  - chọn agent khi hỏi (`agent_id` trên `POST /v1/questions`);
  - tạo hoặc sửa thực thể;
  - trường `domain` cho chỉ số;
  - `/v1/me/home` (UI-11);
  - các route skill của UI-27;
  - `from_session` khi tạo agent.
- Không xoá cứng agent. "Xoá" là chuyển `agent_def.status` sang `retired`; trạng thái này đã có trong CHECK.
- Không đổi luồng duyệt, bất biến 5 ("LLM đề xuất, người quyết").

## 4. Từng màn

Mỗi mục dưới đây chỉ ghi những gì màn cần thêm. Màn đang có gì thì xem bản rà ở mục 9.

### 4.1 Agents (danh sách `AgentTeamPage` và chi tiết `AgentConfigPage`)

- Danh sách chuyển sang `ManagePage` (mẫu A):
  - lọc theo trạng thái, kèm số đếm;
  - cột người sở hữu, ngân sách tháng và đã chi tháng này;
  - phiên bản cấu hình đang chạy;
  - thao tác hàng loạt: khoá, mở khoá, cho nghỉ hưu. Client gọi lần lượt từng route một và báo dòng nào lỗi; không
    có route hàng loạt. Agent chưa có route tạm dừng, nên không có thao tác tạm dừng;
  - panel chi tiết bên phải.
- Trang chi tiết:
  - Tab Cấu hình hiện thêm mục tiêu, kỹ năng (`skill_ids`), giới hạn (`limits`) và ngân sách. Sửa tên và ngân sách
    qua `PATCH /v1/agents/{id}` (mục 5). Mục tiêu nằm trong `agent_config` có phiên bản, nên sửa mục tiêu là tạo
    phiên bản cấu hình mới qua `POST /v1/agents/{id}/configs` như hôm nay, không sửa tại chỗ.
  - Tab mới "Phiên bản": lịch sử `GET /v1/agents/{id}/configs` kèm `change_note`, phiên bản đang triển khai, và
    rollback qua `POST /v1/deployments/{id}:rollback`.
  - Nút "Đánh giá" gọi `POST /v1/agents/{id}/eval-runs` và dẫn sang Agent Review.
  - Có khối `SubjectRequests` với kind `agent`.

### 4.2 Tools (`SkillsToolsPage`)

- Mẫu A, có panel chi tiết. Panel hiện:
  - checkpoint mặc định (`default_checkpoint`);
  - danh sách agent đang dùng công cụ, với mức quyền, có cần checkpoint, và đích được phép. Dữ liệu lấy từ
    `config.tools[]` của từng agent.
- Vẫn chỉ đọc: công cụ được gán qua cấu hình agent.

### 4.3 Skills (`SkillLibraryPage`, `SkillEditorPage`, `SkillVersionsPage`, `SkillSuggestionsPage`)

- Danh sách hiện thêm các trường đã có:
  - nhóm (`category`) và nguồn gốc (`origin`);
  - chạy được hay không (`runnable`, `not_runnable_reason`);
  - có bản đang thử (`has_testing_version`);
  - bị thay bởi skill nào (`replaced_by_skill_id`);
  - `updated_at`.
- Bỏ các giá trị gán cứng `agent_count: null`, `pass_rate_pct: null` và `used_by: []`. Trường nào chưa có API thì
  không vẽ, không vẽ số giả.
- Nối hai route đã có:
  - `POST /v1/skill-versions/{id}:retire` trên trang phiên bản;
  - `POST /v1/skill-suggestions/{id}:accept` trên trang đề xuất. Hôm nay chỉ có `:dismiss`.

### 4.4 Agent Review (`EvaluatePage`), mẫu E

- **Ba thẻ tóm tắt:** số đợt triển khai đang chạy, số đang chờ duyệt, số đã rollback trong 30 ngày.
- **Tab Hiện tại:**
  - Bảng mọi triển khai đang `rolling` hoặc `pending_approval`, từ `GET /v1/deployments` (mục 5). Mỗi dòng có
    agent, phiên bản, % lưu lượng, các cổng và trạng thái.
  - Chọn một dòng thì mở chi tiết như trang hôm nay: tiêu chí, lưu lượng, nới lưu lượng, rollback, thêm case.
- **Tab Dòng thời gian:**
  - các lượt đánh giá (`EvalSetDetail.runs[]`) và mục thất bại (`failures[]`) của bộ đánh giá;
  - chạy lại một bộ qua `POST /v1/eval-sets/{id}/runs`;
  - sửa một case qua `PATCH /v1/eval-items/{id}`.
- **Bỏ `findRollout`.** Hôm nay hàm này đoán đợt triển khai từ agent đầu tiên có `active_deployment_id`; danh
  sách thật thay thế nó.

### 4.5 Agent → Agent (`OrchestrationPage`)

- Thêm danh sách các lượt điều phối (lượt có con), thay cho `findOrchestration` đang đọc 500 lượt. Dùng bộ lọc
  `GET /v1/runs` nếu đã có, hoặc thêm `has_children` ở mục 5.
- Trên cây nhiệm vụ:
  - huỷ hoặc chạy lại một nhánh (`:cancel`, `:retry`);
  - sửa kế hoạch của lượt dẫn (`PUT /v1/runs/{id}/plan`, cùng drawer `PlanEditDrawer` đang có);
  - stream sự kiện (`GET /v1/runs/{id}/events`, cần `steward`) và `RunTrace` cho một nhánh. Người không có
    `steward` không thấy stream, chỉ thấy trạng thái tải lại; không đổi năng lực của route.
- Không định nghĩa "đội agent". Thiếu resource đó là việc của UI-14, và PRODUCT §5.2 không làm swarm.

### 4.6 Trang chủ (`HomePage`)

- Bản desktop hiện bản tin tóm tắt (`briefing`, `data_note`) như bản di động đang làm.
- Gắn `ReadinessCard` (đã có, hôm nay chưa trang nào dùng), hoặc xoá nó kèm câu nhắc ở `AskDataPage` nếu
  `ui.md` không còn cần.
- Hiện tiến độ làm quen từ `GET /v1/me/onboarding` khi người dùng chưa xong.

### 4.7 Prompt → Agent (`CreateAgentPage`)

- Các dòng đề xuất mà người dùng sửa phải được gửi đi thật. Hôm nay `agentBuilder.ts:100-125` đánh dấu chúng là
  `PROPOSAL`.
  - Kiểm `POST /v1/agents` nhận những trường nào.
  - Trường nào không được nhận thì hiện chỉ đọc, kèm câu "Sửa sau khi tạo".
- `from_session` để sang bước 3b.

### 4.8 Agent Chat (`AskDataPage`)

- Sửa chip "cách hiểu" rồi chạy lại qua route kế hoạch của câu hỏi đã có trong A2 (`/v1/questions/{id}/plan`; người
  làm kiểm phương thức).
- Xoá `EvidencePanel` và `EvidenceStrip`, đã chết. Đây là UI-15, gộp vào đây.

### 4.9 Semantic models (`EntityModelPage`, `MetricCatalogPage`)

- **Thực thể, mẫu D:**
  - zoom và tìm nút;
  - panel hiện measure và dimension đầy đủ (`EntityView.measures`, `EntityDimension`, `EntityMeasure`);
  - tạo quan hệ qua `POST /v1/relationships`. Quan hệ mới ở `pending_review`, người duyệt như hôm nay;
  - quyết định entity link (`GET /v1/entity-links`, `POST /v1/entity-links/{id}:decide`).
  - Nút tạo quan hệ chỉ hiện với người có `steward`; quyết định entity link với `admin_data` hoặc `steward`. Quy
    tắc chung cho mọi màn: thao tác nào người xem không có năng lực thì ẩn, theo năng lực A2 của route.
- **Chỉ số:**
  - Hiện người sở hữu, cấu thành (`made_of`, `part_of`) và nơi dùng (`usage`).
  - Bỏ bộ lọc domain, vì mọi dòng đang rỗng. Domain thuộc bước 3b.
  - Hiện đủ các trạng thái mà API trả về, không ép thành hai trạng thái certified và draft.

## 5. Backend

Mỗi route mới được thêm cùng một PR ở cả hai nơi: tab 4 A2 (`catalogue/source/tab4.md`) và
`catalogue/a2_endpoints.json` (`docs/design/api.md` §3 và §4). Không cần migration.

| Route | Việc | Năng lực |
| --- | --- | --- |
| `GET /v1/deployments` | Danh sách `agent.agent_deployment` của Data Space. Lọc `agent_id` và `status`; `Page`, `keyset`; mỗi dòng kèm tên agent. Thẻ "rollback trong 30 ngày" đếm theo `finished_at` | đọc agent (như `GET /v1/agents`) |
| `GET /v1/deployments/{id}` | Đọc một triển khai. Đường dẫn đã có trong A2 với `PATCH` và `:rollback`; chỉ thêm `GET` | như trên |
| `PATCH /v1/agents/{id}` | Sửa `name` và `monthly_budget`. OCC dùng `If-Match`/ETag theo đúng cách của các PATCH khác trong repo (tìm helper sẵn có; nếu agent chưa có ETag thì lấy từ `updated_at`). Bất biến 6 | như `:lock` |
| `POST /v1/agents/{id}:retire` | `status` → `retired`; theo tiền lệ của `:lock`. Từ chối 409 khi agent còn lượt đang chạy, còn triển khai `rolling`/`pending_approval`, hoặc đang là đích của một trigger `agent_call` của agent khác (409 kèm danh sách agent đó). Agent nghỉ hưu không được trigger nào kích hoạt; dữ liệu, lượt chạy và tài khoản giữ nguyên. Ghi audit | như `:lock` |
| `has_children` trên `GET /v1/runs` | Lọc lượt có lượt con. `parent_run_id` có sẵn không thay được | như `GET /v1/runs` |

Năng lực lấy theo dòng A2 của route anh em trong cùng nhóm (ghi trong A2 cùng PR). `retired` đã nằm trong CHECK của
`agent.agent_def` ở `backend/alembic/sql/dataagent.sql`, nên không cần migration.

Quyết định của người viết spec, sau lượt rà của người làm thử: mục tiêu không sửa qua PATCH (nó có phiên bản);
không có route hàng loạt; agent không có thao tác tạm dừng; các tác động của `:retire` như trên.

## 6. Ràng buộc

- Quy tắc 8b.1: báo số dòng trước và sau của mỗi màn. Thay bảng tự dựng bằng `ManagePage` phải làm code ngắn đi.
  Trang nào dài thêm thì nói vì sao.
- Quy tắc 8b.7: Tailwind 4 kiểu shadcn sau `frontend/src/design-system/`; không thêm bộ UI khác.
- Không vẽ số giả. Trường nào API chưa có thì không vẽ; không dùng `null` gán cứng thay số.
- Cổng trước mỗi lần đẩy:
  - `make lint`, `make type-v3`;
  - `make frontend-lint`, `make frontend-test`;
  - bộ api khi có route mới, bộ `repo` (danh mục screen-audit);
  - `make api-types` khi schema đổi.
- Mỗi task xong review thì rebase lên `origin/main`, chạy lại cổng rồi đẩy lên `main` (cách làm của bước 1–2).
- Xong việc, phần còn đúng của spec này gộp vào `docs/design/ui.md` (và `api.md` cho các route mới). Spec bị xoá
  trong cùng commit, và dòng UI-13 bị xoá khỏi BACKLOG (`docs/README.md` §2 mục 5–6).

## 7. Kiểm thử

- **API:**
  - `GET /v1/deployments` không lộ triển khai của Data Space khác; lọc đúng; phân trang đúng.
  - `PATCH /v1/agents/{id}`: ETag cũ thì trả 412 hoặc 409 như các PATCH khác; người không có quyền thì 403.
  - `:retire` từ chối khi agent còn lượt đang chạy hoặc đang được gọi, và có ghi audit.
- **Frontend:** mỗi màn có test (vitest + MSW) cho:
  - trường mới hiện ra;
  - thao tác mới gọi đúng route;
  - trạng thái rỗng;
  - trường mà API không có thì không bị vẽ.
- **Agent Review:** danh sách nhiều triển khai, chọn một dòng mở chi tiết, tab Dòng thời gian hiện các lượt.

## 8. Để người làm quyết định

- **Chia task.** Gợi ý một task cho mỗi nhóm:
  1. backend mục 5;
  2. Agents;
  3. Agent Review;
  4. Tools và Skills;
  5. Agent → Agent;
  6. Semantic models;
  7. Trang chủ, Prompt → Agent và Agent Chat;
  8. tài liệu.
- Bố cục chi tiết của từng panel.
- Giữ `ReadinessCard` hay xoá: xem `ui.md` có cần nó không.

## 9. Bản rà (19/12/2026)

Kết quả rà từng màn, kèm file:line, được tóm trong lượt trao đổi tạo spec này:

- **Xếp hạng, mỏng nhất trước:** Agent Review, Agent → Agent, Tools, Agents, Trang chủ, Prompt → Agent, Skills,
  Semantic models, Agent Chat.
- **Dữ liệu của mục 4:** lấy từ `frontend/src/lib/v1/schema.ts`, `openapi.json` và `catalogue/a2_endpoints.json`.
  Người làm kiểm lại từng route trước khi dùng.

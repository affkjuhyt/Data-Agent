# UI-29: hỏi một agent ở Agent Chat, với câu hỏi gợi ý của agent đó

Trạng thái: chờ duyệt

Ngày: 20/12/2026. Nền: main df0a4905.

## 1. Ý định

Ở Agent Chat (app Phân tích), người hỏi chọn một agent của Data Space. Màn hình gợi ý vài câu nên hỏi agent đó;
bấm một câu là hỏi luôn. Câu trả lời do agent đó trả lời: trong phạm vi dữ liệu và công cụ của phiên bản đang
chạy, với quyền của người hỏi.

Quyết định của chủ sản phẩm (20/12):

- Người dùng là người hỏi ở Agent Chat, không phải người dựng agent (người dựng thử mục tiêu ở Prompt Studio, UI-14).
- Câu gợi ý do chủ agent viết. Agent chưa có câu nào thì gợi ý được sinh tự động từ phạm vi của agent.

## 2. Hiện trạng (main df0a4905)

- `POST /v1/questions` (`api/modules/qa/routes.py` `create_question`) không có trường agent. `QuestionCreate`
  có text, as_of, knowledge_mode, answer_depth, knowledge_at, purpose, parent_question_id, conversation_id,
  workspace_id, stream. Sự kiện `question.received` mang question_id, conversation_id, data_space_id,
  parent_question_id, user_id, status, audience.
- Worker (`worker_agent/questions.py`) trả lời mọi câu qua engine agentic, với quyền người hỏi.
  `agentic/turn/prepare.py` đã đọc `payload["data_scope"]` nếu có: thu hẹp chỉ số (`scope.bound(layer)`) và bảng
  (`narrow_space`). `DataScope` chỉ có metrics, tables, sources (nguồn dữ liệu `catalog.Source`) và tools; tài liệu
  không có khoá phạm vi, chỉ bị giới hạn bởi việc công cụ `doc.search` có được cấp hay không. Câu hỏi của người
  chưa bao giờ mang trường này.
- Worker còn trả lời sự kiện `plan.edited` (người sửa kế hoạch rồi chạy lại); payload của nó không mang
  `data_scope`.
- Lượt chạy của agent và đánh giá agent đã hỏi "theo agent": `asking.config_scope(session, config)` trả
  `data_scope` của cấu hình cộng các công cụ được cấp (tự đọc các grant), đặt vào payload của câu hỏi.
- `AskDataPage.tsx` ghi "agent trả lời do hệ thống chọn: POST /v1/questions không có trường agent". Gợi ý hiện
  nay (`starterQuestions`, `documentStarterQuestions` trong `lib/sampleQuestion.ts`) sinh từ chỉ số và tài liệu
  của cả Data Space.
- `PATCH /v1/agents/{id}` (UI-13) sửa `name` và `monthly_budget` (`AgentPatch`, `extra="forbid"`), bắt buộc
  If-Match, quyền `create_agent` và chủ agent hoặc steward (`owned_agent` → `require_owner` trong `agent/common.py`).
  `serving_config` trả phiên bản đang chạy, 409 với agent đã nghỉ hưu.
- `GET /v1/agents` và `/{id}` chỉ cần quyền `ask` trong Data Space (`space_agent` lọc theo Data Space, agent ngoài
  Data Space là 404). Không có quy tắc đọc riêng từng agent.
- `AgentDef.status`: draft, testing, running, paused, retired, locked.
- MCP cũng tạo câu hỏi qua `insert_question` (`qa/public.py`).

## 3. Phạm vi

**Làm**

- Chọn agent ở Agent Chat; câu hỏi mang `agent_id`; agent đó trả lời trong phạm vi của phiên bản đang chạy.
- Chủ agent (hoặc steward) viết tối đa 6 câu gợi ý cho agent, ở trang agent.
- Gợi ý ở Agent Chat: câu của chủ agent; nếu không có, câu sinh từ phạm vi của agent.
- Từ trang agent có nút "Hỏi agent này" mở Agent Chat với agent đã chọn.

**Không làm**

- Không chạy mục tiêu (goal) của agent khi hỏi. Mục tiêu là việc agent tự làm (UI-14); câu hỏi ở Agent Chat chỉ
  dùng phạm vi và công cụ của agent.
- Không lấy câu gợi ý từ bộ đánh giá của agent: lộ đáp án kiểm thử, và nhiều agent không có bộ đánh giá.
- Không dùng model để sinh câu gợi ý. Câu dự phòng sinh bằng code từ chỉ số và tài liệu trong phạm vi, như gợi ý
  hiện nay.
- Không chấm điểm hay thống kê câu gợi ý.
- Không đổi Prompt Studio, triển khai hay phiên bản cấu hình.
- Không thêm `agent_id` cho câu hỏi qua MCP (quyết định của tôi: MCP chưa có người dùng cần nó; thêm sau là một
  trường).
- Không thêm khoá phạm vi cho tài liệu (bộ sưu tập) vào `data_scope`.

**Không được xảy ra**

- Câu trả lời theo agent thấy được điều người hỏi không thấy. Phạm vi của agent chỉ thu hẹp, không mở rộng
  (bất biến 13). Người hỏi vẫn là người, không phải tài khoản của agent.
- Chọn được agent của Data Space khác, agent đã nghỉ hưu, hay agent chưa có phiên bản đang chạy.
- Người không có quyền `ask` trong Data Space của agent thấy agent đó hay câu gợi ý của nó.
- Câu trả lời theo agent thiếu nhãn tin cậy hay không mở được tới SQL và nguồn (bất biến 14).
- Một câu đã hỏi theo agent về sau không biết agent nào, phiên bản nào đã trả lời.

## 4. Thiết kế

### 4.1 Dữ liệu

- `agent.agent_def.suggested_questions`: jsonb, mảng chuỗi, mặc định `[]`. Tối đa 6 câu, mỗi câu 1–300 ký tự,
  không trùng nhau. CHECK `jsonb_typeof(suggested_questions) = 'array'`.
  - **Quyết định của tôi: không đặt trong phiên bản cấu hình.** Câu gợi ý không đổi cách agent làm việc, nên
    không cần phiên bản mới, đánh giá hay triển khai. Sửa như tên agent, qua `PATCH /v1/agents/{id}`.
- `qa.question.agent_id` (uuid, null) và `qa.question.agent_config_version` (integer, null): agent và phiên bản
  đã trả lời. CHECK hai cột cùng null hoặc cùng có. Không khoá ngoại cứng sang schema `agent` (mỗi module chỉ ghi
  schema của mình, ADR-28); api kiểm khi tạo câu hỏi.
- Migration `v3_0098_ask_an_agent.py`, theo quy trình `docs/design/database.md` (tab3b.md, definitions.json sửa
  tay, `gen_ddl`, `gen_orm`). Nếu khi làm đã có v3_0098 thì lấy số kế tiếp.

### 4.2 API

| Route | Thay đổi |
| --- | --- |
| `PATCH /v1/agents/{id}` | Nhận thêm `suggested_questions` (danh sách thay cả bộ). Quyền và If-Match như hiện nay. Câu được cắt khoảng trắng hai đầu; câu rỗng, quá 300 ký tự, trùng nhau hay quá 6 câu trả 422 |
| `GET /v1/agents`, `GET /v1/agents/{id}` | Có thêm `suggested_questions`. `GET /v1/agents` nhận thêm bộ lọc `askable=true` (vị từ `askable` bên dưới) |
| `POST /v1/questions` | Nhận thêm `agent_id` (tuỳ chọn) |
| `GET /v1/questions/{id}` và luồng | `QuestionView` có thêm `agent` (`id`, `name`, `config_version`) khi câu hỏi theo agent. Các khung luồng dựng từ `QuestionView` mang nó theo; `AnswerView` không đổi |

**Vị từ `askable`** (quyết định của tôi): agent có `status = 'running'` và có phiên bản đang chạy
(`serving_config` không từ chối). Agent `locked` (khoá khẩn cấp), `paused`, `draft`, `testing` hay `retired` không
hỏi được ở Agent Chat. Lý do: Agent Chat là nơi người dùng hỏi agent đã đưa vào dùng; người dựng thử agent chưa
triển khai ở Prompt Studio.

Khi `POST /v1/questions` có `agent_id`, api kiểm theo thứ tự, trong cùng giao dịch tạo câu hỏi:

1. Agent thuộc Data Space của câu hỏi và người hỏi có `ask` ở đó (`space_agent`, như `GET /v1/agents/{id}`);
   không thì 404, như agent không có.
2. Agent không `askable` thì 409 `invalid_state`.
3. Ghi `agent_id` và `agent_config_version` vào câu hỏi. Sự kiện `question.received` mang thêm `agent_id` và
   `agent_config_version`.

Câu hỏi tiếp theo trong cùng cuộc hội thoại mang `agent_id` của chính nó; màn hình gửi lại agent đang chọn. Một
cuộc hội thoại có thể đổi agent giữa chừng: mỗi câu ghi agent của câu đó.

Mọi route đổi có dòng cập nhật trong `catalogue/source/tab4.md`, `a2_endpoints.json`, a3 contract; chạy
`make api-types` trong cùng commit.

### 4.3 Worker

- Worker dựng phạm vi từ **cột của câu hỏi** (`qa.question.agent_id`, `agent_config_version`), không từ payload
  sự kiện, để mọi đường trả lời đều thu hẹp: `question.received` và `plan.edited` (quyết định của tôi). Có agent
  thì đọc đúng phiên bản đó và đặt `data_scope = asking.config_scope(session, config)` trước khi chuẩn bị lượt
  hỏi. `prepare.py` đã thu hẹp theo trường này, nên không có đường thứ hai.
- Tài liệu: phạm vi không thu hẹp tài liệu; agent không được cấp `doc.search` thì lượt hỏi không tìm tài liệu.
- Người hỏi vẫn là `user_id` của sự kiện. Không dùng `account_user_id` của agent.
- Nếu không đọc được phiên bản đó (đã xoá, hay agent đã sang tổ chức khác), câu hỏi thất bại với lý do
  `agent_unavailable`, không trả lời không thu hẹp.
- Mục tiêu, autonomy, checkpoint và `model_by_task` của agent không dùng trong lượt hỏi này (§3).

### 4.4 Màn hình

**Agent Chat** (`AskDataPage`, mẫu H hội thoại, `docs/design/ui.md` §4.1):

```
Agent Chat · [Agent: Báo cáo doanh thu tuần ▾]            (mặc định: Hệ thống chọn)
  Gợi ý cho agent này                                      (hoặc: Gợi ý tự động từ phạm vi của agent)
  › Doanh thu tuần này theo vùng?
  › Vùng nào giảm mạnh nhất so với tuần trước?
  › 3 sản phẩm bán chạy nhất tháng này?
  [ Hỏi agent… ]
```

- Bộ chọn agent cạnh ô hỏi. Lựa chọn đầu là "Hệ thống chọn" (như hiện nay, không gửi `agent_id`). Danh sách lấy
  từ `GET /v1/agents?askable=true` của Data Space đang đứng.
- Agent đang chọn nằm trong URL (`?agent=<id>`), để "Hỏi agent này" và đường dẫn chia sẻ mở đúng agent.
- **Nguồn gợi ý (Strategy):**
  1. `suggested_questions` của agent, nếu có ít nhất một câu. Nhãn "Gợi ý cho agent này".
  2. Không có: `starterQuestions` chạy trên các chỉ số trong `data_scope.metrics` của phiên bản đang chạy (không
     thu hẹp chỉ số thì lấy cả Data Space). `documentStarterQuestions` chỉ dùng khi agent được cấp `doc.search`,
     trên tài liệu của cả Data Space (quyết định của tôi: phạm vi không có khoá tài liệu). Nhãn "Gợi ý tự động từ
     phạm vi của agent".
  3. Không chọn agent: gợi ý như hiện nay.
- Mỗi câu trả lời theo agent có nhãn nhỏ "Trả lời bởi <tên agent> · v<phiên bản>", bấm mở trang agent.
- Agent đang chọn bị nghỉ hưu giữa chừng (409): thông báo ngắn, bộ chọn về "Hệ thống chọn".

**Trang agent** (`AgentConfigPage`, tab Tổng quan):

- Mục "Câu hỏi gợi ý": danh sách sửa được (thêm, xoá, đổi thứ tự), tối đa 6 câu, lưu bằng `PATCH` với If-Match.
  Chỉ hiện nút sửa khi `can_manage`; người khác chỉ đọc.
- Nút "Hỏi agent này" (khi agent chưa nghỉ hưu và có phiên bản đang chạy) mở
  `/analyst/ask?agent=<id>`. Agent Chat ở app khác, nên đây là một lần tải trang (đã chấp nhận ở bước 1 của tái
  cấu trúc).

### 4.5 Mẫu thiết kế

- **Strategy** cho nguồn câu gợi ý (§4.4): một hàm chọn nguồn, ba nguồn theo thứ tự.
- **Specification** cho điều kiện "hỏi được": một vị từ `askable` dùng chung cho bộ lọc `GET /v1/agents?askable`
  và kiểm của `POST /v1/questions`, để danh sách và route không lệch nhau.
- Thu hẹp phạm vi dùng lại `asking.config_scope` và `prepare.py`; không dựng đường trả lời mới.

## 5. Tệp

- **Backend**
  - `backend/schema/csdl/source/tab3b.md`, `definitions.json`, `gen_ddl`, `gen_orm`; migration `v3_0098_ask_an_agent.py`.
  - `api/modules/agent/schemas.py` (`AgentPatch` và docstring), `routes.py`, `common.py` (vị từ `askable`).
  - `api/modules/qa/schemas.py`, `routes.py`, `questions.py` (trường, kiểm, payload, `agent` trong câu trả lời).
  - `catalogue/source/tab4.md`, `a2_endpoints.json`, `a3_contract.json`.
  - `worker_agent/questions.py` hoặc `agentic/turn/prepare.py` (đặt `data_scope` từ cột của câu hỏi).
- **Frontend**
  - `features/ask/AskDataPage.tsx` và `chat/EmptyChat.tsx`, `chat/ChatComposer.tsx` (bộ chọn, gợi ý, nhãn).
  - `lib/sampleQuestion.ts` (gợi ý theo phạm vi), `lib/v1` client câu hỏi và agent, `make api-types`.
  - `features/agents/AgentConfigPage.tsx` (mục câu gợi ý, nút "Hỏi agent này").
  - MSW mock khớp route thật.
- **Tài liệu**
  - `docs/design/ui.md` §5 (Hỏi đáp) và §4.5 (trang agent); `docs/design/agent.md` (hỏi theo agent: thu hẹp,
    không mục tiêu); một dòng DECISIONS ("câu gợi ý không theo phiên bản"; "hỏi theo agent chỉ thu hẹp phạm vi").
  - BACKLOG: xoá UI-29.

## 6. Kiểm thử

**Backend** (integration)

- `POST /v1/questions` với `agent_id`: ghi đúng agent và phiên bản; sự kiện mang hai trường. Agent ở Data Space
  khác trả 404; agent `locked`, `paused`, `testing`, đã nghỉ hưu hay chưa có phiên bản đang chạy trả 409.
- Worker: câu hỏi theo agent có `data_scope` của đúng phiên bản; một chỉ số ngoài phạm vi không được dùng; người
  hỏi vẫn là người (không phải tài khoản agent). Phiên bản không đọc được thì câu hỏi thất bại `agent_unavailable`.
- Sửa kế hoạch của một câu hỏi theo agent (`plan.edited`) vẫn thu hẹp theo agent đó.
- Agent không được cấp `doc.search` thì lượt hỏi không tìm tài liệu.
- Câu trả lời theo agent vẫn có `trust_code` và mở được SQL (bất biến 14).
- `PATCH` câu gợi ý: chủ và steward sửa được, người khác 403; quá 6 câu, câu rỗng, quá 300 ký tự, câu trùng trả
  422; không có If-Match trả 428.
- `GET /v1/agents?askable=true` bỏ agent nghỉ hưu và agent chưa có phiên bản đang chạy; khớp với kiểm của
  `POST /v1/questions` (cùng vị từ).
- Migration: CHECK của hai cột mới; cấu trúc khớp với cài mới.

**Frontend** (vitest + MSW)

- Chọn agent thì câu hỏi gửi `agent_id`; "Hệ thống chọn" thì không gửi.
- Gợi ý: agent có câu của chủ thì hiện đúng các câu đó và nhãn của chủ; không có thì hiện câu sinh từ phạm vi và
  nhãn tự động; bấm một câu là hỏi.
- `?agent=` mở sẵn agent; 409 đưa bộ chọn về "Hệ thống chọn".
- Nhãn "Trả lời bởi …" hiện trên câu trả lời theo agent.
- Trang agent: sửa và lưu câu gợi ý khi `can_manage`, chỉ đọc khi không; "Hỏi agent này" mở đúng đường dẫn.

**Cổng kiểm**: `make lint`, `make type-v3`, `make lint-imports`, `make frontend-lint`, `make frontend-test`,
`make deadcode`, bộ repo, `make test-related`.

## 7. Xoá

- Chú thích "agent trả lời do hệ thống chọn: POST /v1/questions không có trường agent" trong `AskDataPage.tsx`.
- Dòng UI-29 trong BACKLOG.
- Spec này, khi phần còn đúng đã gộp vào `design/`.

## 8. Cho người làm tự quyết

- Worker đặt `data_scope` ở `questions.py` hay `prepare.py`, miễn là một chỗ.
- Câu chữ trên màn hình, theo `docs/design/ui.md`.

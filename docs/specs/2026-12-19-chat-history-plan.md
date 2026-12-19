# Lịch sử hội thoại: kế hoạch làm

Trạng thái: đang làm

> **Cho agent thực hiện:** dùng superpowers:subagent-driven-development (khuyên dùng) hoặc superpowers:executing-plans,
> làm lần lượt từng task. Các bước dùng `- [ ]` để đánh dấu.

**Mục tiêu:** Lịch sử chat của Hỏi đáp có ghim, nhóm theo ngày, đổi tên, xoá có hoàn tác, khôi phục, tìm trong nội dung
câu hỏi, tải thêm theo cursor, trang tất cả hội thoại và danh sách trên màn hẹp.

**Kiến trúc:** Thêm `pinned_at` và làm `last_question_at` NOT NULL trên `qa.conversation`. Bốn thao tác REST (PATCH,
DELETE, `:restore`, list mở rộng) nằm trong một file route mới của module `qa`. Frontend có một hook phân trang dùng
chung (`useConversations`, TanStack `useInfiniteQuery`), một panel viết lại và một trang `ManagePage`.

**Công nghệ:** FastAPI, SQLAlchemy async, Alembic SQL thô, PostgreSQL 16; React 19, TanStack Query, Tailwind 4, MSW,
vitest.

**Spec:** [2026-12-19-chat-history.md](2026-12-19-chat-history.md). Người làm đọc spec trước; plan này không nhắc lại
lý do.

**Nơi làm:** worktree `../Data-Agent-chat-history`, nhánh `feat/chat-history`. Mỗi task commit trên nhánh. Xong
task cuối và qua cổng thì merge vào `main`.

## Ràng buộc chung

- Mọi câu truy vấn hội thoại lọc `org_id`, `user_id = principal.user_id`, `data_space_id`. Hội thoại của người khác
  trả 404 ở mọi route.
- Thứ tự danh sách: `last_question_at DESC, id DESC`. PATCH không bao giờ đổi `last_question_at`.
- `running` = có câu hỏi với `status IN ('received','planning','running')` và `received_at > now() - interval '1 hour'`.
- Tiêu đề: trim, gấp khoảng trắng, 1–200 ký tự; rỗng sau trim thì 422 `validation_failed`.
- `channel` không gửi thì mọi kênh trừ `'api'`.
- Hội thoại đã xoá: GET chi tiết và PATCH trả 410 `gone`. DELETE lặp lại trả 204. `:restore` trên hội thoại chưa
  xoá trả 200 (không lỗi).
- PATCH không bắt `If-Match`: không thêm vào `REQUIRED` của `kernel/etag.py` hay `IF_MATCH_REQUIRED` của
  `client.ts`.
- Không phát event outbox.
- Chuỗi giao diện tiếng Việt, theo spec §5.3: "Đã ghim", "Hôm nay", "Hôm qua", "7 ngày qua", "30 ngày qua",
  "Cũ hơn", "Đổi tên", "Ghim", "Bỏ ghim", "Xoá", "Khôi phục", "Đã xoá", "Hoàn tác", "Tất cả",
  "Hội thoại này đã xoá".
- Comment ít và chỉ giải thích lý do (CLAUDE.md §4). Không thêm file `.sh`.

## Điểm cần soi khi review

1. Hai tab cùng mở một hội thoại, một tab xoá: tab kia gửi câu tiếp thì nhận lỗi `conversation_id`, không ghi được.
   Task 3 có test.
2. Tìm bằng ký tự `%` hoặc `_`: phải khớp đúng ký tự đó, không thành wildcard (`autoescape=True` cho cả nhánh nội
   dung câu hỏi). Task 2 có test.
3. Xoá lúc Redis không có (`request_cancel` trả False): phải 503 và không đặt `deleted_at`, để không còn lượt chạy
   trong hội thoại đã xoá. Task 3 có test.
4. Hội thoại vừa ghim nằm ở cả trang 1 của danh sách thường: panel đọc `pinned=false` cho phần thường, nên một hội
   thoại không hiện hai lần. Task 2 test `pinned=false` loại hội thoại đã ghim; task 5 test panel.
5. Nhóm theo ngày quanh nửa đêm giờ Việt Nam khi máy người dùng ở múi khác: chia theo lịch `Asia/Ho_Chi_Minh`.
   Task 4 có test.

---

### Task 1: Cột `pinned_at`, `last_question_at` NOT NULL, index mới

**Files:**
- Modify: `backend/schema/csdl/source/tab3b.md` (bảng `qa.conversation`, khoảng dòng 1200–1215)
- Regenerate: `backend/schema/csdl/definitions.json`, `backend/alembic/sql/dataagent.sql`,
  `backend/libs/dataagent_db/models/qa.py`
- Create: `backend/alembic/versions/v3_0089_conversation_history.py`
- Create: `tests/integration/migrate/test_conversation_history.py`
- Modify: `tests/integration/migrate/test_alembic.py` (nếu §8.2 bước 3 cần thêm một dòng cho revision mới)

**Interfaces:**
- Produces: `qa.Conversation.pinned_at: Mapped[datetime | None]`; `qa.Conversation.last_question_at:
  Mapped[datetime]` (không còn Optional); index `conversation_user_id_data_space_id_last_question_at_id_idx`.

- [ ] **Bước 1:** Sửa `tab3b.md`. Thêm dòng `| pinned\_at | timestamptz | Ghim lúc; rỗng là không ghim |`. Đổi
  `last\_question\_at` thành `timestamptz, bắt buộc, mặc định now()`. Thay chỉ mục bằng
  `(user\_id, data\_space\_id, last\_question\_at DESC, id) WHERE deleted\_at IS NULL`.
- [ ] **Bước 2:** Sinh lại (từ `backend/schema`): `python3 -m csdl.parse_d4 && python3 -m csdl.gen_ddl && python3 -m
  csdl.gen_orm`. Kiểm `coverage.md` vẫn "None." và diff `dataagent.sql` chỉ đổi ba chỗ trên. Lấy đúng tên index
  PostgreSQL đặt trong DDL vừa sinh.
- [ ] **Bước 3: Viết test hỏng** `tests/integration/migrate/test_conversation_history.py`, theo mẫu
  `test_hitl_subject.py` (`new_org`, `ins`, `one`):
  - `test_a_conversation_without_last_question_at_gets_its_created_at`: dựng CSDL ở `v3_0088`, chèn hội thoại có
    `last_question_at` NULL, nâng lên `v3_0089`, rồi kiểm `last_question_at == created_at`.
  - `test_last_question_at_is_required_and_defaults_to_now`: chèn không có cột này thì nhận `now()`; chèn NULL
    tường minh thì bị từ chối (NOT NULL).
  - `test_the_history_index_is_partial_on_live_rows`: `pg_indexes.indexdef` của index mới có
    `WHERE (deleted_at IS NULL)`, và index cũ `conversation_user_id_last_question_at_idx` không còn.
- [ ] **Bước 4:** Chạy `make test-integration INTEGRATION_SUITES=migrate:migrate
  PYTEST_ARGS="tests/integration/migrate/test_conversation_history.py"`. Kết quả mong đợi: FAIL (chưa có revision).
- [ ] **Bước 5:** Viết `v3_0089_conversation_history.py` (`down_revision = "v3_0088"`), idempotent theo
  [database](../design/database.md) §8.2: `SET LOCAL ROLE da_owner;`, `ADD COLUMN IF NOT EXISTS pinned_at
  timestamptz`, `COMMENT`, `UPDATE … SET last_question_at = created_at WHERE last_question_at IS NULL`, `ALTER …
  SET DEFAULT now()`, `SET NOT NULL`, `DROP INDEX IF EXISTS qa.conversation_user_id_last_question_at_idx`,
  `CREATE INDEX IF NOT EXISTS …`, `RESET ROLE;`. `downgrade` làm ngược lại (bỏ NOT NULL và default, bỏ cột, đổi
  index).
- [ ] **Bước 6:** Chạy lại lệnh ở bước 4, rồi `make test-integration INTEGRATION_SUITES=migrate:migrate`. Kết quả
  mong đợi: PASS, gồm `test_orm.py`, `test_alembic.py` và `test_structure.py`.
- [ ] **Bước 7:** Tìm các chỗ tạo `qa.Conversation(`: `api/modules/qa/questions.py`, `worker_agent/eval_runs.py`,
  `worker_agent/notebook_agent.py`. Kiểm mypy không còn báo `last_question_at` Optional (`make type`). Mã nào so
  `is None` với cột này thì sửa.
- [ ] **Bước 8: Commit** cùng nhau: nguồn, `definitions.json`, DDL, ORM, revision, test.
  `feat(qa): conversation pinned_at, last_question_at required, live-history index (v3_0089, UI-16)`

### Task 2: `GET /v1/conversations` mở rộng

**Files:**
- Create: `backend/services/api/modules/qa/conversations.py`. Chuyển `list_conversations` và `get_conversation` từ
  `routes.py` sang đây, có `router` riêng.
- Modify: `backend/services/api/modules/qa/__init__.py` (`router.include_router(conversations.router)`),
  `backend/services/api/modules/qa/routes.py` (bỏ hai route cũ), `backend/services/api/modules/qa/schemas.py`
- Modify: `backend/services/api/catalogue/source/tab4.md` dòng A3 `GET /v1/conversations` (thêm `?pinned, ?state,
  ?channel`). Sinh lại `a3_contract.json` bằng `python -m services.api.catalogue.build_a3`.
- Create: `tests/integration/api/test_conversations.py`. Chuyển ba test hội thoại từ `test_qa_query.py` sang đây;
  dùng lại `World`, `build`, `api_for`, `as_`, `ask`, `sql`, `plan_for` bằng import từ `.test_qa_query`.

**Interfaces:**
- Produces: `ConversationView` thêm `pinned_at: datetime | None`, `deleted_at: datetime | None`,
  `question_count: int`, `running: bool`; `last_question_at: datetime`.
- Produces: `async def conversation_views(session, rows: list[qa.Conversation]) -> list[ConversationView]` trong
  `conversations.py`. Một truy vấn `GROUP BY conversation_id` lấy `count(*)` và `bool_or(<running>)`. Task 3 dùng
  hàm này.
- Produces: `GET /v1/conversations?pinned=&state=active|deleted&channel=…(lặp)&q=&from=&to=&order_by=` (order chỉ
  nhận `last_question_at`, `created_at`; mặc định `last_question_at desc`).

- [ ] **Bước 1: Viết test hỏng** trong `test_conversations.py`:
  - `test_renaming_does_not_move_a_conversation`: tạo hai hội thoại A rồi B. Đổi `title` và `updated_at = now()`
    của A bằng SQL. Danh sách vẫn là `[B, A]`.
  - `test_pinned_filters_both_ways`: đặt `pinned_at` cho A. `pinned=true` → `[A]`; `pinned=false` → không có A.
  - `test_state_deleted_lists_only_deleted`: đặt `deleted_at` cho A. Mặc định không có A; `state=deleted` → `[A]`
    kèm `deleted_at` khác null.
  - `test_api_channel_is_left_out_unless_asked`: đặt `channel='api'` cho A. Mặc định không có A;
    `channel=api` → `[A]`; `channel=web&channel=api` → cả hai.
  - `test_q_matches_question_text`: hội thoại tiêu đề "Câu đầu" có câu thứ hai "doanh thu miền Bắc". `q=miền bắc`
    tìm ra nó.
  - `test_q_is_literal`: tiêu đề "Tăng 50% doanh thu" và tiêu đề "Tăng 50 doanh thu". `q=50%` chỉ ra hội thoại
    đầu.
  - `test_question_count_and_running`: hội thoại có ba câu, một câu `status='running'` → `question_count == 3`,
    `running is True`. Đặt `received_at = now() - interval '2 hours'` → `running is False`. Đặt
    `status='clarifying'` → `running is False`.
  - `test_another_persons_conversation_is_never_listed`: hội thoại của `voter1` không có trong danh sách của
    `asker` ở bất kỳ tổ hợp `pinned`, `state`, `channel`, `q` nào kể trên.
- [ ] **Bước 2:** Chạy `make test-integration INTEGRATION_SUITES=api:api
  PYTEST_ARGS="tests/integration/api/test_conversations.py"`. Kết quả mong đợi: FAIL ở các test mới; ba test chuyển
  sang vẫn PASS.
- [ ] **Bước 3:** Viết. `q` là `or_(Conversation.title.icontains(q, autoescape=True), exists(select(1).where(Question.
  conversation_id == Conversation.id, Question.text.icontains(q, autoescape=True))))`. `state=deleted` đổi điều kiện
  `deleted_at`. `channel` mặc định `Conversation.channel != 'api'`. `keyset(...)` với `columns={"last_question_at":
  …, "created_at": …}`.
- [ ] **Bước 4:** Sửa tab4 A3 và sinh lại. Chạy `make test-unit UNIT_SUITES=api:api
  PYTEST_ARGS="tests/unit/api/test_a3_contract.py tests/unit/api/test_catalogue.py tests/unit/api/test_qa_contract.py"`
  và lệnh ở bước 2. Kết quả mong đợi: PASS.
- [ ] **Bước 5: Commit.** `feat(qa): conversation list by last question, pinned, state, channel, content search (UI-16)`

### Task 3: PATCH, DELETE, `:restore`, 410

**Files:**
- Modify: `backend/services/api/modules/qa/conversations.py`, `schemas.py` (thêm `ConversationPatch(_Body)`:
  `title: str | None = None`, `pinned: bool | None = None`; ít nhất một trường, nếu không thì 422)
- Modify: `backend/services/api/catalogue/source/tab4.md` (A2: ba dòng mới, nhóm Hỏi đáp, use case `01-04`,
  capability `ask`; A3: ba dòng mới và dòng `GET /v1/conversations/{id}` thêm `410 gone`),
  `backend/services/api/catalogue/a2_endpoints.json` (ba mục), sinh lại `a3_contract.json`
- Modify: `tests/unit/api/test_qa_contract.py` (thêm ba route vào bộ `data_space_required`)
- Test: `tests/integration/api/test_conversations.py`

**Interfaces:**
- Consumes: `conversation_views` (Task 2); `progress.request_cancel(question_id: str) -> bool`; `QUESTION_DONE`
  (import từ `routes.py`, hoặc chuyển vào `scope.py` nếu import vòng).
- Produces: `PATCH /v1/conversations/{id}` → 200 `ConversationView`; `DELETE /v1/conversations/{id}` → 204;
  `POST /v1/conversations/{id}:restore` → 200 `ConversationView`; `GET /v1/conversations/{id}` → 410 `gone` khi đã
  xoá. operationId: `updateConversation`, `deleteConversation`, `restoreConversation`.

- [ ] **Bước 1: Viết test hỏng:**
  - `test_rename_and_pin_keep_the_order`: PATCH `{title: "  Doanh   thu Q3 "}` → `title == "Doanh thu Q3"`.
    PATCH `{pinned: true}` → `pinned_at` khác null. `last_question_at` không đổi so với trước. PATCH
    `{pinned: false}` → `pinned_at is None`.
  - `test_a_blank_or_long_title_is_refused`: `{title: "   "}` và `{title: "x" * 201}` → 422; `{}` → 422.
  - `test_delete_cancels_what_runs_then_hides`: monkeypatch `progress.request_cancel` ghi lại các id và trả True.
    Hội thoại có câu `running`, câu `clarifying` và câu `answered`. DELETE → 204. Đúng hai id đầu bị huỷ.
    `deleted_at` được đặt. Danh sách mặc định không có nó. DELETE lần hai → 204.
  - `test_delete_without_redis_changes_nothing`: `request_cancel` trả False và hội thoại có câu đang chạy → 503
    `service_unavailable`, `deleted_at` vẫn null.
  - `test_a_deleted_conversation_is_gone_for_its_owner_only`: sau DELETE: GET chi tiết của chủ → 410 `gone`; của
    `voter1` → 404; PATCH của chủ → 410.
  - `test_restore_brings_it_back`: `:restore` → 200 với `deleted_at is None`, có lại trong danh sách mặc định.
    `:restore` lần hai → 200.
  - `test_no_question_enters_a_deleted_conversation`: POST `/v1/questions` với `conversation_id` của hội thoại đã
    xoá → 422, lỗi ở trường `conversation_id`.
  - `test_the_answers_of_a_deleted_conversation_stay`: hội thoại có câu trả lời (dựng như `test_qa_answers.py`).
    Sau DELETE, `GET /v1/answers/{id}` vẫn 200.
  - `test_another_person_cannot_touch_it`: PATCH, DELETE, `:restore` của `voter1` lên hội thoại của `asker` → 404,
    và hội thoại không đổi.
- [ ] **Bước 2:** Chạy lệnh tích hợp của Task 2. Kết quả mong đợi: FAIL.
- [ ] **Bước 3:** Viết `update_conversation`, `delete_conversation`, `restore_conversation` và nhánh 410 của
  `get_conversation`. Một hàm `_own(session, id, principal, data_space, *, lock: bool) ->
  qa.Conversation` tìm cả hàng đã xoá; 404 khi không phải của mình. DELETE khoá hàng (`FOR UPDATE`), lấy các câu
  không ở `QUESTION_DONE`, gọi `request_cancel` từng câu. Có câu nào trả False thì 503 trước khi ghi.
  `updated_by` và `updated_at` đặt như các route khác.
- [ ] **Bước 4:** Sửa A2/A3, `a2_endpoints.json`, `test_qa_contract.py`; sinh lại A3. Chạy các test unit của Task 2
  bước 4 và lệnh tích hợp. Kết quả mong đợi: PASS.
- [ ] **Bước 5: Commit.** `feat(qa): rename, pin, delete (cancelling what runs) and restore a conversation (UI-16)`

### Task 4: Client, mock, hook `useConversations`, `groupByRecency`

**Files:**
- Regenerate: `frontend/src/lib/v1/openapi.json`, `frontend/src/lib/v1/schema.ts` (`make api-types`)
- Modify: `frontend/src/lib/v1/questions.ts`
- Modify: `frontend/src/mocks/questions.ts` (danh sách lọc theo `q`, `pinned`, `state`, `channel`; PATCH, DELETE,
  `:restore`, 410 trên hội thoại đã xoá; giữ trạng thái trong `Map` của mock)
- Create: `frontend/src/features/ask/chat/useConversations.ts`, `frontend/src/features/ask/chat/recency.ts`
- Test: `frontend/src/features/ask/chat/recency.test.ts`, `frontend/src/features/ask/chat/useConversations.test.tsx`

**Interfaces:**
- Produces trong `questions.ts`:
  `type ConversationRow = components['schemas']['ConversationView']`;
  `listConversations(params: { pageSize?: number; pageToken?: string; q?: string; pinned?: boolean; state?: 'active' | 'deleted'; channel?: string[] }) => Promise<Page<ConversationRow>>`;
  `updateConversation(id: string, patch: { title?: string; pinned?: boolean }) => Promise<ConversationRow>`;
  `deleteConversation(id: string) => Promise<void>`;
  `restoreConversation(id: string) => Promise<ConversationRow>`.
  Mọi chỗ đang gọi `listConversations(pageSize, q)` đổi sang dạng object.
- Produces trong `useConversations.ts`:
  `useConversations(filter: { q?: string; pinned?: boolean; state?: 'active' | 'deleted'; channel?: string[] }, options?: { pageSize?: number }) => { rows: ConversationRow[]; loading: boolean; error?: Error; hasMore: boolean; loadMore: () => void; reload: () => void }`.
  Dùng `useInfiniteQuery` trên `queryClient` của `useV1.ts`, key `['v1', currentDataSpace(), 'conversations',
  filter]`. `refetchInterval` 10 000 ms chỉ khi có hàng `running`. `refetchOnWindowFocus: true`.
  `useConversationActions() => { rename(id, title), setPinned(id, pinned), remove(id), restore(id) }`. Mỗi hàm là
  một `useV1Mutation` với `invalidates: [['conversations']]`. `remove` thành công thì gọi toast "Đã xoá" kèm action
  "Hoàn tác" → `restore(id)`.
- Produces trong `recency.ts`:
  `type RecencyGroup = 'today' | 'yesterday' | 'week' | 'month' | 'older'`;
  `const RECENCY_LABEL: Record<RecencyGroup, string>` (Hôm nay, Hôm qua, 7 ngày qua, 30 ngày qua, Cũ hơn);
  `groupByRecency<T extends { last_question_at: string }>(rows: T[], now: Date) => Array<{ group: RecencyGroup; rows: T[] }>`.
  Ngày lịch theo `Asia/Ho_Chi_Minh` (`Intl.DateTimeFormat`). Giữ thứ tự đầu vào. Bỏ nhóm rỗng.

- [ ] **Bước 1: Viết test hỏng** `recency.test.ts`:
  - `now = 2026-12-19T01:00:00+07:00`: hàng lúc `2026-12-18T23:59:00+07:00` → `yesterday`; hàng lúc
    `2026-12-19T00:00:00+07:00` → `today`.
  - Hàng cách 6 ngày lịch → `week`; 7 ngày → `month`; 30 ngày → `month`; 31 ngày → `older`; ngày tương lai →
    `today`.
  - Cùng đầu vào nhưng `now` tạo bằng giờ UTC: kết quả giống hệt (không phụ thuộc múi giờ máy).
  - Đầu vào `[]` → `[]`; thứ tự trong mỗi nhóm giữ nguyên đầu vào.
- [ ] **Bước 2:** Chạy `npm --workspace frontend run test -- src/features/ask/chat/recency.test.ts`. Kết quả mong
  đợi: FAIL.
- [ ] **Bước 3:** Viết `recency.ts`. Chạy lại. Kết quả mong đợi: PASS.
- [ ] **Bước 4:** `make api-types`; sửa `questions.ts` và mock; viết `useConversations.ts`. Test
  `useConversations.test.tsx` (trên MSW): `loadMore` nối trang hai; `remove` làm hàng biến mất và toast có
  "Hoàn tác"; bấm "Hoàn tác" thì hàng trở lại.
- [ ] **Bước 5:** Chạy `npm --workspace frontend run test -- src/features/ask/chat` và `make frontend-lint`. Kết quả
  mong đợi: PASS.
- [ ] **Bước 6: Commit.** `feat(ask): conversation client, paged hook and recency groups (UI-16)`

### Task 5: Panel, Drawer cho màn hẹp, màn hội thoại đã xoá

**Files:**
- Modify: `frontend/src/features/ask/chat/ConversationPanel.tsx` (viết lại; bỏ `useRecentChats` và `RecentChat`)
- Create: `frontend/src/features/ask/chat/ConversationRow.tsx`
- Modify: `frontend/src/features/ask/chat/EmptyChat.tsx` (5 hội thoại gần nhất từ `useConversations({pinned:
  false})`), `frontend/src/features/ask/AskDataPage.tsx`, `frontend/src/features/ask/hooks/useQuestionStream.ts`
  (`hydrate` trả hoặc đặt cờ `deleted` khi `getConversation` lỗi 410)
- Test: `frontend/src/features/ask/chat/ConversationPanel.test.tsx`, cập nhật `AskDataPage.test.tsx`

**Interfaces:**
- Consumes: `useConversations`, `useConversationActions`, `groupByRecency`, `RECENCY_LABEL` (Task 4); `Menu`,
  `MenuEntry`, `Drawer`, `Input`, `Notice`, `LinkButton`.
- Produces: `ConversationPanel({ activeId, onNew, onOpen, variant }: { activeId: string | null; onNew: () => void; onOpen: (id: string) => void; variant?: 'column' | 'drawer' })`.
  `ConversationRow({ row, active, onOpen }: { row: ConversationRow; active: boolean; onOpen: (id: string) => void })`
  có menu Đổi tên / Ghim hoặc Bỏ ghim / Xoá. Đổi tên tại chỗ: Enter lưu, Esc huỷ, blur lưu; tiêu đề trống thì không
  gửi.

- [ ] **Bước 1: Viết test hỏng** `ConversationPanel.test.tsx` (MSW):
  - Có mục "Đã ghim" phía trên "Hôm nay". Hội thoại đã ghim không xuất hiện lần nữa dưới "Hôm nay".
  - Hàng `running` có nhãn truy cập "Đang chạy". Hàng có `workspace_id` có nhãn "Phiên".
  - Đổi tên: mở menu, chọn "Đổi tên", gõ, Enter → tiêu đề mới hiện ra; Esc thì giữ tiêu đề cũ.
  - Xoá: hàng biến mất, toast có "Hoàn tác"; bấm thì hàng trở lại.
  - Gõ vào ô tìm "miền bắc" thì gọi `GET /v1/conversations?q=miền bắc` (sau 250 ms) và hiện kết quả.
  - Link "Tất cả" trỏ tới `/analyst/conversations`.
- [ ] **Bước 2:** Chạy `npm --workspace frontend run test -- src/features/ask/chat/ConversationPanel.test.tsx`. Kết
  quả mong đợi: FAIL.
- [ ] **Bước 3:** Viết panel và dòng. Phần ghim là `useConversations({ pinned: true })`; phần thường là
  `useConversations({ pinned: false })` chia bằng `groupByRecency`, cuối danh sách có `IntersectionObserver` gọi
  `loadMore`. Khi tìm thì hiện một danh sách phẳng `useConversations({ q })`. `AskDataPage` thêm nút icon
  `aria-label="Cuộc trò chuyện"`, chỉ hiện dưới 1024px (`min-[1024px]:hidden`), mở `Drawer` chứa
  `ConversationPanel variant="drawer"`. Panel ở cột trái vẫn `max-[1023px]:hidden`.
- [ ] **Bước 4:** Test thêm trong `AskDataPage.test.tsx`: mở `/analyst/ask/<id>` của hội thoại mock đã xoá thì hiện
  "Hội thoại này đã xoá" và nút "Khôi phục"; bấm thì thread mở ra. Chạy
  `npm --workspace frontend run test -- src/features/ask` và `make frontend-lint`. Kết quả mong đợi: PASS.
- [ ] **Bước 5: Commit.** `feat(ask): conversation panel with pins, recency groups, rename, delete with undo (UI-16)`

### Task 6: Trang Tất cả hội thoại

**Files:**
- Create: `frontend/src/features/ask/ConversationsPage.tsx`
- Modify: `frontend/src/routes.tsx` (`analyst.CONVERSATIONS: { render: () => <ConversationsPage /> }`, lazy như
  các trang khác), `frontend/src/constants.ts` (mục cha `CONVERSATIONS: 'ASK'`)
- Test: `frontend/src/features/ask/ConversationsPage.test.tsx`

**Interfaces:**
- Consumes: `useConversations`, `useConversationActions`, `ManagePage`, `useTableView`, `useBulkAction`.
- Produces: route `/analyst/conversations`.

- [ ] **Bước 1: Viết test hỏng** (MSW):
  - Có các cột Tiêu đề, Số câu, Lần hỏi cuối, Kênh, Phiên; "Tìm thấy X / Y hội thoại".
  - Lọc "Đã xoá" gọi `state=deleted`. Hàng đã xoá chỉ có hai mục menu: "Mở", "Khôi phục".
  - Lọc Kênh `api` gọi `channel=api`.
  - Chọn hai hàng, "Xoá" → xác nhận → cả hai biến mất. Toast nêu số đã xoá.
  - Ô tìm gửi `q` lên server. Hàng server trả về không bị lọc lại ở client (hàng khớp nội dung câu hỏi mà không khớp
    tiêu đề vẫn hiện).
  - Nút "Tải thêm" hiện khi `hasMore`; bấm thì gọi `page_token`.
- [ ] **Bước 2:** Chạy `npm --workspace frontend run test -- src/features/ask/ConversationsPage.test.tsx`. Kết quả
  mong đợi: FAIL.
- [ ] **Bước 3:** Viết trang. Lọc Trạng thái, Ghim, Kênh và ô tìm đi thành tham số server. `useTableView` chỉ sắp và
  chia trang trên các hàng đã tải. Hàm `search` của nó trả `${row.title} ${q}`, với `q` là câu server đã trả lời,
  để không lọc bỏ hàng khớp theo nội dung. Lọc Khoảng ngày gửi `from`/`to`. Thao tác hàng loạt Xoá và Khôi phục qua
  `useBulkAction`.
- [ ] **Bước 4:** Chạy lệnh ở bước 2 và `make frontend-lint`. Kết quả mong đợi: PASS.
- [ ] **Bước 5: Commit.** `feat(ask): all-conversations page with filters, bulk delete and restore (UI-16)`

### Task 7: Tài liệu, dọn dẹp, giám sát, merge

**Files:**
- Modify: `docs/design/ui.md` §5.1 (cột trái mới, Drawer dưới 1024px, trang `/analyst/conversations`, màn đã xoá)
- Modify: `docs/design/api.md` nếu có liệt kê route hội thoại
- Modify: `docs/BACKLOG.md` (xoá dòng UI-16)
- Delete: `docs/specs/2026-12-19-chat-history.md`, `docs/specs/2026-12-19-chat-history-plan.md`

- [ ] **Bước 1:** Agent dọn dẹp (CLAUDE.md §8b mục 4): bỏ mã thừa trong các file đã chạm, gồm `useRecentChats`, lối
  tìm dự phòng ở client của panel cũ và mock không còn dùng. Chạy `make deadcode`.
- [ ] **Bước 2:** Cổng: `make lint`, `make type`, `make frontend-lint`, `make test-related`, `make test-unit
  UNIT_SUITES=api:api`, `make test-integration INTEGRATION_SUITES="api:api migrate:migrate"`, `npm --workspace
  frontend run test`, `make design-checklist` (đổi file sinh thì commit). Kết quả mong đợi: không lỗi.
- [ ] **Bước 3:** Viết tài liệu, xoá spec và plan, commit `docs(ui): conversation history in ui §5.1; UI-16 done`.
- [ ] **Bước 4:** Agent giám sát (CLAUDE.md §8b mục 5): so diff với spec, luật và cổng. Trả một thông báo ngắn
  (xong, rủi ro, cần quyết) để chuyển cho chủ sản phẩm. Báo số dòng trước và sau.
- [ ] **Bước 5:** `graphify update .`; merge `feat/chat-history` vào `main` và push. Không deploy trong task này;
  khi nào deploy thì hỏi chủ sản phẩm.

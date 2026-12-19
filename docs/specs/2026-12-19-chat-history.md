# Lịch sử hội thoại (UI-16)

Trạng thái: đang làm

## 1. Mục đích

Người hỏi quay lại hội thoại cũ hằng ngày: tìm lại một câu đã hỏi, đặt tên cho hội thoại đáng giữ, bỏ đi hội thoại
thử. Danh sách hiện chỉ có tiêu đề của 30 hội thoại mới nhất. Việc này đưa lịch sử chat lên mức của các sản phẩm
cùng loại (ChatGPT, DB-GPT "All tasks"), không gom thư mục. Đây là việc 1 trong năm việc làm sâu màn Hỏi đáp; bốn
việc sau (phản hồi nhanh, khung bên phải, nút "+" trong ô hỏi, agent làm ra sản phẩm) có spec riêng.

## 2. Hiện trạng

- API (`api/modules/qa/routes.py`, mục conversations): `GET /v1/conversations` (của chính người gọi trong Data Space
  hiện tại, chưa xoá; `q` tìm theo tiêu đề; `from`/`to`; cursor; sắp theo `updated_at` hoặc `created_at`) và
  `GET /v1/conversations/{id}`. Không có đổi tên, ghim, xoá, khôi phục.
- Bảng `qa.conversation` đã có `title` (câu hỏi đầu, `title_of`), `last_question_at` (đặt mỗi khi có câu mới, có
  index `(user_id, last_question_at DESC)`), `deleted_at` (xoá mềm, chưa route nào đặt), `workspace_id`, `channel`.
- `POST /v1/questions` đã từ chối hỏi tiếp vào hội thoại có `deleted_at`.
- `ConversationPanel.tsx` (123 dòng): nút mới, ô tìm, danh sách chỉ có tiêu đề, không thời gian, không tải thêm, ẩn
  hẳn dưới 1024px. `useRecentChats` cũng nuôi phần "gần đây" của `EmptyChat`.
- Bẫy: danh sách sắp theo `updated_at`. Khi có đổi tên hay ghim, hội thoại vừa sửa sẽ nhảy lên đầu dù không ai hỏi
  gì thêm.

## 3. Mục tiêu, không làm, coi là hỏng

Mục tiêu:

1. Cột trái của Hỏi đáp có nhóm **Đã ghim**, rồi các nhóm theo lần hỏi cuối: Hôm nay, Hôm qua, 7 ngày qua, 30 ngày
   qua, Cũ hơn. Mỗi dòng có tiêu đề, giờ hoặc ngày hỏi cuối, chấm "đang chạy" khi có câu chưa xong, nhãn "Phiên" khi
   hội thoại thuộc một phiên làm việc. Cuộn tới cuối thì tải trang tiếp theo cursor. Mặc định không hiện kênh `api`:
   mỗi lần chạy eval (`worker_agent/eval_runs.py`) và mỗi client API ghi vào đó hàng trăm hội thoại không tiêu đề.
   Trang tất cả hội thoại lọc được theo kênh để xem chúng.
2. Menu `⋯` của mỗi dòng: **Đổi tên** (sửa tại chỗ, Enter lưu, Esc huỷ), **Ghim / Bỏ ghim**, **Xoá** (toast có
   "Hoàn tác").
3. Tìm theo tiêu đề **và** nội dung các câu hỏi trong hội thoại.
4. Trang **Tất cả hội thoại** theo hợp đồng trang quản lý ([ui](../design/ui.md) §4.2): tìm, lọc, chọn nhiều, xoá
   và khôi phục hàng loạt, phân trang cursor.
5. Dưới 1024px, nút "Cuộc trò chuyện" trên đầu Hỏi đáp mở cùng danh sách trong `Drawer`.
6. Mở link của hội thoại đã xoá: báo "Hội thoại đã xoá" kèm nút Khôi phục, không phải trang lỗi chung.

Không làm:

- Thư mục / dự án (quyết định 19/12: Phiên làm việc đã là chỗ gom theo chủ đề).
- Chia sẻ, xuất một hội thoại (thuộc việc 5).
- Xoá vĩnh viễn: yêu cầu xoá dữ liệu cá nhân (DSR) đã có đường riêng ở Quản trị.
- Gộp hội thoại của nhiều Data Space vào một danh sách: bộ chọn Data Space đã là bộ lọc đó (đây là cách mình hiểu
  "lọc theo Data Space" của UI-16; bạn sửa nếu ý khác).
- Hết hạn hội thoại, nhóm "sắp hết hạn" (AN-12 gộp trong UI-16): chưa có chính sách lưu giữ nào cho hội thoại.

Coi là hỏng dù chạy được:

- Đổi tên hoặc ghim làm thứ tự theo thời gian thay đổi.
- Xoá hội thoại làm mất câu trả lời, biên nhận, báo sai hay ô đã lưu vào phiên.
- Tìm kiếm hay thao tác chạm được hội thoại của người khác.
- Xoá hội thoại xong mà agent vẫn chạy tiếp trong đó.

## 4. Cách làm đã cân nhắc

| Cách | Được | Mất |
| --- | --- | --- |
| **A. Thêm cột vào `qa.conversation`, route trong module `qa`** (chọn) | Một hội thoại chỉ thuộc một người (`user_id`), nên ghim và xoá là thuộc tính của chính dòng đó; dùng lại cursor, ETag, `transaction(ROLE, …)` sẵn có | Một migration |
| B. Bảng riêng `qa.conversation_pref (user_id, conversation_id, pinned, hidden)` | Đúng nếu sau này chia sẻ hội thoại cho người khác cùng xem | Thêm join cho một nhu cầu chưa có; chia sẻ là việc 5, khi đó mới tách |
| C. Chỉ frontend, ghim lưu `localStorage` | Không đụng backend | Không theo người dùng sang máy khác; trang quản lý cấm làm giả khi API chưa hỗ trợ (§4.2) |

Bạn giao phần cách làm, nên đây là lựa chọn của mình. Mẫu: tài nguyên REST với xoá mềm và khôi phục (soft delete +
restore), OCC qua `If-Match`, phân trang keyset. Frontend dùng mẫu A (`ManagePage` + `useBulkAction`), dữ liệu đọc
qua một hook dùng chung.

## 5. Thiết kế

### 5.1 Dữ liệu

Migration `v3_00NN_conversation_history` (số kế tiếp lúc làm), sửa `definitions.json`, `tab3b.md`, ORM và
`dataagent.sql` theo bộ sinh ([database](../design/database.md)):

- Thêm `pinned_at timestamptz NULL`.
- `last_question_at`: backfill `coalesce(last_question_at, created_at)`, rồi `NOT NULL DEFAULT now()`. Cột thành
  khoá sắp xếp, và keyset không đi được qua NULL. Người làm kiểm mọi chỗ tạo `qa.Conversation` (api `questions.py`,
  worker `eval_runs.py`, `notebook_agent.py`).
- Thay index `(user_id, last_question_at DESC)` bằng `(user_id, data_space_id, last_question_at DESC, id)
  WHERE deleted_at IS NULL`, đúng câu truy vấn của danh sách.

### 5.2 API (module `qa`, thêm vào A2 `tab4.md` và `a2_endpoints.json`, capability `ask`, use case 01-04)

| Route | Việc |
| --- | --- |
| `GET /v1/conversations` | Mặc định sắp `last_question_at desc` (giữ `created_at`, bỏ `updated_at`). Thêm `pinned=true\|false`, `state=active\|deleted` (mặc định `active`), `channel` (lặp được; không gửi thì mọi kênh trừ `api`). `q` khớp tiêu đề **hoặc** `EXISTS` câu hỏi có `text ILIKE`. Mỗi dòng thêm `pinned_at`, `deleted_at`, `question_count`, `running` (có câu ở `received`, `planning`, `running` nhận trong một giờ qua; `clarifying` đang chờ người hỏi nên không tính, câu kẹt quá một giờ sau khi worker chết cũng không). Hai số cuối tính bằng một truy vấn gộp cho cả trang |
| `PATCH /v1/conversations/{id}` | Thân `{title?, pinned?}`; tiêu đề trim, 1–200 ký tự. Không đổi `last_question_at`. Hội thoại đã xoá: 410. Không bắt `If-Match` (xem dưới bảng) |
| `DELETE /v1/conversations/{id}` | Huỷ các câu còn `received`, `clarifying`, `planning`, `running` qua đúng hàm của `POST /v1/questions/{id}:cancel`, rồi đặt `deleted_at`, 204. Đã xoá: 204 |
| `POST /v1/conversations/{id}:restore` | Bỏ `deleted_at`, trả `ConversationView` |
| `GET /v1/conversations/{id}` | Hội thoại của mình đã xoá: 410 với `deleted_at` trong problem, để màn hiện mục tiêu 6. Của người khác hoặc không có: vẫn 404 |

`If-Match` không bắt buộc ở PATCH, và lối này không vào `REQUIRED` của middleware. ETag của `GET …/{id}` là băm
cả thân, gồm trạng thái từng lượt, nên đổi tên lúc một lượt đang chạy sẽ gần như luôn 412. Panel cũng phải đọc
chi tiết trước mỗi lần ghim. Tiêu đề và ghim chỉ có một người ghi là chủ hội thoại, và là phép đặt giá trị (ghi
lại cũng ra cùng kết quả). Hai tab của cùng một người thì lần ghi sau thắng.

Mọi câu lọc `org_id`, `user_id`, `data_space_id`. Không phát event outbox: chưa có ai đọc. Câu hỏi, câu trả lời,
biên nhận, báo sai không bị đụng tới.

### 5.3 Giao diện

```
┌ Cuộc trò chuyện ─────── [Tất cả] ┐
│ + Cuộc trò chuyện mới            │
│ [🔍 Tìm trong tiêu đề và câu hỏi] │
│ ĐÃ GHIM                          │
│  Doanh thu Q3 theo vùng   14:02 ⋯│
│ HÔM NAY                          │
│ ● Vì sao biên lợi nhuận…  10:15 ⋯│  ● = đang chạy
│  Top 10 sản phẩm          09:40  │
│ 7 NGÀY QUA                       │
│  So sánh 2023 và 2024     16/12  │
│  …(cuộn để tải thêm)             │
└──────────────────────────────────┘
```

- `features/ask/chat/useConversations.ts`: một hook đọc `GET /v1/conversations` theo trang (tham số `q`, `pinned`,
  `state`), thay `useRecentChats`. `EmptyChat` dùng hook này. Đọc lại khi một lượt xong, khi cửa sổ có focus lại,
  và mỗi 10 giây chỉ khi trên màn còn dòng `running`.
- `groupByRecency(rows, now)`: hàm thuần chia nhóm theo ngày lịch giờ Việt Nam.
- `ConversationPanel` viết lại: phần ghim (một lần đọc `pinned=true`), phần còn lại (`pinned=false`, cuộn tải thêm
  bằng `IntersectionObserver`), `ConversationRow` có `Menu`. Xoá xong ẩn dòng ngay, toast "Đã xoá · Hoàn tác" gọi
  `:restore`.
- Dưới 1024px: nút icon trên đầu Hỏi đáp mở `Drawer` chứa cùng panel.
- Trang `/analyst/conversations` (`features/ask/ConversationsPage.tsx`) trên `ManagePage`: cột Tiêu đề, Số câu, Lần
  hỏi cuối, Kênh, Phiên (khi có `workspace_id`); lọc Trạng thái (Đang dùng / Đã xoá), Đã ghim, Kênh, Khoảng ngày; menu
  hàng Mở, Đổi tên, Ghim, Xoá (hàng đã xoá chỉ có Mở và Khôi phục); chọn nhiều để Xoá, Khôi phục qua `useBulkAction`. Panel có link
  "Tất cả" tới trang này.
- `AskDataPage` khi `GET` trả 410: `Notice` "Hội thoại này đã xoá" và nút Khôi phục. Link "Dạng hội thoại" của
  một phiên trỏ tới hội thoại đã xoá cũng tới đây. Chỉ chủ hội thoại mở được nó, nên chỉ người đó thấy màn này.
- Mock MSW cho bốn route mới; `make api-types` sinh lại `openapi.json` và `schema.ts`.

## 6. Bất biến

1. Chỉ chủ hội thoại đọc, sửa, xoá, khôi phục; hội thoại của người khác trả 404 ở mọi route.
2. Xoá chỉ đặt `deleted_at`: câu hỏi, câu trả lời, biên nhận, báo sai, ô trong phiên còn nguyên và mở được qua link
   của chúng.
3. Không câu hỏi mới nào vào được hội thoại đã xoá (đã có ở `POST /v1/questions`, thêm test giữ).
4. Đổi tên và ghim không đổi `last_question_at`, nên không đổi thứ tự.
5. Xoá hội thoại thì huỷ mọi câu còn đang chạy trong đó, nên không lượt nào chạy tiếp trong hội thoại đã xoá.

## 7. Kiểm thử

- Tích hợp api (`tests/integration/api/test_conversations.py`): thứ tự giữ nguyên sau đổi tên và ghim; `pinned`,
  `state`, `channel` (mặc định bỏ `api`); `q` khớp nội dung câu hỏi; hội thoại người khác 404 ở PATCH/DELETE/restore;
  xoá khi đang chạy thì huỷ câu đó; PATCH hội thoại đã xoá 410; `state=deleted` liệt kê và khôi phục; hỏi tiếp vào
  hội thoại đã xoá bị từ chối; `running` bỏ `clarifying` và câu quá một giờ; biên
  nhận của câu trả lời trong hội thoại đã xoá vẫn đọc được; `question_count` và `running` đúng cho cả trang.
- Migration (`tests/integration/migrate/`): backfill `last_question_at` và ràng buộc NOT NULL.
- Vitest: `groupByRecency` (biên nửa đêm, múi giờ, ngày tương lai); dòng panel đổi tên, ghim, xoá rồi hoàn tác;
  trang tất cả lọc và xoá hàng loạt; 410 hiện nút khôi phục.
- Cổng: `make lint`, `make type`, `make frontend-lint`, `make test-related`, rồi `make test-unit` và
  `make test-integration` cho api.

## 8. Thay và xoá

- `useRecentChats` bị xoá, `ConversationPanel` viết lại.
- [ui](../design/ui.md) §5.1 viết lại phần cột trái và thêm trang tất cả hội thoại; [api](../design/api.md) nếu có
  bảng route.
- [BACKLOG](../BACKLOG.md): xoá dòng UI-16. Phần hết hạn (AN-12) chỉ giữ thành dòng riêng nếu bạn muốn.
- Spec này bị xoá trong commit cuối, phần còn đúng đã vào `design/`.

Số dòng: panel hiện 123 dòng. Ước tính panel, dòng và hook khoảng 250 dòng, trang khoảng 180, backend khoảng 150
chưa tính test. Code tăng vì là tính năng mới; phần giảm được là bỏ `useRecentChats` và lối tìm dự phòng ở client.

## 9. Còn mở

1. Tiêu đề do model đặt sau lượt đầu (kiểu "Chào hỏi bằng tiếng Việt" của ClickHouse Agent) thay cho câu hỏi đầu bị
   cắt: thêm một bước nhỏ ở worker và một cột ghi tiêu đề do người đặt hay máy đặt. Chưa có trong spec này.

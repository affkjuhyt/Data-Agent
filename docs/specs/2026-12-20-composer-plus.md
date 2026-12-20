# Nút "+" trong ô hỏi

Trạng thái: chờ owner duyệt. Dự án 4/5 của màn chat. Tham chiếu: nút "+" của ChatGPT (Deep research, công cụ),
ClickHouse Agent và DB-GPT (chọn kỹ năng, nguồn). Người hỏi thấy được mọi thứ ô hỏi làm được, không phải nhớ cú pháp.

## 1. Hiện trạng (main f9599bcae, 20/12)

`ChatComposer` (`features/ask/chat/ChatComposer.tsx`) đã làm được bốn việc, nhưng ba việc trong đó phải biết cú pháp
mới dùng được:

| Việc | Cách dùng hôm nay | Vấn đề |
| --- | --- | --- |
| Độ sâu Nhanh/Kỹ | `Segmented` luôn nằm trên ô hỏi | chiếm một hàng của mỗi câu hỏi, dù hầu hết người hỏi không đổi |
| Dạng câu trả lời (`/chart`, `/sql`, `/data`, `/report`, `/forecast`) | gõ `/` | không ai thấy nếu không gõ `/`; placeholder nhắc nhưng dài |
| Ngữ cảnh: chỉ số, chiều | gõ `@` | như trên |
| **Cách đọc dữ liệu** (`knowledge_mode`): hiện tại, số đã chốt của kỳ, như đã biết tại một mốc | không có | agent đã đọc được cả ba chế độ ([agent](../design/agent.md) §8.3, `Tool.knowledge_modes`), biên nhận đã dùng `at` khi chạy lại; nhưng `askQuestion` luôn gửi `latest` |

Mở lại một hội thoại thì không biết câu nào hỏi ở chế độ Kỹ hay đọc số đã chốt: `ConversationTurnView` không trả
`answer_depth`, `knowledge_mode`, `knowledge_at` (đã có trong `QuestionView`).

## 2. Mục tiêu

- Nút "+" bên trái ô hỏi mở một menu bốn mục:
  - **Trả lời kỹ** (bật/tắt);
  - **Dạng câu trả lời** (năm lệnh);
  - **Thêm chỉ số hoặc chiều**;
  - **Cách đọc dữ liệu** (ba chế độ).
- Mục đã chọn hiện thành chip trên ô hỏi, bỏ được bằng nút x của chip.
- `@` và `/` vẫn gõ được như cũ. Menu chỉ là lối vào thứ hai, đi cùng một danh sách.
- Mỗi câu hỏi giữ lại cách nó được hỏi. Mở lại hội thoại thì câu hỏi vẫn mang các nhãn "Kỹ", "Số đã chốt" hoặc
  "Như tại 01/12/2026 17:00".

**Không làm:**
- đính kèm tệp: cần chỗ lưu tài liệu tạm cho một hội thoại, việc của dự án 5 hoặc một spec riêng;
- chọn agent: việc của UI-29, đang làm ở `feat/ui-29`;
- bật/tắt từng công cụ của agent;
- kết nối nguồn dữ liệu mới.

**Thất bại dù chạy được:**
- chip nói một đằng mà request gửi một nẻo;
- chế độ "như tại" bị gửi sang một câu sau mà người hỏi không còn thấy chip;
- menu che câu trả lời đang đọc hoặc lấy mất con trỏ khỏi ô hỏi.

## 3. Thiết kế

### 3.1 Mẫu: Command, mỗi mục là một lựa chọn của ô hỏi

Trạng thái của ô hỏi thành một reducer `composerState` (`useReducer`): `depth`, `layout` (một lệnh), `pins`,
`reading` (`{mode: 'latest'|'period_close'|'at', at?: string}`).

Mỗi mục của menu là một lệnh `ComposerOption { id, label, icon, group, action }`; `action` là một action của reducer.
Dùng chung một danh sách cho ba lối vào:

- menu "+";
- gợi ý khi gõ `/`, lấy từ `CHAT_COMMANDS`, nay là nguồn của nhóm "Dạng câu trả lời";
- gợi ý khi gõ `@`.

Chip vẽ từ state, không vẽ từ lối vào nào. Gửi câu hỏi thì đọc state một lần, nên chip và request không lệch được.

`ChatComposer` mất các `useState` rời (`depth`, `pins`) và khối `Segmented`. Phần ghép chữ của chip `@` và lệnh `/`
vào câu hỏi giữ nguyên ([ui.md](../design/ui.md) §5.2: không có trường request riêng cho chúng).

### 3.2 Menu "+"

Menu là `Menu` của design-system (React Aria), mở lên trên nút "+", bàn phím đi được cả menu. Mở menu không lấy con
trỏ khỏi ô hỏi lâu: chọn xong, con trỏ về ô hỏi.

```
[+]  Hỏi về dữ liệu…                                   [Gửi]
 ├ Trả lời kỹ                    ✓      → chip "Kỹ"
 ├ Dạng câu trả lời            ›  Biểu đồ · SQL · Dữ liệu · Báo cáo · Dự báo   → chip "Báo cáo"
 ├ Thêm chỉ số hoặc chiều      ›  (ô tìm + danh sách như @)                     → chip như @
 └ Cách đọc dữ liệu            ›  Dữ liệu hiện tại (mặc định)
                                  Số đã chốt của kỳ                              → chip "Số đã chốt"
                                  Như đã biết tại…  (chọn ngày giờ)              → chip "Như tại 01/12/2026 17:00"
```

- **Trả lời kỹ** thay `Segmented`: bật thì chip "Kỹ" (`answer_depth = careful`). `/report` vẫn luôn gửi Kỹ.
- **Dạng câu trả lời**: chọn một trong năm, chọn mục khác thì thay mục cũ. Khi gửi, câu hỏi thành `"/<lệnh> <câu hỏi>"`,
  như gõ tay, rồi đi `commandPrompt` và `layoutForCommand` như hôm nay. Không có đường chạy mới.
- **Thêm chỉ số hoặc chiều**: cùng danh sách, cùng cách lọc của `@` (`model.metrics`, `model.dimensions`).
- **Cách đọc dữ liệu**:
  - "Như đã biết tại…" mở một `DateField` ngày và giờ, không cho chọn sau bây giờ.
  - Gửi `knowledge_mode` và, khi là `at`, `knowledge_at`.
  - Tooltip của chip nói chế độ nghĩa là gì:
    - Số đã chốt: "đọc số đã nộp của kỳ chốt; kỳ chưa chốt thì agent nói vậy";
    - Như tại: "chỉ đọc dữ liệu đã ghi nhận trước mốc này".
- Chip ở lại cho các câu sau của cùng ô hỏi tới khi người hỏi bỏ (§8.2). Riêng "Dạng câu trả lời" chỉ cho một câu,
  như gõ `/` hôm nay.
- Dưới 640px menu mở toàn chiều ngang, các mục con mở tại chỗ.
- Placeholder ngắn lại thành "Hỏi về dữ liệu", vì `@` và `/` đã có trong "+".

### 3.3 Câu hỏi giữ cách nó được hỏi

- `UserMessage` nhận `answerDepth`, `knowledgeMode`, `knowledgeAt` và vẽ các nhãn nhỏ dưới câu hỏi: "Kỹ", "Số đã
  chốt", "Như tại …". Chế độ mặc định (Nhanh, Dữ liệu hiện tại) không có nhãn.
- Lượt mới lấy từ state lúc gửi. Mở lại hội thoại thì lấy từ `GET /v1/conversations/{id}`.

### 3.4 API

| Thay đổi | Ở đâu |
| --- | --- |
| `ConversationTurnView` thêm `answer_depth`, `knowledge_mode`, `knowledge_at`, đọc từ `qa.question` (đã có cột) | `modules/qa/schemas.py`, truy vấn của `GET /v1/conversations/{id}` |
| `askQuestion` nhận `knowledgeMode`, `knowledgeAt` | `frontend/src/lib/v1/questions.ts` |

Không đổi bảng, không migration. `knowledge_mode = at` mà thiếu `knowledge_at` đã bị CHECK của bảng từ chối (422).
Màn không gửi được tổ hợp đó, vì chip "Như tại" chỉ có khi đã chọn mốc. Chạy `make api-types` sau khi đổi schema.

## 4. Tệp

| Tệp | Việc |
| --- | --- |
| `features/ask/chat/composerState.ts` (mới) | reducer, `ComposerOption`, đọc state thành request |
| `features/ask/chat/ComposerMenu.tsx` (mới) | nút "+", menu, mục con, `DateField` của "Như tại" |
| `features/ask/chat/ChatComposer.tsx` | dùng reducer; chip từ state; bỏ `Segmented`, `useState` rời |
| `features/ask/chatCommands.ts` | nhóm "Dạng câu trả lời" lấy từ đây; không thêm lệnh |
| `features/ask/chat/UserMessage.tsx`, `Thread.tsx`, `hooks/useQuestionStream.ts` | nhãn dưới câu hỏi, lưu chế độ của lượt |
| `features/ask/AskDataPage.tsx` | `onSend` nhận cả `reading` |
| `lib/v1/questions.ts`, `lib/v1/openapi.json`, `lib/v1/schema.ts` (sinh) | request và trường mới |
| `backend/services/api/modules/qa/schemas.py`, route `GET /v1/conversations/{id}` | ba trường của lượt |
| `docs/design/ui.md` §5.2, §5.4; `docs/design/api.md` (hội thoại) | tả cái mới; spec xoá khi xong |

**Phối hợp:** UI-29 cũng sửa `ChatComposer.tsx` (bộ chọn agent cạnh ô hỏi). Spec này làm sau khi UI-29 vào main,
hoặc rebase lên nó. Bộ chọn agent đứng cạnh nút "+", không vào menu.

## 5. Bất biến

1. Request là một hàm của state, và chip cũng vẽ từ chính state đó. Không có chỗ nào gửi một giá trị mà chip không
   hiện.
2. `knowledge_mode` khác `latest` chỉ gửi khi chip của nó đang hiện. Bỏ chip thì câu sau là `latest`.
3. Lệnh `/` và chip `@` vẫn thành chữ trong câu hỏi, không thành trường request mới (ui.md §5.2).
4. Không có quyền mới: chế độ đọc dữ liệu chỉ đổi cách agent đọc dữ liệu người hỏi vốn đã được đọc (bất biến 13, 4
   point-in-time).

## 6. Kiểm thử

- `composerState`, test thuần:
  - mỗi action cho đúng state;
  - state ra đúng body: depth; mode và mốc; lệnh ghép vào chữ; pins ghép vào chữ;
  - `/report` luôn là Kỹ;
  - "Dạng câu trả lời" hết sau một câu, các chip khác ở lại;
  - bỏ chip "Như tại" thì câu sau là `latest`.
- `ComposerMenu`:
  - mở bằng chuột và bằng bàn phím;
  - mục con hiện đủ mục;
  - "Như tại" không cho chọn mốc sau bây giờ;
  - chọn xong thì con trỏ về ô hỏi.
- `ChatComposer`, `AskDataPage` (MSW, request thật):
  - `POST /v1/questions` mang `answer_depth`, `knowledge_mode`, `knowledge_at` đúng chip;
  - gõ `/` và `@` vẫn chạy như cũ (các test hiện có giữ nguyên).
- `UserMessage`, `Thread`:
  - nhãn hiện cho lượt mới;
  - nhãn hiện khi mở lại hội thoại, từ mock của `GET /v1/conversations/{id}`.
- api (`tests/integration/api/`): `GET /v1/conversations/{id}` trả ba trường đúng giá trị đã hỏi.
- Gate:
  - `make frontend-lint`, `make frontend-test`, `make deadcode`;
  - `make lint`, `make type-v3`;
  - test api của hội thoại;
  - `make api-types` không còn diff.

## 7. Xoá

- Khối `Segmented` "Độ sâu câu trả lời" và các `useState` rời của `ChatComposer`.
- Cách ghép chip và lệnh viết tay trong `submit`: chuyển vào `composerState`.

Ước lượng: thêm khoảng 300 dòng code (menu 130, reducer 80, nhãn 30, api 15, nối 45), bớt khoảng 60. Tổng cộng thêm
khoảng 240 dòng, chưa tính test.

## 8. Cần owner quyết

1. **Chuyển Nhanh/Kỹ vào menu "+"?**
   - Đề xuất: có. Ô hỏi gọn một hàng, giống "Deep research" của ChatGPT. Khi bật, chip "Kỹ" cho thấy đang bật.
   - Cách khác: giữ `Segmented` như hôm nay, menu không có mục này.
2. **Cách đọc dữ liệu giữ bao lâu?**
   - Đề xuất: giữ tới khi người hỏi bỏ chip, như Kỹ. Hỏi "như đã biết tại" thường là vài câu liên tiếp.
   - Cách khác: chỉ cho một câu, như lệnh `/`.
3. **Đính kèm tệp:** đề xuất không có trong dự án này (xem §2 Không làm). Nếu anh muốn có ngay, cần một spec riêng
   cho tài liệu tạm của hội thoại: lưu ở đâu, ai đọc được, giữ bao lâu, agent tìm trong đó thế nào.

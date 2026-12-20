# AE-26: nút Nhanh/Kỹ tới được worker

Trạng thái: chờ duyệt

Ngày 20/12/2026. Lỗi BACKLOG AE-26.

## 1. Hiện trạng (đo trên main, 20/12)

- **Frontend đã gửi đúng.**
  - `ChatComposer` có nút chọn "Nhanh" (`fast`, mặc định) hoặc "Kỹ" (`careful`).
  - `useQuestionStream` giữ lựa chọn cả với câu đang chờ trong hàng đợi.
  - `lib/v1/questions.ts` gửi lựa chọn trong trường `answer_depth` của `POST /v1/questions`.
- **api nhận rồi bỏ.**
  - `QuestionCreate.answer_depth` (`qa/schemas.py:51`) có kiểm giá trị.
  - Route (`qa/routes.py:222`) không truyền trường này vào `insert_question`.
  - `qa.question` không có cột để lưu nó.
  - Payload của `question.received` cũng không mang nó.
- **Worker đã có chế độ sâu, nhưng không ai bật được từ màn hình.**
  - `deep_skill.requested(payload, purpose)` bật chế độ sâu khi payload có `depth` hoặc `mode` bằng `deep`, hoặc
    khi `purpose` chứa chữ `deep`.
  - Bật thì `turn_mode` gắn nhãn `DEEP`.
  - `prepare.py:231` đặt `s.deep`. Với `s.deep`, planner nạp phương pháp phân tích sâu (`deep_skill.METHODOLOGY`) và
    dùng ngân sách `deep`: 400k token, 1200 giây, 24 bước, thay cho 200k, 600 giây, 16 bước.
  - Không có producer nào gửi `depth` hoặc `mode`. Chỉ test làm việc đó.
  - Cách bật qua `purpose` thì vô tình: một mục đích khai báo như "deep dive vào chi phí" sẽ bật chế độ sâu.
- **Sửa kế hoạch làm mất chế độ.** `plan.edited` (`qa/routes.py:601`) chạy lại lượt hỏi với payload riêng của nó.
  Nếu chế độ chỉ nằm trong payload của `question.received`, lượt chạy lại sẽ thành Nhanh.

## 2. Thiết kế

**Mẫu:** chế độ là một thuộc tính của câu hỏi, ghi cùng câu hỏi. Mọi nơi chạy lượt đó đều đọc nó từ một chỗ là
`qa.question`, kể cả `question.received`, `plan.edited` và replay.

- **DB:** thêm cột `qa.question.answer_depth`:
  - kiểu `text NOT NULL DEFAULT 'fast'`;
  - `CHECK (answer_depth IN ('fast','careful'))`;
  - comment "Nhanh hoặc Kỹ, người hỏi chọn".

  Câu hỏi cũ nhận `fast` từ giá trị mặc định. Đây là migration `v3_0095`, vì nhánh quick-feedback đã giữ `v3_0094`.
  Ai merge sau thì đổi số.
- **api:**
  - `insert_question(..., answer_depth="fast")` ghi cột này, và route truyền `body.answer_depth` vào;
  - MCP (`qa/public.py`) không gửi gì nên dùng mặc định;
  - `QuestionView` trả thêm `answer_depth`, để một cuộc trò chuyện mở lại biết lượt nào chạy Kỹ;
  - sinh lại `make api-types`.
- **worker:**
  - `deep_skill.requested(question)` chỉ còn là `question.answer_depth == "careful"`;
  - `turn_mode` và `prepare` gọi hàm này với câu hỏi đã nạp;
  - bỏ hai cách bật cũ: `depth`/`mode` trong payload (không ai gửi), và chữ `deep` trong `purpose` (bật nhầm).

  Lượt từ `plan.edited` đọc cùng câu hỏi nên giữ được chế độ Kỹ.
- **Tên:** giữ tên `careful` ở api và DB như frontend đang dùng. Worker gọi chế độ này là `deep` (nhãn `DEEP`, ngân sách
  `deep`), vì đó là tên cách chạy chứ không phải tên lựa chọn của người hỏi. `requested` là chỗ duy nhất ánh xạ hai tên.

Không đổi giao diện: nút đã có và đã gửi đúng.

## 3. File

- **Sửa tay bốn file sinh ra**, theo tiền lệ của v3_0089. Lý do: bộ sinh đang lệch nguồn (PL-36), sinh lại toàn bộ
  sẽ mất cột khác.
  - `backend/schema/csdl/source/tab3b.md`
  - `backend/schema/csdl/definitions.json`
  - `backend/alembic/sql/dataagent.sql`
  - `backend/libs/dataagent_db/models/qa.py`
- `backend/alembic/versions/v3_0095_question_answer_depth.py`: `ADD COLUMN … DEFAULT 'fast'`, CHECK và comment;
  downgrade xoá cột.
- api:
  - `api/modules/qa/questions.py`: tham số mới;
  - `api/modules/qa/routes.py`: truyền tham số;
  - `api/modules/qa/schemas.py`: `QuestionView.answer_depth`.
- `frontend/src/lib/v1/openapi.json`, `schema.ts`: sinh lại bằng `make api-types`.
- worker:
  - `worker_agent/agentic/deep_skill.py`: `requested(question)`, sửa docstring và dòng `whenToUse`;
  - `worker_agent/turn_mode.py` và `worker_agent/agentic/turn/prepare.py`: gọi theo cách mới.
- test: xem §5.
- docs:
  - `docs/design/agent.md` §1.2: dòng `DEEP` thành "người hỏi chọn Kỹ (`qa.question.answer_depth = careful`)";
  - `docs/design/ui.md` §5.2: "gửi là `answer_depth`, lưu trên câu hỏi; Kỹ chạy chế độ `DEEP`";
  - `docs/design/database.md`, nếu nó liệt kê cột của `qa.question`;
  - `docs/PRODUCT.md` F3: `depth=deep` thành "chế độ Kỹ";
  - xoá dòng AE-26 trong BACKLOG.

Ước lượng: khoảng 25 dòng mã mới, khoảng 10 dòng bỏ (hai cách bật cũ và test của chúng), cộng migration và test.

## 4. Bất biến

- **Một nguồn cho chế độ:** worker chỉ đọc `qa.question.answer_depth`, không đọc payload hay `purpose`.
- **Mặc định là Nhanh:** câu hỏi cũ, câu hỏi qua MCP và câu hỏi không chọn đều chạy như hôm nay.
- **Sửa kế hoạch giữ chế độ:** lượt chạy lại sau `plan.edited` có cùng chế độ với câu gốc.
- **Chế độ Kỹ không nới các chốt** (§1.1 của agent.md): quyền, cổng trước khi trình bày, nhãn tin cậy và DAG kiểm tĩnh
  không đổi. Chỉ phương pháp trong prompt và ngân sách lớn hơn.

## 5. Kiểm thử

- **migrate** (`tests/integration/migrate/`):
  - cột có giá trị mặc định `fast`;
  - CHECK từ chối `deep`;
  - `test_alembic`: upgrade và downgrade qua `v3_0095`.
- **api** (`tests/integration/api/`, cạnh test của `POST /v1/questions`):
  - `answer_depth: careful` được ghi trên `qa.question` và trả lại trong `GET /v1/questions/{id}`;
  - không gửi thì là `fast`;
  - giá trị lạ trả 422.
- **worker unit:**
  - `test_deep_skill.py`: `requested` đúng với `careful`, sai với `fast`, và không còn bật theo `purpose` hay
    payload;
  - `test_turn_mode.py`: câu hỏi `careful` cho nhãn `DEEP`.
- **worker integration** (cạnh test của `prepare` hoặc lượt `plan.edited`): câu hỏi `careful` cho `s.deep` và ngân
  sách `deep`; lượt `plan.edited` của câu đó vẫn `deep`.
- **Cổng:**
  - `make lint`, `make type-v3`, `make frontend-lint` (sau `make api-types`);
  - `make test-related`;
  - design checklist.
- **Sau deploy:** hỏi cùng một câu ở chế độ Nhanh và Kỹ trên DS-AW, xem `path` của lượt (`agentic` và
  `agentic_deep`) và số bước.

## 6. Xoá gì

- Cách bật chế độ sâu qua `depth`/`mode` trong payload, và qua chữ `deep` trong `purpose`, cùng các ca test của chúng.
- Dòng AE-26 trong BACKLOG.

## 7. Cần anh quyết

1. **Bỏ cách bật qua `purpose`.** Tôi đề xuất bỏ, vì nó bật nhầm khi mục đích khai báo có chữ "deep". Nếu anh muốn giữ
   một cách bật chế độ sâu không qua màn hình (API, MCP), thì MCP có thể nhận `answer_depth` như route web.
2. **Ngoài phạm vi, chỉ ghi lại:** `audience` cũng chỉ nằm trong payload của `question.received`. Vì vậy lượt
   `plan.edited` của một người có vai executive chạy với audience mặc định là `analyst`. Hai vai có cùng ngân sách,
   nhưng khác số vòng hỏi lại (agent.md §14). Có thể sửa cùng cách (đọc từ người hỏi khi chạy lượt) trong một việc
   riêng.

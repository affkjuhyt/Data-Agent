# Phản hồi nhanh trên câu trả lời, nối tới bộ eval

Trạng thái: đã duyệt 20/12/2026 (câu hỏi §8 đã trả lời)

Ngày 20/12/2026. Dự án 2 trong 5 dự án cải tiến màn phân tích, lấy ý từ DB-GPT, Databricks, ChatGPT và
ClickHouse Agent (dự án 1 là lịch sử chat, D100). Thay [D65](../DECISIONS.md) "Không có nút thích/không thích".

## 1. Hiện trạng (đo trên main 4d7c17a7, 20/12)

Server đã có gần đủ một vòng phản hồi, nhưng giao diện chỉ dùng một phần, và bước cuối không chạy.

**Người hỏi**

- `TurnFooter` có "Báo sai". Nút này mở `ReportDialog`, gồm bốn lựa chọn "Sai ở đâu?", ô "Con số hoặc cách hiểu
  đúng" và ô đánh dấu "Gửi người phụ trách dữ liệu xem".
- `POST /v1/answers/{id}/feedback` nhận `rating` là up, down hoặc wrong, kèm `error_kind`, `expected_value` và
  `comment`. Màn hình chỉ gửi down hoặc wrong, và không gửi `comment`.
- Không có nút 👍 hay 👎. Chú thích trong `TurnFooter.tsx` ghi "nothing on the server would keep it", nhưng điều này
  không còn đúng:
  - server lưu `up`;
  - nếu câu trả lời đến từ SQL khám phá, server phát `feedback.liked`, và `worker_agent/liked.py` biến nó thành
    một truy vấn mẫu nháp để steward duyệt.
- Câu trả lời không cho biết người hỏi đã đánh giá gì. Trạng thái "đã báo" chỉ nằm trong state của `AskDataPage`
  (`reported`), nên tải lại trang là mất.

**Server**

- Có hai cách mở yêu cầu duyệt `data_review` trong hộp duyệt (`_review_request`):
  - người hỏi gửi `wrong`;
  - 3 người khác nhau gửi `down` trong 7 ngày (`review.py`).
- Yêu cầu giao cho steward. Nếu steward không đọc được hết dữ liệu thì giao lên `admin_data`. Người báo không bao
  giờ tự duyệt báo cáo của mình.
- `qa.feedback` không có ràng buộc unique. Mỗi lần bấm là một dòng mới. Khi đếm lượt 👎 để mở duyệt, server đếm
  mọi người từng bấm down, kể cả người đã đổi sang up.

**Người duyệt**

- Yêu cầu `data_review` của phản hồi không có `subject_kind`, nên chỉ hiện ở chuông và Trang chủ. Thẻ của nó là
  thẻ "review" chung.
- Không màn nào gọi `PATCH /v1/feedback/{id}` hay `POST /v1/feedback/{id}:to-eval`.
- Duyệt trong hộp duyệt đi qua `hitl.resolved` tới `worker_agent/feedback_reviews.py`. Bước này xác nhận hoặc từ
  chối, rồi báo cho người hỏi.
- Không có route liệt kê phản hồi của một Data Space.

**Bộ eval**

- `:to-eval` giữ trước một `eval_item_id` và phát `feedback.sent_to_eval`. **Không có consumer nào nhận sự kiện
  này**, nên mục eval không bao giờ được tạo. Test chỉ kiểm sự kiện đã nằm trong outbox.
- `eval.eval_item` đã có sẵn `origin = 'feedback'` và `origin_ref`.

## 2. Mục tiêu

1. Mọi câu trả lời đã xong có 👍 và 👎 ngay dưới câu trả lời, bấm một lần là xong. Nút đã bấm được tô đậm,
   và vẫn đậm sau khi tải lại trang.
2. Bấm 👎 mở một ô nhỏ ngay tại chỗ:
   - các chip lý do;
   - ô ghi chú (không bắt buộc);
   - ô "Con số hoặc cách hiểu đúng" (không bắt buộc);
   - ô đánh dấu "Gửi người phụ trách xem".
   Ô này thay `ReportDialog` và nút "Báo sai".
3. Người duyệt có một chỗ xem mọi phản hồi của Data Space: đếm 👍/👎, lọc theo lý do và trạng thái, đọc câu hỏi
   và câu trả lời. Từ đó họ chọn Xác nhận, Từ chối (có lý do), hoặc Xác nhận và thêm vào bộ eval.
4. Câu đã thêm vào bộ eval thật sự thành một mục của bộ đó, `origin = feedback`. Lượt `make agent-eval` hoặc lượt
   eval kế tiếp chấm được nó.
5. Mỗi người chỉ có một đánh giá hiện hành cho mỗi câu trả lời. Đổi ý thì đánh giá mới thay đánh giá cũ, và lượt
   đếm 3 👎 chỉ tính người có đánh giá hiện hành là 👎.

**Ngoài phạm vi**

- Bỏ đánh giá về trống. ChatGPT cho bấm lại để bỏ, ở đây không: bấm lại chỉ đổi đánh giá.
- Phản hồi trên từng bước của agent.
- Phản hồi trên Phiên làm việc.
- Tự sinh đáp án cho mục eval. Người duyệt nhập hoặc xác nhận đáp án. Bất biến 5: máy đề xuất, người quyết.
- Đổi ngưỡng 3 người trong 7 ngày.

## 3. Thiết kế

Mẫu dùng:

- **Outbox và consumer** (ADR-06) cho bước tạo mục eval, giống `feedback.liked`.
- **Popover tại chỗ** thay dialog. Chỉ có ≤ 4 trường, theo ui §4.3.
- **Mẫu A, danh mục quản lý** cho màn phản hồi của người duyệt.

### 3.1 Người hỏi: `TurnFeedback` trong `TurnFooter`

- Hai nút 👍 (`thumbs-up`) và 👎 (`thumbs-down`) đứng trước "Sao chép". "Báo sai" bỏ đi.
- 👍 gửi ngay `rating: up`. Nút đậm lên và hiện toast nhỏ "Cảm ơn phản hồi".
- 👎 mở popover gắn vào nút:
  - các chip "Sai ở đâu?":
    - Hiểu sai câu hỏi (`wrong_scope`)
    - Sai chỉ số (`wrong_metric`)
    - Sai kỳ (`wrong_period`)
    - Sai con số (`wrong_number`)
    - Sai tài liệu (`wrong_document`)
    - Khác (`other`)

    Đây là đúng sáu giá trị `error_kind` mà cột đang cho phép. Bốn lựa chọn cũ của `ReportDialog` nằm cả trong số
    này.
  - ô "Ghi chú" (`comment`);
  - ô "Con số hoặc cách hiểu đúng" (`expected_value`);
  - ô đánh dấu "Gửi người phụ trách dữ liệu xem; nếu đúng, thêm vào bộ câu hỏi chuẩn". Có đánh dấu thì gửi
    `rating: wrong`, khi đó chip là bắt buộc như route đang đòi. Không đánh dấu thì gửi `down`.
- Bấm 👎 là ghi ngay `down` không lý do, như ChatGPT, rồi mở popover. "Gửi" ghi thêm lý do: `down` kèm lý do (thay
  dòng vừa ghi) hoặc `wrong` khi có đánh dấu. Đóng popover mà không gửi thì giữ `down` không lý do.
- Đã gửi `wrong` thì hàng tin cậy hiện "Đang kiểm tra" như hiện nay (`under_review`). Hai nút vẫn bấm được, nhưng
  báo sai đã gửi là một việc có chủ ý: nó ở lại chờ người duyệt, không bị 👍/👎 sau thay thế (§3.2).
- Đánh giá của mình đọc từ server (§3.2), không giữ trong state của trang.

### 3.2 API

- `AnswerView` (và lượt trong `ConversationDetail`) có thêm `my_feedback: {rating, error_kind, status} | null`:
  dòng mới nhất của người đang đọc cho câu trả lời đó.
- `POST /v1/answers/{id}/feedback` giữ hình dạng cũ. Một đánh giá `up` hoặc `down` mới thay đánh giá `up`/`down`
  chưa có người quyết của cùng người cho câu trả lời đó: dòng cũ chuyển sang `superseded`, giá trị mới của
  `status`. Dòng `wrong` và dòng đã có người quyết không bao giờ bị thay. Inbox không có đường để một module rút
  yêu cầu đã mở, và một báo sai là việc có chủ ý, nên nó ở lại cho người duyệt.

  Có migration thêm `superseded` vào CHECK của `status`, và partial unique index
  `(answer_id, user_id) WHERE rating IN ('up','down') AND status <> 'superseded' AND decided_at IS NULL`.
- Lượt đếm 3 👎 và `review.under_review` bỏ qua dòng `superseded`. Hiện `under_review` coi mọi trạng thái khác
  open/in_review là "đã quyết", nên phải sửa cùng lúc.
- `my_feedback` là dòng mới nhất của người đọc, kể cả `wrong`.
- Route mới `GET /v1/feedback`:
  - tham số lọc: `rating`, `status`, `error_kind`, `from`, `to`;
  - keyset, mới nhất trước;
  - trả các dòng của Data Space hiện hành mà người gọi được xem: chỉ người giữ quyền duyệt `data_review` của
    Data Space, cùng năng lực mà A2 ghi cho `reviewFeedback`;
  - mỗi dòng có câu hỏi (text) và tóm tắt câu trả lời. Việc đọc câu trả lời vẫn theo quyền của người đọc (bất
    biến 13). Câu trả lời có số mà người đọc bị che thì không đưa số vào tóm tắt;
  - kèm số đếm 👍/👎/sai trong khoảng thời gian lọc (`counts`).
- `POST /v1/feedback/{id}:to-eval` nhận thêm:
  - `expected`: đáp án người duyệt xác nhận, dạng `expected` của `eval_item`. Mặc định lấy `expected_value` của
    người báo nếu có;
  - `expected_action`: mặc định `answer`.

  Chỉ nhận dòng `confirmed`, như hiện nay.
- Yêu cầu `data_review` của phản hồi ghi `subject = ('feedback', <id phản hồi>)`. Việc này thêm `feedback` vào
  `libs/contracts/hitl_subject.py` và vào CHECK `hitl_request_subject_kind_check` (cùng migration), và
  `SUBJECT_PAGE` trỏ `feedback` tới màn §3.3 với id của phản hồi.

### 3.3 Người duyệt: màn "Phản hồi" của Data Space

- Trang "Phản hồi câu trả lời" (`FEEDBACK`) ở khu Dữ liệu, cửa vào cạnh "Error Book" và "Đánh giá lớp ngữ cảnh"
  (`DOOR_LINKS.data.METRIC_CATALOG`). Trang "Agent Review" (`EvaluatePage`) nói về triển khai agent, không phải
  bộ eval của Data Space, nên không đặt ở đó. `/data/feedback/<id>` mở thẳng panel của một phản hồi. Mẫu A:
  - thanh số đếm 👍 / 👎 / Báo sai trong 30 ngày;
  - bộ lọc theo đánh giá, lý do, trạng thái và kỳ;
  - bảng: thời điểm, câu hỏi, đánh giá, lý do, người gửi, trạng thái;
  - bấm một hàng mở panel bên phải.
- Panel bên phải có:
  - câu hỏi và câu trả lời, với link tới biên nhận;
  - lý do, ghi chú và "con số đúng" của người báo;
  - các nút Từ chối (bắt buộc lý do), Xác nhận, và Xác nhận và thêm vào bộ eval.

  Nút cuối mở form ≤ 4 trường: bộ eval của Data Space (chọn trong các bộ đang mở), đáp án, hành động đúng, ghi
  chú. Nó gọi PATCH rồi `:to-eval`.
- Khối "Việc chờ bạn ở đây" (D99) hiện các yêu cầu `data_review` đang mở của phản hồi đang xem, ở đầu panel. Quyết trong `RequestDrawer`
  vẫn đi đường `hitl.resolved` như cũ. Hai đường cho cùng một kết quả và không quyết hai lần, vì
  `feedback_reviews.py` đã bỏ qua dòng đã có người quyết.
- Chỉ người giữ năng lực `approve` (như `PATCH /v1/feedback/{id}`) thấy cửa vào và trang này. Người khác nhận
  `AccessDenied`.

### 3.4 Vào bộ eval: consumer `feedback.sent_to_eval`

- Thêm `worker_agent/feedback_to_eval.py`, chạy với role `svc_eval`, giống `eval_runs.py`. Nó tạo
  `eval.eval_item` với:
  - id đã giữ trước ở `:to-eval` (BR-83);
  - `origin = 'feedback'`, `origin_ref` là id phản hồi;
  - `input`: câu hỏi, cùng các lượt trước của hội thoại làm lịch sử, như golden case `aw` đã làm;
  - `expected`, `expected_action` lấy từ sự kiện;
  - `status = 'active'`, nên lượt eval kế tiếp chấm nó ngay (owner, 20/12). `verification_status` để `draft`:
    `human_verified` nghĩa là hai người giải mù khớp nhau, ở đây chỉ một người xác nhận;
  - `input` qua `pii.mask_deep` (BR-74).
- Consumer chạy lặp lại không sao (idempotent): id đã có thì bỏ qua. Bộ eval đã đóng thì ghi lỗi vào DLQ như các
  consumer khác.
- Sau đó lượt eval kế tiếp của bộ chấm mục này. Mục này có thêm kiểu kết quả "từ phản hồi" khi lọc mục của bộ eval
  (cột `origin` đã có).

## 4. Tệp

| Tệp | Đổi gì |
| --- | --- |
| `backend/alembic/versions/v3_00NN_feedback_superseded.py` | `superseded`, partial unique index, subject `feedback`. Số migration lấy lúc merge |
| `backend/schema/csdl/*`, `dataagent.sql`, `models/qa.py` | cùng thay đổi, sửa tay như D100 (generator đang lệch) |
| `services/api/modules/qa/routes.py`, `schemas.py`, `review.py` | `my_feedback`, thay dòng cũ, đếm 👎, `GET /v1/feedback`, `:to-eval` thêm trường, `subject_kind` |
| `services/api/catalogue/source/tab4.md`, `a2_endpoints.json`, `a3_contract.json` | route mới |
| `services/worker_agent/feedback_to_eval.py` (mới), `events.py` | consumer |
| `frontend/src/features/ask/chat/TurnFeedback.tsx` (mới), `TurnFooter.tsx`, `AskDataPage.tsx` | nút và popover; bỏ state `reported` |
| `frontend/src/features/ask/components/ReportDialog.tsx`, `lib/v1/answerReports.ts` | xoá, thay bằng `lib/v1/feedback.ts` |
| `frontend/src/features/feedback/FeedbackPage.tsx` (mới), `routes.tsx`, `constants.ts`, `inbox/subjectRoute.ts` | màn người duyệt |
| `docs/design/ui.md` §5.1, `docs/design/evaluation.md`, `docs/DECISIONS.md` (D101 thay D65), `docs/design/checklist/status.tsv` | tài liệu |

Ước lượng:
- backend +250 dòng;
- frontend: +300 dòng mới, −180 dòng xoá (`ReportDialog`, `answerReports`, state `reported`).

## 5. Bất biến

- **Bất biến 5:** phản hồi không bao giờ tự đổi số, chỉ số hay bộ eval. Mục eval chỉ được tạo sau khi một người
  khác người báo đã Xác nhận và chọn thêm.
- **BR-62:** người báo không duyệt báo cáo của mình. Panel ẩn nút quyết với phản hồi của chính mình, và server
  vẫn từ chối như cũ.
- **Bất biến 13:** `GET /v1/feedback` và panel đọc câu trả lời theo quyền của người đọc. Không có số mà người đọc
  bị che.
- **D100:** xoá hội thoại không xoá phản hồi. Phản hồi của hội thoại đã xoá vẫn nằm trong danh sách, ghi "(hội
  thoại đã xoá)".
- Phản hồi đã có người quyết không bao giờ bị thay thế hay đổi trạng thái vì người báo đổi ý.

## 6. Kiểm thử

**Integration api (`tests/integration/api/test_qa_answers.py`, `test_feedback.py` mới)**

- 👍 rồi 👎: dòng cũ thành `superseded`, `my_feedback` là down.
- Ba người 👎, một người đổi sang 👍: không mở duyệt. Người thứ ba đúng ngưỡng mở đúng một yêu cầu.
- `wrong` rồi đổi sang 👍 khi chưa ai quyết: yêu cầu duyệt bị đóng.
- Phản hồi đã confirmed rồi người báo đổi ý: dòng cũ giữ nguyên.
- `GET /v1/feedback`:
  - lọc và keyset;
  - `counts` đúng;
  - người không có quyền nhận 403;
  - Data Space khác không lộ dòng nào;
  - câu trả lời bị che không lộ số.
- `:to-eval`: nhận `expected` và `expected_action`, mặc định đúng. Dòng chưa confirmed nhận 409.

**Unit worker-agent (`tests/unit/worker_agent/test_feedback_to_eval.py`)**

- Tạo mục với id đã giữ, `origin` và `input` có lịch sử.
- Chạy lại không tạo mục thứ hai.
- Bộ eval đã đóng thì vào DLQ.

**Migrate:** CHECK mới, unique index; downgrade đưa `superseded` về `open`.

**Vitest**

- `TurnFeedback`: 👍 đậm và gửi `up`.
- 👎 rồi đóng popover thì gửi `down`.
- Gửi có đánh dấu thì gửi `wrong` kèm chip, và thiếu chip thì không gửi được.
- Tải lại vẫn thấy nút đậm, vì đọc từ `my_feedback`.
- `FeedbackPage`:
  - lọc;
  - Từ chối không lý do thì không gửi;
  - "Xác nhận và thêm vào bộ eval" gọi PATCH rồi `:to-eval` với bộ eval đã chọn;
  - phản hồi của chính mình không có nút quyết.

**Thủ công:** sau khi deploy, 👎 một câu DS-AW kèm "Gửi người phụ trách", duyệt bằng tài khoản steward, thêm vào
bộ "Câu hỏi AdventureWorks", rồi `make agent-eval --limit` thấy mục mới được chấm.

## 7. Xoá

- `ReportDialog.tsx`, `lib/v1/answerReports.ts` và test của chúng.
- State `reported` cùng `onReported` trong `AskDataPage`.
- Chú thích sai trong `TurnFooter.tsx`.
- Dòng "Không có nút thích (D65)" ở ui §5.1. D65 chuyển sang "thay bởi D101".

## 8. Quyết định của owner (20/12)

1. Chỉ người duyệt xem trang Phản hồi.
2. Mục eval từ phản hồi được chấm ngay.
3. 👍 chỉ được lưu và đếm. 👍 trên câu trả lời từ SQL khám phá vẫn thành truy vấn mẫu nháp như hiện nay.

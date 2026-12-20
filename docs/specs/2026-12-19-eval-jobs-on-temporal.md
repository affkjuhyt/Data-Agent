# Eval dài chạy trên Temporal, không trong vòng outbox

Trạng thái: chờ duyệt

Ngày 19/12/2026. Theo sau phần C của [wire-into-agent](2026-12-19-wire-into-agent.md): từ khi bằng chứng của
đề xuất đi qua agent, một lượt eval dài hàng giờ.

## 1. Hiện trạng (đo trên main, 19/12)

- worker-agent có **một** vòng outbox tuần tự (`main.run`: `for source in claimed_from: await run_once(...)`),
  chạy **1 replica** (`deploy/k8s/{dev,production}/service/worker-agent.yaml`). Handler chạy trong transaction
  claim, transaction này giữ `FOR UPDATE SKIP LOCKED` trên dòng outbox (`events.py:69`).
- Có năm chỗ chạy cả một eval set **ngay trong handler**:

  | Sự kiện | Handler | Chạy | Việc sau khi chạy |
  | --- | --- | --- | --- |
  | `eval_run.requested` (đêm, bấm tay, skill) | `eval_runs.run_eval` | vòng item riêng | ghi kết quả, `eval.metric_recorded`, báo người |
  | `agent_config.eval_requested` | `agent_evals` → `run_eval` | như trên | cổng phiên bản (BR-175), báo chủ agent |
  | synonym, relationship chờ duyệt | `semantic_review.evaluate_overlay` → `evaluation.run_set` | vòng item thứ hai | mở proposal, kèm `impact` |
  | `metric_version` gửi xem trước | `metric_changes` → `evaluate_overlay` | như trên | mở proposal `metric_change`, kèm `eval` |
  | data product gửi duyệt | `reviews.product_submitted` → `run_set` | như trên | mở proposal hoặc dừng dưới ngưỡng |

- Mỗi item là một lượt agent. DS-AW có 61 item, mất khoảng 3,5 giờ; một đề xuất có thể gấp đôi vì item tụt được
  hỏi lại. Trong thời gian đó các việc sau **chờ cả**: câu hỏi của người dùng, agent run, cảnh báo, ingest
  event, đề xuất khác.
- `run_eval` giữ `FOR UPDATE` trên `eval.eval_run` suốt vòng. `run_set` chỉ ghi `eval_result` một lần ở cuối, nên
  worker chết giữa chừng là mất hết kết quả đã có.
- Hai vòng item (`run_eval` 529 dòng và `evaluation.run_set` 194 dòng) làm cùng một việc: chọn người hỏi, hỏi
  qua agent, chấm điểm, so với baseline. Chúng chỉ khác ở luật hỏi lại item tụt và ở `overlay`.
- Temporal đã chạy trong cùng process: `schedules/clock.serve` có Worker trên task queue `schedules`, chạy
  trong cùng event loop với vòng outbox (`asyncio.create_task`).

## 2. Mục tiêu

1. Không eval nào chạy trong handler outbox. Handler chỉ tạo lượt eval và khởi chạy job, xong trong vài giây.
2. Eval chạy tiếp được sau khi worker khởi động lại: mỗi item ghi kết quả ngay khi xong, item đã chấm không bị
   hỏi lại.
3. Một vòng item duy nhất cho cả năm loại lượt.
4. Hành vi người dùng thấy không đổi, chỉ khác là các việc khác không còn phải chờ. Proposal vẫn mở khi đã có
   bằng chứng, cổng phiên bản vẫn như cũ.

## 3. Thiết kế

Mẫu:
- **Transactional outbox → durable execution:** handler outbox khởi chạy một Temporal workflow.
- **Process manager bằng sự kiện:** workflow xong thì phát `eval_run.completed`, và chủ của từng loại lượt xử
  lý tiếp.
- **Port/adapter cho bộ khởi chạy:** adapter Temporal cho production, adapter inline cho test và cho môi trường
  không có Temporal.

### 3.1 Workflow

`eval_jobs/workflow.py` chỉ import SDK, giống `schedules/workflow.py`, vì Temporal replay workflow trong
sandbox:

```
EvalRun(run_id, org_id):
  items = activity eval_items(run_id)              # item active chưa có eval_result trong lượt này
  for item in items (song song tối đa EVAL_ITEM_CONCURRENCY, mặc định 1):
      activity eval_item(run_id, item_id)          # hỏi, chấm, ghi một eval_result, commit
  activity eval_finish(run_id)                     # đếm, chốt lượt, phát sự kiện
```

- Mỗi activity `eval_item` có `start_to_close` 20 phút, thử lại 3 lần với backoff. Lỗi model hoặc nguồn
  (`ModelUnavailable`) thì thử lại; lỗi chấm điểm thì không.
- Workflow có `execution_timeout` 24 giờ. Workflow id là `eval-run-{run_id}`, với
  `ALLOW_DUPLICATE_FAILED_ONLY`: một sự kiện bị giao lại thấy workflow đã có thì không làm gì.

### 3.2 Một vòng item (`eval_jobs/scoring.py`)

`score_item(run, item)` gom phần chung của `run_eval` và `run_set`:

- **Chọn người hỏi:**
  - lượt đêm hỏi bằng tác giả của item, và chỉ khi tác giả còn active;
  - lượt có người yêu cầu hỏi bằng người đó;
  - lượt của phiên bản agent hỏi bằng tài khoản của agent.
- **Payload:** `eval_run_id`, `remember: False`, `data_scope` (của phiên bản agent), `overlay` (của đề xuất).
  Mọi thứ này lưu trên `eval_run` (§3.5), không truyền qua workflow.
- **Luật hỏi lại:** item đạt ở baseline mà trượt ở lượt này thì được hỏi lại một lần.
- **Ghi kết quả:** một dòng `eval_result` cho mỗi `(eval_run_id, eval_item_id)`. Index unique bảo đảm việc ghi
  là idempotent.

`eval_finish` đếm từ các dòng `eval_result`, không đếm trong bộ nhớ. Nó ghi `item_count`, `passed`, `failed`,
`correct_refusals`, `pass_rate`, `regressions` và `status=completed`, rồi trong **cùng transaction** ghi vào
outbox của `eval`:
- `eval.metric_recorded`, như hiện nay;
- `eval_run.completed {run_id, trigger, trigger_ref, subject_version}`.

### 3.3 Khởi chạy (`eval_jobs/launch.py`)

- `launch(run_id)`: khi có `TEMPORAL_ADDRESS`, khởi chạy workflow trên task queue `evals`.
- Khi không đặt `TEMPORAL_ADDRESS` (unit/integration test, máy dev), chạy ba bước ngay tại chỗ.
- Khi Temporal được cấu hình mà không trả lời, handler lỗi và outbox thử lại như mọi handler khác. Không rơi về
  chạy inline, vì như thế lại chặn vòng outbox.
- `clock.serve` thêm một `Worker` thứ hai trên task queue `evals`, với `max_concurrent_activities=EVAL_ACTIVITIES`
  (mặc định 2). Nó chạy trong cùng process và event loop. Lời gọi model là I/O được await, nên vòng outbox vẫn
  chạy trong lúc eval chờ model.

### 3.4 Tách handler: trước và sau

Mỗi handler hiện có tách làm hai:

| Trước (giữ nguyên sự kiện) | Sau (`eval_run.completed`, theo `subject_version`) |
| --- | --- |
| `eval_run.requested`: kiểm lượt rồi `launch` | `eval_runs.completed`: báo người như hiện nay |
| `agent_config.eval_requested`: tạo lượt với `data_scope`, rồi `launch` | `agent_evals.completed`: cổng BR-175, báo chủ agent |
| synonym / relationship: kiểm, `start_run` với overlay, rồi `launch` | `semantic_review.completed`: `_open` proposal kèm `impact` đọc từ lượt |
| `metric_version`: xem trước số liệu, `start_run` với overlay, rồi `launch` | `metric_changes.completed`: mở proposal, `eval` đọc từ lượt |
| data product: dựng set, `start_run`, rồi `launch` | `reviews.completed`: so ngưỡng, mở proposal |

- Phần "sau" chỉ đọc lại từ DB những gì phần "trước" đã có: bản ghi synonym, version, product, cùng
  `preview` đã lưu.
- Phần xem trước số liệu của `metric_version` cũng chạy lâu (nó gọi compiler nhiều kỳ), nhưng là vài phút. Nó ở
  lại phần "trước" và được lưu lên `eval_run`, để phần "sau" ghép vào diff.

### 3.5 Dữ liệu

Migration mới thêm vào `eval.eval_run`:
- `ask_payload jsonb`: `overlay`, `data_scope`, người hỏi;
- `context jsonb`: phần "trước" cần chuyển sang phần "sau", ví dụ `preview` của metric version.

Thêm index unique `(eval_run_id, eval_item_id)` trên `eval.eval_result` nếu chưa có.

### 3.6 Bất biến

- Quyền vẫn được kiểm trước khi sinh (13): mỗi item là một lượt agent có `prepare`, như hiện nay.
- Người quyết vẫn là người (5): proposal chỉ mở sau `eval_run.completed`, và BR-28 vẫn chặn chấp nhận khi có
  regression.
- Outbox (ADR-06): `eval_run.completed` ghi trong transaction chốt lượt; không có publish trực tiếp nào.
- Không có lượt nào bị chạy hai lần: workflow id gắn với lượt, và kết quả gắn unique theo item.

## 4. File

- **Mới:**
  - `worker_agent/eval_jobs/{__init__,workflow,activities,scoring,launch}.py`;
  - migration `v3_00xx_eval_run_payload`.
- **Sửa:**
  - `eval_runs.py`: chỉ còn handler, `ask_and_score`, `_score` và phần báo người;
  - `agent_evals.py`, `semantic_review.py`, `metric_changes.py`, `reviews.py`: tách trước/sau;
  - `schedules/clock.py`: thêm worker `evals`;
  - `main.py`: đăng ký `eval_run.completed`;
  - `deploy/k8s/*/service/worker-agent.yaml`: env `EVAL_ACTIVITIES`, `EVAL_ITEM_CONCURRENCY`.
- **Xoá:**
  - `evaluation.run_set` cùng `Summary`;
  - vòng item trong `eval_runs.run_eval`;
  - `FOR UPDATE` trên `eval_run` suốt vòng.
- **Docs:**
  - `design/evaluation.md` §10: eval chạy trên Temporal, có thể chạy tiếp sau khi worker khởi động lại;
  - `ARCHITECTURE.md`: dòng Temporal, nay lo cả lịch lẫn eval;
  - `RUNBOOK.md`: xem hoặc huỷ một lượt eval trong Temporal UI.
- **Ước lượng:** `eval_runs.py` cộng `evaluation.py` hiện là 723 dòng. Sau thay đổi, `eval_jobs/` cộng phần
  còn lại vào khoảng 450 dòng, tức giảm chừng 35%. Chưa tới mức một nửa: phần tách trước/sau ở bốn handler
  thêm code.

## 5. Kế hoạch test

- **Unit:**
  - `score_item`: chọn người hỏi cho từng loại lượt; hỏi lại item tụt; idempotent khi gọi lại.
  - `eval_finish`: đếm từ `eval_result`, phát hai sự kiện.
  - Activity chạy qua `temporalio.testing.ActivityEnvironment`, không cần server.
- **Integration** (adapter inline):
  - giữ các test hiện có của `test_semantic_review`, `test_reviews`, `test_agent_evals`, `test_eval_runs`,
    `test_metric_changes`. Mỗi test chạy thêm `run_once` để xử lý `eval_run.completed` trước khi kiểm proposal;
  - thêm test: một lượt dừng sau 2 item rồi chạy lại thì chỉ hỏi các item còn lại.
- **Workflow:** dùng `WorkflowEnvironment.start_time_skipping()` nếu CI tải được test server của Temporal
  (cần kiểm trước). Nếu không, có một test e2e trên cluster dev: gửi một synonym, thấy câu hỏi khác vẫn được
  trả lời trong lúc eval chạy, rồi proposal mở khi eval xong.
- **Đo:** trên cluster, một đề xuất DS-AW chạy trong khi một câu hỏi được hỏi. Câu hỏi phải được trả lời trong
  thời gian bình thường, không phải chờ 3,5 giờ.

## 6. Cần anh quyết

1. **Luật hỏi lại item tụt:** chỉ cho lượt `proposal` (đúng quyết định 5) hay cho mọi lượt có baseline (đêm,
   phiên bản agent)? Đề xuất: **mọi lượt có baseline**. Turn của agent không tất định ở mọi loại lượt, và
   regression của cổng phiên bản cũng nên chịu cùng luật.
2. **Proposal mở lúc nào:** sau khi có bằng chứng (như nay, chỉ là chậm hơn), hay mở ngay với "đang đo" và
   khoá nút Chấp nhận cho tới khi xong? Đề xuất: **sau khi có bằng chứng** cho bản này, vì không đổi màn hình
   lẫn BR-28. Mở sớm là việc riêng cho UI.
3. **Một đề xuất mới thay đề xuất cũ** (ví dụ version 3 gửi khi version 2 đang đo): huỷ workflow cũ hay để nó
   chạy hết? Đề xuất: **để chạy hết** trong bản này. Huỷ cần một luật "đề xuất nào thay đề xuất nào" mà hiện
   chưa có.

## 7. Ngoài phạm vi

- **Agent run** (`runs.py`) cũng chạy inline, tối đa 30 phút (BR-170). ADR-37 đã đặt chúng lên Temporal; đây là
  việc riêng, vì run có bộ timer bền riêng (`not_before`) cần chuyển cùng.
- Tách eval ra một deployment riêng. Có task queue `evals` rồi thì tách chỉ là một manifest, khi nào cần thêm
  CPU hoặc bộ nhớ thì làm.
- Màn hình tiến độ của lượt eval (số item đã chấm trên tổng).

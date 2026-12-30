# Agent hỏi đáp

Agent trả lời mọi câu hỏi của màn Hỏi đáp. File này mô tả nó như mã đang chạy: một lượt đi qua những nút nào, planner
thấy gì, công cụ đọc dữ liệu thế nào, chốt nào giữ con số đúng, câu trả lời được lưu, gắn nhãn và phát ra sao. Mã ở
`backend/services/worker_agent/` (gọi tắt `wa/`). Bất biến của sản phẩm ở [PRODUCT](../PRODUCT.md); khối triển khai và
outbox ở [ARCHITECTURE](../ARCHITECTURE.md); màn hình ở [ui](ui.md).

## 1. Nguyên tắc

### 1.1 Agent quyết, mã giữ chốt

Mọi câu hỏi do agent trả lời. Planner (một model) quyết đọc câu hỏi thế nào, gọi công cụ nào, trả lời, hỏi lại hay từ
chối. Không luật nào đọc câu hỏi trước planner, và không có đường thứ hai trả lời thay khi agent không trả lời được.
Model không có hoặc không trả lời thì lượt là từ chối `TOOL_UNAVAILABLE` kèm "thử lại".

Mã chỉ giữ các chốt: quyền trước mọi thứ (§4); chính sách dòng, cột, mục đích và phạm vi trong executor và công cụ (§8.4);
SQL chỉ đọc trên bảng đã liên kết (§9.2); chỉ số đã chứng nhận đọc qua compiler; kế hoạch là DAG kiểm tĩnh trước khi chạy
(§6.2); số trong câu chữ truy được về dataset và câu nói nguyên nhân bị bỏ (§10.3); cổng trước khi trình bày và cổng chất
lượng dữ liệu (§10.1); nhãn tin cậy trên mọi câu trả lời (§11); ngân sách của lượt (§7.4).

### 1.2 Chế độ của lượt

`wa/turn_mode.py` không chọn đường. Nó gắn một nhãn đếm (`dataagent_ask_route_total{path,reason}`, `path` luôn `agentic`)
theo các cờ yêu cầu mang sẵn:

| Nhãn | Khi nào | Agent làm gì khác |
| --- | --- | --- |
| `AGENT` | câu hỏi thường | — |
| `DEEP` | người hỏi chọn Kỹ, hoặc hỏi bằng `/report` (`qa.question.answer_depth = careful`), ở mọi lượt chạy câu đó, kể cả sau sửa kế hoạch | phương pháp phân tích sâu trong prompt planner (`agentic/deep_skill.py`), ngân sách `deep` |
| `INVESTIGATION` | câu đầu của hội thoại mở từ một cảnh báo | chạy kế hoạch dựng sẵn từ cảnh báo thay vì gọi planner (`agentic/investigation.py`) |
| `EDITED` | người hỏi sửa chip của kế hoạch (UC-01-03) | các chip là ràng buộc của planner (`agentic/edited.py`) |
| `SCOPED` | lượt eval của một phiên bản agent có `data_scope`, hoặc câu hỏi hỏi theo một agent (§19); đứng trước `DEEP`, nên câu hỏi theo agent chọn Kỹ vẫn đếm `SCOPED` dù vẫn chạy sâu | mọi công cụ chỉ đọc trong phạm vi (§8.4) |
| `FORBIDDEN` | người hỏi không được hỏi Data Space | `prepare` từ chối `ACCESS_DENIED` |
| `GONE` | câu hỏi hoặc hội thoại không còn | không làm gì |

## 2. Nhận câu hỏi

`api` ghi câu hỏi (kèm `agent_id` và `agent_config_version` khi hỏi theo agent, §19) và phát `question.received` vào `qa.outbox`; sửa kế hoạch phát `plan.edited`. `wa/questions.py` nhận
cả hai: mở dấu vết (`turn_trace.turn`, §15.1), `turn_mode.decide` và đếm nhãn, rồi `agentic/engine.run`. Sau lượt sửa kế
hoạch, `edit_patterns.propose` đề xuất một câu mẫu khi người thứ ba sửa cùng một cách; đề xuất hỏng không làm hỏng câu
trả lời.

`audience` do api đặt theo quyền của người hỏi, không nhận từ client (`api/modules/qa/questions.audience_of`): có một
trong các quyền `view_detail`, `steward`, `prepare_data`, `admin_data`, `run_agent`, `create_agent` là `analyst`, chỉ hỏi
là `executive`. `audience` quyết ngân sách (§7.4) và số vòng hỏi lại (§14).

## 3. Đồ thị của một lượt

### 3.1 Nút và cạnh

Lượt là một state graph trên một `State` chung (`agentic/graph.py`: nút là hàm async đổi state, cạnh là hàm chọn nút kế
từ state, `max_steps=64` để vòng lặp luôn dừng). `agentic/engine.py` là composition root: dựng đồ thị, chạy, xử lý huỷ
và phần sau câu trả lời.

```
prepare → plan → act ⟲ → review → compose → persist
                  ↘ replan ↗          (bước hỏng, kế hoạch không hợp lệ, cổng của compose)
                  ↘ persist            (hỏi lại, từ chối, huỷ)
```

| Từ | Sang |
| --- | --- |
| `prepare` | kết thúc nếu lượt đã xong, không thì `plan` |
| `plan` | `persist` khi hỏi lại hoặc từ chối; `compose` khi `mode=answer`; còn lại `act` |
| `act` | `persist` khi hỏi lại; `compose` khi hết ngân sách; `replan` khi kế hoạch không hợp lệ, hoặc bước hỏng và còn lượt replan; `compose` khi đã chạy `MAX_STEP_RUNS` bước; `act` khi còn bước chờ; không thì `review` |
| `replan` | `persist` khi hỏi lại hoặc từ chối; `compose` khi hết ngân sách; không thì `act` |
| `review` | `act` khi có bước mới; không thì `compose` |
| `compose` | `replan` khi một cổng gửi lý do về (`feedback`); không thì `persist` |

Mọi nút giữa `prepare` và `persist` được bọc bởi `_cancellable`, và cạnh của chúng đưa lượt đã huỷ thẳng tới `persist`.

### 3.2 Module theo nút

Mỗi nút là một module trong `agentic/turn/`: `state` (giới hạn `MAX_*`, `State`, `_end_with`, `MODEL_DOWN`), `prepare`,
`planner` (prompt, gợi ý thành viên, `_ask_plan`), `planning` (nút `plan` và chuỗi chốt §6.3), `act` (bước, công cụ,
ngân sách, `replan`, `review`), `figures` (lưu ý, xung đột, figure), `compose`, `persist`. Phụ thuộc đi một chiều:
`state` < `prepare` < `planner` < `planning` < `act`, và `state` < `figures` < `compose` < `persist`; không nút nào import
`engine`, hàm dùng chung nằm ở module thấp hơn. Ngoài `agentic/` chỉ `questions.py` gọi `engine.run`. Test vá một hàm
riêng tư ở mọi module giữ nó qua `tests/unit/worker_agent/turn_modules.py` (`turn.patch`).

### 3.3 Huỷ

Người hỏi bấm dừng thì api đặt cờ `cancel:<question_id>` trong Redis. Nút đang chạy kiểm cờ trước khi bắt đầu và mỗi giây trong khi chạy; thấy
cờ thì huỷ task ngay (truy vấn, phân tích, lần gọi model), bước đang chạy ghi `skipped`. `persist` lưu từ chối
`CANCELLED` (`retry`) và phát `cancelled`.

### 3.4 Giới hạn

Kế hoạch tối đa 8 bước (`plan.MAX_STEPS`); tối đa 3 bước chạy cùng lúc (`act.MAX_PARALLEL`); 3 lần thử một bước tại chỗ
(`STEP_ATTEMPTS`); 4 lần replan (`MAX_REPLANS`); reviewer thêm bước 1 lần (`MAX_REVIEWS`); 24 bước một lượt
(`MAX_STEP_RUNS`); cổng của `compose` gửi lý do về 3 lần (`MAX_GATE_RETRIES`). Planner thấy 5 lượt trước
(`HISTORY_TURNS`), khoảng dữ liệu của 4 chỉ số (`COVERAGE_METRICS`), 20 truy vấn đã duyệt (`MAX_VERIFIED`). Các trần của
prompt viết cho cửa sổ 16 384 token và lớn theo cửa sổ của model đang chạy, có chặn trên (`model_profile.grown`, §16).

## 4. Chuẩn bị (`prepare`)

1. Câu hỏi còn mở (`received`, `planning`); lượt sửa kế hoạch chỉ nhận bản sửa mới nhất chưa có bước. Không thì kết thúc.
2. Quyền hỏi Data Space; không có thì từ chối `ACCESS_DENIED`, không đọc gì.
3. Layer ngữ nghĩa, với `data_scope` của lượt eval áp vào (`DataScope.of(payload)`); corpus (§5.2), tên và mô tả Data
   Space, truy vấn đã duyệt `active`, chỉ số nháp và measure người hỏi đọc được (`semantic/uncertified.load_uncertified`).
   Layer (`semantic/loader.load`) không có bảng đã xoá, và cũng không nêu tên bảng cá nhân của người khác: entity, measure,
   chiều của bảng đó, cùng chỉ số đọc nó, đều không vào. Người hỏi lấy từ `app.user_id` của session; không có người hỏi
   thì không thấy bảng cá nhân nào. Bảng bị chính sách cột che thì khác: chỉ số đọc nó vẫn được nêu tên, nhưng nằm trong
   `blocked_metric_ids`. Api không cho đặt entity trên bảng cá nhân. Phiên bản chỉ số đọc bảng cá nhân, qua measure, chiều
   hay phép nối, thì không được chứng nhận.
4. Lịch sử, slots (§5.4), số vòng hỏi lại đã dùng, `audience`, `deep`, ngân sách, kế hoạch dựng sẵn của cuộc điều tra.
5. `ToolContext`: tổ chức, Data Space, người hỏi, câu hỏi, ngày hôm nay (`question.as_of` hoặc theo múi giờ của Data
   Space), kỳ đọc từ câu hỏi, `knowledge_mode`, `knowledge_at`, workspace rỗng.
6. Lượt sửa kế hoạch: chip thành tham số `query_metric` (`edited.read`); chip Data Space không đọc được (chỉ số hay chiều
   không có, kỳ không ISO, loại chip agent không áp) là từ chối `UNRESOLVED_ENTITY`, trước planner.
7. Bộ nhớ của người hỏi, ghi chú nghiệp vụ, thuật ngữ (§13); đọc hỏng chỉ ghi log.
8. `<coverage>`: khoảng dữ liệu của các chỉ số câu có vẻ đọc (theo chữ của câu, chỉ số nháp khớp chữ, chỉ số các lượt
   trước đã chốt).

## 5. Ngữ cảnh của planner

### 5.1 Prompt hệ thống

`planner._planner_system` ghép `prompts.PLANNER` với: thẻ của mọi công cụ (`Tool.card`: tên, tham số, mô tả) và của các
chuyên gia (§8.5); `<catalog>` (mỗi chỉ số với đơn vị, cách cộng theo thời gian, chiều được cắt, mô tả của người phụ
trách); `<space>` (tên và mô tả Data Space); `<verified_queries>` (id và câu hỏi, mới nhất trước); `<corpus>` không lặp
danh mục; phương pháp phân tích sâu khi lượt là `DEEP`.

### 5.2 Corpus

`agentic/corpus.load_corpus`: chỉ những gì người hỏi được đọc, cùng bộ lọc với `sqlgen/space.load_space` (không bảng cá
nhân của người khác, không bảng có access policy `active`, không cột có `pii_label`, không bảng trích của bộ sưu tập
thuộc mục đích khác); lượt có `data_scope` chỉ thấy bảng trong phạm vi. Gồm: bảng với cột, nhãn, mô tả (30 bảng, 40 cột
mỗi bảng ở cửa sổ 16k); quan hệ đã duyệt (bỏ quan hệ trỏ tới bảng đã bị lọc); bộ tài liệu `active` (20); trang tri thức
`active` (20). Chỉ số và chiều ở `<catalog>`. Chỉ số nháp không vào `_visible`: `query_metric` đọc nó qua
`ctx.uncertified`, nhãn Khám phá.

### 5.3 Tình huống của câu hỏi

`planner._situation` là phần người dùng của prompt cho planner, replanner, reviewer và reporter: ngày hôm nay,
`<conversation>`, `<slots>`, `<memory>`, ghi chú nghiệp vụ, thuật ngữ, `<question>`, `<knowledge_mode>` (chế độ và các
công cụ không dùng được, khi không phải `latest`), gợi ý các thành viên câu có vẻ nêu (chỉ mục giá trị, rồi hồ sơ cột),
`<edited_plan>`, `<coverage>`, gợi ý kỳ (`period` ISO của `query_metric`). Gợi ý chỉ là dữ liệu: planner vẫn quyết.

Chỉ mục giá trị và hồ sơ cột là của cả Data Space. `semantic/visible_members.bound` thu hẹp chúng ngay sau khi lượt nạp
layer:
- Lượt có phạm vi bảng (`data_scope`) không giữ giá trị của chiều trên bảng ngoài phạm vi.
- Người hỏi bị giới hạn (`describe.sees_less`: row scope hay access policy; tài khoản agent: của nó hoặc của chủ nó):
  mỗi chiều có giá trị đã biết được hỏi `SELECT DISTINCT <chiều>` trên bảng của nó qua `run_query`. Như vậy giới hạn
  được áp như mọi truy vấn, và mỗi truy vấn là một `query_run` của câu hỏi. Câu lệnh không mang giá trị đã biết, vì người
  hỏi đọc được run của mình. Chỉ giao của kết quả với giá trị đã biết được giữ, kể cả trong synonym trỏ tới giá trị.
  Chiều không hỏi được (lỗi, nguồn ingest) thì không còn giá trị nào. SQL thăm dò (`load_space(members=…)`) chỉ thấy
  các giá trị đó, không bao giờ thấy hồ sơ cột, kể cả khi chỉ mục rỗng.

Planner, resolver, `search_values` và `list_members` đọc từ vựng đã lọc. Người thấy cả Data Space giữ nguyên chỉ mục, và
không có truy vấn nào thêm.
Replanner, reviewer và executor thấy thêm `<plan>` (bước, trạng thái, dataset, quan sát) và `<datasets>` (xem trước).

### 5.4 Lịch sử và slots

Lịch sử là các lượt trước gần nhất, cũ trước: câu hỏi, mục tiêu của kế hoạch, 400 ký tự đầu của câu trả lời. Không có
tóm tắt bằng model: chữ cũ được cắt, không được viết lại, nên lịch sử không có số bịa.

Slots (`understand/slots.py`) là những gì hội thoại đã chốt, dựng lại mỗi lượt từ chính lượt trước đã lưu (`qa.plan.steps`,
`qa.answer.figures`), không giữ bản sao trên `qa.conversation`.

| Lượt mới chỉ nêu | Kế thừa | Ghi đè |
| --- | --- | --- |
| một kỳ ("tháng 10 thì sao") | chỉ số, bộ lọc, chiều cắt, chủ thể | kỳ |
| một so sánh, một chiều cắt hay xếp hạng | chỉ số, kỳ, bộ lọc | kỳ so sánh, chiều cắt |
| "<tên chiều> đó/này/ấy", "con số này" | chủ thể: thành viên lớn nhất của lượt trước, cắt đúng chiều đầu tiên của nó | — |
| một chỉ số mới, khi câu nối tiếp ("còn …", "… thì sao") | kỳ, nếu câu không nêu kỳ | chỉ số |

Chữ "đó" đứng một mình không gọi chủ thể: bỏ dấu thì nó trùng "do". Câu tìm tài liệu do model viết từ câu hỏi, hội thoại
và slots ([documents](documents.md) §6.1).

## 6. Kế hoạch

### 6.1 Hình của kế hoạch

`agentic/plan.Plan`: `goal`, `thought` (hiện trên dòng thời gian), `mode`, `clarification`, `options`, `decline`, `steps`.
`PlanStep`: `id`, `tool`, `instruction` (bằng ngôn ngữ người hỏi; executor viết tham số từ đó), `depends_on`, `args`
planner đã biết, `status` (`pending`, `running`, `done`, `failed`, `skipped`), `observation`, `datasets`. `mode` là
`analyze` (chạy các bước), `answer` (không có gì để tính: chào hỏi, câu về agent hay danh mục) hoặc `ask` (không lập được
kế hoạch nếu không hỏi người). `answer` có `decline` nghĩa là Data Space không trả lời được câu này: lượt là từ chối
`INSUFFICIENT_EVIDENCE` với chính lý do đó. Kế hoạch dựng sẵn của cuộc điều tra được kiểm như của planner; không còn hợp
registry hay ngân sách thì planner lập lại.

### 6.2 Kiểm tĩnh trước khi chạy

`plan.validate(plan, registry, steps_left=…)` kiểm kế hoạch `analyze`; lỗi là `PlanInvalid`, `error()` cho
`PLANNER_ERROR{check, step, reason}`. `steps`: không có bước, hoặc quá `MAX_STEPS`. `dag`: hai bước trùng `id`, hoặc bước
phụ thuộc bước không đứng trước nó (không chu trình theo cấu tạo). `capability`: công cụ không có trong registry (lời từ
chối nêu công cụ nhận tên đó làm tham số, nếu có). `ports`: tham số planner đã viết sai kiểu với `Args` của công cụ (tham
số thiếu là việc của executor). `cost`: số bước chưa chạy vượt số bước ngân sách còn lại.

Lượt sửa kế hoạch còn đòi một bước `query_metric`. Kiểm ở ba chỗ:

- `_ask_plan` hỏi planner tối đa hai lần, lần hai kèm lý do; hai lần hỏng là từ chối `PLANNER_ERROR`, `status=failed`.
- Sau khi bỏ hỏi lại vì hết vòng (§14), các bước lộ ra được kiểm lại; không hợp lệ thì kế hoạch thành `answer`.
- Đầu mỗi `act` (`_plan_holds`), cho mọi kế hoạch (planner, replan, bước reviewer thêm); kế hoạch không phải `analyze` mà
  còn bước chờ cũng bị từ chối. Lỗi ghi bước `plan_check` và về replanner; hết lượt replan thì bước chưa chạy `skipped`.

Quyền đọc dữ liệu của một bước không kiểm ở đây (kế hoạch không nêu bảng SQL sẽ đọc): công cụ kiểm khi chạy (§7.2).

### 6.3 Chuỗi chốt sau khi lập kế hoạch

Sau `_bind_clarify` (§14), `plan` chạy các chốt theo thứ tự. Mỗi chốt có thể bắt planner lập lại **một lần**
(`_replan_once`) kèm điều nó thấy, và giữ kế hoạch đầu nếu kế hoạch hai không hết lỗi. Chốt chỉ nêu cái sai; kế hoạch luôn
do model viết. Mỗi chốt bắt được gì thì ghi bước cùng tên.

| Chốt | Bắt |
| --- | --- |
| `_check_glossary` | câu dùng thuật ngữ nhiều nghĩa mà không ai chọn nghĩa và không có nghĩa mặc định |
| `_check_named` | kế hoạch tự tính thứ một chỉ số đã chứng nhận câu gọi tên đã đo, hoặc đọc thêm chỉ số câu không nêu |
| `_check_combined` | kế hoạch cộng trong `analyze` các chỉ số mà tổng của chúng là một chỉ số đã chứng nhận |
| `_check_cut` | kế hoạch cắt theo chiều khác chiều câu nêu, khi Data Space không có chiều đó |
| `_check_family` | câu nêu một đại lượng giữ thành nhiều chỉ số (thực tế, ngân sách) mà kế hoạch chỉ đọc một |
| `_check_scope` | model đọc lại câu với danh mục: câu có nói phạm vi nào (kênh, đơn vị) không; bỏ các lần đọc câu không hỏi |
| `_check_args` | model xem lại tham số của mỗi `query_metric` chưa chạy với câu hỏi; giá trị lọc nó thêm chỉ giữ khi là thành viên của chiều |

## 7. Thực thi

### 7.1 Một bước

`act` lấy tối đa `MAX_PARALLEL` bước sẵn sàng (phụ thuộc đã `done`; phụ thuộc hỏng hay bị bỏ thì `skipped`) và chạy cùng
lúc, mỗi bước một bản `ToolContext`. Mỗi bước (`_run_step`): tham số là của planner khi hợp lệ và bước không cần kết quả
trước, không thì executor (model) viết từ `instruction` và các bước trước (`explore_sql` được ghép `instruction` vào câu
hỏi); lượt sửa kế hoạch thì `query_metric` có tham số khác chip là lỗi `arguments`; công cụ chạy qua `Tool.call`, chặn ở
`timeout_seconds` (quá giờ là lỗi tạm thời); thử lại tại chỗ theo loại lỗi, trong `STEP_ATTEMPTS` lần. Công cụ tự báo
đang hỏng (`detail.down`, ví dụ sandbox không tới được) thì bước sau của nó hỏng ngay với cùng lý do.

### 7.2 Lỗi của bước

| `ToolResult.failure` | Nghĩa | Đi tiếp |
| --- | --- | --- |
| `arguments` | tham số sai (kỳ không ISO, chiều chỉ số không có, mã lỗi) | executor viết lại kèm lỗi, tại chỗ |
| `transient` | nguồn có thể quay lại (timeout, mất kết nối) | chạy lại cùng tham số một lần sau 2 giây |
| `unavailable` | năng lực tắt, hoặc nguồn không truy vấn tại chỗ được | không thử lại; planner có thể chọn công cụ khác |
| `forbidden` | người hỏi không được xem dữ liệu bước đọc | không thử lại, **không replan**: planner không tìm đường khác tới cùng dữ liệu (bất biến 13) |
| `logic` | mọi lỗi khác (không tìm thấy, sai thứ tự) | về planner |

### 7.3 Replan và review

Replanner thấy tình huống, tiến trình và lý do (bước hỏng với quan sát, hoặc lý do của một cổng). Kế hoạch mới giữ bước
`done` và thêm bước mới; bước hỏng ở lại trong hồ sơ, bước mới viết trùng `id` của nó được đổi `id`. Replanner không viết
bước nào khi chưa đọc được gì (mà không hỏi lại hay từ chối) thì được hỏi thêm một lần. Kế hoạch `answer` có bước mới,
hoặc sau khi đã đọc được dữ liệu, thành `analyze` để cổng giữ figure của nó. Model mất hay kế hoạch không hợp lệ thì giữ
kế hoạch cũ.

Khi mọi bước đã chạy, reviewer xét một lần xem đủ chưa và có thể thêm bước (tới `MAX_STEPS`, chỉ công cụ có trong
registry). Kế hoạch đơn giản bỏ qua review: chỉ gồm `search_catalog`, `describe_metric`, `search_values`, `query_metric`,
tối đa một `query_metric` và một dataset.

### 7.4 Ngân sách

`agentic/budget.py` ([D75](../DECISIONS.md)). Giới hạn chỉ để dừng một lượt lặp vô ích ([D37](../DECISIONS.md)).
`executive` và `analyst`: 200 000 token, 600 giây, 16 bước; `deep`: 400 000 token, 1 200 giây, 24 bước.
Token là của chính lượt (`turn_trace` đếm mọi lần gọi model từ khi đặt ngân sách). Chi phí: `max_cost_per_run` của tổ
chức (`governance.ai_setting`; không đặt hoặc ≤ 0 là không giới hạn), giá theo `LLM_PRICES` (token với model thuê ngoài,
giây GPU với model tự phục vụ). Ngân sách chỉ kiểm ở điểm rẽ (`after_act`, `after_review`, cạnh của `replan`), không cắt
ngang một bước hay một lần gọi model. Hết thì lượt sang `compose` với những gì đã có; lý do đầu tiên được giữ ở
`agent_run.stop_reason` và `envelope.stopped`: `budget_tokens`, `budget_duration`, `budget_steps`, `budget_cost`.

### 7.5 Lớp lỗi của lượt chạy agent

Lượt chạy agent theo mục tiêu (`wa/runs.py`) hỏi agent từng câu của mục tiêu (`wa/asking.py`), như một người hỏi, với
quyền của người chạy và trong `data_scope` của cấu hình; lượt hỏi không ghi thành run riêng, token và lời gọi model của nó
vào bước của lượt chạy (`turn_trace.collected`). Câu không được trả lời bằng số liệu đọc lớp lỗi từ mã từ chối của lượt hỏi
(`failures.of_refusal`), không để model đoán, và đi theo bảng `wa/failures.ROUTES`: thiếu dữ liệu trực tiếp hay gián tiếp,
kế hoạch sai, kết quả sai hợp đồng, thiếu bằng chứng là từ chối với mã của lớp; agent hỏi lại là sai ý định; model hay
nguồn không phản hồi (`TOOL_UNAVAILABLE`) được hỏi lại sau 5, 15, 60 phút. Bước giữ câu hỏi, câu trả lời, query run của
figure, các dòng đầu và biểu đồ agent vẽ; câu trả lời được đối chiếu ngưỡng theo dõi của chỉ số.
Một lớp lặp quá số lần đường của nó cho thì lượt dừng. `failures.is_transient` cũng phân biệt lỗi tạm thời cho công cụ.

## 8. Công cụ

### 8.1 Hợp đồng

Công cụ (`agentic/tools/base.Tool`) có `name`, `title` (động từ đậm trên dòng thời gian), `description`, model `Args`,
`run`. Thêm năng lực là thêm một lớp vào `TOOLS` (`agentic/tools/__init__.py`).

- Công cụ đọc hoặc tính, không bao giờ viết câu cho câu trả lời. Kết quả vào workspace thành dataset (hoặc trích dẫn) và
  về model thành `observation` ngắn (tối đa 3 000 ký tự). `detail` là thứ dòng thời gian hiện, không có SQL hay dòng dữ liệu.
- Mọi lời gọi (engine và chuyên gia) qua `Tool.call`, nơi kiểm chế độ thời điểm (§8.3) trước `run`, và công cụ phạm
  vi cho phép: một agent run chỉ có các công cụ mà grant của cấu hình mở (`data_scope.GRANTED_TOOLS`: `query.semantic`
  mở danh mục và chỉ số, `query.sql` mở SQL và các công cụ theo nghĩa, `compute.run` mở `analyze`, `doc.search` mở tài liệu; `ask_user` luôn có). Công cụ ngoài
  phạm vi trả `forbidden`; thẻ của planner, của review và của chuyên gia cũng chỉ liệt kê công cụ trong phạm vi.
- `timeout_seconds` mặc định 180 giây, trên timeout truy vấn của nguồn, để chỉ bắt công cụ treo.
- `ToolArgs` coi `null` của một tham số có mặc định và không nhận `null` là tham số bị bỏ.

### 8.2 Danh mục

| Công cụ | Làm gì | Chế độ thời điểm | Nhãn của dataset |
| --- | --- | --- | --- |
| `describe_space`, `list_members` | Data Space có gì; thành viên của một chiều mà người hỏi được xem (§5.3) | mọi chế độ | `document` |
| `search_catalog`, `describe_metric`, `search_values` | tìm chỉ số, đọc định nghĩa, tìm giá trị thật của chiều | mọi chế độ | — |
| `data_coverage` | kỳ có dữ liệu của chỉ số | `latest`, `at` | — |
| `query_metric` | một chỉ số qua compiler: chiều, lọc, kỳ, so kỳ, `compare_period`, tỷ trọng, luỹ kế; tham số dùng đúng như viết, sai với layer thì báo đúng giá trị được phép | mọi chế độ (§8.3) | `certified`; chỉ số nháp, measure: `exploratory` |
| `run_verified_query` | một truy vấn đã duyệt (§8.6) | `latest` | `verified`; `exploratory` khi bảng có cảnh báo chất lượng |
| `explain_change` | phân rã biến động giữa hai kỳ theo các chiều | `latest`, `at` | `derived`; `exploratory` khi đầu vào yếu nhất là khám phá |
| `explore_sql` | SQL do model viết trên bảng của corpus (§9) | `latest` | `exploratory` |
| `insights`, `rollup_hierarchy` | xu hướng, chuỗi, mức tập trung, ngoại lệ bằng số học; cộng chỉ số lên cây cha–con | `insights` mọi chế độ; `rollup_hierarchy` `latest`, `at` | `derived` từ đầu vào `certified`/`verified`, không thì nhãn của đầu vào |
| `group_by_meaning`, `filter_by_meaning`, `match_by_meaning` | nhóm, lọc, ghép theo nghĩa của tên; model đọc nghĩa, mã cộng | mọi chế độ | `exploratory` |
| `analyze` | pandas do model viết trên dataset của lượt; chỉ có khi `AGENT_PYTHON_SANDBOX` là `service` (pod `python-sandbox`) hoặc `local` | mọi chế độ | `derived` từ đầu vào `certified`/`verified`, không thì nhãn yếu nhất của đầu vào |
| `search_documents`, `document_changes` | đoạn tài liệu; văn bản đổi gì, bản nào thay bản nào | `latest`, `period_close` | `document` |
| `count_documents`, `sum_document_tables` | đếm trên dữ liệu trích của cả bộ sưu tập; cộng, so bảng trong tài liệu | `latest` | `document` |
| `forecast_metric` | dự báo và kịch bản what-if | `latest` | `exploratory` |
| `investigate_numbers`, `investigate_documents` | gọi chuyên gia (§8.5) | mọi chế độ | của công cụ bên trong |
| `ask_user` | hỏi lại người hỏi (§14) | mọi chế độ | — |

Phân tích, dự báo, sandbox: [analytics](analytics.md); tài liệu và truy hồi: [documents](documents.md).

### 8.3 Chế độ thời điểm

`qa.question.knowledge_mode` là `latest` (dữ liệu hiện tại), `period_close` (số đã nộp của kỳ chốt) hoặc `at` (dữ liệu
như đã biết tại `knowledge_at`). Câu không ở `latest` chỉ được trả lời bằng các lần đọc tôn trọng chế độ đó, vì biên
nhận ghi chế độ ấy.

- Mỗi công cụ khai `knowledge_modes`; không khai thì chỉ `latest`. `Tool.call` trả `unavailable` cho chế độ công cụ
  không khai, trước khi nó chạy, kèm công cụ nào đọc được; planner được báo trước trong `<knowledge_mode>`.
- `period_close`: `query_metric` đọc `period.published_result` của lần chốt mới nhất có ngày nghiệp vụ là ngày cuối kỳ hỏi
  (`agentic/tools/filed.py`), `query_run` route `period_snapshot`; không lọc, grain hay so kỳ. Kỳ chưa chốt hay chỉ số
  chưa nộp thì nói vậy, không lấy số hiện tại thay. Người hỏi bị giới hạn dòng không nhận số đã nộp (`forbidden`).
- `latest` có kỳ đã nộp cùng cách đọc: `query_metric` thêm dataset số đã nộp bên cạnh số hiện tại.
- `at`: compiler lọc theo cột thời điểm ghi nhận ở bảng gốc và ở mỗi bảng nối có lịch sử ([data](data.md) §4.5).

### 8.4 Phạm vi của lượt eval

Lượt eval của một phiên bản agent mang `data_scope` (`wa/data_scope.py`); chốt nằm trong mã, không trong prompt. Chỉ số
ngoài phạm vi vào `layer.blocked_metric_ids`: không danh mục nào liệt kê, `query_metric`, `data_coverage`,
`forecast_metric` từ chối như chỉ số bị cấm; nháp và measure ngoài phạm vi bị bỏ khỏi `ctx.uncertified` và corpus. Bảng
hay nguồn ngoài phạm vi: `scope_refusal` trả `forbidden` trong `query_metric` (sau khi biên dịch), `data_coverage`,
`run_verified_query`, `count_documents`; `explore_sql` chỉ liên kết bảng `narrow_space` giữ lại. `data_scope` không nói
gì về kỳ hay dòng: dòng do executor giới hạn như mọi câu.

### 8.5 Chuyên gia

`agentic/specialists.py`: subagent kiểu Claude Code. Planner chỉ thấy thẻ (khi nào dùng, danh sách công cụ, điều bị cấm)
và bản tóm tắt trả về, không thấy transcript. `numbers` (`investigate_numbers`) dùng các công cụ số: `search_catalog`,
`describe_metric`, `search_values`, `data_coverage`, `query_metric`, `explain_change`, `explore_sql`, `insights`, ba công
cụ theo nghĩa, `rollup_hierarchy`, `analyze`, `forecast_metric`. `documents` (`investigate_documents`) dùng
`search_documents`, `count_documents`, `document_changes`, `sum_document_tables`. Mỗi chuyên gia có transcript riêng, tối
đa 4 bước trong, gọi công cụ qua `Tool.call`, ghi dataset và trích dẫn lên workspace chung. Không chuyên gia lồng nhau,
không nhắn tin giữa chuyên gia. Câu vừa số vừa tài liệu dùng hai chuyên gia song song rồi đối chiếu (§10.4).

### 8.6 Truy vấn đã duyệt

Truy vấn đã duyệt (`context.example_query` `active`) là SQL người phụ trách duyệt cho một câu hỏi mẫu. Planner thấy câu
mẫu trong `<verified_queries>` và tự quyết câu đang hỏi có đúng là câu đó không; không có so khớp chữ trước planner.
`run_verified_query(id, period)`: gắn kỳ vào `:period_start`/`:period_end` (kỳ planner nêu, không thì kỳ của câu mẫu);
SQL không có hai chỗ đó thì ngày nằm sẵn trong SQL: planner xin kỳ khác kỳ của câu mẫu (hoặc câu mẫu không nêu kỳ) bị từ
chối `arguments`, kèm lời bảo dùng `query_metric`, chứ không trả số của kỳ cố định dưới tên kỳ được hỏi;
`sqlgen/verified.origin_of` đòi SQL chỉ đọc và mọi bảng là dataset người hỏi được đọc trên một nguồn, không thì
`forbidden`; bảng trích của bộ sưu tập thuộc mục đích khác, hoặc ngoài `data_scope`, cũng `forbidden`; chạy qua executor
như người hỏi với `quality_gate=True`: bảng bị chặn vì chất lượng không chạy, bảng có cảnh báo hạ dataset xuống
`exploratory`.

### 8.7 Danh tính thực thi

Truy vấn tới nguồn chạy bằng tài khoản dịch vụ, hoặc bằng role ánh xạ của người hỏi trên PostgreSQL: [data](data.md) §11.

### 8.8 Bộ chuyển MCP

`wa/tools/mcp.py` và `wa/tools/plan.py` có mã và test (`tests/unit/worker_agent/test_mcp.py`) nhưng **chưa nối vào
agent** (AE-25, [D79](../DECISIONS.md)): không công cụ nào trong `TOOLS` gọi chúng, planner không thấy khối MCP.

- `MCPRegistry`: `list_tools` qua Streamable HTTP (SDK `mcp`), cache 60 giây (Redis `mcp:tools:{tenant_id}:{endpoint_id}`, rơi về
  cache trong bộ nhớ khi Redis lỗi), `call_tool`. Token `Bearer` resolve lúc gọi từ `api_key_ref`, không bao giờ nằm trong
  mô tả công cụ, cache, state hay log.
- `tools/plan.py` thuần (không mạng, DB hay secret): `catalog_from_tools`, `prompt_section` (khối "MCP TOOLS" không
  credential), `validate_tool_calls` từ chối công cụ không có trong danh sách với `TOOL_UNAVAILABLE`. `execute_calls` chạy
  song song các lời gọi đã kiểm, trả kết quả và lỗi có cấu trúc (`{code, server, tool, detail}`).

## 9. SQL khám phá

`explore_sql` (`agentic/tools/query.py`) trả lời bằng SQL do model viết khi không có chỉ số đã chứng nhận khớp. Model viết
SQL là alias `text_to_sql`, model nội bộ, không bao giờ model frontier.

### 9.1 Đường đi

1. Liên kết schema (`sqlgen/schema.link_named`): bảng câu gọi trực tiếp hoặc qua giá trị, bảng planner nêu, đóng bao theo
   quan hệ đã duyệt; định nghĩa nghiệp vụ (SQL của measure, kỳ, công thức, bộ lọc) dẫn việc liên kết. Không bảng nào liên
   quan thì lỗi `arguments` kèm danh sách bảng. Người hỏi nêu đích danh `schema.bảng` mà Data Space không có
   (`absent_tables`) thì hỏi lại, không đọc bảng khác thay. Chỉ giữ bảng của một nguồn; nguồn phải `federated` và
   `active`/`testing`. Nguồn thuộc Data Space khác đọc được khi có bảng đang bật ở Data Space của câu hỏi
   (`questions.source_for_provider`), và chỉ đọc các bảng đó (`query/scope.datasets_read`). Bảng có chính sách truy cập ở
   Data Space của nguồn thì không hiện ở Data Space khác, vì chính sách gắn với dataset của một Data Space. Bản sao đã
   nạp được gọi bằng tên bảng gốc mà job của nó đọc (`space.with_origins`).
2. Sáu ứng viên (`sqlgen/generate.candidates`): ba cách viết (`skeleton`, `examples`, `divide`) × hai nhiệt độ (0,2; 0,7),
   hỏi cùng lúc. Mẫu thứ hai của mỗi cách đọc góc nhìn chỉ theo chữ của câu khi nó khác góc nhìn theo định nghĩa, để hai
   cách đọc khác nhau chia phiếu thay vì cùng sai một bảng.
3. Mỗi ứng viên qua thang kiểm tĩnh (§9.2); hỏng thì model sửa một lần theo chỉ thị của bộ kiểm (bộ kiểm ra chỉ thị,
   model chỉ sửa), rồi kiểm lại.
4. Ứng viên qua kiểm chạy chỉ đọc tại chỗ (provider `relational`); nguồn từ chối thì chẩn đoán, viết lại, kiểm và chạy
   lại một lần.
5. Bỏ phiếu (§9.4), rồi model kiểm lại kết quả (§9.5).

### 9.2 Thang kiểm tĩnh

`sqlgen/check.problems` dừng ở lỗi đầu tiên: (1) phân tích được thành một câu truy vấn (sqlglot); (2) chỉ đọc
(`libs/sql_guard.check_read_only`); (3) không đọc bảng ở catalog hay cơ sở dữ liệu khác; (4) chỉ đọc bảng đã liên kết;
(5) không `SELECT *` hay `bảng.*` (trừ `COUNT(*)`), không dùng cả dòng làm giá trị (`ROW_TO_JSON(t)`); (6) mọi cột tồn tại
(`qualify(validate_qualify_columns=True)`); (7) cột thời điểm chặn trên bằng một ngày trơn với `BETWEEN` hay `<=` (mất
phần còn lại của ngày cuối) được chỉ thị viết `< ngày kế tiếp`; (8) luật kiểm theo danh mục (§9.3). Câu SQL mà kiểm bằng
model đã từ chối được ghi dấu (`fingerprint`) trên lượt; ứng viên trùng dấu không chạy và không thắng.

### 9.3 Luật kiểm theo danh mục

`sqlgen/audit_rules.py` giữ câu SQL vào danh mục ở chỗ danh mục có nói, trước khi chạy và không thể bị thuyết phục. Khi
cách đọc tất định của câu (`understand/resolver.understand`) gọi tên một chỉ số, SQL phải đọc đúng các measure của nó:

R1: không đọc bảng nào của chỉ số; R1b: chỉ đọc một phần các bảng của nó; R1c: không tổng hợp cột nào của các measure;
R2: một giá trị câu lọc không có trong điều kiện hay chiều cắt; R3: câu nêu kỳ mà SQL không lọc gì; R4: chỉ số chia
measure cho measure mà SQL không chia; R5: measure đếm giá trị phân biệt mà SQL không đếm phân biệt.

Không có chỉ số cho câu thì chỉ R2, R3 áp dụng. Mỗi lỗi là một chỉ thị cho prompt sửa. `SQL_AUDIT_RULES=off` tắt các luật
mà không cần deploy.

### 9.4 Bỏ phiếu theo cách viết

`sqlgen/vote.py` trên `libs/calibration.method_vote`. Ứng viên chạy được gom theo kết quả (`signature`: không phụ thuộc
thứ tự dòng, số làm tròn tới 4 chữ số). Với nhóm `g` và cách viết `m`:

```
f(m,g) = số mẫu của m rơi vào g / số mẫu của m          ∈ {0, ½, 1}
w(m)   = logit(a(m)), a(m) = (đúng(m) + 1) / (số câu(m) + 2), kẹp dưới về 0,05
S(g)   = Σ w(m) · f(m,g)          W = Σ w(m)
thắng  = argmax S(g)  (hoà: ứng viên đầu tiên)          margin = (S₁ − S₂) / W
```

Mỗi cách viết góp tối đa một phiếu: hai mẫu cùng cách đồng ý là một phiếu, không phải hai. `a(m)` là độ đúng của cách
`m` khi chạy một mình trong ablation (`make sqlgen-ablation`); trọng số ở `libs/calibration/maps/sqlgen_vote.json`
(`make calibrate CALIBRATE_ARGS=--write-weights …`). Không có trọng số thì `w(m) = 1`; trọng số bằng nhau cho đúng nhóm
thắng của vote đếm. `SQLGEN_VOTE=count` chọn lại nhóm đông nhất (đường lui). Quyết định và `confidence` là tỷ lệ `k/6`
ứng viên trong nhóm thắng; `margin` và `support` (phần của mỗi cách trong nhóm thắng) được ghi bên cạnh.

| `k/6` ([D74](../DECISIONS.md)) | Quyết định | Trên đường agent |
| --- | --- | --- |
| 6/6 (`ANSWER_AT`) | `answer` | dataset `exploratory`, lưu ý nêu `k/6` |
| 3/6 – 5/6 (`REVIEW_AT`) | `review` | dataset giữ, lưu ý "Nên kiểm lại trước khi dùng" |
| ≤ 2/6 | `ask` | không dataset, không số; bước hỏi lại người hỏi (`ToolResult.clarify`, ngân sách của `clarify_policy`); hết ngân sách thì bước hỏng, về planner |
| mọi ứng viên hỏng | `failed` | bước hỏng, về planner |

Câu gọi tên một đại lượng layer định nghĩa mà SQL thắng không đọc bảng nào của định nghĩa đó: `answer` hạ xuống `review`,
vì đồng ý trên bảng khác không phải bằng chứng. Mỗi ứng viên ghi `method`, SQL, lỗi, trạng thái và số nhóm, nên vote chấm
lại được offline không gọi model (`make calibrate CALIBRATE_ARGS=--revote`). Đo độ tin cậy và hiệu chỉnh:
[evaluation](evaluation.md).

### 9.5 Kiểm bằng model sau khi chạy

Kết quả thắng được model (`prompts.AUDIT_SQL`) đọc cùng câu hỏi, schema, SQL và vài dòng: có đo đúng điều câu nêu không
(chỉ tiêu đọc thành doanh thu, một kênh đọc thành mọi kênh). Không qua thì SQL bị ghi dấu từ chối và `explore` chạy thêm
một lần trong cùng bước; lần hai không qua thì bước hỏng kèm lý do, dấu từ chối giữ trên lượt.

## 10. Soạn câu trả lời

### 10.1 Cổng trước khi viết

`compose` đọc tín hiệu của các bảng đã đọc (`agentic/signals.py`: chất lượng, độ mới, pipeline hỏng, cấu trúc đổi sau
chứng nhận) rồi chạy `present_gate.before_write`; lỗi đầu tiên thắng:

| Kiểm | Mã | Đi tiếp |
| --- | --- | --- |
| bảng quá hạn cập nhật (BR-178) hoặc bị chặn vì chất lượng | `STALE_SOURCE` | từ chối ngay, nêu bảng |
| không đọc được gì vì người hỏi không có quyền | `ACCESS_DENIED` | từ chối ngay, không nêu bảng hay cột |
| `analyze` mà không đọc được gì | `INSUFFICIENT_EVIDENCE` | về replanner |
| câu nêu thành viên mà không dataset nào lọc hay chia theo nó | `UNRESOLVED_ENTITY` | về replanner: tìm giá trị, truy vấn lại |
| mọi số đọc được đều rỗng hoặc bằng 0 | `NO_DATA_FOR_PERIOD` | về replanner: xem lại lọc và kỳ, hỏi `data_coverage`; kỳ hỏi không có dữ liệu thì hỏi lại với các kỳ gần nhất có dữ liệu, không đọc kỳ khác thay |
| kỳ so sánh đã đọc không có số (chỉ ở lần đầu) | `NO_DATA_FOR_PERIOD` | về replanner: đọc lại đúng kỳ so sánh, hoặc giữ nguyên |

"Về replanner": lý do thành `feedback`, ghi bước `recheck`, lượt sang `replan`; sau `MAX_GATE_RETRIES` lần thì từ chối với
lý do và mã của cổng (bước `refuse`). Model mất giữa lượt mà cổng là `INSUFFICIENT_EVIDENCE` thì từ chối là
`TOOL_UNAVAILABLE` + thử lại. Đại lượng danh mục không gọi tên không bị cổng chặn: đó là việc của `explore_sql`.

**NULL và 0.** Tổng trên không dòng nào là một dòng NULL. `present_gate.no_figure` coi dataset có cột số mà mọi giá trị đo
là NULL hoặc 0 là "không có số" (dataset chỉ liệt kê tên của `list_members`, `describe_space` không tính; với phép so
sánh, cột đo là cột của kỳ được hỏi). Sau khi viết, bảng hay KPI của một lần đọc không có số bị bỏ khi bên cạnh có lần
đọc có số; khi không viết được khối nào, các bảng tự hiện chỉ lấy dataset có số.

### 10.2 Khối

Reporter (`prompts.REPORTER`) thấy tình huống, tiến trình, `<facts>` (các số đã lấy, mỗi số một thẻ), `<citations>`,
`<changes>` (chiều biến động của các tổng `explain_change` đã so, không có số) và phán quyết đối chiếu. Nó trả `headline`
và bản nháp các khối theo thứ tự nó chọn (`agentic/blocks.py`): `markdown`, `kpi`, `chart`, `table`, `insights`,
`callout`, `code`, `follow_ups`, `inference`, `hypothesis` (tối đa 3), `recommendation`. Server dựng khối
(`blocks.materialize`): biểu đồ và bảng lấy dữ liệu từ dataset được nêu (bảng tối đa 200 dòng), KPI lấy giá trị từ một ô.
Model chọn hiện gì và thế nào, không bao giờ viết số vào biểu đồ, bảng hay KPI. Server thêm `caveats` và
`reconciliation`. Khối phát ngay khi dựng xong (sự kiện `block`) và lưu ở `qa.answer.blocks`.

Bản nháp hỏng hợp đồng cột được gửi lại reporter một lần kèm lỗi; mọi khối số đều hỏng là cổng `CONTRACT_MISMATCH`
(`present_gate.after_drafts`), về replanner như §10.1. Đọc được số mà chỉ còn chữ thì server chèn khối số của dataset đúng
chỉ số câu nêu; reporter không viết được khối nào thì các dataset tự hiện thành bảng.

### 10.3 Truy vết số và câu chữ

`agentic/verify.py` giữ mọi số người đọc thấy ở một dataset:

- reporter chỉ viết số dưới dạng thẻ `{{F<n>}}` của một fact server liệt kê; server điền giá trị theo định dạng của tổ chức;
- số còn lại trong văn bản phải là số của câu hỏi, nhãn dataset, trích dẫn, khoảng dữ liệu đã dò, hoặc ghi chú nghiệp vụ
  (một mục tiêu); câu có số khác bị bỏ;
- câu trích `[n]` phải có trích nguyên văn khớp đoạn `n` đã cho reporter xem (`documents/quotes.quote_match`), không thì
  bị bỏ (bất biến 6);
- câu nói nguyên nhân bị bỏ (`libs/language/causal.py`): nguyên nhân là giả thuyết, nói trong khối `hypothesis`;
- câu khối khác đã nói thì không nói lại.

Mọi bản nháp được reviewer đọc một lần và viết lại một lần nếu có vấn đề, rồi ra đi, để reviewer khó tính không lặp mãi.
Kiểm số bỏ hết câu chữ thì reporter viết lại một lần với các câu đã mất và lý do. Số đếm (câu bỏ, nguyên nhân bỏ, trích
không có chỗ dựa) ở `qa.answer.number_check`.

### 10.4 Đối chiếu nguồn

Khi workspace có cả số của dữ liệu (`query_metric`, `explore_sql`) và một ô bảng tài liệu (`search_documents`),
`agentic/reconciled.check` chạy `documents/reconcile.reconcile` ngay trước reporter; tất định, không gọi model:

- **Đơn vị, thang**: giá trị ô đã nhân thang của bảng; hai tiền tệ khác nhau, hoặc % với tiền, là `not_comparable`. Ô
  không ghi đơn vị đọc theo đơn vị dữ liệu (ghi giả định); lệch đúng 10³/10⁶/10⁹/10¹² là thang chưa ghi, không phải xung đột.
- **Kỳ**: đọc từ cột, hàng, chú thích, tên tài liệu, rồi một năm viết trơn; phải trùng đầu và cuối với kỳ của dữ liệu.
  Năm tài chính trùng năm dương lịch chỉ khi kết thúc tháng 12.
- **Đối tượng**: mọi thành viên của số dữ liệu phải có trong hàng, cột, chú thích hay tên tài liệu.
- **Dung sai** 0,5 % (hoặc dung sai riêng của chỉ số) → `agree`. **Thẩm quyền** khi lệch: bản đã bị thay bị bỏ khi còn bản hiệu lực; chỉ số đã chứng nhận
  thắng tài liệu → `authority`; còn lại → `conflict`.

Reporter được báo phán quyết, không bao giờ chọn số. Server thêm khối `reconciliation` ở cuối; lệch thì thêm KPI hai số ở
đầu, mỗi số nhãn riêng; `conflict` thêm callout cảnh báo và làm câu trả lời `INSUFFICIENT` với `envelope.refusal =
SOURCE_CONFLICT` (`contact_steward`), dù cả hai số vẫn hiện. Xung đột được ghi vào `conflict.conflict` để người phụ trách
chọn nguồn (`agentic/answer_conflicts.py`); nguồn dữ liệu mất khi đang so thì xung đột chờ dữ liệu.

### 10.5 Mục tiêu, lưu ý, câu hỏi tiếp theo

**Mục tiêu.** Ghi chú nghiệp vụ đặt mục tiêu cho số đã đọc thì `agentic/targets.py` ghép cặp (model đề xuất; mục tiêu phải
có đúng trong ghi chú, đọc kèm đơn vị; số phải là số của dataset; lệch quá 100 lần là khác đơn vị, bỏ) và tính bằng mã
thành dataset "So với mục tiêu", có thẻ như mọi fact.

**Lưu ý.** `figures._append_caveats` thêm khối `caveats`: nhãn của dataset không chứng nhận, đồng thuận `k/6` của SQL khám
phá, phần do model đọc nghĩa, dự báo và thuật toán, khoảng dữ liệu, kết quả bị cắt, tín hiệu của bảng, và các bước lấy dữ
liệu hỏng mà không bước nào cùng công cụ lấy lại được. Câu bị kiểm số bỏ không vào lưu ý.

**Câu hỏi tiếp theo.** `runnable_follow_ups` giữ tối đa 3 câu reporter gợi ý: mỗi câu một lần, khác câu vừa hỏi, gọi tên
một chỉ số của danh mục, và "theo X" là một chiều hay grain có thật.

## 11. Nhãn tin cậy

### 11.1 Nhãn của dataset

Mỗi dataset mang một nhãn (`agentic/workspace.TRUST_LABEL`): `verified` "Đã kiểm (truy vấn đã duyệt)", `certified` "Theo
chỉ số chuẩn", `derived` "Tính thêm từ dữ liệu đã truy vấn" (yếu như đầu vào yếu nhất), `document` "Theo tài liệu",
`exploratory` "SQL thăm dò, chưa qua chỉ số chuẩn". Dự báo mang câu "Dự báo thử nghiệm, chưa phải số liệu thực", cùng mã
Khám phá. Nhãn của dataset nào sinh ở đâu: §8.2.

### 11.2 Mã của câu trả lời

`libs/contracts/v1/trust.py`, dùng chung cho worker và api. `TrustCode`, mạnh trước:

| Mã | Nghĩa |
| --- | --- |
| `VERIFIED` | truy vấn người phụ trách đã duyệt cho đúng câu này |
| `GOVERNED` | chỉ số đã chứng nhận đọc qua compiler, trong một data product |
| `DERIVED` | tính tất định từ các số ít nhất `GOVERNED` (tỷ trọng, biến động, tổng) |
| `EXPLORATORY` | SQL do model viết, chỉ số chưa chứng nhận hoặc ngoài mọi data product, dự báo thử nghiệm |
| `DOCUMENT` | điều tài liệu của Data Space nói, trích từng đoạn |
| `INSUFFICIENT` | không có gì để đứng: từ chối, hỏi lại, số bị che hay không kịp thời |

Quy tắc (`trust.trust`):

- `code_of` đọc câu nhãn của figure hay khối thành mã ở đúng một chỗ (`LABELS`); không màn nào tự đọc câu tiếng Việt.
- Figure không hiện (`display_state` khác `shown`) là `INSUFFICIENT`. Figure tính từ figure khác (`source.expr`) là
  `DERIVED` khi nguồn ít nhất `GOVERNED`, không thì yếu như nguồn.
- **Nhãn yếu nhất** ([D60](../DECISIONS.md)): mã của câu trả lời là mã yếu nhất trong các figure và khối; một số khám phá
  làm cả câu trả lời khám phá.
- Từ chối và hỏi lại là `INSUFFICIENT`. Không figure và không khối có mã: `DOCUMENT` khi có trích dẫn, không thì
  `INSUFFICIENT`.
- Trần: bảng đọc có cảnh báo chất lượng (luật mức thấp không đạt, hoặc chặn đã được xác nhận) giới hạn câu trả lời ở
  `EXPLORATORY` (`envelope.ceiling{trust_code, why}`); nhãn từng figure giữ nguyên.
- Đối chiếu `conflict` làm câu trả lời `INSUFFICIENT` với `refusal=SOURCE_CONFLICT` (§10.4). Dừng vì ngân sách không
  đổi mã; `envelope.stopped` ghi lý do.

`trust` trả mã (`qa.answer.trust_code`) và `envelope` (`qa.answer.envelope`: `path`, mã từng figure và khối, `stopped`,
`ceiling`, `reconciliation`, `refusal`). Văn bản, figure, khối, trích dẫn ở cột riêng của `qa.answer`; api dựng
`AnswerView` (`trust_code`, `trust`), câu trả lời cũ chưa có cột được tính lúc đọc bằng cùng quy tắc. Frontend dựng chữ từ
mã (`frontend/src/features/ask/trust.ts`) và hiện đồng hồ đồng thuận `k/6` bên cạnh nhãn khi có SQL do model viết.

## 12. Lưu câu trả lời và biên nhận

### 12.1 Kết cục của lượt

`persist` chọn kết cục theo thứ tự:

| Khi | `kind` | `status` | Mã |
| --- | --- | --- | --- |
| bị huỷ | `refusal` | `failed` | `CANCELLED` |
| hỏi lại | `clarification` | `clarifying` | — |
| từ chối mà không có khối nào | `refusal` | `refused`; `failed` khi lượt không chạy được | mã của lượt, mặc định `NO_DATA_FOR_PERIOD` |
| mọi lần đọc rỗng và câu trả lời không có số | `refusal` | `refused` | `NO_DATA_FOR_PERIOD` |
| không có chỗ đứng: không số, không trích đoạn nào, không đọc `describe_space`/`list_members` | `refusal` | `refused`; `failed` khi model mất | `INSUFFICIENT_EVIDENCE`, hoặc `TOOL_UNAVAILABLE` |
| còn lại | `data` hoặc `document` | `answered` | — |

Lượt không chạy bước nào (chào hỏi, hỏi về agent) không bị kiểm "chỗ đứng". `persist` ghi, trong một giao dịch có khoá
dòng câu hỏi: `qa.plan` (`steps`: `engine=agentic`, mục tiêu, suy nghĩ, các bước, dataset kèm cách đọc cho lượt sau, và
`operator`: bước hỏng, số lần replan, nhãn dataset, `stopped`, không dòng dữ liệu), `qa.answer` (văn bản, figure, khối,
trích dẫn, câu hỏi tiếp theo, mã tin cậy, envelope, `number_check`, độ trễ, phạm vi sản phẩm) và trạng thái câu hỏi. Câu
hỏi không còn mở thì không ghi gì. Mỗi figure đọc từ dataset ở đúng một phiên bản chỉ số, mang `metric_version_id`.

**Phạm vi sản phẩm dữ liệu** (`product_scope.classify`): câu trả lời trong phạm vi khi mọi figure hiện đọc một phiên bản
chỉ số thuộc một sản phẩm `active` của Data Space. Một figure đọc cách khác (SQL do model viết, một phép tính), hoặc một
figure biên nhận không phát lại được, làm câu trả lời ngoài phạm vi; khi đó mỗi figure và lưu ý nói vậy.

### 12.2 Biên nhận

Câu trả lời có số được niêm phong (`wa/receipts.seal`) trong cùng giao dịch: `qa.answer_receipt` và
`answer_receipt_figure` (mỗi figure từ query run của nó), và trigger đếm figure và băm cả biên nhận. Biên nhận của agent ghi
`compiler_version=none`, `runtime_version`, `knowledge_mode`, `knowledge_at`, các model đã gọi trong lượt và sản phẩm dữ
liệu khi trong phạm vi. Hỏi lại, từ chối và câu trả lời tài liệu không có số không có biên nhận. Lỗi niêm phong rollback
cả câu trả lời.

**Phát lại** (`wa/replay.py`, `caller_kind=receipt_replay`): [data](data.md) §5.4. Figure tính từ figure khác được tính
lại từ biểu thức, kiểm với `expr_sha256`; kết quả `differs` nêu số figure lệch.

## 13. Bộ nhớ

| Loại | Kho | Ai ghi | Planner đọc |
| --- | --- | --- | --- |
| Ngữ nghĩa nghiệp vụ | `context.*` (phiên bản chỉ số, synonym, chỉ mục giá trị, quan hệ) | người phụ trách duyệt | `<catalog>`, compiler |
| Thuật ngữ | `context.glossary_term`, lựa chọn nghĩa của từng người | người phụ trách; người hỏi chọn nghĩa cho mình | khối thuật ngữ |
| Hội thoại | `qa.question`, `qa.plan`, `qa.answer` | engine mỗi lượt | `<conversation>`, `<slots>` (§5.4) |
| Truy vấn mẫu | `context.example_query` | đề xuất rồi duyệt | `<verified_queries>`, ví dụ của `sqlgen` |
| Ghi chú nghiệp vụ | `agent.agent_memory` | ghi chú cả Data Space do người phụ trách duyệt; ghi chú riêng là của người viết | khối ghi chú |
| Bộ nhớ cá nhân | `qa.memory_fact` | agent sau mỗi lượt trả lời | `<memory>` |
| Lịch sử thực thi | `agent.agent_run`, `agent.agent_step`, `query.query_run`, biên nhận | engine theo bước | — (phát lại, eval, vận hành) |

**Bộ nhớ cá nhân** (`agentic/memory.py`). Sau một lượt `answered` mà câu hỏi có từ chỉ điều lâu dài, planner đọc lượt và đề
xuất tối đa 5 điều còn đúng về sau: `preference`, `definition`, `fact`, `feedback`. Server bỏ đề xuất chứa số lượt đã lấy
hoặc trông như secret; nói lại cùng điều thì tăng `times`, không thêm dòng. Trước khi lập kế hoạch, bộ nhớ xếp theo chữ
chung với câu hỏi (BM25), độ mới và số lần nói; 5 điều đầu vào `<memory>` kèm ngày. Định nghĩa người hỏi nói không đổi chỉ
số đã chứng nhận. Lượt eval (`eval_run_id`) và `remember=false` không ghi nhớ. Cùng một sửa sai nói 3 lần
(`correction_gate`) mở đề xuất `feedback_fix` (chuông, thẻ Chờ bạn); không bao giờ tự áp vào chỉ số, synonym hay truy vấn đã duyệt.

**Ghi chú nghiệp vụ** (`agentic/notes.py`: mục tiêu, mùa vụ, quy tắc nội bộ, cách gọi tên) đọc hết khi ít, quá 12 thì chọn
theo chữ chung với câu hỏi; ghi chú chỉ nói cách đánh giá một số, không thay số đã lấy. **Thuật ngữ** (`agentic/glossary.py`)
có định nghĩa thì đọc theo định nghĩa; nhiều nghĩa có lựa chọn của người hỏi hay nghĩa mặc định thì đọc theo đó và nói ra
(chip), không có cả hai thì hỏi lại (`_check_glossary`). Lựa chọn riêng chỉ áp cho câu của chính người đó, không cho chốt
kỳ hay phiên làm việc chung.

## 14. Hỏi lại

`wa/clarify_policy.py` là ngân sách hỏi lại, một chốt; hỏi gì là việc của planner. Mọi đường ra một câu hỏi lại đi qua
đây: `mode=ask` của planner qua `apply`, `Clarify` của `ask_user` qua `gate`. Số vòng và số lựa chọn theo `audience`:
[PRODUCT](../PRODUCT.md) §6.2. Số vòng đã dùng đếm từ các câu trả lời `kind=clarification` trong hội thoại.

- `mode=ask` không có câu hỏi thành `answer`.
- Hết vòng: `ask` thành `analyze` nếu có bước, không thì `answer`, giả định ghi vào `thought` (hiện trên dòng thời gian);
  `ask_user` hết vòng thì lượt đi tiếp với cách đọc tốt nhất của nó.
- Chỉ hỏi khi hai cách hiểu trở lên đổi chỉ số, kỳ hay phạm vi; không hỏi kiểu "có muốn đi sâu không". Chiều cắt Data
  Space không có không phải lý do hỏi lại (không có gì để chọn); `_check_cut` giữ kế hoạch khỏi cắt theo chiều khác thay.

Câu hỏi lại và lựa chọn được viết bằng tên thay cho mã (`narrate.plain_words`), lưu thành khối `markdown` và `follow_ups`,
ghi bước `ask_user`, phát sự kiện `clarification`.

## 15. Dấu vết và luồng sự kiện

### 15.1 Hợp đồng bước

Một hình cho cả sự kiện sống và bản lưu. `turn_trace.stepping()` (bước có thời lượng) và `record_step()` (bước tức thì)
phát sự kiện `activity` loại `step`:

```
{"kind": "step", "step_id": "<lượt>-s3", "seq": 3, "action": "query_metric", "title": "Truy vấn chỉ số",
 "target": "…", "chips": [{"kind": …, "label": …}], "status": "running|done|failed|skipped",
 "started_at": "…", "duration_ms": 123, "detail": {…}, "summary": "…", "parent": null}
```

- `step_id` không đổi giữa lúc chạy và lúc xong; `seq` là thứ tự công việc thật diễn ra. `title` mặc định lấy từ
  `turn_trace.ACTIONS`; action không có trong bảng thì loại `plan`, `title` là tên action. `detail` chỉ có ở sự kiện kết
  thúc; `summary` nói vì sao bước hỏng hay bị bỏ.
- **Không có SQL** trong bước hay khối câu trả lời ([D64](../DECISIONS.md)): khoá `sql`, `sql_executed`, `sql_generated`,
  `compiled_sql` bị bỏ trước khi lưu hay phát. Bước mang `query_run_id`; SQL đọc qua `GET /v1/query-runs/{id}/sql`.
- Bước công cụ có `detail.tool`, `detail.args` (mã của `analyze` được hiện) và `detail.said`: điều bước tìm được, server
  viết từ kết quả (`agentic/narrate.py`), không do model, không mã bảng hay chỉ số, không lỗi thô.
- Lần gọi model là loại `llm_call`, không có nội dung (vai, model, token vào ra, độ trễ, có trả lời không), lồng dưới bước
  nó phục vụ.

| Action agent ghi | Khi |
| --- | --- |
| `plan`, `replan`, `review` | lập, sửa, rà kế hoạch (`plan` có `goal`, `thought`, `mode`, các bước) |
| `plan_check` | kế hoạch không hợp lệ trước `act` |
| `check_glossary`, `check_named`, `check_combined`, `check_cut`, `check_family`, `check_scope`, `check_args` | một chốt của §6.3 bắt được điều gì |
| tên công cụ (`analyze` ghi là `run_python`) | một bước của kế hoạch |
| `compare_targets` | so với mục tiêu |
| `write_answer`, `review_answer`, `rewrite_answer` | viết, rà, viết lại câu trả lời |
| `recheck`, `refuse` | cổng gửi lý do về replanner, hoặc từ chối |
| `ask_user`, `remember` | hỏi lại; ghi nhớ sau lượt |

**Lưu.** Lượt là một `agent.agent_run` của agent dựng sẵn "Agent Hỏi đáp" (`trigger_ref = question:<id>`), ghi `running`
khi bắt đầu. Mỗi `agent.agent_step` ghi ngay khi bước xong (`name = action`, `output.detail`, `output._view` giữ `title`,
`target`, `chips`); lần gọi model ghi cùng bước kế tiếp. Cuối lượt run nhận kết cục, chi phí, token, `stop_reason`. Ghi
dấu vết hỏng chỉ ghi log. `GET /v1/questions/{id}/steps` trả các bước đã lưu của lượt mới nhất, chỉ cho người hỏi, cả khi
lượt còn chạy; bước đang chạy chỉ có trên luồng sự kiện.

**Run bị bỏ dở.** Worker chết giữa lượt thì run ở lại `running`. Có hai cách nó được đóng thành `failed`, `stop_reason
error`, `error WorkerInterrupted` (`turn_trace.interrupted`):
- Sự kiện được giao lại: lượt mới đóng run cũ trước khi mở run của nó.
- Việc dọn hằng giờ (`housekeeping.abandoned_runs`) đóng run của câu hỏi đã hết mở (câu trả lời đã ghi nhưng dấu vết
  chưa ghi), và run bắt đầu đã hơn một giờ (sự kiện của nó đã chết). Việc dọn này cũng đóng run của executor (`runs.py`)
  khi sự kiện `run.status_changed` cuối của nó đã chết và nó không còn sự kiện nào chờ.

Câu hỏi giữ trạng thái của nó. Khi sự kiện được phát lại, lượt chạy lại từ đầu.

### 15.2 Luồng sự kiện

Worker phát lên cầu Redis (`wa/progress.publish`); api phục vụ `GET /v1/questions/{id}/stream` (SSE, [api](api.md)).
`agentic/stream_contract.py` chia sự kiện thành ba kênh:

| Kênh | Sự kiện | Nghĩa |
| --- | --- | --- |
| commentary | `planning`, `plan`, `progress`, `activity`, `block` | tiến trình để đọc lướt, không bao giờ là nguồn sự thật duy nhất |
| interrupt | `clarification` | lượt dừng chờ người |
| final | `answer`, `done`, `cancelled`, `error` | đóng lượt, tự đủ |

`progress` mang `phase` và một dòng tiếng Việt (`progress_message`) lấy từ mục tiêu hay `instruction` của bước, không bao
giờ tên công cụ ("Đang lập kế hoạch phân tích…", "Kế hoạch: …", "Đang làm: …", "Đang soạn câu trả lời…"). Sự kiện cuối
(`final_payload`) tự đủ để vẽ, không chờ `GET /v1/answers/{id}`: `question_id`, `answer_id`, `kind`, `status`,
`headline`, `text`, `blocks`, `trust_summary`, `trust_code`. Hỏi lại phát `clarification`, kết cục khác phát `answer`;
sau đó `done`.

## 16. Model theo vai

Agent gọi model qua LiteLLM theo vai (`wa/llm.py`, `deploy/docker/litellm/config.yaml`): `planner` cho planner,
replanner, executor, reviewer kế hoạch, các chốt của §6.3, chuyên gia, kiểm SQL bằng model, trích bộ nhớ, ghép mục tiêu;
`responder` cho reporter, reviewer và viết lại bản nháp; `text_to_sql` cho ứng viên SQL khám phá và sửa chúng.

`wa/model_profile.py` đọc hồ sơ model của mỗi vai từ `model_info` của alias (LiteLLM `/model/info`), rồi
`LLM_MODEL_PROFILES` (JSON theo vai) để thử một giá trị mà không deploy lại; khoá thiếu giữ mặc định của model tham chiếu
(cửa sổ 16 384 token). Khoá: `max_input_tokens`, `max_output_tokens`; `dataagent_profile` (tên in trong `make
agent-eval`); `dataagent_structured_output` (`json_schema`: giải mã ràng buộc hoặc structured output gốc; `prompt`: schema
trong prompt, kiểm và sửa một lần); `dataagent_think_tags` (bỏ `<think>…</think>` trước khi đọc JSON);
`dataagent_reasoning_effort`; `dataagent_send_temperature`; `dataagent_timeout_s`. `llm.py` cắt `max_tokens` theo chỗ còn
trong cửa sổ, ước lượng từ tỷ lệ token trên ký tự của lần gọi trước cùng vai. `model_profile.grown` cho các trần của prompt
lớn theo cửa sổ của vai `planner`, có chặn trên. Hồ sơ đọc lại mỗi phút; trong các deployment của một vai, deployment
có `order` nhỏ nhất (cái LiteLLM phục vụ) quyết định. Đổi model cho một lần deploy: `LLM_ROLE_MODELS` (`CLAUDE.md`,
[RUNBOOK](../RUNBOOK.md)); đổi lúc chạy từ màn Quản trị > Mô hình AI: deployment `order` 1 qua `/model/new` của LiteLLM
(D117, [spec](../specs/2026-12-28-ai-providers.md)).

Worker gọi LiteLLM bằng virtual key `LITELLM_WORKER_KEY` (chỉ route suy luận và model của các vai). Mỗi lời gọi đọc
header `x-litellm-model-id` (deployment đã trả lời) và ghi `frontier` vào `models` của turn trace theo
`model_info.dataagent_frontier` của deployment đó; receipt có `frontier_used` khi một lời gọi như vậy có mặt.

## 17. Agent gọi agent và nghỉ hưu

Agent gọi agent khai bằng trigger `agent_call`; đích là `condition.agent_id`. `PUT /v1/agents/{id}/triggers` từ
chối đích đã nghỉ hưu hoặc ngoài Data Space (422). `:retire` từ chối khi agent còn lượt đang chạy hoặc còn là đích của
một trigger `agent_call` đang bật (409, kèm lý do); caller không thể gọi (đã nghỉ hưu hoặc trigger tắt) không chặn.
Chưa có runtime tạo lượt con hay kích trigger này (AE-31): trang Agent → Agent đọc `has_children` và cây nhiệm vụ.


## 18. Mẫu agent, sao chép và chạy thử mục tiêu

**Mẫu agent** (`modules/agent/templates.py`) theo mẫu Prototype: mẫu là một bản chụp bất biến cấu hình của agent, agent
mới là một bản sao rồi đi đường riêng, nên sửa hay cho nghỉ hưu agent gốc không đụng tới mẫu.

- Bản chụp (`TemplateConfig`) gồm `goal`, `skill_ids`, `autonomy`, `checkpoints`, `denied_actions`, `limits`,
  `model_by_task`, `tools`. Không có `data_scope`, bộ nhớ, lượt chạy, ngân sách hay tài khoản: bảng
  `agent.agent_template` có CHECK `config` không chứa khoá `data_scope`, nên mẫu không mang dữ liệu ra khỏi Data Space.
  `allowed_targets` của công cụ (id trong Data Space nguồn) cũng bị bỏ khi lưu mẫu.
  Khi dùng, `instantiate` ghép bản chụp với `data_scope` rỗng, bỏ kỹ năng mà Data Space đích hay người chủ không
  dùng được, và trả id của chúng ở `skipped_skills` (bản nháp: `out_of_scope`), không bao giờ trả tên: người gọi
  không thấy kỹ năng đó. `kind` gửi lên khác `kind` của mẫu thì 422.
- Ba mẫu `builtin` (`analysis`, `reconcile`, `report`) nằm trong code, id là uuid5 của mã, và không có dòng trong bảng:
  tổ chức được tạo dưới vai `svc_org`, mà module `org` không được ghi schema `agent` (ADR-28). Danh sách và chi tiết gộp
  chúng với các dòng `org`; `use_count` của chúng đếm từ agent đã tạo ra từ chúng, kể cả agent đã xoá. Sửa hay xoá mẫu
  `builtin` trả 409, cả `PATCH` không có `If-Match`: biểu diễn của nó không có `updated_at`, và middleware ETag chỉ đòi
  `If-Match` (428) ở tài nguyên đã từng được ghi.
- Routes: `GET /v1/agent-templates` và `/{id}` (`ask`), `POST /v1/agents/{id}:save-as-template` (chủ agent hoặc
  steward; chụp phiên bản đang chạy hoặc `config_version`), `PATCH` (chỉ `name`, `description`, `If-Match`, chỉ người
  tạo; ETag băm cả `use_count`, nên ai dùng mẫu giữa lúc đọc và lúc đổi tên làm lần đổi tên đó 412, đọc lại là được)
  và `DELETE` (xoá mềm, người tạo hoặc `admin`). Chi tiết chỉ trả tên kỹ năng người xem thấy trong Data Space
  này; kỹ năng khác chỉ có id và `visible = false`. `POST /v1/agents` và `:try-agent` với `template_ref` là id mẫu
  tạo agent từ bản chụp và tăng `use_count` của mẫu `org`; bản nháp (`DraftRequest.template_ref`) không tăng.
- `POST /v1/agents/{id}:copy` tạo agent nháp trong cùng Data Space, mã và tên mới, chủ là người sao chép, cấu hình chép
  từ phiên bản đang chạy kể cả `data_scope`. Không chép trigger, bộ nhớ, ngân sách hay lượt chạy; kỹ năng `personal`
  của người khác bị bỏ và nêu id ở `skipped_skills`.
- Mọi thao tác ghi đều ghi `audit_log` và outbox (`agent_template.saved`, `agent_template.updated`,
  `agent_template.deleted`, `agent.copied`).
- `modules/agent/common.py` giữ những gì `routes.py` và `templates.py` cùng dùng (vai, outbox, chủ agent hay steward,
  phiên bản cấu hình, kỹ năng thấy được), nên hai module không import lẫn nhau.

**Chạy thử mục tiêu chưa lưu.** `POST /v1/agents/{id}/test-runs` nhận `goal` (1–4000 ký tự), lưu ở `agent_run.goal`
(CHECK `goal IS NULL OR is_test`: chỉ lượt chạy thử mới có). Worker chọn mục tiêu của một lượt bằng một hàm
(`run_goal`, mẫu Strategy): `run.goal`, rồi mục tiêu của việc nền sinh ra lượt (`background_tasks.goal_of`), rồi
`config.goal`. `RunView` và `RunSummary` trả `goal`; `GET /v1/runs` lọc được theo `is_test`. Lượt chạy thử vẫn
`is_test`: mọi công cụ ghi hoặc gửi chạy giả lập, và một lượt thử không thành phiên bản cấu hình nếu người dùng không
lưu (Prompt Studio, [ui](ui.md) §4.5). Mỗi agent chỉ có một lượt thử trong `TRIAL_BLOCKING` (`queued`, `planning`,
`running`) tại một thời điểm; lượt thứ hai trả 409 kèm `errors[0].field = "run_id"` và id lượt đang chạy, kể cả khi
lượt thứ hai là `:retry` của một lượt thử hỏng, và `:retry` lượt thử cần chủ agent hay steward như `test-runs`. `waiting_human`
và `paused` không chặn, nên tập này riêng, không dùng `ACTIVE_RUN`: mỗi lần thử tốn ngân sách.

## 19. Hỏi một agent ở Agent Chat

`POST /v1/questions` nhận `agent_id` (tuỳ chọn). Agent phải thuộc Data Space của câu hỏi và người hỏi có `ask` ở đó
(không thì 404); agent không **hỏi được** thì 409 `invalid_state`. "Hỏi được" là một vị từ (mẫu Specification,
`modules/agent/common.askable`): `status = 'running'` và có phiên bản đang chạy. Cùng vị từ lọc `GET /v1/agents?askable=true` (`askable=false` là phần còn lại),
nên danh sách của bộ chọn và kiểm của route không lệch nhau. `api` ghi `qa.question.agent_id` và
`agent_config_version` (hai cột cùng null hoặc cùng có) và hai trường đó đi theo `question.received`; `QuestionView.agent`
(`id`, `name`, `config_version`) cho màn hình nhãn "Trả lời bởi"; mỗi lượt của `GET /v1/conversations/{id}` mang
`agent_id`, nên "Hỏi lại" một lượt mở lại hỏi đúng agent đó.

- **Phạm vi từ cột của câu hỏi**, không từ payload sự kiện, nên `question.received` và `plan.edited` thu hẹp như nhau.
  Worker đọc đúng phiên bản đã ghi và đặt `data_scope = asking.config_scope(session, config)` trong `prepare`, trước khi tải lớp ngữ nghĩa; nhãn `SCOPED` (§1).
- **Chỉ thu hẹp** (bất biến 13): phạm vi của agent giao với quyền người hỏi, không bao giờ mở thêm. Người hỏi vẫn là
  `user_id` của sự kiện, không phải tài khoản của agent. Tài liệu chỉ tìm khi agent được cấp `doc.search`.
- **Không dùng** mục tiêu, autonomy, checkpoint hay `model_by_task` của agent: đó là việc agent tự làm (§18), không phải câu hỏi.
- Không đọc được phiên bản đã ghi (đã xoá, hay agent sang tổ chức khác): lượt kết thúc `failed` với `AGENT_CONFIG_ERROR`
  (503), không bao giờ trả lời không thu hẹp.
- **Câu gợi ý** (`agent.agent_def.suggested_questions`, tối đa 6 câu, 1–300 ký tự) do chủ agent hoặc steward sửa qua
  `PATCH /v1/agents/{id}` (`If-Match`). Chúng không nằm trong phiên bản cấu hình: không đổi cách agent làm việc nên không
  cần phiên bản, đánh giá hay triển khai ([DECISIONS](../DECISIONS.md) D107).

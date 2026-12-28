# Phân tích: con số, biểu đồ, sandbox, theo dõi, dự báo, báo cáo

Cách hệ thống tính và trình bày con số sau khi đã đọc dữ liệu. Vòng agent và tool ở [agent](agent.md),
nguồn và cổng chất lượng ở [data](data.md), `Figure` và `ChartSpec` trên dây ở [api](api.md), bộ bẫy biểu
đồ và scorer ở [evaluation](evaluation.md).

## 1. Nguyên tắc

### 1.1 LLM không tính số

Mọi con số người đọc thấy đều là một ô của một dataset trong workspace của lượt
(`agentic/workspace.py`), không bao giờ là chữ của mô hình. Mỗi ô có nguồn:

| Nguồn | Từ đâu | Truy vết |
| --- | --- | --- |
| `query_run` | SQL do compiler biên dịch hoặc do mô hình viết, chạy bởi `query/executor.py` | `query_run_id`, sha của SQL và của kết quả |
| tính thêm (`derived`) | `insights`, `explain_change`, `rollup_hierarchy`, `analyze` trên các dataset đã có | `query_run_ids` của các dataset vào, `code` của `analyze` |
| `table_cell` | ô bảng của tài liệu (`agentic/tools/documents.py`) | tài liệu, bảng, ô, trích dẫn |
| `forecast` | dự đoán của một phiên bản mô hình (§10.5) | `forecast_id`, `model_version_id` |

Câu chữ chỉ trỏ tới số bằng thẻ `{{F<n>}}` do `verify.fill` điền và kiểm; KPI, bảng, biểu đồ lấy giá trị từ dataset
khi server dựng block ([agent](agent.md) §10.2, §10.3).

### 1.2 Tất định trước, sandbox sau, LLM cuối

Thứ tự: compiler (so kỳ, tỷ trọng, luỹ kế), tool tất định (`insights`, `explain_change`, `rollup_hierarchy`),
rồi mới tới mã Python trong sandbox (`analyze`, §8), mã ấy vẫn qua kiểm nghĩa (§8.6). LLM chỉ viết chữ.

### 1.3 Bốn loại phát biểu

Sự kiện (số từ dataset), suy luận thống kê (`inference`), giả thuyết (`hypothesis`) và khuyến nghị
(`recommendation`) là bốn block riêng, mỗi loại một nhãn (§6). Câu nêu nguyên nhân ngoài khối giả thuyết bị xoá trước
khi lưu (`libs/language/causal.py`, `turn/compose._no_cause`); scorer causal của eval dùng chung luật đó.

### 1.4 Tái lập được

Câu trả lời, tile và báo cáo trỏ tới các `query_run` đã đọc ra chúng và phiên bản dataset đã đọc; replay chạy
lại ở đúng các phiên bản đó và so từng số (§7.2, §11).

## 2. Một phép phân tích đi qua những bước nào

Hiểu câu hỏi, lập kế hoạch, đọc dữ liệu, tính, kiểm, vẽ, viết và lưu là các nút của một lượt agent ([agent](agent.md)
§3–§12). File này giữ phần tính (§3, §4, §8), kiểm và vẽ (§5) và các khối phát biểu (§6).

## 3. Engine cho từng loại phân tích

| Loại | Engine | Ở đâu |
| --- | --- | --- |
| Tổng hợp, lọc, nhóm, xếp hạng | compiler ngữ nghĩa | `semantic/compiler.py`, tool `query_metric` |
| So kỳ trước, cùng kỳ năm trước | compiler (`compare_to`) | `semantic/compare.py` |
| Tỷ trọng, luỹ kế, luỹ kế từ đầu kỳ | compiler (`analysis: share_of_total`, `running_total`), từ chối trên measure không cộng được | `semantic/analysis.py` |
| Xu hướng, chuỗi tăng/giảm, tập trung, phân bố, kỳ bất thường | tool `insights`, tất định | §4 |
| Phân rã thay đổi theo chiều hoặc theo cây chỉ số | tool `explain_change`; bước `decompose` của skill | `agentic/tools/explain.py`, `skills/decomposition.py` |
| Bất thường trong skill | bước `anomaly` của skill, MAD | `skills/anomaly.py`, `skill_runs.py` |
| Nối nhiều dataset, cửa sổ, pivot, phân vị | DuckDB trong sandbox (`sql(...)`) | §8.4 |
| Tương quan, kiểm định hai mẫu | bốn hàm `scipy.stats` trong sandbox, ra block `inference` | §8.7 |
| Cảnh báo theo dõi | luật tất định | §9 |
| Dự báo | statsforecast trong `ml-forecast` | §10 |

Gộp theo cấp bậc là tool `rollup_hierarchy`. Không dùng LLM hay pandas cho so kỳ, tỷ trọng, độ dốc, top-k,
so ngưỡng, đổi đơn vị, làm tròn, cộng dồn.

### 3.1 Hạn định nghiệp vụ (DF-28)

Một **hạn định nghiệp vụ** là bộ lọc có tên, có phiên bản, dùng lại qua nhiều chỉ số (ví dụ "Chỉ thực tế",
"Loại trừ nội bộ"). Nó là **cây điều kiện đã định kiểu** — lá là một bộ lọc `{dimension, op, values}` như bộ
lọc mặc định của metric, nhánh là `and`/`or`/`not` — nên **không có SQL thô**: compiler dịch cây sang mệnh đề
WHERE bằng sqlglot, mọi giá trị là literal được trích dẫn (`compiler.condition_of`, `compile_condition`). Một
chỉ số nêu các hạn định nó áp trong `metric_version.business_condition_codes`; compiler nối chúng bằng AND bên
cạnh bộ lọc mặc định và bộ lọc câu hỏi. Hạn định có vòng đời như metric (bản nháp → chứng nhận qua maker-checker,
OCC): `loader` chỉ nạp bản **certified**, nên chỉ số trỏ một hạn định chưa chứng nhận, hoặc có chiều người hỏi bị
che (bảng ẩn/cột mask), sẽ **gãy biên dịch** `CONTRACT_MISMATCH` thay vì đọc nhầm phạm vi. Khai báo qua YAML
semantic model (`business_conditions:` + `metric.business_conditions`, `make semantic-import`) hoặc REST
(`/v1/business-conditions`, OCC If-Match, bảo vệ phụ thuộc: không ngừng một hạn định đang được chỉ số dùng).

Chứng nhận nhẹ như relationship (UC-07-03): gửi duyệt (`:submit`) đưa bản nháp sang `pending_review` và
`semantic_review` mở một proposal; người thứ hai chấp nhận qua inbox (BR-100) thì bản thành `certified`
(bản cũ `superseded`), không chạy eval set vì hạn định chưa tác động cho tới khi một chỉ số trỏ nó. Số áp
hạn định mang `qa.answer_receipt.business_condition_version_ids` — truy về đúng phiên bản định nghĩa.

Màn **Hạn định** (`data/BUSINESS_CONDITIONS`, `features/semantics/BusinessConditionsPage`, mẫu A quản lý)
dựng cây điều kiện bằng `ConditionTreeEditor` (lá `{dimension, op, values}` + nhánh `and`/`or`/`not`, không SQL
thô), tạo bản nháp, gửi duyệt và ngừng dùng (lý do 409 hiện thành chữ); trình sửa chỉ số có ô chọn nhiều hạn
định **certified** ghi vào `metric_version.business_condition_codes`.

### 3.2 Chuẩn kiểu dữ liệu nghiệp vụ (DF-36)

Một **chuẩn kiểu dữ liệu nghiệp vụ** ("data element", `context.data_element`) khai **một chỗ** miền giá trị của
một đại lượng — kiểu nền (`text/integer/decimal/boolean/date/timestamp/enum`), đơn vị, số chữ số thập phân, định
dạng, khoảng `min/max`, độ dài, tập giá trị cho enum, regex kiểm, và một ví dụ — để dimension, measure và glossary
cùng trỏ tới một định nghĩa thay vì mỗi nơi lặp lại (ví dụ `TIEN_VND`: decimal, đơn vị đồng, 0 chữ số thập phân,
`≥ 0`). Cấp Data Space, lọc theo quyền như mọi đối tượng ngữ nghĩa. Nó là **metadata agent đọc**, không vào đường
sinh SQL/compiler.

Khai báo qua YAML semantic model (`data_elements:`, `make semantic-import`); **viết như đọc** giống dimension/measure
(không có vòng duyệt riêng, khớp theo `code`, import ghi thẳng `active`). Planner đọc các bản `active` làm từ vựng
miền-giá-trị (`worker_agent/agentic/data_elements.py`, block `<data_elements>` cạnh `<glossary>`): nó nhờ đó biết
"số tiền" tính bằng đồng, không âm, hay một mã trạng thái thuộc tập cố định khi đọc câu hỏi và viết câu trả lời.

Một measure hay dimension **nêu** chuẩn kiểu dữ liệu nó mang qua `data_element: CODE` trong YAML (DF-36b):
`semantic_measure.data_element_id`/`semantic_dimension.data_element_id` (FK nullable), giải mã khi nhập, xuất lại
thành code; FK không vào đường biên dịch (chỉ metadata agent/FE đọc).

Steward cũng quản qua REST (nhóm "Lớp ngữ cảnh", capability `steward`/`ask`): `GET/POST /v1/data-elements`,
`GET/PATCH /v1/data-elements/{id}`, `POST /v1/data-elements/{id}:retire`. Tạo ghi thẳng `active` (viết như đọc);
`:retire` bị từ chối `409 in_use` khi còn measure/dimension `data_element_id` trỏ tới (guard tham chiếu, soi theo
`ConstraintReferenceGuard` của qOntology). Màn quản lý ở `frontend/src/features/semantics/DataElementsPage.tsx`
(điều hướng Dữ liệu › Ngữ nghĩa › Chuẩn kiểu dữ liệu): bảng có tìm/lọc/trang, hộp thoại tạo·sửa, ngừng dùng.

## 4. Tool `insights`

`agentic/tools/insights.py` đọc một dataset có một thước đo theo một chiều bằng cùng mã đọc kết quả
`answer/insights.py`. Không mô hình, không sandbox.

- Đầu vào: `dataset`, `measure` (mặc định cột số cuối), `by` (mặc định cột chiều đầu). Dataset chia theo hơn
  một chiều bị từ chối, kèm lý do để lọc lại.
- Theo thời gian: thay đổi kỳ cuối và phần trăm, thay đổi cả giai đoạn, độ dốc trung bình (từ 4 kỳ), chuỗi
  cùng chiều (từ 3 kỳ). Các dòng được xếp theo thời gian trước khi đọc (`blocks.time_order`).
- Theo nhóm: cao nhất, thấp nhất, chênh lệch, gấp mấy lần, phần của nhóm đầu và ba nhóm đầu (chỉ khi
  chỉ số cộng được, additivity `full` hoặc `semi`; từ 5 nhóm), nhóm tách ra hay giảm đều.
- Kỳ bất thường: `skills/anomaly.find_outliers`, |robust z| > 3,5, từ 5 kỳ. Câu ra luôn kèm "quan sát thống
  kê, không phải nguyên nhân".
- Ra: một dataset mới `Nhận định: …` với ba cột (nhận định, giá trị, biểu thức). Biểu thức viết trên thành
  viên của dataset vào (`(Doanh thu[2013-12] - Doanh thu[2013-11]) / Doanh thu[2013-11] * 100`), để tính lại
  được. Nhãn `derived` khi dataset vào là `certified` hoặc `verified`, còn lại giữ nhãn của dataset vào.

## 5. Biểu đồ

### 5.1 Chọn loại biểu đồ

Trong Hỏi đáp, reporter chọn `chart_type` theo luật của prompt (`agentic/prompts.py`): `line` khi trục x là
thời gian và câu hỏi hỏi diễn biến; `bar` để so sánh hạng mục và xếp hạng, kể cả nhãn dài; `pie` chỉ khi là
cơ cấu của một tổng, 2–8 hạng mục, một thước đo, không số âm; `area` như line khi nhấn tích luỹ; `scatter` khi
cả hai trục là số; `composed` cho hai thước đo khác đơn vị. Một dòng hoặc một số thì dùng `kpi`.

Server kiểm lựa chọn với dữ liệu (`blocks.fitting_charts`, `CHART_ROLES`): mỗi loại có yêu cầu về kiểu trục x,
số thước đo và số dòng (pie: hạng mục, một thước đo, 2–8 dòng, không âm). Loại mô hình chọn không hợp thì
server lấy loại hợp đầu tiên. Không loại nào hợp thì vẽ bảng. Hai đơn vị thì chuỗi thứ hai sang trục phải của
một `composed`. Trục thời gian luôn được xếp theo thời gian.

Lượt chạy của agent theo lịch (`runs.py`) hỏi agent, nên giữ biểu đồ agent vẽ như Hỏi đáp.

### 5.2 Bộ kiểm biểu đồ

`answer/chart_check.py` đọc biểu đồ cùng dữ liệu của nó và khai báo additivity của measure, không mô hình.
Gọi ở hai chỗ: `agentic/blocks.materialize` (Hỏi đáp, cả lượt chạy agent) và `tiles.py` (tile biểu đồ). `block`: không vẽ, server vẽ bảng và thêm callout nêu lý do. `warn`: vẽ kèm ghi
chú. `CHART_CHECK=off` tắt bộ kiểm.

| Mã | Mức | Khi nào |
| --- | --- | --- |
| `CONSTANT_MEASURE` | block | từ 3 điểm trở lên mà chuỗi chỉ có một giá trị |
| `NON_ADDITIVE_SHARE` | block | pie hoặc chồng phần trăm trên measure additivity `none` |
| `NON_ADDITIVE_SUM` | block | chồng thành tổng trên measure `none`, hoặc area chồng theo thời gian của số dư (`semi`) |
| `DUPLICATE_COLUMNS` | block | hai chuỗi trùng nhãn hoặc trùng giá trị |
| `GRAIN_MISMATCH` | block | hạt thời gian của trục khác hạt câu hỏi hỏi |
| `PIE_NEGATIVE` | block | pie có giá trị âm |
| `TOO_MANY_CATEGORIES` | warn / block | pie quá 8 phần (warn); bar hoặc line trên hạng mục quá 40 nhóm (block) |
| `MIXED_SCALE` | block | khác đơn vị khi chồng, quá hai đơn vị, hoặc hai đơn vị trên cùng một trục |
| `NO_TIME_ORDER` | block | trục thời gian chưa xếp, hoặc lẫn giá trị không phải kỳ |
| `HIDDEN_AXIS` | warn | nhãn trục bị ẩn hoặc rỗng |
| `AMBIGUOUS_LABEL` | warn | tên chuỗi không nói là số gì và không có đơn vị |

### 5.3 Đề xuất sửa khai báo

Khi lỗi additivity do khai báo (measure khai cộng được mà SQL là đếm phân biệt hay tỷ lệ), issue mang
`proposal` kiểu `measure_additivity`. `turn/compose._chart_said` gửi đề xuất qua `chart_proposals` (chuông, thẻ Chờ bạn);
chấp nhận thì `reviews.py` sửa khai báo. Bộ kiểm không tự sửa lớp ngữ nghĩa.

## 6. Khối phát biểu

| Block | Nội dung | Nhãn | Ràng buộc |
| --- | --- | --- | --- |
| `kpi`, `table`, `chart` | sự kiện từ dataset | nhãn của dataset | giá trị do server đọc từ dataset; kpi trên dataset nhiều dòng phải chỉ rõ dòng và không được gọi một dòng là "tổng" |
| `insights` | 2–5 nhận định ngắn có tone | — | mỗi câu qua `verify.fill` và bỏ câu nguyên nhân |
| `inference` | thống kê, p-value, phương pháp, dòng kết quả | "Suy luận thống kê" | chỉ từ dataset `analyze` đã chạy kiểm định; luôn kèm câu "tương quan không phải nhân quả"; không bao giờ là kpi hay chart |
| `hypothesis` | tối đa 3 giả thuyết, mỗi cái một câu hỏi để kiểm | "Giả thuyết" | chỗ duy nhất được nêu nguyên nhân; không có chữ số; nút "Kiểm tra" hỏi câu đó như lượt tiếp |
| `recommendation` | hành động, điều kiện, chỉ số theo dõi | "Khuyến nghị" | mỗi trường qua `verify.fill`; bỏ câu nguyên nhân |
| `callout` | cảnh báo chất lượng, độ tươi, biểu đồ bị chặn | — | số trong nội dung cũng qua `verify.fill` |
| `markdown`, `follow_ups`, `code` | lời kể, câu hỏi tiếp, mã của `analyze` | — | lời kể qua `verify.fill` |

## 7. Số tính thêm: nhãn, biên nhận, replay

### 7.1 Nhãn `DERIVED`

Dataset tính thêm đọc thành `TrustCode.DERIVED`; quy tắc nhãn của figure và câu trả lời ở [agent](agent.md) §11.
Tính toán không nâng nhãn: `insights`, `rollup_hierarchy` và `explain_change` chỉ cho `derived` khi đầu vào đã chứng
nhận hoặc đã duyệt. Dự báo luôn `EXPLORATORY` (§10.5).

### 7.2 Biên nhận và replay

Niêm phong và phạm vi data product: [agent](agent.md) §12. Mỗi figure một dòng `source_kind=query_run` (sha của
SQL, sha của kết quả, thời điểm dữ liệu); figure tính thêm trỏ về query run của dataset vào. Replay: [data](data.md)
§5.4; figure của agent không ghi ô, nên giá trị được tìm trong các dòng chạy lại ở đúng độ chính xác của biên nhận.

### 7.3 `qa.compute_run`

Bảng giữ mã đã tính các figure dẫn xuất: `runtime ∈ {insights, decomposition, pandas, duckdb}`, `code_sha256`,
`code_object_key`, `input_refs`, `lib_versions`, `output_sha256`, `duration_ms`. Replay đánh giá lại `expr` của figure `source_kind=compute_run` trên các giá trị
đã chạy lại, và báo khi mã đã đổi (`compute_runs.CODE_SHA256` là sha của `answer/insights.py` và
`answer/thresholds.py`). Lượt agent không ghi `compute_run` (AL-19).

### 7.4 Lỗi và thử lại

`insights` thuần, không thử lại. Lỗi của `analyze` có loại để planner biết làm gì: `CONTRACT_MISMATCH`
(chi tiết `UNIT_MISMATCH`, `NON_ADDITIVE`), mã bị kiểm tĩnh từ chối và mã chạy lỗi (kèm stdout) là `arguments`,
mô hình sửa mã hoặc khai báo. Sandbox không trả lời hoặc đang `off` là `unavailable`: planner không gọi
`analyze` lại trong lượt và trả lời từ số đã đọc. Không có thử lại tự động.

## 8. Sandbox Python

### 8.1 Chế độ

`AGENT_PYTHON_SANDBOX` (`agentic/tools/analyze.mode`): `off` (mặc định), `service` (pod `python-sandbox` ở
`AGENT_SANDBOX_URL`, cụm dev và production chạy chế độ này) hoặc `local` (tiến trình con của worker, cho bản
cài tin cậy). `service` mà thiếu URL là `off`, không bao giờ rơi về `local`.

### 8.2 Biên pod

`services/python_sandbox/main.py` nhận `POST /run`, chạy một lượt mỗi lần (`BoundedSemaphore`, mở rộng bằng
replica). Pod không có mạng ra (NetworkPolicy chỉ cho worker-agent vào), không secret, không token service
account, root filesystem chỉ đọc với `/tmp` trong bộ nhớ, user không phải root, bỏ mọi capability, seccomp
`RuntimeDefault` (`deploy/k8s/*/service/python-sandbox.yaml`). Pod chạy bằng runtime mặc định của cụm:
gVisor chưa triển khai (PL-10). Nguồn SQL và credential không bao giờ vào pod: chỉ dataset đã đọc.

### 8.3 Vận chuyển

Worker gửi mã và các dataset dạng khung `application/x-dataagent-sandbox` (`libs/code_sandbox/wire.py`): header
JSON giữ mã và tên dataset, mỗi dataset là một luồng Arrow IPC nén zstd (`libs/snapshot/ipc.py`). Body JSON cũ
vẫn chạy với `AGENT_SANDBOX_TRANSPORT=json`. Pod luôn trả JSON: worker không giải nén một luồng do mã chưa tin
cậy viết. Client (`libs/code_sandbox/client.py`) giới hạn câu trả lời 8 MiB, 200 cột, 2 000 dòng, và kiểm
hình dạng trước khi dùng.

### 8.4 Kiểm tĩnh và DuckDB khoá cấu hình

`libs/code_sandbox/local.check` chạy ở worker rồi chạy lại trong pod: chỉ import `pandas`, `numpy` (nguyên
module), `math`, `statistics`, `datetime`, `json`, `re`, `collections`, `itertools`, `functools`, `decimal`;
cấm `open`, `exec`, `eval`, `__import__`, `getattr` và các thuộc tính đọc ghi file, mạng hoặc dẫn về globals.
Mã không import được `duckdb`. Nó có hàm `sql("SELECT … FROM d1 JOIN d2 …")` trả DataFrame
(`libs/code_sandbox/duck.py`): kết nối trong bộ nhớ, `memory_limit` 256 MB, một luồng, không file tạm, không
truy cập ngoài, `LocalFileSystem` tắt, không extension, rồi `lock_configuration=true`. Câu SQL chứa `ATTACH`,
`INSTALL`, `LOAD`, `COPY`, `EXPORT`, `PRAGMA`, `SET`, `read_*`… bị từ chối trước khi DuckDB đọc.

### 8.5 Giới hạn

Mỗi lượt là một trình thông dịch con không biến môi trường, trong thư mục tạm: CPU 15 s, wall 20 s, bộ nhớ
1 GiB (mã gọi `sql()` có không gian địa chỉ 8 GiB vì DuckDB đặt trước, nhưng bộ nhớ ghi được giữ ở 1,5 GiB),
kết quả tối đa 2 000 dòng, stdout 4 000 ký tự. Bước Python của skill được tối đa 120 s, 4 GiB
(`SKILL_LIMITS`). Không lời gọi nào được nhiều hơn, và không vượt bộ nhớ của pod.

### 8.6 Kiểm nghĩa đầu ra

`agentic/tools/output_check.py`, tất định:
- Trước khi chạy, từ AST và SQL trong `sql()`: cấm cộng, luỹ kế hay tỷ trọng trên dataset có additivity
  `none` (`NON_ADDITIVE`), cấm cộng trừ cột của hai dataset khác đơn vị (`UNIT_MISMATCH`).
- Sau khi chạy, với `outputs` mô hình khai (tên, phép tính, đơn vị, cột nguồn `d1.Tên cột`): mọi cột khai có
  mặt, cột tổng, tỷ trọng, trung bình là số, tổng hay hiệu không lấy từ hai đơn vị (tỷ lệ thì được).
- Dataset không có reading (SQL do mô hình viết) không có additivity khai báo, nên không bị từ chối vì nó.

Dataset ra mang nhãn `derived`, `code` để hiện ở block `code`, đơn vị theo khai báo, và `summable` sai khi một
đầu vào không cộng được.

### 8.7 Thống kê suy luận

Mã được `from scipy.stats import pearsonr | spearmanr | ttest_ind | mannwhitneyu`, không gì khác của scipy
(`SCIPY_STATS=off` tắt). Dataset chạy các kiểm định đó được đánh dấu `inference` và chỉ hiện ở block
`inference` (§6).

## 9. Theo dõi chỉ số

### 9.1 Luật và chạy thử

Ba loại luật (`monitor_backtests.py`): `threshold` (vượt ngưỡng, `answer/thresholds.py` quyết, dải cảnh báo
sớm không bắn), `change_vs_previous` (một thành viên đổi quá `value` phần trăm theo `direction` so kỳ trước),
`seasonal_anomaly` (thay đổi so kỳ trước trừ thay đổi cùng kỳ năm trước, so với các kỳ cũ bằng robust z;
nhạy thấp 4,5, vừa 3,5, cao 2,5; cần 6 kỳ lịch sử). Tạo hay sửa luật, hoặc `:backtest`, chạy thử trên 12 kỳ đầy
đủ gần nhất. Bắn hơn 30% số kỳ thì api cảnh báo ồn.

### 9.2 Chạy theo lịch

`schedules/targets.py` giữ một Temporal Schedule cho mỗi monitor đang chạy (kind `monitor`, cron theo múi giờ
của tổ chức). Mỗi lần bắn gọi `monitor_runs.evaluate`. Chỉ số đang hiệu lực được đọc tại chỗ với quyền của
chủ monitor, chia theo kỳ và theo chiều tách của monitor. Luật được xét trên kỳ đầy đủ cuối cùng có số, bằng
đúng hàm xét của chạy thử (`figures_at`). Query ghi `caller_kind=eval` với id của monitor.

### 9.3 Cảnh báo

- Cổng chất lượng đi trước: dữ liệu bị giữ lại thì không xét, kết quả `skipped QUALITY_BLOCKED`, và chủ
  monitor nhận một cảnh báo `data_stale` mỗi ngày.
- Một cảnh báo cho mỗi monitor và kỳ (`dedup_key` = nhãn kỳ). Nó giữ mọi thành viên đã bắn, mỗi thành viên
  một figure có `query_run_id`. Thành viên đã có trong cảnh báo của kỳ thì không bắn lại; thành viên bắn sau
  trong kỳ được nhập vào cảnh báo đang mở (`occurrences + 1`).
- Cảnh báo mới chờ hết `cooldown_hours` của luật (mặc định 24 giờ) kể từ cảnh báo chỉ số trước.
- Cảnh báo và sự kiện `alert.fired` trên `monitor.outbox` ghi trong một giao dịch dưới khoá dòng monitor.

**Người đọc thấy gì.** Số của cảnh báo được đọc với quyền của chủ monitor. Ở mọi nơi cảnh báo hiện ra, luật
cho người đọc R là một:
- Nơi hiện ra: danh sách và trang cảnh báo, `:ack`, `:assign`, `:close`, `:reopen`, thông báo `alert.fired`,
  bản tin, phiên điều tra.
- Chỉ số **bị chặn** với R thì R không thấy cảnh báo: không có trong danh sách, 404 khi mở hay thao tác, không
  có thông báo, không mở phiên điều tra. Người được giao một cảnh báo mà về sau bị chặn cũng nhận 404, và cảnh
  báo giữ `assigned` để giao lại.
- R **thấy ít hơn** và không phải chủ monitor thì cảnh báo `metric` mất số. `summary` chỉ còn chỉ số, kỳ và
  luật (`libs/contracts/v1/alert.py`, nơi định dạng summary được viết và cắt). `value` và `explanation` là
  null; `threshold_value` giữ nguyên.
- Worker (`alert_readers.py`): bị chặn là chỉ số trong `blocked_metric_ids`, hoặc không biên dịch được trên
  những gì R đọc được. Thấy ít hơn là `sees_less` với vai agent hay vai người.
- Api (`monitor/support.reader_limits`): bị chặn là một chính sách cột trên bảng chỉ số đọc, hay một chính sách
  che trên cột mà measure của nó đọc. Khi có chính sách nào áp cho R mà không lần ra chỉ số đọc bảng nào, chỉ
  số cũng bị chặn. Bảng chỉ số đọc gồm bảng của các measure, và bảng của các chiều mà bộ lọc mặc định, hạn định
  nghiệp vụ hay chiều thời gian của nó lọc theo (`context/public.metric_reads`). Phần nào không lần ra được thì
  chỉ số bị chặn. Các chính sách được tính với vai người (`governance/public.metric_limits`). Thấy ít hơn là R có row scope (`org/public.row_scoped`), hoặc một chính sách
  dòng trên bảng chỉ số đọc.
- Forecast dùng cùng luật chặn đó.

### 9.4 Giải thích bằng mô hình

Luật quyết, mô hình chỉ giải thích (bất biến 11). Chỉ sau khi cảnh báo đã commit, mô hình (vai `responder`,
`answer/narrator.py`) viết 2–3 câu từ chính các figure của cảnh báo, mỗi số dạng thẻ. Số không truy được và
câu nêu nguyên nhân bị bỏ. Đoạn văn lưu ở `monitor.alert.explanation`, chỉ khi cảnh báo vẫn giữ đúng các
figure đã dùng để viết. Không mô hình hoặc không câu nào qua kiểm thì không có giải thích; cảnh báo vẫn đứng.

### 9.5 Phiên bản chỉ số mới

Một phiên bản làm hỏng monitor (mất chiều nó tách hay lọc, đổi đơn vị) không được chứng nhận
(`metric_changes.py`). Khi một phiên bản mới được chứng nhận thay phiên bản cũ, `monitor_versions.py` tạm dừng
mọi monitor đang chạy của chỉ số, `paused_reason` nêu phiên bản mới, và chủ monitor nhận đề xuất ở thẻ Chờ bạn của chuông:
"Chuyển sang phiên bản mới" bật lại monitor trên định nghĩa mới, "Giữ tạm dừng" để nguyên.

### 9.6 Điều tra từ cảnh báo

- `POST /v1/workspaces` với `created_from=alert` tạo một phiên điều tra. Api hỏi `monitor/public.alert_subject`
  chỉ số, kỳ và chiều tách của cảnh báo, trong Data Space của người gọi. Mô tả của phiên là summary như người
  gọi được thấy (§9.3).
- Kế hoạch dựng bằng `libs/contracts/v1/investigation.py`, api và worker dùng chung. Bước `s1`
  `query_metric` lấy kỳ này so kỳ trước, theo chiều tách nếu có. Bước `s2` `explain_change` phân rã chênh lệch
  theo mọi chiều người hỏi được cắt.
- Không gì chạy cho tới khi người dùng bấm "Chạy điều tra". Nút mở Hỏi đáp trong hội thoại mới gắn
  `workspace_id`; api kiểm người hỏi xem được phiên.
- Câu đầu của hội thoại đó chạy kế hoạch dựng lại từ cảnh báo (`agentic/investigation.prepared`, route
  `INVESTIGATION`). Kế hoạch đọc từ `created_from_ref`, không từ `params` mà người sửa phiên đổi được. Nó được
  kiểm như kế hoạch của planner; không còn hợp lệ thì planner lập kế hoạch. Câu sau lập kế hoạch bình thường.

### 9.7 Bản tin theo lịch sự kiện

Không có bộ soạn bản tin trước kỳ: không worker nào nhận `event_bulletin.requested`. Route yêu cầu bản tin
(`api/modules/monitor/calendars.py`) kiểm trạng thái rồi từ chối, không ghi bản tin.

## 10. Dự báo

### 10.1 Khối triển khai

`services/ml_forecast` (`POST /fit`, biên pod ở [ARCHITECTURE](../ARCHITECTURE.md) §1, §6.1) nhận chuỗi (tối đa 600
điểm), tần suất và tầm (tối đa 60), trả `FitResult`, một lần fit mỗi lúc. Mã fit thuần tính toán ở `libs/forecast_fit`; worker gọi
`forecast_fit.service.fit_series`, qua dịch vụ khi có `FORECAST_SERVICE_URL` (ảnh worker không có
statsforecast nên luôn đặt), trong tiến trình khi không. Worker-agent điều phối (`forecasting.py`): đọc chuỗi,
ghi phiên bản, mở đề xuất.

### 10.2 Huấn luyện một job

`forecast.job.state_changed` trạng thái `queued` (mô hình mới, huấn luyện lại, hoặc câu hỏi chưa có dự báo
hiện hành) đi qua các bước:

1. `preparing`: tìm mô hình của job.
2. Đọc chuỗi qua compiler và executor, tại chỗ, **với quyền của chủ chỉ số** và các chính sách dòng, cột của
   họ. Phạm vi của mô hình làm bộ lọc, chia theo chiều thời gian ở tần suất của mô hình, mọi kỳ đầy đủ trước
   `cutoff_at`. Bảng có cột thời điểm ghi được đọc as-of `cutoff_at`. Kỳ trống là 0 chỉ với chỉ số cộng được
   theo thời gian; khoảng trống khác làm job thất bại, nêu kỳ. Kỳ cuối dữ liệu dừng giữa chừng bị bỏ và ghi
   vào giới hạn. Dưới 24 kỳ thì thất bại.
3. `training`: gửi chuỗi sang `ml-forecast` (§10.3).
4. `backtesting`: một giao dịch ghi `model_version` nháp (thẻ mô hình §10.4), `backtest_run`, các dự đoán
   `is_experimental`, nộp phiên bản cho chủ chỉ số (`pending_approval`, `forecast.model_version.submitted`),
   rồi đặt job `ready`.

Mỗi lần đổi trạng thái là một sự kiện ghi cùng giao dịch; job không ở trạng thái bước chờ thì bước không ghi
gì. Tham số đã fit lưu MinIO (`da-forecast-models`) và `model_version.params`.

### 10.3 Backtest và chọn mô hình

`libs/forecast_fit/backtest.py`:
- Năm ứng viên statsforecast: `naive`, `seasonal_naive`, AutoETS, AutoTheta, AutoARIMA; mùa 12 (tháng), 4 (quý).
- Rolling origin, bước 1, tầm bằng tầm của job, tối đa 12 mốc. **Ít hơn 6 mốc thì từ chối** và nêu tầm dự
  báo dài nhất chuỗi cho phép. Cửa sổ huấn luyện ngắn nhất 12 kỳ.
- Đo MASE (chia cho sai số seasonal naive trong mẫu), sMAPE, độ phủ khoảng 80% và 95%, MASE trong mẫu.
- Hai baseline được đo nhưng không bao giờ được chọn. Chỉ ứng viên có **MASE < 1** mới được xét; không ai đạt
  thì job thất bại: "Không mô hình nào tốt hơn cách đoán theo mùa (seasonal naive)".
- Ứng viên còn phải qua cổng phát hành (`guard.py`, BR-172): MASE trong mẫu dương ở 4 chữ số, MASE backtest
  không quá hai lần MASE trong mẫu. Chọn MASE thấp nhất trong số đạt.
- Khoảng 80% và 95% lấy từ chính mô hình khi statsforecast cho, không thì conformal từ sai số backtest.
  `interval_method` ghi cách nào. Các khoảng được kẹp để lồng nhau quanh điểm dự báo.

### 10.4 Thẻ mô hình và phát hành

Thẻ (`model_card`) ghi thuật toán, khoảng dữ liệu huấn luyện, số điểm, bảng backtest, giới hạn (dữ liệu dừng
ở kỳ nào), `scope_policy_hash` (dấu vân tay của tập chính sách hiệu lực của chủ chỉ số trên các bảng của chuỗi),
`series_dataset_ids` (các bảng chuỗi đã đọc) và `series_read_as` (người mà chuỗi được đọc với quyền của họ).

**Ai đọc được số của một phiên bản.** Điểm, khoảng, backtest, sai số, sổ dự báo và thẻ là hàm của chuỗi đã học,
nên chỉ người không bị giới hạn hẹp hơn chuỗi ấy mới đọc được (`libs/forecast_release/readers.may_read`, bất biến
13). Người đọc R đọc được khi một trong ba điều đúng:
1. R là `series_read_as` (thẻ cũ: chủ chỉ số hiện tại);
2. R không có row scope và không chính sách nào áp cho R trên các bảng của chuỗi;
3. R không có row scope, tập chính sách áp cho R trên các bảng ấy có cùng hash với `scope_policy_hash`, và không
   chính sách nào trong đó dùng `:user.*` (cùng chính sách nhưng mỗi người một tập dòng).

Thẻ chưa có `series_dataset_ids` (học trước 28/12/2026) thì luật 2 xét trên mọi bảng của Data Space và luật 3 không
áp, cho tới lần huấn luyện lại. Chính sách tính theo vai người đọc: vai agent ở tool (`worker_agent/forecast_readers`),
vai người ở api (`forecast/store.Reading` qua `governance/public.policies_held` và `org/public.row_scoped`). Ở api,
route trả số (`getForecast`, workbench, events, distribution, phiên bản và backtest, predictions, mục sổ dự báo)
trả 403 `policy_denied`; `createForecast` cũng vậy khi trả lại job sẵn có. Danh sách giữ dòng mà bỏ số: MASE của
mô hình, `model_card` và `params` của phiên bản, MAE tái dựng của mô hình công thức. Sổ dự báo, accuracy và
calibration chỉ tính các phiên bản đọc được.

`forecast.model_version.submitted` mở một đề xuất kiểu `forecast_model` cho chủ chỉ số. Chấp nhận thì phát hành
phiên bản bằng đúng hàm `approve` mà `:approve` của api gọi. Trigger `forecast.model_version_guard` của
database là cổng cuối.

### 10.5 Dự báo trong Hỏi đáp

Tool `forecast_metric` (`agentic/tools/forecast.py`) nhận chỉ số, tầm, tần suất và phạm vi:
- Cần một mô hình của chỉ số và phạm vi đó có phiên bản đã phát hành, không thì trả "không có mô hình dự báo
  đã phát hành". Mô hình ngôn ngữ không bao giờ chọn thuật toán. Người hỏi phải đọc được số của phiên bản ấy
  (§10.4), cả với kịch bản, không thì `forbidden`.
- Dùng lại job `ready` của phiên bản hiện hành khi tầm đủ và kỳ dự đoán đầu tiên còn ở tương lai. Không thì
  tạo một job `queued` (cùng bảng và outbox các route dự báo ghi) và chờ nó kết thúc, tối đa ETA của tần suất.
- Kết quả là dataset kỳ, mean, lo80, hi80, lo95, hi95, nhãn "Dự báo thử nghiệm, chưa phải số liệu thực"
  (`EXPLORATORY`). Mean và hai biên 95% là ba figure riêng, mang cờ `experimental`, `forecast` và
  `model_version_id`. Caveat nêu thuật toán và mốc cắt dữ liệu.

## 11. Tile và báo cáo

### 11.1 Tile

`tiles.py` chạy tile của workspace theo thứ tự phụ thuộc, với quyền của người yêu cầu. Kiểu tile: `sql`,
`table`, `question` (câu hỏi của tile hỏi agent như người hỏi, trong một hội thoại của phiên, `asking.py`;
kỳ của phiên được viết vào câu hỏi; snapshot giữ query run mà figure đọc từ đó, phiên bản metric và
dataset của các run đó), `chart` (SQL của nó hoặc dữ liệu của tile phụ thuộc đầu tiên);
`text`, `skill_run`, `agent_result` không truy vấn ở đây. Snapshot là của mọi thành viên workspace nên không
chứa giá trị, chỉ query run và tóm tắt hình dạng; giá trị đọc qua `GET /v1/query-runs/{id}/rows`, chỉ người
đã chạy query đọc được. Snapshot ghi phiên bản dataset đã đọc: cùng người, cùng SQL, cùng phiên bản với
snapshot trước là một lần replay, so sha kết quả cho `reproduced`. Tile biểu đồ qua `chart_check` (§5.2).

### 11.2 Báo cáo theo lịch

`report_runs.py` (sự kiện `report_run.requested`, từ `:run-now` hoặc lịch Temporal) dựng các tile của workspace
một lần cho mỗi nhóm quyền:
- Mỗi nhóm chạy với quyền của một người đại diện. Thành viên khác phải chạy ra đúng cùng SQL
  (`executor.bound_sql`), không thì bị loại khỏi bản đó và chủ lịch được báo.
- Mỗi bản liệt kê từng phần: tiêu đề tile, query run và dataset ở phiên bản đã đọc, để truy vết và chạy lại.
- Định dạng là `html` (mặc định, `monitor.report_schedule.formats`) và `xlsx`. Api từ chối `pdf`
  (`api/modules/monitor/schemas.py`): PDF cần trình duyệt headless và font tiếng Việt trong ảnh worker.
- Bản sao email và Teams là thẻ có tiêu đề, ngày và link, không có số hay file.
- Bản tin (`kind=digest`, `digests.py`) dựng một lần với quyền của chủ lịch, và chỉ chủ lịch đọc. Cảnh báo
  trong đó theo luật người đọc của §9.3.

### 11.3 Kết luận của báo cáo

`report_conclusion.py` viết kết luận từ chính số của báo cáo, không mô hình, không nêu nguyên nhân. Điều gì
đổi: tile có số khác lần chạy trước, kèm biến động lớn nhất. Vì sao: các thành viên đóng góp nhiều nhất vào
chênh lệch. Cần quyết gì: kiểm tra trước khi gửi bị trượt, cảnh báo còn mở, yêu cầu liên quan đang chờ duyệt.

Số của từng nhóm quyền lưu cạnh bản của nhóm đó (`report-runs/<run>/<group>.figures.json`). Không nhóm nào đọc
số của nhóm khác; dòng run (chủ lịch đọc) không giữ số.

## 12. Đo lường

Prometheus (`libs/metrics`): `dataagent_chart_check_issues_total{code,severity}`, `dataagent_compute_runs_total`
và `dataagent_compute_seconds` theo `mode`, `dataagent_causal_sentences_dropped_total`,
`dataagent_agent_tool_runs_total{tool,outcome}`. Cổng chất lượng ở [evaluation](evaluation.md).

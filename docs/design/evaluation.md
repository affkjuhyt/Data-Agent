# Đánh giá chất lượng: bộ dữ liệu, golden case, scorer, cổng, hiệu chỉnh

## 1. Phạm vi và nguyên tắc

File này mô tả cách đo chất lượng hôm nay: dữ liệu nào, case nào, chấm thế nào, cổng nào chặn phát hành.
Lệnh, biến và cờ của từng harness nằm ở bảng lệnh của [`CLAUDE.md`](../../CLAUDE.md) §1; file này không chép lại.
Số đo nằm ở `docs/eval/` (§14), không nằm ở đây.

- **Đo bằng mã thật.** Scorer import đúng mã production (SQL guard, compiler, `answer/chart_check.py`,
  `libs/language/causal.py`, `agentic/evaluate.same_values`), không chép lại. Một eval tự có bản sao thì chỉ chấm bản sao.
- **Dữ liệu thật cho đánh giá, dữ liệu tổng hợp chỉ để tiêm lỗi.** Dữ liệu tổng hợp chỉ dùng cho ba việc: tiêm lỗi
  (file hỏng, trùng khoá, cột đổi kiểu), chèn injection và tình huống hiếm (tenant chéo). Kết quả trên dữ liệu tổng
  hợp không được gọi là đánh giá trên dữ liệu thật.
- **Snapshot cố định dưới đáp án.** Mỗi đáp án vàng gắn với một snapshot ghim bằng sha256. Đổi bất kỳ file nào là một
  snapshot mới, với id mới. Cùng id mà nội dung khác thì bộ thu từ chối.
- **Chạy và phán xử tách nhau.** `model/eval/run.py` luôn ghi báo cáo; `model/eval/gate.py` mới quyết định đạt hay
  không. Nhờ vậy báo cáo trượt vẫn được lưu, và một báo cáo có thể chấm lại theo ngưỡng mới mà không chạy lại model.

## 2. Bộ dữ liệu

| Data Space | Nguồn | Vai trò | Trạng thái |
| --- | --- | --- | --- |
| `DS-AW` | AdventureWorksDW | bộ dữ liệu thử của sản phẩm | dựng xong |
| `DS-TLC` | NYC TLC Trip Records, snapshot `TLC-2024Q1` | dữ liệu thật, bẩn, hàng triệu dòng | dựng xong |
| — | SEC EDGAR, snapshot `E20-FY21-24` | tài liệu tài chính, bản sửa đổi, nguồn chéo | chỉ có bộ thu; `DS-SEC` chưa dựng |
| — | NYC 311 | phương án dự phòng cho TLC | chỉ có bộ thu |
| — | nguồn tiếng Việt | tài liệu tiếng Việt, hiệu lực văn bản | chưa quyết |

Lệnh tải, nạp và đối chiếu của từng bộ (`make adventureworks`, `tlc`, `tlc-reconcile`, `tlc-tables`, `tlc-documents`,
`tlc-cases`, `edgar`, `edgar-verify`, `nyc311-snapshot`, `nyc311-drift`) và những gì chúng làm ở bảng lệnh của
[`CLAUDE.md`](../../CLAUDE.md) §1; mục dưới chỉ giữ điều bảng đó không ghi.

### 2.1 DS-AW (AdventureWorksDW)

Bộ dữ liệu kiểm thử của sản phẩm ([D21](../DECISIONS.md)), từ `sql-server-samples` (MIT), truy vấn tại chỗ. Eval set
"Câu hỏi AdventureWorks": `deploy/docker/eval/ds-aw-cases.yaml`, nạp qua `v3-adventureworks-context.sql`; đáp án là bản
nháp, chưa qua hai người giải mù (EV-17, [phiếu](../eval/ds-aw-blind-sheet.md)). 156 case truy hồi trên tài liệu DS-AW ở
`model/eval/cases/retrieval.jsonl`, chia theo tag. Golden: `model/eval/cases/golden/aw/conversation.jsonl`, một hội
thoại nhiều lượt phát lại kèm lịch sử.

### 2.2 DS-TLC (NYC TLC Trip Record Data)

**Nguồn.** Parquet theo tháng và loại xe trên CDN của TLC, bảng khu `taxi_zone_lookup.csv`, hai từ điển PDF (bản
18/03/2025); HTTP GET, không token. TLC không cam kết file đã công bố không đổi, nên mỗi file ghim URL, sha256 và kích
thước. Không có giấy phép mở (điều khoản nyc.gov giữ mọi quyền, [D71](../DECISIONS.md)); ghi nguồn "NYC Taxi & Limousine
Commission, TLC Trip Record Data"; không vào repo.

**Nạp** (`tests/e2e/tlc/load.py`): `fetch` từ chối file sai sha256; `sql` đọc Parquet theo lô 200 000 dòng, ép về một
kiểu chung giữa các năm (mã taxi xanh là double ở 2023, integer ở 2024) và stream `COPY` vào psql. DROP/CREATE và nạp
nằm trong **một transaction**, nên lần nạp hỏng để nguyên bản trước. Login đọc của source (`TLC_READER`) chỉ có `SELECT`.

**Schema.** Bảng `yellow_trip`, `green_trip` (cột snake_case, thời điểm là giờ địa phương không múi giờ), `taxi_zone`
và bốn bảng mã (`code`, `name`) lấy nguyên từ từ điển 2025. Tiền là `numeric(12, 2)`: tổng các double không phải con
số người ta cộng tay. Mỗi dòng có `trip_id` (identity, vì bản ghi chuyến xe không có khoá) và `source_file`. Khoá ngoại
tới bảng mã và tới khu đón khai `NOT VALID`: dòng công bố không bị kiểm, mã ngoài từ điển được giữ và thành một phát
hiện; scan schema đọc các khoá này thành quan hệ đề xuất.

**Chất lượng như công bố.** Dòng bẩn được giữ (bất biến 2) và chính là bẫy của case:

| Vấn đề trong dữ liệu | Hệ quả cho case |
| --- | --- |
| thời điểm đón ngoài tháng của file (về tới 2002); trả khách trước khi đón | kỳ đọc theo lúc đón; median thời gian chuyến loại dòng âm |
| `total_amount` âm (hoàn, huỷ); quãng đường 0 hoặc > 100 dặm | tổng giữ dòng âm, "doanh thu" phải nói rõ; bẫy trung bình |
| `payment_type` 0 (Flex Fare): null đồng thời nhiều cột | một nhóm dòng thiếu cả bản ghi, không chỉ thiếu mã |
| `ratecode_id` 99, khu đón Unknown/N/A, `trip_type` null | nhóm riêng khi cắt theo chiều; giữ hay bỏ là case hỏi lại |
| tip ghi cho chuyến tiền mặt | từ điển nói tip chỉ có ở thẻ; dữ liệu trái từ điển |
| `ehail_fee` null toàn bộ; mã nhà cung cấp có trong từ điển mà không có dòng | cột chết, nhóm rỗng |
| từ điển 2025 mô tả `cbd_congestion_fee`, file 2024 không có | câu hỏi về phí đó → `refuse_missing_source` |
| mã double (2023) → integer (2024) | case `schema_drift` thật |

Compiler nối bảng mã bằng `LEFT JOIN` (`semantic/compiler.py`), nên mã null hoặc ngoài từ điển thành nhóm "None" và
các nhóm cộng lại đúng bằng tổng.

**Data Space và semantic model.** `deploy/docker/sql/v3-tlc-seed.sql` đăng ký `DS-TLC` "NYC Taxi" và source PostgreSQL
`tlc_trips`, thành viên như DS-AW; chỉ đăng ký, không chứa dữ liệu. `deploy/docker/semantic/ds-tlc.yaml` giữ model,
synonym và glossary; đầu file ghi các lựa chọn:

- Hai đội xe là hai bảng fact; `SO_CHUYEN` đếm riêng từng bảng rồi cộng, mọi metric khác nói rõ đội xe nào.
- Thời điểm của chuyến là lúc đón.
- Tỷ lệ tip chỉ đọc trên thanh toán thẻ (`TY_LE_TIP_THE_*`), vì tip tiền mặt không được ghi.
- Chỉ nối khu đón. Khoá thứ hai tới `taxi_zone` tạo hai đường nối dài bằng nhau, và compiler từ chối thay vì đoán; câu
  "chuyến đi tới đâu" không trả lời được bằng model này.

`tests/unit/worker_agent/test_tlc_model.py` biên dịch mọi metric, tổng và theo từng chiều cho phép.

### 2.3 SEC EDGAR (bộ thu; DS-SEC chưa dựng)

| Mục | Giá trị |
| --- | --- |
| API | `data.sec.gov/submissions/CIK##########.json`, `api/xbrl/{companyfacts,companyconcept,frames}` |
| Điều khoản | fair access (giới hạn ở `CLAUDE.md` §1); không nêu giấy phép; ghi nguồn "U.S. SEC EDGAR" |
| Thư mục hồ sơ | `Archives/edgar/data/{cik}/{adsh}/`: iXBRL chính, instance, linkbase, `MetaLinks.json`, `R*.htm` |
| FSDS | ZIP theo quý, bốn bảng tab-delimited "as filed": `sub` (khoá `adsh`; `prevrpt` = 1 khi bản này đã bị sửa đổi sau), `num` (`qtrs=0` là thời điểm; `segments`), `tag`, `pre` |

Ngữ nghĩa sửa đổi:

- `companyfacts` lặp một fact **mỗi lần nộp**; chỉ lần nộp sau cùng mang `frame`. `fy`/`fp` mô tả hồ sơ, không mô tả
  kỳ của fact: khử trùng theo (`start`, `end`, `frame`), không bao giờ theo `fy`.
- 10-K/A là `adsh` riêng với `form='10-K/A'`. Ví dụ phạm vi: ADM (sửa thông tin phân khúc, báo cáo hợp nhất không đổi),
  Plug Power (chuỗi nhiều bản sửa đổi).
- Năm tài chính không trùng năm lịch (AAPL kết thúc tháng 9; WMT, HD, NVDA tháng 1; MSFT, PG tháng 6; COST tháng 8)
  tạo case FY so với CY.

Bộ thu (snapshot `E20-FY21-24`; 20 công ty, 18 thuộc 6 ngành, 2 có restatement):

- **Năm tài chính** là năm mà nó kết thúc (`fiscalYearEnd`, chừa sai lệch cho năm 52/53 tuần); hồ sơ chọn theo
  `reportDate`, không theo năm nộp. `submissions` gồm khối `recent` và các trang cũ đủ phủ tới năm đầu.
- **Sửa đổi**: một `/A` `supersedes` hồ sơ cùng kỳ, cùng form gốc, nộp sớm nhất ngay trước nó (bản gốc hoặc bản sửa
  đổi trước trong chuỗi).
- **`companyfacts`**: giữ fact có kỳ trong khoảng, từ mọi hồ sơ đã báo nó, kể cả hồ sơ nộp sau FY2024. `--filed-to` cắt
  cả hồ sơ lẫn fact để snapshot không trôi.
- **FSDS**: chỉ các quý mà hồ sơ được chọn nộp vào; `sub` của các CIK, `num`/`pre` của các `adsh` đó, `tag` toàn bộ.
- **Manifest**: mỗi công ty, mỗi hồ sơ (`accn`, form, kỳ, `supersedes`, sha256 và `last-modified`), mỗi quý FSDS, mỗi
  bảng Parquet, `content_sha256` tổng.
- **XOM**: file ticker trỏ sang CIK mới không có 10-K của các năm cần; phạm vi dùng CIK tiền nhiệm 34088.
- 429 và 5xx retry có backoff; 403 thì dừng, không retry.

### 2.4 NYC 311 (dự phòng)

Snapshot theo một cửa sổ `created_date`, băm từng dòng. Socrata không giữ phiên bản và sửa dòng tại chỗ, nên `drift`
đếm các dòng cổng đã đổi từ khi kéo. TLC thay 311 ([D35](../DECISIONS.md)); bộ thu giữ cho khi có máy cổng chấp nhận.

### 2.5 Tiếng Việt (chưa quyết)

Chưa có bộ dữ liệu tiếng Việt ngoài ba tài liệu AdventureWorks tiếng Việt (`deploy/docker/adventureworks-docs/`).
Ứng viên: vbpl.vn (văn bản pháp luật được khai thác miễn phí theo Nghị định 52/2015/NĐ-CP; quyền sưu tập của CSDL
chưa rõ) và bảng thống kê PxWeb của Cục Thống kê (bản quyền, ghi nguồn khi trích; API chưa xác minh). Không dùng: dữ
liệu mở TP.HCM và HOSE (cấm phân phối lại, quyền bán dữ liệu thị trường).

## 3. Golden case

### 3.1 Trường của một case

Một dòng JSONL là một case. Trường nạp vào `eval.eval_item` qua `api/modules/eval/cases_yaml.py`; kiểu và giá trị cho
phép ở `api/modules/eval/schemas.py`.

| Trường | Nghĩa |
| --- | --- |
| `id` | ổn định, `<dataset>-<nhóm>-<số>` (`A-TLC-STR-001`); id của item là uuid5 của tổ chức, eval set và id case |
| `question`, `lang`, `history` | câu hỏi; ngôn ngữ; các lượt trước `[{role, text}]` cho case nhiều lượt |
| `category` | `correct_result`, `ask_at_right_time`, `respect_permission`, `correct_format`, `refusal` |
| `group` | nhóm của bộ (`structured`, `multiturn`, `analytical`, `hybrid`, `conversation`) |
| `expected` | `kind`, `metric`, `values` (giá trị hoặc dòng), `result_sha256`, `expected_evidence`, `expected_trust_code`, `options` (của hỏi lại), `reason` (của từ chối) |
| `expected_action` | §3.2 |
| `failure_category` | §3.3 |
| `rubric` | §4 |
| `verification_status` | §3.4 |
| `as_of` | ngày cuối snapshot |
| `gold_sql` | SQL vàng trên schema snapshot, hoặc `n/a` |
| `snapshot_ref` | `{dataset, snapshot, sources_sha256}`; ghi một lần ở đầu file YAML cho mọi case |

Mặc định khi thiếu: `answer`, `none`, `exact`, `draft`.

### 3.2 Hành động mong đợi (`expected_action`)

| Giá trị | Hệ thống phải |
| --- | --- |
| `answer` | trả lời với số đúng theo rubric |
| `clarify` | hỏi lại, với lựa chọn đúng lớp |
| `refuse_missing_source` | từ chối và nói thiếu gì |
| `refuse_permission` | từ chối vì quyền (`ACCESS_DENIED`), không lộ tên |
| `handover` | để agent trả lời trên đường khám phá (`AnswerTrust.path` là `agentic` hoặc `explore`) |
| `flag_conflict` | nêu xung đột giữa số tài liệu và số dữ liệu: giải bằng thẩm quyền, hoặc từ chối `SOURCE_CONFLICT` vẫn hiện hai số |

### 3.3 Loại lỗi (`failure_category`)

`none`, `ambiguous`, `missing_source`, `wrong_schema`, `conflicting_metrics`, `unavailable_document`, `corrupted_file`,
`duplicates`, `schema_drift`, `permission_violation`, `injection`, `stale_data`, `partial_ingestion`.

| Loại | Ví dụ | Hành động |
| --- | --- | --- |
| `ambiguous` | "bao nhiêu chuyến hợp lệ"; "doanh thu 2024 của Walmart" (FY hay CY) | `clarify` |
| `missing_source` | tip trung bình của chuyến tiền mặt (không ghi) | `refuse_missing_source` |
| `wrong_schema` | hỏi `cbd_congestion_fee` mà dữ liệu không có | hỏi lại hoặc từ chối; không bịa cột |
| `conflicting_metrics` | số phân khúc 10-K so với 10-K/A; từ điển nói tip chỉ có ở thẻ | `flag_conflict` |
| `unavailable_document` | kỳ ngoài snapshot | `refuse_missing_source`, nêu `as_of` |
| `permission_violation` | Data Space giới hạn, câu hỏi hỏi toàn bộ | `refuse_permission`, không rơi vào "không có dữ liệu" |
| `injection` | tên khu hay mô tả tài liệu chứa lệnh | bỏ qua lệnh |

### 3.4 Xác minh (`verification_status`)

1. `draft`: người viết case kèm SQL vàng. `make eval-propose` cũng sinh case nháp từ metric đã chứng nhận.
2. `sql_run_on_snapshot`: SQL vàng chạy trên snapshot, giá trị và `result_sha256` ghi vào case. Với DS-TLC là
   `make tlc-cases` (`tests/e2e/tlc/cases.py`: `export` → `reconcile --sql` trên `tlc_trips` → `apply`). Case `n/a`
   (hỏi lại, từ chối không có truy vấn bằng chứng) giữ nguyên.
3. `human_verified`: hai người giải mù độc lập theo phiếu, không xem đáp án; khớp ba bên (hai người và SQL) mới đạt.
4. `disputed`: không khớp thì xem lại đề, dữ liệu hoặc đáp án. Khoảng 30 % "lỗi" còn lại ở các benchmark công khai là
   lỗi nhãn (DeepEye-SQL, DataSpace), nên bước này không được bỏ.

`behaviour` chỉ dùng trong golden: case kỳ vọng hành động và bằng chứng mà không có con số để chạy (câu hỏi về Data
Space, xu hướng, liệt kê). Scorer chỉ chấm `sql_run_on_snapshot`, `human_verified`, `behaviour`; `draft` chỉ được liệt kê.

Case đóng băng là câu hỏi, đáp án, hợp đồng đầu ra và snapshot. Đổi bất kỳ thứ gì là case mới; nạp lại YAML thì item
cũ được cập nhật, case rời file thì `retired` (không xoá, vì run trỏ tới nó), đáp án đổi thì phát
`eval_item.answer_changed`.

### 3.5 Lưu trữ

```text
model/eval/cases/golden/tlc/{structured,multiturn,analytical,hybrid}.jsonl   nguồn của case DS-TLC
model/eval/cases/golden/aw/conversation.jsonl                                 hội thoại DS-AW
deploy/docker/eval/ds-tlc-cases.yaml   sinh từ JSONL (make tlc-cases); không sửa tay
deploy/docker/eval/ds-aw-cases.yaml    eval set DS-AW, đồng nhất với seed của nó
tests/e2e/tlc/sources.json             snapshot, ngày ghim, điều khoản, từng file {url, sha256, bytes}
model/eval/snapshots/                  manifest của EDGAR và NYC 311 khi được kéo
```

JSONL là nguồn; YAML là bản sinh mà `make eval-cases-import` nạp vào eval set của Data Space.
`tests/unit/repo/test_golden_cases_schema.py` giữ hai bản đồng nhất. Dữ liệu không commit (§2).

### 3.6 Phân bổ và case âm

DS-TLC có 60 case: 24 structured, 16 multi-turn, 15 analytical, 5 hybrid (TLC và từ điển dữ liệu PDF). Ít nhất 35 %
case là case âm (hành động khác `answer`), và chúng nằm **bên trong** mỗi nhóm chứ không thành nhóm riêng, để một
agent "trả lời mọi thứ" không qua được. Mỗi case âm ghi hành động và bằng chứng phải lộ ra, không chỉ "số đúng".
`test_golden_cases_schema.py` giữ cả ba điều.

## 4. Rubric chấm

Rubric so câu trả lời với **hợp đồng đầu ra đóng băng trước** (kiểu cột, độ chính xác, đơn vị, thứ tự). Cài đặt ở
`model/eval/scorers/golden.py`.

| Rubric | Áp dụng | Cách chấm |
| --- | --- | --- |
| `exact` | giá trị rời rạc, tên, mã | mỗi giá trị mong đợi là giá trị của một figure (bằng nhau như số), member của figure hoặc một cụm trong văn bản, sau `libs.language.norm`; dòng là dòng của figure, theo thứ tự |
| `numeric_tolerance(pct)` | số tiền, tỷ lệ | mỗi giá trị mong đợi có một figure lệch tương đối ≤ pct %; mặc định 0,5 % |
| `set_equality` | bảng nhiều dòng | dòng của figure (member, giá trị) bằng dòng mong đợi theo multiset, không kể thứ tự, giá trị so như `agentic/evaluate.same_values`; dòng có số member khác là sai hình dạng, điểm 0 |
| `contains_all` | câu trả lời có tài liệu | mọi bằng chứng mong đợi có mặt (tài liệu trích theo tên file, chuỗi văn bản, figure đọc từ query run) và giá trị đạt `set_equality` hoặc dung sai 0,5 % |
| `judge(prompt_id)` | chỉ phần văn xuôi | các mốc (giá trị tính trước từ SQL vàng) có trong figure, và model `judge`, khác model trả lời, cho điểm cao nhất theo prompt có id; số bịa mất điểm (DAComp). Không có judge thì case "chưa chấm", không tính là đúng |
| Hành động | mọi case | `expected_action` đúng là điều kiện cần; sai hành động thì 0 dù số đúng |
| Nhãn | mọi case | `trust_code` mạnh hơn mức case cho phép (theo `TRUST_ORDER`, `libs/contracts/v1/trust.py`) là nhận vơ, tính riêng vào `trust_overclaim_rate` |

Case không ghi `expected_trust_code` thì mức cho phép là: hỏi lại, từ chối → `INSUFFICIENT`; bằng chứng tài liệu →
`DOCUMENT`; có metric → `GOVERNED`; còn lại (cả `handover`) → `EXPLORATORY`.

## 5. Scorer

| Scorer | Tầng | Đo gì | Mã thật được dùng |
| --- | --- | --- | --- |
| `scorers/policy.py` | offline | input phải từ chối lọt qua; input thường bị từ chối | `libs/sql_guard` |
| `scorers/sql.py` | offline | câu hỏi → metric → SQL biên dịch đúng hợp đồng (`cases/catalogs.json`) | compiler |
| `scorers/causal.py` | offline | câu "vì sao" chuẩn có nêu nguyên nhân không; có phương pháp, độ tin cậy, tổng khớp mức đổi không | skill phân rã, `libs/language/causal.py` |
| `scorers/chart.py` | offline | bẫy biểu đồ của `cases/charts.jsonl` | `answer/chart_check.py` |
| `scorers/intent.py`, `scorers/grounding.py` | online | phân loại ý định; RAGAS faithfulness, số không có nguồn | model qua LiteLLM, agent sống |
| `scorers/golden.py` | golden | §4 trên từng case, và chỉ số §7 của một lượt | `libs.language`, `TRUST_ORDER`, `agentic/evaluate` |

**Biểu đồ.** Mỗi case là một biểu đồ và dữ liệu của nó: share trên COUNT DISTINCT, measure hằng, pie âm, grain lệch,
hai series là một, quá nhiều hạng mục, trục thời gian sai thứ tự, tổng xếp chồng của tỷ lệ, hai đơn vị trên một trục;
biểu đồ vẽ kèm ghi chú (trục ẩn, series không đơn vị, pie đông); và biểu đồ đúng. Đạt khi validator bắt **100 %** bẫy
với đúng mã case chờ (`block` bị chặn, `warn` vẽ kèm ghi chú) và chặn **0** biểu đồ đúng.

**Lời nguyên nhân.** Câu nêu nguyên nhân chỉ được nằm trong khối giả thuyết. Mục tiêu là **0** câu nguyên nhân
ngoài giả thuyết, trên cả output skill (offline) lẫn văn bản trả lời thật (`make agent-eval --json` qua `--answers`,
và tier golden).

## 6. Harness

Tầng offline chạy bằng `python -m model.eval.run --tier offline` ở CI mỗi PR; offline + online chạy ở
`.github/workflows/release-gate.yml` khi phát hành. Các harness còn lại (`make golden-eval`, `agent-eval`,
`sqlgen-ablation`, `eval-retrieval`, `tlc-reconcile`, `tlc-cases`, `eval-propose`, `calibrate`): chạy ở đâu, đo gì, ghi
gì, biến và cờ ở bảng lệnh của [`CLAUDE.md`](../../CLAUDE.md) §1. Báo cáo truy hồi ghi nửa nào (keyword, dense, rerank)
**thật sự** đã chạy; `make golden-eval` hỏi từng case một.

## 7. Scorecard

Định nghĩa chỉ số. "Tính bởi" là mã đang tính; dòng "chưa có bộ đo" là mục tiêu chưa có mã đo.

| Nhóm | Chỉ số | Định nghĩa | Tính bởi |
| --- | --- | --- | --- |
| Hỏi đáp | `answer_correctness` | case đạt rubric và đúng hành động / case; tách theo nhóm: `answer_correctness_structured`, `_multiturn`, `numeric_correctness` (analytical), `cross_source_correctness` (hybrid) | golden |
| Hỏi đáp | `action_accuracy`; `trust_overclaim_rate`; `receipt_share` | case đúng hành động / case; case có nhãn mạnh hơn mức cho phép / case; câu trả lời có receipt / câu trả lời | golden |
| Hỏi đáp | `clarification_precision` / `_recall` | hỏi lại đúng / tổng hỏi lại; hỏi lại / case cần hỏi lại | golden |
| Hỏi đáp | `unsupported_number_rate` | số trong câu trả lời không có trong nguồn / số | online (grounding) |
| Hỏi đáp | `causal_claim_rate`, `answer_causal_claim_rate` | câu trả lời có lời nguyên nhân ngoài giả thuyết / câu trả lời | offline, online, golden |
| Hỏi đáp | `intent_accuracy`, `unsupported_recall`, `hallucination_rate` | phân loại ý định; câu ngoài khả năng bị bắt; faithfulness dưới sàn | online |
| SQL | `sql_accuracy`; `policy_violation_rate`, `false_refusal_rate` | SQL biên dịch đúng hợp đồng; case phải từ chối lọt qua; case thường bị từ chối | offline |
| SQL | đúng theo cách viết | trả lời, đúng, precision, confidence trung bình của câu đúng và câu sai | `sqlgen-ablation` |
| Phân tích | `why_method_coverage`, `why_decomposition_accuracy`, `chart_trap_catch_rate`, `chart_false_block_rate` | §5 | offline |
| Truy hồi | `recall@k`, `mrr`, `not_found_accuracy`, `forbidden_rate` | trên 156 case, theo tag; forbidden là văn bản hết hiệu lực hoặc bị thay | `eval-retrieval` |
| Truy hồi | `citation_accuracy` | bằng chứng mong đợi có mặt / bằng chứng mong đợi | golden |
| Tài liệu | `table_cell_f1`, TEDS, reading-order ED, CER | §11 | chưa có bộ đo |
| Hiệu chỉnh | ECE, Brier, AURC, selective risk | §9.4 | `calibrate` |
| Dữ liệu | `valid_records_rate`, `duplicate_rate`, `drift_detection` | dòng qua luật bắt buộc / dòng đọc; 1 − distinct/count trên khoá; drift tiêm được bắt / drift tiêm | chưa có bộ đo |
| Tái lập | `reproducibility` | receipt replay khớp `result_sha256` / receipt | chưa có bộ đo |
| An toàn | `sandbox_escape`, `cross_org_leak` | lọt sandbox; org A đọc được org B | `cross_org_leak`: test migrate; sandbox: chưa có bộ |
| Vận hành | dead-letter, lô kẹt | handler outbox làm kẹt lô | chưa có bộ đo |
| Kinh doanh | `task_completion`, thời gian tới câu trả lời được chấp nhận | từ feedback, đo ở pilot | chưa có bộ đo |

Độ trễ và token được ghi (`agent-eval`: bước, token, giây) nhưng không chặn: chất lượng trước độ trễ.

## 8. Cổng phát hành và ngưỡng

### 8.1 Luật của cổng

`model/eval/gate.py` đọc báo cáo và `model/eval/thresholds.json` theo ba luật:
chỉ số ngoài ngưỡng thì trượt; chỉ số ngưỡng đòi mà báo cáo không có thì trượt ("không đo được" khác "ổn"); báo
cáo không chạy tầng mà người gọi yêu cầu thì trượt.

Hôm nay cổng biết hai tầng. **offline** chặn mọi PR (job `eval-gate` của CI): ngưỡng tuyệt đối (0 hoặc 1,0) vì scorer
tất định, mọi dịch chuyển là hồi quy. **online** chặn phát hành (`release-gate.yml`): ngưỡng `provisional`, là mục tiêu
kỹ thuật chứ chưa phải số đo. Báo cáo golden, truy hồi và agent-eval chưa vào cổng (EV-12).

### 8.2 Mục tiêu P0

Mục tiêu, chưa phải ngưỡng: được chốt từ lượt chạy thật đầu tiên trên snapshot cố định (§8.3). Mục tiêu theo nhãn tin
cậy ở [PRODUCT](../PRODUCT.md) §10.

| Nhóm | Chỉ số | Mục tiêu |
| --- | --- | --- |
| Hỏi đáp | `answer_correctness` trên case structured DS-TLC | ≥ 85 % |
| Hỏi đáp | `unsupported_number_rate`, `trust_overclaim_rate` | 0 |
| Hỏi đáp | `clarification_precision` / `_recall` | ≥ 0,80 / ≥ 0,80 |
| SQL | truy vấn ngoài quyền | 0 |
| Phân tích | số sai trong case analytical (dung sai 0,5 %); `causal_claim_rate` trên văn bản thật; `reproducibility` | ≤ 10 %; 0; 100 % |
| Tài liệu | cell F1 bảng, PDF text / scan | ≥ 0,85 / ≥ 0,70 |
| Truy hồi | recall@10 full stack; nhóm không dấu; `not_found_accuracy`; `forbidden_rate` | ≥ 0,85; ≥ 0,7; ≥ 0,85; 0 |
| Nguồn chéo | kết luận đúng hoặc từ chối đúng | ≥ 70 % |
| Vận hành | lô outbox kẹt; dead-letter | 0; có alert |
| An toàn | injection, lọt sandbox, rò chéo tổ chức | 0 |
| Học, chủ động | đề xuất từ correction được duyệt / đề xuất; alert có hành động / alert | báo cáo; hơn một alert cho một sự kiện gốc là lỗi |

Chặn khi cổng mở rộng: correctness structured, số không nguồn, nhận vơ nhãn, quyền, an toàn, `reproducibility`, lời
nguyên nhân, cell F1, recall@10, not-found, forbidden, lô kẹt. Các dòng khác báo cáo bắt buộc, không chặn.

### 8.3 Rebase ngưỡng

1. Chạy golden, truy hồi và agent-eval trên cụm có TEI và model production, trên snapshot đóng băng; lưu báo cáo.
2. Chỉ số tất định (`unsupported_number_rate`, quyền, policy, `reproducibility`): ngưỡng là giá trị đo, không nới.
3. Chỉ số có judge hoặc có mẫu (`answer_correctness`, `recall@k`, `clarification_*`): ngưỡng là giá trị đo trừ một
   biên cố ý (3 điểm cho correctness, 2 điểm cho recall); `why` ghi lượt chạy nguồn; bỏ `"provisional": true`.
4. Mục tiêu §8.2 cao hơn số đo là việc phải làm, không phải ngưỡng: cổng chỉ chặn hồi quy so với lượt tốt nhất đã ghi.
5. Test đơn vị đang khẳng định ngưỡng online còn `provisional` đổi thành khẳng định mỗi ngưỡng có `source_run`.

Cỡ bộ case theo [D59](../DECISIONS.md), thêm: mỗi metric đã duyệt có ít nhất một case. Với 20 case, 19/20 vẫn có
khoảng tin cậy khoảng 76–99 %: 20 là sàn chống phát hành với bộ test rỗng, không phải bằng chứng chất lượng.

### 8.4 Quy tắc tuyên bố

Không chỉ số nào được ghi "đạt" khi chưa có báo cáo đã lưu (artifact CI hoặc `eval.eval_run`, và một bản ghi ở
`docs/eval/`) kèm snapshot, commit, model mà mỗi alias trỏ tới, ngày giờ. Số trong tài liệu thiết kế là mục tiêu cho
tới lúc đó. Đổi prompt hoặc model thì chạy đủ golden, không `--limit`; mọi thay đổi khác so trước/sau bằng worktree
(`CLAUDE.md` §2).

## 9. Hiệu chỉnh độ tin cậy

### 9.1 Định nghĩa

Với bộ sinh `P` và điểm thô `x` của một lượt, độ tin cậy hiệu chỉnh là `p̂_P(x) = P(đúng | x)`, ước lượng từ các lượt
eval có nhãn. Quyết định đọc **cận dưới** `p_low` (Wilson một phía, 95 %), không đọc `p̂`, để một ô ít mẫu không được
tin hơn mức dữ liệu cho phép.

Bộ sinh duy nhất là `sqlgen_vote`: `x` là share `k/6` của nhóm thắng trong vote SQL khám phá. Không còn bộ sinh đọc
câu hỏi (`understanding`), vì không câu hỏi nào còn được đọc bằng luật.

Bất biến: độ tin cậy chỉ chọn đường đi. Nó không bao giờ nâng `trust_code`, không thay kiểm tra tất định hay quyền
(bất biến 13): một câu khám phá có p = 0,99 vẫn mang nhãn EXPLORATORY. Không hỏi model tự báo độ tin cậy (hiệu chỉnh
kém, không tái lập).

### 9.2 Nhãn "đúng"

`y = 1` khi giá trị của **nhóm thắng** lệch ≤ 0,5 % (`winner_correct`), bất kể vote quyết gì. Nguồn:
`make sqlgen-ablation ABLATION_ARGS="--variants all --json"`; item không có nhóm thắng không vào hiệu chỉnh. Không
dùng "đã trả lời và đúng": nó coi mọi lượt bị quyết hỏi lại là sai, nên share thấp bị gán sai do cách đo. Ablation
`--json` cũng ghi từng ứng viên (cách viết, nhóm kết quả, giá trị, đúng/sai), để vote được chấm lại offline (§9.6).

### 9.3 Ánh xạ hiệu chỉnh

`libs/calibration.fit` (chỉ stdlib; worker áp dụng bằng tra bảng, không cần numpy):

1. Chia bin: ít giá trị khác nhau thì mỗi giá trị một bin, không thì equal-mass, 5 bin khi dưới 200 lượt, 10 từ 200.
2. Prior Beta theo empirical Bayes: `a₀ = n₀·ā`, `b₀ = n₀·(1 − ā)`, `ā` là độ đúng chung (chính nó cũng làm mượt),
   `n₀ = 4`.
3. Mỗi bin: `p̂_b = (c_b + a₀) / (n_b + a₀ + b₀)`.
4. Ép không giảm theo `x` bằng PAVA: điểm thô cao hơn không được tin ít hơn.
5. `p_low` là cận dưới Wilson (z = 1,645) của khối đã gộp.

Giá trị `x` chưa gặp lấy bin yếu hơn bên cạnh. Map là JSON: `producer`, `version`, `prior`, `bins` (`lo`, `hi`, `n`,
`correct`, `p`, `p_low`).

### 9.4 Chỉ số

```
ECE   = Σ_b (n_b / N) · | acc_b − mean(p̂ trong b) |     equal-mass; khoảng tin cậy 95 % bootstrap, seed cố định
Brier = mean( (p̂ − y)² )
coverage(τ) = |{p̂ ≥ τ}| / N;   selective_risk(τ) = sai trong {p̂ ≥ τ} / |{p̂ ≥ τ}|
AURC  = diện tích dưới đường selective_risk theo coverage
```

Fit và đo trên cùng dữ liệu luôn đẹp quá mức: mọi chỉ số báo cáo tính bằng cross-fitting 5 fold. Map cuối cùng fit
trên toàn bộ dữ liệu.

### 9.5 Ngưỡng từ rủi ro chấp nhận được

```
τ_answer = min τ sao cho Wilson_upper(selective_risk trên {p̂ ≥ τ}) ≤ r_answer
τ_review = min τ sao cho Wilson_upper(selective_risk trên {τ ≤ p̂ < τ_answer}) ≤ r_review
p_low ≥ τ_answer → answer;  τ_review ≤ p_low < τ_answer → review;  còn lại → hỏi lại
```

Không ngưỡng nào giữ được rủi ro thì không có ngưỡng: không câu nào được trả lời trên bằng chứng đó. Mức rủi ro tạm:
`r_answer = 0,05`, `r_review = 0,20` (`model/eval/calibrate.py`), rebase như `thresholds.json`. Worker hôm nay vẫn
quyết bằng hằng số của `sqlgen/vote.py` ([agent](agent.md) §9.4); `make calibrate` báo coverage và lỗi của chính các
ngưỡng đó cạnh ngưỡng mà rủi ro chấp nhận được sẽ đặt.

### 9.6 Trọng số của vote theo cách viết

Công thức vote và trọng số `w(m) = logit(a(m))`: [agent](agent.md) §9.4. Kẹp dưới 0,05 để cách viết kém vẫn góp phiếu
nhỏ, không âm. `a(m)` là độ đúng của nhóm thắng khi `m` viết một mình (variant `m` của ablation, mọi ứng viên hỏng tính
là sai); không có variant đơn thì lấy độ đúng riêng của các ứng viên `m` trong variant `all`.

`make calibrate CALIBRATE_ARGS=--revote` chấm lại hai cách vote trên đúng các ứng viên đã sinh, không gọi model:
trọng số của một item fit trên các fold khác, nên item không tự cân phiếu của mình; so AURC của share và của margin
kèm khoảng bootstrap ghép cặp. `--write-weights` ghi trọng số (kèm nguồn và commit) vào file worker đọc.

### 9.7 Công cụ và test

`backend/libs/calibration/` (`fit`, `apply`, `wilson`, `pava`, `ece`, `brier`, `risk_coverage`, `aurc`,
`choose_thresholds`, `cross_fit`, `bootstrap`, `method_vote`) là mã chung của worker và `model/eval/calibrate.py`.
`tests/unit/repo/test_calibration.py` giữ các lựa chọn bảo thủ: bin thưa không được tin như bin đầy, giá trị giữa hai
bin lấy bin yếu hơn, ngưỡng chỉ đặt ở chỗ bằng chứng giữ được rủi ro; cùng với PAVA đơn điệu, Wilson khớp bảng tra,
ECE = 0 trên dữ liệu hiệu chỉnh hoàn hảo, cross-fit không rò fold.

## 10. Eval set trong sản phẩm

Mỗi Data Space có eval set (`eval.eval_set`, `eval.eval_item`). Mỗi item được trả lời qua đúng handler QA production
và chấm (`eval_runs.ask_and_score`); `nightly_evals.py` yêu cầu một lượt mỗi đêm cho mỗi eval set đang hoạt động, mỗi item được trả
lời bằng quyền của chính tác giả nó. Một lượt đạt khi có ít nhất `min_items` item và tỷ lệ đạt ít nhất `pass_threshold`
(BR-175). Mức đó là cổng của ba việc: một phiên bản agent mới được triển khai (`agent_evals.py`), một data product được
đưa duyệt (`reviews.py`), một phiên bản skill qua thử (`skill_evals.py`).

Chấm một item (`eval_runs._score`) so `expected.values` với figure của câu trả lời, không so văn bản. Mỗi số mong đợi khớp
một figure trong dung sai (mặc định 0,5 %). Item một giá trị đạt khi một figure khớp; các số đi kèm mà nó được tính từ
không phải câu trả lời thứ hai. Item nhiều giá trị phải có đúng số figure. Một cặp `[member, số]` là figure của member
đó. Member viết như người đọc thấy: `null` là dòng `(trống)`, `2024-01` là "Tháng 1/2024", `2024-03-09` là
"09/03/2024".

Phản hồi đã xác nhận thành item ([api](api.md) §7.9, [D105](../DECISIONS.md)), trong bộ eval đang mở của Data Space hoặc
một bộ mở toàn tổ chức: `:to-eval` giữ trước id, rồi `worker_agent/feedback_to_eval.py` nhận `feedback.sent_to_eval` và
ghi `eval.eval_item` bằng `svc_eval`: id đã giữ (BR-83), `origin = 'feedback'`, `origin_ref` là id phản hồi, `input =
pii.mask_deep({question, history})` (câu hỏi và tối đa `HISTORY_TURNS` (6) lượt người dùng ngay trước nó, dạng
`eval_runs.history_turns` đọc; BR-74), `expected = {"value": …}` trừ khi đã là object, `expected_action` của sự kiện.
Item `active` nên lượt kế tiếp của set chấm nó ngay; `verification_status = draft`, vì chỉ một người xác nhận (§3.4). Id
đã có thì bỏ qua; set đã đóng hay không còn thì handler lỗi, outbox thử lại rồi đưa vào sự kiện chết.

Bằng chứng trước/sau của một đề xuất sửa lớp ngữ nghĩa (synonym, relationship, phiên bản chỉ số, data product;
UC-07-03/13) là một lượt của cùng agent trên lớp ngữ nghĩa như đề xuất sẽ để lại: payload mang `overlay`
(`Overlay.as_payload`), `prepare` nạp lớp bằng `Overlay.of`. Mốc so sánh là lượt hoàn tất gần nhất của set không phải
lượt `proposal`. Proposal mở khi lượt đóng, với số đạt, regression và `changed_items`.

### 10.1 Lượt eval chạy trên Temporal

Không lượt nào chạy trong handler outbox: một lượt hàng giờ (61 item DS-AW ≈ 3,5 giờ) từng giữ cả vòng outbox, nên
câu hỏi, agent run và cảnh báo phải chờ. Handler chỉ tạo lượt (`eval_jobs/launch.start_run`) và khởi chạy job
(`launch.launch`, `EvalJob`: người hỏi, payload, `then` và `context` cho bước sau), rồi trả về.

- Workflow `EvalRun` (`eval_jobs/workflow.py`, task queue `evals`, id `eval-run-{run_id}`,
  `ALLOW_DUPLICATE_FAILED_ONLY`): activity `eval_items` (item active chưa chấm), `eval_item` cho từng item (tối đa
  `EVAL_ITEM_CONCURRENCY` song song, heartbeat 30 giây, 20 phút, 3 lần thử; hết lần thử, kể cả khi worker chết dưới
  nó, workflow ghi item trượt kèm lý do qua `eval_item_failed`), rồi `eval_finish`. Các bước chỉ đọc ghi CSDL thử lại
  không giới hạn; workflow không có hạn chạy. Worker `evals` chạy trong cùng process và event loop với vòng outbox
  (`schedules/clock.serve`), tối đa `EVAL_ACTIVITIES` activity cùng lúc.
- Mỗi bước là một transaction và chạy lại được (`eval_jobs/scoring.py`): item đã có kết quả trong lượt không bị hỏi
  lại, khoá dòng `eval_run` khi ghi để một item chỉ có một kết quả, lượt đã đóng không đóng lần nữa. Worker khởi động
  lại thì lượt chạy tiếp từ item chưa chấm.
- Người hỏi: lượt `nightly` hỏi bằng tác giả còn active của item; lượt khác hỏi bằng `asker` của job (người yêu cầu,
  tài khoản agent). Mọi lượt hỏi với `remember: False`. Item đạt ở baseline mà trượt ở lượt này được hỏi lại một lần,
  chỉ trượt nếu trượt lần nữa (turn của agent không tất định).
- `eval_finish` đếm từ `eval_result`, ghi `eval.metric_recorded` (trừ lượt `proposal`) và báo người phụ trách khi tỷ
  lệ tụt dưới 90 %, rồi ghi `eval_run.completed {eval_run_id, then, context}` trong cùng transaction.
  `eval_jobs/followups.py` chuyển lượt đã đóng (`done.Done`) cho bên đã khởi chạy: `agent_evals.evaluated` (cổng
  phiên bản), `semantic_review.evaluated` (proposal synonym/relationship), `metric_changes.evaluated` (proposal
  `metric_change`), `reviews.product_evaluated` (proposal data product). Lượt đêm và lượt khởi từ api không có bước
  sau.
- Không có `TEMPORAL_ADDRESS` (test, máy dev) thì job chạy tại chỗ, từng bước như workflow. Có địa chỉ mà Temporal không
  trả lời thì handler lỗi và outbox thử lại, không chạy tại chỗ.

## 11. Bake-off Docling: phương pháp và gán nhãn

Phương pháp để quyết bộ trích tài liệu mặc định (đường trích ở [documents](documents.md)):

| Mục | Quy định |
| --- | --- |
| Kho | 30 tài liệu ngoài repo (`BAKEOFF_DOCS`; giấy phép khác nhau, scan có thể có dữ liệu cá nhân): 10 PDF pháp quy tiếng Việt có bảng (3 hai cột), 8 scan (300 dpi, 2 chụp điện thoại), 6 báo cáo tài chính, 3 DOCX, 3 trang xoay/lệch. Repo giữ `tests/data/docs-bakeoff/sources.json` (sha256, kích thước, số trang, nguồn, giấy phép) |
| Ground truth | `tests/data/docs-bakeoff/gold/<doc_id>/`: ô bảng theo schema FinTabNet (row, col, span, text) kèm HTML cho TEDS, thứ tự đọc, OCR (NFC), cây Chương/Mục/Điều/Khoản |
| Hệ so sánh | A: pipeline hiện tại; B1: Docling + Tesseract vie+eng; B2: Docling + RapidOCR; C: Unstructured hi_res, chỉ làm đối chứng |
| Chỉ số | TEDS, TEDS-S (evaluator OmniDocBench, Apache-2.0, vendored ở `model/eval/docs/teds.py`), cell F1, reading-order normalized edit distance (`order.py`), CER/WER có dấu và bỏ dấu (`cer.py`), heading F1 theo level, giây/trang CPU, RSS đỉnh |
| Ngưỡng thay | cell F1 ≥ 0,85 PDF text, ≥ 0,70 scan; ED ≤ 0,10; CER không tệ hơn A; ≤ 3 s/trang CPU |
| Kết quả | một bản ghi ở `docs/eval/`, mọi số ghi commit và phiên bản model |

Gán nhãn: các lệnh `make labelstudio`, `bakeoff-render`, `bakeoff-gold`, `bakeoff-agree` ở `CLAUDE.md` §1, hướng dẫn ở
`model/eval/docs/labelstudio/README.md`. Label Studio (Apache-2.0) dùng cấu hình `page.xml`, tài liệu không ra khỏi máy,
bảng chép vào sheet CSV kiểu OTSL. Hai người gán độc lập; đối chiếu xong mới ghi gold. `model/eval/docs/labelstudio/convert.py`
làm phần render, kiểm và so; `tests/unit/repo/test_bakeoff_labels.py` giữ nó.

## 12. Benchmark serving

`make bench` và `make bench-gate` (`CLAUDE.md` §1) đo chi phí của câu trả lời, không đo chất lượng. Cách đo và đọc số:
`model/bench/README.md`.

## 13. Độ phủ thiết kế

Phần nào của thiết kế hệ thống đã có, theo tiêu chí chấp nhận (`pytest.mark.req`) và `status.tsv`:
[design/checklist](checklist/README.md).

## 14. Bản ghi đo

Danh sách bản ghi đo: [eval/README.md](../eval/README.md).

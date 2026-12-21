# qData — Năng lực "Chất lượng dữ liệu" (biên dịch luật → SQL kiểm tra trên nguồn)

**Nguồn:** qData (Jiangsu Qiantong Technology), bản sao cục bộ tại `~/Dev/Projects/qData`, đọc ngày 20/12/2026.
Backend Java 17 / Spring Boot / MyBatis-Plus; dialect SQL thủ công cho MySQL / Oracle / Oracle12c / SQLServer / Doris / DM8.

**Giấy phép:** Apache-2.0 *kèm điều khoản bổ sung của qData* (giữ logo/thông báo bản quyền/attribution). Phần **mã chức năng**
là Apache-2.0 nên trích dẫn trong ghi chú nghiên cứu nội bộ (nêu rõ nguồn) là hợp lệ. **Không** đưa mã/prompt/thương hiệu
qData vào sản phẩm Data-Agent; đây chỉ là **tham chiếu ý tưởng + thiết kế**.

**Phạm vi file đã đọc (đọc code thật, bỏ header giấy phép):**
- `qdata-service-quality`: `controller/quality/QualityTaskExecutorController`, `service/quality/impl/{QualityTaskExecutorServiceImpl, RuleExecutorTask, QualityErrorDataStore}`,
  `utils/quality/{QualitySqlGenerator, QualitySqlGenerateFactory, QualitySelectSql}`, 8 generator trong `utils/quality/enums/*`,
  `utils/qualityDB/{ComponentItem, ComponentRegistry}` + 7 dialect `utils/qualityDB/dialect/*`, các DO `dal/dataobject/quality/*`.
- `qdata-module-dpp` (định nghĩa task + log): DO `DppQualityTask(DO)`, `DppQualityTaskEvaluate(DO)`, `DppQualityTaskObj(DO)`,
  `DppQualityLog(DO)`, `DppEvaluateLog(DO)`; `service/etl/impl/DppQualityLogServiceImpl` (tính điểm); `service/qa/impl/DppQualityTaskServiceImpl` (lập lịch).
- Phần `DppEtl…` (ETL pipeline) **không** đọc sâu — thuộc agent integration-pipelines.

---

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng của qData | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Biên dịch luật → câu đếm `errorCount/totalCount` + câu lấy dòng lỗi + câu lấy dòng đạt**, ba câu một luật | **Tham chiếu** | Ta đã làm điều cốt lõi (câu đếm vi phạm trong `worker_agent/quality.py`). Cái đáng lấy là *bộ ba* câu: ngoài đếm còn sinh câu "lấy dòng lỗi" (xem lại chi tiết) và "lấy dòng đạt" có phân trang — hữu ích cho trang review lỗi. |
| **Chiến lược `neg`/`pos` + `ignoreNullValue` thống nhất**: một fragment "đạt", rồi tự phủ định để ra "lỗi" | **Lấy (ý tưởng)** | Mẫu rất gọn: viết một biểu thức "hợp lệ" (frag), phủ định ra điều kiện lỗi, và một cờ `ignoreNullValue` xử lý NULL ở một chỗ. Tương đương ý `mostly`/`row_condition` của ta nhưng tối giản. |
| **Tách rule-type → generator (strategy) → dialect fragment (bridge)** | **Tham chiếu** | Kiến trúc sạch: `ruleType` → bean generator; generator uỷ cho `ComponentItem` theo loại DB. Ta dùng sqlglot nên không cần viết tay từng dialect, nhưng cách *phân tầng loại-luật × phương-ngữ* đáng soi. |
| **Danh mục 8 loại luật** (null-group, composite-unique, range, length, enum, regex, decimal-precision, time-order) | **Tham chiếu** | Đối chiếu với 9 kind của ta: ta có `decimal`/`length` dạng? (không) và `time-order` (so cột-với-cột). Hai loại qData có mà ta thiếu: **`decimal_precision`** và **`time_order` (so sánh cột↔cột nhiều điều kiện)**. Cân nhắc bổ sung. |
| **Lưu dòng lỗi (`DPP_QUALITY_ERROR_DATA`) + sửa tại chỗ có OCC** (UPDATE theo PK + so giá trị cũ, chỉ commit khi đúng 1 dòng) | **Tham chiếu có chọn lọc** | Ý "lưu snapshot dòng lỗi để steward soi/sửa" hay. Nhưng *ghi ngược vào bảng nguồn* để "sửa lỗi" đi ngược bất biến của ta (raw bất biến, query tại chỗ). Lấy phần snapshot + đánh dấu `repair`, **bỏ** phần tự UPDATE nguồn. |
| **Điểm chất lượng = (total − problem) / total × 100** gộp theo lần chạy | **Lấy (ý tưởng)** | Ta có `quality_state` (ok/warning/blocked/unknown) nhưng **chưa có điểm số %**. Một điểm % theo bảng/Data Space là chỉ số dễ hiểu cho dashboard — cân nhắc thêm (song song, không thay `quality_state`). |
| **Lập lịch chạy task** qua DolphinScheduler (`cycle`→cron, online/offline job) | **Tham chiếu** | Ta đã có `worker_agent/schedules` + lượt kiểm theo giờ. Không lấy DolphinScheduler; chỉ ghi nhận họ cho đặt `cycle` theo task. |
| **`QualitySelectSql.resolveRule`**: kiểm bảng/cột tồn tại qua JDBC metadata, WHERE chỉ nhận vị từ an toàn (parse bằng jsqlparser, cấm `;`/`UNION`/`SELECT`), tham số hoá qua `PreparedStatement` | **Lấy (ý tưởng) — đây là điểm mạnh nhất** | Đây là guard *thực sự* (khác `verifySql` yếu ở module AI): whitelist toán tử, chặn subquery/union/câu lệnh, bind tham số. Đối chiếu với `sql_guard` của ta xem đã phủ các vị từ này chưa, nhất là luật "WHERE chỉ được lọc trên bảng hiện tại". |
| **Referential (foreign-key EXISTS) + date-format**: có helper `fragMasterExist`, `fragDatetime` nhưng **không** generator nào gọi | **Bỏ (chưa hoàn chỉnh)** | Scaffold còn dang dở ở qData (xem §Rủi ro). Ta đã có quan hệ ở semantic model; nếu làm referential-integrity thì tự thiết kế. |
| **Nhãn tin cậy / receipt / cổng chất lượng gắn vào câu trả lời agent** | **Thiếu ở qData** | qData dừng ở "task kiểm + báo cáo"; không nối chất lượng vào đường trả lời. Cổng chất lượng của ta (§ data.md 8.4) là chỗ ta hơn — không lấy gì. |

---

## 1. Kiến trúc

Hai khối phối hợp:

- **`qdata-module-dpp`** — *định nghĩa và kết quả*: các bảng `DPP_QUALITY_TASK` (task), `DPP_QUALITY_TASK_OBJ` (đối tượng kiểm = datasource + bảng),
  `DPP_QUALITY_TASK_EVALUATE` (một **luật** gắn vào một đối tượng), `DPP_QUALITY_LOG` (một lần chạy task), `DPP_EVALUATE_LOG` (kết quả một luật trong một lần chạy).
- **`qdata-service-quality`** — *bộ chạy*: nhận `taskId`, đọc luật, biên dịch sang SQL theo phương ngữ, chạy trên **nguồn** (datasource khách), lưu kết quả + dòng lỗi.

Luồng biên dịch có ba tầng (dễ tham chiếu):

1. **Strategy theo loại luật** — `QualitySqlGenerateFactory.getGenerator(ruleType)` tra trong `Map<String, QualitySqlGenerator>` (Spring tự nạp theo tên bean = mã loại luật). Mỗi loại là một `@Component("RULE_CODE")` trong `utils/quality/enums/`.
2. **Interface SQL theo phương ngữ** — generator gọi `ComponentRegistry.getComponentItem(datasourceType)` → một `ComponentItem` (interface có default method sinh SQL). `ComponentItem extends QualityFragSql` (các "mảnh" biểu thức).
3. **Override theo DB** — `ComponentRegistry` map: MySQL→`MySqlQuality`, Doris→`DorisQuality`, Oracle→`OracleQuality`, Oracle12c→`Oracle12cQuality`, SQLServer→`SQLServerQuality`, DM8→`DM8Quality`, còn lại→`DefaultQuality`. Mỗi lớp chỉ override phần khác biệt (regex, phân trang, hàm LENGTH/LEN…).

Đây là mẫu **strategy (loại luật) × bridge (phương ngữ)**; thân SQL chung nằm ở default method, phần phương ngữ-riêng được override.

---

## 2. Mô hình dữ liệu (DO chính)

**`DppQualityTaskEvaluateDO`** (`DPP_QUALITY_TASK_EVALUATE`) — *một luật*, trường cốt lõi:

| Cột | Ý nghĩa |
| --- | --- |
| `ruleType` | Mã loại luật (vd `NUMERIC_RANGE_VALIDATION`) → chọn generator |
| `dimensionType` | Chiều chất lượng (completeness/uniqueness/validity…) — chỉ để gom nhóm/báo cáo |
| `warningLevel` | Mức cảnh báo của luật |
| `objId`, `tableName`, `evaColumn` | Đối tượng: cột (nhiều cột tách bởi `,` → `ruleColumns`) |
| `whereClause` | Điều kiện lọc trước khi kiểm (được guard, §3) |
| `rule` | **JSON cấu hình riêng từng loại** (ngưỡng, regex, validValues, scale, fillStrategy…) → nạp vào `config` của `QualityRuleEntity` |
| `errDescription`, `suggestion` | Mô tả lỗi + gợi ý khắc phục |

**`QualityRuleEntity`** (runtime, không phải bảng) — dựng từ `DppQualityTaskEvaluateDO`; mang `tableName`, `whereClause`, `ruleColumn(s)`,
`ruleType`, `config: Map`, `daDatasourceById` (thông tin nguồn để biết phương ngữ), và sau khi `resolveRule` thì có thêm `showErrorColumns`.
Hình dạng `config` tiêu biểu (trích docstring trong code):

```
{ "conditions": [ {"leftField":"time1","operator":"<=","rightField":"time2"} ],
  "preconditions": [ {"columnName":"...","operator":"IS_NULL|NOT_NULL|=|<|>|<=|>=|<>","value":...} ],
  "allowPartialNull": true, "ignoreNullValue": bool, "ignoreCase": bool,
  "fillStrategy": 1|2, "includeBoundary": bool, "skipInteger": bool,
  "minValue/maxValue, minLength/maxLength, scale, regex, validValues[] }
```

**`DppQualityLogDO`** (`DPP_QUALITY_LOG`) — một **lần chạy task**: `successFlag`, `startTime/endTime`, `qualityId` (=taskId),
`score` (điểm %), `problemData` (tổng dòng lỗi), `path` (file log). *Điểm và problemData không được tính lúc chạy* — chúng được tính **lúc đọc trang** (xem §5).

**`DppEvaluateLogDO`** (`DPP_EVALUATE_LOG`) — kết quả **một luật** trong lần chạy: `tableName`, `columnName`, `ruleCode/Name`, `dimensionType`,
`taskLogId`, `evaluateId`, `total`, `problemTotal`, `checkDate`.

**`CheckErrorData`** (`DPP_QUALITY_ERROR_DATA`) — **snapshot từng dòng lỗi**: `reportId` (=evaluateLog id), `dataJsonStr` (dòng hiện tại, JSON),
`dataJsonStrOLd` (bản gốc để rollback/so sánh), `repair` (0 chưa sửa / 1 đã sửa / 2 bỏ qua), `remark`.

---

## 3. Luồng chạy một task (`QualityTaskExecutorServiceImpl.executeQualityTask`)

Entry: `PUT /quality/qualityTaskExecutor/runExecuteTask/{id}` → `executeTask` đặt khoá Redis `executeQualityTask-<id>` (chống chạy chồng, TTL 1200s) → submit vào `ThreadPoolTaskExecutor`.

1. Đọc task (`iDppQualityTaskService.getDppQualityTaskById`); sinh **batch** = `yyyyMMddHHmmss`.
2. Tạo `DppQualityLog` (lần chạy) *trước khi chạy*, gắn đường dẫn file log (`HttpTaskLogger`).
3. Đọc danh sách đối tượng kiểm (`DppQualityTaskObjDO`), **gom theo `datasourceId`** (`groupIdsByDatasourceId`) để mỗi nguồn chỉ mở kết nối một lần.
4. Mỗi nhóm nguồn: lấy `DaDatasourceDO`, dựng `DbQueryProperty`, `dataSourceFactory.createDbQuery(...)`, kiểm `dbQuery.valid()`; hỏng thì **skip nhóm** (không fail cả task).
5. Lấy các luật của nhóm (`getDppQualityTaskEvaluateList(idList)`); mỗi luật dựng `QualityRuleEntity`, gắn `tableName` (từ obj) + `daDatasourceById` + `taskLogId`.
6. Chạy từng luật tuần tự qua **`RuleExecutorTask.call()`** (§4). Bất kỳ luật nào lỗi → `ruleFailed=true` nhưng vẫn chạy tiếp các luật khác.
7. Kết thúc: `updateQualityLog(taskLogId, ruleFailed ? "1" : "0")`, đóng logger, đặt Redis = "2" (xong).

→ Ghi nhận: **cô lập lỗi theo luật/nguồn** (một luật hỏng không làm sập lần chạy) là mẫu tốt; log theo file + trạng thái Redis cho FE poll tiến độ.

## 4. Chạy một luật (`RuleExecutorTask.call`)

1. `generator = sqlFactory.getGenerator(rule.getRuleType())`.
2. Mở `Connection`; **`QualitySelectSql.resolveRule(conn, dbQuery, property, rule, parameters)`** (§6) — kiểm hợp lệ bảng/cột/WHERE và nạp tham số.
3. `checkSql = generator.generateSql(rule, parameters)` (câu đếm) và `errorSql = generator.generateErrorSql(rule, parameters)` (câu lấy dòng lỗi).
4. Chạy `checkSql` bằng `parameters.prepare(conn, checkSql)` → đọc `totalCount`, `errorCount` (theo **tên cột** trong ResultSet).
5. Chạy `errorSql` → gom các dòng lỗi thành `List<JSONObject>` theo `rule.getShowErrorColumns()`.
6. `errorDataStore.saveEvaluation(createReqVO, errorList)` (§5) — lưu `DppEvaluateLog` + các `CheckErrorData`.
7. Trả `QualityCheckResult(ruleId, batch, errorCount, totalCount)` (hoặc `errorMessage` nếu ngoại lệ — luật fail nhưng không throw ra ngoài).

## 5. Lưu kết quả & tính điểm (`QualityErrorDataStore.saveEvaluation`, `DppQualityLogServiceImpl.getDppQualityLogPage`)

- `saveEvaluation` (transaction): tạo `DppEvaluateLog` (lấy `reportId`), rồi `saveBatch` các `CheckErrorData` — mỗi dòng lỗi lưu `dataJsonStr = dataJsonStrOLd = row.toJSONString()`, `repair=0`.
- **Điểm không lưu sẵn**: khi đọc trang log (`getDppQualityLogPage`), với mỗi lần chạy gọi `sumTotalAndProblemTotalByTaskLogId` để cộng `total`/`problemTotal` của mọi luật, rồi tính:

```
score = total > 0 ? (total - problemTotal) * 100 / total   (HALF_UP, 2 chữ số)
                   : 100                                     // không có dòng nào thì coi là 100
```

→ Điểm là **tỉ lệ dòng đạt trên tổng dòng kiểm**, gộp mọi luật của lần chạy. (Đơn giản; không trọng số theo `warningLevel`/`dimensionType`.)

- Sửa lỗi tại chỗ (`updateErrorData` → `repairErrorRow`): `updateType` 1=sửa, 2=ghi chú, 3=bỏ qua. Khi sửa: khoá dòng `FOR UPDATE`, kiểm cột sửa nằm trong cột cho phép, rồi `updatePhysicalTable` ra **UPDATE bảng nguồn** theo khoá chính + so khớp giá trị cũ (WHERE theo PK và giá trị cũ), **chỉ commit khi đúng 1 dòng bị sửa**, Doris bị từ chối (không xác định được tính duy nhất). Đây là OCC thủ công.

## 6. SQL guard (`QualitySelectSql.resolveRule` + lớp `Where`) — điểm mạnh

- Phân giải **bảng** qua `DatabaseMetaData.getTables` (duy nhất, đúng catalog/schema) và **cột** qua metadata; tên không khớp/nhập nhằng → ném lỗi. Định danh được quote bằng `dialect.quoteIdentifier` (chặn tiêm qua tên).
- **WHERE**: giới hạn ≤ 500 ký tự; parse bằng jsqlparser; quét token cấm `;`, `UNION`, `SELECT`, `INTERSECT`, `EXCEPT` (chặn subquery/multi-statement). Lớp `Where` chỉ dựng lại các vị từ **được whitelist**: `AND/OR/NOT/()`, so sánh `= <> < > <= >=`, `IS [NOT] NULL`, `BETWEEN`, `LIKE … ESCAPE`, `IN (hằng)`; hàm vô hướng chỉ `UPPER/LOWER/TRIM/LENGTH/LEN/ABS`.
- **Chỉ cho lọc trên bảng hiện tại**: cột có qualifier phải trỏ đúng bảng/schema đang kiểm, nếu không → lỗi "WHERE condition must use the selected table".
- **Tham số hoá**: mọi hằng (chuỗi/số/ngày/giờ) được `Parameters.bind` → marker nội bộ, rồi `prepare` đổi thành `?` và `setObject` theo đúng thứ tự (kể cả marker lặp). Không dán giá trị vào chuỗi SQL.

→ Khác hẳn `verifySql` yếu bên module AI. Đây là bộ guard nên **đối chiếu với `backend/libs/sql_guard`**.

## 7. Danh mục loại luật (đầy đủ, có mã enum)

8 loại **có đăng ký** (bean `@Component("…")`, tra bởi factory). Mỗi loại sinh một *fragment* "đạt", rồi `neg(frag)` ra điều kiện lỗi (có xử lý `ignoreNullValue`), nhúng vào khung đếm `CommonGenerator.generateSql` / lấy dòng `generateDataSql`:

| Mã `ruleType` | Chiều | Logic (fragment mặc định, `QualityFragSql`) | Cấu hình JSON |
| --- | --- | --- | --- |
| `GROUP_FIELD_COMPLETENESS` | completeness | `fillStrategy=1`: mọi cột `IS NOT NULL`; `=2`: tất cả NULL **hoặc** tất cả NOT NULL (cấm điền một phần) | `ruleColumns`, `fillStrategy` |
| `COMPOSITE_UNIQUENESS_VALIDATION` | uniqueness | `GROUP BY colList HAVING COUNT(*)>1` (đếm bản lặp), dialect-riêng | `ruleColumns` (≥1) |
| `NUMERIC_RANGE_VALIDATION` | validity | `col >=/> min AND col <=/< max` (theo `includeBoundary`) | `minValue`, `maxValue`, `includeBoundary` |
| `LENGTH_VALIDATION` | validity | `LENGTH(col) BETWEEN min,max` (SQLServer dùng `LEN`) | `minLength`, `maxLength` |
| `ENUM_VALIDATION` | validity | `col IN (validValues)` (hoa/thường tuỳ `ignoreCase` → `UPPER`) | `validValues[]`, `ignoreCase` |
| `CHARACTER_VALIDATION` | validity | `REGEXP_LIKE(col, regex)` (MySQL `BINARY … REGEXP`; SQLServer `PATINDEX`; Doris `REGEXP`) | `regex` |
| `DECIMAL_PRECISION_VALIDATION` | validity | số chữ số thập phân = `scale` (dùng `INSTR`/`SUBSTR`; SQLServer `= ROUND(col,scale)`); `skipInteger` bỏ qua số nguyên | `scale`, `skipInteger` |
| `TIME_ORDER_VALIDATION` | consistency | so **cột↔cột** nhiều điều kiện (`leftField op rightField` nối `AND`), phủ định ra lỗi; `ignoreNullValue` thả NULL | `conditions[]`, `ignoreNullValue` |

Ngoài ra `QualityFragSql` còn có **`fragMasterExist`** (referential: `EXISTS (SELECT 1 FROM master WHERE master.col = tbl.col)`, dùng `relatedTable`/`relatedColumn`, và `resolveRule` *có* phân giải hai trường này) và **`fragDatetime`** (khớp định dạng ngày `yyyy-MM-dd[ HH:mm:ss]` bằng regex). **Chưa xác minh / có vẻ dead**: không generator `@Component` nào gọi hai helper này, nên referential-integrity và date-format **chưa thành loại luật chạy được** ở bản này.

Còn một đường phụ: **`generateDataCheck`** (`POST …/generateDataCheck`) kiểm một **giá trị người dùng nhập** với regex của luật `CHARACTER_VALIDATION`, trả `0/1` (`SELECT CASE WHEN … THEN 1 ELSE 0 END`) — để UI thử nhanh một mẫu.

## 8. Trích SQL kiểm tra tiêu biểu (minh hoạ, sinh bởi code)

Khung đếm chung (`CommonGenerator.generateSql`, `frag` là điều kiện **lỗi** đã `neg`):

```sql
SELECT COUNT(*) AS totalCount,
       COUNT(CASE WHEN (<frag_lỗi>) THEN 1 END) AS errorCount
FROM <table>
WHERE (<whereClause>) and (<preconditions>)
```

Range (fragment "đạt" trước khi phủ định), vd `amount` trong [0,100] không gồm biên:

```sql
-- fragNumericRange → "amount>0.000000 AND amount<100.000000"
-- neg (ignoreNullValue=false) → "(amount is null or not (amount>0 AND amount<100))"
```

Composite uniqueness (MySQL, câu đếm):

```sql
SELECT (select count(*) from <table>) AS totalCount,
       COALESCE(SUM(dup_count),0) AS errorCount
FROM ( SELECT <cols>, COUNT(*) AS dup_count
       FROM <table> GROUP BY <cols> HAVING COUNT(*)>1 ) AS grouped_data
```

Group completeness (`fillStrategy=2`, điều kiện lỗi = `NOT(…)`):

```sql
-- fragFieldCompleteness: "(c1 IS NULL AND c2 IS NULL) OR (c1 IS NOT NULL AND c2 IS NOT NULL)"
-- câu đếm dùng: COUNT(CASE WHEN (NOT (…)) THEN 1 END) AS errorCount
```

Decimal precision (mặc định, `INSTR`): `(LENGTH(col)-INSTR(col,'.'))=scale AND INSTR(col,'.')>0`.

## 9. Lập lịch (`DppQualityTaskServiceImpl`)

Task lưu `cycle` (biểu thức lịch) và `systemJobId`. Lên/xuống online đi qua **DolphinScheduler** (`iDsEtlSchedulerService.onlineScheduler/offlineScheduler`,
`DppTaskConverter.createSchedulerUpdateRequest(systemJobId, cycle, taskCode)`); scheduler bên ngoài gọi lại endpoint chạy task theo `cycle`. Task còn có `retryTimes`, `retryInterval`, `delayTime`, `strategy`. → Lập lịch là *ngoài* service-quality; service-quality chỉ cung cấp `runExecuteTask`.

---

## 10. Ánh xạ sang Data-Agent

Tham chiếu: `docs/design/data.md` §8 (chất lượng) và `docs/research/openmetadata-ingestion.md` §3 (data-quality runner). Code ta: `backend/services/worker_agent/quality.py` (`evaluate`), `backend/libs/quality_vocab`, `rule_proposals.py`, `quality_gate`.

**So danh mục luật** (ta có 9 kind theo mô hình Great Expectations; qData có 8 loại viết tay):

| Data-Agent kind | qData tương đương | Ghi chú |
| --- | --- | --- |
| `not_null` | (có, dạng nhóm) `GROUP_FIELD_COMPLETENESS` | qData gộp thành luật nhiều cột với `fillStrategy`; ta làm từng cột + `mostly`. Ý "hoặc tất cả, hoặc không" (`fillStrategy=2`) ta chưa có → đáng cân nhắc như một biến thể `not_null`. |
| `unique` / `compound_unique` | `COMPOSITE_UNIQUENESS_VALIDATION` | Tương đương `compound_unique`. |
| `range` | `NUMERIC_RANGE_VALIDATION` | Ta có cờ biên? qData có `includeBoundary`; so lại. |
| `in_list` | `ENUM_VALIDATION` | Tương đương; qData có `ignoreCase`. |
| `match_regex` | `CHARACTER_VALIDATION` | Cả hai giới hạn regex; ta chạy cả Python+PostgreSQL, qData theo phương ngữ DB. |
| `sum_matches` | (không có) | Ta có, qData không. |
| `freshness` | (helper `fragDatetime` nhưng chưa wired) | Ta mạnh hơn. |
| `custom_sql` | (không có loại chung; chỉ `generateDataCheck` cho 1 giá trị) | Ta có `expect_query_to_return_no_rows`. |
| — | **`LENGTH_VALIDATION`**, **`DECIMAL_PRECISION_VALIDATION`**, **`TIME_ORDER_VALIDATION`** | **qData có, ta thiếu.** `length` và `decimal_precision` là biến thể `range`/`custom_sql` dễ thêm; `time_order` (so cột↔cột) đáng làm như một kind "so sánh nội-dòng". |

**Logic hoạt động (đối chiếu, không chỉ danh mục):**
- *Biên dịch*: cả hai biến luật → câu read-only đếm vi phạm trên nguồn, dựng SQL **không dán chuỗi** (ta: sqlglot; qData: fragment + jsqlparser cho WHERE, `PreparedStatement` cho hằng). Guard WHERE của qData (whitelist vị từ, cấm UNION/subquery, "chỉ bảng hiện tại") là checklist tốt để soát `sql_guard`.
- *Kết quả*: ta theo hình dạng GX (`element_count`, `unexpected_count`, `unexpected_percent`, `mostly`); qData chỉ `total`+`problem` rồi suy `score`%. Ta **chưa có điểm %** — có thể bổ sung điểm phái sinh cho dashboard mà vẫn giữ `quality_state`.
- *Chạy khi nào*: ta — khi tạo/sửa/pipeline lưu bảng/lượt theo giờ (`quality.py`, `schedules`); qData — task thủ công hoặc theo `cycle` (DolphinScheduler). Tương đương về ý.
- *Đề xuất luật*: ta có `rule_proposals.py` (tất định, từ hồ sơ mẫu: not_null/unique/in_list/match_regex/range≥0). qData **không** đề xuất tự động → ta hơn.
- *Dòng lỗi & xử lý*: qData lưu snapshot dòng lỗi (`CheckErrorData`) + cho sửa ngược nguồn (OCC). Ta **không** sửa nguồn (bất biến raw bất biến, query tại chỗ) — chỉ lấy ý "lưu mẫu dòng vi phạm để steward soi", **bỏ** ghi ngược.
- *Nối vào trả lời*: cổng chất lượng của ta (`quality_gate.check`, hạ trần tin cậy, caveat, §8.4-8.5) **không có** ở qData. Đây là lằn ranh năng lực ta không được lùi.

---

## 11. Rủi ro & giới hạn (ghi để không lặp lại)

- **Khoá chạy chồng lỏng**: `executeTask` kiểm `StringUtils.isEmpty(status) && StringUtils.equals("1", status)` — điều kiện này **không bao giờ đúng** (chuỗi rỗng không thể bằng "1"), nên chặn "task đang chạy" trên thực tế **không hoạt động**; chỉ còn TTL Redis. (Có vẻ là lỗi logic — nếu tham chiếu thì sửa thành `isNotEmpty && equals("1")`.)
- **Điểm tính lúc đọc trang**, không lưu: mỗi lần mở danh sách log lại cộng toàn bộ evaluate-log → chi phí đọc, và không có điểm lịch sử ổn định.
- **Referential & date-format chưa wired** (`fragMasterExist`, `fragDatetime` không có generator) — danh mục "đầy đủ" thực chất là 8 loại, không phải mọi helper.
- **Sửa ngược bảng nguồn**: đi ngược triết lý "raw bất biến / query tại chỗ" của ta; chỉ nên lấy phần snapshot, không lấy phần UPDATE.
- **Mỗi phương ngữ viết tay**: 7 lớp dialect, dễ lệch (vd SQLServer `LEN` vs `LENGTH`, Oracle `ROWNUM` phân trang). Ta dùng sqlglot nên tránh được, nhưng phải chắc các hàm (REGEXP, INSTR) có phủ dialect ta cần.
- **`neg` với `ignoreNullValue=false`** chèn `rule.getRuleColumn()` vào `(col is null or not(...))` — với luật nhiều cột (`ruleColumn` là chuỗi nối `,`) biểu thức này có thể sai cú pháp; **chưa xác minh** đường nào đặt `ruleColumn` cho loại nhiều cột.
- **Không có golden set/scorer**: giống module AI, không đo đúng/sai của chính bộ kiểm — khác `model/eval` của ta.

---

## Kết luận

Năng lực chất lượng của qData là một **bộ chạy luật → SQL kiểm tra trên nguồn**, kiến trúc *strategy (loại luật) × bridge (phương ngữ)* gọn,
với **điểm mạnh thật sự là lớp guard** `QualitySelectSql` (whitelist vị từ WHERE, cấm UNION/subquery, tham số hoá) — nên đối chiếu với `sql_guard`.
Ba thứ đáng **lấy ý tưởng**: (1) bộ ba câu *đếm / lấy dòng lỗi / lấy dòng đạt* cho trang review; (2) mẫu *frag "đạt" → `neg` → điều kiện lỗi* với một cờ `ignoreNullValue`;
(3) hai loại luật ta đang thiếu — `decimal_precision` và `time_order` (so cột↔cột). **Chưa xác minh / bỏ**: referential + date-format (helper dead), khoá chạy-chồng (logic sai),
sửa ngược bảng nguồn (ngược bất biến của ta). Phần nối chất lượng vào *nhãn tin cậy / cổng chất lượng / receipt* thì qData không có — đó là chỗ Data-Agent hơn hẳn.
Không đưa mã/prompt/thương hiệu qData vào sản phẩm (giấy phép).

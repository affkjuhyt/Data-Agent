# qData — Mô-đun Quản lý dữ liệu chủ (Master Data Management)

**Nguồn:** qData (Jiangsu Qiantong Technology), bản sao cục bộ tại `~/Dev/Projects/qData`, đọc ngày 20/12/2026.
Code backend Java 17 / Spring Boot + MyBatis-Plus, frontend Vue 3. Mô-đun đọc: `qdata-module-mdm`
(`qdata-module-mdm-api` = DO/DTO/enum, `qdata-module-mdm-biz` = controller/service/mapper), tác giả `FXB`,
`@date 2026-05-22`.

**Giấy phép:** Apache-2.0 *kèm điều khoản bổ sung của qData* (bắt buộc giữ logo, thông báo bản quyền/giấy phép và
attribution). Phần **mã chức năng** là Apache-2.0 nên trích dẫn trong ghi chú nghiên cứu nội bộ (nêu rõ nguồn) là
hợp lệ — xem ma trận ở [`../licences.md`](../licences.md). **Không** đưa mã, bảng SQL, prompt hay thương hiệu qData
vào sản phẩm; đây chỉ là **tham chiếu ý tưởng + thiết kế logic**.

**Phạm vi file đã đọc (code thật, không đọc README):** DO (`MdmModelDO`, `MdmModelCatDO`, `MdmModelColumnDO`,
`MdmModelColumnPresetDO`, `MdmModelMaintainRecordDO`, `MdmPushDO`, `MdmPushColumnMappingDO`, `MdmPushInstanceDO`,
`MdmPushInstanceLogDO`); service `MdmModelServiceImpl` (1254 dòng), `MdmModelMaintainRecordServiceImpl`,
`MdmPushServiceImpl`, `MdmIncrementalPushServiceImpl`, `MdmPushInstanceServiceImpl`; `MdmCodeGenerator`; các enum
(`MdmModelPresetFieldEnum`, `MdmModelMaintainTypeEnum`, `MdmPushModeEnum/ScopeEnum/TriggerTypeEnum/TransformRuleEnum`);
controller `MdmModelController`, `MdmModelMaintainRecordController`. Phụ lục `qdata-module-system`: chỉ lướt controller.

---

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Toàn bộ năng lực MDM (authoring dữ liệu chủ)** | **Ngoài phạm vi / Bỏ** | Data-Agent là sản phẩm *phân tích đọc* (query tại chỗ, raw bất miễn, structured không ghi). PRODUCT.md §5.2 ghi rõ "agent ghi dữ liệu khách hoặc DDL" là **không làm**. MDM là module người vận hành *tự tay tạo bảng + nhập/sửa master record* — khác bản chất. Không bê vào core. |
| **Tách "định nghĩa mô hình" khỏi "vật chất hoá bảng vật lý"** (`createMdmModel` lưu metadata → `createMdmMaterializedTable` mới `CREATE TABLE`) | **Tham chiếu** | Mẫu "khai báo trước, phát hành sau" (status `1 草稿/draft` → `9 已发布/published`) tương đồng vòng đời draft→published của semantic model/dataset ta (`data.md` §4.2). Lấy *ý tưởng vòng đời*, không lấy việc agent tạo DDL. |
| **Trường preset hệ thống tự quản** (`MdmModelPresetFieldEnum`: `MDM_ID` snowflake, `CREATE_BY/TIME`, `UPDATE_*`, `STATUS`, `DATA_SOURCE`, `DEL_FLAG`) tách khỏi trường nghiệp vụ | **Lấy (ý tưởng)** | Khung "cột nghiệp vụ do người khai + cột kiểm toán do hệ thống bơm, người không sửa được" là mẫu tốt cho bất kỳ bảng người-nhập. Trùng tinh thần soft-delete + audit của ta. |
| **Quy tắc sinh mã tự động** (`MdmCodeGenerator`: prefix + đoạn ngày + số thứ tự reset theo năm/tháng/ngày, lấy max bằng `SELECT MAX()` tại DB) | **Tham chiếu** | Thuật toán gọn, tránh nạp cả bảng vào bộ nhớ. Hữu ích *nếu* sau này ta cần sinh business key cho writeback; hiện chưa cần. |
| **Push dữ liệu chủ ra downstream qua HTTP + mapping cột nguồn→đích + transform theo từ điển** (`MdmPushServiceImpl.push`) | **Tham chiếu (có điều kiện)** | Đây là phần "distribution" của MDM — thứ Data-Agent *không* có và *đã loại* (gói Publisher bán dữ liệu, [D8]). Nhưng mẫu "mapping cột + bản ghi instance + log theo dòng thời gian + kết quả thành/bại" đáng đối chiếu nếu mở writeback/outbound sau này. |
| **Incremental push đăng ký `afterCommit` của transaction** (`MdmIncrementalPushServiceImpl.pushAfterCommit`) | **Lấy (ý tưởng)** | Bắn sự kiện *sau khi commit* bằng `TransactionSynchronization` — đúng tinh thần outbox của ta (ADR-06), nhưng họ đẩy trực tiếp HTTP, ta có outbox + relay mạnh hơn. Dùng làm *đối chứng*: đừng publish trực tiếp sau commit. |
| **Ghép SQL bằng `String.format` chèn giá trị trực tiếp** (INSERT/UPDATE/DELETE trong `MdmModelServiceImpl`) | **Bỏ** | Rủi ro SQL injection, chỉ `replace("'","''")` lẻ tẻ; không prepared statement cho giá trị người nhập (xem §Rủi ro). Ta không được lùi về đây. |
| **Maintain record = log kiểm toán ai nhập gì** (`MdmModelMaintainRecordDO`) | **Lấy (ý tưởng)** | Mỗi thao tác tạo/sửa/xoá/đổi trạng thái ghi 1 bản ghi (loại: thủ công/Excel/API). Mẫu audit trail đơn giản, trùng ý receipt/nhật ký của ta nhưng nhẹ hơn. |

---

## 1. Kiến trúc mô-đun

`qdata-module-mdm` là một module nghiệp vụ chuẩn kiểu RuoYi/yudao: controller → serviceImpl → mapper (MyBatis-Plus)
→ DO. Hai nhóm chức năng, chia theo package:

- **`model/`** — định nghĩa & nhập liệu dữ liệu chủ: `MdmModelCat` (cây phân loại), `MdmModel` (mô hình/thực thể),
  `MdmModelColumn` (cột), `MdmModelColumnPreset` (cột mẫu dùng lại), `MdmModelMaintainRecord` (nhật ký duy trì).
- **`push/`** — phân phối ra hệ thống hạ nguồn: `MdmPush` (cấu hình đăng ký đẩy), `MdmPushColumnMapping` (ánh xạ
  cột nguồn→đích), `MdmPushInstance` (mỗi lần chạy đẩy), `MdmPushInstanceLog` (nhật ký từng bước của một lần đẩy).

**Điểm kiến trúc cốt lõi (xác minh trong code):** metadata mô hình (MDM_MODEL*) nằm ở **DB nội bộ của qData**, còn
**dữ liệu chủ thực tế nằm ở một bảng vật lý trên một datasource ngoài** (trỏ bởi `MdmModelDO.datasourceId` +
`tableName`). Mọi thao tác dữ liệu (`addModelData`…) đi qua `DataSourceFactory.createDbQuery(...)` để chạy SQL
trực tiếp trên datasource đó, không phải trên DB qData. Nghĩa là qData **vừa định nghĩa schema, vừa tự `CREATE TABLE`
và ghi dữ liệu** lên kho đích — đây chính là ranh giới Data-Agent cố ý không bước qua.

---

## 2. Mô hình dữ liệu (DO chính)

**`MDM_MODEL` (`MdmModelDO`)** — một "thực thể dữ liệu chủ" (vd: Khách hàng, Sản phẩm):

| Cột | Ý nghĩa |
| --- | --- |
| `catId`, `catCode` | Thuộc nhánh phân loại nào (`MdmModelCatDO`, cây cha-con `parentId` + `code` phân cấp) |
| `name`, `code` | Tên + mã nghiệp vụ của mô hình |
| `status` | `1`=草稿/nháp, `2`=đã dừng, `9`=đã phát hành (dict `mdm_model_status`) |
| `datasourceId`, `dbName`, `schemaName`, `tableName`, `tableComment` | Trỏ tới bảng vật lý ở kho đích (gán khi phát hành) |
| `dataCount`, `fieldCount` | Thống kê (cập nhật lại sau mỗi lần ghi) |
| `validFlag`, `delFlag` | Hữu hiệu / xoá mềm (`@TableLogic`) |
| `columnList` (non-persist) | Danh sách `MdmModelColumnDO` |

**`MDM_MODEL_COLUMN` (`MdmModelColumnDO`)** — định nghĩa từng cột:
`engName` (tên cột vật lý), `cnName` (nhãn), `columnType/columnLength/columnScale`, `defaultValue`,
`pkFlag` (có phải khoá nghiệp vụ), `nullableFlag` (bắt buộc), `dataElemId`+`dataElemFlag` (gắn **chuẩn metadata/data
element** dùng chung), `sortOrder`, `presetFlag` (cột preset hệ thống hay cột nghiệp vụ), và cụm **quy tắc sinh mã**:
`codeFlag` (bật), `codeGenType` (`1`=tự sinh / `2`=nhập tay + kiểm trùng), `codeFixedPrefix`, `codeDateFormat`
(`yyyy`/`yyyyMM`/`yyyyMMdd`), `codeSerialLength`, `codeRestType` (`1` không reset / `2` năm / `3` tháng / `4` ngày).

**`MDM_MODEL_COLUMN_PRESET` (`MdmModelColumnPresetDO`)** — thư viện cột mẫu (cùng bộ trường như column nhưng không
gắn `modelId`); người tạo mô hình kéo preset vào để không khai lại cột chuẩn.

**`MDM_MODEL_MAINTAIN_RECORD` (`MdmModelMaintainRecordDO`)** — nhật ký duy trì: `modelId`, `maintainType`
(`1` thủ công / `2` Excel / `3` API), `maintainBy`, `maintainTime`, `description`. **Chỉ là audit log** — không chứa
dữ liệu master (xác minh: `MdmModelMaintainRecordServiceImpl` là CRUD thuần, dữ liệu thật ghi ở bảng vật lý).

**`MDM_PUSH` (`MdmPushDO`)** — một đăng ký đẩy: `modelId`, `pushScope` (`1` chỉ dữ liệu đang bật / `2` tất cả),
`pushMode` (`1` tăng dần / `2` toàn bộ), `receiverUrl`+`httpMethod`+`timeOut`, `authType/authToken` (Token),
`failRetryFlag/Times/Interval/OutType` (cấu hình thử lại). Các trường `lastPush*` là non-persist, lấy từ instance
mới nhất bằng subquery.

**`MDM_PUSH_COLUMN_MAPPING` (`MdmPushColumnMappingDO`)** — ánh xạ 1 cột: `sourceColumn` (tên cột qData) →
`targetColumn` (tên cột hạ nguồn), `transformRule` (`1` nguyên giá trị / `2` tra từ điển `dicts` JSON), `defaultValue`,
`pushFlag` (cột này có đẩy không).

**`MDM_PUSH_INSTANCE` (`MdmPushInstanceDO`)** — một lần chạy đẩy: `triggerType` (`1` tự động / `2` tay / `3` bù / `4`
thử lại), `pushResult` (`1` đang đẩy / `2` thất bại / `9` thành công), `totalCount/successCount/failCount`,
`failCause`, `retryTimes`. **`MDM_PUSH_INSTANCE_LOG`** — dòng log theo thời gian của một instance.

---

## 3. Luồng/logic chính

### 3.1 Định nghĩa mô hình & phát hành (`MdmModelServiceImpl`)

1. **`createMdmModel(createReqVO)`** (dòng 134): chỉ ghi **metadata** — insert `MDM_MODEL`, set `fieldCount`,
   `tableComment = name`, rồi `saveBatch` các `MdmModelColumn` (gán `modelId`/`modelCode`; nếu là preset có
   `dataElemId` thì bật `dataElemFlag="1"`). Chưa đụng tới kho đích; mô hình ở trạng thái nháp.
2. **`createMdmMaterializedTable(mdmModelMaterialized)`** (dòng 263, endpoint `POST /createMdmMaterializedTable`,
   "Thực thể mô hình - phát hành"): với mỗi `modelId`, `anotherAsyncTaskSingleMdmModel` sẽ:
   `checkAndGetModel` → đổi `MdmModelColumn` thành `List<DbColumn>` → kiểm bảng tồn tại
   (`generateCheckTableExistsSQL`). Nếu bảng đã có **và còn dữ liệu** → ném lỗi; nếu rỗng → `deleteTable` rồi
   `createCollectionWithSchema`; nếu chưa có → tạo mới. Sau khi tạo, cập nhật `status="3"` (phát hành — lưu ý
   enum code trong DO comment là `9` nhưng code set `"3"`, **chưa xác minh** mâu thuẫn này có chủ ý), `dbName`,
   `schemaName`, `datasourceId`. → Đây là lúc schema "trở thành bảng thật".

### 3.2 Nhập/duyệt bản ghi master ("maintain")

"Maintain" ở qData = **CRUD dữ liệu trực tiếp trên bảng vật lý**, mỗi thao tác sinh một `MdmModelMaintainRecord`.
Tất cả trong `MdmModelServiceImpl`, đi qua `createAndValidateDbQuery(model)` (mở kết nối datasource, kiểm `valid()`
+ bảng tồn tại):

- **`addModelData(modelId, data, operatorId, operatorName)`** (dòng 702):
  (a) `MdmCodeGenerator.generateAutoCodes` bơm mã tự sinh vào `data`;
  (b) `setPresetFieldsForCreate` — sinh `MDM_ID` bằng snowflake (`IdUtil.getSnowflakeNextId`), set
  `CREATOR_ID/CREATE_BY/CREATE_TIME`, `STATUS="0"`, `DATA_SOURCE=手工录入`;
  (c) `validateFieldLengths` (độ dài so với `columnLength`) + **`validatePrimaryKeyUniqueness`** (các cột `pkFlag=1`,
  trừ `MDM_ID`, ghép thành khoá tổ hợp, chạy `SELECT COUNT(*)` kiểm trùng; có null thì bỏ qua);
  (d) ghép `INSERT INTO <table> (...) VALUES (...)` bằng `String.format` + `formatSqlValue` rồi `dbQuery.update`;
  (e) nếu thành: ghi maintain record (loại `MANUAL`), gọi `pushAfterCommit`, cập nhật `dataCount`.
- **`updateModelData`** (dòng 856): bắt buộc có `MDM_ID` trong `data`, tách ra làm WHERE; `setPresetFieldsForUpdate`
  ép `UPDATE_*`; kiểm độ dài + trùng khoá (loại chính nó qua `excludeId`); ghép `UPDATE ... SET ... WHERE MDM_ID=`.
- **`deleteModelData`** (dòng 785): **xoá mềm** `DEL_FLAG='1'` + set `UPDATE_*`; sau đó `SELECT *` bản ghi để push.
- **`updateModelDataStatus`** (dòng 952): đổi `STATUS` (bật/dừng dữ liệu) + `UPDATE_*`.
- **`generateAutoCodes(modelId)`** (endpoint xem trước) và **`MdmCodeGenerator`**: lọc cột `codeFlag` + `codeGenType`
  tự sinh; mỗi cột lấy `SELECT MAX(col) WHERE col LIKE 'prefix-[datePart-]%'` (tận dụng thứ tự từ điển của chuỗi
  cố định độ dài để `MAX` = số thứ tự lớn nhất), +1, format bù `0`, nối `prefix-datePart-serial` bằng dấu `-`.
  Reset theo `codeRestType` quyết định LIKE có kèm `datePart` hay không.

→ Lưu ý: qData **không có bước duyệt maker-checker cho dữ liệu master** — người có quyền `mdm:model:model:add/edit`
ghi thẳng. "Duyệt" chỉ tồn tại ở *trạng thái bản ghi* (`STATUS` bật/dừng), không phải quy trình phê duyệt. Đây là
khác biệt lớn với mô hình "LLM đề xuất, người quyết + maker-checker" của ta.

### 3.3 Push ra downstream (`MdmPushServiceImpl`, `MdmIncrementalPushServiceImpl`)

**Toàn lượng — `push(id, triggerType)`** (dòng ~250): kiểm đăng ký hữu hiệu + `pushMode=全量`; lấy mapping cột
`pushFlag=1`; lấy model + datasource; `dbDialect.buildQuerySqlFields(...)` dựng SELECT các `sourceColumn` từ
`tableName`, luôn thêm `WHERE DEL_FLAG='0'` và (nếu scope=`启用`) `AND VALID_FLAG='1'`; `queryList` lấy dữ liệu; chuẩn
hoá key về case-insensitive `TreeMap`; rồi gọi overload `push(mdmPush, triggerType, dataList, columnMappingList)`.

**Lõi gửi — `push(mdmPush, triggerType, dataList, columnMapping)`** (dòng ~310, `REQUIRES_NEW`):
1. Tạo `MdmPushInstance` trạng thái `PUSHING`, ghi log "tạo instance".
2. **Biến đổi mỗi dòng theo mapping**: `rowObj[targetColumn] = row[sourceColumn]`; nếu `transformRule=DICT` thì tra
   `dicts` JSON (`key`→`value`); `null` thì lấy `defaultValue`.
3. Gói body `{"mdmCode": modelCode, "data": [...]}`, serialize JSON.
4. Gửi `HttpUtil.createRequest(method, receiverUrl).body(bodyJson)` (Hutool), timeout theo cấu hình.
5. Đọc phản hồi: `success=true` → lấy `data.successCount/failCount`, gọi `instance.success`; ngược lại ghi
   `instance.fail`. Mỗi bước `pushLogAppend`; kết thúc ghi token `FINALIZE_SESSION` (`FINALIZE_TOKEN`) để đóng phiên log.
6. **Thử lại**: có khung vòng lặp `attempt`/`Thread.sleep(interval)` nhưng **hiện bị tắt cứng** `maxRetries = 0` kèm
   `//TODO 暂时不做重试`; **xác thực cũng `//TODO 认证暂时不做`** — tức auth Token khai trong DO nhưng chưa gắn vào request.

**Tăng dần — `MdmIncrementalPushServiceImpl.pushAfterCommit(modelId, data)`**: được gọi ở cuối mỗi
add/update/delete/status. Nó chuẩn hoá `data` (Date→epoch millis, byte[]→Base64), rồi **đăng ký
`TransactionSynchronization.afterCommit`**: sau khi transaction duy trì commit mới `push`. Trong `push`: tìm các đăng
ký `pushMode=增量` của model, bỏ qua đăng ký vô hiệu; nếu `pushScope=启用` mà bản ghi không `STATUS/VALID=1` thì bỏ;
còn lại gọi `mdmPushService.push(subscription, AUTO, [row], null)` trong transaction mới.

→ **Mẫu hay**: "ghi master → commit → tự động đẩy bản ghi vừa đổi cho mọi hệ thống đăng ký tăng dần". Nhưng là
**publish trực tiếp HTTP sau commit** (không outbox), nên nếu HTTP lỗi thì mất sự kiện (chỉ log, nuốt exception) —
chính xác là thứ outbox của ta sinh ra để tránh.

---

## 4. Ánh xạ sang Data-Agent

- **MDM có nằm trong phạm vi sản phẩm ta không? → KHÔNG.** `docs/PRODUCT.md` §5.1 (F1–F15) không có hạng mục quản lý
  dữ liệu chủ; §5.2 liệt kê "agent **ghi dữ liệu khách hoặc DDL**" và "gói Publisher bán dữ liệu" ([D8]) vào mục
  **không làm**. Data-Agent là nền *phân tích đọc*: bất biến "raw bất biến", "structured không qua chunk/embedding",
  "query tại chỗ mặc định". MDM ngược lại là *tạo bảng + ghi/sửa dữ liệu nghiệp vụ* — do người vận hành, không phải
  agent. Vì vậy **không bê MDM vào core**; chỉ rút vài mẫu thiết kế.
- **Thứ gần nhất trong code ta là "Ghi ngược về nguồn"** (`docs/design/data.md` §12, `writeback_exec.py`): cũng ghi ra
  kho ngoài, nhưng ta làm chặt hơn hẳn MDM — chỉ PostgreSQL, chỉ bảng trong `writeback_tables`, qua
  `writeback_secret_ref` (không bao giờ tài khoản đọc), **maker-checker bắt buộc** (người thứ hai duyệt), so dấu vân
  tay trước/sau, giao dịch staging + kiểm tổng từng cột, **không xoá**, chụp MinIO. MDM của qData không có gì trong
  số này. → Dùng MDM làm *đối chứng ngược*: nếu sau này mở outbound/writeback rộng hơn, giữ các bảo chứng của §12,
  đừng lùi về mức MDM.
- **Mẫu đáng lấy (ý tưởng, không lấy mã):**
  - *Preset field tách khỏi nghiệp vụ* (`MdmModelPresetFieldEnum`) ↔ cột kiểm toán/soft-delete của ta — khung "hệ
    thống bơm, người không sửa" rõ ràng.
  - *Vòng đời nháp→phát hành* (metadata trước, vật chất hoá sau) ↔ draft/published của semantic model & dataset
    (`data.md` §4.2).
  - *afterCommit distribution* ↔ **outbox + relay** (ADR-06): cùng mục tiêu "chỉ phát sau khi commit", nhưng ta làm
    qua `<schema>.outbox` + `worker_agent/events.py`, không publish trực tiếp.
  - *Mapping cột + transform từ điển + instance/log* ↔ nếu cần đẩy dữ liệu ra ngoài: tách rõ cấu hình đăng ký, lần
    chạy, và log từng bước là mẫu sạch.

---

## 5. Rủi ro & giới hạn (ghi để không lặp lại)

- **SQL ghép chuỗi (`String.format` + nội suy giá trị người nhập)** trong add/update/delete/status: giá trị đi qua
  `formatSqlValue`/`quoteIdentifier` nhưng không dùng `PreparedStatement` cho giá trị; `updateModelDataStatus` chỉ
  `status.replace("'","''")` thủ công. → nguy cơ SQL injection. Ta phải tham số hoá, không nội suy.
- **Push nuốt lỗi**: incremental push `catch (RuntimeException) { log.error(...) }` rồi bỏ qua; không hàng đợi, không
  retry (retry bị `//TODO` tắt). Mất bản ghi nếu downstream chết. Ta có outbox để tránh.
- **Xác thực push chưa làm** (`//TODO 认证暂时不做`): `authToken` khai trong model nhưng không gắn vào HTTP request.
- **Không maker-checker cho dữ liệu master**: ai có quyền là ghi thẳng vào kho đích; chỉ có audit log sau sự việc,
  không có duyệt trước.
- **Mâu thuẫn trạng thái phát hành**: comment DO nói `status 9=已发布` nhưng `createMdmMaterializedTable` set `"3"`;
  **chưa xác minh** ý nghĩa dict thực tế — cần xem bảng dict `mdm_model_status` nếu muốn chắc.
- **`MdmModelPresetFieldEnum` có hai hằng trùng `fieldName="STATUS"`** (`VALID_FLAG` và `STATUS` cùng trỏ cột
  `STATUS`): **chưa xác minh** đây là lỗi hay cố ý; có thể gây nhầm khi suy luận cột.
- **Xoá mô hình bị chặn nếu có maintain/push record** (`removeMdmModel`): an toàn, nhưng nghĩa là model đã dùng thì
  không xoá được — khác chính sách retire có phiên bản của ta.

---

## 6. Phụ lục: mô-đun `qdata-module-system` (lướt controller)

Danh sách controller (đường dẫn rút gọn từ `.../controller/`):

- **Khung quản trị chung kiểu RuoYi — ít giá trị tham chiếu** (ta đã có Keycloak + mô hình quyền A2 riêng): `auth/`,
  `system/Sys{User,Role,Menu,Post,Dept,Dict{Type,Data},Config,Notice,Profile,Register,Login,Index}`,
  `monitor/{Cache,Server,SysLogininfor,SysOperlog,SysUserOnline}`, `common/{Captcha,Common}`, `category/SystemCategory`,
  `system/message/{Message,MessageTemplate}`, `tool/Test`. Đây là auth/user/role/menu/dict/notice/log cổ điển.
- **Đáng chú ý hơn:**
  - `ca/CaCertController` + `ca/CaSubjectController` — có vẻ là **quản lý chứng thư CA** (cert + subject). Lạ so với
    một nền BI; **chưa xác minh** dùng cho ký số dữ liệu hay cho HTTPS nội bộ. Nếu Data-Agent cần ký receipt/chữ ký
    số sau này, đáng xem lại — nhưng hiện ngoài phạm vi.
  - `system/SysSyncDataController` — **đồng bộ dữ liệu** (nền tảng ↔ hệ thống khác); liên quan khái niệm tới push của
    MDM, nhưng **chưa đọc sâu**.
  - `updater/UpdaterController` + `updater/SystemVersionTrackController` — **tự cập nhật phiên bản sản phẩm** +
    theo vết version. Cơ chế ship bản vá cho on-prem; ta deploy bằng Ansible/Argo nên không cần.
  - `example/pay/PaymentController` — thanh toán, có vẻ code ví dụ; không liên quan.

Nhận định: ~80% module system là khung CRUD quản trị tiêu chuẩn (bỏ qua). Chỉ `CaCert/CaSubject`, `SysSyncData` và
`Updater/VersionTrack` là có *ý tưởng* riêng, và cả ba đều ngoài phạm vi Data-Agent hiện tại.

---

## Kết luận

MDM của qData là một module **authoring dữ liệu chủ hoàn chỉnh về chức năng**: định nghĩa mô hình (phân loại → mô
hình → cột, có preset + chuẩn data element + quy tắc sinh mã), vật chất hoá thành bảng vật lý trên kho đích, cho
người nhập/sửa/xoá-mềm/bật-dừng từng bản ghi với kiểm trùng khoá và audit log, rồi **phân phối ra hệ thống hạ nguồn**
cả toàn lượng lẫn tăng dần (afterCommit) qua HTTP + mapping cột + transform từ điển. Về mặt sản phẩm, **toàn bộ năng
lực này nằm ngoài phạm vi Data-Agent** (ta là nền phân tích đọc; ghi dữ liệu khách/DDL là "không làm" theo
PRODUCT.md §5.2). Giá trị tham chiếu nằm ở *vài mẫu thiết kế*: tách preset/nghiệp vụ, vòng đời nháp→phát hành, và
phân phối-sau-commit (đối chiếu với outbox của ta). Phần ghép SQL, thiếu maker-checker, thiếu outbox/auth là **mức
tối thiểu ta không được lùi về** — writeback (`data.md` §12) đã vượt xa. Không đưa mã/SQL/thương hiệu qData vào sản
phẩm (giấy phép).
</content>
</invoke>

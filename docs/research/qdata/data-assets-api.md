# qData — Quản lý tài sản dữ liệu & Xuất bản Data API

**Nguồn:** qData (Jiangsu Qiantong Technology), bản sao cục bộ tại `~/Dev/Projects/qData`, đọc ngày 20/12/2026.
Backend Java 17 / Spring Boot / MyBatis-Plus, phân rã theo module Maven (`qdata-module-da`, `qdata-module-ds`).
Frontend Vue 3.

**Giấy phép:** Apache-2.0 *kèm điều khoản bổ sung của qData* (giữ logo, thông báo bản quyền/giấy phép, attribution).
Phần mã chức năng là Apache-2.0 nên trích dẫn trong ghi chú nghiên cứu nội bộ (nêu rõ nguồn) là hợp lệ — xem
[`../licences.md`](../licences.md). **Không** đưa mã, cấu hình nguyên văn hay thương hiệu qData vào sản phẩm; đây chỉ
là **tham chiếu ý tưởng + thiết kế**.

**Phạm vi file đã đọc (bỏ phần `DaDiscovery*` — thuộc agent "catalog"):**
`qdata-module-da`: `DaAssetApiServiceImpl`+DO, `DaAssetApiParamDO`, `DaAssetApplyServiceImpl`+DO+Controller,
`DaAssetmartApplyServiceImpl`+DO+Controller, `DaAssetMartDO`, `DaAssetAuditRule/Schedule/AlertDO` + `AuditScheduleServiceImpl`
+ controller audit.
`qdata-module-ds`: `MappingHandlerMapping`, `RequestHandler`, `RequestInterceptor`, `ApiMappingConfig`, `StartedUpRunner`,
`ApiMappingEngine`, `DsApiServiceImpl`+`DsApiController`+`DsApiDO`+`ExecuteConfig`/`ReqParam`, `SqlBuilderUtil`, `AsyncTask`,
`DsCheckClientToken(Interceptor)`, `DsAuthController`, `DsTokenConfigure`, `DsDataLoaderImpl`, `ApiJwtUtil`.

---

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Đăng ký động route REST lúc chạy** từ bản ghi DB (`MappingHandlerMapping.registerMapping` nạp `DsApiDO` vào `RequestMappingHandlerMapping`) | **Lấy (ý tưởng)** | Đây là năng lực ta **chưa có**: biến một bảng/truy vấn đã duyệt thành endpoint `GET/POST /services/v1.0.0/...` có versioning, không cần code lại. Hợp với P06 data product — "xuất bản" một sản phẩm thành API đọc. Lấy *cơ chế đăng ký/thu hồi route theo trạng thái*, không lấy cách nhét vào Spring. |
| **Fragment SQL điều kiện `${ AND col = :param }` + named-param** (`SqlBuilderUtil.buildHql`/`applyFilters`) | **Lấy (ý tưởng)** | Mẫu rất gọn để biến tham số request → mệnh đề WHERE tuỳ chọn mà **vẫn bind tham số** (không nối chuỗi giá trị). Khối nào thiếu tham số thì bị loại cả khối. Đối chiếu với compiler ngữ nghĩa của ta khi cần "API có tham số lọc". |
| **Hợp đồng tham số I/O cho API** (`ReqParam` {paramName, whereType, paramType, nullable, defaultValue} + `ResParam`) | **Tham chiếu** | Giống "hợp đồng đầu ra trước thực thi" (bất biến 16) ở quy mô endpoint. Ta có hợp đồng A3 phong phú hơn; lấy ý "mỗi tham số khai operator (whereType) + kiểu". |
| **Maker-checker bằng một trường `status` + endpoint sửa** (apply→approve/reject) | **Bỏ (làm đối chứng)** | Không ép người thứ hai, không OCC, không log bất biến: cùng một user role duyệt có thể tự duyệt. Ta đã có duyệt **hai người** (D22, `org.two_people`) + ETag/If-Match (bất biến 5, 10) mạnh hơn hẳn. |
| **Audit theo lịch = cron + bind task DolphinScheduler ngoài** (`DaAssetAuditSchedule`: `cronExpression`, `taskCode`, `systemJobId`) | **Tham chiếu** | Ý hay: tách *định nghĩa lịch* (DB) khỏi *bộ chạy* (scheduler ngoài), kết quả đổ về bảng `DaAssetAuditRule` (totalCount/issueCount/batchNo) và sinh `DaAssetAuditAlert` theo `batchNo`. Ta nên giữ mô hình "mỗi lần chạy = một batchNo + bản ghi kết quả + cảnh báo", nhưng chạy nội bộ (không phụ thuộc DolphinScheduler). |
| **Xác thực cổng runtime bằng OAuth2 client-credentials** (`DsAuthController /oauth2/client_token`, Sa-Token) | **Tham chiếu** | Đúng mẫu "ứng dụng gọi máy-máy": cấp `client_token` theo `client_id/secret`. Ta dùng token + năng lực A2 theo người; nếu mở Data API máy-máy thì đây là mẫu tham chiếu cho kênh `client`. |
| **Che dữ liệu (desensitization) ở runtime** (`encryptQueryResultList/Map`) | **Bỏ** | Trong code **đã bị comment toàn bộ** — runtime không hề áp mask. Kiểm quyền theo người gọi (`RequestInterceptor` phần apply) và rate-limit cũng bị comment. Đây là mức ta **không được lùi về**; ta có RLS/CLS, mask cột, point-in-time. |
| **`DaAssetApi`/`DaAssetApiParam` = "publish bảng thành API"** | **Hiểu lại (đính chính)** | **KHÔNG** phải vậy: hai bảng này đăng ký *API bên thứ ba* (có `url`, `httpMethod`, `developerName`, `appName`) để **forward** (`apiServiceType=3`). Việc "publish tài sản thành Data API đọc SQL" nằm ở **`DsApi`** của module-ds. Xem §1, §5. |

---

## 1. Kiến trúc hai module

- **`qdata-module-da`** — *quản trị tài sản*: catalogue tài sản (`DaAsset` + con: Column/Files/Geo/Gis/Video/Api),
  data mart (`DaAssetMart`), nguồn (`DaDatasource`), mức nhạy cảm (`DaSensitiveLevel`), thuật ngữ (`AssetColumnTerm`),
  và các luồng **xin–duyệt** (`DaAssetApply`, `DaAssetmartApply`, `DaAssetOperateApply`/`Log`) + **audit** (Rule/Schedule/Alert).
  Toàn bộ là CRUD MyBatis-Plus (`*Controller` → `*ServiceImpl extends ServiceImpl<Mapper,DO>`), logic nghiệp vụ mỏng.
- **`qdata-module-ds`** — *cổng Data API*: nơi **định nghĩa + xuất bản + phục vụ** API dữ liệu (`DsApi`), nhật ký gọi
  (`DsApiLog`), xác thực (`DsAuth`/Sa-Token OAuth2). Đây là phần "runtime" thật sự của năng lực Data API.

Hai module nối nhau qua interface `*-api`: module-ds gọi `IDaDatasourceApiService.getDatasourceById(...)` để lấy cấu hình
nguồn, và `IDaApiOutService`/`IDaAssetGisOutService` để forward API bên thứ ba. module-da không gọi ngược module-ds.

**Điểm kiến trúc đáng lấy:** route của Data API **không khai bằng annotation** mà **đăng ký lúc chạy**. `ApiMappingConfig`
dựng một `MappingHandlerMapping` bọc Spring `RequestMappingHandlerMapping`; mỗi `DsApiDO` ở trạng thái đã phát hành được
nạp thành một route trỏ về đúng một method chung `RequestHandler.invoke`. Khi app khởi động, `StartedUpRunner.run` nạp mọi
`DsApi` có `status = WAIT` và gọi `registerMapping` cho từng cái.

---

## 2. Mô hình dữ liệu (DO chính)

### `DS_API` (`DsApiDO`) — định nghĩa + hợp đồng một Data API
| Cột | Ý nghĩa |
| --- | --- |
| `catId`, `catCode` | Danh mục (phân cây API) |
| `name`, `apiVersion`, `apiUrl`, `reqMethod` | Tên, phiên bản (mặc định `v1.0.0`), đường dẫn, HTTP method. Bộ ba (name, version, url) là khoá chống trùng (`repeatFlag`) |
| `apiServiceType` | Loại nhà cung cấp: khác `3`/`4` = truy vấn DB; `3` = forward API bên thứ ba; `4` = dịch vụ file |
| `resDataType` | Dạng kết quả: `1` chi tiết (1 bản ghi), `2` danh sách, `3` phân trang |
| `configJson` | JSON `ExecuteConfig` (nguồn + bảng + fieldParams **hoặc** `sqlText`) — xem dưới |
| `reqParams` / `resParams` | JSON mảng `ReqParam` / `ResParam` (hợp đồng I/O), nạp lười vào `reqParamsList`/`resParamsList` |
| `denyIp` | Blacklist IP, phân tách bằng dấu phẩy |
| `limitJson` | Cấu hình rate-limit (hiện **không dùng** — xem §4) |
| `transmitType`, `apiId`, `headerJson` | Dành cho forward bên thứ ba |
| `status` | Trạng thái phát hành (ENABLE/DISABLE/WAIT) |

`ExecuteConfig`: `sourceId`, `apiServiceType` (ở đây là *cách cấu hình*: FORM vs SCRIPT), `tableId/tableName`, `dbName`,
`sid`, `dbType`, `fieldParams[]`, và `sqlText` (SQL có đánh dấu `${ }` + `:named`).
`ReqParam`: `paramName`, `nullable`, `paramComment`, `whereType` (operator: `=`, LIKE, LIKE_LEFT/RIGHT, IN, NULL, NOT_NULL…),
`paramType` (kiểu), `exampleValue`, `defaultValue`. `ResParam`: `fieldName`, `fieldComment`, `dataType`, `dateFormat`.

### `DA_ASSET_API` (`DaAssetApiDO`) + `DA_ASSET_API_PARAM` — **API bên thứ ba** đăng ký làm tài sản
`url`, `httpMethod`, `developerName`, `appName`; param có `name/type/requestFlag/columnType/defaultValue`. Dùng cho
**forward** (`ApiMappingEngine.executeServiceForwarding` → `IDaApiOutService`), **không** phải publish bảng.

### `DA_ASSET_MART` (`DaAssetMartDO`) — tài sản lên "chợ" để người khác xin dùng
`name`, `catCode`, `assetId`, `martType` (`1` bảng DB / `2` API ngoài / `3` tài nguyên file), `status` (`1` chưa phát hành /
`2` đã phát hành / `3` đang duyệt / `4` bị trả), `relatedApi`, `frequency`, `contactId`.

### `DA_ASSETMART_APPLY` / `DA_ASSET_APPLY` — đơn xin dùng (maker-checker)
Mart-apply: `assetMartId`, `applyPersonId`, `applyType` (`1` dài hạn / `2` tuỳ biến), `starttime`/`endtime`,
`status` (`1` chưa cấp / `2` chờ cấp / `3` đã duyệt / `4` đã bác / `5` đã gỡ), `applyReason`, `approvalReason`.
Asset-apply: `assetId`, `projectId/projectCode`, `sourceType` (`0` xin / `1` tự tạo), `applyReason`, `approvalReason`, `status`.

### `DA_ASSET_AUDIT_*` — kiểm định chất lượng tài sản theo lịch
- `DaAssetAuditRuleDO` (bản ghi **kết quả**): `tableName/columnName`, `ruleName`, `qualityDim`, `ruleType`, `ruleLevel`,
  `ruleConfig`, `totalCount`, `issueCount`, `auditTime`, `batchNo`.
- `DaAssetAuditScheduleDO` (**lịch**): `scheduleFlag` (bật/tắt), `cronExpression`, `nodeId/nodeCode/taskId/taskCode`,
  `systemJobId` (bind tới một task DolphinScheduler + một job scheduler hệ thống).
- `DaAssetAuditAlertDO` (**cảnh báo**): `batchNo`, `auditTime`, `alertTime`, `alertMessage`, `alertChannels` (JSON),
  `alertChannelResult`.

---

## 3. Luồng A — Xuất bản một bảng thành Data API (`DsApiServiceImpl`)

Tất cả qua `DsApiController` (`/ds/api`, có `@PreAuthorize` theo quyền `da:asset:edit` / `ds:api:*`). Ba bước:

1. **Phân tích SQL để rút hợp đồng** — `POST /ds/api/sqlParse` → `DsApiServiceImpl.sqlParse(SqlParseDto)`:
   gỡ dấu `${`/`}`, dùng **JSqlParser** (`CCJSqlParserUtil.parse`) + `multipleSqlParse` duyệt FROM/JOIN/SELECT/WHERE để
   - rút `vars` = các `:namedParameter` trong WHERE/ON → sinh `ReqParam[]`;
   - rút cột SELECT, map alias→bảng, tra metadata cột thật (`dbQuery.getTableColumns`) → sinh `ResParam[]` (tên, comment, kiểu).
   (Hỗ trợ SQL Server với `withSquareBracketQuotation`.)

2. **Lưu định nghĩa** — `POST /ds/api` → `saveDataApi` → `shareCode(dataApi)`:
   - Nếu `ExecuteConfig.apiServiceType == FORM` (cấu hình bằng chọn bảng + field, không viết SQL): gọi
     `sqlJdbcNamedParameterBuild` → dựng tên bảng theo phương ngữ (`DialectFactory.quoteNamespace` cho KingBase/Postgres/SQLServer
     có `db.schema.table`, còn lại `db.table`), `SelectUtils.buildSelectFromTableAndExpressions(table, resParams)` dựng
     `SELECT <resFields> FROM <table>`, rồi `SqlBuilderUtil.buildHql(select, reqParams)` **gắn** `WHERE 1=1` + mỗi `ReqParam`
     thành một khối `${ AND col <op> :col }` (xem §6). SQL này ghi vào `ExecuteConfig.sqlText`.
   - Nếu `SCRIPT`: giữ nguyên `sqlText` người dùng viết (đã có `${ }` + `:named`).
   - `apiServiceType == "3"` (forward): bỏ qua dựng SQL, insert thẳng.
   - Insert DB; **nếu `status == "1"`** gọi `invokeReleaseOrCancelApi(id, "1")` để phát hành ngay.

3. **Phát hành / thu hồi** — `GET /ds/api/release/{id}` → `releaseDataApi`: set `status = ENABLE`, gọi
   `invokeReleaseOrCancelApi(id,"1")`. `GET /ds/api/cancel/{id}` → `cancelDataApi`: set `DISABLE` + `"2"`.
   `invokeReleaseOrCancelApi` đẩy việc sang `AsyncTask.releaseOrCancelDataApi` (async): nạp lại `DsApiDO` rồi
   `mappingHandlerMapping.registerMapping(api)` (phát hành) hoặc `unregisterMapping` (thu hồi). `registerMapping` dựng
   `RequestMappingInfo` tại path `/services/{version}/{apiUrl}` + method, và nếu path đã tồn tại thì gỡ trước khi đăng ký lại.

> Thử nghiệm trước khi phát hành: `POST /ds/api/serviceTesting` → `serviceTesting` chạy đúng pipeline runtime (§4) nhưng
> trên tham số mẫu người dùng nhập, trả JSON (ép `Long`→`String` để JS không mất số).

---

## 4. Luồng B — Runtime phục vụ API đã phát hành (`RequestHandler` → `ApiMappingEngine`)

Khi client gọi `GET/POST /services/v1.0.0/<apiUrl>?<params>`:

1. **Xác thực cổng** (Spring interceptor, `DsTokenConfigure` đăng ký cho `/**`): `DsCheckClientTokenInterceptor.preHandle`
   kích hoạt vì `RequestHandler.invoke` có `@DsCheckClientToken`. Hai ngả:
   - header `apiToken` có giá trị → cho qua (đặt vào Sa-Token storage; "quyền do `RequestInterceptor` kiểm sau" — nhưng phần
     kiểm đó đã bị comment, xem cuối mục);
   - nếu không → `SaOAuth2Util.checkClientToken(param "client_token")`; null thì chặn.
   Token do `DsAuthController POST /oauth2/client_token` cấp (grant `client_credentials`, `client_id`+`client_secret`);
   client model tải từ `DsDataLoaderImpl.getClientModel` → `ClientApi.getClient` (bảng `att` client, có `secret`, scope
   `openid/userid/userinfo`). `ApiJwtUtil` giữ hằng TTL (7 ngày / refresh 30 ngày) nhưng chỉ có `getUsername` — phần còn lại chưa nối.

2. **Định tuyến + gom tham số** — `RequestHandler.invoke` (một method phục vụ *mọi* Data API):
   gom `pathVariables` + `requestParams` + `requestBody` vào một `Map params`;
   `MappingHandlerMapping.getMappingApiInfo(request)` tra `DsApiDO` theo `BEST_MATCHING_PATTERN` (key = `method:path`).

3. **Tiền xử lý** — `RequestInterceptor.preHandle`:
   - chặn IP nằm trong `denyIp` (blacklist);
   - bỏ `client_token` khỏi params; với mỗi `ReqParam` khai trong API, kiểm **kiểu** giá trị (`ParamType.parse`).
   - *Đã comment*: kiểm quyền theo người gọi (so username với đơn `DataApiApply`), và **rate-limit** bằng Redis.

4. **Thực thi** theo `apiServiceType`: `3` → `executeServiceForwarding` (forward HTTP bên thứ ba);
   `4` → `executeFileService` (trả file — thân hàm đã comment); còn lại → `ApiMappingEngine.execute(api, params)`:
   - parse `configJson` → `ExecuteConfig`; `IDaDatasourceApiService.getDatasourceById(sourceId)` → `DbQueryProperty`
     (type/ip/port/config) → `DataSourceFactory.createDbQuery` (kết nối tới **nguồn**, không phải DB hệ thống);
   - nếu `sqlText` rỗng thì dựng tại chỗ (giống §3); `SqlBuilderUtil.applyFilters(sqlText, params)` → `SqlFilterResult`
     (SQL cuối + `acceptedFilters`);
   - theo `resDataType`: `3` → `dbQuery.queryByPage(sql, filters, offset, pageSize, cache)`; `2` → `queryList`; `1` → `queryOne`
     (`pageNum/pageSize` lấy từ params, mặc định 1/20);
   - `encryptQueryResultList/Map` (mask) **đã comment toàn bộ → không mask gì**;
   - trả `AjaxResult.success(value)`.

5. **Nhật ký** — khối `finally` của `invoke` dựng `DsApiLogDO` (thời điểm, thời gian chạy, `callerIp`, `callerUrl`,
   `callerParams`, `callerSize` = số bản ghi, `status` 1/0, `msg` lỗi) và `AsyncTask.doTask` lưu **bất đồng bộ**.
   `callerId`/`callerBy` hardcode `"0"`/`"-"` (chưa gắn danh tính người gọi vào log — **chưa xác minh** vì sao để trống).

> Tổng kết bảo mật runtime *thực tế đang chạy*: chỉ còn (a) client_token hợp lệ **hoặc** chỉ cần có header `apiToken`,
> (b) blacklist IP, (c) kiểm kiểu tham số. Kiểm quyền theo người, rate-limit, mask cột đều đã bị vô hiệu trong code.

---

## 5. Logic cốt lõi: fragment SQL điều kiện + named-param (`SqlBuilderUtil`)

Đây là phần "đúng logic" đáng tham chiếu nhất của năng lực Data API. Hai chiều:

**Dựng (`buildHql`)** — từ `SELECT ... FROM table` + `List<ReqParam>`, nối `WHERE 1 = 1` rồi mỗi tham số một khối
`${ }` theo `whereType`. Trích khung sinh ra (diễn giải, không nguyên văn prompt):

```
SELECT id, name, dept FROM "db"."schema"."emp"
 WHERE 1 = 1
 ${ AND name  LIKE  '%' :name '%' }     -- whereType = LIKE
 ${ AND dept  =     :dept }             -- whereType = =
 ${ AND id    IN (  :id ) }             -- whereType = IN
 ${ AND quit  IS NULL }                 -- whereType = NULL  (không cần value)
```

**Áp (`applyFilters(sql, filters)`)** — quét từng khối `${ ... }`:
- parse khối để lấy danh sách `:named` (`NamedParameterUtil.parseSqlStatement`); khối không có named-param → ném lỗi
  `ds.error.sql.key.missing`;
- **nếu tất cả** named-param của khối có mặt trong `filters` **và** giá trị không rỗng (`isAcceptedKeys`/`isValuePopulated`)
  → giữ khối (bỏ dấu `${ }`), đồng thời gom các cặp (tên→giá trị) vào `acceptedFilters` qua `NamedParameterUtil.buildValueArray`;
- ngược lại → **xoá cả khối** khỏi SQL.
- Kết quả: `SqlFilterResult{ sql, acceptedFilters }`. SQL vẫn dùng `:named`; giá trị truyền xuống `DbQuery` **bằng binding**
  (không nối chuỗi giá trị) → an toàn injection ở phần *giá trị*. Tên bảng/cột đến từ cấu hình, được quote bằng
  `DialectFactory.quoteNamespace` theo phương ngữ.

→ **Lấy (ý tưởng)**: mẫu "mỗi tham số lọc là một khối tuỳ chọn, thiếu tham số thì bỏ khối, giá trị luôn bind" rất gọn cho
nhu cầu "API/metric có bộ lọc tuỳ chọn". Ta map được sang compiler ngữ nghĩa: tham số → predicate tuỳ chọn trên measure/dim.

---

## 6. Luồng C — Xin dùng & duyệt (maker-checker) và audit theo lịch

### 6.1 Xin–duyệt tài sản / mart
Không có endpoint "approve" riêng: duyệt = **sửa trường `status`** qua `PUT` của chính controller apply.

- **Tạo đơn** (`DaAssetApplyServiceImpl.createDaAssetApply`): set `status="1"` (chờ), chống trùng theo (asset, project);
  nếu đơn cũ đang `"2"` (đã bác) thì mở lại về `"1"`; nếu đang chờ/duyệt thì ném `da.error.apply.duplicate`.
  Mart (`createDaAssetmartApply`): chống trùng theo (mart, người, status ∈ {2,3}).
- **Duyệt/bác** (`updateDaAssetApply`): `updateById` đổi `status` + `approvalReason`; nếu `status != "1"` thì gửi thông báo
  cho người tạo (`iSysMessageService.send`, template `6L` bác / `5L` duyệt). Người duyệt lọc đơn chờ qua
  `GET /listManager`.

→ **Bỏ / đối chứng**: maker-checker ở đây là **máy trạng thái một trường, một bước**, không ép người thứ hai khác người tạo,
không OCC, không chụp bất biến. So với ta: bất biến 5 (người quyết) + **duyệt hai người** D22 (`org.two_people`) + OCC
ETag/If-Match (bất biến 10, `api.md` §5.4) + ghi ngược có "người thứ hai duyệt" và đối chiếu dấu vân tay (`data.md` §12).

### 6.2 Audit theo lịch + cảnh báo
`DaAssetAuditSchedule` lưu *cấu hình lịch*: `cronExpression` + bind tới một task **DolphinScheduler** ngoài
(`nodeCode`, `taskCode`, `systemJobId`). `*ServiceImpl` của schedule/rule/alert chỉ là CRUD + import Excel; **bộ chạy audit
thật không nằm trong module này** — nó là task chất lượng của DolphinScheduler (xác nhận gián tiếp: `DsApiController.checkApi`
ping DolphinScheduler; module `DaDiscovery*` cũng bind DolphinScheduler — *chưa xác minh* chi tiết node chạy luật).
Luồng suy ra: cron tới hạn → scheduler chạy node chất lượng theo `ruleConfig` → ghi **kết quả** vào `DaAssetAuditRule`
(`totalCount`, `issueCount`, `auditTime`, `batchNo`) → nếu vượt ngưỡng sinh `DaAssetAuditAlert` cùng `batchNo`
(`alertMessage`, `alertChannels` JSON, `alertChannelResult`).

→ **Tham chiếu**: mô hình "mỗi lần chạy = `batchNo` + bản ghi kết quả theo luật + cảnh báo đa kênh" sạch và dễ truy vết.
Ta nên giữ ý này nhưng chạy **nội bộ** (worker + cron của ta), gắn vào `quality_state`/cổng chất lượng (`data.md` §8), không
phụ thuộc scheduler ngoài.

---

## 7. Ánh xạ sang Data-Agent

| qData | Data-Agent | Ghi chú |
| --- | --- | --- |
| `DsApi` + đăng ký route động (`MappingHandlerMapping`) phục vụ `/services/.../{apiUrl}` | **Chưa có tương đương trực tiếp.** Gần nhất: kernel `/v1` (`api.md`) trả lời câu hỏi + P06 data product (`data.md` §11, `PRODUCT.md` §9) | Ta xuất bản *data product* đọc chéo Data Space (consumer), chưa xuất bản *endpoint REST tuỳ biến theo bảng*. Nếu muốn năng lực "Data API": lấy cơ chế đăng ký/thu hồi theo `status` + hợp đồng `ReqParam/ResParam`, nhưng chạy qua compiler ngữ nghĩa + `sql_guard` + RLS/CLS thay vì SQL thô. |
| `SqlBuilderUtil` `${ }`+`:named` | Compiler ngữ nghĩa + `query/executor.py`, `sql_guard` | Lấy *ý* "predicate lọc tuỳ chọn, bind giá trị"; ta không nối SQL thô theo cấu hình. |
| `ReqParam/ResParam` (hợp đồng I/O endpoint) | Hợp đồng A3 (`api.md` §3–4, `a2_endpoints.json`) + hợp đồng đầu ra (bất biến 16) | Ta có kiểm hình dạng yêu cầu/phản hồi chặt hơn (cổng A2/A3 chặn ở CI). |
| `DsAuth` OAuth2 `client_token` (Sa-Token) | Token + năng lực A2, kênh `client` (`api.md` §2.2–2.3) | Mẫu máy-máy; ở ta client thay người **không bao giờ được duyệt** (bất biến 12, `kernel/auth.py`). |
| apply→approve bằng `status` | Đề xuất chờ duyệt + **duyệt hai người** D22 + OCC (bất biến 5, 10) | Ta mạnh hơn: ép người thứ hai, If-Match, sự kiện outbox. |
| audit schedule/rule/alert (cron + DolphinScheduler) | Chất lượng dữ liệu `data.md` §8 (`quality_state`, cổng chất lượng), cron nội bộ | Ta chạy nội bộ, nối thẳng vào cổng chặn số sai ra câu trả lời. |
| `encryptQueryResult*` (đã tắt) | RLS/CLS, mask cột, PII profile (`data.md` §2.2, §7) | qData *thiếu thực thi*; ta có. |
| nhật ký gọi `DsApiLog` async | Nhật ký truy cập kernel (`api.md` §5.7), receipt (bất biến 14) | Log qData không gắn danh tính người gọi; ta có receipt mở tới SQL/tài liệu gốc. |

---

## 8. Rủi ro & giới hạn (ghi để không lặp lại)

- **Bảo mật runtime bị rỗng ruột**: mask cột, kiểm quyền theo người, rate-limit đều **comment** trong `ApiMappingEngine`
  và `RequestInterceptor`; chỉ cần header `apiToken` bất kỳ là qua cổng token. Tuyệt đối không bê sang ta.
- **Đăng ký route động vào Spring MVC**: `MappingHandlerMapping` giữ `static Map` + `register/unregister` runtime — tiện nhưng
  khó quan sát, dễ lệch giữa DB và bảng route trong bộ nhớ (chỉ nạp lúc khởi động + khi release/cancel; sửa thẳng DB không đồng bộ).
- **SQL thô theo cấu hình**: dù giá trị được bind, *tên bảng/cột/`sqlText`* đến từ cấu hình người dựng API; an toàn phụ thuộc
  quyền "ai được tạo API". Không có point-in-time, không RLS.
- **maker-checker một trường `status`**: người duyệt có thể trùng người tạo; không OCC → hai người sửa đồng thời ghi đè nhau.
- **Audit phụ thuộc DolphinScheduler ngoài**: bộ chạy luật không ở trong repo đọc được → *chưa xác minh* đầy đủ cách luật
  được biên dịch/chạy và ngưỡng sinh alert.
- **Đính chính dễ nhầm**: `DaAssetApi` = API bên thứ ba (forward), **không** phải "bảng → API". Việc publish bảng là `DsApi`.
- **Log không có người gọi** (`callerId="0"`, `callerBy="-"`) — chưa truy vết được ai gọi; *chưa xác minh* lý do.

---

## Kết luận

Năng lực "tài sản + Data API" của qData gồm bốn mảnh rõ ràng: (1) **xuất bản bảng/SQL thành endpoint REST** bằng cách
**đăng ký route động từ DB** (`DsApi` → `MappingHandlerMapping`), (2) **runtime** nhận request → token (Sa-Token
client-credentials) → build SQL từ fragment `${ }`+`:named` → chạy trên nguồn → trả JSON + log async, (3) **xin–duyệt**
tài sản/mart bằng máy trạng thái một trường `status`, (4) **audit theo lịch** tách *lịch* (cron + bind DolphinScheduler) khỏi
*kết quả* (`AuditRule` theo `batchNo`) và *cảnh báo* (`AuditAlert` đa kênh).

Đáng **lấy ý tưởng**: (a) đăng ký/thu hồi Data API theo trạng thái + hợp đồng tham số `ReqParam/ResParam` — năng lực ta chưa
có, hợp với P06; (b) fragment SQL điều kiện bind-an-toàn của `SqlBuilderUtil`; (c) mô hình audit `batchNo` = kết quả + cảnh báo
đa kênh. Phải **bỏ**: toàn bộ lớp bảo mật đã bị vô hiệu (mask/quyền/rate-limit), maker-checker một trường, và phụ thuộc
scheduler ngoài. Mọi thứ ta làm lại phải đi qua compiler ngữ nghĩa + `sql_guard` + RLS/CLS + duyệt hai người + OCC.
Không đưa mã/cấu hình/thương hiệu qData vào sản phẩm (giấy phép).

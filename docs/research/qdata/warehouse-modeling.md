# qData — Mô hình hóa kho dữ liệu (5 lớp + khung chỉ tiêu + vật chất hóa)

**Nguồn:** qData (Jiangsu Qiantong Technology), bản sao cục bộ tại `~/Dev/Projects/qData`, đọc ngày 20/12/2026.
Backend Java 17 / Spring Boot / MyBatis-Plus, phương ngữ DB đa nền (MySQL, Oracle/DM8, Postgres, Kingbase,
Highgo, Hive, GBase…). Lớp mô hình hóa nằm trong module `qdata-module-dm` (387 file Java), phụ trợ là
`qdata-module-dp`.

**Giấy phép:** Apache-2.0 *kèm điều khoản bổ sung của qData* (bắt buộc giữ logo, thông báo bản quyền/giấy phép,
attribution; gỡ/sửa phải mua giấy phép thương mại — header mỗi file Java nói rõ, xem `../licences.md`). Phần mã
chức năng là Apache-2.0 nên trích dẫn trong ghi chú nghiên cứu nội bộ (nêu nguồn) là hợp lệ. **Không** đưa mã,
tên lớp, prompt hay thương hiệu qData vào sản phẩm — đây chỉ là **tham chiếu ý tưởng + thiết kế**.

**Phạm vi file đã đọc:** trong `qdata-module-dm/qdata-module-dm-biz/.../module/dm/`:
- Controller (bề mặt): toàn bộ `controller/admin/{metric,model,modeling,entity,dm,dataSection,businessCategory}`.
- ServiceImpl (logic cốt lõi): `DmMetricAtomicServiceImpl`, `DmMetricDerivedServiceImpl`,
  `DmMetricBizConditionServiceImpl`, `DmModelMaterializedServiceImpl`; đọc lướt `DmModelServiceImpl`,
  `DmModelingServiceImpl`, `DmEntityServiceImpl`.
- DO (dal/dataobject): `DmMetric{Atomic,Derived,BizCondition,BizConditionLogicTree,BizConditionSegmentLogic}DO`,
  `DmModel{,Column,CollectStatisticsRel,ColumnLogicModelRel,Materialized}DO`, `DmDataLayerDO`, `DmDataDomainDO`,
  `DmThemeDomainDO`, `DmEntityDO`.
- Thuật toán/sinh-SQL: `utils/metric/SqlConditionValidator.java` (nơi duy nhất có logic SQL thật trong module).
- Phụ: `qdata-module-dp` controller `DpModel*`, `DpCodeMap*` và `DpCodeMapDO`, `DpModelDO` (chỉ đọc trường).

> Ghi chú phương pháp: khẳng định dưới đây neo vào class.method/field cụ thể. Những chỗ *chưa đọc thân hàm*
> (ví dụ `DbQuery.generateCreateTableSQL` nằm ở `common.database`, ngoài module dm) được đánh dấu **chưa xác minh**.

---

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng của qData | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Khung chỉ tiêu 3 tầng: nguyên tử (aggregateFun + cột) → phái sinh (+ chu kỳ thống kê + hạn định nghiệp vụ + hạt thống kê) → hiển thị** | **Tham chiếu** | Khớp tinh thần measure/metric của ta (`design/analytics.md`), nhưng ta mạnh hơn (compiler ngữ nghĩa thật, additivity, point-in-time). Lấy *cách phân rã* nguyên tử vs phái sinh và khái niệm "khẩu kính/口径 (caliber)" làm tài liệu hóa định nghĩa. |
| **"Hạn định nghiệp vụ" (biz condition) = mảnh WHERE SQL khai báo, có bản phân thời đoạn (segment) + cây logic AND/OR/NOT tổ hợp nhiều hạn định** | **Lấy (ý tưởng)** | Mô hình hóa "bộ lọc tái dùng, có tên, có version, có tham chiếu chéo" rất sạch. Ta chưa có khái niệm "filter dùng lại" cấp first-class; đáng cân nhắc cho segment/named-filter. |
| **`SqlConditionValidator`: parse mảnh điều kiện bằng Druid, bắt buộc biểu thức boolean, cấm subquery / tiền tố bảng / biến/placeholder, mọi field phải thuộc cột model** | **Lấy (ý tưởng)** | Mẫu "validate tĩnh bằng AST, không execute" rất tốt cho ô nhập điều kiện của người dùng. Đối chiếu với `backend/libs/sql_guard` (ta dùng sqlglot) — bổ sung ràng buộc "field phải thuộc model" cho các ô filter thủ công. |
| **Chỉ tiêu phái sinh được vật chất hóa thành *một cột* (columnCat=2, metricId) trong bảng tổng hợp DWS** | **Tham chiếu** | Đây là chỗ khác biệt lớn: qData coi metric là **cột của bảng DWS vật lý**, không phải measure biên dịch lúc hỏi. Ta theo hướng ngược lại (measure ảo, compile runtime). Lấy làm *đối chứng*: hiểu vì sao ta không muốn "đông cứng" metric thành cột. |
| **Vật chất hóa logical model → bảng vật lý: sinh `CREATE/ALTER TABLE` theo phương ngữ, chạy trên datasource đích, rồi đăng ký thành "data asset"** | **Tham chiếu** | Giống đường "derive/pipeline → dataset có phiên bản" của ta (`design/data.md` §4) nhưng của họ là DDL một chiều, không phiên bản `__v<n>`, không snapshot. Lấy *ý* "phát hành có log + đăng ký asset"; bỏ phần DDL thủ công. |
| **Phân lớp ODS/DIM/DWD/DWS/ADS + cây data domain/theme + thực thể (entity) làm trục tổ chức model & metric** | **Tham chiếu** | Khung tổ chức metadata công nghiệp chuẩn. Ta tổ chức theo Data Space + semantic model; không cần 5 lớp cứng, nhưng "domain/theme + entity" là cách gom metric/metrics hữu ích cho glossary. |
| **Bản đồ mã (`DpCodeMap`): originalValue → codeValue/codeName theo một data element (chuẩn dữ liệu)** | **Lấy (ý tưởng)** | Chuẩn hóa giá trị nguồn về mã chuẩn. Tương tự "value index + synonyms" của ta nhưng thiên về *chuẩn hóa ETL*. Cân nhắc cho bước chuẩn hóa dimension member. |
| **OCC bằng cột `version` + so sánh log-DO để quyết có tăng version; khóa `FOR UPDATE` khi sửa/xóa** | **Tham chiếu** | Khớp bất biến 5 (OCC thay last-write-wins) của ta. Cách họ "chỉ tăng version khi convertToLogDO khác nhau" là mẹo gọn để tránh đẻ version rác. |
| **Không có: kiểm quyền trước sinh, nhãn tin cậy, receipt/nguồn số, point-in-time, cổng chất lượng, eval** | **Bỏ (đối chứng)** | Toàn bộ khung này là *metadata governance tĩnh*; không đụng tới quyền/tin cậy/tái lập của ta (bất biến 13–17). Ta hơn hẳn — không lấy gì ở mảng này. |

---

## 1. Kiến trúc module & phân vai

`qdata-module-dm` là **lớp metadata mô hình hóa kho**: nó *khai báo* cấu trúc kho (phân lớp, domain, logical model,
chỉ tiêu) và *vật chất hóa* logical model ra bảng vật lý (DDL). Nó **không** chạy truy vấn phân tích và **không**
biên dịch chỉ tiêu thành SQL truy vấn. Việc *đổ số* vào bảng DWS là của đường ETL (module `dp`/`dpp`, ngoài phạm vi).

Chia gói theo nghiệp vụ, mỗi gói có `controller/admin/* → service/*Impl → convert → dal/{mapper,dataobject}`:

- **`dm` (nền tổ chức):** `DmDataLayer` (phân lớp, có `prefixName` = tiền tố tên bảng), `DmDataDomain` (数据域),
  `DmThemeDomain` (主题域, cây qua `parentId`/`levelCode`), `DmBusinessCategory`/`DmDataSection` (板块/phân loại nghiệp vụ).
- **`entity`:** `DmEntity` — thực thể nghiệp vụ (đối tượng vs hoạt động; thường vs phân cấp; sự kiện vs quy trình),
  có `parentEntityId` (kế thừa), `relEntityId`, `beforeEntityId` (thứ tự quy trình).
- **`model` + `modeling`:** `DmModel` (logical table), `DmModelColumn` (cột), các bảng quan hệ, và `DmModelMaterialized`
  (log + thực thi phát hành ra bảng vật lý). `DmModeling` là tiện ích dựng model theo trình thuật sĩ.
- **`metric`:** `DmMetricAtomic`, `DmMetricDerived`, `DmMetricBizCondition` (+ `LogicTree`, `SegmentLogic`), và
  bảng quan hệ `DmMetricDerivedBizConditionRel`. Mỗi loại có `*LogDO` (bảng lịch sử phiên bản).

Mẫu chung mọi ServiceImpl: `extends ServiceImpl<Mapper, DO>` (MyBatis-Plus), `@Transactional(rollbackFor=Exception)`,
OCC bằng cột `version`, ghi `*Log` khi nội dung đổi, và `DmRecentActivityRecorder.record(...)` ghi "hoạt động gần đây".

---

## 2. Mô hình dữ liệu (các bảng DO chính + ý nghĩa cột)

### 2.1 Phân lớp & tổ chức

- **`DmDataLayerDO`** — một lớp kho. Cột đáng chú ý: `name`, `engName` (vd `DIM`/`DWD`/`DWS`), `prefixName`
  (tiền tố tên bảng vật lý), `category`. 5 lớp điển hình: ODS / DIM / DWD / DWS / ADS. `engName` của lớp **được
  dùng để match** `DmModel.tableType` (xem `DmModelMaterializedServiceImpl.writeAssetOnSuccess`).
- **`DmDataSection` (板块)** → **`DmThemeDomainDO` (主题域)**: cây chủ đề; `dataSectionId`, `parentId`,
  `levelCode` (đường dẫn phân cấp), `dataLayerId`. Mọi model/metric đều treo vào một `themeDomainId` (+ `dataSectionId`).
- **`DmEntityDO`** — thực thể nghiệp vụ. `entityType` (1 đối tượng / 2 hoạt động), `objType` (1 thường / 2 phân cấp),
  `businessType` (1 sự kiện / 2 quy trình), `parentEntityId`, `relEntityId`, `beforeEntityId`.

### 2.2 Logical model & cột

- **`DmModelDO`** — *logical table*. `modelName` (= tên bảng logic, không tiền tố), `modelComment` (tên/ghi chú TV),
  `tableType` ∈ {`DIM`維度, `DWD` sự kiện, `DWS` tổng hợp}, `entityId` (thực thể gắn với bảng),
  `datasourceId`/`dbType`/`dbName`/`schemaName`, `dataTimeliness` (T+1/T+h/T+phút), `tableCase` (hoa/thường),
  **`tableNameNotation`** (tên bảng vật lý đã ghép theo quy tắc đặt tên + tiền tố lớp), `status` (0 chưa/1 đã phát hành),
  `documentId` (phiếu đăng ký chuẩn thông tin).
- **`DmModelColumnDO`** — cột của logical model. `engName`/`cnName`, `columnType`/`columnLength`/`columnScale`,
  `pkFlag`, `nullableFlag`, `defaultValue`, `sortOrder`; **`columnCat`** (DIM: 1 khóa chính, 2 thuộc tính; DWS: cột chỉ tiêu);
  **`entityId`** (chỉ DIM/DWD mới có — cột gắn thực thể), **`metricId`** (chỉ DWS — cột là một chỉ tiêu phái sinh);
  liên kết chuẩn dữ liệu: `dataElemId` (data element), `dataElemCodeId` (code map), `dataCategoryId`/`dataLevelId`
  (phân loại/phân cấp mật); `dimensionRelations` = danh sách `DmModelColumnLogicModelRelDO`.
- **`DmModelColumnLogicModelRelDO`** — *vai chiều*: nối một cột (của bảng DWD/DWS) tới một **DIM model** (`logicModelId`,
  `logicModelName` = tên vai chiều). Đây là cơ chế khai báo quan hệ fact→dimension (FK logic) ở mức metadata.
- **`DmModelCollectStatisticsRelDO`** — chỉ cho bảng DWS: **hạt thống kê** = danh sách `entityId` (grain) của bảng tổng hợp.

### 2.3 Khung chỉ tiêu

- **`DmMetricAtomicDO`** — *chỉ tiêu nguyên tử*. `modelId` (bảng logic nguồn, thường DWD/DIM), **`aggregateFun`**
  (dict `dm_metric_atomic_aggregate_fun`: `count()` / `count(distinct)` / `sum()` / `max()` / `min()` / `avg()`),
  `calculateColumnId`/`calculateColumn` (cột được tổng hợp), `exoression` (*sic*, "指标表达式" = biểu thức chỉ tiêu),
  `timeColumnId`/`timeColumn` (cột thời gian thống kê), `dataType`, `unit*`, **`caliber`** (口径 — định nghĩa/khẩu kính nghiệp vụ).
  → Về mặt ngữ nghĩa: *nguyên tử = `aggregateFun(calculateColumn)` trên một bảng logic*, cộng cột thời gian và khẩu kính.
- **`DmMetricDerivedDO`** — *chỉ tiêu phái sinh*. `atomicId` (trỏ chỉ tiêu nguyên tử), **`modelId`** (bảng **DWS**
  tổng hợp — qua `DmModelCollectStatisticsRel` của bảng này suy ra hạt thống kê = danh sách entity),
  **`statisticPeriod`** (chu kỳ thống kê: 1 tuần-đến-nay, 2 quý-đến-nay, 3 tháng-đến-nay, 4 năm-dương-đến-nay,
  5 lịch-sử-đến-nay, 6 7-ngày, 7 1-ngày, 8 30-ngày, 9 90-ngày), `dataTimeliness`, `unit*`, `caliber`.
  Hạn định nghiệp vụ gắn qua bảng quan hệ `DmMetricDerivedBizConditionRelDO` (nhiều-nhiều).
  → *phái sinh = nguyên tử + cửa sổ thời gian + N hạn định nghiệp vụ + hạt thống kê (entity ids)*.
- **`DmMetricBizConditionDO`** — *hạn định nghiệp vụ* (bộ lọc có tên, tái dùng). `modelId` (bảng logic nguồn),
  **`configurationType`** (1 cơ bản / 2 tổ hợp), **`computationalLogicWay`** (1 toàn thời gian thống nhất / 2 phân thời đoạn),
  **`computationalLogic`** (mảnh điều kiện SQL — chỉ hạn định *cơ bản* mới có trực tiếp ở đây), `dateColumnId`/`dateColumn`/`dateFormat`.
- **`DmMetricBizConditionSegmentLogicDO`** — một *thời đoạn*: `beginDate`/`endDate`, `computationalLogic` của riêng đoạn,
  `defaultFlag`. Dùng khi `computationalLogicWay=2` (điều kiện đổi theo giai đoạn).
- **`DmMetricBizConditionLogicTreeDO`** — *cây logic* cho hạn định tổ hợp: `parentId`, `type` (1 quy tắc / 2 quan hệ),
  **`relation`** (`AND` thỏa tất cả / `OR` thỏa bất kỳ / `EXPRESSION`), `operator` (`not` khi phủ định),
  `baseBizConditionId` (trỏ một hạn định *cơ bản* làm lá), `segmentLogicId` (null = thuộc hạn định cơ bản, non-null = tổ hợp theo đoạn).

---

## 3. Luồng/logic chính (từng bước, có tên class.method)

### 3.1 Tạo chỉ tiêu nguyên tử — `DmMetricAtomicServiceImpl.createDmMetricAtomic`

1. Chống trùng `engName`/`name` (query count).
2. `BeanUtils.toBean(reqVO → DmMetricAtomicDO)`, đặt `version=1`, `insert`.
3. `writeAtomic(saved, INITIAL, null)` → chép sang `DmMetricAtomicLogDO` (bản phiên bản đầu).
4. `activityRecorder.record(...)`.
`updateDmMetricAtomic`: khóa `FOR UPDATE`, kiểm `version` (OCC → "dữ liệu đã bị người khác sửa"); chỉ tăng
`version` + ghi log khi `convertToLogDO(before) != convertToLogDO(saved)` (so sánh nội dung, không so audit).
Không có bước sinh SQL — nguyên tử thuần metadata.

### 3.2 Hạn định nghiệp vụ — `DmMetricBizConditionServiceImpl`

- **Validate điều kiện:** `validateComputationalLogic(modelId, logic)` lấy tập `engName` của cột model, gọi
  `SqlConditionValidator.validate(logic, fields)` (§4). `validateSavedLogic` quyết validate cái gì theo cấu hình:
  - cơ bản + toàn thời gian → validate `computationalLogic`;
  - cơ bản + phân thời đoạn → validate `computationalLogic` của **từng** `segmentLogicList`;
  - tổ hợp (configurationType=2) → không có `computationalLogic` trực tiếp (ghép từ cây logic).
- **Lưu con:** `saveChildren(parent, req)` xóa-ghi lại `SegmentLogic` và `LogicTree`. Với cây logic tổ hợp:
  phát hiện **trùng id node**, **chu trình** (đi ngược `parentId` tới gốc, `visited` chặn vòng), cấm **tự tham chiếu**
  (`baseBizConditionId == id`), và *remap* id tạm của client sang id thật sau khi insert (hai lượt: insert rồi set `parentId`).
- **Bảo vệ phụ thuộc:** `validateDependencyUpdate` + `hasDownstreamReferences` — nếu hạn định đã được chỉ tiêu phái
  sinh hoặc cây logic khác tham chiếu (`selectReferencedBizConditionIds` / `selectDownstreamReferencedBizConditionIds`),
  thì **cấm đổi định nghĩa, cấm tắt, cấm xóa**; chỉ cho sửa metadata. So sánh ngữ nghĩa bằng
  `DmMetricBizConditionDO.changesDefinition(patch)` và `LogicTreeDO.hasSameDefinition(...)`.

### 3.3 Tạo chỉ tiêu phái sinh — `DmMetricDerivedServiceImpl.createDmMetricDerived`

1. `validateSaveRequest` (Bean Validation theo group) + chuẩn hóa tên + chống trùng `engName`.
2. **`validateDerivedRelations`** (lõi ràng buộc, đúng logic nhất):
   - Kiểm `dataSection`/`themeDomain` tồn tại & khớp nhau; set `themeDomainCode`.
   - Lấy `statisticsEntityIds` (hạt thống kê) → kiểm mọi entity hợp lệ, thuộc đúng themeDomain.
   - **Khớp đúng một bảng DWS:** `dmModelMapper.selectDwsByTimelinessAndGrains(dataTimeliness, grains, grains.size, null)`
     — bảng DWS phải khớp *chính xác* tập hạt + thời hiệu; >1 → lỗi "nhiều bảng trùng"; phải bằng `reqVO.modelId`.
   - **Phạm vi nguyên tử & hạn định hợp lệ:** `getOptionsByGrains(grains, timeliness)` dựng tập model phụ thuộc
     (bảng trực tiếp theo entity+timeliness + một lớp quan hệ qua `DmModelColumnLogicModelRel`); atomic & biz-condition
     phải nằm trong tập model đó. Khi *tạo mới*: biz-condition còn phải thuộc đúng bảng logic của atomic đã chọn.
3. `fillOwnerAndUnit` (hồi điền đơn vị đo từ danh mục).
4. `dmMetricDerivedLogService.createDerivedLog(derived, bizConditionIds)` — ghi 4 bảng (chính + log + quan hệ biz-condition).
5. **`ensureDerivedMetricColumn(derived)`** — *đây là bước "vật chất hóa metric":* bảo đảm bảng DWS (`modelId`) có
   **một cột** `columnCat="2"`, `metricId=derived.id`, `engName/cnName/columnType` lấy từ chỉ tiêu; nếu chưa có thì
   tạo cột mới (precision/scale suy từ `DmModelColumnSizeUtils`) và gọi `dmModelLogService.updateModelLog(model, columns, "2")`
   để sinh phiên bản model mới. → Chỉ tiêu phái sinh **chính là một cột của bảng tổng hợp DWS**.

Lưu ý: `updateDmMetricDerived` chặn sửa khi chỉ tiêu đang `validFlag=true` ("đã bật thì phải tắt trước"). Không nơi
nào trong module sinh câu SELECT/aggregate để *tính* giá trị chỉ tiêu — việc đổ số là của ETL phía dp.

### 3.4 Vật chất hóa logical model → bảng vật lý — `DmModelMaterializedServiceImpl.batchPublish`

1. Kiểm danh sách `modelId` (không null/không trùng), datasource đích & `releaseMode` hợp lệ.
2. Mỗi model phải `status=ENABLED`, có `tableNameNotation` + `modelName`.
3. (Hive) `applyKerberos` đăng ký UGI nếu datasource bật Kerberos.
4. `dataSourceFactory.createDbQuery(dbQueryProperty)` mở kết nối đích; `dbQuery.valid()`.
5. Mỗi model → **`anotherAsyncTaskSingle`**:
   - `checkAndGetModelColumns` (chặn tên cột trùng, bỏ phân biệt hoa/thường).
   - `setColumnsListFromDmModelColumns` map `DmModelColumnDO → DbColumn` (tên, kiểu, length/scale, pk, nullable, comment).
   - `dbQuery.generateCheckTableExistsSQL`:
     - đã tồn tại + `DELETE_REBUILD` → `dbQuery.deleteTable` rồi tạo lại;
     - đã tồn tại + `INCREMENT_RELEASE` → chỉ `generateUpdateTableSQL` (ALTER thêm cột) và execute từng câu;
     - chưa tồn tại → `generateCreateTableSQL` + `createCollectionWithSchema`.
   - `validateSchema` (`DbDialect.validateSpecification`) chỉ **cảnh báo** quy cách đặt tên, không chặn.
   - Lưu SQL đã sinh vào `DmModelMaterializedDO.sqlCommand`, trạng thái SUCCESS/FAIL.
6. Thành công → **`writeAssetOnSuccess`**: tạo "data asset" (`IDaAssetApiOutService.insertDmModelAsset`) với bảng + cột +
   lớp dữ liệu (match `DmDataLayer.engName == model.tableType`) + (DWS) hạt thống kê; hồi điền `assetId`.
   `activityRecorder.recordModelPublish`.

> **Chưa xác minh:** thân `DbQuery.generateCreateTableSQL/generateUpdateTableSQL` và dialect nằm ở `qdata-common/common.database`
> (`DialectFactory`, `DbDialect`), chưa đọc; nên cú pháp DDL chính xác theo từng phương ngữ chưa trích được.

### 3.5 Quan hệ model ↔ metric ↔ chuẩn dữ liệu (tóm tắt)

- **model → metric:** atomic.`modelId` trỏ bảng nguồn (DWD/DIM); derived.`modelId` trỏ bảng DWS tổng hợp; derived được
  **phản chiếu thành cột** của DWS (`DmModelColumn.metricId`). Biz-condition.`modelId` cũng trỏ bảng logic nguồn.
- **model → chuẩn dữ liệu:** `DmModelColumn.dataElemId` (data element / chuẩn), `dataElemCodeId` (code map),
  `dataCategoryId`/`dataLevelId` (phân loại/phân cấp mật). Cột DIM nối tới DIM model khác qua `DmModelColumnLogicModelRel`
  (vai chiều). (Phần quản trị data element do agent "governance" phụ trách — không đi sâu ở đây.)
- **dp (phụ):** `DpModel/DpModelColumn/DpModelMaterialized` là bề mặt mô hình hóa song song phía xử lý dữ liệu;
  `DpCodeMapDO` = bản đồ mã: (`dataElemId`, `originalValue`) → (`codeName`, `codeValue`), tức chuẩn hóa giá trị nguồn về mã chuẩn.

---

## 4. Trích nguyên văn — `SqlConditionValidator` (logic SQL thật duy nhất trong module)

Nơi duy nhất qData "hiểu" mảnh điều kiện của người dùng. Dùng **Druid** parse thành AST (phương ngữ MySQL) rồi
duyệt visitor, **không execute**. Dịch ý (mã gốc tiếng Trung ở thông báo lỗi, **nguyên bản tiếng Trung**):

```java
// SQLUtils.toSQLExpr(condition, DbType.mysql) → nếu lỗi: "计算逻辑 SQL 语法不正确"
requireBoolean(expression);                         // biểu thức ngoài cùng phải là boolean
// duyệt AST:
visit(SQLIdentifierExpr field):  field.name phải ∈ tập engName cột model, else "字段…不属于来源逻辑表"
visit(SQLPropertyExpr field):    THROW "请直接使用来源逻辑表字段名，不要添加表名或别名" (cấm a.b, tức tiền tố bảng/alias)
visit(SQLSelect select):         THROW "…不支持子查询"                 (cấm subquery)
visit(SQLVariantRefExpr expr):   THROW "…不支持参数占位符或变量"        (cấm ? / biến)
visit(SQLInListExpr expr):       target rỗng → "IN 条件至少需要一个值"
visit(SQLBinaryOpExpr expr):     nếu toán tử logical → requireBoolean(left) & requireBoolean(right)
// requireBoolean: AND/OR đệ quy 2 nhánh; NOT đệ quy nhánh con;
//   còn lại computeDataType() phải == "boolean", else "请填写完整筛选条件，例如：字段名 = 值"
```

Ý nghĩa thiết kế (đáng lấy): một ô nhập điều kiện của người dùng được *kiểm an toàn tĩnh* — chỉ cho phép biểu thức
lọc boolean trên đúng cột của bảng nguồn, không nhánh phụ, không tham số động. Đây là một "guard" nhẹ cho **đầu vào
do người viết**, bổ sung được cho `sql_guard` của ta (ta dùng sqlglot) ở các màn hình cho người gõ filter thủ công.

---

## 5. Ánh xạ sang Data-Agent

| qData | Data-Agent | Nhận xét |
| --- | --- | --- |
| `DmModel` (logical table, tableType DIM/DWD/DWS) | `dataset` + semantic model (`design/data.md`, `design/analytics.md`), entity/dimension/measure trong `ds-aw.yaml` | Ta không phân lớp cứng 5 tầng; thực thể/chiều/đo của ta phong phú và là *ảo* (compile runtime), không đông thành bảng. |
| `DmMetricAtomic` (`aggregateFun(col)` + timeColumn + caliber) | một **measure** trong semantic model (`semantic/compiler.py`), với additivity + `available_at` | Nguyên tử của họ ≈ measure cơ bản của ta, nhưng ta có additivity (`full/semi/none`) và point-in-time; họ chỉ có `aggregateFun` + `caliber` mô tả. |
| `DmMetricDerived` (atomic + statisticPeriod + biz conditions + grains) | **metric certified** + so-kỳ/cửa-sổ do compiler (`semantic/compare.py`, `analysis.py`) sinh lúc hỏi | Chu kỳ MTD/QTD/last-N của họ ≈ `compare_to`/`running_total` của ta nhưng **khai báo tĩnh**; ta tính động theo câu hỏi. |
| `DmMetricBizCondition` (+ segment + logic tree) | chưa có "named filter" first-class; gần nhất là tham số/`row_condition` của quality rule và bộ lọc trong câu hỏi | **Khoảng trống đáng cân nhắc:** khái niệm "bộ lọc nghiệp vụ có tên, có version, phân thời đoạn, tổ hợp AND/OR/NOT, có tham chiếu chéo & bảo vệ phụ thuộc" là thứ ta chưa mô hình hóa rõ. |
| `SqlConditionValidator` (Druid AST, cấm subquery/alias/biến) | `backend/libs/sql_guard` (sqlglot) + `query/scope.py` | Ta mạnh hơn (RLS, read-only, point-in-time). Lấy *ràng buộc field-thuộc-model* cho các ô filter do người nhập. |
| Vật chất hóa `DmModelMaterialized` (DDL + đăng ký asset) | `datasets:derive` / pipeline → dataset có phiên bản `__v<n>` + snapshot Parquet (`design/data.md` §4–5) | Ta có versioning + snapshot + lineage + quality gate; họ chỉ CREATE/ALTER một chiều rồi đăng ký asset. |
| `DmModelColumn.dataElemId/dataElemCodeId`, `DpCodeMap` | value index + synonyms + glossary (`worker_agent/agentic/glossary.py`); PII/phân loại ở `libs/pii` | Code map của họ thiên *chuẩn hóa ETL*; của ta thiên *hiểu ngôn ngữ tự nhiên*. Hai mục đích khác nhau. |
| OCC `version` + log-DO + `FOR UPDATE` | OCC/If-Match + `catalog.dataset_version` (`design/api.md` §5.4) | Cùng triết lý (bất biến 5). |

**Điều qData thiếu mà ta có (đối chứng, không lấy):** kiểm quyền trước sinh (bất biến 13), nhãn tin cậy (14),
receipt/nguồn từng số (bất biến tái lập), point-in-time `available_at`, cổng chất lượng + hợp đồng dữ liệu, eval/scorer.
Khung của họ là *governance metadata tĩnh*, không chạm các bất biến 13–17 — dùng làm mức sàn ta không được lùi về.

---

## 6. Rủi ro & giới hạn (ghi để không bắt chước nhầm)

- **Metric = cột vật lý DWS:** chỉ tiêu phái sinh bị "đông cứng" thành cột (`metricId`); đổi định nghĩa phải đổi DDL +
  phiên bản model. Mất tính linh hoạt so với measure ảo compile runtime của ta. Đừng đi theo hướng này.
- **Không có đường biên dịch metric → SQL trong module:** toàn bộ "ngữ nghĩa" (aggregateFun, statisticPeriod,
  biz-condition) chỉ là *metadata khai báo*; đổ số là ETL riêng (dp). Nên không thể dùng trực tiếp làm compiler.
- **Điều kiện là mảnh SQL thô (dù đã validate):** `computationalLogic` lưu text SQL phương ngữ MySQL; đa nền tảng phải
  tự lo tương thích. `SqlConditionValidator` parse bằng `DbType.mysql` *cứng* → điều kiện hợp lệ ở nền khác có thể lệch.
- **Khớp DWS "chính xác tập hạt + thời hiệu":** `selectDwsByTimelinessAndGrains` đòi khớp đúng; mô hình kho phải được
  dựng rất kỷ luật, nếu không chỉ tiêu phái sinh không tạo được. Cứng nhắc với dữ liệu thật/đa dạng.
- **DDL một chiều, không snapshot/lineage/quality:** `batchPublish` tạo/sửa bảng rồi đăng ký asset; không có phiên bản
  bảng, không snapshot tái lập, không cổng chất lượng — ngược hẳn `design/data.md` của ta.
- **Chưa xác minh:** sinh DDL theo phương ngữ (`common.database`), đường ETL đổ số (module dp/dpp), quản trị data element.

---

## Kết luận

`qdata-module-dm` là một **lớp metadata mô hình hóa kho công nghiệp**: khai báo phân lớp (ODS/DIM/DWD/DWS/ADS),
domain/theme, thực thể, logical model + cột, và một **khung chỉ tiêu 3 tầng** (nguyên tử → phái sinh → hạn định
nghiệp vụ), rồi **vật chất hóa** logical model ra bảng vật lý bằng DDL và đăng ký thành data asset. Điểm mạnh đáng
*tham chiếu*: (1) phân rã metric nguyên tử/phái sinh + khái niệm "khẩu kính (caliber)"; (2) **hạn định nghiệp vụ**
như bộ lọc first-class có tên/version/phân-thời-đoạn/tổ-hợp-AND-OR-NOT, có bảo vệ phụ thuộc; (3) `SqlConditionValidator`
— validate điều kiện tĩnh bằng AST, cấm subquery/alias/biến, field phải thuộc model. Điểm *không nên theo*: coi metric
là cột vật lý DWS (đông cứng), DDL một chiều không snapshot/lineage/quality, và thiếu toàn bộ quyền/tin-cậy/tái-lập
(bất biến 13–17) mà Data-Agent đã có. Không đưa mã/tên lớp/thương hiệu qData vào sản phẩm (giấy phép).

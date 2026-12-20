# qData — Data catalog + thu thập metadata (harvest có lịch, discovery, cây phân loại, thẻ)

**Nguồn:** qData (Jiangsu Qiantong Technology), bản sao cục bộ tại `~/Dev/Projects/qData`, đọc ngày 20/12/2026.
Backend Java 17 / Spring Boot / MyBatis-Plus, frontend Vue 3. Ba module đọc kỹ: `qdata-module-mc` (thu thập
metadata), `qdata-module-att` (catalog tài sản: cây phân loại + thẻ), `qdata-module-da` (chỉ phần discovery).

**Giấy phép:** Apache-2.0 *kèm điều khoản bổ sung của qData* (bắt buộc giữ logo, thông báo bản quyền và attribution).
Phần mã chức năng là Apache-2.0 nên trích dẫn trong ghi chú nghiên cứu nội bộ (nêu rõ nguồn) là hợp lệ — xem
[`../licences.md`](../licences.md). **Không** đưa mã, prompt nguyên văn hay thương hiệu qData vào sản phẩm; đây chỉ là
**tham chiếu ý tưởng + thiết kế**, và chỉ lấy khi đã hiểu đúng logic nó chạy.

**Phạm vi file đã đọc:** MC — `McTaskExecutorController`, `McTaskExecutorJob`, `McTaskServiceImpl` (2138 dòng, toàn
bộ luồng harvest), `McTaskSchedulerServiceImpl`, `McTaskDolphinSchedulerService`, các enum `CollectionScopeEnum` /
`CollectionModeEnum` / `SchedulerStatusEnum`, DO `McTaskDO`/`McTaskInstanceDO`/`McTaskScopeDO`/`McDbDO`/`McTableDO`/
`McColumnDO`/`McTableLogDO`/`McColumnLogDO`/`McDomainDO`. ATT — `AttAssetCatServiceImpl` (`createCode`),
`AttCatServiceImpl`, DO `AttAssetCatDO`/`AttTagDO`/`AttTagAssetRelDO`/`AttThemeDO`/`AttSourceSystemDO`. DA —
`DaDiscoveryTaskServiceImpl`, DO `DaDiscoveryTaskDO`/`DaDiscoveryTableDO`/`DaDiscoveryColumnDO`. Ánh xạ đối chiếu
`docs/design/data.md`, `docs/research/openmetadata.md`, `docs/research/openmetadata-ingestion.md` của ta.

---

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Harvest metadata = task có cấu hình** (nguồn + chế độ full/incremental + scope kho + blacklist) chạy theo lịch | **Tham chiếu** | Ta đã có `scan_run.created` + `scan_cron`/`profile_cron` ở nguồn (`data.md §2.3`), nhẹ hơn và không cần scheduler ngoài. Lấy *ý tưởng* tách bạch "task harvest + instance mỗi lần chạy + log từng dòng", không lấy mô hình task-per-datasource nặng của họ. |
| **`McTaskInstance` ghi mỗi lần chạy**: total/success/fail/add/del/update/duration + log append theo bước | **Lấy (ý tưởng)** | Ta có `scan_run`/`job_run` nhưng việc ghi **đếm add/update/del + nhật ký từng bước** để người xem lại một lần quét là UX tốt, đáng bổ sung cho màn hình quét nguồn. |
| **Phát hiện thay đổi cấu trúc bằng so sánh + ghi version log** (`McTableLog`/`McColumnLog`, `updateType`/`updateMsg`) | **Tham chiếu** | Giống `schema_changes.py` của ta (so `schema_hash`, `additive`/`breaking`). Họ chi tiết hơn ở mức *diễn giải thay đổi* (thêm/xoá/sửa cột, đổi comment, đổi index, đổi storage). Lấy ý "log thay đổi có câu chữ người đọc được". |
| **Discovery tách khỏi harvest**: chỉ *dò* bảng/cột mới rồi xếp hàng chờ người duyệt (`status` pending/submitted, `ignoreFlag`, `changeFlag`) | **Lấy (ý tưởng)** | Đúng bất biến 3 (máy đề xuất, người quyết). Ta chưa có "hàng chờ bảng mới phát hiện để steward duyệt trước khi đưa vào catalog" — mẫu này đáng lấy cho onboarding nguồn. |
| **Cây phân loại tài sản** (`AttAssetCat`: adjacency-list + mã phả hệ `code`) dùng chung cho nhiều loại asset | **Tham chiếu** | Ta chưa có cây phân loại thủ công cho dataset/asset. Nhưng ta nên dùng **tag + domain + business glossary** (giống OpenMetadata) hơn là cây cứng; lấy *ý tưởng mã phả hệ* nếu cần cây. |
| **Thẻ (tag) có alias + synonyms + nearSynonyms, nối asset qua bảng rel M–N** | **Lấy (ý tưởng)** | `alias`/`synonyms` của thẻ trùng ý "glossary synonyms" mà planner ta đọc (`worker_agent/agentic/glossary.py`). Lấy mẫu "thẻ mang đồng nghĩa để match câu hỏi", không lấy schema của họ. |
| **Đa phương ngữ đọc catalog** qua `common.database.DbQuery` (MySQL/Oracle/PG/Kingbase/Hive/Doris/DM8…) | **Tham chiếu** | Ta đã có `libs/source_drivers` + `source_meta.py` (4 engine, câu viết một lần, sqlglot render). Họ phủ nhiều engine hơn; chỉ đối chiếu danh sách engine, không lấy mã. |
| **Khoá chạy bằng Redis** (`mc:task:run:<id>`, TTL 12h) chống chạy chồng | **Tham chiếu** | Hợp lý nhưng ta đã có idempotency qua outbox + Temporal schedule; không cần khoá Redis thủ công. |
| **`detectTableSchemaUpdates` / `verifySql`-style**: dò thay đổi nhưng không có quyền/trust/point-in-time | **Bỏ (đối chứng ngược)** | qData harvest ghi thẳng vào catalog với `auditStatus` thủ công, không có nhãn tin cậy, không point-in-time, không RLS đọc. Ta hơn hẳn (`data.md §4.5`, §11). Giữ làm mốc "không được lùi về". |

---

## 1. Kiến trúc

Ba module Maven độc lập, mỗi module chia `-api` (DTO/interface/enum, dùng chéo) và `-biz` (controller → service →
mapper → DO).

- **`qdata-module-mc` (Metadata Collection)** — "kho metadata đã thu". Một **task** (`McTask`) khai báo *thu gì* (nguồn
  nào, full/incremental, scope kho, blacklist) và *theo lịch nào*. Mỗi lần chạy sinh một **instance** (`McTaskInstance`)
  với số liệu và log. Kết quả thu lưu vào ba bảng metadata **đã chuẩn hoá**: `McDb` (kho/schema) → `McTable` (bảng) →
  `McColumn` (cột). Mỗi thay đổi cấu trúc ghi thêm một bản version log (`McTableLog`, `McColumnLog`,
  `McTableColumnRelLog`). `McDomain` là cây chủ đề nghiệp vụ gắn cho metadata.
- **`qdata-module-att` (Asset/Attribute)** — tầng *tổ chức* tài sản: nhiều **cây phân loại** `*Cat`
  (`AttAssetCat`, `AttApiCat`, `AttCleanCat`, `AttModelCat`, `AttQualityCat`, `AttTaskCat`, `AttDocumentCat`,
  `AttDataElemCat`, `AttDataDevCat`, `AttTagCat`) chung một khuôn adjacency-list + mã phả hệ; **thẻ** (`AttTag`) nối
  asset qua `AttTagAssetRel`; `AttTheme` (chủ đề), `AttProject` (dự án/không gian), `AttSourceSystem` (hệ nguồn).
- **`qdata-module-da` (Data Asset)** — phần discovery: `DaDiscoveryTask` dò *thay đổi/bảng mới* ở nguồn và xếp vào
  `DaDiscoveryTable`/`DaDiscoveryColumn` để người duyệt. (Phần `DaAsset…` do agent khác lo, không viết sâu ở đây.)

Quan hệ quan trọng: **MC là "sự thật metadata đã chốt"**, **DA discovery là "hàng chờ phát hiện chưa chốt"**. Cả hai
đọc schema qua cùng thư viện chung `tech.qiantong.qdata.common.database` (`DataSourceFactory`, `DbQuery`,
`DbQueryProperty`, `DbTable`, `DbColumn`, `DbName`) — một lớp trừu tượng JDBC-metadata theo phương ngữ.

Lịch chạy không nằm trong module: MC uỷ cho **hai bộ lập lịch** — **Quartz** (nội bộ, `McTaskQuartzService`) hoặc
**DolphinScheduler** (phân tán, `McTaskDolphinSchedulerService`). Bộ lập lịch tới hạn sẽ *gọi ngược* vào
`McTaskExecutorController` (`PUT /mc/taskExecutor/runExecuteTask/{id}`) hoặc `McTaskExecutorJob.runExecuteTask`, và cả
hai chỉ gọi đúng một method: `IMcTaskService.runDaDiscoveryTask(id)`.

---

## 2. Mô hình dữ liệu (DO chính)

**Cấu hình & lần chạy (MC task):**

- `McTaskDO` (bảng `MC_TASK`): `sourceSystemId/Name`, `datasourceId`, `dbType`, `collectionMode` (0 full / 1
  incremental), `collectionScope` (1 custom / 2 all), `collectType` (1 collect / 2 DDL), `blacklist` (CSV tên
  kho/bảng), `cronExpression`, `schedulerStatus`, `status`, `leader`/`responsibleDept`.
- `McTaskScopeDO` (`MC_TASK_SCOPE`): phạm vi mức kho đã cấu hình — `taskId`, `dbName`, `schemaName`. Ở chế độ
  incremental, scope này là đầu vào trực tiếp; ở full, scope được *dò sống* từ nguồn.
- `McTaskInstanceDO` (`MC_TASK_INSTANCE`): một lần chạy — `totalCount`, `successCount`, `failCount`, `failCause`,
  `addCount`, `delCount`, `updateCount`, `startTime`/`endTime`/`duration`, `status` (1 chạy / 9 xong / 2 lỗi).
- `McTaskInstanceLogDO`: dòng nhật ký nối thêm theo bước (append qua `taskInstanceLogAppend`).

**Metadata đã thu (ba tầng):**

- `McDbDO` (`MC_DB`): một kho/schema — `datasourceId`, `dbType`, `ip`, `port`, `datasourceConfig` (json),
  `dbName`, `schemaName`, `belongingSystem`, tầng ODS/DWD/DWS/ADS, `storageSize`, `auditStatus` (1..5), `status`
  (0 chưa phát hành / 1 đã), `version`.
- `McTableDO` (`MC_TABLE`): một bảng — `dbId`, `datasourceId`, `tableName`, `tableComment`, `dbName`/`schemaName`,
  `storageType`/`storageSize`, `masterFlag`, `tempFlag`, `tbIndex` (index), `rowCount`, `partitionKey`, `version`,
  `auditStatus`, `status`.
- `McColumnDO` (`MC_COLUMN`): một cột — `tableId`, `dbId`, `columnName`, `columnComment`, `columnType`,
  `columnLength`/`columnPrecision`/`columnScale`, `defaultValue`, `pkFlag`, `fkFlag`, `nullableFlag`, `dataElemId`
  (gắn data element), cờ liên kết code-table/data-element, `version`, `auditStatus`, `status`.

**Lịch sử thay đổi (version log):** `McTableLogDO`, `McColumnLogDO`, `McTableColumnRelLogDO` — bản chụp đầy đủ của
table/column tại thời điểm thay đổi, mang `version`, `updateType` (mã loại thay đổi) và `updateMsg` (câu chữ), nối với
nhau qua `mcTableLogId`.

**Catalog tổ chức (ATT):**

- `AttAssetCatDO` và các `*CatDO` khác: cây adjacency-list — `id`, `name`, `parentId`, `sortOrder`, `description`,
  `code` (**mã phả hệ** sinh bởi `YouBianCodeUtil`, mã con nối tiếp mã cha nên `likeRight(parentCode)` lấy được cả
  nhánh con). `McDomainDO` cũng cùng khuôn (`parentId` + `code`).
- `AttTagDO` (`ATT_TAG`): `name`, `catCode`/`catName` (thuộc cây thẻ `AttTagCat`), `alias`, `synonyms`,
  `nearSynonyms`, `aeestCount` (số asset gắn — đếm sẵn), `status`.
- `AttTagAssetRelDO`: bảng nối M–N `tagId` ↔ `assetId`.
- `AttSourceSystemDO`, `AttThemeDO`, `AttProjectDO`: hệ nguồn, chủ đề, dự án — metadata tổ chức phẳng.

---

## 3. Luồng chính: harvest metadata chạy thế nào (MC)

Toàn bộ nằm trong `McTaskServiceImpl`. Điểm vào là `runDaDiscoveryTask(Long taskId)` (dòng 625) — tên "discovery" ở
đây dễ nhầm, nó là *harvest metadata*, không phải DA discovery.

1. **Khoá chạy** — `acquireRunLock` đặt key Redis `mc:task:run:<id>="1"` TTL 12h; đã có thì ném lỗi "đang chạy"
   (`runDaDiscoveryTask` → `acquireRunLock`, dòng 698). Chống chạy chồng.
2. **Tạo instance** — `createTaskInstance` ghi một `McTaskInstance` `status="1"`, mọi đếm = 0, `startTime=now`
   (dòng 707). Người kích hoạt (`creatorId`/`createBy`) được lấy từ key Redis phụ do `runJobOnce` đặt trước (dòng 603).
3. **Chạy an toàn** — `executeTaskSafely` (dòng 825) là thân chính, mọi bước đều `safeLog(...)` vào instance log:
   - `prepareDatasource` (dòng 773) gọi `daDatasourceApiService.getDatasourceById` lấy thông tin kết nối.
   - **Lấy scope mức kho**: nếu `collectionScope=="2"` (all) → `loadDatabaseScopesFromDatasource` (dòng 1664) **dò sống**
     từ nguồn: dựng `DbQueryProperty(type, ip, port, config)`, `dataSourceFactory.createDbQuery(...)`, kiểm `valid()`,
     `getDbNames(null)`. Cấu trúc một tầng (MySQL) map thẳng `dbName`; cấu trúc nhiều tầng (PostgreSQL/Kingbase) dò
     tiếp `getDbNames(db)` để ra cặp `dbName + schemaName`. Nếu incremental → `loadDatabaseScopesFromTask` (dòng 1747)
     dùng `McTaskScope` đã cấu hình.
   - `compareAndRecordDatabaseScope` (dòng 1754) dựng `McDbSaveReqVO` cho mỗi kho (gắn nguồn, trạng thái mặc định
     `status="0"` chưa phát hành, `auditStatus="2"`, `version=1`).
   - **Vòng theo từng kho** (dòng 885): bỏ kho trong `blacklist` (`isInBlacklist`, so khớp không phân biệt hoa thường);
     `findMatchedDb` — chưa có thì `mcDbTxService.createDbAndCommit`, có thì lấy id cũ; mở `DbQueryContext` theo kho và
     gọi `executeSingleDatabase`.
4. **Một kho** — `executeSingleDatabase` (dòng 1062):
   - `loadTablesByDatabase` → `dbQuery.getDbQuery().getTables(property)` đọc danh sách bảng (dòng 1636).
   - `compareAndRecordTables` dựng `McTableSaveReqVO` từ `DbTable` (tên, comment, db/schema; dòng 1799).
   - `loadColumnsByTable` → `getDbColumns(property)` đọc **tất cả cột của kho một lần**, rồi gom theo bảng
     (`groupingBy(DbColumn::getTableName)`, dòng 1104). Riêng Hive đọc cột từng bảng (`getTableColumns`, dòng 1131).
   - **Vòng theo từng bảng** (dòng 1110): bỏ bảng blacklist; mỗi bảng chạy trong giao dịch riêng
     `mcTableTxService.runInNewTx(() -> doProcessSingleTable(...))` (dòng 1143) — một bảng lỗi không làm hỏng cả lượt.
   - Sau vòng: cập nhật `storageSize`/`dataRowCount`/`columnCount` của kho; **ghi cột mới hàng loạt**
     `mcColumnService.createMcColumnList` rồi `mcColumnLogService.createMcColumnLog` (dòng 1167–1170); **xoá bảng chỉ
     còn ở catalog mà nguồn không còn** — `findTablesOnlyInResp` → `removeMcTable`, cộng `delCount` (dòng 1176–1205).
5. **Một bảng** — `doProcessSingleTable` (dòng 1212):
   - `compareAndRecordColumns` (dòng 1845) ánh xạ từng `DbColumn` → `McColumnSaveReqVO`: kiểu, độ dài/precision/scale,
     `pkFlag = colKey`, `nullableFlag = !nullable`, `fkFlag="0"`.
   - `findMatchedTable`: **đã có** → `isTableUpdated` + `isTableUpdated2` quyết định có thay đổi không; thay đổi thì
     `updateMcTable` + `removeMcColumn` (xoá cột cũ, ghi lại) và `updateCount++`; không đổi thì `successCount++` và
     dừng sớm (dòng 1233–1259). **Chưa có** → `createMcTable`, cột gán `version=1`, `addCount++` (dòng 1261–1273).
   - Luôn ghi một bản `McTableLog` (`createMcTableLog`, dòng 1276) và gắn `mcTableLogId` vào từng cột → lịch sử phiên
     bản của bảng + cột khớp nhau.
6. **Kết thúc** — `executeTaskSafely` trả `TableProcessResult` (add/del/update/total/success); `runDaDiscoveryTask`
   ghi các số này vào instance, `markSuccess`/`markFail`, `finalizeTask` đặt key Redis = "2" TTL 5 phút, và luôn log
   dòng tổng kết (dòng 662–672).

### Phát hiện thay đổi (đúng logic)

- `isTableUpdated` (dòng 1301): so **comment bảng**; so **số cột**; dựng map theo `columnName` rồi duyệt: cột mới
  (`respCol==null`) đánh `updateType="1"`, cột thuộc tính đổi (`isColumnUpdated`) gom `updateColumnNames`, cột bị xoá
  gom `deleteColumnNames`. Kết quả tích luỹ câu chữ vào `updateMsg` ("Added N columns: …") và tập mã vào `updateType`.
- `isTableUpdated2` (dòng 1406): dùng `DatabaseDialectFactory.getDialect(db)` lấy **index** và **storage size** của
  bảng, so với giá trị đã lưu; đổi index → `type="3"`, đổi size → `type="4"`.
- `isColumnUpdated` (dòng 1454): so comment/kiểu/độ dài/precision/scale/pk/nullable từng cột.

→ Đây là "schema diff + nhật ký thay đổi người đọc được", mạnh hơn phần diễn giải của ta ở chỗ *viết thành câu*.

### Lịch (có lịch & scope)

- `McTask` giữ `cronExpression` + `schedulerStatus`; `McTaskScheduler` (bảng riêng) giữ `scheduler` (QUARTZ hay
  DolphinScheduler), `taskCode`, `jobId`. `updateReleaseSchedule` (dòng 557) bật/tắt lịch: online/offline đúng bộ lập
  lịch theo `scheduler.getScheduler()`. `runJobOnce` (dòng 597) chạy ngay (Quartz `startTaskQuartz` hoặc Dolphin
  `startTask`).
- `McTaskDolphinSchedulerService.createTaskDefinition`/`createScheduler(taskCode, cron)` tạo một ProcessDefinition +
  lịch cron trên DolphinScheduler; node của process gọi ngược endpoint executor. Scope: `CollectionScopeEnum` (2 all /
  1 custom), `CollectionModeEnum` (0 full / 1 incremental), `SchedulerStatusEnum` (0 tắt / 1 bật).

---

## 4. Discovery khác gì MC (DA)

`DaDiscoveryTaskServiceImpl.runDaDiscoveryTask(taskId)` (dòng 229) **không** ghi vào catalog metadata; nó gọi
`iDaDatasourceService.detectTableSchemaUpdates(taskId)` (`DaDatasourceServiceImpl` dòng 854) — dò bảng/cột ở nguồn và
nạp vào `DaDiscoveryTable`/`DaDiscoveryColumn`. Khác biệt cốt lõi:

- **Mục đích**: MC = chốt metadata (có version log, audit). DA discovery = *hàng chờ phát hiện* để người xem rồi quyết.
- **DO**: `DaDiscoveryTableDO` có `changeFlag` (cấu trúc đổi?), `status` (1 chờ / 2 đã nộp), `ignoreFlag` (bỏ qua),
  `dataCount`/`fieldCount`. `getDaDiscoveryTaskById` (dòng 290) đếm sẵn `countPending`/`countSubmitted`/`countIgnoreFlag`
  để hiện lên màn hình duyệt.
- **Lịch**: discovery task đăng ký task + cron trên DolphinScheduler (`invokeTarget` trỏ
  `daDatasourceServiceImpl.detectTableSchemaUpdates(<id>L)`, dòng 187); node gọi lại chính service đó.

→ Hai pha rõ ràng: *dò → người duyệt → chốt vào catalog*. Ta nên lấy đúng pha "người duyệt" này (bất biến 3).

---

## 5. Catalog tài sản: cây phân loại + thẻ (ATT)

- **Cây phân loại** (`AttAssetCat` và mọi `*Cat`): adjacency-list `parentId` + **mã phả hệ** `code`.
  `AttAssetCatServiceImpl.createCode(parentId, parentCode)` (dòng 238) sinh mã bằng `YouBianCodeUtil`: không có dữ liệu
  → mã gốc; thêm con đầu → `getSubYouBianCode(parentCode, null)`; thêm con có anh em → `getNextYouBianCode(lastCode)`.
  Vì mã con **chứa** mã cha, truy vấn cả nhánh chỉ cần `likeRight(code, parentCode)` — không cần đệ quy. Mỗi loại tài
  sản (asset/api/clean/model/quality/task/document/dataElem/dataDev) có cây riêng cùng khuôn.
- **Thẻ** (`AttTag`): gắn asset qua `AttTagAssetRel` (M–N, `tagId`↔`assetId`), đếm sẵn `aeestCount`. Thẻ mang
  `alias` + `synonyms` + `nearSynonyms` — dùng cho tìm kiếm/khớp ngữ nghĩa. Thẻ thuộc về cây thẻ `AttTagCat` qua
  `catCode`.
- `AttTheme` (chủ đề, có icon + sort), `AttProject` (dự án), `AttSourceSystem` (hệ nguồn, người phụ trách) là metadata
  tổ chức phẳng để nhóm/điều hướng tài sản.

→ Ba trục tổ chức song song: **cây phân loại** (phân cấp cứng), **thẻ** (nhãn phẳng, nhiều–nhiều, có đồng nghĩa),
**chủ đề/hệ nguồn/dự án** (nhóm theo thuộc tính). Giống bộ classification + tag + domain của OpenMetadata, nhưng cây
phân loại của qData là *thủ công do người dựng*, không sinh tự động.

---

## 6. Ánh xạ sang Data-Agent

| qData | Data-Agent | Nhận xét |
| --- | --- | --- |
| `McTask` + scope + cron, hai bộ lập lịch ngoài | `scan_run.created` + `scan_cron`/`profile_cron` ở nguồn (`data.md §2.3`), lịch trong Temporal (`schedules/clock.py`) | Ta nhẹ hơn, không cần Quartz/DolphinScheduler. Lấy ý "task harvest tách khỏi bộ lập lịch". |
| `schema_scans.scan_schema` ⟵ `DbQuery.getTables/getDbColumns/getDbNames` | `schema_scans.scan_schema` + `source_meta.py` (pg_catalog / INFORMATION_SCHEMA / HTTP), `libs/source_drivers` 4 driver | Cùng nhiệm vụ: đọc bảng/cột/kiểu/PK/quyền SELECT. qData phủ nhiều engine hơn; ta render một câu bằng sqlglot. |
| `McDb → McTable → McColumn` + `auditStatus` thủ công | `catalog.dataset` / cột trong workspace schema + `catalog.dataset_version` | Ta là *dataset có phiên bản* (`data.md §4`), không phải catalog tĩnh. qData gắn kiểu chuẩn hoá yếu hơn (`WORKSPACE_TYPE`/`normalized_type` của ta). |
| `McTableLog`/`McColumnLog` (`updateType`/`updateMsg`) | `schema_changes.py` (`schema_hash`, `additive`/`breaking`, `removed_in_version`) | Cùng ý "so cấu trúc + ghi thay đổi". Lấy phần *diễn giải thành câu* của qData để làm giàu thông báo quét của ta. |
| `McTaskInstance` (add/del/update/duration + log bước) | `scan_run`/`job_run` | Lấy ý ghi **đếm thay đổi + nhật ký bước** cho màn hình quét. |
| DA discovery (dò → `status` chờ/nộp → người duyệt) | `context.relationship` ở `pending_review`; FK quét thành quan hệ chờ duyệt (`data.md §2.3`) | Ta mới duyệt *quan hệ*. Lấy ý mở rộng sang "bảng/cột mới phát hiện vào hàng chờ steward". |
| `AttAssetCat` cây mã phả hệ; `AttTag` alias/synonyms | business glossary + synonyms planner đọc (`agentic/glossary.py`); chưa có cây phân loại thủ công | Ta ưu tiên glossary/tag/domain kiểu OpenMetadata hơn cây cứng. Lấy ý "thẻ mang đồng nghĩa để khớp câu hỏi"; mã phả hệ chỉ dùng nếu thật sự cần cây. |

Điều qData **thiếu** mà ta có: nhãn tin cậy trên câu trả lời (bất biến 14), kiểm quyền trước sinh (13), đọc theo thời
điểm/`available_at` (bất biến điểm-thời-gian, `data.md §4.5`), policy áp lúc đọc (`data.md §5.2`), hợp đồng dữ liệu
(`data.md §8.3`). Harvest của qData ghi thẳng vào catalog với trạng thái audit thủ công — không có các lớp này.

---

## 7. Rủi ro & giới hạn (ghi để không lặp lại)

- **Catalog tĩnh, không phiên bản dữ liệu**: `McTable`/`McColumn` là ảnh chụp metadata mới nhất + log thay đổi; không
  có "đọc cấu trúc như lúc kỳ X" (ta có `__v<n>` + `_as_of`). Đừng lùi về mô hình một-bản-hiện-hành.
- **Audit thủ công, không quyền/trust**: `auditStatus` chỉ là cờ, không gắn với kiểm quyền hay nhãn tin cậy khi dùng
  metadata để trả lời. Không có RLS/point-in-time.
- **Phụ thuộc scheduler ngoài**: lịch sống nhờ Quartz/DolphinScheduler gọi ngược HTTP executor — thêm một hệ phải vận
  hành. Ta đã có Temporal, không nên thêm.
- **Khoá bằng Redis thủ công** (TTL 12h) dễ kẹt nếu tiến trình chết giữa chừng (phải chờ hết TTL hoặc xoá tay). Ghi
  chú `FIXME`/`TODO` còn trong mã (vd truyền creatorId qua Redis, dòng 602; "logic cần cải thiện" dòng 1758) → chỗ
  chưa chốt.
- **Đọc toàn bộ cột của kho một lần** (`getDbColumns`) rồi gom bộ nhớ: gọn cho kho nhỏ, nhưng kho rất lớn có thể nặng
  RAM; Hive đã phải đi đường riêng theo bảng.
- **Cây phân loại thủ công**: `AttAssetCat` do người dựng, không sinh tự động từ nguồn; dễ lệch thực tế nếu không ai
  bảo trì. Tag `aeestCount` đếm sẵn (denormalized) → phải cập nhật khi gắn/gỡ thẻ, rủi ro lệch.

**Chưa xác minh:** (1) nội dung chi tiết `detectTableSchemaUpdates` (dòng 854 `DaDatasourceServiceImpl`) — mới xác nhận
chữ ký + nó là đích của discovery, chưa đọc thân; (2) `McTableColumnRelLog` dùng cho quan hệ cột nào (mới thấy tên lớp
+ `createMcTableColumnRelLog` được gọi, chưa đọc thân); (3) cách `McColumn` gắn `dataElemId`/code-table (chuẩn hoá dữ
liệu) — nằm ngoài phạm vi ba module đọc; (4) `createMcTableLog` tăng `version` ra sao (suy từ `doProcessSingleTable`:
cột bảng mới đặt `version=1`, chưa đọc thân service log).

---

## Kết luận

Năng lực catalog + harvest của qData là một **đường ống thu metadata có lịch, thực dụng**: task khai báo nguồn/chế
độ/scope/blacklist → bộ lập lịch (Quartz hoặc DolphinScheduler) gọi ngược executor → `McTaskServiceImpl` kết nối nguồn
qua `DbQuery`, đọc bảng/cột/PK, **so với catalog hiện có để tính thêm/xoá/sửa**, ghi vào `McDb/McTable/McColumn` kèm
**version log có câu chữ**, và mỗi lần chạy để lại một instance với số liệu + nhật ký bước. Discovery (DA) là pha dò
riêng, xếp phát hiện vào hàng chờ cho người duyệt trước khi chốt. Tổ chức tài sản dựa trên **cây phân loại mã phả hệ**
+ **thẻ có đồng nghĩa** + chủ đề/hệ nguồn.

Ba thứ **nên lấy (ý tưởng)**: (1) instance-per-run với đếm add/del/update + nhật ký bước cho màn hình quét; (2) pha
discovery "dò → hàng chờ → người duyệt" cho onboarding nguồn (đúng bất biến 3); (3) thẻ mang alias/synonyms để khớp
câu hỏi (hợp với glossary planner ta đọc). Phần **đối chiếu**: schema-diff viết thành câu, danh sách phương ngữ đọc
catalog. Phần **bỏ**: catalog tĩnh không phiên bản, audit thủ công không quyền/trust/point-in-time — giữ làm mốc không
được lùi về. Không đưa mã/thương hiệu qData vào sản phẩm (giấy phép).

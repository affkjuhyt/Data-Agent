# qData — Tích hợp dữ liệu + Phát triển pipeline (ETL/đồng bộ)

**Nguồn:** qData (Jiangsu Qiantong Technology), bản sao cục bộ tại `~/Dev/Projects/qData`, đọc ngày 20/12/2026.
Backend Java 17 / Spring Boot / MyBatis-Plus, frontend Vue 3. Module đọc: `qdata-module-dpp` (lõi ETL/DAG +
bộ sinh cấu hình SeaTunnel), `qdata-api-seatunnel` (client REST tới engine SeaTunnel Zeta), `qdata-api-ds`
(client REST tới DolphinScheduler).

**Giấy phép:** Apache-2.0 *kèm điều khoản bổ sung của qData* (giữ logo, thông báo bản quyền/attribution; gỡ bỏ
phải mua giấy phép thương mại). Phần mã chức năng là Apache-2.0 nên trích dẫn trong ghi chú nghiên cứu nội bộ
(nêu rõ nguồn) là hợp lệ — xem [`../licences.md`](../licences.md). **Không** đưa mã, cấu hình nguyên văn hay
thương hiệu qData vào sản phẩm; đây chỉ là **tham chiếu ý tưởng + thiết kế** cho Data-Agent (Python/React).

**Phạm vi file đã đọc (lõi logic):**
`SeaTunnelConfGenerator`, `SeaTunnelDagCompiler`, `SeaTunnelFormAdapter`, `SeaTunnelConfigUtil`,
`ExecutionModeResolver`, enum `ConfFeature`/`SceneMode`/`BusinessMode`/`ExecutionMode`, `JdbcEndpointStrategy`,
`DppSeaTunnelConfServiceImpl`, `DppSeaTunnelDagConfServiceImpl`; `DppEtlTaskServiceImpl`, `TaskConverter`,
`ComponentFactory`/`ComponentRegistry`/`ComponentItem` + `OfflineDBSyncComponent`/`SQLComponent`/`ShellComponent`,
enum `TaskComponentTypeEnum`/`DppTaskTypeEnum`; DO `DppEtlTaskDO`/`DppEtlNodeDO`/`DppEtlTaskNodeRelDO`/`DppEtlSqlTempDO`;
`DsEtlTaskServiceImpl`/`DsEtlExecutorServiceImpl`/`DsEtlSchedulerServiceImpl`, `SeaTunnelApiType`,
`SeatunnelJobServiceImpl`. (`DppQuality*` để agent "quality" lo — không viết sâu ở đây.)

---

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng/thiết kế qData | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Một bộ sinh cấu hình thống nhất cho mọi kịch bản đồng bộ**: `(businessMode × executionMode × sceneMode)` → một generator duy nhất (`SeaTunnelConfGenerator.generateJobConfig`) ra cùng 4 khối env/source/transform/sink | **Lấy (ý tưởng)** | Mẫu "compiler tất định một đường" rất gọn: 6 kịch bản không rẽ thành 6 nhánh mã. Khớp tinh thần `worker_ingest` của ta (một `handle` cho full/incremental/cdc). Lấy cách *mô hình hoá bằng tổ hợp enum*, không lấy SeaTunnel. |
| **Tách model "đồ thị/biểu mẫu" khỏi "cấu hình engine"** và có bước **đọc lại kết quả render để kiểm tĩnh** (`validateRendered`: parse lại HOCON, so số instance, kiểm env/plugin/tham chiếu) | **Lấy (ý tưởng)** | "Sinh ra rồi tự đọc lại và chứng minh đúng" là mẫu tốt cho output contract (bất biến 16). Ta có thể áp cho config nạp/pipeline: validate lại plan sau khi dựng, trước khi chạy. |
| **DAG compiler báo lỗi định vị được** (`SeaTunnelDagCompiler` + `DagIssue{code,node,edges,severity}`, có ERROR vs WARNING, kiểm cardinality/đồng cấu RowType ở node merge) | **Lấy (ý tưởng)** | `worker_agent/pipelines.py` của ta hiện là chuỗi bước SQL tuyến tính; mẫu lỗi-theo-node/cạnh + cảnh báo "không xác minh được tĩnh" đáng lấy cho trình dựng pipeline dạng đồ thị. |
| **Khoá "dây nối" do hệ sinh, cấm người điền** (`plugin_input/plugin_output/source_table_name` sinh từ edge; có trong form thì báo lỗi — `rejectWiring`, `withReferences`) | **Lấy (ý tưởng)** | Bất biến "liên kết là nguồn sự thật duy nhất của tham chiếu" tránh người dùng tự ý ghi đè topo. |
| **Catalog năng lực connector** (`PluginCatalog`: mỗi plugin khai `modes`, `multiTableRead/Write`; `CapabilityChecker.checkSourceMode` cấm source vô hạn trong BATCH) | **Tham chiếu** | Đối chiếu với `libs/source_drivers/registry.py` (`Capabilities`: federated/ingest, stream, dialect…). Ý đáng lấy: khai **năng lực CDC/mode theo driver** và kiểm ngay lúc tạo job. |
| **Phân vai rõ: DolphinScheduler = lịch/điều phối DAG; SeaTunnel = thực thi truyền dữ liệu** | **Tham chiếu (đối chứng)** | Ta cũng tách: Temporal chỉ giữ lịch, `worker_ingest` thực thi ([data.md](../../design/data.md) §3.1). qData xác nhận cách tách này đúng, nhưng ta làm *in-house* thay vì phụ thuộc hai engine ngoài. |
| **Dựa SeaTunnel + DolphinScheduler làm engine** | **Bỏ** | Ta cố tình không dùng engine ngoài: `worker_ingest` tự đọc theo cursor/lô, Temporal chỉ giữ lịch. Kéo SeaTunnel/DS vào sẽ phá kiến trúc, mất phiên bản/snapshot/point-in-time/RLS. |
| **Thông tin kết nối đi vào cấu hình/`rawScript` của task** (mật khẩu nằm trong HOCON; log phải che bằng regex `WORKER_CREDENTIAL_LINE`) | **Bỏ** | Ta dùng OpenBao `secret_ref`, không bao giờ nội tuyến bí mật vào config ([data.md](../../design/data.md) §11). Đây là *điều không được lùi về*. |
| **Phiên bản dataset / snapshot / cổng chất lượng / lineage / point-in-time / policy-in-SQL** | **Thiếu ở qData** | qData chỉ truyền dữ liệu; không có `__v<n>`, snapshot Parquet, quality_gate, lineage cột. Ta hơn hẳn — dùng qData làm *đối chứng ngược*. |

---

## 1. Kiến trúc

Ba lớp, nối nhau bằng **mã tất định** (không LLM ở đâu trong luồng ETL):

```
Biểu mẫu/đồ thị người dùng (Vue)
      │
      ▼  (1) BIÊN DỊCH sang cấu hình engine
qdata-module-dpp  ── SeaTunnelConfGenerator / SeaTunnelDagCompiler ──► HOCON SeaTunnel (env/source/transform/sink)
      │            ── TaskConverter + ComponentFactory ──► "process definition" (taskDefinition + relation + locations)
      │
      ▼  (2) GỬI sang hệ điều phối / engine
qdata-api-ds        ── REST ──► DolphinScheduler (tạo process, release ONLINE/OFFLINE, start, tạo schedule cron)
qdata-api-seatunnel ── REST ──► SeaTunnel Zeta v2 (submit/stop job, overview/checkpoint/metric/log — chủ yếu để GIÁM SÁT)
```

- **`qdata-module-dpp`** chia bốn Maven module con: `-api` (enum/DTO), `-biz` (controller → serviceImpl → DO/mapper +
  `utils/ds/component` + `TaskConverter`), `-seatunnel` (bộ sinh cấu hình thuần, không chạm DB), `-integration` (test).
  Điểm then chốt: **module `-seatunnel` là một bộ biên dịch độc lập** — `SeaTunnelConfGenerator`/`SeaTunnelDagCompiler`
  *"chỉ dựa request, không truy vấn DB, không submit job"* (javadoc lớp). Lớp `-biz` chỉ bơm tham số kết nối từ
  datasource đã lưu vào (`DppSeaTunnelConfServiceImpl.resolveConnection`).
- **`qdata-api-ds`** và **`qdata-api-seatunnel`** là client REST mỏng: một enum endpoint (`QianTongDCApiType`,
  `SeaTunnelApiType`) + một tiện ích HTTP (`DsRequestUtils`, `SeaTunnelRequestUtils`), token cấu hình `${ds.token}`.

**Vai trò hai engine (xác minh trong code):**
- **DolphinScheduler** = *điều phối + lịch*. qData tạo một **ProcessDefinition** gồm các TaskDefinition (mỗi node ETL
  là một task DS) + quan hệ tiền/hậu (DAG), rồi release/start/đặt cron. Node đồng bộ được render thành task kiểu
  SeaTunnel (`rawScript` = HOCON, `startupScript="seatunnel.sh"`, `deployMode="cluster"` — xem §5).
- **SeaTunnel Zeta** = *thực thi truyền dữ liệu*. `qdata-api-seatunnel` có `submitJob/stopJob/pauseJob` (`SeatunnelJobServiceImpl`)
  nhưng phần lớn endpoint là **giám sát** (`/overview`, `/running-jobs`, `/finished-jobs`, checkpoint, metric, log) —
  dùng cho bảng theo dõi job realtime; đường chạy chuẩn vẫn qua DolphinScheduler gọi `seatunnel.sh`.

---

## 2. Mô hình dữ liệu (DO chính)

Một "ETL task" trong qData **là một đồ thị node được lưu tách bảng**, song song với bản sao ở DolphinScheduler.

### `DPP_ETL_TASK` (`DppEtlTaskDO`) — đầu đồ thị
| Cột | Ý nghĩa |
| --- | --- |
| `type` | Kịch bản: `1`=数据集成 (tích hợp offline), `2`=实时任务 (realtime), `3`=数据开发 (data development/workflow), `4`=作业任务 (job/workflow), `5`=整库同步 (db-wide sync). Xem `DppTaskTypeEnum`. |
| `code`, `version`, `dsId` | `code`/`version`: khoá nghiệp vụ của qData; `dsId`: id ở DolphinScheduler — **liên kết sang bản sao điều phối**. |
| `projectId`, `projectCode` | Dự án DS (mọi REST DS đều theo `projectCode`). |
| `executionType`, `runMode` | `runMode`: `1`=Cron biểu mẫu, `2`=thủ công. `executionType`: chiến lược thực thi. |
| `status` | `-1` nháp, `0` chưa lên, `1` đã lên (ánh xạ releaseState ONLINE/OFFLINE của DS). |
| `locations`, `draftJson` | `locations`: toạ độ node trên canvas; `draftJson`: cấu hình đồ thị bản nháp (chưa xuất bản). |
| `originDb`/`targetDb`/`originType`/`targetType` | (`@TableField(exist=false)`) tên/kiểu nguồn–đích của **整库同步**. |

### `DPP_ETL_NODE` (`DppEtlNodeDO`) — một node (reader/clean/dev/writer/sync)
`taskType` (giống type ở trên), `type`/`componentType` (loại node — ánh xạ `TaskComponentTypeEnum`), `name`/`code`/`version`,
`parameters` (JSON tham số node), `priority`/`failRetryTimes`/`failRetryInterval`/`timeout`/`delayTime`/`cpuQuota`/`memoryMax`
(đều là thuộc tính TaskDefinition của DolphinScheduler), `dsId`.

### `DPP_ETL_TASK_NODE_REL` (`DppEtlTaskNodeRelDO`) — một cạnh DAG
`taskId`/`taskCode`/`taskVersion` + cặp `preNode*` → `postNode*` (code+version). Chính là cạnh "tiền → hậu" mà
DolphinScheduler hiểu (`processTaskRelation`).

### `DPP_ETL_SQL_TEMP` (`DppEtlSqlTempDO`) — mẫu script tái dùng
`name`, `type` (loại script), `content`. Dùng cho node phát triển dữ liệu (§6).

> Ngoài ra còn các bảng `*_LOG` (bản lịch sử theo version) và `DPP_ETL_TASK_INSTANCE`/`DPP_ETL_NODE_INSTANCE`
> (lần chạy thực tế, đồng bộ từ ProcessInstance của DS). Không đi sâu.

---

## 3. Sáu kịch bản đồng bộ được mô hình hoá thế nào

Tất cả quy về **ba enum tổ hợp** (không có sáu nhánh mã riêng):

- `BusinessMode` = `DATA_INTEGRATION` (tích hợp một/vài bảng) **hay** `DATA_REPLICA` (整库同步).
- `ExecutionMode` = `BATCH` (offline) **hay** `STREAMING` (realtime) → ghi thẳng vào `env["job.mode"]`.
- `SceneMode` = `SINGLE_TABLE` / `MULTIPLE_TABLE` / `SPLIT_TABLE` (phân mảnh).

`ConfFeature` (enum) gắn mặc định cho ba biểu mẫu nghiệp vụ:

| Biểu mẫu | `ConfFeature` | businessMode | executionMode | sceneMode mặc định |
| --- | --- | --- | --- | --- |
| Tích hợp offline | `OFFLINE` | `DATA_INTEGRATION` | cố định `BATCH` (điền STREAMING → báo lỗi) | `SINGLE_TABLE` |
| Tích hợp realtime | `REALTIME` | `DATA_INTEGRATION` | cố định `STREAMING` | `SINGLE_TABLE` |
| 整库同步 (db-wide) | `DATABASE_SYNC` | `DATA_REPLICA` | **phải điền** `BATCH` hoặc `STREAMING` | `MULTIPLE_TABLE` |

Sáu kịch bản của đề bài khớp như sau (neo vào `ConfFeature`, `ExecutionModeResolver.resolve`, và `SceneMode`):

1. **Single-table offline** = `OFFLINE` + `SINGLE_TABLE` (BATCH).
2. **Single-table realtime** = `REALTIME` + `SINGLE_TABLE` (STREAMING).
3. **DB-wide offline** = `DATABASE_SYNC` + `BATCH` + `MULTIPLE_TABLE` (`CapabilityChecker.checkMultiTableSource` bắt buộc source đọc được nhiều bảng).
4. **DB-wide realtime CDC** = `DATABASE_SYNC` + `STREAMING` + `MULTIPLE_TABLE`, source là plugin `*-CDC` (nhánh giữ `url/username/password` riêng ở `resolveConnection`).
5. **Workflow offline** = `DppEtlTask.type=3/4` (data development/job): một **đồ thị nhiều node** (sync + SQL + shell) do DolphinScheduler điều phối theo thứ tự, mỗi node sync vẫn sinh HOCON BATCH.
6. **Workflow realtime** = như (5) nhưng node sync ở STREAMING/CDC.

`ExecutionModeResolver.resolve` là chốt chặn: `env` **cấm** chứa `job.mode` (mode chỉ có một nguồn là `executionMode`);
offline mà điền STREAMING hoặc realtime mà điền BATCH → ném lỗi; 整库同步 mà bỏ trống → ném lỗi (không mặc định).

---

## 4. Một ETL task được BIÊN DỊCH ra cấu hình SeaTunnel thế nào

Đường biên dịch cho tích hợp một/vài bảng và 整库同步 (`DppSeaTunnelConfServiceImpl.generate` →
`SeaTunnelFormAdapter.adapt` → `SeaTunnelConfGenerator.generateJobConfig`):

1. **Chuẩn hoá mode** (`ExecutionModeResolver.resolve`) → một `ExecutionMode` duy nhất; chọn `SceneMode`
   (mặc định theo `ConfFeature`); `BusinessMode` theo feature. (`SeaTunnelFormAdapter.adapt`)
2. **Dựng danh sách task + đường nối tự động**: `source` → từng `transform` theo thứ tự list → `sink`; id nội bộ
   cố định `source`/`transform0…`/`sink`; mỗi cặp liên tiếp thành một `JobLine` (`adapt`, vòng tạo `lines`).
3. **Giải tham số kết nối** (lớp `-biz`, không phải bộ sinh): `DppSeaTunnelConfServiceImpl.resolveConnection`
   lấy `DaDatasource` theo `datasourceId`, giải mật khẩu, ánh xạ sang tham số *chính danh* của plugin
   (`SeaTunnelDatasourceConfigUtils.resolveDatasourceConfig`); plugin `*-CDC` giữ `url/username/password` thô.
4. **Sinh thân mỗi plugin** (`SeaTunnelConfGenerator.generateJobConfig`):
   - Phân loại SOURCE/TRANSFORM/SINK (`PluginType.valueOf`); tra `PluginCatalog.require` để biết tham số hợp lệ.
   - SOURCE/SINK qua **chiến lược endpoint** (`EndpointStrategies.of(plugin,type).build` — vd `JdbcEndpointStrategy`
     sinh `url/driver/user/password` và `query` hoặc `table_path`/`table_list`, sink thêm `generate_sink_sql`/`schema_save_mode`).
   - `SPLIT_TABLE` → thêm `dag-parsing.mode="SHARDING"`; BATCH cấm source vô hạn (`CapabilityChecker.checkSourceMode`);
     `DATA_REPLICA` bắt source đa bảng (`checkMultiTableSource`).
   - **Tự sinh dây nối** (`withReferences`): TRANSFORM/SINK phải có *đúng một* thượng nguồn → `plugin_input="Table"+idThượngNguồn`;
     SOURCE/TRANSFORM có hạ nguồn → `plugin_output="Table"+id`. Cấm người điền các khoá này.
   - Thay placeholder nền tảng (`JobConfigPlaceholderUtils.replace`).
5. **Render HOCON** bằng renderer chính thức của SeaTunnel (`ConfigRenderOptions...setJson(false)`), ghép 4 khối theo
   `SeaTunnelConfigUtil.CONFIG_TEMPLATE` = `env { } source { } transform { } sink { }`.
6. **Đọc lại để kiểm tĩnh** (`validateRendered`): parse lại text bằng parser chính thức; kiểm `env` + `job.mode` khớp;
   dựng lại đồ thị từ `plugin_input/plugin_output` và chạy `JobGraphChecker.check` (kiểm nguồn/đích/liên thông).

Đường **đồ thị nhiều node** (`SeaTunnelDagCompiler.compile`) làm thêm, theo thứ tự tô-pô (`DagGraph.inspect`):
kiểm số thượng nguồn so với `DagCapabilities.maxInputs`; suy `SeaTunnelRowType` từ `schema.columns`/`tables_configs`
và **bắt buộc các thượng nguồn của một node merge phải cùng RowType** (field/thứ tự/kiểu), thiếu thông tin thì phát
**WARNING** `DAG_INPUT_STRUCTURE_UNVERIFIED` chứ không chặn; kiểm SQL transform (`DagSqlValidator`); mọi lỗi gom vào
`DagIssue{code,node,edges,severity}` để UI tô đúng node/cạnh. `validate()` = `compile()` rồi **xoá `conf`** (vì conf
chứa credential) — chỉ trả danh sách issue.

---

## 5. Node đồng bộ/SQL/shell thành task DolphinScheduler thế nào

Khi **xuất bản** task (`DppEtlTaskServiceImpl.createProcessDefinition`, dòng ~804):

1. `TaskConverter.buildDsTaskSaveReq` dựng request ProcessDefinition cho DS:
   - `buildTaskDefinition`: với **mỗi node**, lấy `componentType` → `ComponentFactory.getComponentItem(componentType).parse(params)`
     sinh `taskParams` của DolphinScheduler (dòng ~217–221).
   - `buildTaskRelationJson`: cạnh tiền/hậu → `processTaskRelation`. `buildTaskNodeLocations`: toạ độ canvas.
2. `dsEtlTaskService.createTask(req, projectCode)` → `DsRequestUtils.requestForm(CREATE_PROCESS_DEFINITION…)` =
   **POST REST tới DolphinScheduler** (`DsEtlTaskServiceImpl.createTask`). DS trả `ProcessDefinition{code,version}`.
3. Lưu bản sao qData: `DppEtlTaskDO` (mang `dsId`/`code`), rồi batch `DppEtlNodeDO`/`*LogDO` và
   `DppEtlTaskNodeRelDO`/`*LogDO` (dòng ~846–856). Nếu `runMode=Cron` thì tạo schedule.
4. Lên/xuống & chạy: `updateReleaseJobTask` → `dsEtlTaskService.releaseTask("ONLINE"/"OFFLINE", projectCode, code)`;
   chạy ngay qua `startTask`/executor `DsEtlExecutorServiceImpl.execute` (POST `executors/execute`); cron qua
   `DsEtlSchedulerServiceImpl.saveScheduler` + `onlineScheduler` (`createSchedule` + `schedule/online`).

**Ba loại node-script** (qua `ComponentRegistry` → `ComponentItem.parse`, bắc cầu 6 kịch bản đồng bộ vào task DS):
- **Đồng bộ (sync)**: `OfflineDBSyncComponent` / `RealTimeDBSyncComponent` / `AllDBSyncComponent`.
  `parse()` gọi `IDppSeaTunnelConfService.generate(ConfFeature.*, form)` → nhét HOCON vào `rawScript`, đặt
  `startupScript="seatunnel.sh"`, `deployMode="cluster"`. **Đây là chỗ SeaTunnel HOCON trở thành một task SeaTunnel của DolphinScheduler.**
- **SQL** (`SQLComponent`, `TaskComponentTypeEnum.SQL_DEV`): dựng task SQL của DS — chuẩn hoá `type` (MySQL/Oracle/DM8/Kingbase…),
  `sql`, `preStatements`/`postStatements`, và khối `datasources` (host/port/user/password/database) từ `DbQueryProperty`.
- **Shell** (`ShellComponent`, `SHELL_DEV`): task SHELL — chỉ `localParams`/`resourceList`/`rawScript`.

> *3 loại script của đề bài* (RDS SQL / Doris SQL / shell) là ba mục của từ điển `dpp_script_type` dùng ở trình soạn
> **phát triển dữ liệu** (frontend `QtSqlEditor/configView/index.vue`): `1=rds` (DB quan hệ: MySql/Oracle/PostgreSQL/
> SQL_Server/DB2/DM8/Kingbase8/OceanBase), `2=doris`, `6=shell` (từ điển còn `3=hive`,`4=spark`,`5=flink`,`7=python`).
> Node RDS/Doris SQL chạy bằng `SQLComponent`, shell bằng `ShellComponent`. ***Chưa xác minh*** việc Doris đi qua
> nhánh `SQLComponent` nào trong DS (chỉ thấy phân loại ở frontend); RDS và shell thì xác minh được qua component.

---

## Mẫu cấu hình SeaTunnel sinh ra (tái dựng)

**Lưu ý trung thực:** không tìm thấy *file HOCON literal đã bắt được* trong repo (không có fixture `.conf` nào;
`validateRendered` tạo text rồi kiểm trong bộ nhớ). Mẫu dưới đây **tái dựng từ `SeaTunnelConfigUtil.CONFIG_TEMPLATE`
+ logic `generateJobConfig`/`withReferences`/`JdbcEndpointStrategy`** cho kịch bản *single-table offline, MySQL→Doris*,
để minh hoạ *hình dạng*, không phải trích nguyên văn:

```hocon
env {
    "job.mode" = "BATCH"
}
source {
    Jdbc {
        plugin_output = "Tablesource"
        url = "jdbc:mysql://10.0.0.1:3306/sales"
        driver = "com.mysql.cj.jdbc.Driver"
        user = "etl_ro"
        password = "***"
        query = "SELECT id, amount, created_at FROM orders"
    }
}
transform {
}
sink {
    Jdbc {
        plugin_input = "Tablesource"
        url = "jdbc:mysql://10.0.0.2:9030/dw"
        driver = "com.mysql.cj.jdbc.Driver"
        user = "etl_rw"
        password = "***"
        database = "dw"
        table = "ods_orders"
        generate_sink_sql = "true"
    }
}
```

Điểm xác minh được từ code (không phải suy đoán): khung bốn khối `env/source/transform/sink` là
`CONFIG_TEMPLATE`; `"job.mode"` là `executionMode` (`renderEnv`); `plugin_output="Table"+id` và
`plugin_input="Table"+idThượngNguồn` do `withReferences` sinh; cặp `generate_sink_sql`/`query` là mặc định của
`JdbcEndpointStrategy`. Tên khoá kết nối cụ thể (vd có `database` ở sink hay không) phụ thuộc dialect — *chưa
xác minh từng dialect một*.

---

## Ánh xạ sang Data-Agent

Đối chiếu với nền dữ liệu của ta ([`design/data.md`](../../design/data.md), [`research/airbyte.md`](../airbyte.md)):

| Khía cạnh | qData | Data-Agent | Nhận định |
| --- | --- | --- | --- |
| **Engine thực thi** | SeaTunnel Zeta (ngoài), gọi qua `seatunnel.sh` | `worker_ingest/worker.py` (in-house), đọc cursor/lô, `source_drivers.stream` | Ta không phụ thuộc engine ngoài; qData là đối chứng cho ưu/nhược. |
| **Điều phối/lịch** | DolphinScheduler (process + schedule cron, ngoài) | Temporal **chỉ giữ lịch**; thực thi qua sự kiện `ingest.outbox` ([data.md](../../design/data.md) §3.1) | Cùng triết lý tách lịch khỏi thực thi; ta nhẹ hơn, không có "process definition" nặng. |
| **Mô hình job** | Đồ thị node (source/transform/sink) biên dịch ra config | `ingestion_job` + chế độ `full`/`incremental`/`cdc` + `on_schema_change`; pipeline SQL là chuỗi bước ([data.md](../../design/data.md) §3,§10) | Ý "một compiler cho mọi mode" (§3 qData) đáng lấy để *mô hình hoá bằng tổ hợp enum* thay vì rẽ nhánh. |
| **Khai năng lực connector** | `PluginCatalog` (modes, multiTableRead/Write); `CapabilityChecker` chặn sớm | `libs/source_drivers/registry.py` `Capabilities` (federated/ingest, dialect, scan/profile/cursor, stream) ([data.md](../../design/data.md) §2.1) | Ý đáng lấy: bổ sung *mode BATCH/STREAMING & khả năng CDC/đa bảng theo driver* và kiểm lúc tạo job. |
| **Validate output trước chạy** | `validateRendered` đọc lại HOCON, kiểm env/plugin/đồ thị | Pipeline qua `check_steps` + `LIMIT 0`; compiler kiểm hợp đồng ([data.md](../../design/data.md) §10) | Mẫu "render xong tự đọc lại & chứng minh" củng cố bất biến 16; có thể áp cho config nạp. |
| **Bí mật** | Nội tuyến vào `rawScript`/config (phải che log) | OpenBao `secret_ref`, không bao giờ nội tuyến ([data.md](../../design/data.md) §11) | Ta đúng; **không lấy** cách của qData. |
| **Phiên bản/snapshot/chất lượng/lineage/point-in-time/RLS** | Không có | Có đủ ([data.md](../../design/data.md) §4–§9,§11) | qData chỉ truyền dữ liệu; dùng làm đối chứng ngược. |

**Ba ý "nên lấy" (chỉ ý tưởng/thiết kế):**
1. **Một compiler tất định cho mọi kịch bản đồng bộ** bằng tổ hợp `(business × execution × scene)` enum, kèm chốt
   chặn mode một-nguồn (`ExecutionModeResolver`), thay vì nhiều nhánh mã.
2. **Validate-bằng-cách-đọc-lại**: sau khi dựng config/plan nạp, parse lại và chứng minh tĩnh (env, tham chiếu,
   liên thông đồ thị) trước khi chạy — và *bỏ credential khỏi kết quả validate* như `SeaTunnelDagCompiler.validate`.
3. **Chẩn đoán theo node/cạnh với ERROR vs WARNING** cho trình dựng pipeline đồ thị (hiện `pipelines.py` tuyến tính):
   lỗi định vị được + cảnh báo "không xác minh được tĩnh" (vd đồng cấu schema ở node merge).

**Chỗ "chưa xác minh":**
- Không có mẫu HOCON literal trong repo (mẫu ở trên là tái dựng).
- Doris SQL đi qua đúng nhánh nào của `SQLComponent`/DS (chỉ thấy phân loại ở frontend `dpp_script_type`).
- Tên khoá kết nối SeaTunnel theo từng dialect (DM8/Kingbase/ODPS…) chưa dò hết `JdbcEndpointStrategy`/`*Extensions`.
- Luồng chạy realtime trực tiếp qua `qdata-api-seatunnel.submitJob` (ngoài DolphinScheduler) — thấy có API nhưng
  *chưa xác minh* có đường nghiệp vụ nào gọi `submitJob` thay cho DS, hay chỉ dùng để giám sát.

---

## Rủi ro & giới hạn (ghi để không lặp lại)

- **Bí mật trong config**: mật khẩu/token nằm trong HOCON `rawScript` và `taskParams.datasources`; qData phải che log
  bằng regex `WORKER_CREDENTIAL_LINE` ở `DsEtlTaskServiceImpl` — dấu hiệu bí mật chảy qua nhiều lớp. Ta tránh hẳn bằng OpenBao.
- **Phụ thuộc hai engine ngoài + phiên bản cứng**: `PluginCatalog` gắn với một bản SeaTunnel (`SEATUNNEL_VERSION`),
  token DS cấu hình tĩnh `${ds.token}`; nâng cấp engine là rủi ro vận hành.
- **Bản sao hai nơi dễ lệch**: đồ thị lưu cả ở qData (`DPP_ETL_*`) và DolphinScheduler; có hẳn `getDatabaseSyncVersion`
  để *đối chiếu version hai bên* và ném lỗi nếu lệch — cho thấy đồng bộ hai bản là điểm mong manh.
- **Không phiên bản/không snapshot/không point-in-time/không RLS/không cổng chất lượng/không lineage**: qData chỉ lo
  "chuyển dữ liệu từ A sang B". Mọi bảo đảm dữ liệu (bất biến 13–17 của ta) không có ở đây.
- **`TODO` còn sót** trong `resolveConnection` ("后面还需要再进行完善") — đường giải kết nối chưa chốt.

---

## Kết luận

Năng lực tích hợp/ETL của qData là một **lớp điều phối mỏng** biến đồ thị người dùng thành (a) cấu hình HOCON cho
**SeaTunnel** (engine truyền dữ liệu) và (b) **ProcessDefinition** cho **DolphinScheduler** (lịch/điều phối), qua một
**bộ biên dịch tất định, độc lập DB, có bước đọc-lại-để-kiểm-tĩnh**. Sáu kịch bản đồng bộ không rẽ thành sáu nhánh mã
mà quy về tổ hợp ba enum `business × execution × scene`. Ba điểm đáng *lấy ý tưởng*: compiler-tổ-hợp-enum,
validate-bằng-đọc-lại (bỏ credential khỏi kết quả), và chẩn đoán lỗi theo node/cạnh. Phần engine (SeaTunnel/DS),
bí mật nội tuyến, và việc thiếu phiên bản/snapshot/chất lượng/point-in-time thì **không lấy** — Data-Agent đã làm
in-house và vượt xa; giữ qData làm đối chứng về mức tối thiểu không được lùi. Không đưa mã/cấu hình/thương hiệu
qData vào sản phẩm (giấy phép).

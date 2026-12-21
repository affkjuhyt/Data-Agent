# qModel — Tac vu tinh toan, hang doi, giam sat tai nguyen & truc quan ket qua (Compute Tasks)

**Nguon:** qModel v1.4.4 (Jiangsu Qiantong Technology), ban sao cuc bo tai `~/Dev/Projects/qModel`, doc ngay 21/12/2026.
Mo-dun: `qmodel-module-model`. File doc: DO `ModelCalcDO`, `ModelCalcExecutionDO`, `ModelCalcWidgetDO`, `ModelBuildLogDO`,
`ModelDataApiDO`; service `ModelCalcServiceImpl` (439 dong), `CalcQueueServiceImpl` (205), `ModelCalcWidgetServiceImpl`,
`ModelFileResourceServiceImpl.runModelScript/checkZipFile`; engine `PythonExecutionEngine`, `ApiExecutionEngine`,
`DataApiParameterResolver`; `ProcessResourceMonitor` (398); enum `PipMirrorEnum`, `ImageBuildStatusEnum`.
`ModelComputeServiceImpl` la vi du nghiep vu thuy van (mua→dong chay), khong tong quat.

**Giay phep:** Apache-2.0 + dieu khoan bo sung qModel; `CalcQueueServiceImpl` mang header tom tat Apache, mot so file khac
commercial-non-public. Chi trich y tuong + ten class; khong copy ma.

---

## 0. Danh gia nhanh (lay / tham chieu / bo)

| Y tuong | Phan xet cho Data-Agent | Ly do |
| --- | --- | --- |
| **Tac vu tinh toan = cau hinh (`ModelCalcDO`) + nhieu lan chay (`ModelCalcExecutionDO`)** moi lan co `executionNo`/log/ket qua rieng | **Tham chieu** | Tach "dinh nghia tac vu" khoi "mot lan chay" trung mau job vs run cua forecast (§10.2) va monitor_runs cua ta. qModel lam gon; doi chieu de thong nhat. |
| **Hang doi uu tien bang Redis ZSet + dead-letter** (`CalcQueueServiceImpl`: score = `ts*10 + (4-priority)`, `DEAD_QUEUE_KEY`) | **Bo / Tham chieu** | Ta dung Kafka + outbox (ADR-06) — manh hon (ben vung, relay, khong mat su kien). Mau "score = thoi gian + uu tien" va dead-letter la doi chung sach, nhung khong lay vao ha tang. |
| **Giam sat tai nguyen tung lan chay** (`ProcessResourceMonitor`: PID, CPU%, mem KB, sampleCount, durationMs; `ProcessResourceStatsContext` ThreadLocal → `ExecutionResult.resourceStatsJson`) | **Lay (y tuong)** | Ghi cpu/mem/thoi gian tung lan chay vao bien nhan (`qa.compute_run`) de quan sat chi phi tinh — phu hop "quality over latency" nhung van muon do. Nho, ta co the lay tu cgroup/pod thay vi sample PID. |
| **Kiem dinh goi tin Python truoc khi nhan** (`checkZipFile`: bat buoc `main.py` + `requirements.txt` + ham `predict(`) | **Tham chieu** | Mau "hop dong goi tin" cho skill/sandbox: tu choi som neu thieu entrypoint/deps. Ta da co hop dong skill; doi chieu de bo sung check som. |
| **Truc quan ket qua = widget gan vao run** (`ModelCalcWidgetDO`: `type` line/bar/pie/base64 + `config` JSON) | **Tham chieu (ta da di xa hon)** | Ta co bo kiem bieu do (§5.2) + de xuat sua khai bao (§5.3) + khoi phat bieu (§6) — manh hon. qModel chi luu config phang; giu lam doi chung. |
| **Tac vu co the "nap tham so tu mot data API" truoc khi chay** (`DataApiParameterResolver` + `ModelDataApiDO`) | **Tham chieu** | Mau "goi API lay du lieu dau vao → ghi de tham so cung ten → roi moi chay model". Gan voi tool-chaining cua agent; ta lam qua plan DAG. |
| **Chay Python cuc bo bang `ProcessBuilder` stdin/stdout JSON tren host** (`runModelScript`) | **Bo** | Khong sandbox (khong NetworkPolicy/fs/user). Sandbox cua ta (§8) vuot xa. Khong lui ve. |
| **Build moi truong Python (pip mirror, build log)** (`PipMirrorEnum`, `ModelBuildLogDO`, `ImageBuildStatusEnum`) | **Bo / Ngoai pham vi** | Ta khong build moi truong tuy y cho asset ngoai; sandbox dung anh co san. `PipMirrorEnum` (Tsinghua/Aliyun/...) la mirror Trung Quoc, khong lien quan. |

---

## 1. Kien truc mo-dun

Luong tac vu tinh toan:

1. **`ModelCalcDO`** — mot tac vu (chon model + phien ban + tham so + uu tien + so lan thu lai).
2. `ModelCalcServiceImpl.executeCalc` tao **`ModelCalcExecutionDO`** (trang thai "cho", `executionNo`) roi **enqueue** vao
   `CalcQueueServiceImpl` (Redis ZSet) theo `priority`.
3. Mot worker/scheduler lay tac vu (`dequeue`), chon `IExecutionEngine` theo `calcType`, chay (`ApiExecutionEngine` /
   `PythonExecutionEngine`), cap nhat execution (log, ket qua, trang thai, thoi gian, tai nguyen).
4. **`ModelCalcWidgetDO`** gan vao `calcId` de truc quan ket qua; `ModelDataApiDO` + `DataApiParameterResolver` co the nap
   tham so dau vao tu mot API khac truoc khi chay.

## 2. Mo hinh du lieu (DO chinh)

**`ModelCalcDO`** (tac vu): `code`, `name`, `classifyId`, `modelId`, `modelVersion`/`modelVersionId`, `inputParams`,
`outputResult`, `startTime/endTime/duration`, `status`, `timeoutSeconds`, `retryCount`/`maxRetryCount`, `priority`,
`errorMessage`, `resourceId`, `calcType` (0=API, 1=Python — khop `getCalcType()` cua engine).

**`ModelCalcExecutionDO`** (mot lan chay): `calcId`, `modelId`, `executionNo`, `executionMode`, `status`,
`startTime/endTime/duration`, `inputParams`, `outputResult`, `executionLog`, `errorMessage`, `retryCount`, `resourceUsage`.

**`ModelCalcWidgetDO`** (truc quan): `calcId`, `modelId`, `type` (`base64`/`line`/`bar`/`pie`), `title`, `sort`,
`config` (JSON: `field` cho base64/pie, `xField`+`yFields[]` cho line/bar).

**`ModelDataApiDO`** (nguon tham so): cau hinh API gan giong `ModelConfigDO` (`apiType`, `apiUrl`, auth tinh/dong,
`requestTemplate`, `batchParams`, `inputSchema`/`outputSchema`) de goi lay du lieu dau vao.

**`ModelBuildLogDO`** (build Python): `installedPackages`, `missingPackages`, `failedPackages`, `dockerfileContent`,
`buildLog`, `requirements`, `status`, thoi gian.

## 3. Luong/logic chinh

### 3.1 Submit + hang doi uu tien (`executeCalc` + `CalcQueueServiceImpl`)
`executeCalc` tao `ModelCalcExecutionDO` trang thai 5 (cho), sinh `executionNo`, roi `calcQueueService.enqueue(id, priority,
executionNo)`. Hang doi la **Redis ZSet** (`QUEUE_KEY`): `score = (ts giay)*10 + (4 - priority)` → cung thoi diem thi uu tien
cao len truoc; `dequeue` lay `reverseRange(0,0)` roi `remove` (lay-va-xoa). Metadata tung task luu o Redis Hash. Qua
`maxRetryCount` thi `moveToDeadQueue` (`DEAD_QUEUE_KEY`). `cancel(executionNo)` quet hang doi, xoa task + dat execution huy.

### 3.2 Chay + giam sat tai nguyen (`runModelScript` + `ProcessResourceMonitor`)
Che do Python: `runModelScript` kiem `imageBuildStatus = SUCCESS`, roi `ProcessBuilder(pythonCmd, scriptName)` trong `workDir`,
ghi `paramJson` vao **stdin**, doc **stdout** lam ket qua (parse JSON, fallback chuoi), `execTimeout` (mac dinh 300s) →
`destroyForcibly` neu qua. Song song, `ProcessResourceMonitor(1000ms)` lay mau PID: CPU%, mem KB, dem mau, durationMs,
`completedNormally`; ket qua goi qua `ProcessResourceStatsContext` (ThreadLocal) ra `PythonExecutionEngine` de nhet vao
`ExecutionResult.resourceStatsJson`. Moi lan chay deu `saveInvokeLogAsync` (xem note tracing).

### 3.3 Nap tham so tu data API (`DataApiParameterResolver`)
Truoc khi chay, neu tac vu gan `ModelDataApiDO`: goi API do, nhan du lieu, **ghi de tham so cung ten** vao input map, roi moi
goi engine. (Neu khong gan thi tra nguyen input.) Day la mau tool-chaining mot buoc.

### 3.4 Kiem dinh goi tin Python (`checkZipFile`)
ZIP tai len phai co `main.py`, `requirements.txt`, va `main.py` phai co `def predict(` (regex). Thieu thi tra `errors[]`,
khong nhan. `getBuildEnvInfo` doc `requirements.txt` tu ZIP; `PipMirrorEnum` cung danh sach mirror pip khi build.

### 3.5 Truc quan ket qua (`ModelCalcWidgetServiceImpl`)
Chi nhan `type` thuoc {base64, line, bar, pie}; config do frontend truyen thang, backend chi kiem type. Lap config tu field
phang (`field`/`xField`/`yFields`) va doc nguoc lai khi hien.

## 4. Anh xa sang Data-Agent

- **Job vs run**: `ModelCalcDO` vs `ModelCalcExecutionDO` ↔ forecast job vs run (§10.2), monitor rule vs monitor_run (§9).
  Mau giong; ta da co. Doi chieu de chac "mot dinh nghia, nhieu lan chay co log/ket qua rieng".
- **Giam sat tai nguyen tung run** — mau **dang lay**: them cpu/mem/thoi gian vao `qa.compute_run` / bien nhan sandbox de quan
  sat chi phi tinh (phu hop "quality over latency" nhung van do duoc). Ta lay so tu cgroup/pod thay vi sample PID nhu qModel.
- **Hang doi uu tien + dead-letter** ↔ Kafka + outbox cua ta. Ta khong doi ha tang; chi tham chieu mau "score = thoi gian +
  uu tien" neu can xep hang trong mot worker.
- **Kiem dinh goi tin som** (`checkZipFile`) ↔ hop dong skill + kiem tinh sandbox (§8.4). Y "tu choi som neu thieu
  entrypoint/deps/ham bat buoc" dang bo sung cho cong eval skill.
- **Data API resolver** ↔ plan DAG + agent tool-chaining. Ta lam qua DAG tinh, manh hon chuoi 1-buoc cua qModel.
- **Widget truc quan** ↔ chon bieu do (§5.1), bo kiem bieu do (§5.2), khoi phat bieu (§6). Ta da di xa hon (kiem tinh hop le
  bieu do, de xuat sua khai bao); qModel chi luu config phang.

## 5. Rui ro & gioi han

- **ProcessBuilder tren host, khong sandbox**: khong mang/fs/user cach ly; `imageBuildStatus` co nhung path chay bo qua
  container. Sandbox cua ta (§8.2) la muc khong lui ve.
- **Redis ZSet khong ben vung bang outbox**: mat task neu Redis roi; `dequeue` lay-roi-xoa khong co visibility-timeout/ack ben
  worker → task dang chay ma worker chet thi mat. Outbox + Kafka cua ta tranh dieu nay.
- **`ProcessResourceMonitor` sample PID 1s** — bo lo tien trinh ngan, phu thuoc OS; so la gan dung. Lay tu cgroup chinh xac hon.
- **Widget config truyen thang tu frontend, backend chi kiem `type`** — khong kiem ngu nghia du lieu bieu do (khac bo kiem bieu
  do cua ta). Khong lay cach nay.
- **`PipMirrorEnum`/build**: mirror Trung Quoc, build moi truong tuy y — ngoai pham vi va khong phu hop ha tang ta.

## Ket luan

Phan compute cua qModel: tac vu (`ModelCalcDO`) sinh nhieu lan chay (`ModelCalcExecutionDO`), xep **hang doi uu tien Redis
ZSet + dead-letter**, chay qua engine theo type (API goi HTTP; Python `ProcessBuilder` stdin/stdout JSON tren host) co **giam
sat tai nguyen tung run** va truc quan bang **widget** gan vao run, cong resolver nap tham so tu mot data API. Voi Data-Agent,
phan lon la **doi chung** (ta da co job/run, Kafka+outbox manh hon hang doi Redis, sandbox manh hon ProcessBuilder, bo kiem
bieu do manh hon widget). Thu dang **lay** that su la *ghi tai nguyen (cpu/mem/thoi gian) tung lan chay vao bien nhan* de quan
sat chi phi tinh, va y *kiem dinh goi tin/entrypoint som*. Build moi truong va ProcessBuilder-tren-host nam ngoai pham vi.

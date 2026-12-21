# qModel — Registry mo hinh & cac che do tich hop (Model Registry and Integration)

**Nguon:** qModel v1.4.4 (Jiangsu Qiantong Technology), ban sao cuc bo tai `~/Dev/Projects/qModel`, doc ngay 21/12/2026.
Backend Java 1.8 / Spring Boot 2.5 + MyBatis-Plus, frontend Vue 3. Mo-dun doc: `qmodel-module-model`
(`qmodel-module-model-api` = DTO, `qmodel-module-model-biz` = controller/service/DO/enum), tac gia header `qModel`/`anivia`,
`@date 2026-07..08`.

**Giay phep:** Apache-2.0 *kem dieu khoan bo sung qModel* (giu logo/ban quyen/attribution). Luu y: mot so file mang header
**"Commercial Edition / non-public"** cam sao chep (vd `ModelVersionServiceImpl`), khac han header tom tat Apache o cac file
con lai. Ghi chu nay chi **trich dan y tuong + ten class/module**; khong dua ma/SQL/prompt/thuong hieu qModel vao san pham.

**Pham vi file da doc:** enum (`AccessTypeEnum`, `AccessModeEnum`, `ModelStatusEnum`, `ModelAuditStatusEnum`,
`ImageBuildStatusEnum`, `ResourceTypeEnum`, `PipMirrorEnum`); DO (`ModelDO`, `ModelVersionDO`, `ModelConfigDO`,
`ModelFileResourceDO`, `ModelAuditDO`, `ModelKeyDO`, `ModelClassifyDO`); service `ModelServiceImpl` (645 dong),
`ModelConfigServiceImpl`, `ModelFileResourceServiceImpl`; engine `IExecutionEngine`, `ExecutionEngineFactory`,
`ApiExecutionEngine`, `PythonExecutionEngine`. README goc (3 che do tich hop).

---

## 0. Danh gia nhanh (lay / tham chieu / bo)

| Y tuong | Phan xet cho Data-Agent | Ly do |
| --- | --- | --- |
| **Toan bo "registry algorithm/model de serve"** (dang ky bat ky thuat toan Python/JAR/API roi qua platform goi lai) | **Bo / Ngoai pham vi** | Data-Agent la nen *phan tich doc*. PRODUCT.md §5.2 ghi "fine-tune model" va "pipeline sinh tu dong dau cuoi" la **khong lam**; ta khong co nhu cau "asset platform" quan ly moi thuat toan ngoai. Da co `ml_forecast` (model card §10.4) + registry ky nang (F12) cho nhu cau hep hon. |
| **Vong doi trang thai ro rang** (`ModelStatusEnum`: BUILDING→BUILD_SUCCESS/FAILED→CUT_IN→AUDITING→PUBLISHED→AUDIT_FAILED→OFFLINE) | **Tham chieu** | Mau "trang thai = may trang thai co ten, chuyen ro rang" tot cho vong doi forecast deploy (§10.1) va skill. Ta da co draft→published; day la danh sach trang thai day du hon de doi chieu. |
| **Phat hanh qua duyet (maker-checker)** (`ModelServiceImpl.publishModel` tao `ModelAuditDO` trang thai WAITING + dat model AUDITING; nguoi thu hai duyet) | **Tham chieu** | Dung tinh than "LLM/nguoi de xuat → nguoi thu hai duyet" (bat bien 3) va maker-checker cua ta. qModel lam nhe (1 bang audit, khong OCC); ta da co correction_gate/approve. Doi chieu de xac nhan ta khong lui ve muc nay. |
| **Tach "che do tich hop" bang `AccessTypeEnum`** (PYTHON = code cuc bo, API = dich vu san co) + engine theo type (strategy) | **Lay (y tuong)** | Mau "mot asset, N che do thuc thi, chon engine theo type" trung engine-per-type cua ta (§3 analytics) va agent tools. Chi lay *khung phan loai*, khong lay ma. |
| **Dong co thuc thi theo chien luoc** (`IExecutionEngine` template-method + `ExecutionEngineFactory` tu dang ky `@PostConstruct` theo `getCalcType()`) | **Tham chieu** | Factory gom log/thoi gian/bat loi vao ham `execute()` mac dinh, `doExecute()` de lop con lam. Sach; ta da co pattern tuong duong. |
| **Che do API integration** (`ModelConfigDO` + online debug) voi auth tinh/dong | **Tham chieu** | Xem `io-contract-and-tracing.md`. Mau cau hinh goi HTTP ngoai + lay token dong dang doi chieu neu agent goi tool HTTP ngoai. |
| **Che do Local Python** (`ModelFileResourceDO`: filePath/depsFilePath/execTimeout + build image fields) chay bang `ProcessBuilder` tren host | **Bo (muc thuc thi), Tham chieu (muc hop dong)** | Sandbox cua ta (§8: bien pod, NetworkPolicy, kiem tinh, khong secret) **vuot xa** cach chay `ProcessBuilder` tren host cua qModel. Chi tham chieu phan kiem dinh goi tin (main.py + requirements.txt + predict()). |
| **Che do Remote SSH integration** (README neu) | **Bo / chua co ma** | README quang cao 3 che do nhung code v1.4.4 chi co PYTHON + API (`AccessTypeEnum`); grep `ssh/jsch/remote` trong module = rong. SSH la tinh nang tren tai lieu, chua thay trien khai — khong co gi de lay. |

---

## 1. Kien truc mo-dun

`qmodel-module-model` theo khuon RuoYi/yudao: controller → serviceImpl → mapper (MyBatis-Plus) → DO. Mot "model asset" gom:

- **`ModelDO`** — thong tin co ban (ten, code, `accessType`, `version`, `author`, `status`, `tags`, `icon`, `classifyId`).
- **`ModelClassifyDO`** — cay phan loai de kham pha/tai su dung theo nhom.
- **`ModelVersionDO`** — moi phien ban (`modelVersion`, `baseVersion`, `digest` = tom tat thay doi).
- Tuy `accessType` ma gan **mot** trong hai cau hinh thuc thi:
  - `ModelConfigDO` (accessType = `API`) — cau hinh goi dich vu HTTP san co.
  - `ModelFileResourceDO` (accessType = `PYTHON`) — file code + moi truong chay cuc bo.
- **`ModelAuditDO`** — ban ghi xin phat hanh + ket qua duyet.
- **`ModelKeyDO`** — API key cho he thong goi model da phat hanh (xem note tracing).

Diem kien truc: platform **khong di tru model**; no giu *metadata + cach goi*. API thi goi thang dich vu ngoai; Python thi
luu file + chay cuc bo roi tra ket qua. Tat ca quy ve "nhan dau vao → goi → tra dau ra JSON", bat ke ngon ngu/khung.

## 2. Mo hinh du lieu (DO chinh)

**`ModelDO`** — asset: `companyId`, `classifyId`, `name`, `code`, `accessType` (`PYTHON`/`API`), `version` (phien ban dang
chon), `author`, `status` (`ModelStatusEnum`), `tags`, `icon`, `description`, `validFlag` (bat/tat), `delFlag` (xoa mem).

**`ModelStatusEnum`** (vong doi): `0 BUILDING` (dang build moi truong Python), `1 BUILD_SUCCESS`, `2 BUILD_FAILED`,
`3 CUT_IN` (da tiep nhan — dat ngay cho API vi khong can build), `4 AUDITING` (cho duyet phat hanh), `5 PUBLISHED`,
`6 AUDIT_FAILED`, `7 OFFLINE`. `ModelServiceImpl.resetModelStatus`: API → `CUT_IN`, Python → `BUILDING`.

**`AccessTypeEnum`**: `PYTHON` ("Python脚本"), `API` ("API接口"). (`AccessModeEnum` co `FILE(0)`/`API_INTERFACE(1)` nhung it
dung trong luong chinh.) **Khong co gia tri SSH** — README noi 3 che do, code chi 2.

**`ModelConfigDO`** (che do API): `apiUrl`, `requestMethod`, `contentType`, `timeoutSeconds`; cum auth tinh
(`authType` FIXED/DYNAMIC, `authMethod`, `authInjectPosition` Header/Query, `authKeyName`, `authTokenPrefix`,
`authTokenValue`) + auth dong (`authDynamicMethod/Url/Headers/Params/Body`, `authExtractPath`); `inputSchema`, `outputSchema`
(JSON Schema). Chi tiet luong o `io-contract-and-tracing.md`.

**`ModelFileResourceDO`** (che do Python cuc bo): `fileName`, `scriptName`, `filePath`, `depsFilePath` (requirements),
`resourceType` (`ResourceTypeEnum`: MODEL_FILE / PYTHON_SCRIPT), `fileSize`, `logFilePath`, `execTimeout`; cum docker/image
**khai nhung chua dung day du**: `dockerFilePath`, `imageTag/Version`, `imageBuildStatus` (`ImageBuildStatusEnum`),
`imageBuildTime/Log`, `resourceLimit`, `containerEnv/Mounts/Ports/mappedHostPort/containerStatus/containerId`;
`inputSchema`, `outputSchema`. (Xem §5 ve mismatch: `dockerFilePath` thuc te chua duong dan script, va `runModelScript`
chay thang `ProcessBuilder` tren host — chi tiet o `compute-tasks.md`.)

**`ModelAuditDO`**: `modelId`, `applyId`, `applyTime`, `applyReason`, `auditStatus` (`ModelAuditStatusEnum`
WAITING/SUCCESS/FAILED), `auditorId`, `auditTime`, `auditReason`.

**`ModelVersionDO`**: `modelId`, `modelVersion`, `description`, `digest` (tom tat thay doi so voi `baseVersion`), `baseVersion`.

## 3. Luong/logic chinh

### 3.1 Dang ky asset (`ModelServiceImpl.createModelVO`)
`ModelVO` gom `model` + `modelVersion` + (API: `modelConfig` | Python: `fileResource`). Luu `ModelDO` →
`resetModelStatus` (API `CUT_IN`, Python `BUILDING`) → luu `ModelVersionDO` → luu cau hinh tuong ung. Tao phien ban moi
(`createModelVersionVO`) bat buoc co `baseVersion`, va tinh `digest` (xem note I/O). Cau hinh (config/fileResource) duoc
**khoa theo `modelVersion`**, nen moi phien ban giu rieng mot ban cau hinh.

### 3.2 Phat hanh qua duyet (`publishModel`)
`publishModel(id, applyReason, user)` tao `ModelAuditDO` trang thai `WAITING` (nguoi xin = `user`), roi dat model sang
`AUDITING`. Mot nguoi khac duyet (`ModelAuditServiceImpl`) → model sang `PUBLISHED` hoac `AUDIT_FAILED`. Day la cong
maker-checker cua qModel: don gian (1 bang audit, khong OCC, khong versioned retire) nhung dung tinh than "nguoi thu hai quyet".

### 3.3 Chon engine theo che do (`ExecutionEngineFactory` + `IExecutionEngine`)
`ExecutionEngineFactory` `@PostConstruct` duyet moi bean `IExecutionEngine`, do vao map theo `getCalcType()`
(`ApiExecutionEngine` = "0", `PythonExecutionEngine` = "1"). Ham `execute()` mac dinh trong interface la **template-method**:
gom log buffer, do thoi gian, bat exception + stack trace 8 dong, roi goi `doExecute()` cua lop con. API engine goi qua
`ModelConfigServiceImpl.testModelConfig`; Python engine goi `ModelFileResourceServiceImpl.runModelScript` (stdin/stdout JSON).

## 4. Anh xa sang Data-Agent

- **Co phai pham vi san pham ta? → KHONG (phan lon).** qModel la nen *model-ops / serving asset platform*. Data-Agent la
  nen *phan tich doc*: khong "dang ky thuat toan bat ky de serve". Thu gan nhat la **forecast** (`ml_forecast`, khoi trien
  khai §10.1, model card + phat hanh §10.4) va **registry ky nang** (F12, co cong eval + duyet). qModel chi lam *rong hon ve
  kieu asset* (Python/JAR/API) chu *nong hon ve kiem soat* so voi hai thu nay.
- **Mau dang lay/doi chieu:**
  - *Vong doi trang thai co ten + chuyen ro* (`ModelStatusEnum`) ↔ trang thai forecast deploy va skill; danh sach day du de
    kiem lai trang thai cua ta co thieu buoc nao (build-fail, audit-fail, offline).
  - *Maker-checker phat hanh* (`publishModel` + `ModelAuditDO`) ↔ `correction_gate.py`/`approve-space`, bat bien 3. Ta da co
    OCC + versioned retire, manh hon.
  - *Engine theo type (strategy + factory tu dang ky)* ↔ engine-per-loai-phan-tich (§3 analytics) va agent tools. Chi tham chieu.
  - *Khung "1 asset, N che do thuc thi"* ↔ neu mo rong agent tool goi dich vu ML ngoai, phan tach "metadata asset" khoi
    "cach goi" la mau sach.

## 5. Rui ro & gioi han (ghi de khong lap lai)

- **Python chay khong sandbox that**: `runModelScript` dung `ProcessBuilder(pythonCmd, scriptName)` chay **tren host** trong
  `workDir`, khong gioi han mang/fs/user, khong container — du `ModelFileResourceDO` co day du truong docker/image/container.
  Co ve build image la tinh nang dang do (status enum ton tai, nhung path thuc thi bo qua). Sandbox cua ta (§8.2 bien pod,
  NetworkPolicy, khong secret, read-only fs) la muc ta **khong duoc lui ve**.
- **Remote SSH chi tren tai lieu**: README quang cao nhung khong co ma trong v1.4.4 — dung tin registry README la day du.
- **`author`/duyet khong gan danh tinh manh**: mot so luong fallback `userId=1L, "system"` khi khong lay duoc SecurityUtils
  (vd `testModelConfig`); audit dua vao `applyId/auditorId` nhung khong chong gia mao kieu receipt-ky cua ta.
- **Khong OCC / khong versioned retire cho model**: sua phien ban la ghi de; khac chinh sach phien ban + retire cua ta.
- **Giay phep hon hop**: file commercial-non-public xen lan file Apache — khi trich dan phai dua vao tung header; o day chi
  lay y tuong + ten class nen an toan, nhung khong duoc copy ma.

## Ket luan

qModel la mot **platform quan ly + phuc vu thuat toan/model** hoan chinh ve chuc nang: dang ky asset (phan loai, phien ban,
tag), hai che do tich hop that (API dich vu san co qua `ModelConfigDO`; Python cuc bo qua `ModelFileResourceDO`) cong mot che
do SSH *chi tren tai lieu*, chon engine theo type bang strategy/factory, va phat hanh qua duyet maker-checker. Ve san pham,
**phan lon nam ngoai pham vi Data-Agent** (ta la nen phan tich doc, khong phai model-ops). Gia tri tham chieu that su: *vong
doi trang thai co ten*, *maker-checker phat hanh nhe*, va *khung 1-asset-N-engine* — tat ca ta da co ban manh hon (sandbox,
forecast model card, correction_gate, OCC). Cach chay Python bang ProcessBuilder tren host la muc ta co y khong lui ve.

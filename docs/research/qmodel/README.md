# qModel — Ghi chu nghien cuu (reference-only)

**Nguon:** qModel v1.4.4 (Jiangsu Qiantong Technology), ban sao cuc bo `~/Dev/Projects/qModel`, doc ngay 21/12/2026.
Java 1.8 / Spring Boot 2.5 + MyBatis-Plus, Vue 3. Mo-dun trong tam: `qmodel-module-model` (`-api` = DTO, `-biz` =
controller/service/DO/enum). `qmodel-module-system` la khung quan tri RuoYi tieu chuan (bo qua, nhu ghi chu qData).

**Giay phep (nghiem):** Apache-2.0 **kem** dieu khoan bo sung qModel (bat buoc giu logo/ban quyen/attribution). **Luu y quan
trong:** mot so file mang header **"Commercial Edition / non-public source code"** cam sao chep/phan phoi (vd
`ModelVersionServiceImpl`, `CalcQueueServiceImpl`), xen lan voi file co header tom tat Apache. Vi vay ghi chu nay **chi trich
dan y tuong + ten class/module**; **cam** dua ma, SQL, prompt hay thuong hieu qModel vao bat ky phan san pham nao. Day la tham
chieu y tuong + thiet ke, khong phai nguon ma.

**San pham ta la gi (de phan xet):** Data-Agent la nen *phan tich doc* doanh nghiep. Da co `ml_forecast`, `python_sandbox`
(chay Python cach ly trong pod), agent co tool, LiteLLM theo vai, bien nhan + nhan tin cay, plan DAG. **Khong** co nen "dang ky
thuat toan/model bat ky de serve + trace" (model-ops asset platform) — do chinh la cot loi cua qModel, nen phan lon qModel
nam ngoai pham vi (PRODUCT.md §5.2: khong fine-tune model, khong pipeline sinh tu dong dau cuoi).

---

## Ma tran nang luc

| File | Nang luc qModel | Mo-dun doc |
| --- | --- | --- |
| `enums/AccessTypeEnum`, `AccessModeEnum` | Che do tich hop: PYTHON (code cuc bo) vs API (dich vu san co). README neu them Remote SSH nhung **khong co ma** o v1.4.4 | `qmodel-module-model-biz/.../enums` |
| `enums/ModelStatusEnum` | Vong doi asset: BUILDING→BUILD_SUCCESS/FAILED→CUT_IN→AUDITING→PUBLISHED→AUDIT_FAILED→OFFLINE | `.../enums` |
| `dal/.../model/ModelDO`, `modelVersion/ModelVersionDO`, `classify/ModelClassifyDO` | Registry: asset + phien ban + cay phan loai + tag | `.../dal/dataobject` |
| `service/model/impl/ModelServiceImpl` | CRUD asset, chon cau hinh theo accessType, `publishModel` (maker-checker qua `ModelAuditDO`), `fillDigest`/`getDigest` (change-digest phien ban) | `.../service/model/impl` |
| `dal/.../modelAudit/ModelAuditDO`, `enums/ModelAuditStatusEnum` | Duyet phat hanh: WAITING/SUCCESS/FAILED | `.../dal`, `.../enums` |
| `dal/.../config/ModelConfigDO` + `service/config/impl/ModelConfigServiceImpl` | Che do API: apiUrl/method/timeout + auth tinh/dong; **online debug** (`testModelConfig`) + ep kieu body theo `inputSchema` + lay token dong (`fetchDynamicToken`/`extractByPath`) | `.../service/config/impl` |
| `dal/.../fileResource/ModelFileResourceDO` + `service/fileResource/impl/ModelFileResourceServiceImpl` | Che do Python: file/deps/execTimeout + build fields; `checkZipFile` (bat buoc main.py+requirements.txt+predict()); `runModelScript` (ProcessBuilder stdin/stdout JSON tren host) | `.../service/fileResource/impl` |
| `service/calc/engine/*` (`IExecutionEngine`, `ExecutionEngineFactory`, `ApiExecutionEngine`, `PythonExecutionEngine`) | Dong co thuc thi theo chien luoc: factory tu dang ky theo type, template-method gom log/thoi gian/loi | `.../service/calc/engine` |
| `dal/.../invokeHistory/ModelInvokeHistoryDO` + `service/.../ModelInvokeHistoryServiceImpl` | Vet goi tung lan (input/output/duration/status/clientIp), ghi `@Async` | `.../service/invokeHistory/impl` |
| `enums/ModelVersionDigestEnum` | Change-digest: nhom field (FILE/PARAM/AUTH/ADDRESS) de so 2 phien ban → nhan "doi gi" | `.../enums` |
| `dal/.../modelKey/ModelKeyDO` | API key cho caller ngoai + lastUseTime | `.../dal` |
| `dal/.../calc/ModelCalcDO`, `calcExecution/ModelCalcExecutionDO` + `service/calc/impl/ModelCalcServiceImpl` | Tac vu tinh toan (cau hinh) vs lan chay (executionNo/log/ket qua), submit + retry | `.../service/calc/impl` |
| `service/calc/impl/CalcQueueServiceImpl` | Hang doi uu tien Redis ZSet (score = ts + priority) + dead-letter queue | `.../service/calc/impl` |
| `service/calc/monitor/ProcessResourceMonitor` + `ProcessResourceStatsContext` | Giam sat tai nguyen tung run: PID/CPU%/mem/sampleCount/duration qua ThreadLocal | `.../service/calc/monitor` |
| `dal/.../calcWidget/ModelCalcWidgetDO` + `service/calcWidget/impl/*` | Truc quan ket qua: widget base64/line/bar/pie + config | `.../service/calcWidget/impl` |
| `dal/.../modelData/ModelDataApiDO` + `service/calc/engine/DataApiParameterResolver` | Nap tham so dau vao tu mot data API truoc khi chay (tool-chaining 1 buoc) | `.../service/calc/engine` |
| `dal/.../buildLog/ModelBuildLogDO`, `enums/PipMirrorEnum`, `ImageBuildStatusEnum` | Build moi truong Python: pip mirror, installed/missing/failed packages, build log | `.../dal`, `.../enums` |
| `service/impl/ModelComputeServiceImpl` | Vi du nghiep vu thuy van (mua→dong chay) nhung dap cung — **khong tong quat**, la sample | `.../service/impl` |

Chi tiet: `model-registry-and-integration.md`, `io-contract-and-tracing.md`, `compute-tasks.md`.

## Doi chieu nguoc (reverse-check): qModel co gi Data-Agent chua co?

Data-Agent **khong** co mot "asset platform" dang ky thuat toan/model tuy ngon ngu (Python/JAR/exe/API) roi phuc vu goi lai +
trace cho he thong ben ngoai — do la toan bo ly do ton tai cua qModel. Nhung xet tung manh: (1) *Chay Python* — sandbox cua ta
(§8: bien pod, NetworkPolicy, khong secret, read-only fs, kiem tinh, kiem ngu nghia dau ra) **vuot xa** `ProcessBuilder`
tren host cua qModel. (2) *Model lifecycle + phat hanh* — forecast model card + phat hanh (§10.4) va registry ky nang co cong
eval (F12) da co maker-checker + OCC manh hon `ModelAuditDO`. (3) *Vet goi* — bien nhan + replay (`qa.compute_run`, §7.2-7.3)
manh hon bang log phang `ModelInvokeHistoryDO`. (4) *Truc quan* — bo kiem bieu do (§5.2) + de xuat sua khai bao (§5.3) manh hon
widget config phang. (5) *Hang doi* — Kafka + outbox (ADR-06) ben vung hon Redis ZSet. Ket luan reverse-check: khong co nang luc
nao cua qModel la "lo hong" ma ta phai lam — chi co vai *mau thiet ke* nho dang muon.

## Top ung vien tiep nhan (idea → anh xa → kich co)

1. **Version change-digest** (`ModelVersionDigestEnum` + `ModelServiceImpl.fillDigest/getDigest`): tinh nhan "doi gi giua hai
   phien ban" bang cach so field-set theo nhom (tham so/nguon/cong thuc/auth). → Anh xa: lich su phien ban semantic model /
   metric version / skill / forecast model card, hien o man hinh duyet. → **Nho** (mot helper diff theo nhom + mot cot digest).
   *Lay (y tuong).*
2. **Tai nguyen tung lan chay vao bien nhan** (`ProcessResourceMonitor` → `ExecutionResult.resourceStatsJson`): ghi cpu/mem/
   thoi gian moi run. → Anh xa: them vao `qa.compute_run`/bien nhan sandbox (lay tu cgroup/pod, khong sample PID). → **Nho**.
   *Lay (y tuong).*
3. **Ep kieu input theo hop dong truoc khi chay** (`testModelConfig` doc `inputSchema.properties` coerce array/object). →
   Anh xa: hop dong dau ra F5/AGC-07 + validate tool input cua agent. → **Vua** (helper coerce + diem goi). *Tham chieu.*
4. **Auth dong: token-endpoint + trich dot-path + prefix** (`fetchDynamicToken`/`extractByPath`/`buildAuthToken`). → Anh xa:
   connector/agent tool goi API ngoai co token refresh — nhung secret qua OpenBao, khong luu tho. → **Nho-vua**. *Tham chieu.*
5. **Kiem dinh goi tin/entrypoint som** (`checkZipFile`: bat buoc main.py+requirements.txt+predict()). → Anh xa: cong eval
   skill + hop dong sandbox, tu choi som khi thieu entrypoint/deps. → **Nho**. *Tham chieu.*

## Verdict mot dong

~80-85% qModel nam ngoai pham vi (no la nen model-ops/serving asset platform; ta la nen phan tich doc) — phan tiep nhan that
su chi la vai mau thiet ke nho (change-digest phien ban, tai nguyen tung run, ep kieu theo hop dong, auth dong), con sandbox/
forecast/bien nhan/hang doi cua ta deu da ngang hoac vuot qModel.

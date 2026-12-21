# qModel — Hop dong vao/ra, debug truc tuyen & vet goi (I/O Contract, Online Debug, Invocation Tracing)

**Nguon:** qModel v1.4.4 (Jiangsu Qiantong Technology), ban sao cuc bo tai `~/Dev/Projects/qModel`, doc ngay 21/12/2026.
Mo-dun: `qmodel-module-model`. File doc: `ModelConfigServiceImpl` (650 dong), `ModelFileResourceServiceImpl.testModelConfig`
flow; DO `ModelInputDO`, `ModelInvokeHistoryDO`, `ModelKeyDO`, `ModelVersionDO`; enum `ModelVersionDigestEnum`,
`InvokeTypeEnum`, `InvokeStatusEnum`; `ModelServiceImpl.fillDigest/getDigest`.

**Giay phep:** Apache-2.0 + dieu khoan bo sung qModel (giu attribution); vai file commercial-non-public. Chi trich y tuong +
ten class; khong copy ma/SQL/prompt/thuong hieu.

---

## 0. Danh gia nhanh (lay / tham chieu / bo)

| Y tuong | Phan xet cho Data-Agent | Ly do |
| --- | --- | --- |
| **Hop dong vao/ra = JSON Schema** luu tren asset (`inputSchema`/`outputSchema` o `ModelConfigDO` va `ModelFileResourceDO`) | **Tham chieu** | Trung tinh than "hop dong dau ra hien ra truoc khi chay" cua ta (F5 / AGC-07) va kiem nghia dau ra sandbox (§8.6). qModel chi dung schema de **ep kieu** body (xem §3.1), chua kiem ngu nghia nhu ta. Doi chieu de thong nhat hinh dang hop dong. |
| **Ep kieu body theo schema truoc khi goi** (`testModelConfig`: doc `properties`, chuyen String→array/object theo `type`) | **Lay (y tuong)** | Mau "validate + coerce input theo hop dong truoc khi thuc thi" dung cho tool input cua agent va hop dong dau ra F5. Nho, tat dinh. |
| **Auth dong: lay token tu endpoint roi trich theo dot-path** (`fetchDynamicToken` + `extractByPath` + `buildAuthToken` prefix) | **Lay (y tuong)** | Neu agent/connector goi API ngoai can refresh token (OAuth-ish), mau "goi URL token → trich `data.access_token` bang dot-path → gan prefix → bom Header/Query" la mau sach, nho. Ta chua co helper tong quat cho tool HTTP ngoai. |
| **Vet goi theo tung lan, ghi bat dong bo** (`ModelInvokeHistoryDO` + `saveInvokeLogAsync` `@Async`) voi duration/status/clientIp/input/output | **Tham chieu (ta da di xa hon)** | Ta da co **bien nhan + replay** (`qa.compute_run` §7.2-7.3) va vet tool cua agent — manh hon (co the tai lap, co nhan tin cay). qModel chi la bang log phang. Giu lam doi chung: ta da co, dung mo trung. |
| **API key cho caller + `lastUseTime`** (`ModelKeyDO`) | **Bo / Ngoai pham vi** | Day la truy cap cho he thong *ben ngoai* goi model da phat hanh — Data-Agent khong serve asset ra ngoai; ta dung Keycloak + quyen A2. Khong lay. |
| **Version change-digest: so field-set giua 2 phien ban → nhan "cai gi doi"** (`ModelVersionDigestEnum` + `fillDigest/getDigest`) | **Lay (y tuong)** | Mau rat gon va huu ich: moi phien ban gan mot nhan "doi tham so / doi auth / doi dia chi / doi file", tinh bang cach so cac truong trong tung nhom. Ap duoc cho lich su phien ban semantic model / metric / skill / forecast model card cua ta. |

---

## 1. Kien truc mo-dun

Ba manh ghep lien quan hop dong & vet:

- **Dinh nghia tham so vao** — `ModelInputDO` (bang tham so dau vao co ten/vi du/file mau) **va** `inputSchema` JSON Schema
  gan trong cau hinh thuc thi. Dau ra: `outputSchema` + DTO `output/ModelOutputReqDTO/RespDTO`.
- **Debug truc tuyen** — `ModelConfigServiceImpl.testModelConfig` (che do API) va `ModelFileResourceServiceImpl.runModelScript`
  (che do Python) la "nut Test": goi that voi tham so mau, tra ket qua, **va ghi vet**.
- **Vet goi** — `ModelInvokeHistoryDO` + `IModelInvokeHistoryService.saveInvokeLogAsync`, ghi moi lan goi (ke ca debug).

## 2. Mo hinh du lieu (DO chinh)

**`ModelInputDO`** — tham so dau vao khai bao: `name`, `engName` (ten truong thuc), `type`, `modelId`, `modelVersion`,
`description`, `example`, `paramFile` (file mau), `singleContent`/`multipleContent` (noi dung mau don/nhieu), `changeFlag`.

**`inputSchema`/`outputSchema`** (chuoi JSON Schema tren `ModelConfigDO` + `ModelFileResourceDO`): mo ta cau truc body va
ket qua; dung o `testModelConfig` de ep kieu.

**`ModelInvokeHistoryDO`** — mot ban ghi goi: `modelId`, `modelName`, `resourceId`, `modelVersion`, `requestMethod`,
`invokeType` (`InvokeTypeEnum` PYTHON/API), `inputParams`, `outputResult`, `startTime`, `endTime`, `duration`,
`errorMessage`, `status` (`InvokeStatusEnum` SUCCESS/FAILED), `clientIp`, + `creatorId/createBy/createTime`.

**`ModelKeyDO`** — credential cho caller ngoai: `userId`, `name`, `apiKey`, `lastUseTime`.

**`ModelVersionDO.digest`** — chuoi ma noi bang dau phay (vd `"2,3"`) cho biet phien ban nay doi gi so voi `baseVersion`.

**`ModelVersionDigestEnum`**: `0 INIT_VERSION` (null field-set); `1 FILE_CHANGE` {`fileName`,`fileSize`,`scriptName`};
`2 PARAM_CHANGE` {`inputSchema`,`fileName`}; `3 AUTH_CHANGE` {`authType`,`authMethod`,`authInjectPosition`,`authKeyName`,
`authTokenValue`,`authDynamicMethod/Url/Headers/Params`,`authExtractPath`,`authTokenPrefix`}; `4 ADDRESS_CHANGE`
{`requestMethod`,`apiUrl`,`contentType`,`timeoutSeconds`}.

## 3. Luong/logic chinh

### 3.1 Debug truc tuyen + ep kieu theo schema (`ModelConfigServiceImpl.testModelConfig`)
1. Lap `RestTemplate` voi connect 5s + read = `timeoutSeconds`.
2. **Auth**: neu `authType=FIXED` dung `authTokenValue`; neu `DYNAMIC` goi `fetchDynamicToken`; bom token vao Header
   (`authKeyName`) hoac Query theo `authInjectPosition`.
3. **Ep kieu theo `inputSchema`**: doc `properties`, voi moi khoa body neu `type` la `array`/`object` ma gia tri la String thi
   `JSON.parseArray/parseObject` (fallback tach theo dau phay). Day la buoc "coerce input theo hop dong truoc khi goi".
4. Tuy `contentType`: JSON body, hoac `multipart/form-data` / `x-www-form-urlencoded` (con nhan dien gia tri la duong dan file
   cuc bo → gui `FileSystemResource`), hoac GET (bom body thanh query).
5. Goi `restTemplate.exchange`, tra `statusCode`/`responseBody`/`headers`, **va `saveInvokeLogAsync(...)`** du thanh/bai.

### 3.2 Lay token dong (`fetchDynamicToken` + `extractByPath`)
Goi `authDynamicUrl` (method/headers/params/body cau hinh san) → nhan JSON → `extractByPath(json, authExtractPath)` di theo
dot-path (vd `data.token`) → `buildAuthToken(prefix, token)` ghep prefix (vd `Bearer `) → tra token de bom vao request chinh.
Mau "token endpoint + trich dot-path + prefix" gon, tai su dung duoc cho connector/tool HTTP ngoai.

### 3.3 Vet goi bat dong bo (`saveInvokeLogAsync`)
Danh dau `@Async("threadPoolTaskExecutor")`: moi lan goi (ke ca test) ghi mot `ModelInvokeHistoryDO` voi input/output, thoi
gian, trang thai, clientIp — khong chan luong tra ket qua. Man hinh "Invocation Tracing" doc bang nay de soi caller/IP/version/
do tre/trang thai.

### 3.4 Version change-digest (`ModelServiceImpl.fillDigest` → `getDigest`)
Khi tao/sua phien ban: lay `baseModel` theo `baseVersion`, so voi phien ban hien tai. Voi moi nhom trong
`ModelVersionDigestEnum` (PARAM luon; them AUTH+ADDRESS neu API, hoac FILE neu Python): chuyen phan lien quan (config hoac
fileResource) thanh `JSONObject`, duyet `filedSet` cua nhom, neu bat ky truong khac nhau thi them `code` cua nhom vao ket qua.
Cuoi cung noi bang dau phay → `digest`. Nho gon, cho ra mot **nhan nguoi doc hieu "doi gi"** cho tung phien ban.

## 4. Anh xa sang Data-Agent

- **Hop dong dau ra (F5 / AGC-07)**: y "schema hien ra + validate/coerce truoc khi chay" cua qModel trung muc tieu ta dang mo.
  qModel moi dung schema de *ep kieu body*; ta di xa hon o §8.6 (kiem ngu nghia: additivity, don vi, cot nguon). Co the muon
  *mau ep kieu truoc khi goi tool* cho tool input cua agent.
- **Vet goi**: `ModelInvokeHistoryDO` ↔ bien nhan + `qa.compute_run` (§7.2-7.3) + vet tool cua agent. Ta da co tai-lap + nhan
  tin cay, manh hon bang log phang. Khong can bat chuoc.
- **Version change-digest**: mau dang **lay**. Ap cho lich su phien ban semantic model / metric version / skill / forecast model
  card: tinh mot nhan "doi tham so / doi nguon / doi cong thuc / doi auth" bang cach so field-set theo nhom, roi hien o man hinh
  lich su. Giup nguoi duyet thay ngay "phien nay khac phien truoc o dau" ma khong phai doc diff tho.
- **Auth dong**: neu mo rong connector/agent tool goi API ngoai co token refresh, `fetchDynamicToken + extractByPath` la mau
  tham chieu — nhung phai di qua OpenBao cho secret (khong luu `authTokenValue` tho nhu qModel).

## 5. Rui ro & gioi han

- **`inputSchema` khong duoc kiem truoc khi luu**: chi dung de ep kieu luc goi; schema sai thi loi luc runtime, khong co cong
  validate hop dong khi khai bao. Ta nen validate schema khi khai.
- **Token tinh luu tho** (`authTokenValue` trong DB) + bom vao URL query bang noi suy chuoi — rui ro lo/ injection; ta phai qua
  OpenBao + tham so hoa.
- **`extractByPath` chi di JSONObject theo `.`** — khong ho tro mang/JSONPath; gia tri long trong array se that bai im.
- **Vet goi la log phang, khong tai lap**: khac bien nhan cua ta (khong co result-hash, khong replay). Dung lam doi chung,
  khong lay thay the.
- **`getDigest` so bang `JSONObject.from(...)` roi equals tung field** — nhay cam voi kieu/thu tu serialize; tot cho nhan
  "co doi/khong doi" nhung khong phai diff chinh xac. Ta nen giu no o muc "nhan phan loai", khong dung lam nguon su that.

## Ket luan

Phan hop-dong-vao/ra cua qModel la: luu `inputSchema`/`outputSchema` JSON Schema tren asset, **ep kieu body theo schema** truoc
khi goi, debug truc tuyen qua `testModelConfig` (ho tro auth tinh + dong voi token lay theo dot-path), va ghi **vet goi bat dong
bo** (`ModelInvokeHistoryDO`). Hai thu Data-Agent nen nhin: (1) *mau ep kieu input theo hop dong truoc khi chay* — bo tro cho hop
dong dau ra F5/AGC-07 va validate tool input; (2) *version change-digest* (`ModelVersionDigestEnum` + `fillDigest`) — nhan "doi
gi giua hai phien ban" re va huu ich cho lich su semantic/metric/skill/forecast. Phan vet goi va API-key-cho-caller thi ta da co
ban manh hon (bien nhan + replay) hoac ngoai pham vi (khong serve asset ra ngoai).

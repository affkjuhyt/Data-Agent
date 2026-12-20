# qData — Năng lực Data governance (chuẩn dữ liệu + che dữ liệu nhạy cảm)

**Nguồn:** qData (Jiangsu Qiantong Technology), bản sao cục bộ tại `~/Dev/Projects/qData`, đọc ngày 20/12/2026.
Backend Java 17 / Spring Boot / MyBatis-Plus, frontend Vue 3. Hai Maven module liên quan: `qdata-module-dg` (quản
trị dữ liệu: chuẩn/chuẩn hoá, phân loại, phân cấp nhạy cảm, luật che) và `qdata-module-dp` (data element gắn luật/
gắn tài sản, bản đồ mã). **Nơi che dữ liệu thực sự chạy lại nằm ở `qdata-module-da`** (tài sản dữ liệu / truy vấn).

**Giấy phép:** Apache-2.0 *kèm điều khoản bổ sung của qData* (bắt buộc giữ logo, thông báo bản quyền/attribution).
Phần **mã chức năng** là Apache-2.0 nên trích dẫn trong ghi chú nghiên cứu nội bộ (nêu nguồn) là hợp lệ — xem
[`../licences.md`](../licences.md). **Không** đưa mã, prompt hay thương hiệu qData vào sản phẩm; đây chỉ là **tham
chiếu ý tưởng + thiết kế**, lấy đúng cách logic nó hoạt động.

**Phạm vi file đã đọc (đúng code, không tin README):**
- `dg`: DO `DgDataElemDO`, `DgDataElemCatDO`, `DgDataCategoryDO`, `DgSensitiveLevelDO`, `DgDesensitizeRuleDO`,
  `DgDesensitizeIntervalDO`, `DgDesensitizeAssetcolumnDO`; `DgDataElemServiceImpl` (chữ ký method).
- `dp`: DO `DpDataElemDO`, `DpDataElemCodeDO`, `DpDataElemRuleRelDO`, `DpDataElemAssetRelDO`, `DpCodeMapDO`;
  service `DpCodeMapServiceImpl`, `DpDataElemCodeServiceImpl` (chữ ký); consumer `MdmModelServiceImpl`.
- `da` (nơi áp che): `DaAssetServiceImpl.getColumnData / dataMaskings / dataMasking / desensitizeByInterval(2)`,
  `DaAssetController.getPreview`, `DaDatasourceServiceImpl.executeSqlQuery`, `QuerySensitivityMasker`,
  `DsApiServiceImpl.encryptQueryResultList/Map`.
- framework: `@Sensitive`, `SensitiveJsonSerializer`, `DesensitizedType` (cơ chế che thứ hai, độc lập).

---

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Tách 3 lớp: Phân loại (DgDataCategory + phân cấp) → Luật che (DgDesensitizeRule, gắn theo `dataCategoryId`) → Ràng buộc cột (DgDesensitizeAssetcolumn)** | **Lấy (ý tưởng)** | Mô hình sạch: luật che tái dùng theo *node phân loại*, nhiều cột cùng chỉ tới một phân loại. Hợp với catalog + policy của ta (`query/scope.py`, `libs/pii`). |
| **`applicationScene` (1 tài sản / 2 truy vấn / 3 dịch vụ)**: cùng cột, che khác nhau theo *kênh tiêu thụ* | **Tham chiếu** | Ý đúng là policy đổi theo đường đọc; nhưng ta nên biểu diễn theo *quyền người đọc* chứ không theo "scene" cứng. Scene 3 ở qData **chưa cài** (§7). |
| **Từ điển mã chuẩn hoá (`DpDataElemCode` giá trị chuẩn + `DpCodeMap` map giá trị gốc → mã chuẩn), dịch mã → tên lúc đọc** | **Lấy (ý tưởng)** | Hữu ích cho semantic/glossary của ta: hiển thị "Nam" thay vì "1", và quy giá trị thô của nguồn về mã chuẩn. qData dùng ở MDM (`MdmModelServiceImpl`). |
| **Che theo khoảng ký tự (`startNum`/`endNum`, thay bằng `replaceContent`)** | **Tham chiếu** | Đơn giản, dễ hiểu; nhưng che bằng *vị trí ký tự tuyệt đối* rất giòn với độ dài thay đổi / đa byte (§7). Ta đã có `hash/partial/last4/null` phong phú hơn. |
| **`@Sensitive` + Jackson serializer che lúc trả JSON cho field DTO (phone/idcard/email…)** | **Bỏ (với dữ liệu nghiệp vụ)** | Kiểu cố định bằng regex, và **admin không bị che** (`isAdmin()`). Chỉ hợp cho field quản trị hệ thống, không phải dữ liệu nguồn. |
| **Che chạy SAU truy vấn, trong Java** (đọc giá trị thật ra app rồi mới che) | **Bỏ** | Giá trị nhạy cảm đã rời khỏi DB vào bộ nhớ app; đường nào quên gọi `dataMaskings` là lộ. Ta áp policy *trong SQL/lúc đọc* (bất biến 13, `query/scope.py`). Đối chứng về mức không được lùi. |
| **Kiểm quyền trước che / nhãn tin cậy / receipt** | **Thiếu ở qData** | Che của qData gate theo *scene*, không theo quyền; không có trust label, không receipt, không RLS. Đây là chỗ ta hơn hẳn. |

---

## 1. Kiến trúc: hai sổ đăng ký tách rời + một nơi thi hành

qData tách **quản trị** (metadata, module `dg`/`dp`) khỏi **thi hành che** (module `da`). Có hai trục quản trị độc lập:

- **Trục chuẩn dữ liệu (data standard / data element):** `DgDataElem` là sổ đăng ký *chuẩn* (mã, tên, kiểu cột,
  loại `1`=data element / `2`=bảng mã), `DgDataElemCat` là cây phân loại chuẩn. Việc **gắn chuẩn vào cột tài sản
  thật** và vào luật chất lượng nằm ở module `dp` (`DpDataElemAssetRel`, `DpDataElemRuleRel`), còn giá trị mã chuẩn
  và bản đồ mã ở `DpDataElemCode` / `DpCodeMap`.
- **Trục phân loại + phân cấp + che (classification/grading/masking):** `DgDataCategory` (node phân loại, có
  `dataLevelId` = mức phân cấp), `DgSensitiveLevel` (quy tắc phân cấp nhạy cảm), `DgDesensitizeRule` +
  `DgDesensitizeInterval` (luật che + các khoảng ký tự), `DgDesensitizeAssetcolumn` (gắn luật che vào cột tài sản).

**Thi hành** không nằm ở `dg`: module `da` (tài sản) đọc các DO của `dg` rồi che **sau khi SQL đã chạy**, trong Java,
ngay trước khi trả kết quả cho người dùng.

---

## 2. Mô hình dữ liệu (DO chính + cột)

### 2.1 Chuẩn dữ liệu / data element
`DG_DATA_ELEM` (`DgDataElemDO`): `code`, `name`, `engName`, `catCode` (trỏ cây phân loại), `type` (`1` data element /
`2` bảng mã), `columnType`, `personCharge`, `status`, `documentId` (gắn tài liệu chuẩn). `DG_DATA_ELEM_CAT`
(`DgDataElemCatDO`): cây `parentId`, `sortOrder`, `code`. → Đây chỉ là **registry chuẩn**; không tự gắn cột.

Gắn và dùng ở `dp`:
- `DP_DATA_ELEM_ASSET_REL` (`DpDataElemAssetRelDO`): nối 1 data element với 1 **cột tài sản** — `dataElemId`,
  `assetId`, `tableName`, `columnId`, `columnName`. Đây là nơi "chuẩn ↔ cột thật" được ghi.
- `DP_DATA_ELEM_RULE_REL` (`DpDataElemRuleRelDO`): nối data element với luật chất lượng (`type` `1` audit / `2`
  cleaning), trỏ `ruleId` sang module `att` (`AttAuditRuleDO`/`AttCleanRuleDO`), kèm `whereClause`, `rule`.
- `DP_DATA_ELEM_CODE` (`DpDataElemCodeDO`): **từ điển mã chuẩn** của một data element kiểu bảng mã — `codeValue` →
  `codeName` (vd `1`→`Nam`).
- `DP_CODE_MAP` (`DpCodeMapDO`): **bản đồ mã** — `originalValue` (giá trị thô ở nguồn) → `codeValue`/`codeName`
  (mã chuẩn). Dùng để quy chuẩn giá trị khi làm sạch/hiển thị.

### 2.2 Phân loại, phân cấp, luật che
`DG_DATA_CATEGORY` (`DgDataCategoryDO`): node phân loại dữ liệu — `catId`/`catCode`, `name`, **`dataLevelId`** (mức
phân cấp), `priority`. Các trường tạm (`@TableField(exist=false)`) `desensitizationRulesFlag`/`desensitizationRulesId`
cho biết node có luật che nào.

`DG_SENSITIVE_LEVEL` (`DgSensitiveLevelDO`): quy tắc phân cấp nhạy cảm — `sensitiveLevel`, `sensitiveRule`
(`1`=che toàn bộ), `startCharLoc`/`endCharLoc` (vị trí ký tự 1-based), `maskCharacter`, `onlineFlag` (`1`=đang áp).

`DG_DESENSITIZE_RULE` (`DgDesensitizeRuleDO`): luật che — **`dataCategoryId`** (gắn theo node phân loại, không gắn
thẳng cột), `applicationScene` (`1` tài sản / `2` truy vấn / `3` dịch vụ), `maskType` (`1` che tầng dưới / `2` che
hiển thị), `replaceRule`, **`replaceContent`** (ký tự thay thế), `intervalList` (nạp từ `DG_DESENSITIZE_INTERVAL`),
`validFlag`.

`DG_DESENSITIZE_INTERVAL` (`DgDesensitizeIntervalDO`): `desensitizeRuleId`, `intervalNo` (thứ tự), `startNum`/`endNum`
(khoảng ký tự 1-based cần che).

`DG_DESENSITIZE_ASSETCOLUMN` (`DgDesensitizeAssetcolumnDO`): **ràng buộc cột ↔ phân loại** — `assetId`,
`assetcolumnId`, **`dataCategoryId`**. Đây là mắt xích nối một cột tài sản vào một node phân loại (và qua đó, vào luật
che của node).

→ Chuỗi khoá: `cột tài sản → DgDesensitizeAssetcolumn.dataCategoryId → DgDesensitizeRule (theo dataCategoryId) →
intervalList`.

---

## 3. Logic che dữ liệu — áp ở đâu, lúc nào (module `da`)

**Mấu chốt: che chạy SAU khi SQL đã execute, trong Java, không phải lúc sinh/biên dịch SQL, không trong SQL.**
Có hai đường áp đang hoạt động và một đường bị bỏ ngỏ.

### 3.1 Đường xem trước tài sản (scene `1`) — `DaAssetController.getPreview`
1. `daAssetService.getColumnData(jsonObject)` chạy **SQL thật** trên nguồn (phân trang, có cache cột qua Redis) và
   trả về `tableData` (dòng thô, chưa che).
2. `dataMaskings(assetId, tableData, userId, "1")` — che theo **khoảng ký tự** của luật `DgDesensitizeRule` (scene 1).
3. **Rồi** `dataMasking(assetId, rows)` — che lần hai theo **mức nhạy cảm** gắn ở cột (`DaAssetColumnDO.sensitiveLevelId`
   → `DaSensitiveLevelDO`). Hai cơ chế chồng nhau trên cùng kết quả.

### 3.2 Đường truy vấn SQL tự do (scene `2`) — `DaDatasourceServiceImpl.executeSqlQuery`
1. Chạy `dbQuery.queryByPage(sqlText, ...)` lấy dòng thô.
2. Lấy tên bảng bằng `sqlText.substring(sqlText.lastIndexOf(".") + 1)` (chỉ ký tự sau dấu chấm cuối) → tìm tài sản
   theo `datasourceId` + `tableName`.
3. Có tài sản → `dataMaskings(assetId, data, userId, "2")` (scene 2). **Không khớp tài sản → trả dòng thô, không che.**

(`DaAssetMartServiceImpl` cũng gọi `dataMasking` cho data mart.)

### 3.3 `dataMaskings(assetId, data, userId, scene)` — che theo khoảng ký tự
- Duyệt từng cột của tài sản (`daAssetColumnMapper.findByAssetId`), dựng `rules: tên_cột(lowercase) → rule|null`:
  lấy `DgDesensitizeAssetcolumn` theo id cột (`getDgDesensitizeAssetcolumnByAid`) → lấy `DgDesensitizeRule` theo
  `dataCategoryId` (`getDgDesensitizeRuleByDataCategoryId`). **Giữ luật chỉ khi** `validFlag` true **và**
  `applicationScene` *chứa* `scene` (`StringUtils.contains`, nên một luật có thể áp nhiều scene) **và** `intervalList`
  không rỗng.
- Với mỗi ô: nếu tên cột **không** nằm trong `rules` → ném lỗi `"查询结果与已登记的资产字段不一致"` (kết quả không khớp
  cột tài sản đã đăng ký) → đây là lý do đường truy vấn chỉ an toàn với *một bảng đã đăng ký*. Nếu có luật và giá trị
  khác null → `desensitizeByInterval2(value, rule.replaceContent, rule.intervalList)`.

### 3.4 Hai thuật toán che khoảng
- `desensitizeByInterval2` (đang dùng): sắp khoảng theo `intervalNo`; mỗi khoảng `[startNum,endNum]` (1-based) bị thay
  bằng **một ký tự** `replaceContent` duy nhất (co ngắn chuỗi, có biến `offset` bù vị trí).
- `desensitizeByInterval` (có nhưng **không được gọi**): thay **từng ký tự** trong khoảng → **giữ nguyên độ dài**.
  Hai cách cho kết quả khác nhau; chỉ cách co-ngắn đang chạy.

### 3.5 `dataMasking(assetId, data)` — che theo mức nhạy cảm
Khớp cột theo tên viết hoa → `DaAssetColumnDO.sensitiveLevelId` → `DaSensitiveLevelDO` (lọc `online_flag=1`). Nếu
`sensitiveRule=="1"` → che toàn bộ; ngược lại che khoảng `[startCharLoc,endCharLoc]` (1-based). Vùng che thay bằng
`maskCharacter` lặp (hỗ trợ nhiều ký tự). Áp cho cả chuỗi lẫn số. Không có luật/mức → trả nguyên.

---

## 4. Trích luật/cấu trúc quan trọng (nguyên văn + dịch)

**Scene & maskType** (`DgDesensitizeRuleDO`, nguyên văn comment đã dịch):
```
applicationScene: 1 = Data Asset  2 = Data Query  3 = Data Service
maskType:         1 = Underlying Mask (che tầng dưới)  2 = Display Mask (che hiển thị)
```
→ *Chưa xác minh* `maskType` làm đổi hành vi thi hành thế nào: các đường che ở `da` chỉ dùng
`intervalList`+`replaceContent`, không đọc `maskType`.

**Cơ chế che thứ hai, độc lập — `@Sensitive` + `DesensitizedType`** (framework, che lúc serialize JSON):
```
USERNAME  : regex giữ ký tự 1, thay ký tự 2 bằng *
ID_CARD   : che 10 số giữa của CMND/CCCD
PHONE     : che 4 số giữa
EMAIL     : chỉ giữ ký tự đầu + phần sau @
BANK_CARD : giữ 4 số cuối
```
`SensitiveJsonSerializer.desensitization()`: `return !loginUser.getUser().isAdmin()` — **admin không bị che**. Đây là
che kiểu cố định cho field quản trị hệ thống, tách rời hoàn toàn cấu hình governance ở `dg`.

---

## 5. Ánh xạ sang Data-Agent

| qData | Data-Agent | Nhận xét |
| --- | --- | --- |
| `DgDesensitizeAssetcolumn` (cột → phân loại → luật che) | Column policy lúc đọc trong `query/scope.py` (`_masked`: `hash`/`partial`/`last4`/`null`), áp khi chép vào DuckDB tạm theo quyền người đọc ([data.md](../../design/data.md) §5.2) | Ta áp **lúc đọc theo quyền**; qData áp **sau truy vấn theo scene**, không theo quyền. Ta phong phú hơn và an toàn hơn. |
| `DgDataCategory.dataLevelId` (phân cấp) + bảng mã | Phân loại PII `libs/pii` + `pii_label` steward xác nhận (data.md §7); classification kiểu OpenMetadata ([openmetadata-ingestion.md](../openmetadata-ingestion.md)) | Mẫu "phân loại ở catalog → phân cấp → policy, người xác nhận" khớp bất biến 3 (LLM đề xuất, người quyết). |
| Che theo khoảng ký tự + `replaceContent` | Biến đổi cột `hash/partial/last4/null` | Ta biểu diễn policy *trong SQL* trước khi đổi tên bảng (data.md §5.4), nên giữ nguyên cả khi phát lại receipt. |
| `DpDataElemCode` + `DpCodeMap` (mã chuẩn, map giá trị gốc→mã) | Glossary/semantic + value index; dịch mã → nhãn hiển thị | Ý đáng lấy: từ điển mã để hiển thị "Nam" thay vì "1" và quy chuẩn giá trị thô. |
| `applicationScene` | — | Ý "policy đổi theo đường đọc" đúng, nhưng ta gắn theo *quyền*, không theo scene cứng. |
| (không có) kiểm quyền trước sinh | Bất biến 13 — `query/scope.py`, role `SET LOCAL ROLE`, RLS | qData **không** kiểm quyền trước che. |
| (không có) nhãn tin cậy / receipt | Bất biến 14 — `qa.answer.trust_code`, biên nhận | qData không có. |

**Đối chiếu quyết định P07 (masked-column-compile-break).** Chủ trương của ta: một cột bị che mà bị tham chiếu trong
metric thì **gãy biên dịch** (fail-closed) thay vì âm thầm che/lộ. qData đi hướng ngược — che **sau** khi chạy, nên
phụ thuộc hoàn toàn vào việc đường gọi có nhớ gọi `dataMaskings` hay không; không có guard lúc biên dịch/sinh SQL.
Đây là minh hoạ *điều ta không được lùi về*: mô hình fail-closed lúc biên dịch mạnh hơn hẳn mô hình che hậu kỳ.

---

## 6. Ba ý nên lấy

1. **Mô hình 3 lớp tách bạch**: Phân loại (node + phân cấp) ─ Luật che (gắn theo *node phân loại*, tái dùng cho nhiều
   cột) ─ Ràng buộc cột↔phân loại. Nó cho phép định nghĩa luật một lần theo mức phân loại rồi gắn hàng loạt cột —
   gọn hơn gắn luật trực tiếp từng cột. Ánh xạ vào catalog + `libs/pii` + policy của ta.
2. **Từ điển mã chuẩn hoá** (`DpDataElemCode` giá trị chuẩn + `DpCodeMap` map giá trị gốc→mã chuẩn), dùng để dịch mã →
   nhãn người-đọc lúc trả kết quả (qData dùng ở MDM). Hữu ích cho glossary/semantic của ta.
3. **Policy đổi theo đường tiêu thụ** (ý của `applicationScene`): cùng cột có thể lộ khác nhau giữa xem-trước, truy-vấn
   và API dịch vụ — nhưng ta nên hiện thực theo *quyền người đọc* thay vì scene tĩnh.

---

## 7. Rủi ro & giới hạn (ghi để không lặp lại)

- **Che hậu kỳ trong Java, không trong SQL, không lúc biên dịch.** Giá trị thật đã rời DB vào bộ nhớ app; bất kỳ
  đường nào quên gọi `dataMaskings`/`dataMasking` là trả dòng thô. Không fail-closed.
- **Phụ thuộc đăng ký tài sản + khớp tên bảng.** Đường truy vấn lấy tên bảng bằng `substring(lastIndexOf("."))` → chỉ
  hợp một-bảng; JOIN, alias, subquery, nhiều bảng sẽ **né được che** (không khớp tài sản → không che).
- **`QuerySensitivityMasker` (xử lý cột có alias, chặn truy vấn nhiều bảng) được khai `@Component` nhưng không nơi nào
  inject/gọi** → thực tế không chạy. (Chỉ chính file nó tham chiếu tên lớp.)
- **Scene `3` (Data Service) chưa cài.** `DsApiServiceImpl.encryptQueryResultList/encryptQueryResultMap` toàn bộ phần
  che bị *comment*, luôn trả dữ liệu nguyên (lời gọi Feign lấy luật che cũng bị comment). API dịch vụ không che.
- **Không theo quyền.** Che của `dg`/`da` gate theo scene, không theo người đọc/RLS; cơ chế `@Sensitive` thì
  **admin bỏ che toàn cục**. Không có kiểm quyền trước sinh (bất biến 13), không nhãn tin cậy (14), không receipt.
- **Che theo vị trí ký tự tuyệt đối** (1-based `startNum`/`endNum`) rất giòn với độ dài thay đổi và chuỗi đa byte;
  `desensitizeByInterval2` còn co ngắn chuỗi (đổi độ dài kết quả).
- **Hai mức DO song song** cho mức nhạy cảm: `DgSensitiveLevel` (module `dg`) và `DaSensitiveLevel` (module `da`, cái
  `dataMasking` dùng) — dễ lệch cấu hình.
- *Chưa xác minh*: luồng ghi `DgDesensitizeAssetcolumn` (UI tạo ràng buộc cột↔phân loại); `maskType` đổi thi hành thế
  nào; consumer runtime của `DpCodeMap` ngoài CRUD/nhập Excel (chỉ thấy `DpDataElemCode` được `MdmModelServiceImpl`
  dùng để dịch mã → tên).

---

## Kết luận

Governance của qData mạnh ở **mô hình metadata** — tách rõ chuẩn dữ liệu / phân loại+phân cấp / luật che, gắn luật
theo *node phân loại* rồi ràng buộc cột, cộng từ điển mã chuẩn hoá — và đây là phần đáng lấy *ý tưởng*. Nhưng **phần
thi hành che thì yếu và là đối chứng ngược**: che chạy sau truy vấn trong Java, phụ thuộc khớp tên bảng một-cách-giòn,
không theo quyền, scene dịch vụ chưa cài, và một thành phần che truy vấn còn chưa được nối. Data-Agent áp policy *lúc
đọc theo quyền*, biểu diễn trong SQL, fail-closed lúc biên dịch (P07), có nhãn tin cậy và receipt — vượt xa ở đúng
những chỗ qData hở. Lấy mô hình phân loại→luật→ràng buộc và từ điển mã; không lấy cách thi hành che. Không đưa
mã/prompt/thương hiệu qData vào sản phẩm (giấy phép).

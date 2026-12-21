# qOntology — Mo hinh doi tuong, quan he, quy tac (Object/Relationship/Rule model)

**Nguon:** qOntology (Jiangsu Qiantong Technology), ban sao cuc bo tai `~/Dev/Projects/qOntology`,
doc ngay 21/12/2026. Backend Java 17 / Spring Boot 3, MyBatis-Plus. Mo-dun doc: `qontology-module-om`
(`qontology-module-om-api` = DTO/interface, `qontology-module-om-biz` = controller/service/DO/enum).

**Giay phep:** Apache-2.0 *kem dieu khoan attribution cua qOntology* (header moi file bat buoc giu logo,
copyright, license notice; thuong mai hoa phai xin giay phep rieng). Chi trich dan **y tuong + thiet ke logic**,
dan ro nguon. **Khong** dua ma, bang SQL, prompt hay thuong hieu qOntology vao san pham.

**Pham vi file da doc (code that):** DO `OmObjectTypeDO`, `OmObjectTypeAttributeDO`, `OmObjectTypeRelationDO`,
`OmDataTypeDO`, `OmEnumTypeDO`, `OmEnumDataDO`, `OmTermDO`, `OmDataRuleDO`, `OmModelAxiomDO`; enum
`DataTypeEnum`, `TypeCategoryEnum`, `OmAiAxiomTypeEnum`, `OmAiDataRuleTypeEnum`, `OmAiCandidateTypeEnum`,
`OmAiModelingStageEnum`, `OmAiAdoptStatusEnum`; service `OmObjectTypeServiceImpl`, `OmModelAxiomServiceImpl`,
`OmDataRuleServiceImpl`, `ConstraintReferenceGuard(Impl)`; controller tuong ung.

---

## 0. Danh gia nhanh (lay / tham chieu / bo)

| Y tuong | Phan xet cho Data-Agent | Ly do |
| --- | --- | --- |
| **Kieu du lieu nghiep vu dung lai** (`OmDataTypeDO`: mot "data element standard" co `dataType` co ban + bo rang buoc `minValue/maxValue`, `minLength/maxLength`, `validationPattern` regex, `earliestTime/latestTime`, `exampleValue`, don vi `unit`, so le `decimalPlaces`) ma nhieu attribute cung tro toi (`businessTypeId` + `businessTypeSource` PROJECT/GLOBAL) | **Lay (y tuong)** | Mo hinh ngu nghia cua ta khai kieu/dinh dang **tung cot mot**; khong co khai niem "chuan kieu du lieu dung lai" cap Data Space/to chuc. Mot "data element" dung chung (vd `tien_VND`: decimal, don vi d, >= 0) giup glossary + dimension/measure nhat quan, va la noi tu nhien gan dinh dang hien thi (DF-27..32). Lay *khai niem*, khong lay bang. |
| **Thuat ngu giau truong** (`OmTermDO`: `stdName`, `enName`, `alias`, `abbr`, `source`, `status`) | **Lay (y tuong)** | Glossary cua ta co term + synonym nhung mo hinh con mong. Them `enName` (ten Anh), `abbr` (viet tat), `source` (nguon dinh nghia) va `alias` tach bach giup planner khop ten tot hon va trich nguon dinh nghia. Nho, hop bat bien 13 (ngu canh loc theo quyen). |
| **Quan he co huong + nghich dao** (`OmObjectTypeRelationDO`: `startTypeId`/`endTypeId`, `reversibleFlag`, `reverseName`) | **Tham chieu** | Quan he cua ta la join vat ly (khoa), huong duoc compiler suy ra. Nhan "ten nghich dao" (vd "thuoc phong ban" <-> "co nhan vien") la nhan *ngon ngu* huu ich cho planner doc 2 chieu; dang xem xet, khong doi mo hinh join. |
| **Cay phan loai doi tuong** (`OmObjectTypeDO.parentId` + `ancestors` path + `color`) | **Tham chieu** | Entity cua ta phang. Cay taxonomy chi co gia tri neu agent suy luan theo lop (subclass); san pham doc-phan tich it can. Giu lam tham chieu cho UI nhom entity, khong dua suy luan lop vao core. |
| **Cong ly OWL cap mo hinh** (`OmModelAxiomDO` + `OmAiAxiomTypeEnum`: `SUBCLASS`, `EQUIVALENT`, `DISJOINT`, `DOMAIN_RANGE`, `PROPERTY_RANGE`) | **Bo / Ngoai pham vi** | Day la suy luan ontology (class disjointness, domain/range cua property). Data-Agent da bo do thi tri thuc va Neo4j (PRODUCT.md §5.2, D16); san pham khong lam reasoner. Khong co loi cho duong tra loi con so. |
| **Quy tac du lieu gan vao attribute** (`OmDataRuleDO` + `OmAiDataRuleTypeEnum`: `REQUIRED/ENUM/RANGE/FORMAT`, `conditionRelation` AND/OR, mang `conditions` co thu tu, `failureMessage`, `level`) | **Tham chieu** | Ta da co `libs/quality_vocab` (not_null/range/unique/in_list/match_regex/custom_sql...) manh hon va chay bang SQL (data.md §8). Diem dang muon: quy tac cua ho gan vao **attribute cua mo hinh ngu nghia**, khong chi vao cot dataset; `failureMessage` + `level` ro cho nguoi dung. Doi chieu khi mo quy tac o cap metric/dimension. |
| **Enum = code list tach ten/gia tri** (`OmEnumTypeDO.enumType` + `OmEnumDataDO`: `enumLabel`/`enumValue`/`enumSort`) voi nguon PROJECT/GLOBAL | **Tham chieu** | Ta xu ly thanh vien chieu qua value-index. Code list co quan tri (label hien thi vs value luu, co thu tu, dung chung toan cuc) hop voi dimension co tap ma chuan (vd ma trang thai). Tham chieu cho DF ve dimension members. |
| **Soan mo hinh co AI nhieu vong + hang doi "candidate" cho nguoi duyet** (`OmAiModelingStageEnum`: 4 vong FOUNDATION/OBJECT/MEMBERS/RULES; `OmAiCandidateTypeEnum` 9 loai; `OmAiAdoptStatusEnum` PENDING/ADOPTED/FAILED) | **Lay (y tuong)** | Dung tinh than bat bien 5 (LLM de xuat, nguoi quyet) va luong `semantic-import` cua ta (quan he/synonym/glossary o `pending_review`). Mau "ung vien tach theo loai + trang thai采纳 + bang chung" la khung tot cho **de xuat mo hinh ngu nghia tu tai lieu**; lay khung trang thai, khong lay prompt. |
| **Rang buoc tham chieu khi xoa phan tu mo hinh** (`ConstraintReferenceGuard`: chan xoa object type/attribute/relation con bi axiom hay data rule tham chieu) | **Lay (y tuong)** | Mo hinh ngu nghia cua ta can guard tuong tu: khong cho retire mot dimension/entity dang bi metric hay verified query tham chieu. Mau guard tham chieu truoc khi xoa la dung, re. |

---

## 1. Kien truc mo-dun

`qontology-module-om` la "lop mo hinh ngu nghia" cua qOntology, chia package theo loai phan tu, deu theo khuon
controller -> serviceImpl -> mapper (MyBatis-Plus) -> DO:

- **`object/`** — `OmObjectType` (lop/thuc the), `OmObjectTypeAttribute` (thuoc tinh).
- **`relation/`** — `OmObjectTypeRelation` (quan he giua hai object type).
- **`dataType/`** — `OmDataType` (chuan kieu du lieu nghiep vu dung lai).
- **`enumeration/`** — `OmEnumType` + `OmEnumData` (danh muc ma).
- **`term/`** — `OmTerm` (thuat ngu/tu dien nghiep vu).
- **`constraint/`** — `OmDataRule` (quy tac chat luong du lieu) + `OmModelAxiom` (cong ly OWL); `ConstraintReferenceGuard`.
- **`omtarget/`** — `OmTarget` (建模目标 = muc tieu mo hinh hoa, neo cac phan tu vao muc dich nghiep vu).
- **`ai/`** — pipeline soan mo hinh co AI: `OmAiStage`, `OmAiTask`, cac `OmAi*` ung vien + bang chung + nhat ky采纳.

**Diem kien truc cot loi:** moi phan tu deu mang `workspaceId` + `versionId`. Mo hinh la **co phien ban theo
project version** (`BasicProjectVersionDO`): toan bo doi tuong/quan he/quy tac thuoc mot phien ban ontology, cho phep
nhanh/so/xuat ban theo phien ban. Day la tuong duong "Data Space + phien ban mo hinh ngu nghia" cua ta, nhung o qOntology
tinh phien ban la *cot cong dan hang nhat* tren moi bang, con ta tach draft/published o cap version cua semantic object.

---

## 2. Mo hinh du lieu (DO chinh)

**`om_object_type` (`OmObjectTypeDO`)** — mot lop/thuc the khai niem:
`name`, `color` (#RRGGBB cho do thi), `description`, `parentId` + `ancestors` (cay cha-con), `orderNum`,
`workspaceId`, `versionId`, `validFlag`/`delFlag` (xoa mem `@TableLogic`). **Khong co** khoa join hay bang vat ly o
day — day thuan la khai niem; viec gan vao du lieu that nam o `qontology-module-app` (xem `data-binding.md`).

**`om_object_type_attribute` (`OmObjectTypeAttributeDO`)** — thuoc tinh cua mot object type:
`code` (duy nhat trong object type, dang dinh danh), `name`, `description`;
`typeCategory` (1 = kieu co ban, 2 = kieu nghiep vu); `basicTypeCode` (0 text, 1 int, 2 decimal, 3 bool, 4 date, 5 enum);
`businessTypeId` + `businessTypeSource` (PROJECT = `om_data_type` cua phien ban, GLOBAL = `basic_data_type`);
va cac truong dinh dang tuy kieu: `unit`, `decimalPlaces`, `format` (ngay), `enumType` + `enumSource`.
=> Attribute o day la **thuoc tinh cap thuc the (instance-level property)**, KHONG phai do do co tong hop; khong co
khai niem grain/aggregation/time-grain.

**`om_object_type_relation` (`OmObjectTypeRelationDO`)** — quan he khai niem:
`name`, `startTypeId` -> `endTypeId`, `reversibleFlag` (0/1), `reverseName` (ten chieu nguoc). Chi la quan he *ngu
nghia*, khong mang khoa noi.

**`om_data_type` (`OmDataTypeDO`)** — chuan kieu du lieu nghiep vu dung lai (data element):
`dataType` (`DataTypeEnum`), `description`, va **bo rang buoc gia tri**: `unit`, `decimalPlaces`/`allPlaces`,
`format`, `enumType`/`enumSource`, `maxLength`/`minLength`, `earliestTime`/`latestTime`, `trueValue`/`falseValue`,
`validationType` + `validationPattern` (regex), `exampleValue`, `minValue`/`maxValue`. Mot `OmDataType` duoc nhieu
attribute o nhieu object type tham chieu -> mot cho khai, nhieu cho dung.

**`om_enum_type` / `om_enum_data`** — danh muc ma: `enumType` (ma dinh vi loai) + danh sach `enumLabel`/`enumValue`/
`enumSort`; co `status`, nguon PROJECT/GLOBAL.

**`om_term` (`OmTermDO`)** — thuat ngu nghiep vu: `stdName` (ten chuan), `enName`, `alias`, `abbr`, `source`,
`description`, `status` (0/1).

**`om_data_rule` (`OmDataRuleDO`)** — quy tac chat luong gan vao attribute: `type` (`OmAiDataRuleTypeEnum`:
`REQUIRED`/`ENUM`/`RANGE`/`FORMAT`), `level`, `conditionRelation` (AND/OR), `conditions` (mang JSON co thu tu),
`failureMessage`.

**`om_model_axiom` (`OmModelAxiomDO`)** — cong ly OWL: `type` (`OmAiAxiomTypeEnum`), lien ket `objectTypeId`,
`otherTypeId`, `relationId`/`relationName`, `domainId`/`rangeId`, `attributeId` + rang buoc kieu gia tri. Day la phan
*reasoner-oriented*, khong phuc vu truy van con so.

---

## 3. Luong / logic chinh

1. **Soan tay:** steward tao object type (cay), them attribute (chon kieu co ban hoac tro toi `om_data_type`),
   noi quan he, khai term/enum, dat data rule + axiom. Moi thao tac rang buoc trong mot `versionId`.
2. **Soan co AI (tu tai lieu):** `OmAiModelingStageEnum` chay 4 vong — (1) muc tieu + thuat ngu + enum, (2) khung
   object type, (3) attribute + quan he, (4) cong ly + quy tac — tren cac "evidence block" cat tu tai lieu. Moi ket qua
   la mot **candidate** (`OmAiCandidateTypeEnum`: target/term/enum_type/enum_data/object/attribute/relation/axiom/
   data_rule) voi bang chung (`OmAiEvidence`/`OmAiDataEvidence`) va trang thai采纳 (`OmAiAdoptStatusEnum`
   PENDING/ADOPTED/FAILED). Nguoi dung duyet tung ung vien de "采纳" vao mo hinh that -> dung tinh than LLM de xuat,
   nguoi quyet.
3. **Guard tham chieu:** `ConstraintReferenceGuard` chan xoa object type/attribute/relation khi con bi axiom hoac
   data rule tham chieu, giu mo hinh nhat quan.
4. **Xoa mem + valid flag:** moi phan tu co `delFlag` (`@TableLogic`) + `validFlag`, cho phep tam vo hieu khong xoa.

---

## 4. Anh xa sang Data-Agent

So sanh truc tiep phan tu qOntology <-> lop ngu nghia cua ta (PRODUCT.md §8 Q1; agent.md §5; data.md §8):

| qOntology | Data-Agent | Nhan xet |
| --- | --- | --- |
| `OmObjectType` (lop, cay, mau) | **entity** | Entity ta phang; qOntology them taxonomy + mau. Chi can neu UI nhom entity; khong can suy luan lop. |
| `OmObjectTypeAttribute` (property cap instance) | **dimension** / cot cua entity | Gan nhau, nhung attribute qOntology KHONG tach vai phan tich (dimension vs measure); khong co tong hop. |
| (khong co) | **measure / metric** (co grain, cach cong theo thoi gian, kiem thu, phien ban) | **qOntology khong co lop metric.** Day la trung tam san pham ta, va la cho ta **vuot xa** qOntology. |
| `OmObjectTypeRelation` (start/end, reversible, reverseName) | **relationship** (join keys, duoc duyet) | Ta manh hon ve join that; muon nhan ten nghich dao cho planner. |
| `OmDataType` (chuan kieu nghiep vu dung lai) | (khong co) kieu cot + quality_vocab tung cot | **Khoang trong cua ta**: khong co "data element standard" dung lai. Ung vien DF-27..32. |
| `OmEnumType`/`OmEnumData` (code list) | thanh vien chieu qua value-index | Ta suy ra tu du lieu; ho quan tri label/value. Doi chieu cho dimension co ma chuan. |
| `OmTerm` (stdName/enName/alias/abbr/source) | **glossary term + synonym** | Mo hinh term ta mong hon; lay them enName/abbr/source. |
| `OmDataRule` (REQUIRED/ENUM/RANGE/FORMAT, gan attribute) | `libs/quality_vocab` (gan cot dataset) | Ta manh hon va chay bang SQL; ho gan vao mo hinh ngu nghia — doi chieu khi mo quy tac cap metric. |
| `OmModelAxiom` (SUBCLASS/DISJOINT/DOMAIN_RANGE...) | (khong co, co chu y) | **Bo**: Data-Agent da bo do thi tri thuc (D16); reasoner khong phuc vu con so. |
| pipeline `OmAi*` candidate + 采纳 | `semantic-import` (pending_review) + bat bien 5 | Cung mau de xuat->duyet; lay khung trang thai + bang chung. |

**Reverse-check (cho §README):** lop mo hinh qOntology **giau hon ve mat khai niem** (taxonomy, chuan kieu du lieu
dung lai, quy tac rang buoc gan vao thuoc tinh, cong ly OWL, quan he 2 chieu co ten), nhung **hoan toan khong co lop
metric/measure co grain va tong hop** — thu la trai tim cua san pham doc-phan tich cua ta. Vay huong lay la: muon
*chuan kieu du lieu dung lai*, *term giau truong*, *quy tac gan vao phan tu ngu nghia*, *khung de xuat->duyet*; bo
reasoner OWL va viec materialize instance.

---

## 5. Rui ro & gioi han

- **Reasoner/axiom keo theo chi phi:** neu lay axiom OWL, phai co engine suy luan + UI kho hieu voi nguoi dung nghiep
  vu; khong hop dinh vi "con so dung co nguon" cua ta. Giu o muc tham chieu.
- **Attribute cap instance de bi nham voi measure:** khi muon "data element standard", can tach ro: chuan kieu la ve
  *dinh dang/mien gia tri*, khong thay the metric (grain + tong hop + kiem thu). Dung de no lam loang lop metric.
- **Phien ban tren moi bang (versionId cot thuong):** mo hinh phien ban cua qOntology dua vao `versionId` tren moi
  row; ta da co OCC + ETag + draft/published rieng, khong nen bat chuoc cot versionId pha vo mo hinh phien ban cua ta.
- **`conditions` la mang JSON tho:** quy tac du lieu cua ho luu dieu kien dang JSON chuoi; ta co `quality_vocab`
  co kieu + sqlglot an toan hon, khong lui ve JSON tho.

## Ket luan

qOntology la mot mo hinh **ontology khai niem** day du (lop, thuoc tinh co kieu chuan hoa, quan he 2 chieu, enum/term
co quan tri, quy tac + cong ly, soan co AI theo vong voi hang doi duyet). So voi lop ngu nghia metric-centric cua ta,
no **giau hon ve khai niem va quy tac**, nhung **thieu han lop metric co grain/tong hop** — chinh la cho ta dang manh.
Ba thu dang lay ngay: (1) **chuan kieu du lieu nghiep vu dung lai** (`OmDataType`) cho DF-27..32, (2) **term giau
truong** (enName/alias/abbr/source) bo sung glossary, (3) **khung de xuat->duyet co bang chung** (`OmAi*` candidate +
采纳) cho luong import mo hinh tu tai lieu. Bo axiom OWL va viec materialize instance.

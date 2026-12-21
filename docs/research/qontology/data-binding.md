# qOntology — Rang buoc doi tuong nghiep vu voi du lieu that (Data binding)

**Nguon:** qOntology (Jiangsu Qiantong Technology), ban sao cuc bo tai `~/Dev/Projects/qOntology`,
doc ngay 21/12/2026. Mo-dun doc: `qontology-module-app` (`qontology-module-app-biz`:
controller/service/DO), `qontology-module-om/.../api/export`.

**Giay phep:** Apache-2.0 kem dieu khoan attribution cua qOntology (giu logo/copyright/notice moi file).
Chi trich dan y tuong + thiet ke logic, dan ro nguon; khong dua ma/SQL/prompt/thuong hieu vao san pham.

**Pham vi file da doc (code that):** DO `AppStructTaskDO`, `AppSchemaMappingDO`, `AppAttributeMappingDO`,
`AppRelationMappingDO`, `AppUnstructTaskDO`, `AppEventDO`, `AppEventEntityDO`; service
`AppExtractionModelService`, `ExtractionSchemaCompactor`, `AppNeo4jService`, `AppGraphService`; enum
`AppReleaseStatus`, `AppTaskStatus`, `AppTaskUpdateType`, `AppTaskConcurrent`; interface
`OntologyExportApi` (export OWL/Turtle).

---

## 0. Danh gia nhanh (lay / tham chieu / bo)

| Y tuong | Phan xet cho Data-Agent | Ly do |
| --- | --- | --- |
| **Vat chat hoa instance vao Neo4j** (`AppStructTask` -> `AppGraphService`/`AppNeo4jService` ghi node/edge tu bang nguon) | **Bo / Ngoai pham vi** | Data-Agent truy van **tai cho** (bat bien 15), raw bat bien (bat bien 2), va da **bo Neo4j + do thi tri thuc** (D16, PRODUCT.md §5.2). Sao chep toan bo du lieu thanh graph la dung dieu ta co y khong lam. |
| **Mo hinh anh xa khai bao: bang->entity, cot->attribute, cot->quan he** (`AppSchemaMappingDO`: `tableName` + `entityNameField` + `entityTimeField` + `primaryKey`; `AppAttributeMappingDO`: `fieldName` -> `attributeId`; `AppRelationMappingDO`: `fieldName` -> `relation`/`relationTable`/`relationField`) | **Lay (y tuong)** | Day la **binding ngu nghia -> vat ly dang khai bao, review duoc** — thu ta can ro hon de noi entity/dimension/measure voi bang/cot that. Mau 3 bang anh xa (schema/attribute/relation) tach bach, co `tableComment`/`fieldComment` de nguoi doi chieu, rat sach. Lay *mo hinh anh xa*, khong lay buoc ghi graph. |
| **Tach "task co cau truc" vs "task phi cau truc"** (`AppStructTask` tu datasource; `AppUnstructTask` tu tai lieu + file TTL) | **Tham chieu** | Trung ranh gioi worker-ingest (co cau truc) vs worker-document (tai lieu) cua ta. Khang dinh thiet ke tach lam hai duong la pho bien. |
| **Vong doi publish cho binding** (`publishStatus` + `publishTime`/`publisherId` + `AppReleaseStatus`; `updateType`/`updateFrequency`/`schedulingStatus` cho lam moi dinh ky) | **Tham chieu** | Binding co trang thai draft -> published + lich lam moi, giong vong doi dataset/semantic co phien ban (data.md §4.2) va lich cua ta. Doi chieu khi thiet ke man "binding mo hinh ngu nghia vao bang". |
| **Trich xuat tri thuc tu tai lieu bang chinh ontology lam schema** (`AppExtractionModelService.extract(ttl, segment)`: nen ontology thanh schema goi `ExtractionSchemaCompactor`, roi LLM trich instance JSON theo schema do) | **Tham chieu (co dieu kien)** | Y "dung mo hinh ngu nghia lam khung trich xuat co kiem soat" hay. NHUNG ket qua la **instance thuc the tu van ban** -> mau thuan bat bien 3 (du lieu co cau truc khong di chunk/embedding; so trong tai lieu doc bang SQL tren `document.table_cell`). Voi ta tai lieu la **bang chung + trich dan**, khong thanh node graph. Lay y "schema-guided extraction" cho tac vu khac (vd rut field co kiem), khong lay duong tai lieu->entity. |
| **Export ontology ra OWL / Turtle** (`OntologyExportApi.exportOwl/exportTurtle`) lam dinh dang trao doi | **Tham chieu** | Ta da co `semantic-export`/`import` dang YAML hinh MetricFlow (CLAUDE.md). OWL/TTL la chuan lien thong ontology; chi can neu phai trao doi voi he thong ontology ngoai — hien chua. Giu lam tham chieu. |
| **Su kien gan vao thuc the** (`AppEventDO` + `AppEventEntityDO`: su kien co `occurTime`/`occurPlace`, noi nhieu entity) | **Bo / Ngoai pham vi** | La khai niem do thi su kien (event-centric graph), khong hop san pham doc-phan tich metric. |
| **`entityTimeField` + `entityNameField` tren schema mapping** (chi ro cot nao la nhan hien thi va cot nao la moc thoi gian cua thuc the) | **Lay (y tuong)** | Khi binding entity vao bang, viec khai ro "cot ten/nhan" va "cot thoi gian hieu luc" la metadata nhe ma huu ich cho point-in-time (bat bien 9, `available_at`) va cho hien thi thanh vien. Nho, dung huong ta. |

---

## 1. Kien truc mo-dun

`qontology-module-app` la lop bien mot phien ban ontology (tu `qontology-module-om`) thanh **du lieu that co the truy
van**, chia hai duong:

- **Co cau truc (`appStructTask`, `appSchemaMapping`, `appAttributeMapping`, `appRelationMapping`):** chon mot
  datasource, anh xa bang -> object type, cot -> attribute, cot (khoa ngoai) -> quan he, roi publish de nap/dong bo
  instance vao do thi (`AppGraphService` -> `AppNeo4jService`), co lich lam moi.
- **Phi cau truc (`appUnstructTask`, `appUnstructTaskText`, `appUnstructTaskDocRel`):** nhan tai lieu, dung ontology
  (xuat TTL) lam schema, `AppExtractionModelService` goi LLM trich instance theo schema, nap vao do thi.
- **Lien thong:** `OntologyExportApi` xuat mo hinh ra OWL/Turtle.

**Diem kien truc cot loi:** qOntology **sao chep/materialize** du lieu nguon thanh mot do thi tri thuc (Neo4j) roi
hoi tren do thi do. Day chinh la ranh gioi Data-Agent co y **khong buoc qua**: ta truy van tai cho tren nguon, khong
dung ra mot ban sao graph thu hai.

---

## 2. Mo hinh du lieu (DO chinh)

**`AppStructTaskDO`** — mot binding co cau truc: `projectId`/`projectVersionId` (ontology nao), `datasourceId`/
`datasourceName`, `status`, `publishStatus`/`publishTime`/`publisherId`, `updateType` (`AppTaskUpdateType`),
`updateFrequency`, `schedulingStatus`, `lastExecuteTime`/`executeDuration`, `responsibleUserId`.

**`AppSchemaMappingDO`** — anh xa bang -> thuc the: `tableName`/`tableComment`, `entityNameField` (cot lam nhan
thuc the), `entityTimeField` (cot thoi gian), `lastDateTime` (moc dong bo tang dan), `primaryKey`, `schemaId`/
`schemaName`.

**`AppAttributeMappingDO`** — anh xa cot -> attribute: `tableName`, `fieldName`/`fieldComment` -> `attributeId`/
`attributeName`.

**`AppRelationMappingDO`** — anh xa cot -> quan he: `fieldName` (khoa ngoai) -> `relation`, `relationTable`/
`relationTableName`, `relationField`, `relationNameField` (cot lam nhan ben kia).

**`AppUnstructTaskDO`** — binding phi cau truc: `ttlFileName`/`ttlFilePath` (ontology xuat TTL lam schema trich
xuat), `status`, `publishStatus`, `lastExecuteTime`.

**`AppEventDO` + `AppEventEntityDO`** — su kien (`type`, `occurTime`, `occurPlace`) noi nhieu thuc the (`entityId`).

---

## 3. Luong / logic chinh

1. **Binding co cau truc:** chon datasource -> `AppSchemaMapping` khai bang nao la object type nao (kem cot ten + cot
   thoi gian + khoa chinh) -> `AppAttributeMapping` noi cot voi attribute -> `AppRelationMapping` noi khoa ngoai voi
   quan he. Publish (`publishStatus`) -> `AppGraphService` doc nguon va ghi node/edge vao Neo4j; `updateType` +
   `updateFrequency` dieu khien lam moi (toan bo hoac tang dan theo `lastDateTime`).
2. **Binding phi cau truc:** xuat ontology phien ban ra TTL -> `ExtractionSchemaCompactor` nen schema -> voi tung
   doan van ban, `AppExtractionModelService.extract` goi LLM tra JSON instance dung schema -> nap vao do thi, luu
   lien ket tai lieu (`appUnstructTaskDocRel`) de truy nguon.
3. **Export:** `OntologyExportApi` xuat OWL/Turtle cho lien thong.

---

## 4. Anh xa sang Data-Agent

| qOntology (app) | Data-Agent | Nhan xet |
| --- | --- | --- |
| `AppStructTask` (binding ontology version -> datasource) | nguon + `catalog` + binding semantic -> bang/cot | Ta co nguon/catalog, nhung binding entity/dimension/measure -> bang/cot that con ngam; mo hinh khai bao cua ho ro hon. |
| `AppSchemaMapping` (bang -> entity, + cot ten/thoi gian/khoa) | binding entity -> dataset (ten vat ly + view, data.md §4.1) | Lay y: khai ro cot-nhan, cot-thoi-gian, khoa khi noi entity vao bang. |
| `AppAttributeMapping` (cot -> attribute) | binding dimension/cot -> cot vat ly | Mau anh xa review duoc; ta nen co bang anh xa tuong minh thay vi suy tu ten. |
| `AppRelationMapping` (khoa ngoai -> quan he) | **relationship** (join keys, duyet) | Ta da co join that + duyet; ho khai thu cong. Ngang nhau, ta an toan hon nho duyet. |
| `AppGraphService` -> Neo4j (materialize instance) | **truy van tai cho** (query/executor, bat bien 15) | **Bo**: ta khong dung graph thu hai; D16 bo Neo4j. |
| `AppUnstructTask` + `AppExtractionModelService` (tai lieu -> instance) | worker-document: tai lieu = bang chung, so doc bang SQL tren `document.table_cell` (bat bien 3) | **Tham chieu**: lay y schema-guided extraction cho rut field co kiem, khong lay tai lieu->entity graph. |
| `OntologyExportApi` (OWL/TTL) | `semantic-export`/`import` (YAML MetricFlow) | Tuong duong o vai "dinh dang trao doi mo hinh". |

**Diem ta dang vuot truoc:** truy van tai cho + raw bat bien + point-in-time (`as_of`/`available_at`) + receipt
niem phong + RLS/CLS theo danh tinh nguoi hoi (bat bien 2, 9, 13, 14). qOntology materialize ra graph lam **mat**
tinh point-in-time va provenance tung dong — ho khong co receipt/trust tren con so. Day la cho thiet ke cua ta ro
rang **an toan hon** cho du lieu doanh nghiep.

---

## 5. Rui ro & gioi han

- **Materialize = ban sao lech:** ghi instance vao Neo4j tao ban sao co the lech voi nguon, kho point-in-time; ta
  khong lay. Neu tuong lai can "entity resolution" thi van phai giu nguyen tac truy van tai cho.
- **Tai lieu -> entity pha bat bien 3:** trich instance tu van ban roi coi la du lieu truy van duoc se tron du lieu
  suy dien tu LLM vao con so — dung voi dinh vi "con so co nguon" cua ta. Chi lay y schema-guided *co kiem*, va ket
  qua phai o dang de xuat cho nguoi duyet, khong tu thanh su that.
- **Binding thu cong khong co kiem tinh:** anh xa cua ho khong co buoc validate join/khoa tu dong; neu lay mo hinh
  anh xa, can gan kiem tinh (kieu khop, khoa ton tai) nhu cach ta kiem ke hoach (bat bien 17).

## Ket luan

`qontology-module-app` cho mot **mo hinh anh xa ngu nghia -> vat ly dang khai bao, review duoc** (bang->entity voi
cot-nhan/cot-thoi-gian/khoa, cot->attribute, khoa-ngoai->quan he) dang gia tri de muon: ta nen co bang anh xa tuong
minh thay vi suy tu ten/chu thich. Nhung co che thuc thi cua ho — **materialize instance vao Neo4j** va **trich entity
tu tai lieu** — la hai thu Data-Agent da co y khong lam (truy van tai cho, raw bat bien, bo do thi tri thuc, tai lieu
la bang chung). Lay: mo hinh 3 bang anh xa + metadata cot-nhan/cot-thoi-gian; tham chieu: schema-guided extraction co
kiem va export OWL/TTL; bo: duong graph/instance.

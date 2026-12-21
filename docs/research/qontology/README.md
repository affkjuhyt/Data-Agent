# qOntology — Ghi chu tham chieu (y tuong + thiet ke, khong lay ma)

**Nguon:** qOntology (Jiangsu Qiantong Technology), nen tang ky thuat ontology cho quan tri ngu nghia nghiep vu va
tich hop du lieu. Java 17 / Spring Boot 3, Vue 3. Ban sao cuc bo `~/Dev/Projects/qOntology`, doc ngay 21/12/2026.

**Giay phep:** Apache-2.0 **kem dieu khoan attribution cua qOntology** (header moi file bat buoc giu logo, copyright,
license notice; go bo/che phai xin giay phep thuong mai rieng tu Jiangsu Qiantong). Phan **ma chuc nang** la Apache-2.0
nen trich dan y tuong/thiet ke trong ghi chu noi bo (dan ro nguon) la hop le. **Cam** dua ma, bang SQL, prompt hay
thuong hieu qOntology vao san pham. Day la **tham chieu y tuong + logic thiet ke**, khong co gi thanh ma san pham.

**Ba ghi chu nang luc:**
- [`object-model-and-rules.md`](object-model-and-rules.md) — object type, attribute, relation, data type, enum, term,
  data rule, model axiom; soan mo hinh co AI + duyet.
- [`data-binding.md`](data-binding.md) — anh xa ontology vao du lieu that (bang->entity, cot->attribute, khoa->quan
  he), materialize Neo4j, trich xuat tai lieu, export OWL/TTL.
- [`ontology-driven-qa-and-mcp.md`](ontology-driven-qa-and-mcp.md) — router y dinh, double recall, NL->Cypher, model
  market, tai su dung (khong co MCP).

---

## Ma tran nang luc

| File | Nang luc qOntology | Module doc |
| --- | --- | --- |
| `OmObjectTypeDO`, `OmObjectTypeAttributeDO` | Lop/thuc the khai niem co cay taxonomy + mau; thuoc tinh co kieu chuan hoa (co ban / nghiep vu, PROJECT/GLOBAL) | `qontology-module-om/object` |
| `OmObjectTypeRelationDO` | Quan he khai niem co huong, nghich dao duoc, co ten chieu nguoc | `qontology-module-om/relation` |
| `OmDataTypeDO` (`DataTypeEnum`) | **Chuan kieu du lieu nghiep vu dung lai** (data element) voi mien gia tri, regex, don vi, so le, vi du | `qontology-module-om/dataType` |
| `OmEnumTypeDO`, `OmEnumDataDO` | Danh muc ma (label/value/sort) co quan tri, nguon PROJECT/GLOBAL | `qontology-module-om/enumeration` |
| `OmTermDO` | Thuat ngu giau truong: stdName, enName, alias, abbr, source | `qontology-module-om/term` |
| `OmDataRuleDO` (`OmAiDataRuleTypeEnum`) | Quy tac chat luong (REQUIRED/ENUM/RANGE/FORMAT) gan vao attribute, AND/OR, failureMessage, level | `qontology-module-om/constraint` |
| `OmModelAxiomDO` (`OmAiAxiomTypeEnum`) | Cong ly OWL: SUBCLASS/EQUIVALENT/DISJOINT/DOMAIN_RANGE/PROPERTY_RANGE | `qontology-module-om/constraint` |
| `OmAiModelingStageEnum`, `OmAiCandidateTypeEnum`, `OmAiAdoptStatusEnum` | Soan mo hinh co AI 4 vong -> ung vien theo loai + bang chung -> hang doi "采纳" cho nguoi duyet | `qontology-module-om/ai` |
| `ConstraintReferenceGuard` | Chan xoa phan tu mo hinh con bi axiom/data rule tham chieu | `qontology-module-om/constraint` |
| `AppStructTaskDO`, `AppSchemaMappingDO`, `AppAttributeMappingDO`, `AppRelationMappingDO` | **Anh xa khai bao** bang->entity (cot ten/thoi gian/khoa), cot->attribute, khoa ngoai->quan he; vong doi publish + lich lam moi | `qontology-module-app` |
| `AppUnstructTaskDO`, `AppExtractionModelService` | Trich instance tu tai lieu, dung ontology (TTL) lam schema trich xuat | `qontology-module-app` |
| `AppGraphService`, `AppNeo4jService` | Materialize instance vao do thi Neo4j | `qontology-module-app` |
| `OntologyExportApi` | Export mo hinh ra OWL / Turtle (dinh dang lien thong) | `qontology-module-om/api/export` |
| `OmQaIntentRouter` | Router y dinh co kieu (12 Route) + duong tat regex catalog tat dinh | `qontology-module-om/qa` |
| `OmOntologyQaServiceImpl` | Pipeline hoi dap streaming theo stage (intent -> recall -> query -> answer) | `qontology-module-om/qa` |
| `OmQaRetriever` | Double recall: vector (versionScope + targetScope) + keo cau truc | `qontology-module-om/qa` |
| `OmQaCypherService`, `OmQaGraphExecutor` | NL -> Cypher -> chay Neo4j | `qontology-module-om/qa` |
| `OmQaVectorReindexService`, `OmVectorIndexListener` | Reindex mo hinh khi doi; guard index-ready theo embedding model | `qontology-module-om/qa` |
| `IAiModelApiService`, `AiSystemModelConfigDO` | Model market: model theo vai + tham so retrieval runtime (topK, minScore, intent temp) | `qontology-module-ai` |

---

## Doan reverse-check (noi qOntology giau hon / noi ta da du hoac tot hon)

qOntology la mot **lop mo hinh ontology khai niem** day du hon lop ngu nghia metric-centric cua ta o vai mat: no co
**cay taxonomy lop**, **chuan kieu du lieu nghiep vu dung lai** (`OmDataType` — mot cho khai mien gia tri/regex/don
vi, nhieu attribute dung), **thuat ngu giau truong** (enName/alias/abbr/source), **quy tac chat luong gan thang vao
thuoc tinh ngu nghia** (khong chi vao cot dataset), **cong ly OWL** (subclass/disjoint/domain-range), va mot **quan he
2 chieu co ten nghich dao**. No cung co **khung soan mo hinh co AI nhieu vong voi hang doi ung vien + duyet** rat gon.

Nhung o trai tim san pham doc-phan tich cua ta thi qOntology **thieu han**: **khong co lop metric/measure co grain,
cach cong theo thoi gian, kiem thu va phien ban** — `attribute` cua ho la thuoc tinh cap instance, khong tong hop
duoc. Va duong tra loi cua ho (NL->Cypher tren Neo4j tu instance da materialize) **khong co nhan tin cay, khong
receipt niem phong, khong point-in-time, khong RLS/CLS theo nguoi hoi** — trong khi moi cau tra loi cua ta mang nhan
tin cay yeu nhat + receipt (truy van/phien ban/hash) + trich dan + quyen truoc khi sinh (bat bien 6, 9, 13, 14). Ta
cung **truy van tai cho** (bat bien 15) va da **bo do thi tri thuc/Neo4j** (D16), con qOntology sao chep du lieu thanh
graph thu hai — lam mat point-in-time va provenance tung dong. Ve lien thong, ta da co **`POST /mcp` + `/v1` hang nhat**
(bat bien 1), qOntology **khong co MCP** (chi REST admin + OWL/TTL export).

Tom lai: muon tu qOntology o mat **mo hinh hoa khai niem va quan tri ngu nghia** (kieu du lieu dung lai, term, quy
tac, khung de xuat->duyet); giu nguyen huong o mat **metric co grain + truy van tai cho co trust/receipt/point-in-time
/RLS + MCP** — day la noi ta da di truoc, khong doi.

---

## Top ung vien ap dung (idea -> cho anh xa -> quy mo)

1. **Chuan kieu du lieu nghiep vu dung lai (`OmDataType`)** -> mot "data element" cap Data Space/to chuc (vd
   `tien_VND` = decimal, don vi d, >= 0, 0 so le) ma nhieu dimension/measure/glossary tro toi, lam noi tap trung dinh
   dang hien thi + mien gia tri. Anh xa: bo sung vao lop ngu nghia (gan DF-27..32), lam nen cho hien thi va kiem.
   Quy mo: **vua** (bang moi + tham chieu tu dimension/measure + UI khai + export YAML).

2. **Duong tat catalog tat dinh cho cau hoi metadata** (`OmQaIntentRouter.catalogRoute` + `OmQaCatalog`) -> trong
   router (D36), nhan dang cau "co nhung chi so/bang/Data Space nao" va tra bang truy van catalog tat dinh, khong ton
   luot LLM. Anh xa: them nhanh/ tool catalog vao router + planner context. Quy mo: **nho-vua** (phan loai nhe + tra
   catalog; tranh regex cung).

3. **Guard index-ready theo embedding model** (`OmQaVectorReindexService.isDefaultEmbeddingIndexReady`) -> tu choi
   ro (thay vi tra am tham sai) khi vector index chua rebuild dung embedding model hien tai. Anh xa: them kiem tra vao
   duong retrieval/corpus cua worker-agent. Quy mo: **nho** (co/guard + ma loi + reindex khi doi model).

4. **Term glossary giau truong** (`OmTermDO`: enName/alias/abbr/source) -> mo rong glossary cua planner (agent.md §5)
   voi ten Anh, viet tat, nguon dinh nghia, alias tach bach de khop ten tot hon va trich nguon. Anh xa: them cot/truong
   vao glossary + synonym. Quy mo: **nho-vua**.

5. **Mo hinh anh xa ngu nghia -> vat ly dang khai bao** (`AppSchemaMapping`/`AppAttributeMapping`/`AppRelationMapping`
   voi cot-nhan/cot-thoi-gian/khoa) -> bang anh xa tuong minh noi entity/dimension/measure voi bang/cot that, review
   duoc, thay vi suy tu ten; gan kiem tinh (kieu khop, khoa ton tai) nhu kiem ke hoach (bat bien 17). Anh xa: lop binding
   semantic -> dataset (data.md §4). Quy mo: **vua** (mo hinh + kiem + UI). *Khong lay* buoc materialize Neo4j.

**Phan xet mot dong ve khoang trong lon nhat:** qOntology **khong he co lop metric/measure co grain va tong hop** —
cho ta manh nhat — nhung no lo ra rang lop ngu nghia cua ta **thieu "chuan kieu du lieu nghiep vu dung lai"
(`OmDataType`)**: mot cho khai mien gia tri/dinh dang/don vi dung chung ma dimension, measure va glossary deu tham
chieu, de bao dam nhat quan va hien thi dung.

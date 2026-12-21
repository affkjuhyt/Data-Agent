# qOntology — Hoi dap dua tren ontology va tai su dung (Ontology-driven Q&A, export/API)

**Nguon:** qOntology (Jiangsu Qiantong Technology), ban sao cuc bo tai `~/Dev/Projects/qOntology`,
doc ngay 21/12/2026. Mo-dun doc: `qontology-module-om/.../service/qa`, controller `OmOntologyQaController`,
`qontology-module-ai` (model market), `OntologyExportApi`.

**Giay phep:** Apache-2.0 kem dieu khoan attribution cua qOntology (giu logo/copyright/notice moi file).
Chi trich dan y tuong + thiet ke logic; khong dua ma/prompt/thuong hieu vao san pham.

**Pham vi file da doc (code that):** `OmQaIntentRouter` (enum `Route`, regex catalog), `OmOntologyQaServiceImpl`
(pipeline streaming), `OmQaSemantic`, `OmQaRetriever` (double recall), `OmQaCypherService`/`OmQaGeneratedQuery`/
`OmQaGraphExecutor`, `OmQaCatalog`, `OmQaVectorReindexService` + `OmVectorIndexListener`, DO `OmQaSessionDO`/
`OmQaMessageDO`; `IAiModelApiService` (model market); `OntologyExportApi`. **Luu y: khong co MCP** trong ma (grep
`mcp`/`modelcontextprotocol` khong co ket qua ngoai `Server.java` ha tang) — tai su dung la qua REST controller +
export OWL/TTL.

---

## 0. Danh gia nhanh (lay / tham chieu / bo)

| Y tuong | Phan xet cho Data-Agent | Ly do |
| --- | --- | --- |
| **Router y dinh co kieu + duong tat tat dinh cho cau hoi metadata** (`OmQaIntentRouter`: enum `Route` 12 gia tri; `catalogRoute()` dung regex khop nguyen cau de tra loi "co nhung object type nao" KHONG goi LLM, chi `OmQaCatalog` doc DB) | **Lay (y tuong)** | Cau hoi ve *chinh mo hinh* ("co nhung chi so nao", "Data Space nay gom bang gi") nen tra bang truy van tat dinh, re va chinh xac, khong ton luot LLM. Router cua ta (D36: agent quyet route) co the them mot **duong tat catalog tat dinh** cho cau hoi metadata/chi so. Nho, hop bat bien 11 (khong goi LLM cho moi viec). |
| **Guard "chi so index phai san sang theo dung embedding model hien tai" truoc khi tra loi** (`OmQaVectorReindexService.isRebuilding()` + `isDefaultEmbeddingIndexReady()`; `OmVectorIndexListener` reindex khi mo hinh doi) | **Lay (y tuong)** | Khi doi embedding model, index cu khong con khop; tra loi tren index lech la sai am tham. Chan ro ("index chua rebuild, thu lai") la ky luat tot cho corpus/retrieval cua ta. Lay guard, khong lay ma. |
| **Pipeline hoi dap streaming theo "stage" co trang thai + payload** (`OmOntologyQaServiceImpl`: intent -> xac dinh version -> trich semantic -> double recall -> sinh+chay query -> tra loi; moi buoc emit `OmQaExecutionStepVO` running/completed kem du lieu) | **Tham chieu** | Giong stream agent + chip ke hoach cua ta, nhung UX "tung buoc hien trang thai + bang chung buoc do" sach. Doi chieu cho UI phien phan tich / agent stream (F3/F4). |
| **Double recall: vector + keo cau truc, roi gop** (`OmQaRetriever`: search vector theo `versionScope` va `targetScope`, song song keo object type/relation/target tu DB, gop thanh `OmQaContext`) | **Tham chieu** | Trung tinh than `corpus.load_corpus` + value-index + glossary cua ta (agent.md §5.2). Khang dinh "recall lai = vector + cau truc" la mau tot; ta da lam tuong tu, khong can doi. |
| **Sinh NL -> Cypher roi chay tren Neo4j** (`OmQaCypherService` -> `OmQaGraphExecutor`) | **Bo** | Ta sinh NL -> SQL chay tai cho, co sql_guard, bo phieu, receipt, trust. Cypher + Neo4j khong hop (D16). Hon nua ho **khong co nhan tin cay / receipt / point-in-time** tren ket qua — cho ta vuot xa. |
| **Luu hoi thoai server-side** (`OmQaSessionDO`/`OmQaMessageDO`; `resolveSessionAndSaveQuestion`) | **Tham chieu** | Ta da co (bat bien 8: hoi thoai luu o server). Ngang nhau. |
| **Model market: cau hinh nhieu model/nha cung cap + chon model theo vai (chat/embedding/intent)** (`qontology-module-ai`: `AiModelDO`, `IAiModelApiService.getDefaultChatModelRef/getDefaultEmbeddingModelRef`, `getSystemModelConfig` co `intentTemperature`/`intentMaxTokens`/`directTopK`/`targetTopK`/`searchMinScore`) | **Tham chieu** | Trung LiteLLM role models cua ta (`LLM_ROLE_MODELS`, deploy/docker/litellm). Diem dang muon: tham so retrieval (topK, minScore, intent temp) nam trong `systemModelConfig` runtime, chinh duoc khong deploy lai — giong runtime model_config ta dang lam. |
| **Tai su dung qua MCP / SDK** | **Khong co de lay** | qOntology **khong co MCP**; tai su dung chi qua REST admin controller + export OWL/TTL. Nguoc lai, ta da co `POST /mcp` + `/v1` la cong dan hang nhat (bat bien 1) — **ta dang di truoc**. |

---

## 1. Kien truc mo-dun

Hoi dap nam trong `qontology-module-om/service/qa`, goi model qua `qontology-module-ai`:

- **Router** (`OmQaIntentRouter`): hai tang — (a) `catalogRoute()` regex khop nguyen cau cho cau hoi "liet ke/dem"
  ve chinh mo hinh (object type, quan he, term, enum, data type, target, semantic asset), tra loi tat dinh qua
  `OmQaCatalog`; (b) neu khong khop, goi LLM phan loai y dinh (prompt `qa/intent-classification.md` kem danh sach ten
  object type) thanh mot `Route`.
- **Pipeline hoi dap** (`OmOntologyQaServiceImpl.ask` tra `Flux` streaming): cac buoc emit trang thai.
- **Retrieval** (`OmQaSemantic` trich concept/mention; `OmQaRetriever` double recall; `OmQaContext` gop).
- **Sinh truy van** (`OmQaCypherService` NL->Cypher; `OmQaGraphExecutor` chay Neo4j) cho route can do thi.
- **Catalog tat dinh** (`OmQaCatalog`) cho route metadata.
- **Index** (`OmQaVectorReindexService` + `OmVectorIndexListener`): dong bo mo hinh vao vector store khi thay doi;
  guard san sang theo embedding model.
- **Phien** (`OmQaSessionDO`/`OmQaMessageDO`).

**Diem kien truc cot loi:** route quyet dinh cau hoi la ve **luoc do ontology** (`KNOWLEDGE_QA`/catalog), ve
**instance** (`INSTANCE_QUERY` -> Neo4j), hay **lai** (`HYBRID_QA`). `Route.needsGraph()` chi bat duong do thi cho 2
route cuoi. Day la "phan loai truoc, chi tra chi phi dat khi can" — co y nghia tham chieu cho router cua ta.

---

## 2. Mo hinh du lieu (DO chinh)

**`OmQaSessionDO`** — phien hoi dap: gan user/workspace/project/version, tao khi cau hoi dau.

**`OmQaMessageDO`** — tung luot hoi/dap, luu cau hoi + cau tra loi + co the ca buoc thuc thi.

**`AiModelDO` / `AiSystemModelConfigDO`** (module ai) — model market: moi model co nha cung cap (`AiPlatformEnum`),
loai (`AiModelTypeEnum`: chat/embedding...), api key; `systemModelConfig` giu tham so runtime (model mac dinh moi vai,
`intentTemperature`, `intentMaxTokens`, `directTopK`, `targetTopK`, `searchMinScore`, `intentObjectTypeLimit`).

**`OmQaExecutionStepVO` / `OmQaStreamEventVO` / `OmQaSourceRespVO`** — hinh dang su kien stream: moi buoc co id,
trang thai (running/completed), thong diep, payload (semantic/context); nguon tra kem.

---

## 3. Luong / logic chinh

1. **Intent:** thu `catalogRoute()` (regex, khong LLM). Trung -> tra catalog tat dinh. Khong trung -> LLM phan loai
   thanh `Route` (co kem danh sach ten object type de mo hinh bam ngu canh).
2. **General chat:** neu `GENERAL_CHAT` -> tra loi hoi thoai thuong, ket thuc.
3. **Catalog:** neu route la danh muc (OBJECT_TYPES, RELATION_TYPES, TERMS, ...) -> `OmQaCatalog` doc DB tra danh
   sach, khong LLM.
4. **KNOWLEDGE/INSTANCE/HYBRID:** kiem index san sang theo embedding model (loi 601 neu dang rebuild) -> trich
   semantic (concept/mention) -> **double recall** (vector theo `versionScope` + `targetScope`, song song keo object
   type/relation/target tu DB) -> neu `needsGraph()`: sinh Cypher + chay Neo4j -> tong hop cau tra loi streaming +
   nguon + cac buoc.
5. **Luu phien:** `resolveSessionAndSaveQuestion` luu cau hoi; ket qua ghi vao message.

---

## 4. Anh xa sang Data-Agent

| qOntology (QA) | Data-Agent | Nhan xet |
| --- | --- | --- |
| `OmQaIntentRouter` (enum Route + regex catalog) | `worker_agent/.../router.py` (D34 governed-first -> D36 agent quyet route) | Lay duong tat **catalog tat dinh** cho cau hoi metadata/chi so (re, dung, khong ton luot). |
| `OmQaCatalog` (tra danh sach object type/term... khong LLM) | `<catalog>` chi so + Data Space trong prompt planner (agent.md §5.1) | Ta da co catalog cho planner; them mot **endpoint/tool tra catalog truc tiep** cho cau "co nhung chi so/bang nao". |
| `OmQaRetriever` double recall (vector + cau truc) | `agentic/corpus.load_corpus` + value-index + glossary (agent.md §5.2) | Ngang nhau; khang dinh mau recall vector + cau truc la dung. |
| `OmQaCypherService` NL->Cypher -> Neo4j | `sqlgen` NL->SQL -> `query/executor` tai cho, sql_guard, bo phieu | **Bo Cypher/Neo4j.** Ta co trust/receipt/point-in-time/RLS — **vuot xa**. |
| guard index-ready theo embedding model | ky luat phien ban embedding cua corpus/retrieval | Lay guard: tu choi tra loi khi index chua khop model, thay vi tra am tham sai. |
| stream theo stage (`OmQaExecutionStepVO`) | agent stream + chip ke hoach (F3/F4) | Doi chieu UX "tung buoc + bang chung buoc". |
| `AiSystemModelConfig` (topK/minScore/intent temp runtime) | `LLM_ROLE_MODELS` + runtime model_config | Them tham so retrieval vao cau hinh runtime, chinh khong deploy lai. |
| Tai su dung qua REST + OWL/TTL export | `POST /mcp` + `/v1` (bat bien 1) | **Ta di truoc**: qOntology khong co MCP; ta da co MCP + API hang nhat. |

**Khac biet then chot:** qOntology tra loi dua tren **luoc do + instance trong do thi**, khong co nhan tin cay,
khong receipt niem phong, khong point-in-time, khong RLS/CLS theo nguoi hoi. Data-Agent gan **tin cay yeu nhat +
receipt (truy van, phien ban du lieu, hash ket qua) + trich dan + quyen truoc khi sinh** vao moi cau tra loi (bat
bien 6, 9, 13, 14). Vay o **duong tra loi con so**, thiet ke cua ta **ro rang day du va an toan hon**.

---

## 5. Rui ro & gioi han

- **Regex catalog gion:** `catalogRoute()` phu thuoc mau cau tieng Trung co dinh; de vo khi ngon ngu/ cach dien dat
  doi. Neu lay duong tat catalog, nen dung **phan loai nhe + kiem tra tat dinh** chu khong regex cung.
- **NL->Cypher khong kiem:** ho sinh va chay query khong co lop guard/bo phieu/trust nhu ta; dung tham chieu duong do
  thi vi se keo theo rui ro bia so.
- **Double recall nhung khong loc quyen:** retriever keo object type/relation theo version, khong thay loc quyen
  nguoi hoi; ta bat buoc loc theo quyen truoc khi dua vao model (bat bien 13) — khong duoc lui ve recall khong loc.
- **Streaming stage lo payload noi bo:** emit ca `semantic`/`context` ra client; ta phai can trong chi lo thong tin
  nguoi hoi duoc phep thay.

## Ket luan

Duong hoi dap cua qOntology manh o **dinh tuyen y dinh co kieu voi duong tat tat dinh cho cau hoi metadata** va o
**guard index-ready theo embedding model** — hai y nho, re, dang lay/doi chieu cho router (D36) va corpus/retrieval
cua ta. Double recall va luu phien thi ngang nhau. Nhung co che truy van (NL->Cypher tren Neo4j, khong trust/receipt/
point-in-time/RLS) la thu ta co y khong lam va **thiet ke cua ta di truoc**. Ve tai su dung, qOntology **khong co
MCP** (chi REST + OWL/TTL export), trong khi ta da co `POST /mcp` + `/v1` hang nhat — khong co gi de lay o huong nay,
chi xac nhan ta dang dung huong.

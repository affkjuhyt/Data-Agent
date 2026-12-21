# qKnow — Kho tri thức & RAG (Knowledge Base / RAG)

**Nguồn:** qKnow (Jiangsu Qiantong Technology), bản sao cục bộ `~/Dev/Projects/qKnow`, đọc ngày 21/12/2026.
Module đọc: `qknow-module-kmc` (`qknow-module-kmc-biz`). File chính: `KmcKnowledgeBaseServiceImpl` (recall/hybrid/
rerank), `KmcDocumentServiceImpl`, `KmcDocumentSegmentServiceImpl`, `LuceneServiceImpl`; DO `KmcKnowledgeBaseDO`,
`KmcDocumentDO`, `KmcDocumentSegmentDO`, `KmcKnowledgeRecallLogDO`, `KmcKnowledgeRoleDO`; VO `RetrieveResultReqVO`/
`RetrieveResultRespVO`; enum `DocumentSyncStatus`. Vector store = Weaviate (Spring AI `WeaviateVectorStore`),
full-text = Apache Lucene (FS index), rerank = DashScope (`DashScopeRerankModel`).

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Hybrid chạy song song rồi hợp nhất** (`hybridSearch`: `semanticSearch` + `fullTextSearch` qua `ExecutorService`, hợp nhất `weighted_score` hoặc `reranking_model`) | **Tham chiếu** | Trùng kiến trúc "hai nửa" của ta (`documents.md` §6.2–6.3). Cách gói hai chế độ hợp nhất (trọng số tuyến tính vs model rerank) là mẫu cấu hình gọn đáng đối chiếu. |
| **Over-fetch rồi rerank** (`topK=200` khi `rerankingEnable`, sau đó rerank xuống `topK` thật) | **Lấy (ý tưởng)** | Lấy rộng trước khi rerank làm tăng recall mà vẫn cắt chính xác — mẹo chỉnh tham số cho rerank của ta ở `documents.md` §6.3. |
| **Segment có `enabled` + `hitCount`** (tắt từng chunk, đếm lần trúng) | **Lấy (ý tưởng)** | Tắt được một chunk nhiễu mà không xoá tài liệu, và `hitCount` cho tín hiệu chunk nào hữu dụng — bổ sung quan sát corpus. Ta phải giữ bất biến "structured không qua chunk/embedding": chỉ áp cho tài liệu. |
| **Nhật ký recall mỗi truy vấn** (`KmcKnowledgeRecallLogDO`: `knowledgeId`+`query`) | **Lấy (ý tưởng)** | Log câu hỏi truy hồi để đo chất lượng/điều tra; ta đã có eval retrieval (`make eval-retrieval`) nhưng log runtime theo KB là bổ sung rẻ. |
| **Chunk cha/con + nhiều `docForm`** (`parentMode`, `childChunks`, `subchunkMaxTokens`/`subchunkSeparator`, `docForm` text/qa) | **Tham chiếu** | Parent-child retrieval (chunk con để match, trả chunk cha) là kỹ thuật tốt; `docForm=qa` (cặp hỏi-đáp) có `answer`/`thinking` riêng. Đối chiếu với chunker theo tiêu đề của ta (`documents.md` §5.3). |
| **RBAC gán KB cho role** (`KmcKnowledgeRoleDO`, `permission`) | **Tham chiếu** | Quyền đọc KB theo vai — nhưng ta kiểm quyền *trước khi sinh* (bất biến 13) chặt hơn, qua mô hình A2. Chỉ xem như mức sàn. |
| **Mô hình cấu hình KB rất "Dify-flavored"** (`indexingTechnique`, `searchMethod`, `rerankingEnable`, `scoreThreshold`, `keywordWeight`/`vectorWeight`) phơi hết ra người dùng cuối | **Tham chiếu (thận trọng)** | Phơi nhiều núm chỉnh cho người vận hành là con dao hai lưỡi; ta thiên về mặc định tốt + ít núm. Lấy *danh sách tham số* làm checklist, đừng lấy triết lý phơi hết. |
| **Trường mirror `qm*`** (`qmDatasetId`/`qmDocumentId`/`qmSegmentId`) đồng bộ sang engine ngoài | **Bỏ** | Dấu vết tích hợp với một engine RAG ngoài (họ vừa tự chạy Weaviate/Lucene vừa mirror id sang "qm") — kiến trúc đôi, không liên quan ta. |

## 1. Kiến trúc mô-đun

`qknow-module-kmc` là module nghiệp vụ chuẩn (controller → serviceImpl → mapper → DO). Các nhóm:

- **`knowledgeBase/`** — `KmcKnowledgeBase` (một KB + cấu hình embedding/search/rerank), `KmcKnowledgeRole` (gán KB
  cho role), `KmcKnowledgeRecallLog` (log truy vấn).
- **`document/` + `knowledgeSegment/`** — `KmcDocument` (một tài liệu + tham số chunk), `KmcDocumentSegment`
  (một chunk đã index). `KmcDocumentDownloadController` phục vụ tải/xem.
- **`sync/`** — `KmcSync` + `LuceneServiceImpl` (dựng/đọc chỉ mục Lucene) + import từ storage (`KmcStorage*`).

Điểm cốt lõi: recall **tự làm trong tiến trình** bằng Spring AI, không ủy thác cho engine ngoài. `semanticSearch`
dùng `WeaviateVectorStore.similaritySearch` lọc theo `metadata.knowledge_base_id`; `fullTextSearch` mở
`FSDirectory` Lucene, `MultiFieldQueryParser` trên trường `content` + `TermQuery` ràng `knowledge_base_id`.

## 2. Mô hình dữ liệu (DO chính)

**`KmcKnowledgeBaseDO`** — một KB: `workspaceId`, `name`, `description`, `embeddingModel`+`embeddingModelProvider`,
`indexingTechnique`, `searchMethod` (`hybrid_search`/`semantic_search`/`full_text_search`), `rerankingEnable`+
`rerankingProviderName`/`rerankingModelName`/`rerankingMode` (`weighted_score`/`reranking_model`), `topK`,
`scoreThresholdEnabled`+`scoreThreshold`, `keywordWeight`/`vectorWeight`, `permission`, `tags`.

**`KmcDocumentDO`** — một tài liệu: `knowledgeBaseId`, `categoryId`, `name`, `path`, `fileType`, `syncStatus`
(`DocumentSyncStatus`: STAY/IN/SUCCESS/ERROR), và **tham số chunk**: `mode`/`parentMode`, `maxTokens`, `separator`,
`chunkOverlap`, `removeExtraSpaces`/`removeUrlsEmails`, `docForm`, `docLanguage`, `subchunkMaxTokens`/
`subchunkSeparator`, `chatModel`+`chatModelProvider` (sinh Q&A/tóm tắt), `segmentNum`, `previewCount`/`downloadCount`.

**`KmcDocumentSegmentDO`** — một chunk đã index: `documentId`, `position`, `content`, `signContent` (bản nội dung
để hash/so sánh), `answer`+`thinking` (khi `docForm=qa`), `wordCount`/`tokens`, `keywords`, `indexNodeId`+
`indexNodeHash` (khoá trong vector/Lucene), `hitCount`, `enabled` (bật/tắt từng chunk), `status`/`error`,
`childChunks`/`parentId` (cây chunk cha-con), `syncStatus`.

**`KmcKnowledgeRecallLogDO`** — `knowledgeId` + `query` (một dòng mỗi lần truy hồi). **`KmcKnowledgeRoleDO`** —
`knowledgeId` ↔ `roleId`.

## 3. Luồng/logic chính

### 3.1 Truy hồi (`KmcKnowledgeBaseServiceImpl.recallTest`)

1. Ghi `KmcKnowledgeRecallLog` (workspaceId + knowledgeId + query).
2. Rẽ theo `searchMethod`:
   - `hybrid_search` → `hybridSearch(reqVO)` (xem 3.2).
   - `full_text_search` → `fullTextSearch` (Lucene).
   - `semantic_search` → `semanticSearch` (Weaviate).
3. Nếu `rerankingEnable` (nhánh không-hybrid): gọi `reRank(reqVO, documentList)` rồi trả.

`semanticSearch`: nếu `rerankingEnable` thì ép `topK=200`; dựng `FilterExpressionBuilder.eq(knowledge_base_id, id)`;
lấy `EmbeddingModel` theo provider; `SearchRequest` có `topK`, `query`, và `similarityThreshold` nếu
`scoreThresholdEnabled`. `fullTextSearch`: cũng ép `topK=200` khi rerank; query Lucene `content` MUST + term
`knowledge_base_id` MUST; lọc theo `scoreThreshold` nếu bật.

### 3.2 Hybrid (`hybridSearch`)

- Chạy `semanticSearch` và `fullTextSearch` **song song** qua `ExecutorService` (3 luồng), `Future.get()` gộp.
- `rerankingMode = weighted_score`: với mỗi kết quả vector nhân điểm với `vectorWeight`, mỗi kết quả full-text nhân
  điểm (lấy từ `metadata.score`) với `keywordWeight`, gộp danh sách, `deWeightAndSort` (dedupe + sắp xếp) rồi cắt
  top-n.
- `rerankingMode = reranking_model`: gộp thẳng hai danh sách rồi `reRank` bằng model (DashScope).

### 3.3 Chunk & index

`KmcDocumentDO` giữ toàn bộ tham số chunk; khi đồng bộ, worker chia tài liệu theo `separator`/`maxTokens`/
`chunkOverlap` (và chunk con theo `subchunk*` khi parent-child), sinh `keywords`/`answer`/`thinking` bằng
`chatModel`, đẩy vào Weaviate (semantic) **và** Lucene (full-text), đánh `indexNodeId`/`indexNodeHash`, cập nhật
`segmentNum` và `syncStatus`. Mỗi segment bật/tắt độc lập (`enabled`) và đếm `hitCount`.

## 4. Ánh xạ sang Data-Agent

- **Kiến trúc hai nửa** của qKnow (vector Weaviate ∥ keyword Lucene, hợp nhất + rerank) trùng với `documents.md`
  §6.2 "Hai nửa: từ khoá và vector" và §6.3 "Hợp nhất, rerank và ngưỡng" của ta. Khác biệt: ta có **lọc trước
  truy hồi** theo quyền + hiệu lực (§6.1) và point-in-time; qKnow chỉ lọc `knowledge_base_id`. Giữ các lớp lọc của ta.
- **Over-fetch `topK=200` rồi rerank**: áp dụng được ngay như một tham số mặc định khi bật rerank (§6.3).
- **`enabled` + `hitCount` + recall log**: thêm vào quan sát corpus/segment của ta để tắt chunk nhiễu và đo độ hữu
  dụng, **chỉ cho tài liệu** (giữ bất biến "structured không qua chunk/embedding").
- **Parent-child + `docForm=qa`**: đối chiếu với chunker theo tiêu đề pháp quy (§5.3) và chunk tóm tắt bảng (§5.4);
  ta đã đi theo hướng cấu trúc tài liệu, nên parent-child là một biến thể để cân nhắc cho tài liệu dài.
- **RBAC KB theo role**: yếu hơn mô hình A2 "kiểm quyền trước sinh" của ta (bất biến 13); không lấy, chỉ ghi nhận.

## 5. Rủi ro & giới hạn (ghi để không lặp lại)

- **Phơi quá nhiều tham số** ra người dùng cuối (search method, trọng số, ngưỡng, rerank mode): tăng gánh vận hành
  và dễ cấu hình sai. Ta nên giữ mặc định tốt + ít núm.
- **`fullTextSearch` nuốt lỗi** (`catch (Exception) { e.printStackTrace(); }` rồi trả `null`/rỗng): mất kết quả
  âm thầm. Ta phải trả lỗi rõ ràng, không nuốt.
- **Không point-in-time, không hiệu lực tài liệu**: recall không loại bản hết hạn/bị thay thế; ta đã có quy tắc
  forbidden (expired/replaced) trong eval retrieval — không lùi về.
- **Kiến trúc mirror đôi `qm*`**: vừa tự index vừa đồng bộ id sang engine ngoài, dễ lệch trạng thái; tránh.
- **`signContent` song song `content`**: chưa xác minh dùng để hash so sánh hay che dữ liệu; nếu để dò trùng chunk
  thì là mẫu tốt, cần đọc thêm nếu muốn chắc.

## Kết luận

RAG của qKnow là một stack **lai Weaviate + Lucene khá chuẩn mực**: cấu hình KB giàu tham số, hybrid song song với
hai chế độ hợp nhất, over-fetch rồi rerank, chunk cha-con + Q&A form, log recall và segment bật/tắt + đếm trúng.
Về mặt *kỹ thuật truy hồi* nó ngang ngửa ta và có vài mẹo đáng lấy (over-fetch 200, `enabled`/`hitCount`, recall
log). Về mặt *kiểm soát* nó thua xa: không lọc trước theo quyền, không point-in-time, không hiệu lực tài liệu,
nuốt lỗi full-text. Lấy vài ý tưởng chỉnh truy hồi và quan sát; giữ nguyên các lớp lọc + bất biến của ta. Không
đưa mã/thương hiệu qKnow vào sản phẩm (giấy phép).

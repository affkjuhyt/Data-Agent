# qKnow — Đồ thị tri thức (Knowledge Graph)

**Nguồn:** qKnow (Jiangsu Qiantong Technology), bản sao cục bộ `~/Dev/Projects/qKnow`, đọc ngày 21/12/2026.
Module đọc: `qknow-module-ext` (ontology + trích), `qknow-module-app` (lưu/truy vấn đồ thị), `qknow-framework/
qknow-neo4j` (lớp Neo4j). File chính: DO `ExtSchemaDO`/`ExtSchemaAttributeDO`/`ExtSchemaRelationDO`,
`ExtStructTaskDO`/`ExtUnstructTaskDO`, `ExtAttributeMappingDO`/`ExtRelationMappingDO`; service
`ExtStructTaskServiceImpl`/`ExtUnstructTaskServiceImpl`, `DeepkeExtractionServiceImpl`; enum `ExtractType`,
`UnstructTypeEnums`, `ExtTaskStatus`, `ExtReleaseStatus`; `AppGraphServiceImpl` (CRUD/truy vấn node/relationship
qua `tech.qiantong.qknow.neo4j.*`: `DynamicEntity`, `DynamicRepository`, `Neo4jQueryWrapper`).

## 0. Đánh giá nhanh (lấy / tham chiếu / bỏ)

| Ý tưởng | Phán xét cho Data-Agent | Lý do |
| --- | --- | --- |
| **Toàn bộ năng lực đồ thị tri thức / GraphRAG (Neo4j)** | **Bỏ / Ngoài phạm vi** | PRODUCT.md §5.2 ghi rõ "GraphRAG và đồ thị tri thức (Neo4j đã bỏ, [D16])" vào mục *không làm*. `AppGraphServiceImpl` phụ thuộc trực tiếp Neo4j — thứ ta đã gỡ. Không bê vào core. |
| **Ontology khai trước (schema-first)** (`ExtSchema` = kiểu thực thể, `ExtSchemaAttribute` = thuộc tính có kiểu/ràng buộc, `ExtSchemaRelation` = kiểu quan hệ có `inverseFlag`) | **Tham chiếu** | Mẫu "định nghĩa kiểu thực thể + thuộc tính + quan hệ trước, dữ liệu sau" trùng tinh thần semantic model của ta (entities/dimensions/measures/relationships, `data.md`). Lấy *cách mô hình hoá ontology*, không lấy đồ thị. |
| **Thuộc tính có ràng buộc first-class** (`requireFlag`, `dataType`, `dictTypeId` gắn từ điển mã, `multipleFlag`, `validateType`, `min/maxValue`) | **Lấy (ý tưởng)** | Khung "mỗi thuộc tính có kiểu + bắt buộc + gắn từ điển + ràng buộc min/max + đa trị" là mẫu metadata sạch, dùng được cho mô tả thực thể/chiều của ta mà không cần đồ thị. |
| **Map cột DB → ontology để trích cấu trúc** (`ExtAttributeMapping`: table.field → `attributeId`; `ExtRelationMapping`: field → quan hệ sang bảng khác, kiểu khoá ngoại) | **Tham chiếu** | Ý "ánh xạ schema nguồn sang mô hình ngữ nghĩa" trùng với cách ta gắn bảng/cột vào semantic model; đối chiếu, nhưng ta không vật chất hoá thành đồ thị. |
| **Vòng đời task trích có publish + lịch** (`ExtStructTask`: `status`/`publishStatus`/`publishTime`/`updateType`/`updateFrequency`) | **Tham chiếu** | Mẫu "task có nháp → phát hành + cập nhật theo lịch" trùng vòng đời draft→published + schedule của ta (`data.md`). |
| **Trích phi cấu trúc qua DeepKE hoặc model** (`UnstructTypeEnums`: `DEEPKE`/`MODEL`) | **Bỏ** | DeepKE chạy bằng gọi script python cục bộ (`bin/DeepKE/start.sh`) — trích triple (NER + quan hệ) để dựng đồ thị. Ta trích có cấu trúc theo lược đồ vào *dataset/claim có hiệu lực* (`documents.md` §8), không dựng triple đồ thị. |
| **Lớp Neo4j "dynamic"** (`DynamicEntity`, `DynamicRepository`, `Neo4jQueryWrapper`, `GraphLabelEnum`) | **Bỏ** | Hạ tầng đồ thị động; không liên quan khi ta đã bỏ Neo4j. |

## 1. Kiến trúc mô-đun

Hai module phối hợp:

- **`qknow-module-ext` — định nghĩa ontology + trích**:
  - `extSchema/` : `ExtSchema` (kiểu thực thể, có `color` để vẽ), `ExtSchemaAttribute` (thuộc tính), `ExtSchemaRelation`
    (kiểu quan hệ giữa hai schema).
  - `extStructTask/` + `extAttributeMapping/` + `extRelationMapping/` : task trích từ **nguồn có cấu trúc** (DB),
    ánh xạ cột → thuộc tính và cột → quan hệ.
  - `extUnstructTask/` + `extUnstructTaskText/` + `deepke/` : task trích từ **tài liệu phi cấu trúc** (DeepKE hoặc
    model LLM), ra text/triple.
  - các enum: `ExtractType` (STRUCTURED/UNSTRUCTURED), `UnstructTypeEnums` (DEEPKE/MODEL), `ExtTaskStatus`,
    `ExtReleaseStatus`, `ExtTaskUpdateType`, `AttributeDataTypeEnums`.
- **`qknow-module-app` — lưu & truy vấn đồ thị**: `AppGraph` (node/relationship/attribute) trên Neo4j; `AppGraphService`
  CRUD node, thêm/xoá thuộc tính node, tạo quan hệ, truy vấn phân trang (`ReqParam`/`ResParam`).

Dòng chảy: khai **ontology** (ext schema) → chạy **task trích** (cấu trúc map cột, phi cấu trúc DeepKE/model) →
đổ thực thể + quan hệ vào **Neo4j** (app graph) → truy vấn/duyệt đồ thị.

## 2. Mô hình dữ liệu (DO chính)

**`ExtSchemaDO`** — kiểu thực thể: `workspaceId`, `name`, `color`, `description`.

**`ExtSchemaAttributeDO`** — thuộc tính của một kiểu: `schemaId`+`schemaName`, `name`+`nameCode`, `requireFlag`
(bắt buộc), `dataType` (`AttributeDataTypeEnums`), `dictTypeId` (gắn từ điển mã), `multipleFlag` (đa trị),
`validateType` + `minValue`/`maxValue` (ràng buộc).

**`ExtSchemaRelationDO`** — kiểu quan hệ: `startSchemaId` —`relation`→ `endSchemaId`, `inverseFlag` (có chiều
nghịch), `description`.

**`ExtStructTaskDO`** — task trích cấu trúc: `name`, `datasourceId`+`datasourceName`, `status`,
`publishStatus`/`publishTime`/`publisherId`/`publishBy`, `updateType`/`updateFrequency`/`updateStatus` (lịch cập
nhật). **`ExtUnstructTaskDO`** — task trích phi cấu trúc: `name`, `status`, `publishStatus`...

**`ExtAttributeMappingDO`** — map một cột: `taskId`, `tableName`+`tableComment`, `fieldName`+`fieldComment` →
`attributeId`+`attributeName`. **`ExtRelationMappingDO`** — map quan hệ: `fieldName` → `relation` sang
`relationTable`/`relationField` (như khoá ngoại thành cạnh đồ thị).

**App graph** (Neo4j, không phải bảng quan hệ): node = instance của một `ExtSchema` với các thuộc tính; relationship
= instance của một `ExtSchemaRelation`.

## 3. Luồng/logic chính

### 3.1 Trích cấu trúc (`ExtStructTaskServiceImpl`)

Chọn `datasourceId` → đọc bảng/cột → người (hoặc gợi ý) lập `ExtAttributeMapping` (cột → thuộc tính của một schema)
và `ExtRelationMapping` (cột khoá ngoại → quan hệ sang bảng/schema khác). Chạy task: với mỗi dòng nguồn, tạo node
theo schema + gán thuộc tính đã map, tạo quan hệ theo relation mapping; đẩy vào Neo4j. Task có `publishStatus` và
`updateFrequency` để chạy lại theo lịch.

### 3.2 Trích phi cấu trúc (`ExtUnstructTaskServiceImpl`, `DeepkeExtractionServiceImpl`)

`UnstructTypeEnums`: `DEEPKE` gọi script python cục bộ (`bin/DeepKE/start.sh`/`start.cmd`, ghi config YAML) để NER +
trích quan hệ từ văn bản (`ExtUnstructTaskText`) ra triple; hoặc `MODEL` dùng LLM. Kết quả đổ vào đồ thị qua
`ExtNeo4jService`.

### 3.3 Truy vấn đồ thị (`AppGraphServiceImpl`)

CRUD node/relationship/thuộc tính trên Neo4j qua `DynamicEntity` + `DynamicRepository` + `Neo4jQueryWrapper`
(wrapper tự dựng Cypher động theo label/thuộc tính), có phân trang (`ReqParam`/`ResParam`) và `ReleaseStatus`.

## 4. Ánh xạ sang Data-Agent

- **Đồ thị tri thức/GraphRAG nằm ngoài phạm vi ta** ([D16], §5.2). Không bê `module-app`/Neo4j hay DeepKE vào core.
- **Ontology schema-first** của `module-ext` lại *cộng hưởng* với semantic model của ta: `ExtSchema`≈ entity,
  `ExtSchemaAttribute` ≈ thuộc tính/chiều có kiểu + ràng buộc, `ExtSchemaRelation` ≈ relationship. Điểm đáng lấy là
  **thuộc tính có ràng buộc first-class** (bắt buộc, gắn từ điển mã, đa trị, min/max, validateType) — mẫu metadata
  này dùng được để làm giàu mô tả thực thể/chiều trong semantic model mà **không cần đồ thị**.
- **Map cột nguồn → mô hình ngữ nghĩa** (`ExtAttributeMapping`/`ExtRelationMapping`) đối chiếu với cách ta gắn
  bảng/cột và quan hệ vào semantic model (`semantic-import`/`semantic-export`); khác biệt: ta dừng ở *mô hình để
  biên dịch SQL tại chỗ*, không vật chất hoá thành node/edge.
- **Vòng đời task trích (publish + lịch)** trùng draft→published + schedule của ta; không mới nhưng xác nhận mẫu.
- **Trích phi cấu trúc** của ta đi theo hướng khác và mạnh hơn cho mục tiêu *phân tích đọc*: trích theo lược đồ vào
  **dataset trích + claim có `available_at`/hiệu lực + đối chiếu nguồn** (`documents.md` §8), không phải triple đồ
  thị. Giữ hướng này.

## 5. Rủi ro & giới hạn (ghi để không lặp lại)

- **Phụ thuộc Neo4j + GraphRAG**: đúng thứ ta đã bỏ vì chi phí vận hành/giá trị không tương xứng ([D16]). Không
  tái nhập.
- **DeepKE chạy bằng gọi script python cục bộ** (`new File(projectRoot,"bin/DeepKE/start.sh")` + exec): ghép đường
  dẫn + chạy tiến trình ngoài trong request — mong manh về vận hành và bảo mật. Ta chạy mã trong sandbox có kiểm soát.
- **Chất lượng triple tự trích không có cổng kiểm/nguồn**: đồ thị dễ nhiễm quan hệ sai mà không có receipt/hiệu
  lực. Mô hình claim-có-hiệu-lực của ta (`documents.md` §8.1) kiểm chứng tốt hơn.
- **Cypher động theo label** (`Neo4jQueryWrapper`): tiện nhưng là bề mặt injection nếu label/thuộc tính đến từ
  người dùng; không áp dụng cho ta.

## Kết luận

"Knowledge graph" của qKnow là một đường **ontology-first → trích (cấu trúc map cột / phi cấu trúc DeepKE) → Neo4j →
truy vấn đồ thị** khá đầy đủ. Vì Data-Agent đã **cố ý bỏ GraphRAG/Neo4j** ([D16], §5.2), phần hạ tầng đồ thị và trích
triple là **ngoài phạm vi / bỏ**. Giá trị tham chiếu duy nhất nằm ở **mô hình ontology schema-first với thuộc tính
ràng buộc first-class** (bắt buộc/kiểu/từ điển/đa trị/min-max) và **ánh xạ cột nguồn → mô hình ngữ nghĩa** — cộng
hưởng với semantic model của ta mà không cần đồ thị. Không đưa mã/thương hiệu qKnow vào sản phẩm (giấy phép).

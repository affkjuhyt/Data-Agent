# Tài liệu: nhận, đọc, cấu trúc, truy hồi

## 1. Phạm vi và quy tắc

Tài liệu phi cấu trúc (PDF, DOCX, HTML, ảnh, XLSX, email, văn bản, ghi âm) đi từ lúc tải lên tới lúc agent trích
dẫn được. Mã: `backend/libs/document_intake`, `backend/services/worker_document`,
`backend/services/worker_agent/documents`, module `document` của api. Agent dùng tool tài liệu ra sao ở
[agent](agent.md); quy ước route ở [api](api.md); bảng và migration ở [database](database.md). Luồng: api nhận file
(§2) → worker-document đọc, chunk, nhúng (§3–§5) → `document.indexed` (§10) → worker-agent trích trường, dựng dataset
bảng, đọc claim (§7, §8); truy hồi ở §6. Quy tắc:

- Bảng là dữ liệu có cấu trúc: không ô nào vào chunk hay embedding (bất biến 3, [PRODUCT](../PRODUCT.md) §9). Số trong
  bảng đọc bằng SQL trên `table_cell` và trích dẫn tới ô (§7).
- Đọc là luật. Mô hình chỉ đọc biểu đồ (§3.8), trích trường và claim (§8); thứ nó đưa ra được kiểm bằng luật trước khi lưu.
- Không hạ cấp im lặng: đường dự phòng, trang không dùng được, sheet quá lớn đều để lại một `quality_issue`.
- Dữ liệu cá nhân được che trước khi ghi element, ô hay chunk (§5.5).

## 2. Nhận tài liệu

### 2.1 Nhận dạng loại và giới hạn

`libs/document_intake.detect` (chỉ thư viện chuẩn, api và worker cùng dùng) xét nội dung trước, tên sau: `pdf`
(`%PDF-`), `image` (PNG, JPEG, TIFF, WebP), `audio` (ID3 hay khung MP3, ADTS, `OggS`, `fLaC`, EBML, `RIFF…WAVE`,
`ftyp` trừ brand ảnh HEIF, AVIF; video là `audio`, chỉ đọc tiếng), `docx` và `xlsx` (thư mục zip có
`word/document.xml`, `xl/workbook.xml`), `html` (`<!doctype html`, `<html`), còn `text`, `email` chỉ theo đuôi
(`.txt`, `.md`, `.eml`). Zip được đọc bằng cách seek tới bản ghi cuối, tối đa 10 000 mục và 4 MiB thư mục; ZIP64 hay zip hỏng là "không
nhận ra". Office nhị phân (OLE), zip có `ppt/`, và các đuôi `.pptx .ppt .msg .doc .xls .zip` là `Unsupported`: api
trả **415 `unsupported_media_type`** ngay khi tải lên. Đuôi nói một loại mà nội dung nói loại khác thì đọc theo nội
dung; api đưa loại đã khai vào `declared_media` của `document.received`, worker ghi một lần `field_mismatch`
(`reason: extension_mismatch`).

Giới hạn: file 200 MB (413; api `MAX_DOCUMENT_BYTES`, CHECK `document.size_bytes`); 2 000 trang hoặc khung TIFF
(`processing.MAX_PAGES`); một trang render tối đa 40 M điểm ảnh, lớn hơn thì render nhỏ lại chứ không từ chối; DOCX
giải nén 300 MB; Docling 1 800 s một tài liệu. Giới hạn XLSX ở §3.6, ghi âm ở §3.7.

### 2.2 File gốc, trùng lặp, xoá mềm

File gốc lưu theo nội dung ở `da-raw-docs/<org>/<collection>/<sha256>`: thử lại hay tải đua ghi cùng một object.
Cùng sha256 trong một bộ sưu tập thì tài liệu **còn sống** đã có trả lời (200 kèm `Location`); bản đã xoá không tính,
nên file từng xoá được thêm lại thành tài liệu mới, bản cũ ở lại cho audit. Quy tắc là chỉ mục unique một phần
`(collection_id, sha256) WHERE deleted_at IS NULL`, và upload lẫn đồng bộ thư mục chèn qua
`libs/dataagent_db/documents.add_live_document` (`ON CONFLICT DO NOTHING`): hai lần thêm đua nhau ra một tài liệu, một
file trùng không làm hỏng cả lượt đồng bộ. `da-raw-docs` có object lock ([data](data.md) §6).
`DELETE /v1/documents/{id}` là xoá mềm: `status = removed`, `deleted_at`, file gốc ở lại tới hết retention. Mọi
danh sách và truy hồi đọc `deleted_at IS NULL`. Lệnh xoá phát `document.removed` (§7.2, §8.2).

### 2.3 Bộ sưu tập, nguồn và ingest profile

Tài liệu thuộc một bộ sưu tập (`document.collection`) và thừa hưởng quyền của nó: `purpose` (câu hỏi khai mục đích
khác thì không thấy nó, BR-59), `media_kinds` (loại khác bị 422), `pii_policy` (`mask`, `keep_for_authorized`,
`reject`; §5.5), `qdrant_collection` và `embed_model` (một collection Qdrant mỗi bộ sưu tập, không trộn vector hai
model, BR-18), `extraction_schema_id`, `ingest_profile`, `status` (`archived` không nhận file). `ingest_profile` gộp
bộ sưu tập, Data Space rồi tổ chức (`libs/tabular/profile.py`): `locale`, `decimal_mark`, `date_order`,
`ocr_languages` (mã Tesseract), `pii_packs`; worker lấy ở đó ngôn ngữ OCR, dấu thập phân, gói luật tiêu đề, ngôn ngữ
Whisper.
Nguồn tài liệu (`document.document_source`) chỉ có object store (S3, MinIO); loại khác api trả 501.
`POST /v1/document-sources/{id}:sync` → `worker_agent/documents/sync.py` liệt kê bucket; file mới hay đổi thành tài
liệu như một lần tải lên, file mất ở nguồn thì tài liệu bị xoá mềm.

## 3. worker-document

### 3.1 Vòng xử lý một tài liệu

Worker claim sự kiện từ `document.outbox` theo lô (`WORKER_DOCUMENT_BATCH`) và chạy lần lượt: `document.received` đọc
tài liệu mới; `document.reprocess` đọc lại tài liệu chưa xoá (xếp hàng bằng `python -m
services.worker_document.reprocess`, theo media, bộ sưu tập, id, `--unindexed`); `quality_issue.resolved` và
`document.text_revised` chạy lại các bước sau từ trang đã lưu (đã sửa), không từ file gốc. `document.status`:
`received` → `processing` → `ready`, `waiting_review` (còn issue `blocking` mở), `failed` (lý do ở `document.error`)
hoặc `removed`. OCR quá tải sau các lần thử trong bước (`OcrBusy`) không làm tài liệu `failed`: sự kiện hỏng và relay
chạy lại sau. Đọc lại là đối chiếu (BR-108): trang có hash nguồn không đổi giữ hàng của nó, kể cả bản sửa tay; chunk
cùng text, cùng trang giữ id và vector, nên chỉ chunk mới được nhúng; chunk người đã sửa đứng yên khi trang không đổi.
Element, bảng, ô xoá và ghi lại trong cùng giao dịch. Ảnh dẫn xuất vào `da-doc-derived/<org>/<document>/page-<n>`: ảnh
trang, ảnh nhúng, `layout.json` (khối, khung, cấp tiêu đề) cho trình xem.

### 3.2 Chọn đường đọc

| `media` | Đường | `element.extractor` |
| --- | --- | --- |
| `xlsx` | `xlsx_path` (§3.6) | `openpyxl` |
| `audio` | `audio_path` (§3.7) | `whisper` |
| `pdf`, `docx`, `html`, `image` | `docling_path` (§3.3) khi `DOC_EXTRACTOR=docling` | `docling` |
| như trên khi Docling tắt hoặc lỗi; `email`, `text` | `processing.extract_pages` (§3.9) | không có element |

`DOC_EXTRACTOR=docling` nằm trong ConfigMap `worker-document-env` của `deploy/k8s/dev` và `deploy/k8s/production`;
không đặt biến thì mã chọn đường pdfminer.

### 3.3 Docling

`docling_adapter.converter_for` dựng `DocumentConverter` của Docling 2.150 (`EXTRACTOR_VERSION =
"docling-2.150.0+adapter-1"`, ghi trên từng element). PDF: backend `DoclingParseV4`, layout model, TableFormer
`ACCURATE` có `do_cell_matching`, OCR Tesseract CLI theo `ocr_languages` (mặc định `vie`, `eng`),
`replace_broken_text_layer` (PDF scan hay có lớp chữ rác), cây tiêu đề 6 cấp, ảnh trang 144 dpi, `document_timeout`
1 800 s, CPU 4 luồng; ảnh dùng cùng pipeline; DOCX, HTML dùng backend riêng của Docling, không có trang. Không dùng
pipeline VLM, mô tả ảnh, làm giàu công thức. File nằm trong `/tmp` (emptyDir, root chỉ đọc) trong lúc đọc.
OCR luôn là Tesseract ở chế độ mặc định của Docling (OCR cả vùng ảnh trên trang có lớp chữ): `Options` có
`ocr_engine = rapidocr` và `force_full_page_ocr`, nhưng handler chỉ truyền `ocr_languages`. Tesseract là mặc định vì
CER tiếng Việt của nó đã được công bố (0,14).
Model nằm **trong image** (`backend/services/worker_document/Dockerfile`): `docling-tools models download` lấy layout,
TableFormer, RapidOCR vào `/models/docling` lúc build (`DOCLING_ARTIFACTS_PATH`); torch bản CPU; Tesseract và gói
`vie`, `eng` từ apt (`OCR_LANGS`). Cụm không có egress: ConfigMap đặt `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`,
`HF_HOME=/tmp/huggingface`. Pod: 4 CPU / 4Gi ở production, 8 CPU / 4Gi ở dev (Whisper 8 luồng).

### 3.4 Trang: text layer, OCR, usable

`docling_path` trả trang cùng hình dạng với đường cũ, nên `document_page`, `low_ocr` và ảnh dẫn xuất ghi như nhau dù
đường nào đọc: `text` = các element không phải bảng của trang; `ocr_conf` = `ocr_score` Docling báo cho trang đã OCR;
`text_layer` = trang không OCR; DOCX, HTML là một trang. `usable` = có text và không OCR dưới `OCR_THRESHOLD = 0.85`
(BR-19; CHECK của `document_page`, trừ trang người đã sửa). Trang không dùng được (OCR thấp hoặc trống, trừ trang chỉ
có bảng) mở `low_ocr` mức `warning` và không được tìm hay trích dẫn tới khi người sửa (§6.1); phần còn lại vẫn
`ready`. Nhiều trang hỏng: §9.2.

### 3.5 Khi Docling lỗi

Docling ném lỗi hoặc quá thời gian: đường pdfminer đọc file (§3.9), handler ghi `garbled_text` mức `warning` với
`detail.docling_failed` và `extractor_version = legacy-pdfminer-1`. Tài liệu vẫn `ready` nhưng không có element,
bảng hay ô, nên câu hỏi số trên bảng của nó không tìm được ô (§7.1).

### 3.6 XLSX

`xlsx_path.extract` đọc bằng openpyxl (`openpyxl-3.1.5+xlsx-1`), không Docling, không mô hình. Mỗi sheet là một
element `table` (`page_no` = thứ tự sheet), một `doc_table` (caption = tên sheet) và các `table_cell`: giá trị đã tính
của công thức (`data_only`), số theo kiểu ô chứ không theo chữ, vùng gộp thành span; hàng tiêu đề là các hàng đầu
không có số; một chunk tóm tắt (§5.4), không gì khác được nhúng.
Giới hạn: 50 MB, 300 MB giải nén, 200 sheet, 200 000 ô một sheet, 1 000 000 ô cả sổ, 10 000 vùng gộp. Kích thước sổ
tự khai (`<dimension>`) không được tin: sheet đọc dạng stream với bộ đếm mọi ô đã đi qua, vùng gộp đọc thẳng từ XML
và kẹp vào ô có thật. Sheet quá lớn bị bỏ với `field_mismatch` (`reason: sheet_too_large`); sheet khác vẫn đọc.

### 3.7 Ghi âm và video

`audio_path.extract` chép lời bằng faster-whisper `large-v3-turbo` (CTranslate2 int8 CPU, VAD bỏ khoảng lặng,
`WHISPER_THREADS`), ngôn ngữ theo `locale`; model lấy lúc build vào `WHISPER_MODEL_DIR`, nạp cho mỗi bản ghi rồi bỏ.
PyAV giải mã với đúng demuxer magic chỉ ra (`document_intake.recording_format`) và chỉ giao thức `file`: để FFmpeg tự
dò thì một playlist HLS có thể mở URL và file khác. Dài hơn `WHISPER_MAX_SECONDS` (mặc định 2 giờ) bị từ chối trước
khi chép; không có lời nói thì `failed`. Mỗi đoạn Whisper là một element `text` có `time_from_ms`, `time_to_ms`, che như
mọi element. Trang lưu là các quãng 5 phút có lời nói, nên im lặng không thành trang chờ người. Chunk 600 ký tự (tối
thiểu 150) mang quãng thời gian; agent trích dẫn theo phút ("12:05-13:40").

### 3.8 Biểu đồ thành bảng

`charts.py` gửi ảnh Docling tìm được cho model thị giác qua LiteLLM (`DOCUMENT_VISION_MODEL`, mặc định vai `vision`),
trả lời theo JSON schema: có phải biểu đồ, nhóm, chuỗi, đơn vị, số đọc từ nhãn in hay ước theo trục. Luật quyết định:
không phải biểu đồ thì vẫn là ảnh; ảnh cạnh dưới 120 px không gửi; tối đa 40 ảnh một tài liệu; mỗi chuỗi một giá trị
mỗi nhóm, hữu hạn, ít nhất một nửa đọc được, nhãn duy nhất và ngắn, ≤ 60 nhóm, ≤ 12 chuỗi, sai một điều thì từ chối.
Bảng nhận `doc_table.origin = chart_labels | chart_axis`, ô trỏ khung của ảnh, và mọi người đọc (§7.2) nói số nào đến
từ biểu đồ. Endpoint từ chối ảnh hoặc không trả lời: ảnh còn lại của tài liệu không hỏi nữa.
Chỉ chạy khi worker-document có `LITELLM_BASE_URL` và `DOCUMENT_VISION_MODEL` khác `off`. ConfigMap và secret của
worker-document trong `deploy/k8s` không đặt `LITELLM_BASE_URL`: khi triển khai như hiện nay, ảnh vẫn là ảnh.

### 3.9 Đường pdfminer và các loại khác

`processing.extract_pages` đọc khi Docling tắt hoặc lỗi, và là đường duy nhất của `email`, `text`. PDF: pdfminer.six
(khối, khung, cỡ chữ → tiêu đề) và pypdfium2 (ảnh trang, ảnh nhúng); trang dưới 20 ký tự lớp chữ thì OCR Tesseract
300 dpi. HTML: vùng nội dung chính, không script, điều hướng, header, footer, form, không tải ảnh xa. DOCX:
`word/document.xml` đọc thẳng. Email: header, thân text (không có thì thân HTML), tên file đính kèm. Ảnh: mỗi khung
một trang có OCR. Text: 80 dòng một trang. Không có element hay bảng; chunk cắt theo Phần/Chương/Mục/Điều/Khoản trên
text trang (`processing.document_chunks`, ≤ 4 000 ký tự).

## 4. Element, bảng và ô

### 4.1 Mô hình dữ liệu

| Bảng | Giữ | Ràng buộc |
| --- | --- | --- |
| `document.element` | `order_idx`, `kind`, `level`, `page_no`, `bbox`, `text`, `parent_element_id`, `extractor`, `extractor_version`, `confidence`, `time_from_ms/to_ms` | `kind` ∈ text, heading, list, table, picture, caption, footnote, formula, header, footer, code, page_number; `level` 1–6 khi và chỉ khi `heading` |
| `document.doc_table` | element `table`, `page_from/to`, `n_rows`, `n_cols`, `header_rows`, `caption`, `continues_table_id`, `numeric_share`, `origin` | `origin` ∈ layout, chart_labels, chart_axis |
| `document.table_cell` | `row_idx`, `col_idx`, span, `text`, `numeric_value` (đã nhân scale), `unit`, `is_header`, `page_no`, `bbox` | span ≥ 1 |
| `document.chunk` | `kind`, `section_path`, `context_header`, `text`, `element_ids`, `parent_chunk_id`, `table_id`, `qdrant_point_id`, `embed_model`, hiệu lực, `pii_masked`, `injection_suspected`, `human_corrected` | `kind` ∈ section, table; `(kind = 'table') = (table_id IS NOT NULL)` |

Tên `doc_table` vì bộ sinh DDL không quote tên. `page_no`, `page_from/to` null với DOCX và HTML. `bbox` là
`{l, t, r, b, coord_origin}`, lưu gốc trên trái (`docling_path` đổi từ gốc dưới trái của PDF) như trình xem vẽ trang,
để ô được trích dẫn khoanh đúng chỗ.

### 4.2 Ánh xạ DoclingDocument → element

`docling_adapter.elements_of` duyệt `iterate_items` (thứ tự đọc của thân tài liệu). Kind theo `DocItemLabel`: `title`
→ `heading` cấp 1, `section_header` → `heading` cấp Docling suy ra (kẹp 1–6), `list_item` → `list`, `chart` →
`picture`, nhãn lạ → `text`; `page_header`, `page_footer`, `page_number`, mục lục `document_index` bị bỏ và đếm theo
nhãn. `ref` = `self_ref`, để `tables.py` nối bảng với element. Caption: `captions` Docling đã nối, cộng chữ dạng
"Bảng/Biểu/Hình/Table/Figure N." ngay trước hay sau bảng, ảnh cùng trang (Docling không nối caption DOCX);
`parent_element_id` trỏ bảng, ảnh. `confidence` = độ tin OCR của trang đã OCR.

### 4.3 Bảng

`tables.tables_of` đọc mỗi `TableItem` còn element thành bảng và ô: vị trí, span (kẹp trong bảng: file độc có thể khai
span tuỳ ý), text, trang, khung. TableFormer gắn `row_header` lỏng (cả ô số của bảng scan), nên tiêu đề hàng chỉ tính
ở cột đầu; `column_header` lấy như Docling cho. Hàng tiêu đề là các hàng đầu toàn ô tiêu đề; không có thì các hàng đầu
không chứa số (khi hàng sau có số), như sheet XLSX. `numeric_share` là tỷ lệ ô thân có số.

#### 4.3.1 Bảng nhiều trang

Bảng nối tiếp bảng trước (`continues_table_id`) khi bắt đầu ở trang ngay sau, cùng số cột, không có tiêu đề hoặc tiêu
đề giống (Jaccard từ ≥ 0,8), và không có `heading` ở giữa. Không gộp vật lý: mỗi trang giữ provenance. Người đọc ghép
chuỗi thành một bảng logic, bỏ tiêu đề lặp, đánh lại số hàng (`table_query`, `GET /v1/tables/{id}/cells?logical=true`,
tối đa 50 bảng).

#### 4.3.2 Ô gộp và đường tiêu đề

Span giữ như Docling. Đường tiêu đề của một cột là các ô tiêu đề phủ nó, từ trên xuống, nối bằng `" > "` ("Năm 2024 >
Thực hiện"); nhãn hàng là ô không phải số đầu tiên từ trái. Cả hai tính lúc đọc, không lưu.

### 4.4 Số, đơn vị và scale

`tables.parse_number`: dấu thập phân của profile, không có thì bảng tự suy (`libs.tabular`); `(1.234)` → −1234; `-`,
`–`, `—`, `n/a`, `...` → không có số; `%` cuối → `unit = percent`; ký hiệu tiền cạnh số bị bỏ. Gợi ý scale
(`scale_of`, trên chữ bỏ dấu) đọc ở caption, ghi chú ngắn ngay trước bảng cùng trang, và ô tiêu đề cho các cột nó
phủ: `(triệu đồng)`, `Đơn vị: tỷ đồng`, `ĐVT: nghìn`, `in millions`, `$ in billions`. Ra `unit` (`VND`, `USD`,
`percent`) và `numeric_value` **đã nhân scale**; `text` gốc giữ nguyên. Hai gợi ý khác scale cho một cột thì không
nhân, `unit` trống, một `field_mismatch` (`reason: scale_conflict`) mỗi cột. Ô mà bộ che đã đổi text thì mất số và
đơn vị: số căn cước không phải đại lượng.

Hàng tổng: hàng có nhãn "Tổng cộng", "Tổng", "Cộng", "Total" được so, cột theo cột, với tổng các hàng thân phía trên;
lệch quá sai số làm tròn (nửa đơn vị chữ số cuối của mỗi số) thì mở `field_mismatch` (`reason: total_mismatch`),
không bao giờ sửa số. Issue của bảng viết lại mỗi lần đọc.

## 5. Chunk và chỉ mục

### 5.1 Tiêu đề pháp quy

Văn bản pháp quy Việt Nam thường không có outline. `legal_headings.relevel` đặt cấp theo cấu trúc luật: Phần 1, Chương
2, Mục 3, Điều 4, Khoản (`1.`) 5, Điểm (`a)`) 6; tiếng Anh Part, Chapter, Article/Section, đoạn số, `(a)`; gói theo
`locale`. Chỉ tài liệu có ít nhất một Điều/Article mới được đặt lại cấp: trong báo cáo, "1. Doanh thu tăng" là mục danh
sách. Đoạn dài hơn 200 ký tự không thành tiêu đề.

### 5.2 Header, footer, mục lục

`legal_headings.drop_furniture` bỏ thêm khối lặp trên ≥ 60 % số trang trong dải 8 % trên hoặc dưới (so sau khi che chữ
số: "Trang 3" và "Trang 4" là một) và mục lục trong năm trang đầu (dòng kết thúc bằng chấm dẫn và số trang).

### 5.3 Chunker theo tiêu đề

`chunker.chunks_of` cắt trên element. Mỗi tiêu đề tới cấp 4 (Điều) mở một section tới tiêu đề cùng cấp hoặc cao hơn;
Khoản, Điểm ở trong Điều, vì Điều là đơn vị trích dẫn. `section_path` là các tiêu đề phía trên ("Chương I > Điều 5.
Lãi suất"). Quy tắc:

1. Section dài hơn 1 600 ký tự là chunk cha (trích dẫn mức Điều, chỉ full-text, không vector) với chunk con cắt giữa
   element, ưu tiên ở Khoản, nhãn vào đường của con ("… > Khoản 1-2"). Section ngắn là một chunk có vector.
2. Tiêu đề có tiêu đề con mà không có chữ riêng chỉ là một bậc của đường; tiêu đề lá không thân là một chunk.
3. Không ô bảng nào trong chunk section (§5.4); element chữ lỗi (§9.1) không vào chunk; chunk dưới 20 ký tự hoặc không
   có chữ cái không được ghi (issue `empty_chunk`).
4. `context_header = "{title} | Số {doc_no} | {section_path}"` đứng trước text khi nhúng, rerank, và trong chỉ mục bỏ
   dấu (§6.2). DOCX, HTML trích dẫn như trang 1.

### 5.4 Chunk tóm tắt bảng

Mỗi bảng một chunk `kind = table`, `table_id` trỏ bảng: caption, tiêu đề cột, nhãn của tối đa 3 hàng đầu và "bảng
{n_rows}x{n_cols}, trang …". Không có giá trị nào: chunk để truy hồi tìm ra bảng, **số** chỉ đọc từ `table_cell` (§7).
Chunk tóm tắt viết lại mỗi lần đọc vì nó trỏ hàng bảng của lần đọc đó.

### 5.5 Dữ liệu cá nhân và chèn lệnh

Element, caption và ô được che dưới mọi chính sách trừ `reject`, vì agent đọc ô qua `table_query` (BR-46). Bộ sưu tập
`reject` không che: kiểm từ chối đọc toàn bộ chữ như đã viết, có dữ liệu cá nhân thì `failed`. Chunk theo
`pii_policy`: `mask` che; `keep_for_authorized` giữ chữ, `pii_masked = false` khi có dữ liệu cá nhân, chỉ người có
`view_detail` đọc, agent không bao giờ (issue `pii_unmasked` cần AC06). Đoạn nghi chèn lệnh có `injection_suspected`,
một `audit.security_event` sau commit, và không bao giờ tới mô hình.

### 5.6 Vector

`indexing.VectorIndex` nhúng chunk mới và chunk giữ lại thiếu vector của model hiện tại (chunk cha thì không): dense
bge-m3 qua `DOCUMENT_EMBED_URL` (không có thì LiteLLM), sparse của cùng model qua `/embed_sparse` của TEI khi route đó
bật (`libs/vectors/sparse.py`). Điểm Qdrant id = chunk id, payload có org, bộ sưu tập, tài liệu, `embed_model`; vector
ghi trước khi Postgres commit, nên chunk chỉ trỏ điểm có thật. Không có Qdrant, endpoint, hoặc nhúng lỗi: tài liệu vẫn
`ready`, chỉ tìm bằng từ khoá; `qdrant_point_id` null là "chưa nhúng", lần đọc sau nhúng bù.

## 6. Truy hồi

`worker_agent/documents/retrieve.py` (tool `search_documents`) và `search_passages` của api
(`POST /v1/search/documents`, tool MCP) cùng làm các bước dưới, xếp hạng chung ở `libs/language/rank.py`.

### 6.1 Câu hỏi và lọc trước truy hồi

Trước mọi xếp hạng: bộ sưu tập của Data Space, đúng `purpose` khi câu hỏi khai (BR-59); tài liệu `ready`, chưa xoá;
đoạn có hiệu lực tại `as_of`, theo hiệu lực của đoạn nếu có, không thì của tài liệu (BR-109); không trên trang `usable
= false` (BR-19); không `injection_suspected`. Agent chỉ đọc chunk đã che; route cho người được xem dữ liệu cá nhân
đọc cả chunk chưa che, và nhận thêm bộ lọc tài liệu, media, số hiệu. `search_documents` cho model viết câu hỏi thành
một câu đứng một mình (`documents/retrieval_query.py`, vai `planner`, từ câu hỏi, hội thoại và slots): cùng ngôn ngữ
với câu hỏi, tiếng Việt không dấu được viết lại có dấu, câu nối tiếp ("Còn điều 5 thì sao?") giữ điều nó mới hỏi và lấy
chủ thể của lượt trước. Model không trả lời được thì tìm nguyên câu. `make eval-retrieval RETRIEVAL_ARGS=--rewrite
model` đo đúng đường này, với `history` của các case nối tiếp.

### 6.2 Hai nửa: từ khoá và vector

Full-text Postgres (`'simple'`) chạy hai nhánh, khớp nhánh nào cũng được: chữ như đã viết trên
`to_tsvector('simple', text)` (`chunk_text_idx`), và chữ bỏ dấu trên **chỉ mục biểu thức** `chunk_text_folded_idx` =
`to_tsvector('simple', da_fold(coalesce(context_header, '') || ' ' || text))`. Không có cột `text_folded`:
`public.da_fold` là wrapper `IMMUTABLE` quanh `unaccent` (chữ thường, bỏ dấu, `đ` → `d`) vì `unaccent()` chỉ `STABLE`,
và truy vấn viết đúng biểu thức đó để planner dùng chỉ mục. Câu gõ có dấu xếp theo nhánh nguyên văn trước, câu không
dấu theo nhánh bỏ dấu trước. Câu hỏi được mở rộng bằng `context.synonym` `active` của Data Space: cụm có trong câu
kéo theo các cụm cùng đích, tối đa năm.
Nửa vector (`documents/search.py`) nhúng câu hỏi bằng endpoint đã nhúng chunk, đọc mỗi collection Qdrant chỉ ở điểm
của model hiện tại (BR-18); khi TEI trả phần sparse, dense và sparse hợp nhất trong Qdrant bằng RRF.

### 6.3 Hợp nhất, rerank và ngưỡng

Hai nửa hợp nhất bằng reciprocal rank k = 60 (agent giữ 40 đoạn, route `3 × top_k`). DI-29: khi có reranker,
mỗi nửa và hồ hợp nhất **lấy rộng** (`DOCUMENT_RERANK_POOL`, mặc định 200) để cross-encoder xếp nhiều ứng viên
hơn hẳn 40 đoạn hai nửa cho điểm cao nhất; không có reranker thì giữ 40 (thứ tự hợp nhất là chung cuộc, lấy rộng
chỉ thêm nhiễu). Reranker TEI
`bge-reranker-v2-m3` (`DOCUMENT_RERANK_URL`) khi có thì quyết định: đoạn qua khi điểm ≥ `DOCUMENT_MIN_RERANK`, xếp
theo 0,7 × điểm rerank chuẩn hoá + 0,3 × độ phủ từ của câu hỏi (tiêu đề, header gấp đôi). Không có reranker: qua khi
phủ đủ từ (`DOCUMENT_MIN_OVERLAP`) hoặc vector đủ gần (`DOCUMENT_MIN_DENSE`). Ngưỡng là biến môi trường chung mọi Data
Space; `DOCUMENT_RELAXED_FACTOR` < 1 cho hạ ngưỡng một lần trước khi trả "không thấy" (mặc định tắt).
Danh sách rỗng là "không tìm thấy trong tài liệu được phép", không phải lý do để đoán. Đoạn trả về kèm tài liệu đã thay
nó (BR-20), `table_id` của chunk tóm tắt, quãng thời gian của ghi âm. Dense và rerank tuỳ chọn, lỗi chỉ giảm recall;
`SearchServices` đếm lần gọi và lần trả lời của từng nửa để báo cáo đo biết nửa nào chạy thật (§12).

## 7. Số từ bảng tài liệu

### 7.1 table_query

`documents/table_query.py` trả một số từ một ô, không gọi mô hình. Truy hồi tìm bảng qua chunk tóm tắt; số đọc bằng
SQL từ `table_cell` của bảng logic (§4.3.1). Hàng chọn theo nhãn, cột theo đường tiêu đề (§4.3.2):
`rapidfuzz.token_set_ratio` trên chữ bỏ dấu, ≥ 80; cột chấm trung bình theo tầng, nên câu chỉ nêu "năm 2024" khớp đều
"Năm 2024 > Kế hoạch" và "> Thực hiện". Bảng một cột số không cần nêu cột. Ô ở giao hàng và cột, có số, là câu trả
lời, kèm bảng, hàng, cột, trang, khung: trích dẫn mở trang với ô được khoanh. Hai ô gần bằng điểm (trong 10 %) mà số
khác nhau thì hỏi lại với cả hai; không khớp thì "không thấy"; không đoán. Ô bị che không có số nên không được trả.

### 7.2 Bảng của bộ sưu tập thành dataset

Câu hỏi qua nhiều bảng, nhiều tài liệu cần ô dạng hàng. `documents/table_dataset.py` dựng mỗi bộ sưu tập một bảng dài
`workspace.bang_<code>_<id>`, dataset `derived` của Data Space: mỗi ô thân có số là một hàng, tên theo nhãn hàng và
đường tiêu đề như `table_query`; `is_total` tìm bằng phép cộng (`libs/tabular/layout.totals`), không bằng chữ; mỗi
hàng mang tài liệu, số hiệu, bảng, caption, trang, khung ô, hiệu lực, `origin` (§3.8). Chỉ tài liệu `ready`, chưa xoá,
có hiệu lực hôm nay, không bị thay; quyền như bộ sưu tập (BR-59). Dựng lại cả bảng, một phiên bản mới, khi tài liệu vào
(`document.indexed`) hay ra (`document.removed`). Tool `sum_document_tables` đọc bảng này: mô hình nêu hàng, cột, bảng
bằng chữ của tài liệu, không viết SQL; hàng tổng không cộng trừ khi được nêu; khác đơn vị không cộng.

### 7.3 Đối chiếu với số dữ liệu

Câu hỏi lai đọc số từ dữ liệu và từ ô; `documents/reconcile.py` so bằng luật (đơn vị, kỳ, thành viên, dung sai 0,5 %
hoặc của metric, thẩm quyền). Luật đầy đủ và cách câu trả lời dùng kết quả: [agent](agent.md) §10.4.

## 8. Trích có cấu trúc, claim, hiệu lực

### 8.1 Trích theo lược đồ

Bộ sưu tập có lược đồ trích `active` thì `documents/extraction.py` cho mô hình chính đọc các đoạn, mỗi trường một giá
trị kèm đoạn nguồn và câu trích nguyên văn. Giá trị được tính khi câu trích có trong đoạn và giá trị có trong câu
trích; không chỉ ra được thì giữ cho người duyệt với độ tin 0,5. Giá trị dưới 0,8 hoặc trường bắt buộc thiếu là issue
`low_confidence_field`; trường bắt buộc không có giá trị đã kiểm, hoặc sai kiểu, đưa bản ghi về `needs_review`. Span
ghim vào element chứa câu trích (element, trang, khung, `extractor_version`). Kiểu kiểm bằng luật
(`extracted_dataset.typed`: số theo dấu thập phân, ngày theo `date_order`, boolean); sai kiểu là `field_mismatch`.
Trường pii lưu dạng đã che. Một bản ghi mỗi tài liệu và phiên bản lược đồ. Lược đồ đang thử (`:test`) đọc trên mẫu,
không lưu bản ghi, chỉ đo `sample_accuracy` (BR-110: ≥ 95 % mới kích hoạt được).

### 8.2 Dataset trích, count_documents, đối chiếu nguồn

`documents/extracted_dataset.py` dựng `workspace.trich_<mã bộ sưu tập>_<8 hex>`, dataset `derived`, một hàng mỗi tài
liệu `ready`, chưa xoá, có hiệu lực hôm nay, không bị thay, có bản ghi mới nhất không chờ duyệt. Giá trị vào hàng khi
câu trích được tìm thấy (≥ 0,8) hoặc người đã sửa (`value_fixed`) và đọc được theo kiểu; còn lại NULL. Hàng mang nguồn
(tài liệu, bản ghi, phiên bản lược đồ, độ tin thấp nhất, `source_spans`); trường cá nhân là cột gắn nhãn dữ liệu cá
nhân, đường SQL không đưa cho mô hình. Nạp idempotent: chỉ thêm hay sửa thì upsert vào phiên bản hiện tại theo
`document_id`; có tài liệu rời đi hoặc đổi lược đồ thì phiên bản mới. Kích hoạt: `extraction_schema.activated` (≤ 500
tài liệu mỗi sự kiện), `document.indexed`, `document.removed`, `extracted_dataset.load_requested` (duyệt hiệu lực, sửa
giá trị); hết hiệu lực theo ngày thì hàng rời ở lần nạp sau, tool đếm lọc theo hiệu lực tại ngày hỏi. Tool
`count_documents` đếm, cộng, trung bình, min, max trên dataset này: mô hình chọn bộ sưu tập, phép, trường, điều kiện,
nhóm; SQL dựng bằng luật từ cột của lược đồ, chạy qua executor; kết quả luôn kèm độ phủ (trong phạm vi, đã trích, chờ
duyệt, chưa trích). Đối chiếu với bảng nguồn (`documents/cross_check.py`): `join_key` của lược đồ là `{dataset_id,
column, field}`, trường số khai `check: {column, tolerance}`. Dòng có khoá được đọc qua executor với quyền của người
tạo và người sửa cuối lược đồ (cả hai phải đọc được); lệch quá dung sai là `field_mismatch` (`reason:
differs_from_source`, không ghi giá trị nguồn) và `needs_review`. Không khoá, không dòng, hai dòng một khoá, nguồn
không trả lời: chỉ log. Cột dữ liệu cá nhân không được đối chiếu.

### 8.3 Lược đồ đề xuất

Bộ sưu tập chưa có lược đồ nào, khi đạt 3, 10 hoặc 30 tài liệu `ready`: `documents/schema_proposals.py` cho mô hình
đọc đoạn đầu của một số tài liệu và đề xuất các trường chung, mỗi trường kèm câu trích; trường chỉ giữ khi câu trích có
ở ít nhất hai tài liệu. Đề xuất là lược đồ `draft`: không ai đọc tới khi người thử và kích hoạt.

### 8.4 Claim và xung đột

`documents/claims.py` cho mô hình đọc các đoạn và trả claim: chủ thể, thuộc tính, giá trị (số kèm đơn vị, hoặc chữ),
hiệu lực, đoạn và câu trích. Claim giữ khi câu trích có trong đoạn (khớp ≥ 0,9, `documents/quotes.py`) và số có trong
câu trích. Tên đã có trong Data Space được đưa cho mô hình để cùng thứ cùng tên; so khớp sau đó là chính xác trên tên
chuẩn hoá. Claim khác giá trị với claim của tài liệu khác về cùng chủ thể, thuộc tính, hiệu lực chồng nhau: xung đột
`value` ở stage `ingest` (`conflict.detected`), steward chọn. Không có gateway thì không chạy.

### 8.5 Hiệu lực, thay thế, thay đổi giữa các bản

Tài liệu giữ `effective_from`, `effective_to`, `supersedes_id`. Lần đọc đầu, `worker_document/validity.py` tìm câu
"thay thế Quyết định/Thông tư/… số …" (regex tiếng Việt); có tài liệu `ready` cùng Data Space mang số đó thì phát
`document.validity_proposed`, worker-agent mở đề xuất cho người. Không ghi gì vào hai tài liệu tới khi người chấp nhận;
hai tài liệu cùng nhận thay một tài liệu thì người quyết. Tool `document_changes` so các bản kề nhau trên chuỗi thay
thế theo section (`documents/changes.py`: `section_path` của chunk, so chữ).

## 9. Chất lượng

### 9.1 Các loại issue

| Kind | Sinh ở | Điều kiện | Hệ quả |
| --- | --- | --- | --- |
| `low_ocr` | trang | OCR < 0,85 hoặc trang trống | `warning`; trang không dùng được |
| `low_ocr` (`unusable_share`) | tài liệu | §9.2 | `blocking`; `waiting_review` |
| `garbled_text` | element Docling, hoặc trang | ≥ 80 ký tự, > 20 % ngoài bảng chữ của locale (điều khiển, private-use, `�`, chữ không Latin) | không vào chunk |
| `garbled_text` (`docling_failed`) | tài liệu | §3.5 | không có bảng |
| `empty_chunk` | chunk | §5.3 | không ghi |
| `field_mismatch` | intake, bảng, XLSX, trích | đuôi ≠ nội dung, scale mâu thuẫn, hàng tổng lệch, sheet quá lớn, sai kiểu, lệch nguồn | ô vẫn lưu; bản ghi trích có thể về duyệt |
| `low_confidence_field` | bản ghi trích | §8.1 | người xác nhận |
| `pii_unmasked` | chunk | `keep_for_authorized` giữ dữ liệu cá nhân | người có AC06 xem |

`severity` chỉ có `blocking` và `warning`. `garbled_text`, `empty_chunk` và issue bảng được tính lại mỗi lần đọc. Đoạn trích trong `detail` luôn được che, vì hàng
chờ đọc bằng `admin_data`, không phải AC06.

### 9.2 Cổng trang không dùng được

Hơn 30 % trang không dùng được (trừ trang chỉ có bảng): handler mở `low_ocr` mức `blocking` cấp tài liệu (`reason:
unusable_share`) nếu chưa có issue blocking nào, và không nhúng gì. Người giải quyết thì `quality_issue.resolved` chạy
lại các bước sau và tài liệu vào chỉ mục; tài liệu đã được cho qua một lần không bị chặn lại.

### 9.3 Sức khoẻ kho tài liệu

`GET /v1/document-health` (theo Data Space, `?collection_id`) chỉ đếm, không trả chữ: tài liệu theo trạng thái, trang
đã đọc và không dùng được, issue mở và blocking, tài liệu bị cổng §9.2 giữ, chunk thiếu vector hay nghi chèn lệnh, tài
liệu hết hiệu lực hay bị thay, các tài liệu tệ nhất. `frontend/src/features/documents/CorpusHealthPage.tsx` hiện nó và
mở trình xem từng tài liệu; issue xử lý ở Hàng chờ chất lượng ([ui](ui.md)).

## 10. Xuất bản

### 10.1 document.indexed

Tài liệu tới `ready` thì handler ghi `document.indexed` vào `document.outbox` trong cùng giao dịch: `document_id`,
`collection_id`, `data_space_id`, `sha256`, `page_count`, `element_count`, `table_ids`, `chunk_ids`, `extractor_version`
(`docling-2.150.0+adapter-1`), `embed_model` (`bge-m3`), `quality` (`usable_pages`, `issues` đếm theo kind),
`contract_version` (`doc-export-1`).
Đường pdfminer ghi `element_count: 0`, `extractor_version: legacy-pdfminer-1`. worker-agent (`documents/indexed.py`)
trích theo lược đồ và nạp dataset trích, nạp dataset bảng, đọc claim, đề xuất lược đồ; mỗi việc idempotent.

### 10.2 API đọc và hợp đồng export

Route đọc cùng phạm vi và `purpose` như chunk: `GET /v1/documents/{id}/elements` (`?page=`, `?kind=`, phân trang theo
`order_idx`), `GET /v1/documents/{id}/tables` (thứ tự đọc), `GET /v1/tables/{id}/cells` (`?logical=true`),
`GET /v1/documents/{id}/chunks`; ngoài ra trang, phiên bản, file gốc, tìm kiếm, hàng chờ chất lượng, lược đồ trích.

`backend/libs/contracts/v1/document_export.json` (JSON Schema) là hợp đồng duy nhất cho người đọc ngoài worker (một
đội KB indexing chẳng hạn), không ai đọc MinIO trực tiếp: `indexed`, `element`, `table`, `cell`, `chunk`, `bbox` (gốc
trên trái, điểm), `decimal` (số dạng chuỗi). Thay đổi phá vỡ thì tăng `contract_version` và giữ bản cũ hai release;
test tích hợp của handler và của api kiểm theo schema này.

## 11. Kho tài liệu thử

- **DS-AW**: `deploy/docker/adventureworks-docs/`, bộ sưu tập `aw-chinh-sach-kinh-doanh` (quy định, báo cáo, thông báo
  của công ty giả định, tiếng Việt và Anh: HTML, DOCX, EML) và `aw-tai-lieu-san-pham` (tám sổ tay của mẫu AdventureWorks
  OLTP, MIT, và một chính sách PDF). `minio-init` chép file vào `da-raw-docs/adventureworks/…`; seed
  `deploy/docker/sql/v3-adventureworks-documents.sql` ghi tài liệu `ready` với trang và chunk mà `make
  adventureworks-documents` sinh bằng chính bộ đọc pdfminer, bộ che và chunker của worker-document (chỉ số hiệu, tiêu
  đề, ngày, tài liệu bị thay là khai báo tay). Seed không có element, bảng hay vector: `reprocess` đọc lại bằng đường
  đang chạy. `tests/unit/worker_document/test_adventureworks_documents.py` hỏng khi seed cũ.
- **DS-TLC**: hai từ điển dữ liệu NYC TLC trong bộ sưu tập `tlc-dictionaries`, tải lên bằng `make tlc-documents`
  (`CLAUDE.md` §1).

## 12. Đo

`make eval-retrieval` (`CLAUDE.md` §1): case nêu đoạn vàng bằng số hiệu và câu trích ngắn, không bằng chunk id, nên sống
qua chunk lại.
Bake-off Docling ở [evaluation §11](evaluation.md); bản ghi đo ở [eval/2026-11-12-baseline.md](../eval/2026-11-12-baseline.md).

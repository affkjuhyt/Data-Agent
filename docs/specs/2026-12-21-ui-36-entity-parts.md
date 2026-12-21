# UI-36: chiều và measure của thực thể trên màn Semantic models

Trạng thái: chờ duyệt

Ngày: 21/12/2026. Nền: main 5647872b5. Mục backlog: UI-36. Nối tiếp UI-30 (thay đổi thực thể qua đề xuất,
[api](../design/api.md) §8.1, D111).

## 1. Ý định

Steward thêm, sửa, bỏ chiều và measure của một thực thể trên màn Semantic models, để một bảng vừa đưa vào mô hình
(UI-30) viết được chỉ số mà không cần YAML. Mọi thay đổi qua duyệt như thực thể. Measure hay chiều mà chỉ số đang
dùng thì **khoá biểu thức** (owner 21/12, cách A): chỉ sửa được tên và đơn vị; đổi công thức là tạo measure mới rồi
tạo phiên bản chỉ số mới.

**Không làm**: `parent_dimension_id`, `value_index_enabled`, `data_element_id` (DF-36c); sửa biểu thức kèm chạy
lại chỉ số (cách B, bị loại); thay đổi YAML.

**Hỏng dù chạy được nếu**: số của một chỉ số đã chứng nhận đổi mà không có phiên bản mới; agent thấy một chiều hay
measure chưa được duyệt; bỏ một chiều mà chỉ số, từ đồng nghĩa hay hạn định nghiệp vụ còn trỏ tới.

## 2. Hiện trạng

- `context.semantic_dimension` (`code`, `name`, `expression`, `is_time`, …) và `context.semantic_measure`
  (`code`, `name`, `expression`, `aggregation` ∈ sum…last, `additivity` ∈ full/semi/none, `unit`), mỗi dòng có
  `entity_id`; `UNIQUE (data_space_id, code)`. **Không có `status`**: loader đọc mọi dòng của Data Space.
- Chỉ `semantic_yaml.import_model` ghi chúng (`measure_expression` dựng `agg(expr)`); đề xuất
  `measure_additivity` (AL-03) đổi `additivity` của một measure.
- Công thức chỉ số viết trên mã measure (`compiler.py`); `allowed_dimensions` và `filters` của phiên bản chỉ số trỏ
  chiều; từ đồng nghĩa trỏ chiều (`target_kind` dimension/value); hạn định nghiệp vụ DF-28 trỏ chiều.
- UI-30: `pending_change {action, fields, request_id, proposal_id, …}` trên thực thể, đề xuất kind `entity`,
  kiểm ở worker, `apply` có OCC; một thay đổi chờ mỗi lúc.

## 3. Cách làm

**Chiều và measure là phần của thực thể** (mẫu Aggregate: thực thể là gốc, chiều và measure chỉ đổi qua nó), dùng
nguyên đường của UI-30. Không thêm `status` cho hai bảng (sẽ phải sửa loader, compiler, YAML).

### 3.0 Loader chỉ đọc phần của thực thể `active` (sửa lỗi có sẵn)

Hôm nay `semantic/loader.py` chọn mọi `SemanticMeasure`, `SemanticDimension` của Data Space; chỉ thực thể được lọc
`active`. Danh sách chiều (`DimensionEntry`, ~L398) vào ngữ cảnh planner, nên chiều của một thực thể nháp (UI-30,
YAML) đã tới agent. Sửa: hai truy vấn lọc `entity_id` thuộc các thực thể `active` đã đọc. Test: loader không trả chiều,
measure của thực thể `draft` hay `retired`.

### 3.1 Thực thể `draft`

Thêm, sửa, bỏ chiều và measure ghi thẳng vào bảng (nhờ §3.0 agent không thấy chúng). Không phát sự kiện: bản nháp
chưa có đề xuất chờ (bị từ chối, trượt kiểm) gửi lại bằng `:submit` như UI-30 (quyết định của người viết). Đề xuất
tạo thực thể (`action: create`) kèm danh sách chiều và measure lúc gửi, để người duyệt thấy; worker kiểm biểu thức
của chúng cùng khoá. Sửa chiều, measure của bản nháp khi đang có đề xuất chờ: 409, như sửa thực thể (D111).

### 3.2 Thực thể `active`

Mỗi lần gửi là **một thay đổi của thực thể** (gửi thẳng cho bản nháp và áp đề xuất `parts` đều nâng `updated_at` của
thực thể, vì gốc đã đổi; một thay đổi chờ mỗi lúc nên không thay đổi khác nào bị lệch): không ghi bảng, đặt `pending_change` với `action:
"parts"` và `fields = {dimensions: [op…], measures: [op…]}`, mỗi op là `{op: "add"|"update"|"remove", code, …giá
trị mới}` (update kèm giá trị cũ để OCC). Một lần gửi có thể gồm nhiều op (form gom), **mỗi mã tối đa một op** (422 nếu trùng), nên thứ tự op không quan trọng. Đề xuất kind `entity`, diff
`action: "parts"`. `apply` khi chấp nhận: thêm, sửa, xoá đúng các op, trong một giao dịch; giá trị cũ của một op
update không còn khớp → `False` (`apply_failed`), không ghi phần nào.

### 3.3 Khoá (cách A) và chặn bỏ

"Đang dùng" = có chỉ số chưa `retired` mà một phiên bản chưa `retired` của nó dùng:
- measure: mã measure có trong `expression` của phiên bản (đọc như compiler đọc);
- chiều: có trong `allowed_dimensions` hoặc `filters` của phiên bản, hoặc là `time_dimension_id` của chỉ số.

Chỉ phiên bản `certified` hoặc đang `pending_review` làm khoá (số đã chứng nhận, hoặc đang được duyệt, không được
đổi dưới chân); phiên bản `draft` không khoá, xem trước của nó tự tính lại (quyết định của người viết).

Measure đang dùng: chỉ đổi được `name`, `unit`; `expression`, `aggregation`, `additivity` bị 409 (đổi `additivity`
vẫn qua đề xuất `measure_additivity` hiện có). Chiều đang dùng: chỉ đổi `name`; `expression`, `is_time` bị 409.
Bỏ bị 409 khi đang dùng (mọi phiên bản chưa `retired`, kể cả `draft`), hoặc chiều còn: từ đồng nghĩa
`active`/`pending_review`, hạn định nghiệp vụ (lá trỏ chiều theo mã trong JSON), chiều con (`parent_dimension_id`).
`value_index` của chiều bị bỏ xoá theo (FK `ON DELETE CASCADE`, chấp nhận: chỉ là chỉ mục giá trị).
Kiểm lại cùng điều kiện lúc `apply` (chỉ số mới có thể đã dùng nó trong lúc chờ).

### 3.4 Kiểm

Ở api, trước khi phát: `code` theo `^[a-z][a-z0-9_]{1,63}$` và chưa có trong Data Space (cả chiều lẫn measure, kể cả
op add khác trong cùng lần gửi); `name` 1–200; biểu thức parse được (sqlglot, phương ngữ của nguồn) và chỉ đọc
cột của bảng chính; measure: `aggregation` hợp lệ, biểu thức chưa gộp thì dựng `agg(expr)` như
`measure_expression`. Ở worker, trước khi mở đề xuất: chạy chỉ đọc `SELECT <biểu thức> FROM <bảng> LIMIT 1`
(measure: biểu thức đã gộp) trên nguồn như `_unique_keys`: phương ngữ của nguồn, chạy với danh tính người yêu cầu, nên
chính sách cột và che áp như mọi truy vấn (đọc cột ngoài quyền thì trượt kiểm); lỗi → `check_result` trượt, nêu op và lỗi, không đề
xuất, xoá `pending_change` (đúng `request_id`).

### 3.5 API (năng lực `steward`, UC-07-02)

| Route | Làm gì |
| --- | --- |
| `POST /v1/entities/{key}/parts` | Body `{dimensions: [op], measures: [op]}`, ít nhất một op; `If-Match` của thực thể. Thực thể `draft` không chờ: ghi thẳng, 200 + `EntityDetail`. Thực thể `active`: đặt `pending_change`, phát `entity.change_requested` với `action: "parts"`, 202. |

Một route cho cả ba op vì form gom nhiều thay đổi vào một đề xuất. `EntityDetail.dimensions` / `measures` thêm
`in_use: bool`, `expression`, `is_time`/`aggregation`, `additivity`, `unit` đủ để màn hiện và khoá.

### 3.6 Màn

Khung chi tiết của thực thể, cho `steward`: hai danh sách Chiều và Measure có nút thêm, sửa, bỏ trên từng dòng; các
op gom vào một khay "Thay đổi chưa gửi" với nút "Gửi duyệt" (thực thể `draft`: "Lưu"). Dòng đang dùng hiện nhãn
"đang dùng" và trường bị khoá kèm lý do: "Chỉ số <mã> dùng measure này — tạo measure mới rồi phiên bản chỉ số mới".
Khi `pending_change.action == "parts"`: danh sách hiện các op đang chờ, nút tắt. `check_result` trượt hiện lý do.

## 4. File

- api: `context/routes_semantic.py` (route, kiểm), `schemas.py`, `common.py` (hàm "đang dùng" của chiều,
  measure); catalogue `tab4.md`, `a2_endpoints.json`, a3, `test_catalogue.py` (+1); `make api-types`.
- worker: `semantic/loader.py` (§3.0), `semantic_review.py` (kiểm biểu thức, `apply` cho `parts`); `inbox/describe.py`
  (op của `parts`).
- frontend: `EntityModelPage.tsx`, khung mới `EntityParts.tsx` (danh sách, khay, form), `lib/v1/semanticLayer.ts`.
- docs: `api.md` §8.1, `ui.md` dòng Semantic models, DECISIONS (khoá biểu thức đang dùng; chiều và measure đổi qua
  thực thể); BACKLOG xoá UI-36; xoá spec này khi xong.
- Không migration (cột và kind đã có).

## 5. Kiểm thử

api: draft ghi thẳng; active không ghi bảng và đặt `pending_change`; mã trùng (kể cả trong cùng lần gửi), biểu thức
không parse, đọc cột ngoài bảng → 422; sửa biểu thức measure đang dùng → 409, sửa tên → 202; bỏ chiều có từ đồng
nghĩa → 409; đang chờ → 409; thiếu `If-Match` → 428.
worker: biểu thức lỗi khi chạy → `check_result` trượt, không đề xuất; chấp nhận áp mọi op; op update lệch → không áp
phần nào; trong lúc chờ một chỉ số bắt đầu dùng measure bị bỏ → `apply_failed`; đề xuất tạo thực thể kiểm cả biểu
thức của chiều, measure; loader thấy chiều mới sau khi áp.
frontend: khay gom op và gửi một lần; trường khoá có lý do; op đang chờ hiện và nút tắt.

## 6. Bỏ đi

Không có code cũ bị thay.

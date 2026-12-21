# DF-28 · Hạn định nghiệp vụ: bộ lọc có tên, có phiên bản, tổ hợp AND/OR/NOT, dùng lại qua nhiều metric

Trạng thái: **lõi đã làm (21/12/2026).** Chủ sản phẩm chốt cả 5 quyết định §10 theo đề xuất: Đ1 hoãn lồng,
Đ2 hoãn segment, Đ3 cột JSON, Đ4 gãy biên dịch, Đ5 backend+compiler+YAML trước (FE pha 2). Đã landing trên
nhánh `feat/df-28-business-conditions`: bảng + compiler cây AND/OR/NOT + loader (fail-closed theo Đ4, vá
cảnh báo bảo mật column-mask) + nhập/xuất YAML. **Pha 2 (DF-28 còn mở):** REST CRUD + màn dựng cây + chuyển
filter Actual/Budget DS-AW sang hạn định có tên + `business_condition_version_id[]` trên receipt.

Ngày: 21/12/2026. Lấy ý tưởng từ nghiên cứu qData (`docs/research/qdata/warehouse-modeling.md` §2.3, §3.2,
§4). **Không** đưa mã/tên lớp/prompt qData vào sản phẩm — chỉ tham chiếu thiết kế.

## 1. Vì sao có spec này

Hôm nay một bộ lọc mặc định của metric được lưu **nội tuyến** trên từng phiên bản metric:
`metric_version.filters` là một mảng JSON các điều kiện **đã định kiểu** trên một chiều
(`{dimension, op, values}`, GEN-22), ví dụ trong `deploy/docker/semantic/ds-aw.yaml`:

```yaml
filters: [{dimension: kich_ban_tai_chinh, op: "=", values: [Actual]}]   # metric "…(thực tế)"
filters: [{dimension: kich_ban_tai_chinh, op: "=", values: [Budget]}]   # metric "…(ngân sách)"
```

Trình biên dịch (`semantic/compiler.py`) nối tất cả `metric.filters` với bộ lọc của câu hỏi bằng **AND
ngầm** (compiler.py L751–768). Hệ quả:

- **Không dùng lại được.** "Chỉ Actual", "đã kích hoạt", "khách doanh nghiệp", "loại trừ nội bộ" bị gõ lại
  trong từng metric. Sửa định nghĩa phải sửa mọi metric chép nó.
- **Không có OR/NOT ở mức nhóm.** Mỗi lá chỉ `in/not_in/=/≠/</>/between/is_null`; không diễn đạt được
  `(A = x OR A = y) AND NOT B`.
- **Không có danh tính, phiên bản, duyệt riêng.** Bộ lọc không phải đối tượng — không tên, không phiên bản,
  không maker-checker, không truy vết trên receipt, không ai bảo vệ khi nhiều metric phụ thuộc.

qData mô hình hóa đúng chỗ trống này bằng "hạn định nghiệp vụ" (biz condition): bộ lọc **có tên, có phiên
bản, phân thời đoạn, tổ hợp AND/OR/NOT, có bảo vệ phụ thuộc** (`DmMetricBizCondition` + `LogicTree` +
`SegmentLogic`). Ta lấy *mô hình đối tượng* đó, nhưng **không** lấy cách họ lưu mảnh SQL thô (xem §4, §9).

## 2. Mục tiêu / không mục tiêu

**Mục tiêu.** Một "hạn định nghiệp vụ" là đối tượng first-class trong lớp ngữ cảnh: có `code`/tên, có phiên
bản + trạng thái (pending_review → certified) qua maker-checker, là **cây điều kiện đã định kiểu** tổ hợp
bằng AND/OR/NOT, được nhiều metric tham chiếu bằng `code`. Trình biên dịch dịch cây thành mệnh đề WHERE
bằng sqlglot (không ghép chuỗi SQL). Xuất/nhập YAML và chứng nhận đi theo đúng đường của relationship/metric
hiện có.

**Không mục tiêu.**
- Không nhận **SQL thô** do người dùng gõ (đó là một đường khác, AE-32; §9-A).
- Không "đông cứng" bộ lọc thành cột vật lý như qData (giữ measure/metric ảo, compile lúc hỏi; §9 rủi ro 1
  của nghiên cứu).
- Không phân thời đoạn (segment theo `beginDate/endDate`) trong v1 (§6, quyết định Đ2).
- Không đổi hợp đồng đầu ra (bất biến 16): hạn định chỉ là WHERE, không đổi cột/kiểu/đơn vị/shape.

## 3. Bất biến

> Một hạn định nghiệp vụ chỉ thu hẹp phạm vi đọc bằng các điều kiện **đã định kiểu** trên những chiều mà
> metric cho phép và người hỏi được xem. Không có mảnh văn bản nào được ghép vào SQL; mọi giá trị là literal
> do sqlglot trích dẫn. Phiên bản hạn định mà một con số đã dùng được ghi trên receipt để tái lập.

- **Bất biến 5 (OCC).** Hạn định có cột `version`; sửa bằng If-Match; không last-write-wins.
- **Bất biến 13 (kiểm quyền trước sinh).** Mọi chiều trong cây đi qua BR-81 (`allowed_dimension_ids` của
  metric) và chính sách dòng của người hỏi (AUD-02). Chiều bị chặn/che trong một hạn định được tham chiếu →
  **gãy biên dịch** (như P07 "cột bị che trong metric = gãy biên dịch"), không âm thầm bỏ (quyết định Đ4).
- **Bất biến 14 + tái lập.** Hash SQL đã phủ; thêm `business_condition_version_id[]` vào trường receipt để
  truy số về đúng định nghĩa hạn định (như metric version đã làm).
- **Bất biến 16.** Không đụng tới.
- **Maker-checker (D22).** Nhập YAML để hạn định ở `pending_review`; chứng nhận qua inbox như metric.
- **Không ghép chuỗi SQL** (bất biến của compiler): lá là điều kiện định kiểu, dịch qua `_condition` sẵn có.

## 4. Thiết kế

**Mẫu thiết kế:** **Composite** (cây đệ quy AND/OR/NOT trên các *lá* là `Filter` định kiểu sẵn có) +
**Interpreter** (dịch cây → AST sqlglot) + vòng đời **aggregate có phiên bản** y hệt `Metric`/`MetricVersion`
(maker-checker, OCC). Lá tái dùng `Filter`/`filter_of`/`check_filter`/`_condition` đã có; nhánh tái dùng
`exp.and_/exp.or_/exp.not_`. → Lượng mã mới ít, đúng tinh thần "nửa mã, cùng độ chính xác".

### 4.1 Mô hình cây điều kiện (thuần, trong `semantic/compiler.py`)

Thêm một kiểu đệ quy nhỏ bên cạnh `Filter` (L185):

```python
@dataclass(frozen=True)
class ConditionNode:
    op: str                      # "and" | "or" | "not" | "leaf"
    leaf: Filter | None = None   # khi op == "leaf"
    children: tuple["ConditionNode", ...] = ()   # khi op ∈ {and, or, not}
```

- `condition_of(raw)`: dựng cây từ JSON đã lưu; mỗi lá đi qua `filter_of` + `check_filter` (đã có); nhánh
  `not` đúng 1 con, `and/or` ≥ 1 con; độ sâu ≤ `MAX_CONDITION_DEPTH` (vd 6) để chặn cây bệnh.
- `compile_condition(node, layer, alias_for) -> exp.Expr`: `leaf` → `_condition(_qualify(dim.expr), leaf)`
  (y như L768); `and/or/not` → `exp.and_/or_/not_` trên con. Mỗi lá vẫn gọi `dimension(code)` nên mọi chiều
  phải thuộc model và được phép (tái dùng ràng buộc field-thuộc-model của §4 nghiên cứu — nhưng **theo
  danh tính chiều, không parse SQL thô**).

JSON lưu (ví dụ thay cho hai filter Actual/Budget ở §1):

```yaml
business_conditions:
  - code: kich_ban_thuc_te
    name: "Kịch bản: Thực tế"
    tree: {op: leaf, leaf: {dimension: kich_ban_tai_chinh, op: "=", values: [Actual]}}
```

### 4.2 Đối tượng first-class + vòng đời

Hai bảng trong schema `context`, soi gương `metric`/`metric_version`:

- `context.business_condition`: `id`, `data_space_id`, `code`, `display_name`, `description`, `version` (OCC),
  audit. (Danh tính + tên; định nghĩa nằm ở phiên bản.)
- `context.business_condition_version`: `id`, `business_condition_id`, `version`, `tree` (JSONB cây §4.1),
  `status` (`draft`/`pending_review`/`certified`/`broken`), audit. Chứng nhận qua maker-checker như metric.

`loader.py` nạp *phiên bản đang hiệu lực* của mỗi hạn định trong Data Space (certified, else current — đúng
quy tắc nó đã dùng cho metric, L191–195) vào một `dict[code -> ConditionNode]` đặt trong `Layer`.

### 4.3 Metric tham chiếu hạn định

`metric_version` thêm `business_condition_codes: list[str]` (cột JSON, song song `filters` cũ — **giữ
`filters` nội tuyến để tương thích ngược**). Khi biên dịch (compiler.py L757–763), ngoài `metric.filters` và
bộ lọc câu hỏi, nối thêm — bằng **AND** — cây của mỗi hạn định metric tham chiếu, lấy từ `Layer`. Một mã
tham chiếu không có trong `Layer` (chưa chứng nhận / đã xoá) → `CompileError("CONTRACT_MISMATCH", …)` (không
bỏ im lặng — bỏ một bộ lọc là đổi con số mà không khai, đúng tinh thần `filter_of`).

### 4.4 Bảo vệ phụ thuộc (lấy từ qData §3.2)

Một hạn định đang được metric (hoặc, nếu cho lồng, một hạn định khác) tham chiếu thì **cấm đổi định nghĩa,
cấm tắt, cấm xóa**; chỉ cho sửa metadata (tên/mô tả). Đổi định nghĩa = tạo **phiên bản mới** rồi để metric
trỏ sang — không sửa tại chỗ phiên bản đang được dùng. Khớp P07 và maker-checker.

### 4.5 API + YAML + FE

- `services/api/modules/context/`: route CRUD hạn định (tạo nháp, tạo phiên bản, gửi duyệt, chứng nhận qua
  inbox), kiểm capability A2, OCC If-Match, maker-checker — dùng lại khung route của metric/relationship.
- `semantic_yaml.py`: thêm khối `business_conditions:` vào xuất/nhập; nhập để `pending_review` (không chứng
  nhận gì — như relationship/synonym/glossary hiện nay).
- FE (`features/context` + `lib/v1`): trang quản lý theo `ManagePage` (UI-19) + bộ dựng cây (lá định kiểu +
  AND/OR/NOT) + ô chọn hạn định trên trình sửa metric. Dựng bằng shadcn/Tailwind (bản revamp UI). **Đề xuất
  tách pha** (quyết định Đ5): backend + compiler + YAML trước, FE là pha 2.

## 5. Tệp sẽ đụng (khi được duyệt)

- `backend/schema` (nguồn sinh) → `definitions.json` → DDL + ORM; **sửa nguồn, không sửa file sinh ra**
  (xem PL-36). Migration ở `backend/alembic` (revision mới, DDL sinh từ `alembic/sql`).
- `backend/libs/dataagent_db` (ORM sinh): hai model mới + cột `business_condition_codes` của `metric_version`.
- `backend/services/worker_agent/semantic/compiler.py`: `ConditionNode`, `condition_of`, `compile_condition`;
  `MetricVersion`/`Layer` mang hạn định; nối WHERE ở phần lắp bộ lọc (L751–768). *Lá/op tái dùng.*
- `backend/services/worker_agent/semantic/loader.py`: nạp phiên bản hạn định đang hiệu lực vào `Layer`.
- `backend/services/api/modules/context/`: route CRUD + `semantic_yaml.py` xuất/nhập.
- `frontend/src/features/context/`, `frontend/src/lib/v1/`: trang quản lý + bộ dựng cây + ô chọn (pha 2).
- `deploy/docker/semantic/ds-aw.yaml`, `ds-tlc.yaml`: thêm `business_conditions:` và **chuyển hai filter
  Actual/Budget nội tuyến sang hạn định có tên** (dogfood thực tế đầu tiên).
- Tests: §7.
- Docs: `docs/design/analytics.md` (khung measure/metric) thêm khái niệm hạn định; xóa dòng DF-28 ở
  `docs/BACKLOG.md` khi xong (commit ghi ID).

## 6. Những gì **không** làm trong v1 (và vì sao)

- **Phân thời đoạn (segment).** qData cho điều kiện đổi theo `beginDate/endDate`. Ta đã có point-in-time
  (`available_at`) và period semantics; "định nghĩa lọc đổi theo giai đoạn" là ca hiếm. **Hoãn** (Đ2).
- **Lồng hạn định trong hạn định** (một hạn định tham chiếu hạn định khác — `baseBizConditionId` của qData).
  Mạnh nhưng cần phát hiện chu trình/tự tham chiếu (qData §3.2). **Đề xuất hoãn** để v1 gọn: lá chỉ là chiều,
  nhánh chỉ là AND/OR/NOT (Đ1).

## 7. Kế hoạch kiểm thử

- Đơn vị (`tests/unit/worker_agent/test_compiler*.py`): cây AND/OR/NOT ra đúng WHERE; `not`-đúng-1-con, độ
  sâu quá hạn, op lạ → `CONTRACT_MISMATCH`; giá trị là literal (không ghép chuỗi); chiều không thuộc model →
  lỗi; mã hạn định không có trong Layer → `CONTRACT_MISMATCH`.
- Quyền (P07): metric trỏ hạn định có chiều bị che với người hỏi → gãy biên dịch (Đ4).
- Tích hợp api: CRUD + gửi duyệt + chứng nhận qua inbox; OCC If-Match; bảo vệ phụ thuộc (sửa định nghĩa khi
  đang được tham chiếu → bị chặn); roundtrip xuất→nhập YAML để `pending_review`.
- Đối chiếu: `make tlc-reconcile` và `test_adventureworks_reconciliation.py` vẫn khớp **sau khi** chuyển
  filter Actual/Budget sang hạn định có tên (chứng minh tương đương, không đổi số).
- Receipt: `business_condition_version_id[]` xuất hiện và truy được.

## 8. Những gì bị xóa

- Hai `filters:` nội tuyến của metric Actual/Budget trong `ds-aw.yaml` (chuyển sang hạn định có tên). Mã
  `filters` nội tuyến của `metric_version` **giữ nguyên** (tương thích ngược; nhiều metric vẫn cần filter
  một-lần, không đáng đặt tên).

## 9. Lựa chọn thiết kế (đã cân nhắc)

- **A — Hạn định là mảnh SQL thô + validate AST (đúng cách qData làm, `SqlConditionValidator`).** *Bỏ.* Ghép
  SQL người viết vào đầu ra compiler phá bất biến "không ghép chuỗi SQL", khó đa phương ngữ (chính rủi ro #3
  của nghiên cứu), và trùng việc với AE-32. Guard AST cho ô SQL thủ công vẫn làm, nhưng ở AE-23/AE-32, không
  ở đây.
- **B — Cây điều kiện định kiểu, đối tượng có phiên bản (chọn).** Lá tái dùng `Filter`; Composite AND/OR/NOT;
  vòng đời như metric; metric trỏ bằng `code`; compile tái dùng `_condition`. Giữ mọi bất biến, ít mã mới,
  đa phương ngữ nhờ sqlglot dựng AST. **Ta mạnh hơn qData đúng ở đây: không bao giờ chạm SQL thô.**
- **C — Chỉ mở rộng `metric_version.filters` thành nhóm AND/OR/NOT, không có đối tượng mới.** Rẻ, không bảng
  mới — nhưng mất đúng tính chất mà DF-28 cần: *có tên, có phiên bản, dùng lại qua nhiều metric, bảo vệ phụ
  thuộc*. **Bỏ** làm giải pháp chính; giữ làm phương án thu nhỏ nếu chủ sản phẩm muốn cắt phạm vi.

## 10. Quyết định chờ chủ sản phẩm

- **Đ1 — Lồng hạn định trong hạn định?** Đề xuất **hoãn** (v1: lá là chiều, nhánh là AND/OR/NOT). Lấy nếu
  muốn ngang qData, kèm phát hiện chu trình.
- **Đ2 — Phân thời đoạn (segment theo ngày)?** Đề xuất **hoãn** (đã có point-in-time + period).
- **Đ3 — Liên kết metric↔hạn định:** cột JSON `business_condition_codes` trên `metric_version` (đề xuất, gọn,
  OCC ở mức phiên bản metric) **hay** bảng nối riêng? *Lời gọi của tôi: cột JSON — xin xác nhận.*
- **Đ4 — Chiều bị che trong hạn định được tham chiếu:** **gãy biên dịch** (đề xuất, khớp P07) hay bỏ im lặng?
- **Đ5 — Phạm vi v1:** backend + compiler + YAML dogfood trước, FE (bộ dựng cây + ManagePage) là pha 2
  (đề xuất) — hay làm trọn cả FE ngay?

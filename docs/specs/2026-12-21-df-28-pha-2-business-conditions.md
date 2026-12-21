# DF-28 pha 2 — authoring, chứng nhận, dùng thật cho hạn định nghiệp vụ

Trạng thái: **2A+2C đã làm (21/12/2026)** trên nhánh `feat/df-28-pha-2`: schema (OCC qua ETag + cột receipt),
REST CRUD + A2/A3 + bảo vệ phụ thuộc, chứng nhận nhẹ qua inbox, receipt `business_condition_version_ids`,
dogfood DS-AW (reconcile khớp). **Còn pha 2B (FE)**, tách sang DF-28 (miền ui) — spec FE riêng sau.

Trạng thái (lúc duyệt): **đã duyệt (21/12/2026) — đang làm 2A+2C.** Chủ sản phẩm chốt cả 5 quyết định §9 theo đề xuất:
Đ-A chứng nhận nhẹ (pending_review→certified qua inbox), Đ-B làm 2A+2C trước — FE (2B) thành spec riêng sau,
Đ-C thêm cột OCC `version`, Đ-D thêm cột receipt `business_condition_version_ids`, Đ-E mở rộng `make approve-space`.

Ngày: 21/12/2026. Nối tiếp pha 1 (lõi đã lên main 355883b01, spec
[`2026-12-21-df-28-business-conditions.md`](2026-12-21-df-28-business-conditions.md)). Pha 1 đã có: bảng
`context.business_condition(_version)`, compiler cây AND/OR/NOT + metric trỏ mã, loader nạp bản *certified*
(fail-closed khi chiều bị che), nhập/xuất YAML. Pha 2 làm cho **người dùng tạo và chứng nhận được hạn định
trên màn hình, và dùng nó thật trong một Data Space**.

## 1. Vì sao có pha 2

Hôm nay hạn định chỉ tạo được qua `make semantic-import`, ở trạng thái `draft`, và **không có đường chứng
nhận** — loader chỉ nạp bản `certified`, nên chưa hạn định nào áp được vào câu trả lời thật (reviewer pha 1
gọi là "inert end-to-end"). Pha 2 đóng bốn khoảng trống đã hoãn:

1. **REST CRUD + chứng nhận** (maker-checker) — tạo, sửa, gửi duyệt, chứng nhận hạn định qua API + inbox.
2. **Màn hình** — trang quản lý (ManagePage) + bộ dựng cây điều kiện + ô chọn hạn định trên trình sửa metric.
3. **Dùng thật (dogfood)** — chuyển hai bộ lọc Actual/Budget nội tuyến của DS-AW sang hạn định có tên.
4. **Truy vết + OCC thật** — `business_condition_version_id[]` trên receipt; cột OCC `version` cho bảng cha.

## 2. Mục tiêu / không mục tiêu

**Mục tiêu.** Một steward tạo hạn định (nháp), gửi duyệt, người khác chứng nhận (maker-checker, BR-100);
một chỉ số chọn hạn định trên màn; hạn định đã chứng nhận áp vào câu trả lời và hiện trên receipt. Sửa định
nghĩa một hạn định đang được dùng tạo **phiên bản mới**, không đụng bản đang chạy (bảo vệ phụ thuộc).

**Không mục tiêu.** Vẫn giữ Đ1 (không lồng hạn định) và Đ2 (không segment theo ngày) của pha 1. Không phân
tích "blast radius" đầy đủ như `metric_change` (xem §9 Đ-A). Không đổi ngữ nghĩa compiler đã có.

## 3. Thiết kế

### 3A. Backend: REST + chứng nhận

**Mẫu:** mô-đun route của api modular monolith (ADR-28) — mỗi route lấy metadata + capability từ **A2
snapshot** (`backend/services/api/catalogue/`), như mọi route `/v1`. CRUD soi gương `routes_semantic.py`
(metric/relationship). Vòng đời **aggregate có phiên bản** như metric, nhưng chứng nhận theo **đường nhẹ của
relationship/synonym** (pending_review → certified qua inbox), không phải proposal `metric_change` có impact
(Đ-A).

Route (A2 capability trong ngoặc, theo nhóm context hiện có):
- `GET /v1/business-conditions` (A1 đọc) — liệt kê, lọc theo trạng thái, tìm theo code/label; keyset page.
- `GET /v1/business-conditions/{id}` — chi tiết + các phiên bản.
- `POST /v1/business-conditions` (A2 ghi) — tạo hạn định + phiên bản 1 `draft`.
- `POST /v1/business-conditions/{id}/versions` — phiên bản mới (BR-26: đổi định nghĩa = version mới).
- `PATCH /v1/business-conditions/{id}` (If-Match, OCC) — sửa metadata (label/description); **không** đổi
  được `tree` của phiên bản đang chạy.
- `POST /v1/business-conditions/{id}/versions/{v}:submit` — nháp → `pending_review`.
- Chứng nhận: **dùng inbox sẵn có** — gửi duyệt tạo một mục cần người thứ hai chấp nhận (BR-100); chấp nhận
  → `certified` + `valid_from`, bản `certified` cũ thành `superseded`. Cơ chế: một `proposal` kind mới
  `business_condition_change` đăng ký ở `worker_agent/proposals.py` (dòng `("business_condition",
  "business_condition_id")`) + handler `business_condition_changes.apply` (soi gương `metric_changes.apply`
  nhưng **không** có `diff.preview/impact`, chỉ set certified). Route `:submit` ghi proposal qua outbox như
  các module khác.

**Bảo vệ phụ thuộc** (lấy từ qData, pha 1 §4.4): trước khi sửa `tree`/tắt/xoá một hạn định, đếm metric có
`code` trong `business_condition_codes` (query `context.metric_version`). Đang được dùng → 409/422, chỉ cho
sửa metadata; đổi định nghĩa thì tạo version mới rồi trỏ metric sang.

**OCC (Đ-C — đã đổi khi làm):** KHÔNG thêm cột `version` riêng. `etag.py` cố ý làm OCC bằng ETag +
`updated_at` + khóa dòng cho mọi context asset ("without a version column on each table"), nên hạn
định theo đúng mẫu đó: `/v1/business-conditions/{id}` vào `etag.REQUIRED`, `PATCH` khóa dòng rồi
`still_current(updated_at)` (bất biến 5). Chỉ migration cột receipt dưới đây (**nhớ bẫy PL-36** — sửa tay `source/tab3b.md` + ORM + DDL
baseline, xem [[df-28-business-conditions]]).

**Receipt (Đ-D):** `loader` mang `code → business_condition_version_id`; `compiler.compile_metric` trả thêm
`business_condition_version_ids` (các hạn định thực sự áp); `turn/persist.py` ghi vào cột mảng mới
`qa.answer_receipt.business_condition_version_ids` (migration + hand-edit schema). Truy số về đúng định
nghĩa hạn định.

### 3B. Frontend (shadcn/Tailwind sau `design-system/`, React Aria cho overlay; UI revamp)

- **Trang quản lý** `features/context/BusinessConditionsPage.tsx` trên `design-system/ManagePage.tsx` (đã
  có): danh sách + CRUD + phân trang + lọc trạng thái + tìm (UI-19). Lib `lib/v1/businessConditions.ts`
  (typed `api.GET/POST/PATCH`), `make api-types` sau khi api đổi.
- **Bộ dựng cây** `features/context/ConditionTreeEditor.tsx`: thêm/xoá nút AND/OR/NOT, lá chọn chiều +
  op + giá trị (tái dùng ô bộ lọc của trình sửa metric nếu có); xem trước cây; validate client nhẹ, server
  là nguồn chuẩn. Không nhập SQL thô.
- **Ô chọn trên trình sửa metric**: thêm trường "Hạn định" (chọn nhiều code đã certified) vào màn Chỉ số
  (`metric*.ts` + màn tương ứng).

### 3C. Dogfood DS-AW

Chuyển 2 metric Actual/Budget trong `deploy/docker/semantic/ds-aw.yaml` sang `business_conditions:` có tên
(pha 1 đã thêm cú pháp). Vì loader chỉ nạp `certified`, cần một bước **chứng nhận** sau import: dùng đường
inbox mới (hoặc mở rộng `make approve-space` để gồm `business_condition_change`). Khi đó
`test_adventureworks_reconciliation.py` phải vẫn khớp — chứng minh tương đương, không đổi số. Đây là bước
xác nhận end-to-end mà pha 1 chưa chạy được.

## 4. Tệp sẽ đụng (khi duyệt)

- `backend/services/api/modules/context/`: route + service hạn định (mới), đăng ký router; `semantic_yaml`
  đã xong pha 1.
- `backend/services/api/catalogue/`: khai báo các endpoint mới + capability (A2 snapshot).
- `backend/services/worker_agent/`: `business_condition_changes.py` (apply), đăng ký kind ở `proposals.py`,
  nối ở `main.py` dispatch; `semantic/loader.py` (mang version_id), `semantic/compiler.py` (trả version_ids),
  `turn/persist.py` (ghi receipt).
- `backend/schema/csdl/source/tab3b.md` + ORM + `alembic/sql/dataagent.sql` + migration `v3_0104`,`v3_0105`
  (cột OCC `version`; cột receipt `business_condition_version_ids`) — hand-edit theo PL-36.
- `frontend/src/features/context/`, `frontend/src/lib/v1/businessConditions.ts`, màn Chỉ số.
- `deploy/docker/semantic/ds-aw.yaml`.
- Tests: §6. Docs: `docs/design/context.md`/`analytics.md` (đường chứng nhận), xoá dòng BACKLOG DF-28 khi xong.

## 5. Bất biến

Giữ nguyên pha 1 (không SQL thô, fail-closed khi chiều bị che, compiler là nơi xác thực cây). Thêm:
- **Bất biến 5 (OCC)** nay có cột `version` thật trên bảng cha; `PATCH` If-Match.
- **Maker-checker (BR-100, invariant "LLM đề xuất + người quyết"):** chứng nhận cần người thứ hai; import và
  API chỉ tạo `draft`/`pending_review`.
- **Tái lập:** `business_condition_version_ids` trên receipt.

## 6. Kế hoạch kiểm thử

- API tích hợp: CRUD; OCC If-Match 409; submit → pending_review; chứng nhận qua inbox → certified + bản cũ
  superseded; **bảo vệ phụ thuộc** (sửa tree/tắt/xoá khi đang được metric dùng → bị chặn; sửa label thì
  được); capability A2 (thiếu quyền → 403).
- Worker: `business_condition_changes.apply` set certified đúng; `proposal.decided` định tuyến đúng kind.
- Compiler/loader: `compile_metric` trả `business_condition_version_ids` đúng bản đang áp.
- Receipt: số áp hạn định mang `business_condition_version_ids`, truy được.
- Dogfood: `make adventureworks` + chứng nhận + `test_adventureworks_reconciliation.py` vẫn khớp.
- FE: vitest cho `ConditionTreeEditor` (dựng/sửa/xoá nút, không cho cây hỏng) + trang danh sách.
- migrate suite: `test_structure` đếm +0 bảng (chỉ thêm cột), `test_orm` khớp; cột OCC + receipt có mặt.

## 7. Những gì bị xóa

Hai `business_conditions`-khối-tạm? Không — pha 1 đã thêm cú pháp. Xoá: 2 `filters:` nội tuyến Actual/Budget
trong `ds-aw.yaml` (chuyển sang hạn định có tên). `metric_version.filters` nội tuyến giữ nguyên (tương thích).

## 8. Thứ tự làm (có thể tách spec con)

Ba khối khá độc lập; FE phụ thuộc API. Đề xuất: **2A (backend + chứng nhận + OCC + receipt) → 2C (dogfood,
xác nhận end-to-end) → 2B (FE)**. Nếu chủ sản phẩm muốn, tách 2B thành spec con riêng (nó lớn và thuần FE).

## 9. Quyết định chờ chủ sản phẩm

- **Đ-A — Đường chứng nhận:** nhẹ kiểu relationship (pending_review → certified qua inbox, **đề xuất**) hay
  giàu kiểu `metric_change` (có preview tác động: những metric/câu trả lời bị ảnh hưởng)? Nhẹ trước, giàu để
  sau nếu cần thấy blast radius.
- **Đ-B — Phạm vi pha 2:** làm trọn 2A+2B+2C trong một đợt, hay chỉ **2A+2C** (dùng được qua API + dogfood)
  rồi FE (2B) thành spec/đợt riêng? *Đề xuất: 2A+2C trước, 2B spec riêng* — vì 2B lớn và thuần FE.
- **Đ-C — OCC bảng cha:** ~~thêm cột `version`~~ **đã đổi khi làm:** dùng ETag + `updated_at` + khóa dòng
  như mọi context asset (`etag.py` cố ý không có cột version-per-table); không thêm cột `version`. — thêm cột `version` cho `business_condition` (**đề xuất ban đầu**) hay định tuyến OCC qua
  bảng version?
- **Đ-D — Receipt:** thêm cột `qa.answer_receipt.business_condition_version_ids` (**đề xuất**) — xác nhận là
  đáng, dù `sql_sha256` đã tái lập được số.
- **Đ-E — Dogfood chứng nhận:** mở rộng `make approve-space` để gồm `business_condition_change` (**đề xuất**,
  một đường duyệt chung) hay một `make` target riêng?

# DF-28 pha 2B (FE) — màn hạn định nghiệp vụ + bộ dựng cây điều kiện

Trạng thái: **đã duyệt (21/12/2026) — đang làm.** Chốt §8: Đ1 cây đầy đủ AND/OR/NOT; Đ2 Field trong dialog Create/Edit chỉ số; Đ3 client gộp `lib/v1/semanticLayer.ts`; Đ4 menu "Hạn định" cạnh Chỉ số.

Ngày: 21/12/2026. Nối tiếp pha 2A/2C (backend đã lên main: REST `/v1/business-conditions`, chứng nhận qua
inbox, receipt, dogfood DS-AW). Pha 2B là phần **giao diện** còn lại của DF-28 (dòng BACKLOG DF-28, miền ui).

## 1. Vì sao có pha 2B

Hạn định nghiệp vụ hiện chỉ tạo/sửa được qua YAML (`make semantic-import`) hoặc gọi REST trực tiếp. Steward
cần **màn hình** để: xem danh sách hạn định, tạo/sửa định nghiệp (cây điều kiện) mà không phải viết JSON tay,
gửi duyệt, và gắn hạn định vào chỉ số. Backend đã sẵn: liệt kê, tạo, tạo phiên bản, sửa metadata (OCC
If-Match), `:submit`, ngừng dùng (bảo vệ phụ thuộc); chứng nhận ở màn Hộp thư (inbox) sẵn có.

## 2. Mục tiêu / không mục tiêu

**Mục tiêu.** Một trang quản lý hạn định (CRUD + lọc/tìm/phân trang) theo `design-system/ManagePage`/`tableView`
như `DataElementsPage`; một **bộ dựng cây điều kiện** (lá định kiểu + AND/OR/NOT, không nhập SQL thô); một ô
chọn hạn định (đã certified) trên trình sửa chỉ số. Giao diện theo shadcn/Tailwind sau `design-system/`
(React Aria cho overlay), không kit khác (working-rules §7).

**Không mục tiêu.** Không màn chứng nhận riêng (dùng inbox sẵn có). Không lồng hạn định (Đ1 hoãn) — bộ dựng
cây vẫn cho AND/OR/NOT trên lá, nhưng lá chỉ là điều kiện chiều, không trỏ hạn định khác. Không segment theo
ngày (Đ2 hoãn).

## 3. Thiết kế

**Mẫu:** trang danh sách theo `tableView` (SortableTh/TablePager/TableToolbar/useTableView) + `Dialog` +
`useV1`/`useV1Mutation`, soi gương `DataElementsPage.tsx`. Client gọi api gõ kiểu qua `lib/v1` (openapi
`schema.ts`), đặt trong `lib/v1/semanticLayer.ts` (nơi data element đã ở). `make api-types` sau khi backend
đổi (pha 2A đã thêm endpoint; chạy lại để `schema.ts` có chúng).

### 3A. `features/semantics/BusinessConditionsPage.tsx`

Danh sách hạn định của Data Space: cột **Mã · Tên · Trạng thái (bản đang dùng) · Dùng bởi N chỉ số · Sửa lần
cuối**; thanh công cụ tìm (`q`) + lọc trạng thái; phân trang keyset. Nút "Tạo hạn định" mở dialog. Mỗi dòng:
mở chi tiết (các phiên bản + `used_by_metric_ids`), các hành động theo trạng thái bản mới nhất: **Sửa định
nghĩa** (tạo phiên bản mới), **Gửi duyệt** (`:submit` bản nháp), **Ngừng dùng** (chặn 409 khi đang được dùng →
hiện lý do). OCC: giữ ETag từ GET, gửi `If-Match` khi PATCH (như `lib/v1/client.ts` đã làm cho context asset).

### 3B. `features/semantics/ConditionTreeEditor.tsx` (phần mới cốt lõi)

Soạn `tree` (cùng hình dạng backend: `{op: and|or|not|leaf, leaf?, children?}`) bằng component đệ quy:
- **Nút nhánh** `and`/`or`: danh sách con, nút "+ Thêm điều kiện" / "+ Thêm nhóm"; đổi and↔or bằng toggle.
- **Nút `not`**: đúng một con.
- **Lá**: chọn **chiều** (từ các chiều của Data Space), **toán tử** (`in`, `not_in`, `=`, `!=`, `<`, `>`,
  `<=`, `>=`, `between`, `is_null`, `is_not_null`), và **giá trị** tuỳ toán tử (danh sách thành viên cho
  in/not_in; một ô cho so sánh; hai ô cho between; không ô cho is_null) — khớp `Filter` định kiểu của compiler.
- Validate client nhẹ (lá phải có chiều + đủ giá trị; `not` một con; không rỗng); **server là nguồn chuẩn**
  (tạo/sửa trả 422 nếu cây sai hoặc chiều ngoài Data Space). Không ô nhập SQL.
- Mặc định mở ở một lá đơn (ca phổ biến, như dogfood Actual/Budget); người dùng thêm AND/OR/NOT khi cần.

Dùng `Select`/`Input`/`Button`/`Menu`/`Field` của `design-system`; chiều lấy từ semantic model của Data Space
(`lib/v1/semanticLayer` entities/dimensions, như trình sửa chỉ số đọc).

### 3C. Ô chọn hạn định trên trình sửa chỉ số

Thêm một `Field` "Hạn định" vào `CreateMetricDialog.tsx` và `EditMetricDraftDialog.tsx`: multi-select các hạn
định **đã certified** của Data Space (hiện mã + tên), ghi vào `business_conditions: [code]` của
`MetricVersionCreate`/`definition`. Chỉ hiện bản certified (khớp loader).

## 4. Tệp sẽ đụng (khi duyệt)

- Tạo: `frontend/src/features/semantics/BusinessConditionsPage.tsx`, `ConditionTreeEditor.tsx`
  (+ `BusinessConditionDialog.tsx` nếu tách dialog tạo/sửa), và test `*.test.tsx` (vitest).
- Sửa: `frontend/src/lib/v1/semanticLayer.ts` (+ hàm list/get/create/version/submit/patch/retire),
  `frontend/src/lib/v1/schema.ts` + `openapi.json` (qua `make api-types`),
  `CreateMetricDialog.tsx`, `EditMetricDraftDialog.tsx` (ô chọn hạn định),
  điều hướng/menu tới trang mới (`components/shell`), có thể `MetricPage.tsx` (hiện hạn định chỉ số áp).
- Không đụng backend (pha 2A đã xong).

## 5. Bất biến / ràng buộc

- shadcn/Tailwind sau `design-system/`, React Aria overlay; không kit khác (working-rules §7, [[ui-revamp-2026-12]]).
- Không SQL thô trong bộ dựng cây; server xác thực (fail-closed giữ từ backend).
- OCC If-Match khi PATCH (DF-18) — client gửi ETag của GET gần nhất.
- Màn danh sách theo `ManagePage`/`tableView` (UI-19), không tự dựng bảng.

## 6. Kiểm thử

- vitest: `ConditionTreeEditor` (thêm/xoá nút and/or/not, lá đổi toán tử đổi ô giá trị, chặn cây rỗng/`not`
  nhiều con, xuất đúng `tree` JSON); `BusinessConditionsPage` (liệt kê, lọc, tạo gọi api, ngừng dùng khi đang
  dùng hiện lỗi 409, OCC gửi If-Match); ô chọn hạn định ghi `business_conditions` vào payload metric.
- Kiểm hình bằng harness screenshot (MSW + fake Keycloak, [[screenshot-harness]]) cho trang + dialog + cây.
- `make frontend-lint` (tsc strict, prettier, knip) + `make frontend-test` xanh.

## 7. Thứ tự làm

`make api-types` trước (để `schema.ts` có endpoint 2A) → client `lib/v1/semanticLayer` → `ConditionTreeEditor`
(TDD vitest) → `BusinessConditionsPage` + dialog → ô chọn trên trình sửa chỉ số → điều hướng → kiểm hình.

## 8. Quyết định chờ chủ sản phẩm

- **Đ1 — Bộ dựng cây:** làm **đầy đủ AND/OR/NOT đệ quy** ngay (đề xuất, khớp backend) hay chỉ **danh sách lá
  nối AND** ở v1 (đơn giản hơn, phủ dogfood) rồi thêm OR/NOT sau?
- **Đ2 — Ô chọn hạn định trên chỉ số:** thêm `Field` vào Create/Edit metric dialog (đề xuất) hay một bước/khu
  riêng? (Lưu ý: dialog sửa metric hiện chưa sửa `filters`/`dimensions`; thêm hạn định là trường đầu tiên loại
  "phạm vi" ở đó.)
- **Đ3 — Chỗ client:** gộp vào `lib/v1/semanticLayer.ts` (đề xuất, như data element) hay tách
  `lib/v1/businessConditions.ts`?
- **Đ4 — Điều hướng:** đặt "Hạn định" ở đâu trong menu app Dữ liệu/Ngữ cảnh (cạnh Chỉ số / Chuẩn dữ liệu)?

# Quản trị: kiểm toán năm khu vực và thiết kế lại

Trạng thái: chờ duyệt

Ngày: 28/12/2026. Nền: main c1e046282. Phạm vi: app Quản trị (`frontend/src/routes.tsx` `ROUTE_MAP.admin`,
`features/admin-access/`, `features/admin-platform/`, `features/admin/`) và các module api phía sau
(`modules/org`, `governance`, `audit`, `integration`, `monitor`), đối chiếu [ui](../design/ui.md) §4.2 và
[PRODUCT](../PRODUCT.md) §9.

Spec song song (không đặc tả lại ở đây): nhà cung cấp AI (`docs/specs/2026-12-28-ai-providers.md`, nhánh
`feat/admin-ai-providers`) và UI chung của Quản trị (nhánh `fix/admin-ui-common`), xem §10.

## 1. Ý định

Chủ sản phẩm thấy Quản trị chưa dùng được: thiếu date picker, bảng không vừa màn, bộ lọc xuống dòng sớm, không tải
được Excel, phân quyền rối, Tích hợp và Giám sát không rõ để làm gì. Năm người kiểm (vai phòng CNTT) đọc mã và màn
của từng khu vực. Spec này gom kết quả: hiện trạng, phát hiện, thiết kế lại, kế hoạch theo đợt và các quyết định
chủ sản phẩm cần chốt trước khi sửa phần còn lại.

Kết luận một dòng: **backend chặt nhưng màn không thể hiện được nó**, và có ba lời hứa sai về bảo mật (cấp quyền
rộng hơn quyền xin, bốn cờ "chính sách mặc định" không ai thực thi, giám sát xanh khi dịch vụ chết).

## 2. Cách đọc

- Mức: **Cao** (sai quyền, mất dữ liệu, luồng không chạy), **TB** (thiếu chức năng, gây hiểu sai), **Thấp**.
- Công: **S** ≤ 1 ngày, **M** 2–4 ngày, **L** ≥ 1 tuần.
- **Ngay** = sửa được không cần quyết định (đợt 0, §11). **Q<n>** = chờ quyết định ở §12.
- Bằng chứng là `đường-dẫn:dòng` ở main c1e046282; đường dẫn backend bỏ tiền tố `backend/services/api/` khi rõ.
- Một phát hiện hai người kiểm cùng thấy chỉ ghi một lần.

## 3. Tóm tắt

Số đếm theo từng người kiểm, trước khi gộp phát hiện trùng.

| Khu vực | Cao | TB | Thấp | Gốc rễ |
| --- | --- | --- | --- | --- |
| Người dùng, vai trò, yêu cầu quyền | 6 | 12 | 3 | Steward là người vận hành chính nhưng không vào được Quản trị; admin vào được nhưng không có quyền trong space; vòng yêu cầu quyền không có consumer |
| Data Space, chính sách dữ liệu | 10 | 5 | 2 | Màn chủ yếu chỉ đọc; PUT thay cả danh sách thành viên; cờ mặc định và gán nguồn không có tác dụng |
| Tích hợp, giám sát | 6 | 10 | 3 | Không adapter IdP/OpenBao nên mọi thao tác ghi 503; Prometheus chỉ thấy 4 target, không alert rule |
| Kiểm toán, quyền riêng tư | 7 | 11 | 2 | Bản xuất không có đường tải; nhật ký chỉ 50 dòng, ngập `api.*`; DSR trả 501 |
| UI chung | 3 | 9 | 3 | Không màn admin nào dùng `ManagePage`; không có DatePicker; tải CSV viết lại 5 lần |

## 4. Người dùng, vai trò, yêu cầu quyền

### 4.1 Mô hình quyền như mã đang chạy

| Lớp | Hiện trạng | Nơi |
| --- | --- | --- |
| Capability | 14: `ask`, `view_detail`, `upload`, `prepare_data`, `admin_data`, `steward`, `approve`, `create_skill`, `run_agent`, `create_agent`, `writeback`, `admin`, `compliance`, `audit_read`. Không có `view_aggregate`, `view_pii`, `publish` | `kernel/auth.py:33-50` |
| Vai trò | `org.role` = mảng capability; seed AC01…AC10 | `modules/org/bootstrap.py:54-71` |
| Cấp tổ chức | `user_role` còn hạn (nguồn group_mapping, emergency, manual) + group_mapping không gắn space | `modules/org/identity.py:69-80` |
| Cấp space | Chỉ khi có `X-Data-Space` và là thành viên còn hạn; trừ `admin`, `compliance`, `audit_read` | `identity.py:144-155` |
| Phạm vi dòng | `data_space_member.row_scope {cột: [giá trị]}` áp `IN`; `governance.access_policy` chỉ thu hẹp thêm (BR-137) | `worker_agent/query/scope.py` |
| Tách nhiệm vụ | BR-136: `approve` và `compliance` không cùng người trong một space; `two_people()` chặn tự duyệt trừ khi tổ chức bật | `modules/org/admin/grants.py:97-120`, `kernel/approval.py:17-31` |
| Yêu cầu quyền | Xin capability + lý do + hạn ≤ 90 ngày; steward approve/narrow/reject; duyệt tạo `data_space_member source=access_request` | `modules/org/admin/access.py` |
| Khẩn cấp | `user_role` ≤ 24 giờ, người duyệt thứ hai; có route, không có màn | `modules/org/admin/users.py:471-551` |

### 4.2 Phát hiện

| ID | Mức | Phát hiện | Bằng chứng | Đề xuất | Công |
| --- | --- | --- | --- | --- | --- |
| N-1 | Cao | Duyệt cấp thừa: xin `view_detail` thành steward (AC03, kèm `approve`), xin `run_agent` thành AC09 (kèm `create_agent`, `create_skill`); `:decide` không kiểm BR-136 | `access.py:209-224` (`_role_for` lấy role nhỏ nhất chứa quyền), `bootstrap.py:54-71` | Cấp đúng quyền đã xin (Q1); gọi `grants.conflicts` như `put_members`; property test: capability được cấp ⊆ NARROWER[xin] ∪ {ask} | M |
| N-2 | Cao | Yêu cầu `view_detail` không ai quyết định được: cần một người giữ cả `steward` (trong space) và `compliance` (cấp tổ chức), BR-136 cấm | `a2_endpoints.json` (`:decide` = steward), `access.py:182,259-262`, `identity.py:155` | Máy trạng thái hai bước `pending → awaiting_compliance → approved/narrowed/rejected`; route `:compliance-decide` không cần `X-Data-Space` (Q2) | M |
| N-3 | Cao | Không ai dùng được hàng chờ: steward không thấy app Quản trị; admin chỉ thấy yêu cầu của mình và bị 403 khi quyết; hàng chờ lọc theo space ở sidebar | `components/shell/AppShell.tsx:36,73-75`, `access.py:81-95`, `lib/v1/client.ts:198` | Yêu cầu quyền vào "Chờ bạn"; GET trả mọi yêu cầu của các space người gọi giữ steward (theo membership, không theo header); admin chỉ đọc (Q3) | M |
| N-4 | Cao | Sự kiện `access_request.*` không có consumer: không mục Chờ bạn, không thông báo, không hết hạn, không huỷ; `AccessDenied` hứa có | `access.py:189-203,330-341`, `worker_agent/main.py:141-160`, `features/access/AccessDenied.tsx` | Handler ở worker-agent: tạo mục HITL cho steward + backup với `due_at`; báo người xin khi đổi trạng thái; timer chuyển `expired`; `POST :cancel`. Trước đó sửa câu trên `AccessDenied` (Ngay) | M |
| N-5 | Cao | Thêm thành viên 422 khi danh sách có dòng hết hạn hoặc người đã nghỉ | `MemberAddDialog.tsx:88-106`, `spaces.py:310-336` | Ngay: chỉ gửi dòng `manual` còn hạn; backend chỉ kiểm dòng mới/đổi, lỗi tiếng Việt | S |
| N-6 | Cao | PUT thay cả danh sách thành viên, không OCC; bấm khi danh sách chưa tải xoá mọi dòng manual; space > 500 dòng mất phần ngoài trang đầu | `spaces.py:403-534`, `DataSpaceMembers.tsx:48-50,154-158`, `adminAccess.ts:25` | Ngay: tắt nút khi chưa có danh sách. Sau: `POST/PATCH/DELETE /members/{id}` có `If-Match` (Q7) | M |
| N-7 | TB | Thành viên chỉ có "Thêm": không sửa, không thu hồi, không hạn, không tìm/lọc/phân trang; ẩn dưới 1280px | `DataSpaceMembers.tsx:72-74,121,126-133`, `MemberAddDialog.tsx:104` | `ManagePage` thành viên (cột người/nhóm, loại, vai trò, phạm vi dòng, hạn, nguồn); menu Sửa/Thu hồi; dòng `group_mapping` chỉ đọc; ma trận sang tab riêng | M |
| N-8 | TB | Steward không phải admin mở hộp thoại thì danh sách người trống; hộp thoại cho chọn vai trò cấp tổ chức rồi 403 | `MemberAddDialog.tsx:36-37,133-135`, `directory.py:65-73,109-161` | Ngay: combobox qua `GET /v1/principals?q=`; lọc `org_wide=true`; áp cho `InviteDialog` | S |
| N-9 | TB | Ma trận quyền vẽ capability không tồn tại, trạng thái "cần duyệt" giả, luật viết cứng, thiếu capability thật, đếm nhóm là 1 người | `directory.py:285-341`, `adminAccess.ts:263-273` | Sinh cột từ `CAPABILITIES`, nhóm Dùng / Dựng / Quản lý dữ liệu / Quản trị space; chỉ vai trò `org_wide=false`; luật đọc từ `access_policy` đang bật | M |
| N-10 | TB | Bảng người dùng gộp vai trò tổ chức và vai trò trong space thành một chuỗi; bộ lọc vai trò lấy tổ hợp chuỗi; dòng không bấm được dù api có `grants` theo nguồn | `adminAccess.ts:128-153`, `UsersPage.tsx:152-160,215-253`, `users.py:183-208` | `ManagePage`; cột vai trò tổ chức (chip), số Data Space (tooltip "DS-AW: Steward"), hạn sớm nhất, đăng nhập cuối; Drawer "Quyền hiệu lực" | M |
| N-11 | TB | Không tạo, vô hiệu hoá, gán vai trò tổ chức; không màn ánh xạ nhóm, truy cập khẩn cấp; đồng bộ AD và mời trả 501, người mới đăng nhập bị 403 mãi | `directory.py:243-267`, `users.py:344-465,471-551`, `kernel/auth.py` | Đường cấp phát (Q4); `PATCH /v1/admin/users/{id}` (status, lý do); `POST/DELETE …/roles`; `GET /v1/admin/group-mappings` + tab "Nhóm AD → vai trò" có xem trước; dialog khẩn cấp | L |
| N-12 | TB | Nút Cấp/Từ chối/Cấp hẹp hiện với mọi người, kể cả người xin; không báo cần Tuân thủ | `AccessRequestsPage.tsx:180-197`, `adminAccess.ts:469` | Ngay: chỉ hiện khi người xem có `steward` ở space và không là người xin; chip "Cần Tuân thủ duyệt" | S |
| N-13 | TB | Tên người xin hiện "Người dùng" khi steward không phải admin | `adminAccess.ts:549,582-616` | Ngay: đặt tên qua `GET /v1/principals?id=…` | S |
| N-14 | TB | Hàng chờ chỉ `pending`: không lịch sử, lọc, tìm, phân trang; không "Yêu cầu của tôi"; "Cấp hẹp" không chọn phạm vi dòng | `AccessRequestsPage.tsx:51-53,279-285,327-333`, `access.py:69-75` | `ManagePage` ba tab Chờ tôi / Đã quyết định / Tôi đã gửi; cột SLA; `RowScopePicker` trong "Cấp hẹp" | M |
| N-15 | TB | Bật "Cho phép tự duyệt" thì steward tự duyệt yêu cầu quyền của mình; công tắc đặt trên trang người dùng, không nói áp cho bước nào | `access.py:252-256,355-361`, `SelfApprovalSwitch.tsx:57-63` | Cấp quyền luôn hai người (Q5); công tắc sang "Tổ chức · Phê duyệt" kèm danh sách bước | S |
| N-16 | TB | Audit đổi thành viên chỉ ghi id dòng đã xoá cứng | `spaces.py:468-474,519-531` | Ngay: before/after đủ trường, một audit mỗi dòng (`data_space_member.created/updated/removed`) | S |
| N-17 | TB | "Mô phỏng quyền" bỏ qua membership và `row_scope`, chỉ admin gọi được dù mở từ trang steward | `governance/policies.py:893-990`, a2 `POST /v1/permissions:simulate` = admin | Ghép đủ lớp membership → capability → row_scope → PII → access_policy, hiện "vì sao"; mở cho steward của space | M |
| N-18 | TB | Danh sách lấy 500 dòng rồi bỏ `next_page_token`; số đếm sai khi vượt | `adminAccess.ts:25,155-160,384-392`, `kernel/pagination.py:28` | Phân trang và tìm phía server (`q`, `status`, `kind`, `group`, `data_space_id`); xem C-3 | M |
| N-19 | Thấp | Dialog "Cấp hẹp" ghi hạn tới ngày xin, api tính từ lúc duyệt | `AccessRequestsPage.tsx:325`, `access.py:284-287` | Ngay: "hiệu lực N ngày từ lúc duyệt, tới …" | S |
| N-20 | Thấp | Nút Thêm thành viên và Mô phỏng hiện khi không phải steward | `DataSpaceMembers.tsx:48,64-76` | Ngay: `canManage` = space có `steward`; không thì disable kèm lý do | S |
| N-21 | Thấp | Phạm vi dòng chỉ một cột, chỉ 10 giá trị phổ biến nhất | `RowScopePicker.tsx:33-35,89-100`, `worker_agent/schema_scans.py:43` | Combobox nhiều giá trị có tìm, nhập tự do có kiểm tồn tại; "+ Thêm điều kiện cột" | M |

## 5. Data Space, chính sách dữ liệu

### 5.1 Hiện trạng

| Màn | Có | Thiếu |
| --- | --- | --- |
| Data Space | Danh sách, form tạo (tên, người phụ trách, nguồn, 4 cờ mặc định) | Sửa, chuyển trạng thái (`TRANSITIONS`), lưu trữ, người dự phòng (BR-143 đòi khi `active`), sửa mã |
| Thành viên | Thêm (xem §4.2) | Sửa, thu hồi, hạn, OCC |
| Chính sách | Xem, mô phỏng, chạy thử, tắt | Tạo, sửa, bật (backend đã có `createPolicy`, `activatePolicy` hai người) |
| Thực thi | Worker viết lại SQL theo dòng/cột/che (`worker_agent/query/scope.py`) chắc chắn | Phát hiện xung đột; màn nói chính sách áp cho ai, bảng nào |

### 5.2 Phát hiện

N-5, N-6, N-9 cũng thuộc khu vực này (người kiểm thứ hai thấy cùng lỗi).

| ID | Mức | Phát hiện | Bằng chứng | Đề xuất | Công |
| --- | --- | --- | --- | --- | --- |
| D-1 | Cao | Phạm vi dòng áp lên mọi bảng, kể cả bảng không có cột đó: truy vấn lỗi cột không tồn tại hoặc "ambiguous"; màn hứa khác | `RowScopePicker.tsx:8-13`, `worker_agent/query/scope.py:520-565` | Chỉ thêm điều kiện cho bảng có cột (column_meta); bảng thiếu cột theo Q8; màn liệt kê bảng chịu phạm vi; test đơn vị | M |
| D-2 | Cao | Chọn nguồn khi tạo không có tác dụng: `data_space.sources_assigned` không có consumer; PUT `/sources` bằng header của space mới 404 nếu admin không phải thành viên, tạo dở rồi 409 khi bấm lại | `adminAccess.ts:326-356`, `spaces.py:540-571`, `identity.py:146-154` | Gán nguồn trong cùng giao dịch của POST tạo (catalog qua `public.py`); nguồn đã thuộc space khác theo Q10 | M |
| D-3 | Cao | Bốn cờ chính sách mặc định (che PII, agent chỉ ghi derived, hiện số đã nộp/hiện tại, kênh ngoài) chỉ được lưu, không nơi nào đọc | `CreateDataSpacePage.tsx:23-37`, `spaces.py:163-165,246-251`; grep `mask_pii` chỉ ra schema và model | Q9 | M |
| D-4 | Cao | Data Space không sửa, không chuyển trạng thái, không lưu trữ; thiếu người dự phòng nên không bao giờ lên `active` từ màn | `DataSpacesPage.tsx:131-157`, `schemas.py:192-212`, `spaces.py:54-60,262-268` | Trang "Cài đặt Data Space" dùng PATCH: tên, mô tả, người phụ trách, dự phòng, lịch làm việc, cờ, chuyển trạng thái có xác nhận; form tạo hiện và sửa được mã | M |
| D-5 | Cao | Không tạo, sửa, bật chính sách: bản nháp kẹt; `version` luôn 1 | `PoliciesPage.tsx:62-71,157-165`, `PolicyDetail.tsx:29-31,98-101`, `policies.py:427-503,791-889` | Form theo `AccessDefinition` (space, bảng, loại, áp cho ai, điều kiện có gợi ý `:user.<thuộc tính>`, cột, cách che); luồng Nháp → Mô phỏng → Chạy thử → người thứ hai Bật; phiên bản theo Q11 | L |
| D-6 | TB | Chi tiết chính sách không nói áp cho ai, trên bảng nào; câu "mọi kênh" sai với `actors` | `adminAccess.ts:662-689,728-735`, `policies.py:110-129`, `PolicyDetail.tsx:130-133` | Ngay: hiện "Bảng", "Áp cho: vai trò, nhóm, người · khi agent trả lời / khi người tự đọc"; cột Bảng và Áp cho ở danh sách | S |
| D-7 | TB | Danh sách chính sách lọc ngầm theo space ở sidebar; link chính sách của space khác báo "Không tìm thấy" | `lib/v1/client.ts:198`, `policies.py:251-266,398-404` | Q13 | S |
| D-8 | TB | Steward đọc được chính sách nhưng mô phỏng tự chạy rồi 403 | a2 (`:simulate`, `:backtest` = admin), `PolicyDetail.tsx:76-78,150-153` | Q12; theo đó sửa A2 hoặc ẩn nút theo capability | S |
| D-9 | TB | Kết quả chạy thử gắn nhãn sai ("người bị ảnh hưởng" chỉ đếm agent, "trả rỗng" là replay lỗi), hiện 0/0 khi worker chưa chạy, bỏ qua `actors` | `adminAccess.ts:709-726`, `worker_agent/policy_backtests.py:36-52,196-212` | Cột `status` (queued/done/failed) + poll; đếm người và agent riêng; worker dùng chung `applies`/`actor_of` của `scope.py` | M |
| D-10 | TB | Không phát hiện xung đột: hai cách che trên một cột làm mọi truy vấn bị từ chối; mô phỏng chọn tuỳ ý một cách che | `scope.py:405,439,589`, `policies.py:920-927,955` | Tạo/bật kiểm chính sách đang bật cùng bảng và cột: khác cách che thì 409 kèm tên; mô phỏng trả `conflicts` và "sẽ bị từ chối" | M |
| D-11 | Thấp | Mở trang là mô phỏng chạy và ghi `simulated_at`, nên cổng "mô phỏng trước khi bật" mất ý nghĩa | `PolicyDetail.tsx:147-153`, `policies.py:679-730,818-822` | Mô phỏng chạy khi bấm (mutation); hoặc chỉ ghi khi có cờ `confirm` | S |
| D-12 | Thấp | Select người mô phỏng cắt 50 người; mã "UC-11-02" hiện cho người dùng; bảng 3 dòng cũng có toolbar | `PolicyDetail.tsx:134,158-166,185-233` | Combobox có tìm; bỏ mã UC; bảng tĩnh | S |

## 6. Tích hợp, giám sát hệ thống

### 6.1 Hiện trạng

| Màn | Hiện trạng |
| --- | --- |
| Hệ thống | Trang cửa chỉ có tiêu đề; ba trang con chỉ vào được từ dải link sidebar (`features/admin/SystemPage.tsx:7-15`, `constants.ts:333-337`) |
| Tích hợp | Bảng client MCP, thanh sử dụng, hộp thoại tạo/xoay/thu hồi/webhook. Mọi thao tác ghi 503 vì api chưa có adapter Keycloak và OpenBao (`modules/integration/ports.py:11-12,53-64`) |
| Giám sát | Prometheus scrape 2 job (`prometheus`, `dataagent` = api + 3 worker). Truy vấn GPU, Kafka lag, sao lưu, DR trỏ tới số không exporter nào sinh; không alert rule, không Alertmanager (PL-31). Số đã có (`dataagent:question_seconds:p95_5m`, `dataagent:http_5xx:ratio_5m`) không hiện |
| Số dùng model | `governance.model_usage` không có nơi ghi nên token và lượt gọi luôn 0; Langfuse không nhận trace |

### 6.2 Phát hiện

| ID | Mức | Phát hiện | Bằng chứng | Đề xuất | Công |
| --- | --- | --- | --- | --- | --- |
| H-1 | Cao | Mọi thao tác ghi ở Tích hợp 503: chưa có adapter `ClientCredentials` (Keycloak) và `SigningKeys` (OpenBao) | `integration/ports.py:11-12,53-64`, `routes.py:161-174,262-295,382-392` | Viết hai adapter, gán vào `app.state` lúc khởi động. Ngay: tắt nút kèm lý do tiếng Việt theo mẫu `DIRECTORY_SYNC_PENDING` | L |
| H-2 | Cao | Thu hồi khẩn cấp phụ thuộc Keycloak: IdP hỏng thì không thu hồi được client bị lộ | `routes.py:288-295`, `mcp.py:189` | Đổi `status=revoked` và dừng webhook trong giao dịch trước; vô hiệu bên Keycloak qua outbox (`api_client.revoked`) có thử lại | M |
| H-3 | Cao | Client vừa cấp không dùng được: không hiện `client_id`, URL token, URL MCP; Kong chỉ chuyển `/v1`, không `/mcp` | `IntegrationsPage.tsx:606-624`, `adminPlatform.ts:944-957`, `deploy/docker/kong/kong-setup.sh:152-157` | `IssuedDialog` hiện đủ bốn giá trị có nút sao chép và đoạn `mcp.json` mẫu; route `/mcp` qua Kong (cùng PL-19) | M |
| H-4 | Cao | Webhook chỉ tạo được: không danh sách, không bộ gửi, `API_WEBHOOK_TARGETS` chưa đặt nên mọi URL bị từ chối, tên sự kiện gõ tự do | `routes.py:15,469-470`, `rules.py:30-32,117-121` | Q16 | L |
| H-5 | Cao | Giám sát chỉ thấy api + 3 worker gộp thành một dòng "dataagent"; worker chết hiện "Chậm · 3/4 phiên bản"; LiteLLM, vLLM, Postgres, Qdrant, Kafka, MinIO, OpenBao, Keycloak chết vẫn xanh | `deploy/docker/monitoring/prometheus.yml:9-17`, `admin_models.py:67-74`, `adminPlatform.ts:100-115` | Ngay: label `service` theo target, gộp theo `service`, nhãn "Thiếu bản sao". Sau: exporter theo §9.3 | M |
| H-6 | Cao | Số đã đo (p95 câu hỏi, tỉ lệ 5xx) bị bỏ; GPU, hàng đợi, sao lưu, DR luôn trống, không phân biệt "không sự cố" với "không đo" | `deploy/docker/monitoring/rules.yml`, `admin_models.py:67-74`, `MonitoringPage.tsx:155-168` | Ngay: thêm p95, 5xx, `outbox_dead`, `worker_stale` vào `HEALTH_QUERIES`; mục không có nguồn hiện "chưa đo" | M |
| H-7 | TB | Mô tả trang hứa "Cảnh báo gửi qua Teams và email"; không có alert rule nên panel luôn "Không có cảnh báo" | `MonitoringPage.tsx:59,77-79` | Ngay: đổi câu thành "Chưa cấu hình gửi cảnh báo", panel "Chưa có luật cảnh báo". Luật và Alertmanager ở PL-31 (Q18) | S |
| H-8 | TB | Dưới 1280px panel Cảnh báo và Sao lưu biến mất; không có giờ cập nhật, không làm mới | `MonitoringPage.tsx:51,72`, `adminPlatform.ts:33` | Ngay: aside xuống dưới; "Cập nhật HH:mm" từ `as_of`, nút Làm mới, tự làm mới 30 giây | S |
| H-9 | TB | Client quá hạn vẫn "Sắp hết hạn", còn nút xoay; KPI đếm nó | `adminPlatform.ts:987-993`, `IntegrationsPage.tsx:306` | Ngay: `left <= 0` → `expired`. Sau: housekeeping đặt `status=expired`, nhắc owner 30 và 7 ngày | S |
| H-10 | TB | Không sửa được client dù api có PATCH; Data Space chỉ chọn một, hạn mức và `identity_mode` viết cứng | `routes.py:211-252`, `schemas.py:17-37`, `adminPlatform.ts:1096-1100` | Dialog "Sửa client" (công cụ, nhiều Data Space, hai hạn mức, ngày hết hạn, Tạm dừng/Tiếp tục); form tạo đủ trường schema | M |
| H-11 | TB | Xoay bí mật chạy sau một cú bấm; câu "bí mật cũ hết hiệu lực" sai (còn 24 giờ) | `IntegrationsPage.tsx:261,308-322`, `ports.py:6` | Ngay: ConfirmDialog ghi rõ 24 giờ | S |
| H-12 | TB | Chọn owner không lọc theo BR-48; lỗi tiếng Anh kèm UUID | `IntegrationsPage.tsx:454,561-567`, `routes.py:109-133` | Lọc người `active` có `ask` ở space đã chọn; dịch mã lỗi, hiện dưới trường | S |
| H-13 | TB | Loại "API (REST)" không có đường gọi: token client-credentials gọi `/v1` bị 403 | `integration/schemas.py:19`, `kernel/auth.py:150-160`, `mcp.py:170-190` | Q15 | M |
| H-14 | TB | `governance.model_usage` không có nơi ghi; mọi số LLM theo task/model/provider bằng 0 | grep `model_usage` chỉ ra đọc và DDL; `deploy/docker/litellm/config.yaml:269-272` | Worker ghi mỗi lượt gọi LiteLLM (task, model, provider, token vào/ra, latency, outcome, route_decision) qua `governance/public.py`; đối chiếu spec nhà cung cấp AI trước khi làm, có thể đã gồm | M |
| H-15 | TB | Biểu đồ Vận hành agent dùng thứ trong tuần làm key (trùng), thiếu ngày trống, ngày tính theo UTC | `AgentOperationsPage.tsx:178`, `adminPlatform.ts:280-288`, `admin_models.py:527,553-560` | Ngay: key theo ngày ISO, điền đủ ngày, nhãn `dd/MM` cho 30 ngày; backend gom theo múi giờ tổ chức (AE-16) | S |
| H-16 | TB | Trang "Hệ thống" trống; bộ đếm `INTEGRATIONS` chết | `SystemPage.tsx:7-15`, `useRailCounts.ts:86` | Q27 | S |
| H-17 | Thấp | "Xem nhật ký" ở Giám sát mở Kiểm toán, nơi admin không có `audit_read`; nhật ký kiểm toán không phải log vận hành | `MonitoringPage.tsx:61-63`, `constants.ts:146-148` | Ngay: ẩn khi thiếu `audit_read`; log vận hành trỏ Grafana/Loki khi có | S |
| H-18 | Thấp | Bấm tên agent ở Vận hành agent mở danh sách lượt chạy chung | `AgentOperationsPage.tsx:82,251-253` | Ngay: mở `RUNS` lọc `agent_id` | S |

## 7. Kiểm toán, quyền riêng tư

### 7.1 Hiện trạng

| Màn | Có | Thiếu |
| --- | --- | --- |
| Kiểm toán · Nhật ký | Đọc, lọc một ngày, mã hành động khớp tuyệt đối, kiểm chuỗi băm, tạo job xuất CSV/JSONL có chữ ký | Tải tệp, Excel, phân trang, khoảng ngày, chi tiết dòng, lọc người/đối tượng |
| Kiểm toán · Sự kiện bảo mật | Đọc 50 dòng đầu | Xử lý (nhận, điều tra, đóng), lọc server, chi tiết |
| Quyền riêng tư (DSR) | Vỏ màn; `POST /v1/dsr` và `:execute` trả 501 (`governance/dsr.py:46-51,178,272`) | Mọi thứ; kho PII, bằng chứng che, lưu trữ |

### 7.2 Phát hiện

| ID | Mức | Phát hiện | Bằng chứng | Đề xuất | Công |
| --- | --- | --- | --- | --- | --- |
| T-1 | Cao | Bản xuất kiểm toán không có đường tải; màn báo "Liên kết tải được gửi cho bạn" mà không gì gửi; không bao giờ `expired` | `audit/routes.py:309-321`, `audit/schemas.py:86-102`, `AuditPage.tsx:303-311` | Đang sửa ở nhánh khác (§10) | M |
| T-2 | Cao | Link ký (Excel câu trả lời, ảnh chụp bảng, bản xuất) trỏ host MinIO nội bộ `*.svc.cluster.local`: máy khác ngoài máy chạy OrbStack không mở được. Rất có thể là lỗi "không tải được Excel" | `qa/export_storage.py:35-51`, `deploy/rollout/roles/k8s_common/defaults/main.yml:257`, `deploy/k8s/dev/database/minio.yaml:111-113` | Q20; áp cho `export_storage.py`, `catalog/snapshot_links.py` và route tải audit | M |
| T-3 | Cao | Nhật ký và sự kiện bảo mật chỉ 50 dòng mới nhất; tìm phía client chỉ trong 50 dòng | `adminAccess.ts:994-1010,1046-1052`, `audit/routes.py:157-162` | Đang sửa ở nhánh khác (§10) | S |
| T-4 | Cao | Nhật ký ngập dòng `api.*` in mã thô (mỗi lần mở màn sinh 2–3 dòng, kiểm toán viên còn sinh dòng "bị chặn" do gọi `listAdminUsers`) | `kernel/access_log.py:96-117`, `audit/routes.py:151-156`, `adminAccess.ts:893-923,1007` | Tham số `category=business\|access`, trả `actor_name` và tên operation từ A2; mặc định chỉ nghiệp vụ, công tắc "Hiện cả lượt gọi API"; không gọi `listAdminUsers` khi thiếu `admin` (Q22) | M |
| T-5 | Cao | Không mở được một dòng: api trả `before`, `after`, `ip`, `seq`, `hash`, `on_behalf_of`, `agent_run_id` nhưng màn bỏ | `audit/schemas.py:37-59`, `adminAccess.ts:846-861,950-974` | `DetailPanel`: thời gian đủ, người, thay mặt, IP, diff before/after, seq/hash có sao chép, "Mở lượt chạy" (AC-11-03-03), "Lọc theo người này" | M |
| T-6 | Cao | DSR chưa chạy: tạo và thực hiện 501, không worker tìm/xoá, chưa có dòng BACKLOG (UC-11-06 0/6) | `governance/dsr.py:10-11,46-51`, `adminAccess.ts:173-174`, `PrivacyPage.tsx:85-92` | Q23; dòng PL mới ở §13 | L |
| T-7 | TB | Bộ lọc: mã hành động phải gõ đúng; thiếu người, đối tượng, Data Space; mỗi lần debounce ghi `audit.searched` | `AuditPage.tsx:58,69-72,124-148`, `audit/routes.py:66-107` | Combobox hành động có nhãn tiếng Việt, chọn người/agent, loại đối tượng, Data Space; `action_prefix` ở backend; tìm khi Enter hoặc chọn | M |
| T-8 | TB | Bản xuất không khớp cái đang thấy; trạng thái xuất mất khi rời màn; không danh sách bản xuất | `AuditPage.tsx:67,80-83,113-120`, `audit/routes.py:207-306` | Dialog xác nhận phạm vi và số dòng; `GET /v1/audit/exports` + tab "Bản xuất"; `expired` tính từ `expires_at` | M |
| T-9 | TB | Excel cho bản xuất kiểm toán | `audit/schemas.py:72-74`, `worker_agent/exports.py:259` | Đang sửa ở nhánh khác (§10); định dạng theo Q21 | S |
| T-10 | TB | Sự kiện bảo mật chỉ đọc, không quy trình xử lý | `audit/routes.py:324-349`, `AuditPage.tsx:341-380` | `PATCH /v1/security-events/{id}` (status, note, OCC); KPI Đang mở · Nghiêm trọng · Cao; panel chi tiết (Q28) | M |
| T-11 | TB | Kiểm chuỗi băm chạy đồng bộ từ seq 1 mỗi lần bấm, sẽ timeout; chuỗi không neo ra ngoài; chữ ký HMAC bên thứ ba không kiểm được | `audit/routes.py:170-204`, `backend/schema/csdl/routines/audit.sql:41-53`, `worker_agent/audit_exports.py:16-21` | Kiểm theo khoảng; job đêm + metric `da_audit_chain_verify_failures_total` (AC-11-03-02), màn hiện "Lần kiểm gần nhất"; checkpoint (seq, hash) sang MinIO object-lock; về sau chữ ký Ed25519 | L |
| T-12 | TB | "Giữ 7 năm" viết cứng; `governance.retention_policy` không có mã đọc | `AuditPage.tsx:107`, `backend/alembic/sql/dataagent.sql:695-714` | Q26 | L |
| T-13 | TB | Màn DSR hứa "xoá cần hai người", backend không có bước duyệt thứ hai, từ chối, thư trả lời | `PrivacyPage.tsx:43-44,243-244,343-350`, `dsr.py:237-272` | `execute` → `awaiting_approval` + HITL `compliance` loại trừ người xử lý; `POST :reject` có lý do; nháp thư vào `response_ref` | M |
| T-14 | TB | Hạn DSR không theo loại; lựa chọn "72 ngày" đáng ngờ; `due_at` 00:00; không chip quá hạn, không nhắc | `CreateDsrDialog.tsx:25-29,47-52`, `PrivacyPage.tsx:102,183-185` | Q24; `due_at` 23:59:59 giờ địa phương; chip "Còn N ngày / Quá hạn N ngày"; job nhắc theo `work_calendar` (AC-11-06-05) | M |
| T-15 | TB | Yêu cầu "Sửa dữ liệu" bị xử lý như xoá | `PrivacyPage.tsx:277,310,497-505`, `dsr.py:67-70,270` | Q25; nhãn nút theo loại Cung cấp / Sửa / Xoá | M |
| T-16 | TB | Không có kho dữ liệu cá nhân (PII inventory), bằng chứng che | `catalog/routes.py:958`, `AuditPage.tsx:324` | Tab "Kho dữ liệu cá nhân" (`GET /v1/privacy/pii-columns` toàn tổ chức từ `column_meta.pii_label`, xác nhận nhãn hàng loạt); tab "Bằng chứng che" (đếm `pii_leak_blocked`, chính sách `mask` theo space) | L |
| T-17 | TB | Tải CSV DSR dễ hỏng trên Firefox/Safari, chỉ hiện khi yêu cầu còn mở, thiếu cột bằng chứng | `PrivacyPage.tsx:251-263,290-295` | Helper tải chung ở nhánh khác (§10); ở đây: luôn hiện nút, thêm cột Quyết định, Căn cứ, Thực hiện lúc | S |
| T-18 | Thấp | Không tra DSR theo định danh chủ thể, không lọc theo loại | `dsr.py:181-214`, `adminAccess.ts:1156-1162` | `GET /v1/dsr?subject=` (server băm, không lưu, không log) và `?request_kind`; ô tra không autocomplete | S |

## 8. UI chung

Phần lớn đang sửa ở nhánh khác (§10); bảng này giữ những gì nhánh đó không gồm.

| ID | Mức | Phát hiện | Bằng chứng | Đề xuất | Công |
| --- | --- | --- | --- | --- | --- |
| C-1 | Cao | Bảng không vừa chiều cao màn: pager trôi xuống đáy, tiêu đề cột cuộn mất | `design-system/Table.tsx:10`, `ManagePage.tsx:164,253` | §10 | M |
| C-2 | TB | Không có DatePicker/DateRangePicker có lịch; Kiểm toán chỉ một ngày; nhật ký định tuyến khoá tuần hiện tại | `design-system/DateField.tsx`, `AuditPage.tsx:140-147`, `adminPlatform.ts:889-907` | §10 | M |
| C-3 | TB | Không màn admin nào dùng `ManagePage`: thiếu "Tìm thấy X/Y", FacetFilter, menu dòng, chọn nhiều, chi tiết; 21 bảng tự ghép | `docs/design/ui.md` §4.2; grep `ManagePage` 0 màn admin | Chuyển từng danh sách khi làm lại màn của nó (UI-19); thao tác api chưa có thì disable kèm lý do và có dòng BACKLOG (Q29) | L |
| C-4 | TB | Control trong một hàng lọc cao 28/32/36px; độ rộng cứng làm xuống dòng sớm | `Select.tsx:155`, `DateField.tsx:76`, `tableView.tsx:318-337` | §10 | S |
| C-5 | TB | Không danh sách quản trị nào có nút Xuất; tải CSV viết lại 5 lần, vài bản thu hồi URL ngay sau click | `lib/csv.ts:27-34`, `PrivacyPage.tsx:251-262`, `ask/exportCsv.ts:40-56` | §10 | M |
| C-6 | TB | Panel bên phải ẩn hẳn dưới 1280px ở 4 màn, xếp xuống dưới ở 2 màn khác | `MonitoringPage.tsx:69-71`, `PolicyDetail.tsx:105`, `UsersPage.tsx:123`, `PrivacyPage.tsx:342` | Một `SidePanel` dùng chung, dưới 1280px xếp xuống dưới; nếu nhánh §10 chưa gồm thì làm ở đợt 0 | S |
| C-7 | Thấp | Tiêu đề trang lúc có viền lúc không, lề 24/32px, ba kiểu header bảng; `ModelProviders` tự định nghĩa `TH`/`TD` | `UsersPage.tsx:72-73`, `MonitoringPage.tsx:55-57`, `ModelProviders.tsx:67-68` | Một layout trang quản trị (PageHeader bordered, thân `px-da-3xl`); kiểu bảng chỉ nằm trong design system | M |

## 9. Thiết kế lại đề xuất

### 9.1 Phân quyền: bố cục thông tin

Nguyên tắc: **ai quyết thì việc đến chỗ người đó**. Steward làm việc trong "Chờ bạn" và trang Data Space của mình;
admin quản người và vai trò tổ chức; Tuân thủ duyệt bước của mình mà không cần là thành viên.

| Màn | Ai | Nội dung |
| --- | --- | --- |
| Quản trị › Người dùng | admin | `ManagePage` người dùng; Drawer "Quyền hiệu lực": Phạm vi (Tổ chức, từng space) × Vai trò × Nguồn (nhóm AD, trực tiếp, yêu cầu, khẩn cấp) × Phạm vi dòng × Hạn × capability suy ra. Hành động: vô hiệu hoá/khôi phục, gán/gỡ vai trò tổ chức, cấp khẩn cấp |
| Quản trị › Vai trò & quyền | admin | Ma trận vai trò × capability sinh từ `CAPABILITIES`, hai bảng "Vai trò cấp tổ chức" và "Vai trò trong Data Space", mô tả từng quyền; tab "Nhóm AD → vai trò" có xem trước |
| Quản trị › Data Space › Thành viên | steward của space (admin chỉ đọc) | `ManagePage` từng dòng có OCC, phạm vi dòng, hạn; tab "Ai thấy gì" = mô phỏng đủ lớp membership → capability → row_scope → PII → access_policy, có "vì sao" |
| Quản trị › Data Space › Cài đặt | steward, admin | PATCH: tên, người phụ trách, dự phòng, lịch, cờ mặc định đã nối, chuyển trạng thái |
| Chờ bạn + Quản trị › Yêu cầu quyền | steward, compliance, người xin | Mục HITL có `due_at`; trang ba tab Chờ tôi / Đã quyết định / Tôi đã gửi |
| Quản trị › Tổ chức · Phê duyệt | admin | Công tắc tự duyệt, liệt kê bước nó áp và bước luôn hai người |

Luồng yêu cầu quyền:

```
pending ──steward──▶ approved | narrowed | rejected          (ask, run_agent)
pending ──steward──▶ awaiting_compliance ──compliance──▶ approved | narrowed | rejected   (view_detail)
pending | awaiting_compliance ──hết SLA──▶ expired
pending ──người xin──▶ cancelled
```

Rail Quản trị hiện theo quyền: steward thấy Data Space (của mình) và Yêu cầu quyền; admin thấy cả; `audit_read`
và `compliance` thấy Tuân thủ. `ADMIN_CAPABILITIES` thêm `steward`.

### 9.2 Vị trí Tích hợp

API Client và MCP đặt ở Quản trị là đúng, vì đó là kết nối cấp tổ chức do admin cấp và chịu trách nhiệm. Tách ba chỗ:

| Chỗ | Nội dung |
| --- | --- |
| Quản trị › Hệ thống › Tích hợp (admin) | Tab "Client MCP" (Copilot, Claude Desktop, Excel gọi `POST /mcp`); tab "Webhook" chỉ khi có bộ gửi; tab "Kênh tổ chức" (Teams, email, Zalo PL-33); về sau "MCP server ngoài" agent dùng (AE-25) |
| Cài đặt › Hồ sơ › Client tôi phụ trách | Owner đồng ý, tự thu hồi client đứng tên mình; PAT nếu có (Q17) |
| Agents › Tools | Gán tool hoặc MCP server cho từng agent; admin đăng ký ở Tích hợp |

Kind REST bỏ khỏi form cho tới khi có token exchange (Q15). Vận hành agent ở lại app Agents; Giám sát dẫn sang khi cần.

### 9.3 Bộ chỉ số giám sát

Màn Quản trị chỉ hiện thẻ A, C, E, F, G và cảnh báo đang mở; đồ thị chi tiết ở Grafana (Q18). Số không có nguồn
hiện "chưa đo", không hiện 0.

| Nhóm | Chỉ số | Nguồn | Có? |
| --- | --- | --- | --- |
| A. SLO | p50/p95 trả lời câu hỏi; tỉ lệ 5xx api; uptime từng thành phần; error budget 30 ngày | `dataagent:question_seconds:p95_5m`, `dataagent:http_5xx:ratio_5m`, `up` | Có, chưa hiện; budget tính từ hai số |
| B. Dịch vụ | api RPS, p95 theo route, in-flight; worker sự kiện/giây, lỗi theo `event_type`, worker kẹt; pod restart/ready; Kong 4xx/5xx; Keycloak đăng nhập lỗi | `dataagent_http_*`, `dataagent_events_total`, `dataagent_worker_last_poll_timestamp_seconds`; kube-state-metrics; plugin prometheus của Kong | api, worker có; còn lại thiếu |
| C. LLM gateway | Theo role/provider: lượt gọi, token vào/ra, chi phí, 429/5xx, fallback, TTFT, thời gian mỗi token, hàng chờ, KV cache; quyết định định tuyến | `governance.model_usage` (H-14), metric LiteLLM, `/metrics` vLLM (`vllm:time_to_first_token_seconds`, `vllm:num_requests_waiting`, `vllm:gpu_cache_usage_perc`), `model_route_decision` | Định tuyến có; còn lại thiếu |
| D. GPU | % dùng, VRAM, nhiệt độ, công suất theo card | dcgm-exporter | Thiếu |
| E. Chất lượng | Phân bố nhãn tin cậy, tỉ lệ hỏi lại/từ chối theo ngày; phản hồi 👍/👎; điểm eval gần nhất so ngưỡng; câu nhân quả bị cắt; lỗi chart; lỗi tool agent | `qa.answer`, eval run, `dataagent_causal_sentences_dropped_total`, `dataagent_chart_check_issues_total`, `dataagent_agent_tool_runs_total` | Có; cần một endpoint tổng hợp |
| F. Hàng đợi | Outbox chưa nhận và tuổi sự kiện cũ nhất theo schema; dead; Kafka lag; Temporal workflow lỗi | `dataagent_outbox_dead_total`; gauge mới; kafka-exporter | Dead có; còn lại thiếu |
| G. Độ tươi dữ liệu | Tuổi lần nạp thành công cuối theo nguồn, run lỗi, dòng vào DLQ, schema drift mở, tài liệu chờ index | `dataagent_ingest_*`, bảng ingest run | Có |
| H. Lưu trữ | Postgres kết nối, PgBouncer chờ, dung lượng; Qdrant; MinIO; ổ đĩa node; tuổi bản sao lưu cuối; OpenBao seal | postgres/pgbouncer exporter, `/metrics` Qdrant, MinIO, OpenBao; CronJob backup đẩy `backup_last_success_timestamp_seconds` | Thiếu |
| I. Bảo mật | Đăng nhập lỗi, chặn do quyền hoặc hạn mức client, truy cập bị policy từ chối, egress bị chặn, client/secret sắp hết hạn | `integration.usage_counter`, log egress-proxy | Một phần |

Luật cảnh báo tối thiểu (PL-31): TargetDown, Http5xxHigh, QuestionP95High, OutboxDead, WorkerStale, BackupStale,
GPUHigh, LiteLLM 429/5xx, DiskFull (thay `ops/disk-alert.sh`).

### 9.4 Màn tuân thủ

| Màn | Tab | Nội dung |
| --- | --- | --- |
| Kiểm toán | Nhật ký | Khoảng ngày có mốc nhanh; combobox hành động, người, đối tượng, Data Space, kết quả trong một hàng; mặc định chỉ sự kiện nghiệp vụ; phân trang cursor; `DetailPanel` (T-5) |
| | Bản xuất | Bản xuất của tôi: trạng thái, số dòng, chữ ký, hạn tải, nút Tải; dialog xác nhận phạm vi trước khi xuất |
| | Sự kiện bảo mật | KPI đang mở theo mức; quy trình mở → điều tra → đóng có ghi chú; chi tiết JSON |
| | Toàn vẹn | "Lần kiểm chuỗi gần nhất" do job đêm; kiểm theo khoảng; kiểm tệp xuất |
| Quyền riêng tư | Yêu cầu chủ thể | DSR theo giai đoạn (Q23), hạn theo loại, chip quá hạn, tra theo định danh |
| | Kho dữ liệu cá nhân | Cột có `pii_label` toàn tổ chức, trạng thái xác nhận, chính sách che áp dụng |
| | Bằng chứng che | Đếm `pii_leak_blocked`, chính sách `mask` theo space |
| | Lưu trữ | CRUD `retention_policy` theo loại dữ liệu, rút ngắn cần hai người (Q26) |

## 10. Đang sửa ở nhánh khác

Không đặc tả lại ở đây; phát hiện tương ứng chỉ trỏ tới mục này.

| Việc | Nhánh / spec | Phát hiện |
| --- | --- | --- |
| Nhà cung cấp AI: provider frontier (GPT, Gemini, Claude, Qwen, DeepSeek…) và model local trên màn Mô hình AI, kiểm thử kết nối | `feat/admin-ai-providers`, `docs/specs/2026-12-28-ai-providers.md` | UI-28; liên quan H-14 |
| DatePicker và DateRangePicker; chiều cao bảng vừa màn, header dính, pager ghim, chọn số dòng; bộ lọc một hàng flex-wrap, control cao h-8; tải Excel/CSV (helper chung, nút Xuất, đường tải bản xuất kiểm toán và phân trang nhật ký) | `fix/admin-ui-common` | C-1, C-2, C-4, C-5, T-1, T-3, T-9, T-17 (phần helper) |

Khi gộp hai nhánh: những gì nhánh `fix/admin-ui-common` không gồm (nhất là T-2 host MinIO và C-6 `SidePanel`)
rơi về đợt 0 hoặc đợt 2 của §11.

## 11. Kế hoạch theo đợt

| Đợt | Điều kiện | Việc | Kiểm thử |
| --- | --- | --- | --- |
| 0. Sửa nhanh | Không cần quyết định | N-5, N-6 (tắt nút), N-8, N-12, N-13, N-16, N-19, N-20, câu `AccessDenied` (N-4); D-6; H-1 (tắt nút), H-5 (label), H-6, H-7, H-8, H-9, H-11, H-15, H-17, H-18; T-18; C-6 nếu §10 chưa gồm | vitest màn chạm tới; `make test-related`; test api cho before/after audit thành viên |
| 1. An toàn quyền | Q1, Q2, Q5, Q7, Q8, Q9 | N-1 (vai trò hẹp + BR-136), N-2 (hai bước), N-15 (luôn hai người), N-6 (route từng dòng có `If-Match`), D-1, D-3 | Property test: quyền được cấp ⊆ quyền xin ∪ {ask}; test hai bước view_detail; test 412/428 cho thành viên; test bảng thiếu cột trong `scope.py` |
| 2. Vận hành được | Q10, Q15, Q18, Q20 | N-4 (consumer + SLA, Q6), N-3 (Q3); D-2, D-4; H-1 (adapter), H-2, H-3 (Kong `/mcp`), H-10, H-12, H-14; exporter và luật §9.3 (PL-31); T-2 | Integration test adapter giả; test outbox revoke thử lại; `make k8s-render`; kiểm rule bằng `promtool` |
| 3. IA mới | Q4, Q11, Q12, Q13, Q27, Q29 | Màn §9.1 (N-7, N-9, N-10, N-11, N-14, N-17, N-18, N-21); D-5, D-7…D-12; H-4 (Q16), H-16 | vitest; `make api-types`; A3 contract test khi thêm field |
| 4. Tuân thủ | Q19, Q21–Q26, Q28 | T-4…T-8, T-10…T-16; tab §9.4 | test api từng route mới; test worker DSR; job đêm kiểm chuỗi |

Bất biến chạm tới: 3 (LLM đề xuất, người quyết: hai người cho cấp quyền), 10 (OCC cho thành viên), 13 (quyền kiểm
trước khi sinh: phạm vi dòng fail closed). Xoá theo §2 của `CLAUDE.md`: `DSR_PENDING` và `DIRECTORY_SYNC_PENDING`
khi api phục vụ, trạng thái `approval` giả và chuỗi luật cứng của ma trận, bộ đếm `INTEGRATIONS` chết, `TH`/`TD`
của `ModelProviders`.

## 12. Quyết định của chủ sản phẩm

Mỗi mục kèm mặc định đề xuất; im lặng nghĩa là đồng ý mặc định.

**Người dùng, vai trò, yêu cầu quyền**

1. Cấp gì khi duyệt yêu cầu quyền? **Đề xuất:** seed ba vai trò hệ thống chỉ cấp qua yêu cầu: "Xem tổng hợp (tạm)"
   = [ask], "Xem chi tiết (tạm)" = [ask, view_detail], "Chạy agent (tạm)" = [ask, run_agent]; `_role_for` ánh xạ
   cứng theo mã, thiếu thì 422; kiểm BR-136.
2. `view_detail` hai bước (steward rồi Tuân thủ)? **Đề xuất:** có; Tuân thủ duyệt không cần là thành viên space.
3. Steward làm việc ở đâu? **Đề xuất:** yêu cầu quyền vào "Chờ bạn"; app Quản trị mở cho steward với rail lọc theo
   quyền (Data Space của mình, Yêu cầu quyền); admin chỉ đọc yêu cầu.
4. Người dùng mới vào bằng cách nào? **Đề xuất:** JIT ở lần đăng nhập Keycloak đầu tiên (token hợp lệ có `org_id`),
   tạo `app_user` không vai trò rồi xin quyền; admin vô hiệu hoá/khôi phục, có lý do và audit. Đồng bộ AD để sau.
5. Tự duyệt có áp cho cấp quyền không? **Đề xuất:** không; quyết yêu cầu quyền, thêm thành viên, ánh xạ nhóm, cấp
   khẩn cấp luôn hai người. Công tắc dời sang "Tổ chức · Phê duyệt".
6. SLA yêu cầu quyền? **Đề xuất:** 2 ngày làm việc theo `work_calendar`; hết hạn thì `expired` và báo cả hai bên
   (không tự chuyển lên admin).
7. API thành viên từng dòng? **Đề xuất:** `POST/PATCH/DELETE /v1/data-spaces/{id}/members/{member_id}` có
   `If-Match`, bỏ PUT cả danh sách (sửa A2).

**Data Space, chính sách**

8. Phạm vi dòng gặp bảng không có cột? **Đề xuất:** chặn bảng đó (fail closed, bất biến 13), màn liệt kê bảng
   chịu phạm vi và bảng bị chặn.
9. Bốn cờ chính sách mặc định? **Đề xuất:** ngay bây giờ ghi "chưa áp dụng" và tắt; nối `mask_pii` (tự tạo chính
   sách `mask` trên cột có `pii_label`) và `allow_external_channels` (kiểm ở giao kênh) ở đợt 1; hai cờ còn lại khi
   có người cần, nếu không thì bỏ.
10. Nguồn đã thuộc space khác? **Đề xuất:** từ chối; màn chỉ liệt kê nguồn chưa gán; gán trong cùng POST tạo.
11. Phiên bản chính sách? **Đề xuất:** bản nháp sửa trực tiếp; bản đã bật thì "Sửa" tạo bản mới `supersedes_id`,
    thay bản cũ khi bật (migration qua CSDL source).
12. Steward với chính sách của space mình? **Đề xuất:** tạo nháp, mô phỏng, chạy thử được; bật vẫn admin, người thứ
    hai.
13. Quản trị › Chính sách xem phạm vi nào? **Đề xuất:** toàn tổ chức (không gửi `X-Data-Space`), facet Data Space.

**Tích hợp, giám sát**

14. Một cụm cho nhiều tổ chức? **Đề xuất:** giả định một cụm một tổ chức như hôm nay, ghi giả định trên màn Giám
    sát; tách vai "vận hành nền tảng" khỏi admin tổ chức khi có tổ chức thứ hai.
15. Giữ kind "API (REST)"? **Đề xuất:** bỏ khỏi form, chỉ MCP, cho tới khi có token exchange nhân danh owner.
16. Webhook? **Đề xuất:** ẩn nút tới khi có bộ gửi; làm đủ (danh sách, sửa/xoá, danh mục sự kiện multi-select,
    consumer outbox, `API_WEBHOOK_TARGETS` qua inventory) ở đợt 3.
17. Token cá nhân (PAT) ở Cài đặt? **Đề xuất:** chưa; chỉ admin cấp client, owner đồng ý hoặc tự thu hồi.
18. Grafana và Alertmanager (PL-31) đợt này? **Đề xuất:** có, đợt 2; gửi email (Mailpit ở dev) và Teams tới admin.
19. Agent dùng MCP server ngoài (AE-25)? **Đề xuất:** theo quyết định AE-25; nếu có thì đăng ký ở Tích hợp, gán ở
    Agents › Tools.

**Kiểm toán, quyền riêng tư**

20. Đưa tệp tới trình duyệt thế nào? **Đề xuất:** ký presigned URL với `MINIO_PUBLIC_URL` (route Kong `/files` trỏ
    MinIO, ký offline), giữ `ResponseContentDisposition`; không stream qua api.
21. Định dạng và người tải bản xuất kiểm toán? **Đề xuất:** giữ CSV có chữ ký, thêm `.xlsx` cùng chữ ký trên bytes
    tệp; chỉ người yêu cầu tải (BR-86).
22. Nhật ký mặc định ẩn `api.*`? Tách access log khỏi chuỗi băm? **Đề xuất:** mặc định chỉ sự kiện nghiệp vụ, có
    công tắc; đo độ trễ insert audit trước, tách access log sang bảng không nối chuỗi khi khoá theo tổ chức thành nút
    thắt.
23. DSR làm thế nào? **Đề xuất:** theo giai đoạn: tạo và xử lý thủ công kèm nhắc hạn trước, worker tìm/xoá sau; hai
    người cho xoá và sửa; cung cấp bản sao một người xử lý, Pháp chế duyệt thư trả lời.
24. Hạn DSR theo loại? **Đề xuất:** Pháp chế xác nhận bảng hạn theo Nghị định 13/2023 và Luật Bảo vệ dữ liệu cá nhân;
    tới khi đó bỏ lựa chọn "72 ngày", bắt buộc ghi căn cứ khi đặt hạn.
25. "Sửa dữ liệu"? **Đề xuất:** ghi chú sửa, báo hệ thống nguồn, vô hiệu bản sao dẫn xuất; không xoá. Đồng ý
    (consent) ngoài phạm vi, thuộc hệ thống nguồn.
26. Lưu trữ? **Đề xuất:** 7 năm cho `audit_log`; quá hạn tách partition sang MinIO WORM, không xoá; màn
    `retention_policy` cho các loại khác ở đợt 4.
27. Trang "Hệ thống"? **Đề xuất:** trang tổng quan ba thẻ (Mô hình AI, Tích hợp, Giám sát kèm số), lọc theo quyền.
28. Sự kiện bảo mật có quy trình xử lý? **Đề xuất:** có (mở → điều tra → đóng có ghi chú); critical báo `compliance`.
29. Thao tác api chưa có trên màn? **Đề xuất:** nút disable kèm lý do và dòng BACKLOG, không ẩn, không làm giả
    ([ui](../design/ui.md) §4.2).

## 13. Backlog thêm

Các dòng mới ở [BACKLOG](../BACKLOG.md) §5, §7, §9, ghi "spec admin-audit" ở cột Ghi chú. Đợt 0 là một dòng.

| ID | Việc | Phát hiện |
| --- | --- | --- |
| PL-41 | lỗi: duyệt yêu cầu quyền cấp vai trò rộng hơn quyền xin | N-1 |
| PL-42 | lỗi: yêu cầu xem chi tiết không ai duyệt được; duyệt hai bước | N-2 |
| PL-43 | lỗi: thành viên Data Space thay cả danh sách, không OCC | N-6, N-16 |
| PL-44 | lỗi: phạm vi dòng áp lên bảng không có cột | D-1 |
| PL-45 | lỗi: bốn cờ chính sách mặc định không ai thực thi | D-3 |
| PL-46 | lỗi: gán nguồn khi tạo Data Space không có tác dụng | D-2 |
| PL-47 | Consumer `access_request.*`, SLA, huỷ; luôn hai người khi cấp quyền | N-4, N-15 |
| PL-48 | Vòng đời người dùng và vai trò tổ chức | N-11 |
| PL-49 | Chính sách: tạo, sửa, bật, phiên bản, xung đột, chạy thử có trạng thái, mô phỏng đủ lớp | D-5, D-9, D-10, D-11, N-17 |
| PL-50 | Tích hợp: adapter Keycloak/OpenBao, thu hồi qua outbox, `/mcp` qua Kong, client hết hạn | H-1, H-2, H-3, H-9 |
| PL-51 | Webhook đủ vòng | H-4 |
| PL-52 | Ghi `governance.model_usage` | H-14 |
| PL-53 | Giám sát: exporter, label service, số SLO lên màn | H-5, H-6, §9.3 |
| PL-54 | lỗi: link ký trỏ host MinIO nội bộ | T-2 |
| PL-55 | Kiểm toán: lọc nghiệp vụ/truy cập, chi tiết, bản xuất của tôi, xử lý sự kiện bảo mật, kiểm chuỗi đêm và neo | T-4, T-5, T-7, T-8, T-10, T-11 |
| PL-56 | DSR (UC-11-06) | T-6, T-13, T-14, T-15, T-18 |
| PL-57 | Kho dữ liệu cá nhân, bằng chứng che, chính sách lưu trữ | T-12, T-16 |
| UI-37 | Quản trị đợt 0: các sửa nhanh | §11 đợt 0 |
| UI-38 | Quản trị theo quyền: steward vào được, yêu cầu quyền ở Chờ bạn và ba tab | N-3, N-14 |
| UI-39 | Người dùng, Vai trò & quyền, Thành viên, Cài đặt Data Space theo §9.1 | N-7, N-9, N-10, N-18, N-21, D-4 |
| UI-40 | Tích hợp sửa được client, form đủ schema, trang Hệ thống tổng quan | H-10, H-12, H-13, H-16 |

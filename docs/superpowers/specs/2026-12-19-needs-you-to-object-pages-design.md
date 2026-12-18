# Bỏ trang "Cần bạn": việc chờ duyệt nằm trên trang của đối tượng

Bước 2 của đợt tái cấu trúc giao diện (bước 1: `2026-12-18-app-switcher-nav-design.md`, đã lên main).

## Ý định

Hôm nay mọi yêu cầu cần người quyết định (HITL, `inbox.hitl_request`) dồn vào một trang riêng là "Cần bạn"
(`/needs-you`). Người duyệt phải rời trang chỉ số, bảng hay lượt chạy đang xem để sang đó, rồi xem đề xuất mà
không thấy đối tượng nó sửa. Chủ dự án muốn mỗi yêu cầu hiện trên trang của chính đối tượng nó liên quan,
cùng với các nút xử lý. Đó là cách Databricks và ClickHouse Cloud làm: việc cần làm nằm cạnh thứ nó thay đổi.

## Mục tiêu

1. Trên trang của một đối tượng có việc đang chờ, khối **"Việc chờ bạn ở đây"** liệt kê các yêu cầu mở về đối
   tượng đó. Mỗi yêu cầu mở ngăn kéo xử lý (duyệt, từ chối, yêu cầu sửa, trả lời) ngay trên trang.
2. Danh sách mọi việc đang chờ vẫn còn ở **chuông thông báo** (thẻ "Chờ bạn", cùng thẻ "Đã xử lý") và trên
   **Trang chủ** (thẻ `NeedsYouCard`). Chủ dự án chốt điều này.
3. Backend ghi rõ đối tượng của mỗi yêu cầu bằng hai cột `subject_kind` và `subject_id` (cách B, chủ dự án
   chọn). Frontend không tự suy ra đối tượng.
4. Bỏ vùng `needs-you`: các route, mục trên thanh điều hướng, tab di động và mục trong bảng lệnh.
5. Link cũ `/needs-you/...` (thông báo đã gửi, email, Teams) vẫn mở đúng yêu cầu.

## Không làm

- Không đổi luồng duyệt: maker-checker, chuỗi duyệt nhiều người (BR-119), quy tắc tự trả lời (UC-07-08), hạn
  xử lý và giao việc theo năng lực vẫn như cũ. Chỉ đổi chỗ hiển thị.
- Không thêm loại yêu cầu mới và không đổi `kind`.
- Không đọc hay ghi bảng `inbox.proposal` theo cách mới. Đối tượng của đề xuất được ghi vào yêu cầu lúc mở.
- Không làm sâu thêm các trang Agents (đó là bước 3).

## Không được xảy ra

- Một yêu cầu đang mở biến mất khỏi mọi chỗ. Yêu cầu không có trang đối tượng vẫn phải hiện ở chuông và
  Trang chủ, và xử lý được ở đó.
- Người dùng thấy trên một trang những yêu cầu của một Data Space họ không đọc được, hoặc bấm duyệt được một
  yêu cầu không phải của họ.
- Link cũ trả về 404.

## Các cách đã cân nhắc

| | Cách | Được | Mất |
| --- | --- | --- | --- |
| A | Frontend suy ra đối tượng từ `kind`, `source_ref` và `context` | Không đổi backend | Mỗi loại cần một lần gọi thêm. Ví dụ `approve_proposal` phải đọc đề xuất để biết `target_ref`. Không lọc được theo trang, và mỗi loại mới lại phải sửa frontend |
| **B** | **Backend ghi `subject_kind` và `subject_id` lúc mở yêu cầu; `GET /v1/inbox` lọc theo đó** | Một lần gọi cho mỗi trang. Lọc, đếm và kiểm quyền đều ở server. Bên tạo yêu cầu là bên biết rõ đối tượng | Một migration, và mỗi chỗ tạo yêu cầu phải ghi thêm đối tượng |
| C | Bảng liên kết riêng (một yêu cầu có thể thuộc nhiều đối tượng) | Linh hoạt | Hiện không có yêu cầu nào thuộc hơn một đối tượng, nên đây là YAGNI |

**Đã chọn B** (chủ dự án chọn, 18/12/2026).

## Thiết kế

### 1. Dữ liệu

Hai cột mới trong `inbox.hitl_request`, cả hai cho phép rỗng:

| Cột | Kiểu | Ý nghĩa |
| --- | --- | --- |
| `subject_kind` | text | Loại đối tượng (bảng ở mục 2); rỗng nghĩa là yêu cầu không có trang đối tượng |
| `subject_id` | uuid | Mã đối tượng đúng như trang của nó nhận trong URL |

- Ràng buộc: `CHECK ((subject_kind IS NULL) = (subject_id IS NULL))` và `CHECK (subject_kind IN (...))` với
  danh sách ở mục 2.
- Chỉ mục: `(subject_kind, subject_id, status) WHERE status = 'open'`.
- Sửa đúng đường sinh của `docs/v3/07-database.md`:
  1. Thêm hai dòng và ràng buộc vào bảng `hitl_request` của `backend/schema/csdl/source/tab3b.md` (quanh
     dòng 1920–1933).
  2. Chạy `parse_d4`, `gen_ddl` và `gen_orm`.
  3. Viết migration `v3_0088`: `ALTER TABLE`, chỉ mục, và điền dữ liệu cho các yêu cầu đang mở (bước 5 dưới).
  4. Không sửa tay tệp sinh ra.

### 2. Loại đối tượng và trang của nó

Bảng dưới lấy từ khảo sát mọi chỗ tạo yêu cầu (`hitl.requested`). "—" nghĩa là đối tượng rỗng: yêu cầu chỉ
xử lý ở chuông và Trang chủ.

| Chỗ tạo (kind) | `subject_kind` | `subject_id` | Trang |
| --- | --- | --- | --- |
| `checkpoint`, `budget` (`api/modules/agent/runs.py`) | `agent_run` | mã lượt chạy (`source_ref`) | Agents › lượt chạy |
| `approve_proposal`, đề xuất `metric_change` | `metric` | `diff.metric_id` (trang chỉ số nhận mã chỉ số, không nhận metric_version) | Dữ liệu › chỉ số |
| `approve_proposal`, đề xuất `data_dictionary` và `schema_change` | `dataset` | dataset_id | Dữ liệu › bảng |
| `approve_proposal`, đề xuất `data_product` | `data_product` | mã sản phẩm dữ liệu | Dữ liệu › sản phẩm dữ liệu (P06 `DATA_PRODUCTS`, không phải `ANSWER_PRODUCTS`) |
| `approve_proposal`, đề xuất `document_validity` | `document` | mã tài liệu | Dữ liệu › tài liệu |
| `approve_proposal`, đề xuất `knowledge_page`; `knowledge_finding` (`context.page_id`) | `knowledge_page` | mã trang tri thức | Dữ liệu › tri thức |
| `approve_proposal`, đề xuất `skill_publish` (`diff.skill_id`) | `skill` | mã skill | Agents › skill |
| `approve_proposal`, đề xuất `pipeline_steps` | `pipeline` | mã pipeline | Dữ liệu › pipeline |
| `approve_proposal`, đề xuất `forecast_model` | `forecast_model` | mã mô hình | Phân tích › mô hình dự báo |
| `period_exception` (`context.period_close_id`) | `period_close` | mã kỳ khoá sổ | Dữ liệu › kỳ |
| `schema_drift` từ crawler (`context.source_id`) | `source` | mã nguồn | Dữ liệu › nguồn |
| `report_publish` (`context.report_schedule_id`) | `report_schedule` | mã lịch báo cáo | Phân tích › báo cáo |
| `data_review` từ quality (`dataset_id`) | `dataset` | dataset_id | Dữ liệu › bảng |
| `clarification` từ tác vụ nền (`context.agent_id`) | `agent` | mã agent | Agents › agent |
| `schema_drift` từ worker_ingest (trang job là danh sách, không nhận mã job); `approve_proposal` cho synonym, relationship, example, glossary, source_authority, writeback, feedback_fix; `conflict`; `export`; `clarification` của monitor; `data_review` từ qa | — | — | chuông và Trang chủ |

Nếu một dòng "—" có trang đối tượng mà bản khảo sát bỏ sót, người làm có thể gắn đối tượng cho nó. Chỉ một
điều kiện: trang đó phải nhận đúng mã đó trong URL.

### 3. Ghi đối tượng

- Đối tượng đi trong payload `hitl.requested` dưới dạng `subject: {kind, id}`, giữ nguyên lối outbox (ADR-06).
- `worker_agent/hitl.py` `open_request` ghi hai cột. Payload thiếu `subject` thì ghi rỗng, để bên tạo cũ vẫn
  chạy được.
- Mỗi chỗ tạo ở bảng mục 2 thêm `subject`. Với `approve_proposal`, `proposals.py` tính đối tượng từ dòng đề
  xuất ngay lúc tạo, vì lúc đó nó đã có `target_ref` và `diff`.
- Áp một mẫu chung: hàm `subject_of(...)` của mỗi module trả về `(kind, id) | None`, đặt cạnh chỗ tạo yêu cầu.
  Không làm một bảng tra tập trung ở inbox, vì inbox không biết các schema khác.

### 4. API

- Ai thấy gì trên trang đối tượng (chủ dự án chọn, 18/12/2026): **mọi yêu cầu đang mở về đối tượng đó**, với
  bất kỳ ai đọc được Data Space của yêu cầu. Khi có `subject_*`, bộ lọc `assignee` mặc định không còn là "me"
  mà là mọi người. Mỗi dòng có tên người hoặc nhóm được giao, cùng cờ `can_decide`: đúng khi người xem là
  người được giao, thuộc nhóm được giao, hoặc có `assignee_capability`, và không nằm trong
  `excluded_approver_ids`. Yêu cầu của người khác chỉ xem được; nút xử lý chỉ hiện khi `can_decide`, và route
  xử lý vẫn kiểm quyền như hôm nay. Yêu cầu toàn tổ chức (`data_space_id` rỗng) không có đối tượng nên không
  hiện ở đây.
- `GET /v1/inbox` nhận thêm `subject_kind` và `subject_id` (cả hai cùng có hoặc cùng vắng; chỉ có một thì trả
  400). Phân trang, sắp xếp và kiểm quyền vẫn như cũ.
- `HitlView` có thêm `subject_kind`, `subject_id` và `can_decide`.
- `GET /v1/inbox` nhận thêm `source_ref` (cùng kiểm quyền) cho link cũ `/needs-you/proposal/<id>`.
- Không làm số đếm trên thanh bên (chưa có endpoint đếm; cắt theo 8b.1). Quyết định của người viết spec.
- Chạy `make api-types` sau khi đổi schema.

### 5. Điền dữ liệu cũ

Migration v3_0088 điền `subject_*` cho các yêu cầu đang mở (`status IN ('open','reassigned')`) bằng đúng quy
tắc của bảng mục 2, viết bằng SQL: `source_ref` và `context` của yêu cầu, cùng `inbox.proposal` cho
`approve_proposal`. Yêu cầu mở mà dòng đề xuất hoặc `context` không còn thì để rỗng (vẫn hiện ở chuông). Yêu cầu đã đóng để rỗng: chúng chỉ hiện trong "Đã xử lý" của chuông, không cần trang đối
tượng.

### 6. Frontend

- **Khối "Việc chờ bạn ở đây"**: component dùng chung `features/inbox/SubjectRequests.tsx`, nhận
  `subjectKind` và `subjectId`.
  - Gọi `GET /v1/inbox?subject_kind=…&subject_id=…&status=open`.
  - Không có yêu cầu nào thì không hiện gì.
  - Có yêu cầu thì hiện một dòng cho mỗi yêu cầu: tiêu đề, mức rủi ro, hạn xử lý, nút "Xem và quyết định".
  - Đặt khối ở đầu nội dung của mỗi trang ở bảng mục 2.
- **Ngăn kéo yêu cầu** `RequestDrawer` (trên `design-system/Drawer`), gắn một lần trong `AppShell`: mở theo
  `?request=<hitl id>` trên URL hiện tại, nên trang nào cũng mở được (kể cả trang không có khối) và link chia sẻ được.
  Yêu cầu đã đóng thì ngăn kéo hiện nó ở chế độ chỉ đọc với kết quả xử lý.
  - Nội dung lấy từ các trang chi tiết hiện có, đổi thành phần thân không kèm khung trang: `ProposalPage`
    (diff, bằng chứng, chuỗi duyệt), `ConflictPage`, `ApprovalChainPage` và `DecisionCard` cho các loại còn
    lại.
  - Xử lý xong thì ngăn kéo đóng, khối và số đếm tải lại.
- **Chuông**: `NotificationDrawer` có ba thẻ.
  1. "Thông báo": như hôm nay.
  2. "Chờ bạn": mọi yêu cầu mở của người dùng, lấy từ `RequestList` hiện có. Bấm một dòng thì mở trang đối
     tượng với `?request=`, hoặc mở ngăn kéo ngay tại chỗ nếu yêu cầu không có đối tượng.
  3. "Đã xử lý": `ResolvedList` chuyển vào đây.
- **Trang chủ**: `NeedsYouCard` giữ nguyên, nhưng link của nó đổi sang trang đối tượng hoặc ngăn kéo.
- **Quy tắc tự trả lời**: `RulesPanel` chuyển sang Cài đặt tài khoản (vùng `account`).
- **Link**: `notificationRoute.ts` và `decision.ts` `detailRouteOf` đổi sang "trang đối tượng + `?request=`".
  Đây cũng là lúc sửa lỗi link `report_publish` đang trỏ nhầm sang báo cáo phiên; nó phải trỏ sang Phân tích ›
  báo cáo.
- **Link cũ**: `resolveLegacy` trong `appHosts.ts` đổi mọi đường `/needs-you`.

  | Link cũ | Đổi thành |
  | --- | --- |
  | `/needs-you` | Trang chủ, mở thẻ "Chờ bạn" của chuông |
  | `/needs-you/proposal/<proposal id>` | Hỏi `GET /v1/inbox?source_ref=…` (hoặc endpoint tương đương) để tìm yêu cầu và đối tượng, rồi mở trang đối tượng với `?request=` |
  | `/needs-you/conflict/<id>` | Trang chủ với `?request=` |
  | `/needs-you/approval/<id>` | Trang chủ với `?request=` |

  Yêu cầu đã đóng vẫn mở trong ngăn kéo ở chế độ chỉ đọc. Không tìm thấy yêu cầu thì về Trang chủ và báo "Yêu cầu này đã được xử lý hoặc không còn".
- **Bỏ**:
  - `'needs-you'` khỏi `AreaId`, `AREAS`, `AREA_LANDING`, `routes.tsx`, `breadcrumb`, `CommandPalette`,
    `AgentPanel`, `HowItWorksPage` và `MobileTabBar`. Tab di động "Cần bạn" thay bằng chuông.
  - `NeedsYouPage.tsx` và vỏ trang của `ProposalPage`, `ConflictPage` và `ApprovalChainPage`.
  - Cập nhật test của mọi chỗ trên.

### 7. Tài liệu

- `docs/v3/05-ui-v3.md`: bỏ mục trang "Cần bạn"; thêm khối "Việc chờ bạn ở đây", ngăn kéo yêu cầu và ba thẻ
  của chuông.
- `docs/v3/04-backlog.md`: thêm một dòng R1 cho bước này.
- `docs/RUNBOOK.md` và `docs/v3/README.md`: sửa mọi chỗ nhắc `/needs-you`.
- `tests/screen_audit/apis.yaml`: bỏ khoá `needs-you`, thêm route inbox mới.
- Theo quy tắc 8b.6, không để lại tài liệu nào còn mô tả trang "Cần bạn".

## Ràng buộc

- Theo quy tắc 8b.1: báo số dòng trước và sau. `features/needs-you` hôm nay có 2101 dòng. Mục tiêu là phần
  hiển thị yêu cầu (khối, ngăn kéo, các thẻ chuông) dưới khoảng 1100 dòng.
- Giao diện dùng Tailwind 4 kiểu shadcn sau `design-system/`. Ngăn kéo dùng React Aria `Drawer` sẵn có.
- Bên tạo yêu cầu cũ (payload không có `subject`) vẫn chạy được.
- Kiểm tra trước khi đẩy lên main:
  - `make lint` và `make type-v3`
  - `make frontend-lint` và `make frontend-test`
  - `make test-unit` cho api, worker_agent và repo
  - `make test-integration` cho migrate (migration mới)

## Kiểm thử

- **Migrate (integration)**:
  - v3_0088 lên và xuống được.
  - Ràng buộc "cùng rỗng hoặc cùng có" chặn đúng.
  - Điền dữ liệu cũ đúng cho một yêu cầu mẫu của mỗi dòng trong bảng mục 2.
- **API**:
  - Lọc theo đối tượng trả đúng yêu cầu.
  - Chỉ có một trong hai tham số thì trả 400.
  - Người không đọc được Data Space không thấy yêu cầu. Người đọc được thấy yêu cầu của người khác với
    `can_decide = false`, và route xử lý từ chối họ.
  - Lọc theo `source_ref` trả đúng yêu cầu.
- **worker_agent**: `open_request` ghi `subject` khi payload có, và ghi rỗng khi payload thiếu.
- **Bên tạo**: mỗi `subject_of` có test cho loại của nó. Riêng `approve_proposal` có test cho từng loại đề xuất.
- **Frontend**:
  - Khối hiện đúng và ẩn khi rỗng.
  - `?request=` mở ngăn kéo; xử lý xong thì đóng và tải lại.
  - Chuông có ba thẻ.
  - Mọi link cũ `/needs-you/...` chuyển đúng chỗ.
  - Không còn route `needs-you`.
  - Link `report_publish` trỏ đúng trang.

## Để người làm quyết định

- Chia việc thành các task. Gợi ý: (1) dữ liệu và migration, (2) bên tạo và `open_request`, (3) API,
  (4) khối và ngăn kéo, (5) chuông, Trang chủ và Cài đặt, (6) bỏ vùng `needs-you` và đổi link cũ, (7) tài
  liệu.
- Tên component và vị trí chính xác của khối trên từng trang.

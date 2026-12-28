# Giao diện

Frontend như đang chạy: hệ thiết kế, khung bốn app, mẫu màn, màn Hỏi đáp, lớp gọi API và các khối còn
chờ API. Mã ở `frontend/src`. Hợp đồng `/v1` ở [api](api.md); vòng agent, luồng bước và quy tắc nhãn tin
cậy ở [agent](agent.md). Lệnh (`make frontend-lint`, `make api-types`, `make tilt`) ở `CLAUDE.md`.

## 1. Nguyên tắc

1. **Số trước, quy trình sau, quy trình cách một cú bấm.** Người hỏi thấy số và nhãn tin cậy trước;
   cách tính, SQL và các bước của agent đóng sẵn ngay dưới.
2. **Hệ thống nói nó đã kiểm gì**, không chỉ đánh số trích dẫn: nhãn tin cậy, phép kiểm, độ đồng thuận.
3. **Số không bao giờ lấy từ chữ của model** (bất biến 6): màn vẽ từ khối server điền (§5.5).
4. **Đánh giá tách khỏi sửa** trong mọi màn duyệt (§4.4).
5. **Mọi trạng thái có URL**: app, trang, đối tượng, bộ lọc, tab, hội thoại.
6. **Không làm giả.** API chưa có thì màn ghi rõ là chưa có, không bịa số hay trường (§6.2, §7).

## 2. Hệ thiết kế

### 2.1 Kit

Thể loại app screen, modern-minimal: công cụ biến mất vào việc, dày đặc, bảng trước thẻ, một màu nhấn.
Tham chiếu là cách các bàn làm việc dữ liệu (Dataiku DSS, Databricks) tổ chức màn, không phải thương
hiệu của họ.

| Lớp | Dùng |
| --- | --- |
| Kiểu dáng | Tailwind 4 theo giao diện shadcn/ui; biến thể bằng `class-variance-authority`, gộp lớp bằng `cn()` (`lib/utils.ts`) |
| Lớp Adapter | `frontend/src/design-system/`: màn chỉ import từ đây (`Button`, `Dialog`, `ManagePage`, `AsyncRegion`, `StatusChip`, …) |
| Lớp nổi | React Aria Components cho Dialog, Drawer, Select, Menu, Popover, Tooltip, Tabs, Segmented, DateField, DatePicker, DateRangePicker. Không dùng Radix: một dialog Radix giành focus khỏi danh sách bật lên của React Aria bên trong nó |
| Bảng | TanStack Table v8 qua `useTableView` (`design-system/tableView.tsx`): lọc theo nhóm có số đếm, sắp xếp, phân trang |
| Toast | `sonner` (`design-system/Toast.tsx`): thẻ sáng góc dưới phải, 2,5 giây, 5 giây khi có "Hoàn tác" |
| Form | `react-hook-form` + `zod` (`design-system/Form.tsx`, §4.3) |
| Biểu đồ | `recharts` |
| Tải dữ liệu | TanStack Query qua `useV1` / `useV1Mutation` (`lib/v1/useV1.ts`): một câu trả lời còn mới 30 giây (mở lại màn trong khoảng đó không gọi API), mọi lần ghi thành công đánh dấu cả cache là cũ và đọc lại câu đang tải dở (`onWrite`, `lib/v1/queryClient.ts`); một POST chỉ đọc (`/query-runs`, `/explore/queries`, `…:preview`) không tính là ghi (`READ_POSTS`, `lib/v1/client.ts`); số đếm trên sidebar mới 5 phút |

Không có UI kit nào khác (HeroUI đã gỡ).

### 2.2 Token và bảng màu

Token ở `design-system/tokens.css`, tên theo shadcn để component shadcn dùng thẳng; `@theme inline`
biến chúng thành lớp Tailwind (`bg-card`, `text-muted-foreground`, `p-da-xl`). Đen trắng làm nền.

| Vai | Token |
| --- | --- |
| Nền trang, bảng, lớp nổi | `--background`, `--card`, `--popover` (trắng) |
| Nền phụ: thanh công cụ, bảng chọn của nút lọc, hàng đang rê, sidebar | `--muted`, `--accent` |
| Cột icon | `--shell`, `--shell-foreground`, `--shell-muted`, `--shell-hover` |
| Chữ, chữ phụ | `--foreground`, `--muted-foreground` |
| Đường kẻ, ô nhập | `--border`, `--border-strong`, `--input` |
| Hành động chính, mục đang chọn, vòng focus | `--primary` (đen), `--ring` |

Màu chỉ đến từ **bảng màu** `--palette-1..8` (tám sắc cùng độ sáng: xanh dương, lục lam, xanh lá, vàng,
cam, đỏ, hồng, tím), và chỉ cho bốn việc:

- chuỗi biểu đồ, theo thứ tự cố định `--chart-1..6` (`chartColor()` trong `features/ask/components/AnswerTheme.tsx`);
- ô icon theo loại đối tượng: `--kind-source|dataset|pipeline|model|quality|document|agent`, nền là sắc ở
  12 %, icon là sắc pha đen (`--color-kind-*-ink`), vẽ bằng `KindTile`;
- chip trạng thái: `--success`, `--warning`, `--destructive`, `--info`, mỗi cái kèm `-subtle`;
- nhãn người dùng tự đặt.

Không tô màu nút, vùng nền lớn hay chữ thường. Mã màu hex trong component bị cấm.

Khoảng cách `--space-xs…5xl` (4–64px; Tailwind `*-da-*`); `[data-density='compact']` lùi một bậc cho bảng
dày. Bo góc: control 6px, panel 8px, chip 4px. Bóng (`--shadow-md|lg`) chỉ cho lớp nổi.

### 2.3 Chữ, kích thước, chuyển động

- Be Vietnam Pro (đủ dấu tiếng Việt) cho mọi chữ; JetBrains Mono cho SQL, mã, tên cột, giá trị trong lưới
  dữ liệu (`index.css`).
- Mỗi kiểu chữ một lớp (`tokens.css`, `@layer components`): `da-display` 24, `da-heading-1` 20,
  `da-heading-2` 16, `da-heading-3` 14, `da-body` 14, `da-body-small` 13, `da-table` 13, `da-caption` 12,
  `da-label` 12, `da-mono` 12, `da-reading` 15 (văn bản dài), `da-metric` 28 và `da-metric-small` 20 cho
  chỉ số. Tiêu đề một độ đậm (600). Số trong bảng và chỉ số dùng `tabular-nums`.
- Control cao 32px (nhỏ 28px: `Button` `size="sm"`), hàng bảng 40px, vùng bấm tối thiểu 44px trên màn chạm.
- Chuyển động chỉ để báo trạng thái: 120–200ms, `transform` hoặc `opacity`, tắt theo
  `prefers-reduced-motion`.

### 2.4 Icon

Màn dùng `<Icon name>` (`design-system/Icon.tsx`): bộ SVG trong `design-system/icons/`, nét đổi sang
`currentColor` lúc vẽ, cỡ 16 / 14 / 12. Khung (`components/shell/`) và vài component của design-system
(`Dialog`, `ManagePage`) dùng `lucide-react` nét 1.5. Icon không có `label` thì ẩn với trình đọc màn.

### 2.5 Điều cấm

- Chữ in hoa giãn cách, kể cả nút và đầu bảng. Ngoại lệ duy nhất: tiêu đề nhóm của sidebar
  (`AreaSidebar`) và của ⌘K (`CommandPalette`).
- Chấm trạng thái trang trí; trạng thái là chip có chữ (`StatusChip`).
- Chuỗi meta nối bằng dấu chấm giữa; emoji làm icon; thẻ trong thẻ; gradient.
- Số liệu bịa, chỗ giữ chỗ giả làm dữ liệu.
- Mã màu trong component (§2.2); import kit ngoài `design-system/` từ một màn.
- Chữ chạy ra ngoài khung. Bảng là `Table` của `design-system/` (kiểu shadcn: khung `overflow-x-auto`
  quanh `<table>`), tự tính độ rộng cột, không `table-fixed`: một cột không bao giờ hẹp hơn từ dài nhất của
  nó, bảng rộng hơn cột chứa thì cuộn ngang, nên ô bảng không `truncate` (chữ xuống dòng ở khoảng trắng);
  tiêu đề cột và `StatusChip` cắt bằng "…". Một `Button` mang chữ có thể dài (tên, câu hỏi, cả một thẻ) dùng
  `wrap`: xuống dòng và cao theo chữ thay vì cao cố định 28–32px. Một chữ trong flex có `min-w-0` và
  `break-words` hoặc `truncate`. Kiểm bằng cách quét các trang ở 1024, 1280 và 1440px: không phần tử chữ nào
  rộng hơn khung của nó.

### 2.6 Bốn trạng thái của một vùng dữ liệu

Mọi vùng tải dữ liệu đi qua `AsyncRegion` (`design-system/AsyncRegion.tsx`):

| Trạng thái | Vẽ |
| --- | --- |
| Đang tải | dưới 300ms không vẽ gì, sau đó skeleton đúng hình; dữ liệu đã hiện thì giữ trong lúc tải lại |
| Lỗi | băng lỗi trong vùng (cái gì hỏng, nút "Thử lại"); phần còn lại của trang vẫn dùng được |
| Thiếu quyền (403) | `AccessDenied`: cái gì bị từ chối, thiếu vai trò nào, form xin quyền khi API gửi khối `access` |
| Rỗng | `empty`: nói cái gì nằm ở đây và một hành động làm đầy nó |

Một thao tác ghi bị từ chối được báo một lần trên toàn app (toast); một lần đọc bị từ chối do màn vẽ.

## 3. Khung: bốn app

```
┌──┬──────────────────┬──────────────────────────────────────────┬─────────┐
│⋮⋮│ Agents           │ [ô] Tiêu đề trang        tab · tab [+ Tạo]│ Agent   │
│⌂ │ [Data Space ▾]   │     mô tả một dòng                       │ (bật/   │
│  │ XÂY DỰNG         ├──────────────────────────────────────────┤  tắt)   │
│  │  Agents          │ nội dung theo mẫu màn (§4)               │         │
│  │  Prompt → Agent  │                                          │         │
│⌕ │ PHỐI HỢP …       │                                          │         │
│🔔│                  │                                          │         │
│✦ │                  │                                          │         │
│Ⓐ │                  │                                          │         │
└──┴──────────────────┴──────────────────────────────────────────┴─────────┘
 AppRail  AreaSidebar        PageHeader + trang                    AgentPanel
```

### 3.1 App và địa chỉ

| App | `AreaId` | Host khi có bảng host | Tiền tố khi không có |
| --- | --- | --- | --- |
| Agents | `agents` | `agents.<domain>` | `/agents` |
| Dữ liệu | `data` | `data.<domain>` | `/data` |
| Phân tích | `analyst` | `analyst.<domain>` | `/analyst` |
| Quản trị | `admin` | `admin.<domain>` | `/admin` |
| (gốc) Trang chủ, Cài đặt | `home`, `account` | `<domain>` | `/`, `/account` |

Hai trang của app Agents có địa chỉ riêng ngoài sidebar chung: `/agents/hub` (Agent Hub, một mục trong nhóm
"Xây dựng") và `/agents/studio/<id agent>` (Prompt Studio, mở từ nút "Thử mục tiêu" của trang agent; sidebar
vẫn sáng mục Agents qua `RAIL_PARENT`).

App và nhóm trang của chúng ở `components/shell/areas.ts` và `constants.ts` (`AREAS`, `AREA_RAILS`). Một
bản build, một image chạy được cả hai cách; chọn cách nào là cấu hình runtime `VITE_APP_HOSTS`
(`lib/runtimeConfig.ts`): JSON `{"root": …, "agents": …, "data": …, "analyst": …, "admin": …}`, trống thì
chạy theo tiền tố (local, test, `make deploy-local`, `make tilt`).

Mã chỉ gọi `navigate(area, page, id)` (`AppStateContext.tsx`) hoặc `<AppLink area page id>`. URL thật do
`hrefOf` (`frontend/src/appHosts.ts`) quyết:

- không có bảng host: `/<area>/<page>/<id>`;
- `area` ở host đang mở: `/<page>/<id>`, router tự chuyển;
- `area` ở host khác: `https://<host>/<page>/<id>?space=<Data Space đang chọn>`, chuyển trang thật;
- app không có trong bảng nằm trên host gốc, giữ tiền tố.

`router.tsx` xác định app theo hostname (`appOfHost`) và viết lại đường dẫn của host đó; trang không có
là "Không có màn hình này". Production: `deploy/k8s/production/ingress.yaml`
đưa năm host vào service `frontend`, `api.<domain>` vào Kong, `auth.<domain>` vào Keycloak; giá trị cài đặt
ở `deploy/rollout/README.md` (`app_domain`, `ingress_class`, `tls_cluster_issuer`).

### 3.2 Link cũ

`legacyTarget` / `resolveLegacy` (`appHosts.ts`) phân giải đường dẫn có tiền tố khu vực, có thể kèm `?query`, mà backend
ghi vào thông báo, email, Slack, cùng bookmark cũ. Link tuyệt đối (`https://…`, `//…`) hoặc không bắt đầu bằng `/` cho
`null`:

- `/analysis/…` → `analyst`;
- trên host gốc, `/<app>/…` của một app có host riêng → chuyển hẳn sang host đó;
- trên host của app, tiền tố trùng app bị bỏ;
- `/admin/access/policies/<id>` → `admin/POLICIES/<id>`, `/data/datasets/<id>` → `data/TABLE/<id>` (không id: `CATALOG`);
- `/needs-you` → `/home?inbox=open`; `/needs-you/proposal/<id>` và `/needs-you/approval/<id>` →
  `/home/request/<id>` (`features/inbox/LegacyRequest`: tìm yêu cầu theo `source_ref`, kể cả yêu cầu đã đóng,
  rồi chuyển tới trang đối tượng); `/needs-you/conflict/<id>` → `/home?request=<id>` (§3.7).

Trung tâm thông báo (`features/notifications/notificationRoute.ts`, `routeOf`): thông báo `hitl` mở yêu cầu theo
`source_ref`; thông báo khác mở trang mà `legacyTarget(link)` chỉ ra, chỉ khi trang đó có trong `ROUTE_MAP`, bằng
`navigate`. Link lạ thì dòng chỉ để đọc, nên một `link` trong DB không đưa ai ra khỏi app. Mọi mẫu link backend ghi
nằm trong `features/notifications/backendLinks.json`: `tests/unit/repo/test_notification_links.py` giữ tệp khớp với
`backend/services`, và vitest kiểm từng mẫu mở một trang.

### 3.3 Cột icon, sidebar, đầu trang

- **Cột icon** (`AppRail`, 56px, nền `--shell`): trên cùng **Chuyển app** (`AppSwitcher`, popover bốn app
  kèm một dòng mô tả, app đang mở được đánh dấu; Quản trị chỉ hiện với `admin`, `compliance`,
  `audit_read`), rồi Trang chủ. Cuối cột: ⌘K tìm mọi thứ (`CommandPalette`), chuông thông báo kèm số việc
  chờ bạn (yêu cầu HITL đang mở), nút Agent, tài khoản (Hồ sơ, Thông báo, Phím tắt, Đăng xuất). Chưa có nút
  trợ giúp.
- **Sidebar của app** (`AreaSidebar`, 220px, nền `--muted`): tên app, chọn Data Space, rồi các nhóm của
  `AREA_RAILS`, mỗi mục một icon và số đếm. App có từ hai nhóm trở lên thì mỗi nhóm gập lại dưới tiêu đề
  của nó (nút có mũi tên, `aria-expanded`): nhóm chứa trang đang mở tự mở, nhóm người dùng mở thì giữ mở
  qua các lần vào (`localStorage` `da.sidebar.open.<app>`). Trang con (`DOOR_LINKS`) thụt vào dưới trang
  cha và chỉ hiện khi trang cha hoặc một trang con đang mở; trang chi tiết làm sáng trang cha (`RAIL_PARENT`). Một trang có lối vào ở sidebar thì không nằm trong `DOOR_LINKS`.
  Người chỉ hỏi không thấy các trang chuẩn bị dữ liệu (`ASKER_*_HIDDEN`). Thu gọn là ẩn hẳn, nhớ trong
  `localStorage`. Trang chủ (`AREA_LANDING`) không có sidebar; khi đó, hoặc khi sidebar thu
  gọn, menu Data Space nằm ở cột icon.
- **Đầu trang** (`PageHeader`): ô icon theo loại đối tượng, tiêu đề, mô tả một dòng, tab của trang ở bên
  phải, nhiều nhất một nút chính. Breadcrumb do khung vẽ, trang nối thêm đuôi.

### 3.4 Bảng Agent

`AgentPanel`, 360px bên phải; dưới 1024px nổi trên nội dung, dưới 768px rộng hết màn. Bật bằng nút ở cột
icon hoặc phím `.`, Esc đóng, chỉ mở khi Data Space đã sẵn sàng. Hỏi qua cùng `POST /v1/questions` và
`useQuestionStream` của Hỏi đáp, trên cùng khuôn chat của §5.1 (bong bóng, `PromptBox`, pill gợi ý, bám đáy, câu
trả lời vẽ markdown); "Mở đầy đủ" mở cuộc trò chuyện ở Hỏi đáp; câu gợi ý theo app. Tên trang
đang mở được hiện, chưa gửi kèm câu hỏi (AN-02). Đây là chữ ký của sản phẩm: agent ở cạnh mọi màn.

### 3.5 Điện thoại

Dưới 768px cột icon nằm ngang trên cùng, sidebar ẩn, `MobileTabBar` ở dưới: người chỉ hỏi có Hỏi, Ghim
(Dashboard), Của tôi (Phiên làm việc), Bản tin; người chuẩn bị dữ liệu có Hỏi, Dữ liệu, Thông báo (chuông,
mở thẻ Chờ bạn, kèm số việc chờ), Bản tin. Phần còn lại qua ⌘K.

### 3.6 Data Space và đăng nhập qua các app

`localStorage` theo origin, nên link sang app khác mang `?space=<id>`; `useInitialSpace` đọc nó trước
`localStorage`, lưu lại, rồi xoá khỏi URL; một `space` người xem không có thì bỏ qua. Token cũng theo
origin: lần đầu vào một subdomain, `keycloak-js` lấy phiên SSO bằng `check-sso`, không hỏi lại mật khẩu.
Đăng xuất về domain gốc (`signedOutAddress`).

### 3.7 Việc chờ bạn

Việc chờ người quyết không có trang hay app riêng ([D99](../DECISIONS.md)). Mỗi yêu cầu HITL đang mở nằm trên
trang của đối tượng nó nói tới ([database](database.md) §4.5), trong khối "Việc chờ bạn ở đây"
(`features/inbox/SubjectRequests`) ở đầu nội dung trang: mọi yêu cầu mở của đối tượng đó, ai phải quyết cũng vậy,
mỗi dòng có tiêu đề, mức rủi ro, hạn và nút "Xem và quyết định"; dòng người khác phải quyết ghi "Giao cho <tên>".
Không có yêu cầu thì khối không hiện. Trang của mỗi loại đối tượng ([database](database.md) §4.5) ở `SUBJECT_PAGE`
(`features/inbox/subjectRoute.ts`), ví dụ `feedback` mở `data/FEEDBACK/<id>` (§4.5); yêu cầu không gắn đối tượng mở trên
Trang chủ.

- **Ngăn kéo yêu cầu** (`RequestDrawer`, gắn một lần trong `AppShell`) mở theo `?request=<id>` trên trang bất kỳ,
  nên link chia sẻ được: đề xuất, tác động, các lựa chọn và quyết định; nút quyết định chỉ hiện khi `can_decide`
  ([api](api.md) §8). Yêu cầu đã đóng hiện chỉ đọc cùng kết quả; id không đọc được thì báo "Yêu cầu này đã được
  xử lý hoặc không còn" và bỏ tham số.
- **Chuông** (`NotificationDrawer`) có ba thẻ: Thông báo, Chờ bạn (mọi yêu cầu đang chờ người xem; bấm một dòng mở
  trang đối tượng với `?request=`), Đã xử lý (tuần này). `?inbox=open` mở thẳng thẻ Chờ bạn.
- Trang chủ giữ thẻ `NeedsYouCard` và bản tin tóm tắt (`BriefingCard`, cả desktop lẫn di động); thẻ tiến độ làm quen chờ UI-33 (các bước thật). "Quy tắc tự trả lời" nằm ở Cài đặt (`/account`, mục `RULES`).

## 4. Mẫu màn

### 4.1 Tám mẫu

Mỗi màn chọn một mẫu; không tự chế mẫu mới khi một mẫu dưới đây làm được.

| Mẫu | Bố cục | Dùng cho |
| --- | --- | --- |
| **A. Danh mục quản lý** | thanh "Tìm thấy X / Y", ô tìm, nút lọc theo nhóm có số đếm cạnh ô tìm, chọn nhiều, thao tác hàng loạt · bảng · phân trang · bấm hàng mở panel chi tiết bên phải, không chuyển trang | Nguồn, Kết nối, Lượt nạp, Tải tệp, Tài liệu, Chỉ số, Pipelines, Tri thức, Người dùng, Chính sách, Agent, Kỹ năng |
| **B. Bàn làm việc** | trái: danh sách bước hoặc đối tượng · giữa: trình soạn (SQL, công thức) · dưới hoặc phải: lưới kết quả có kiểu cột, số dòng, nút Chạy; tab Kết quả · Vết · Log | SQL, Chuẩn bị dữ liệu, bước của Pipeline, Kỹ năng |
| **C. Dựng biểu đồ** | trái: trường dữ liệu · trên: kệ "Hiển thị" và "Theo" · phải: tuỳ chọn dạng accordion · giữa: biểu đồ, xuất | Khám phá |
| **D. Đồ thị** | canvas nút-cạnh, phóng to, tìm nút · chọn nút mở panel chi tiết với thao tác | Lineage, luồng Pipeline, Semantic models |
| **E. Bảng trạng thái** | ba thẻ tóm tắt · bảng theo đối tượng có lọc · tab Hiện tại / Dòng thời gian | Quy tắc chất lượng, Giám sát, Agent Review |
| **F. Dòng thời gian** | trục dọc, mỗi mốc một phiên bản hoặc sự kiện · chọn hai mốc để so | Kỳ chốt, Thay đổi hồi tố, So sánh bản, Lượt chạy |
| **G. Tài liệu** | trái: cây bộ sưu tập · giữa: xem trước hoặc trình sửa · phải: thông tin, hiệu lực, chất lượng trích | Thư viện, Tài liệu, Tri thức |
| **H. Hội thoại** | luồng hỏi đáp, bước của agent gập lại, nguồn và nhãn tin cậy cạnh số | Hỏi đáp (§5), Phiên làm việc |

Dashboard là bảng KPI của các chỉ số đã chứng nhận (`features/analysis/DashboardPage.tsx`, `lib/v1/kpiBoard.ts`):
tháng đủ gần nhất, so tháng trước, mười hai tháng; ghim và làm mới thuộc Phiên làm việc.

### 4.2 Hợp đồng của trang quản lý

Bắt buộc cho mọi danh sách bản ghi: **tạo, xem, sửa, xoá** (xoá có xác nhận hoặc hoàn tác), **phân trang**
theo cursor của API, **lọc**, **tìm kiếm**. Thiếu một thì trang chưa xong; API chưa hỗ trợ thì màn ghi rõ
và việc vào [BACKLOG](../BACKLOG.md), không làm giả.

- `ManagePage` (`design-system/ManagePage.tsx`) dựng mẫu A trên một `TableView`: "Tìm thấy X / Y", ô tìm và
  ngay cạnh nó một nút lọc cho mỗi facet (`FacetFilter`, kiểu faceted filter của bảng shadcn: nút viền đứt
  ghi tên facet và giá trị đã chọn, bấm mở danh sách ô chọn kèm số hàng mỗi giá trị còn lại, có ô tìm khi quá
  8 giá trị), "Bỏ lọc (n)", ô chọn từng hàng và chọn hết, menu từng hàng, phân trang, bốn trạng thái (§2.6),
  panel chi tiết (`detail`, `openKey`). Cột bên trái chỉ còn cho điều hướng riêng của trang (`nav`, vd.
  danh sách bộ sưu tập), không cho bộ lọc. Tạo, sửa, xoá là của trang (dialog và API của nó); `ManagePage`
  chỉ đặt chỗ.
- Panel chi tiết (`DetailPanel`): mở bằng một nút thì focus vào panel, đóng thì trả focus về nút đó. Panel mở
  hay đổi tiêu đề lúc người dùng đang gõ trong một ô chữ (textarea, input chữ) thì focus ở lại ô đó.
- Bảng vừa màn: trang quản lý đặt gốc `flex h-full min-h-0 flex-col` (vùng cuộn của `AppShell` cho nó chiều cao),
  vùng nội dung `flex min-h-0 flex-1 flex-col`, và bảng nhận `fill` (`Table`, `RecordTable`, `ManagePage`):
  khung bảng lấy phần cao còn lại (tối thiểu 240px), thân bảng cuộn dưới tiêu đề cột dính, thanh công cụ ở
  trên và thanh phân trang ở dưới luôn trong tầm nhìn. Số dòng mỗi trang cố định và chọn được ở thanh phân
  trang (20 / 50 / 100, `useTableView.setPageSize`, `?size=` khi bảng giữ trạng thái trên địa chỉ), không tự
  tính theo chiều cao cửa sổ: số trang không nhảy khi đổi cỡ cửa sổ. Trang nhiều khối (giám sát, ma trận
  quyền, bảng phụ trong panel) giữ chiều cao tự nhiên.
- Hàng lọc: mọi control cao 32px; ô tìm co giãn 240–360px (`SEARCH_WIDTH`), ô chọn rộng theo nội dung trong
  160–240px (`FILTER_WIDTH`), nên hàng chỉ xuống dòng khi đã hết chỗ ngang. Một trang có một hàng lọc: bộ lọc
  gửi lên API và bộ lọc trên các dòng đã tải nằm cùng hàng.
- Ngày: `DateField` là ô gõ dd/MM/yyyy; `DatePicker` thêm nút mở lịch tháng; `DateRangePicker` chọn khoảng
  hai ngày (cả hai đều tính) kèm mốc nhanh Hôm nay / 7 ngày / 30 ngày / Tháng này. Cả ba nhận và trả chuỗi ISO
  ngày; trang đổi khoảng ngày thành [0 giờ ngày đầu, 0 giờ ngày sau ngày cuối) theo giờ địa phương khi gọi API.
  Ngày gõ dở cho giá trị rỗng như ô chưa gõ, nên `DatePicker` báo `onEntryChange` (`empty` / `partial` /
  `complete`): form phân biệt "chưa nhập đủ" với "không nhập". Hạn truy cập không bao giờ suy ra từ ô rỗng:
  thêm thành viên Data Space (`MemberAddDialog`) cần một ngày đủ, từ hôm nay trở đi, hoặc ô "Không có hạn"
  được đánh dấu.
- Danh sách quá dài để đọc hết (nhật ký kiểm toán, sự kiện bảo mật) đọc từng trang cursor bằng `useV1Pages`:
  thanh phân trang chia các dòng đã tải, bên cạnh ghi "Đã tải N dòng mới nhất, còn nữa" và nút "Tải thêm".
  Danh sách nhỏ mà màn đếm và tìm trọn (người dùng, Data Space, thành viên, yêu cầu quyền, DSR) đọc đến
  trang cuối bằng `allPages`.
- Panel bên phải (`SidePanel`): dưới 1280px không ẩn mà xếp xuống dưới nội dung, hoặc lên trên với
  `firstWhenNarrow` (cảnh báo của Giám sát); hàng chứa nó dùng `SIDE_PANEL_ROW`.
- Tải tệp dựng ở trình duyệt đi qua `lib/csv.ts` (`downloadBlob`, `downloadCsv`: BOM, CRLF, ô chống công
  thức): thẻ `a` gắn vào trang và URL chỉ thu hồi sau lượt bấm, vì thu hồi ngay trên thẻ rời trang làm
  Firefox và Safari huỷ tải. Tệp do server tạo (bản xuất câu trả lời, bản xuất kiểm toán) tải lúc bấm từ
  route `…/file` của api bằng bearer token (`v1Blob`) rồi qua `downloadBlob`: link ký của MinIO trỏ vào máy
  trong cụm, trình duyệt ngoài cụm không mở được. Đọc lại trạng thái job không tải gì và không ghi audit.
  Bản xuất kiểm toán chọn Excel (.xlsx, mặc định), CSV hoặc JSONL cạnh nút "Xuất cho kiểm toán".
- `useBulkAction` (`design-system/useBulkAction.tsx`): một thao tác trên các hàng đã chọn (xoá, lưu trữ,
  khôi phục) gọi API từng hàng một, toast nói hàng nào đã xong; có `confirm` thì hỏi trước, và hàng bị từ
  chối ở lại trong dialog kèm lý do. Một thao tác trên một hàng đi qua đúng hàm đó với một hàng.

### 4.3 Form

- Trường lấy từ schema request của API (`lib/v1/schema.ts`): không thiếu trường bắt buộc, không thêm
  trường API không nhận. `useSchemaForm(schema, defaults)` (`design-system/Form.tsx`) là
  `react-hook-form` với `zodResolver`, kiểm khi rời trường.
- Form vừa nội dung: ≤ 6 trường là dialog, `FormRow` nhãn bên trái, control bên phải; nhiều hơn là trang
  hoặc sheet chia nhóm. Không kéo dialog rộng hơn nội dung.
- Nút chính ở cuối bên phải, "Huỷ" là nút phụ. Lỗi hiện dưới trường; gửi lỗi đưa focus về trường sai đầu tiên.

### 4.4 Màn duyệt

Mọi màn duyệt (đề xuất, phiên bản kỹ năng, kết quả thu thập, câu trả lời bị báo sai) giữ các luật sau:

- **Đánh giá rồi mới sửa**: người duyệt đọc thay đổi (câu tóm tắt của API, bên cạnh là giá trị hiện tại
  và giá trị đề xuất; diff thô nằm sau "Chi tiết kỹ thuật") rồi chọn Từ chối, Yêu cầu sửa hoặc Chấp nhận.
  Từ chối phải có lý do.
- **Người tạo không tự duyệt**, trừ khi tổ chức bật `allow_self_approval` ([database](database.md) §4.1); bước hai (BR-119) là một người khác giữ quyền `compliance`, màn nói bước
  một đã xong hay chưa.
- Khi lượt eval đổi kết quả của vài mục, Chấp nhận chờ người duyệt xác nhận đã xem từng mục (BR-28).
- Bản ghi đã đổi dưới tay người duyệt thì API từ chối (OCC, `If-Match`, xem [api](api.md)); client quên
  ETag cũ và đọc lại trước lần ghi sau (`lib/v1/client.ts`).
- `make approve-space` duyệt cả một Data Space theo đúng các route đó; người vẫn quyết.

### 4.5 Màn của Agents, Phân tích và Dữ liệu

- **Agents** (`AgentTeamPage`, mẫu A): lọc theo trạng thái có số đếm, cột người sở hữu, ngân sách tháng và đã chi,
  phiên bản đang chạy; hàng loạt khoá, mở khoá, cho nghỉ hưu (`:retire`, 409 kèm lý do từng agent; `useBulkAction`
  ghép tên agent với lý do). Không có thao tác tạm dừng agent; tạm dừng là của lượt chạy, ở trang lượt.
  `AgentConfigPage`: tên và ngân sách sửa qua `PATCH /v1/agents/{id}` (`If-Match`, thiếu thì 428; 412 thì đọc lại),
  mục tiêu là cấu hình có phiên bản nên lưu thành phiên bản mới. Aside "Quyền và công cụ" sửa được khi có
  `create_agent`: "Công cụ" là danh sách gắn được, nút "Thêm công cụ" mở `ToolLibrary` chế độ `pick` trong `Dialog`
  (ẩn công cụ `system` và công cụ `restricted_agent_kinds` không chứa loại agent; checkpoint theo BR-70 — gửi ra
  ngoài luôn bật, ghi derived theo mức tự chủ); "Kỹ năng" là `Segmented` Off/All/Selected (Selected mở
  `SkillPickerDialog`, All chụp mọi kỹ năng trong phạm vi lúc lưu). Thay đổi gộp vào nút "Lưu thành phiên bản"; người
  không quản thấy `Fact` chỉ đọc. `create_config` là chốt quyền thật (invariant 13, BR-70). Tab Phiên bản (`VersionsTab`) liệt kê cấu hình và
  triển khai, bản đang phục vụ đứng đầu, chỉ bản đó có nút quay lui (API từ chối với 409 bản khác). Cả hai trang có `SubjectRequests` kind `agent`.
  Mục "Câu hỏi gợi ý" của tab Cấu hình (`SuggestedQuestions`): tối đa 6 câu, thêm, xoá, Lên/Xuống, lưu bằng `PATCH` kèm
  `If-Match` (412 thì đọc lại, 422 hiện lời của api); người không có `create_agent` hay không `can_manage` chỉ đọc. Nút
  "Hỏi agent này" (agent `running` có phiên bản đang chạy) mở `/analyst/ask?agent=<id>`.
- **Agent Hub** (`AgentHubPage`, mẫu A, `/agents/hub`): hai tab.
  - Tab Mẫu: `GET /v1/agent-templates`, bảng tên, nguồn (`builtin` "Có sẵn" hoặc `org` "Của tổ chức"), loại, số kỹ năng,
    số lần dùng, người tạo; bộ lọc nguồn có số đếm, ô tìm kiếm. Bấm một hàng mở panel (`GET /v1/agent-templates/{id}`):
    mục tiêu, kỹ năng (tên kỹ năng thấy được; số kỹ năng không thấy), công cụ, giới hạn, checkpoint. "Dùng mẫu này"
    (cần `create_agent`) mở Prompt → Agent (`/agents/builder/<id mẫu>`), điền sẵn từ mẫu và soạn ngay, dù tên mẫu ngắn.
    "Đổi tên" (`PATCH`, `If-Match`) và "Xoá" có ở panel và menu dòng, chỉ cho mẫu `org` mà người xem được phép sửa; mẫu
    có sẵn không sửa, không xoá.
  - Tab Agent trong Data Space: agent chưa nghỉ hưu của Data Space đang đứng. "Sao chép" (hỏi mã và tên mới,
    `POST /v1/agents/{id}:copy`) cần `create_agent`; "Lưu thành mẫu" (`:save-as-template`, hỏi tên và mô tả) cần thêm `can_manage` của
    agent. Cả hai cũng có ở menu dòng của `AgentTeamPage` và đầu `AgentConfigPage`. Thiếu quyền thì nút ẩn, 403 hiện
    "Thiếu quyền". Kỹ năng bị bỏ khi sao chép hoặc dùng mẫu chỉ được đếm ("N kỹ năng không dùng được ở Data Space
    này", `unusableSkillsText`), không nêu tên; panel mẫu cũng vậy với kỹ năng người xem không thấy.
- **Prompt Studio** (`PromptStudioPage`, mẫu B, `/agents/studio/<id agent>`): bàn làm việc thử mục tiêu của một agent.
  - Cột trái liệt kê lượt chạy thử của agent (`GET /v1/runs?agent_id&is_test=true`), mới nhất trước: giờ, nhãn mục
    tiêu, trạng thái, chi phí. Nhãn là "v<N>" khi mục tiêu của lượt (`run.goal`, không có thì tiêu đề) bằng mục tiêu
    của phiên bản N trong `GET /v1/agents/{id}/configs` (lấy N lớn nhất), còn lại là "bản đang sửa".
  - Ô mục tiêu điền sẵn mục tiêu của phiên bản đang chạy. "Thử" gửi `POST /v1/agents/{id}/test-runs` với `goal`. Khi
    danh sách có lượt `queued`, `planning`, `running`, nút khoá và khung hiện "Xem lượt này"; một 409 có
    `errors[0].field = "run_id"` đọc lại danh sách để thấy lượt đó, 409 khác hiện lý do.
    Danh sách đọc lại mỗi 3 giây trong lúc đó.
  - So sánh hai lượt: mặc định lượt mới nhất với lượt mới nhất chạy mục tiêu của phiên bản đang chạy; ô "So với" chọn
    lượt khác, bấm một hàng ở cột trái đổi lượt chính. Chưa có lượt nào của mục tiêu đang chạy thì khung đề nghị
    "Chạy mục tiêu của v<N>". Mỗi bên đọc `GET /v1/runs/{id}?view=technical`: tab Kết quả hiện từng câu agent tự đặt
    (bước `query`, `resultParts`), câu trả lời kèm nhãn tin cậy (`GET /v1/answers/{answer_id}` rồi `trustOfCode`), số
    bước, thời gian và chi phí; tab Vết dùng `TraceWaterfall`, `SpanDetail` và `useSpanPick` của trang lượt chạy.
  - "Lưu thành phiên bản" (hộp thoại, `change_note` bắt buộc) gọi `POST /v1/agents/{id}/configs` với các trường của
    phiên bản đang chạy, gửi lại đúng như đã đọc (`model_by_task`, `allowed_targets`, checkpoint dạng chuỗi mà worker
    so theo tên; `configBody` trong `lib/v1/agentBuilder.ts`), và `goal` thay bằng bản đang sửa, rồi mở `/agents/agent/<id>?tab=versions` (trang agent đọc
    `tab` ở lần mở đầu). Nút "Thử" và "Lưu" cần `create_agent` và `can_manage` của agent; người thiếu quyền vẫn xem
    được lượt chạy và so sánh, ô mục tiêu chỉ đọc.
- **Agent Review** (`EvaluatePage`, mẫu E): `GET /v1/deployments`; tab Hiện tại liệt kê các đợt `rolling` và `pending_approval`; ba thẻ Đang triển
  khai, Chờ duyệt, Quay lui 30 ngày (đếm theo `finished_at`, tối đa 500 dòng mỗi trạng thái). Chọn một dòng
  (`/agents/evaluate/<deployment_id>`) mở tiêu chí, lưu lượng, quay lui và thêm case; tab Dòng thời gian (`EvalTimeline`)
  chạy lại bộ, sửa case (`PATCH /v1/eval-items/{id}`, đổi đáp án phải có lý do). `EvalReport` là bảng lượt và câu
  sai chung của timeline và `ContextEvalPage`. Mở bằng id agent không có đợt nào đang chạy hay chờ duyệt (nút "Đánh giá" của
  `AgentConfigPage`) thì rơi vào tab Dòng thời gian của agent đó; ở danh sách, timeline có chọn agent.
- **Tools và Skills**: công cụ dùng component chung `ToolLibrary` (trên `ManagePage`), nhóm theo **nguồn**
  (`provider` ở `GET /v1/tools`: facet "Nguồn" = "Tích hợp sẵn" hôm nay; công cụ MCP chiều ra là nguồn riêng khi
  wire-into-agent Part A lên) kèm facet mức quyền; panel chi tiết nêu nguồn, checkpoint mặc định và agent đang dùng
  (đọc từng agent khi panel mở, chưa có route tổng hợp). Cùng component có chế độ `pick` cho dialog chọn công cụ của
  builder (§trên). Thư viện kỹ năng hiện nhóm, nguồn gốc, chạy được hay không, bản đang thử, bản thay thế; trang
  phiên bản có `:retire`, trang đề xuất có `:accept`. Trường API không có thì không vẽ.
- **Agent → Agent** (`OrchestrationPage`): danh sách lượt có con (`GET /v1/runs?has_children`), cây nhiệm vụ,
  huỷ, chạy lại (ẩn khi đã có nhánh chạy lại sau), sửa kế hoạch lượt dẫn. Sự kiện của lượt dẫn đọc bằng polling
  5 giây cho `steward`, dừng khi `done`. Quy ước `agent_call` và nghỉ hưu: [agent](agent.md) §17.
- **Trang chủ**: bản tin và tiến độ làm quen như §3.7.
- **Prompt → Agent** (`CreateAgentPage`): `POST /v1/agents` nhận tên, mục tiêu và checkpoint; các dòng sửa được
  chỉ là ba trường đó, dòng khác chỉ đọc kèm "Sửa sau khi tạo". Ô **Loại agent** (`Select`, nhãn từ
  `features/agents/agentKind.ts`) chọn `kind` lúc tạo, mặc định theo draft/mẫu, gửi kèm `AgentCreate.kind`; cố định
  sau khi tạo (đổi loại có thể phạm `restricted_agent_kinds` của công cụ đã gắn). Mẫu đọc từ `GET /v1/agent-templates`
  (cùng nguồn với onboarding), gửi `template_ref` là id mẫu.
- **Chip "cách hiểu"** của Hỏi đáp: chủ câu hỏi sửa bộ lọc, kỳ, so sánh, kiểu phân tích; `PATCH
  /v1/questions/{id}/plan` rồi chạy lại, màn đọc tiếp luồng sau sự kiện cuối của lượt cũ.
- **Semantic models**: thực thể (mẫu D) có tìm nút, zoom, measure và dimension đầy đủ. `steward` tạo thực thể
  ("Tạo thực thể": mã, tên, mô tả, bảng từ `GET /v1/datasets`, cột khoá chọn từ `GET /v1/datasets/{id}`), sửa
  ("Sửa", chỉ gửi trường đổi; bảng và khoá tắt kèm lý do khi đã có chiều, measure hay chỉ số dùng) và ngừng dùng
  (bắt buộc lý do; bản nháp ngừng dùng ngay, thực thể `active` chờ duyệt), mọi thay đổi khác chờ duyệt
  ([api](api.md) §8.1); lý do không ngừng dùng được hiện thành chữ. Thực thể mới tạo được chọn ngay. Thực thể
  `draft` vẽ viền đứt, nhãn "nháp · chờ duyệt" hoặc "nháp"; bản nháp có lần kiểm khoá trượt hiện lý do và nút "Gửi
  duyệt lại", thực thể `active` có lần kiểm sau lần đổi cuối trượt hiện "Thay đổi gần nhất không được gửi duyệt:
  <lý do>"; `retired` không vẽ. Khi có thay đổi chờ, aside hiện "Đang chờ duyệt: <trường>" và yêu cầu của thực thể
  (`SubjectRequests`), hai nút tắt. Chiều và measure (`EntityParts`): `steward` thêm, sửa (chỉ gửi trường đổi,
  kèm `before`), bỏ trên từng dòng; các op gom vào khay "Thay đổi chưa gửi" (hoàn tác từng op) và đi một lần
  qua `POST /v1/entities/{key}/parts` với `If-Match` của thực thể: bản nháp "Lưu" ghi ngay, thực thể `active`
  "Gửi duyệt" chờ duyệt. Dòng chỉ số đã chứng nhận hay đang duyệt dùng mang nhãn "đang dùng", form khoá biểu thức
  (measure: cả phép gộp, tính cộng) kèm "Chỉ số <mã> dùng measure này — tạo measure mới rồi phiên bản chỉ số
  mới"; dòng có gì dùng thì "Bỏ" tắt và hiện "Không bỏ được: <lý do>". Khi thay đổi `parts` chờ, khung "Đang chờ
  duyệt" liệt kê từng op và mọi nút tắt;
  `/data/entities/<id>` mở sẵn thực thể đó. `steward` cũng tạo quan hệ (cột chọn từ `GET /v1/datasets/{id}`,
  quan hệ vào `pending_review`), và `admin_data` hoặc `steward` quyết định entity link (xác nhận cần
  `reference_entity_id`, BR-169). Chỉ số hiện người sở hữu, cấu thành và nơi dùng,
  không có bộ lọc domain; chỉ số đã lưu trữ vẫn liệt kê.
- **Phản hồi câu trả lời** (`data/FEEDBACK`, `features/feedback/FeedbackPage`, mẫu A; cửa vào dưới Chỉ số, cạnh Error Book,
  chỉ cho người giữ `approve`, người khác nhận `AccessDenied`): `GET /v1/feedback` ([api](api.md) §7.9). Thanh số đếm
  Tốt / Chưa tốt / Báo sai trong kỳ; lọc theo đánh giá, lý do, trạng thái và kỳ (mặc định 30 ngày) ở server; bảng
  thời điểm, câu hỏi ("(hội thoại đã xoá)" khi hội thoại đã xoá, D100), đánh giá, lý do, người gửi, trạng thái; "Tải
  thêm" theo cursor. `/data/feedback/<id>` mở `FeedbackPanel` cho dòng đọc bằng `GET /v1/feedback?id=` (mọi tuổi, bỏ
  qua bộ lọc của bảng; không có thì báo không thấy): `SubjectRequests` kind `feedback`, câu hỏi, tóm tắt câu trả lời,
  "Mở biên nhận" khi `has_receipt`, điều người báo viết, rồi quyết. Dòng `in_review` đã mở yêu cầu duyệt: panel không có
  nút quyết, chỉ dòng nói quyết ở yêu cầu đó (khối "Việc chờ bạn ở đây" mở drawer), và đọc lại dòng mỗi 5 giây tới khi
  nó được quyết. Dòng `open` (`down`, `wrong`) có Từ chối (bắt buộc lý do), Xác nhận, Xác nhận và thêm vào bộ eval
  (tắt khi một quyết đang gửi). Dòng `confirmed` chưa có mục eval có "Thêm vào bộ eval". Form: bộ eval đang mở, đáp án
  mặc định là con số người báo (để trống khi `numbers_hidden`: server lấy con số gốc), hành động đúng mặc định
  `answer`; gọi PATCH rồi `:to-eval`, lỗi ở bước sau thì thử lại chỉ `:to-eval`. Phản hồi của chính mình không có nút
  quyết.

## 5. Hỏi đáp

Mẫu H, ở `analyst/ASK` (`features/ask/`). Một cuộc trò chuyện có URL `/analyst/ask/<conversation_id>`
và mở lại được.

### 5.1 Bố cục

- Trái: `ConversationPanel`, dữ liệu từ `GET /v1/conversations` qua `useConversations` (phân trang cursor, cuộn
  tới cuối tải trang tiếp).
  - Nhóm "Đã ghim", rồi các nhóm theo lần hỏi cuối (`recency.ts`, theo lịch giờ Hồ Chí Minh): Hôm nay, Hôm qua,
    7 ngày qua, 30 ngày qua, Cũ hơn. Mỗi dòng (`ConversationRow`) có tiêu đề, giờ (hôm nay) hoặc ngày hỏi cuối,
    chấm "đang chạy" khi có câu chưa xong, nhãn "Phiên" khi thuộc một phiên làm việc. Kênh `api` ẩn mặc định.
  - Menu `⋯` của dòng: Đổi tên tại chỗ (Enter lưu, Esc huỷ), Ghim / Bỏ ghim (`PATCH`, không đổi thứ tự theo
    thời gian), Xoá (toast "Hoàn tác" gọi `:restore`). Xoá chỉ ẩn: câu trả lời, biên nhận và báo sai còn nguyên.
    Xoá hội thoại đang mở thì Hỏi đáp về cuộc trò chuyện mới. API từ chối thao tác nào thì toast lỗi kèm lý do.
  - Danh sách đọc lại khi một câu hỏi được nhận và khi lượt của nó xong (`useQuestionStream`).
  - Ô tìm khớp tiêu đề và nội dung các câu hỏi, tìm ở server.
  - Dưới 1024px cột ẩn; nút "Cuộc trò chuyện" trên đầu Hỏi đáp mở cùng danh sách trong `Drawer`.
  - Mở link của hội thoại đã xoá (`GET` trả 410): `Notice` "Hội thoại này đã xoá" kèm nút Khôi phục (chờ
    `:restore` xong rồi mở lại), không phải trang lỗi chung.
- Trang `/analyst/conversations` (`ConversationsPage`, theo hợp đồng trang quản lý §4.2): tìm, lọc theo kênh và
  khoảng ngày, chọn nhiều để xoá và khôi phục hàng loạt, xem hội thoại đã xoá, phân trang cursor.
- Giữa: `EmptyChat` khi chưa hỏi (lời chào và ô hỏi ở giữa màn, câu gợi ý từ chỉ số đã chứng nhận và tài liệu của Data Space, hoặc của agent đang chọn (§5.2), thành pill dưới ô hỏi, rồi hội thoại gần đây),
  hoặc `Thread` (mỗi câu hỏi `UserMessage`, mỗi lượt trả lời `AssistantTurn`).
- Khuôn chat chung (`design-system/Chat.tsx`, theo ChatGPT và Claude), dùng cho Hỏi đáp và `AgentPanel`: một cột
  đọc ở giữa (`CHAT_COLUMN`, tối đa 768px) cho cả luồng và ô hỏi; câu của người hỏi là bong bóng bên phải
  (`UserBubble`), câu của agent là chữ thường không khung; ô hỏi là `PromptBox` (thẻ bo tròn, chữ ở trên, hàng
  công cụ dưới: "+", agent trả lời dạng `Select` `look="ghost"`, nút gửi tròn); câu gợi ý và "Hỏi tiếp" là
  `SuggestionPills`. Luồng bám đáy (`useStickToBottom`): chữ mới kéo luồng xuống khi người đọc đang ở cuối, cuộn lên
  đọc thì thôi và hiện nút tròn "Xuống tin mới nhất". Hàng thao tác dưới câu trả lời luôn hiện ở lượt cuối, ở
  lượt trước hiện khi rê chuột hoặc focus. Con số vẫn đứng trước (E1): dòng "Cách làm" nằm dưới câu trả lời,
  không lên trên như "Thought for" của ChatGPT.
- Phải: khung **"Cách làm"** của một lượt (`TurnPanel`, §5.7): các bước, các truy vấn, các nguồn, các tệp. Từ 1280px trở lên
  khung nằm cạnh luồng chat và luồng hẹp lại; dưới đó khung nổi đè lên luồng (`DetailPanel`). Nút "Cách làm" trên đầu
  trang mở khung trên lượt cuối, tab gần nhất, hoặc đóng nó.
- Lớp phụ mở từ câu trả lời: biên nhận (`ReceiptDrawer`), "Bối cảnh nghiệp vụ" (`BusinessNotesDrawer`: mục tiêu,
  mùa vụ, quy tắc nội bộ agent đọc kèm số), Lưu vào tri thức (`SaveToKnowledgeDialog`), Xuất (`ExportDialog`).

### 5.2 Ô hỏi

`ChatComposer`. Mọi lựa chọn của ô hỏi là một reducer (`chat/composerState.ts`, mẫu Command), giữ ở
`AskDataPage` để còn nguyên khi ô hỏi chuyển từ `EmptyChat` xuống dưới luồng. Menu "+", `@` và nút x của chip
gửi cùng các action; chip vẽ từ state. Mọi lối hỏi (gõ, câu gợi ý đầu, "Hỏi tiếp", "Hỏi lại" của biên nhận, trả lời
câu hỏi lại) đi qua `ask` của `AskDataPage`: ghép lệnh của dạng câu trả lời và tên các chip vào chữ (`composeText`),
đọc request từ state (`askOptions`), rồi dùng hết chip dạng câu trả lời; nên chip và request không lệch. Ô hỏi chỉ
trao chữ đã gõ. Placeholder "Hỏi về dữ liệu".

- Nút "+" bên trái ô (`chat/ComposerMenu.tsx`, `Menu` của design-system có mục con), mở lên trên, đi được bằng
  bàn phím; chọn xong hay đóng, con trỏ về ô hỏi. Dưới 640px menu rộng gần hết màn và mục con mở ngay dưới dòng của nó. Bốn mục:
  - **Trả lời kỹ** (bật/tắt): chip "Kỹ", gửi `answer_depth = careful`, chạy chế độ `DEEP` của agent
    ([agent](agent.md) §1.2). Mặc định Nhanh. `/report` (gõ hay chip "Báo cáo") luôn gửi Kỹ, không cần chip "Kỹ",
    và xin agent viết theo các phần có tiêu đề `##`: Tóm tắt, Kết quả chính, Phân tích, Lưu ý và giới hạn, Đề xuất;
    phần nào không có căn cứ thì bỏ (`commandPrompt`). Trang báo cáo lấy mục lục từ các tiêu đề đó (§5.9).
  - **Dạng câu trả lời**: Biểu đồ, SQL, Dữ liệu, Báo cáo, Dự báo (các lệnh có `form` trong `chatCommands.ts`).
    Chọn một, chip mang tên nó; khi gửi câu hỏi thành `"/<lệnh> <câu hỏi>"` như gõ tay.
  - **Thêm chỉ số hoặc chiều**: ô tìm và cùng danh sách, cùng cách lọc của `@` (`pinOptions`).
  - **Cách đọc dữ liệu**: Dữ liệu hiện tại (mặc định), Số đã chốt của kỳ (chip "Số đã chốt"), Như đã biết tại…
    (`DateField` ngày và giờ, không nhận mốc sau bây giờ; chip "Như tại 01/12/2026 17:00"). Gửi `knowledge_mode`
    và, khi là `at`, `knowledge_at` ([agent](agent.md) §8.3). Tooltip của chip nói chế độ nghĩa là gì.
- Chip ở lại cho các câu sau tới khi người hỏi bỏ; riêng "Dạng câu trả lời" chỉ cho một câu. Chip một mình không
  phải câu hỏi: ô trống không gửi được. `/new`, `/help`, `/status` gõ khi có chip vẫn chạy ở client, không bị bọc
  trong lệnh của chip, và chip còn nguyên.
- Bộ chọn agent (`AgentPicker`) cạnh ô hỏi: "Hệ thống chọn" (không gửi `agent_id`) hoặc một agent của Data Space từ
  `GET /v1/agents?askable=true`. Agent đang chọn nằm trong URL `?agent=<id>` (`/analyst/ask?agent=<id>` là đích của
  "Hỏi agent này"); mỗi câu gửi `agent_id` đang chọn. Gợi ý theo ba nguồn, theo thứ tự: câu của chủ agent (nhãn "Gợi ý
  cho agent này"); không có thì câu tự sinh từ chỉ số trong phạm vi của agent, kèm tài liệu khi agent có `doc.search`
  (nhãn "Gợi ý tự động từ phạm vi của agent"); không chọn agent thì gợi ý của Data Space, không nhãn. Câu trả lời theo
  agent có nhãn "Trả lời bởi <tên> · v<phiên bản>" mở trang agent (agent đã xoá: "Trả lời bởi agent"). `?agent=` chỉ có
  hiệu lực khi agent nằm trong danh sách hỏi được của Data Space đang mở: link từ Data Space khác, đổi Data Space hay
  agent đã dừng đều về "Hệ thống chọn", và gợi ý chỉ hiện khi đã đọc xong agent. Api trả 404 (không thuộc Data Space)
  hay 409 (không còn hỏi được) cho agent đang chọn thì màn hình báo và đặt lại bộ chọn về "Hệ thống chọn"; "Hỏi lại"
  hỏi lại theo agent của lượt đó ([agent](agent.md) §19).

- `@` mở danh sách chỉ số và chiều của mô hình khám phá; mục chọn thành chip, khi gửi tên chip được ghi
  vào đầu câu hỏi (sau lệnh). Không có trường request riêng.
- `/` mở các lệnh (`features/ask/chatCommands.ts`). `/new`, `/help`, `/status` chạy ở client. `/chart`,
  `/sql`, `/data`, `/report`, `/forecast` đổi câu hỏi thành một prompt có mục tiêu rõ rồi đi qua đúng
  đường hỏi đáp, Data Space và quyền hiện có; không phải một đường chạy SQL mới.
- Gửi được câu tiếp khi lượt trước còn chạy: `useQuestionStream` giữ hàng đợi theo thứ tự, hiện các câu
  đang chờ, chạy lần lượt trong cùng cuộc trò chuyện. "Dừng" gọi `POST /v1/questions/{id}:cancel` và xoá
  hàng đợi. Huỷ dừng nút đang chạy ([agent](agent.md) §3.3), phát `cancelled`, lưu lượt thành từ chối.

### 5.3 Luồng và mở lại

`useQuestionStream` (`features/ask/hooks/useQuestionStream.ts`): `POST /v1/questions` (202, cần
`X-Data-Space`), đọc `GET /v1/questions/{id}/stream` với `Last-Event-ID` tới sự kiện `done`, rồi
`GET /v1/answers/{id}`. Mỗi lượt giữ `questionId` và `answerId` của server, nên 👍/👎, Lưu tri thức, Biên
nhận và Xuất thao tác trên câu trả lời thật. Mở lại một cuộc trò chuyện: lượt đã xong đọc các bước qua
`GET /v1/questions/{id}/steps`; lượt còn chạy theo luồng từ sự kiện đầu. Các sự kiện và hình của một bước
ở [agent](agent.md). Mỗi câu hỏi giữ cách nó được hỏi (`asked`: `answer_depth`, `knowledge_mode`, `knowledge_at`),
lượt mới lấy từ state lúc gửi, mở lại lấy từ các lượt của `GET /v1/conversations/{id}`; "Hỏi lại" hỏi đúng
như thế.

### 5.4 Một lượt trả lời

Câu hỏi của lượt (`UserMessage`) có nhãn nhỏ bên dưới khi không ở mặc định: "Kỹ", "Số đã chốt", "Như tại …".
Nhanh và Dữ liệu hiện tại không có nhãn.

Thứ tự vẽ của `AssistantTurn` (`features/ask/chat/AssistantTurn.tsx`), trên xuống:

1. Chưa có khối nào: chỉ một dòng "Đang tính · N giây · **Xem các bước**"; "Xem các bước" mở khung "Cách làm"
   trên các bước đang chạy.
2. Câu trả lời, ngay khi khối đầu tiên tới, kể cả lúc còn chạy: `AnswerBlocks` (§5.5). Thay vào chỗ đó là
   `RefusalCard` khi lượt bị từ chối (hành động tiếp theo theo `next_action`: thử lại, diễn đạt lại, hỏi
   người phụ trách) hoặc `ClarificationCard` khi agent hỏi lại; câu hỏi lại luôn đứng trước mọi số. Lượt
   lỗi giữa chừng giữ các khối đã tới, có băng lỗi bên trên. Khối đã tới mà lượt còn chạy: dưới câu trả lời có
   dòng "Vẫn đang làm · N giây · **Xem các bước**", hết khi lượt dừng. Câu trả lời đã xong có từ hai tiêu đề `##`
   (`reportOutline`, thường là câu `/report`) có nút "Mở báo cáo" ngay dưới các khối (§5.9); nút không đoán từ chữ
   câu hỏi.
3. "Đi sâu" (`DrillPicker`): chọn một cột của biểu đồ và một chiều thì gửi câu tiếp "Đi sâu … theo …".
4. Thẻ "Vì sao" (`DecompositionCard`): plan đề xuất kỹ năng phân rã; chỉ chạy khi người hỏi bấm, rồi vẽ
   waterfall, đóng góp, phương pháp, mức tin cậy.
5. **"Cách tính"** (`HowCalculated`), đóng sẵn: tên chỉ số, kỳ, bộ lọc và việc sửa chip, rồi link "Xem SQL" mở
   tab Dữ liệu của khung trên truy vấn của câu trả lời.
6. **"Cách làm · N bước · T giây"**, thêm "k bước lỗi" khi có: một dòng bấm được, chỉ khi lượt đã dừng, mở khung
   "Cách làm" (§5.7). Không có danh sách mở tại chỗ.
7. Hàng tin cậy khi nhãn chưa nằm trên số (§5.6): nhãn, phần chia nhãn, `ConfidenceMeter`, `VerifierBadge`,
   "Đang kiểm tra" khi câu trả lời đang được duyệt (`under_review`, [api](api.md) §7.9; hết khi được quyết) hoặc
   người đọc vừa báo sai.
8. Tối đa ba nút "Hỏi tiếp", không trùng nhau.
9. `TurnFooter`: giờ, Hỏi lại, 👍/👎 (`TurnFeedback`), Sao chép, Biên nhận (khi có), "…" (Mở thành báo cáo, Xuất…,
   Lưu vào tri thức, Lưu vào phiên) ([D105](../DECISIONS.md)). "Xuất…" (`ExportDialog`): Excel tạo một job ở server
   (`POST /v1/answers/{id}/exports`) rồi mở tab Tệp của khung, nơi theo dõi job (§5.7); CSV tải các dòng đang xem. Nút đã bấm đậm theo `my_feedback` của câu trả lời, nên tải lại vẫn thấy.
   👍 gửi `up` và toast "Cảm ơn phản hồi". 👎 gửi ngay `down` không lý do rồi mở popover "Vì sao chưa tốt?" gắn vào
   nút: chip "Sai ở đâu?" (sáu `error_kind`: Hiểu sai câu hỏi, Sai chỉ số, Sai kỳ, Sai con số, Sai tài liệu, Khác),
   "Ghi chú", "Con số hoặc cách hiểu đúng" và ô "Gửi người phụ trách dữ liệu xem; nếu đúng, thêm vào bộ câu hỏi
   chuẩn", dưới ô dòng chú thích "Người phụ trách dữ liệu thấy mọi phản hồi và ghi chú; đánh dấu để họ xem và sửa
   ngay.". Người đọc còn một báo sai chưa quyết (`my_report_pending`, hoặc vừa gửi) thì thay ô bằng "Bạn đã báo sai câu
   trả lời này; đang chờ người phụ trách xem.". Gửi ghi `down` kèm lý do, hoặc `wrong` khi ô được đánh dấu (khi đó
   chip bắt buộc); Gửi tắt tới khi `down` không lý do đã về. Đóng mà không gửi thì giữ `down`. Không có bỏ đánh giá:
   bấm lại chỉ đổi. Phiếu bị server từ chối thì nút trở lại và toast lỗi.

Câu trả lời tự đủ mà không cần mở khung: số, biểu đồ, nhãn tin cậy, lưu ý đều ở luồng; khung chỉ thêm chi tiết.

### 5.5 Khối câu trả lời

Câu trả lời vẽ từ `blocks[]` của `GET /v1/answers/{id}`; mỗi khối nằm trong một `BlockBoundary`, nên một
khối lỗi không kéo cả câu trả lời.

**Khối agent soạn** (`composed: true`, mọi câu trả lời của agent): `ComposedBlocks`
(`chat/blocks/ComposedBlocks.tsx`) vẽ theo đúng thứ tự agent chọn, khi chúng tới trên luồng và y như vậy
sau khi tải lại. Mỗi loại một renderer trong `RENDERERS`:

| `type` | Vẽ |
| --- | --- |
| `markdown` | văn bản, trích dẫn bấm được |
| `kpi` | hàng thẻ số |
| `chart`, `table` | thẻ kết quả `ResultCard`: công tắc Biểu đồ/Bảng; "Mở trong Khám phá" (đặt cách đọc lên kệ của Khám phá), "SQL" (tab Dữ liệu của khung "Cách làm", cuộn tới truy vấn của khối), "Xem" (cỡ lớn), "Bộ lọc n" (chỉ xem; đổi bộ lọc là hỏi tiếp), "…" (Tải CSV của khối đó, Lưu vào phiên); điểm của biểu đồ mở menu hỏi tiếp (`PointMenu`) |
| `insights`, `inference`, `hypothesis`, `recommendation` | nhận định, suy luận, giả thuyết, đề xuất |
| `reconciliation` | so số giữa hai nguồn: Khớp, Lệch theo chỉ số chuẩn, Lệch chưa rõ, Chưa so được |
| `callout`, `caveats` | lưu ý; phép kiểm không đạt, số không theo chỉ số chuẩn, giới hạn của dữ liệu |
| `code` | mã, gập |
| `follow_ups` | không vẽ tại chỗ: thành nút "Hỏi tiếp" (§5.4) |

Một loại màn chưa biết được vẽ thành dữ liệu của nó, không bị bỏ. Số của KPI, biểu đồ, bảng do server điền
từ các tập dữ liệu của lượt; màn chỉ vẽ.

`AnswerBlocks`, `ComposedBlocks` và `ResultCard` có hai cách trình bày (`variant`, mẫu Presenter): `chat` (mặc định)
và `document` của trang báo cáo (§5.9). Ở `document`, `ResultCard` vẽ cả biểu đồ (rộng cố định 640px, vì
`ResponsiveContainer` đo bằng 0 lúc in; không hoạt ảnh) lẫn bảng thường đủ các dòng khối mang, không công tắc, không
công cụ; biểu đồ không đổi kiểu, không menu điểm; khối mã và "Cách đối chiếu" mở sẵn. Trang báo cáo không truyền callback nào của chat,
nên nút hỏi tiếp, "Kiểm tra" của giả thuyết, "SQL", "Tải CSV" đều không có.

**Câu trả lời cũ** (không có `composed`) vẽ theo thứ tự server trả: `markdown`, `metric` (tối đa bốn thẻ,
nhiều hơn là bảng), `chart` + `table` chung một `ResultCard`, `sql` (nút "SQL đã chạy", mở tab Dữ liệu),
`citations`, `caveats`. Lệnh `/chart`,
`/sql`, `/data`, `/report` chọn một `AnswerLayout` (`answerLayout.ts`: `chart_first`, `sql_first`,
`data_first`, `report`) chỉ đổi thứ tự các khối đó.

SQL không nằm trong bước hay khối ([D64](../DECISIONS.md)) và chỉ được vẽ ở một chỗ: tab Dữ liệu của khung
"Cách làm", qua `chat/RunSql.tsx` (`GET /v1/query-runs/{id}/sql`, nói "không có quyền xem SQL" khi bị từ chối).

### 5.6 Nhãn tin cậy

Mọi câu trả lời đã xong có một nhãn (bất biến 14): nhãn server gửi, không có thì nhãn suy từ các lượt
query và trích dẫn (`answerTrust`, `features/ask/trust.ts`). Thang, mã và quy tắc "nhãn yếu nhất" ở
[agent](agent.md) §11.2.

- Lượt có một tới bốn thẻ số: nhãn nằm trên thẻ số đầu, cạnh con số (`MetricCards`, `data-testid="trust-label"`).
  Không thì nằm ở hàng tin cậy dưới câu trả lời (§5.4 mục 7).
- Các kết quả mang nhãn khác nhau: nhãn chung là nhãn yếu nhất, kèm phần chia ("2 kết quả Có quản trị ·
  1 kết quả Khám phá"). Trong khối agent soạn, mỗi khối tự ghi nhãn của nó khi các khối không cùng nhãn.
- Nhãn là `StatusChip` có chữ; tooltip nói nhãn nghĩa là gì.
- `ConfidenceMeter` chỉ có khi model viết truy vấn: sáu vạch, tỷ lệ các cách viết truy vấn cho cùng kết quả
  (vote của sqlgen), tô theo đúng các mức của vote: xanh chỉ ở 6/6, vàng từ 3/6 đến 5/6 (trả lời kèm lời nhắc
  kiểm lại), đỏ dưới đó. Câu trả lời từ chỉ số đã duyệt hay truy vấn đã kiểm không có vote nên không có thước.

### 5.7 Khung "Cách làm"

`TurnPanel` (`chat/TurnPanel.tsx`): chi tiết của một lượt bên cạnh luồng chat (mẫu master–detail). Trạng thái có
một chủ, `AskDataPage`, qua `useTurnPanel` (`hooks/useTurnPanel.ts`): lượt đang xem, tab, mục cần cuộn tới (một
`query_run_id` hoặc một số trích dẫn), mở hay đóng. Mọi lối vào chỉ gọi `show(lượt, tab, mục?)` (mẫu Mediator):
`Thread` gắn hàm đó vào từng lượt qua context `TurnPanelOpener`, nên các khối không biết khung.

- Khung **không tự mở**: lần đầu đóng; mở hay đóng được nhớ theo trình duyệt (`localStorage`, khoá `ask.turnPanel`).
  Ai để mở thì các lượt sau mở sẵn và chạy trực tiếp, nhưng chỉ từ 1280px trở lên: hẹp hơn, khung nổi che câu trả
  lời, nên chỉ mở khi người dùng mở.
- Đang mở mà gửi câu mới thì khung chuyển sang lượt mới, tab Các bước. Bấm lối vào của một lượt cũ thì khung chuyển
  sang lượt đó.
- Đầu khung: tiêu đề "Cách làm" và nút Đóng, câu hỏi của lượt (một dòng), trạng thái ("Đang chạy · N giây", hoặc
  "N bước · T giây · k bước lỗi"), bốn tab có số mục. Tab không có mục nào thì tắt. Mở bằng một nút thì focus vào khung;
  Esc đóng khung và trả focus về nút đã mở. Khung mở hay đổi lượt lúc người dùng đang gõ thì focus ở lại ô hỏi (§4.2).

| Lối vào | Mở |
| --- | --- |
| "Xem các bước" của dòng "Đang tính" hoặc "Vẫn đang làm" | Các bước, chạy trực tiếp |
| Dòng "Cách làm · N bước · T giây" dưới lượt đã xong | Các bước |
| "SQL" của `ResultCard`, "SQL đã chạy" của câu trả lời cũ | Dữ liệu, mở và cuộn tới truy vấn của khối |
| "Xem SQL" trong "Cách tính" | Dữ liệu, truy vấn của câu trả lời |
| Trích dẫn `[n]` loại tài liệu | Nguồn, đánh dấu và cuộn tới `[n]` |
| Excel của "Xuất…" ở chân lượt | Tệp |
| "Cách làm" trên đầu trang | Lượt cuối, tab gần nhất |

**Các bước** (`StepTimeline`, `chat/StepTimeline.tsx`): danh sách luôn mở, theo thứ tự việc đã xảy ra. Lúc lượt chạy
các bước tới từ luồng sự kiện (`applyStepEvent`); bước đang chạy có dấu "Đang chạy", các bước của kế hoạch chưa chạy
có dấu "Sắp làm", và khung cuộn theo bước cuối trừ khi người đọc đã cuộn lên. Mỗi bước: dấu trạng thái (xong, lỗi, bỏ
qua), động từ đậm, đối tượng, chip, nút mở chi tiết (`StepDetail`: cách đọc thành chip, phép kiểm thành danh sách,
số dòng và cột của truy vấn). Bước có `detail.query_run_id` có nút "Xem dữ liệu", mở tab Dữ liệu ở truy vấn đó;
chi tiết bước không vẽ SQL. Lượt gọi model nằm dưới bước nó phục vụ và chỉ ghi model, token, độ trễ. Bước lập và
chỉnh kế hoạch vẽ thành dòng suy nghĩ. Dòng `operator.why` (OP-8) đứng đầu danh sách khi lượt đã dừng. Lượt không ghi
bước hiện "Lượt này chưa ghi chi tiết các bước."

**Dữ liệu** (`TurnQueries`, `chat/TurnQueries.tsx`): các truy vấn của lượt, không trùng: của các bước có
`detail.query_run_id` theo thứ tự bước, rồi của các khối mà không bước nào ghi (lần chạy thứ hai của một phép so kỳ,
hoặc các bước người đọc không được xem), rồi `evidence.runs[]` của câu trả lời cũ. Mỗi truy vấn là một thẻ gập, trừ
thẻ được cuộn tới; thẻ đó mở ra và nhận focus khi focus không nằm ở chỗ khác (sau "Xem dữ liệu", Esc vẫn đóng khung):

- Tiêu đề: tên bước và đối tượng; nhãn tin cậy của khối dùng truy vấn đó (`query_run_ids` của khối); "Không dùng trong
  câu trả lời" khi không khối nào mang id đó.
- Khi thẻ mở: dòng số dòng, thời lượng, giờ chạy (`GET /v1/query-runs/{id}`); "SQL" gập (`RunSql`); các dòng từ
  `GET /v1/query-runs/{id}/rows` trong `DataGrid` (tìm, sắp xếp, trang 10 dòng, "CSV xem trước" các dòng đã tải,
  "Kết quả bị cắt ở 10.000 dòng" khi `truncated`), 50 dòng mỗi lần đọc, "Tải thêm" theo `next_page_token`. Các trang
  đã đọc nằm trong cache (TanStack `useInfiniteQuery`, không cũ đi), nên đổi tab không đọc lại. Route từ chối thì nói
  lý do: 409 "Truy vấn đang chạy", 410 "Kết quả chỉ giữ 30 ngày; hỏi lại để chạy lại", 404 "Chỉ người hỏi xem được
  dòng của truy vấn này".
- Lần chạy lỗi, hết giờ hoặc bị huỷ chỉ có dòng "Lỗi: …": nó không lưu dòng nào, nên không đọc `/rows` (route trả
  410, đọc thành "hết hạn").
- "Mở trong Khám phá" khi khối của nó có cách đọc. Xuất cả câu trả lời ở tab Tệp hoặc "Xuất…" ở chân lượt (§5.4).

Dòng chỉ qua `/rows` và SQL chỉ qua `/sql`, nên quyền và việc che số do server quyết; khung không lấy dòng của khối
câu trả lời để lấp một lần bị từ chối. Chỉ câu trả lời cũ (không `composed`) mới hiện các dòng nó đã kèm, cho
`evidence.runs[]` mà không bước nào ghi.

**Nguồn** (`CitationPanel`, như khối trích dẫn của câu trả lời): `message.citations` theo số `[n]`: loại, tên nguồn,
đoạn trích; `[n]` được chọn đánh dấu và hiện cả đoạn (§5.8). Nguồn web là link của nó.

**Tệp** (`TurnFiles`, `chat/TurnFiles.tsx`): những gì lấy được ra khỏi lượt, mỗi thứ một dòng; số mục của tab là số
dòng, dòng nào không có thì không vẽ (`useTurnFiles`).

| Dòng | Có khi | Hành động |
| --- | --- | --- |
| Báo cáo · `<câu hỏi>` (không lời dặn của lệnh "/", `commandSubject`) | câu trả lời đã xong, không phải từ chối hay hỏi lại (`hasReport`) | Mở (trang báo cáo), Tải PDF (trang báo cáo `?print=1`, tab mới) |
| Excel của câu trả lời | câu trả lời có kết quả, như "Xuất…" | Tạo tệp (`POST /v1/answers/{id}/exports`, `xlsx`) |
| Mỗi lần xuất trước của chính người hỏi | | `Đang tạo` · `Chờ duyệt` · `Sẵn sàng · hết hạn dd/MM/yyyy HH:mm` và Tải · `Hết hạn` · `Lỗi: không tạo được tệp` |
| CSV · `<tên khối>` | mỗi khối `table`, `chart` có dòng (câu trả lời cũ: kết quả của nó) | Tải các dòng khối mang, như "Tải CSV" của `ResultCard` (cùng `blockData`) |

Các lần xuất đọc từ `GET /v1/answers/{id}/exports` ([api](api.md) §7.11) qua TanStack Query, đọc lại mỗi 2 giây khi
còn job `queued` hay `running`, mỗi 15 giây khi còn job `waiting_approval` (duyệt ở hộp thư không báo về màn này), và
không đọc khi tab trình duyệt ẩn (`exportsPollMs`). Tệp chờ duyệt (BR-85) vì thế vẫn ở đó sau khi tải lại trang, và tự
chuyển sang `Đang tạo` rồi `Sẵn sàng` sau khi được duyệt. Danh sách không mang link:
Tải đọc tệp từ `GET /v1/exports/{id}/file` (route ghi audit mỗi lần tải) và lưu nó. Tệp Excel chỉ do server tạo.

### 5.8 Tài liệu trong câu trả lời

Bấm trích dẫn `[n]` loại tài liệu mở tab Nguồn của khung "Cách làm" (§5.7), đánh dấu `[n]`; bấm tên tài liệu ở đó
("Mở đoạn gốc") vào `DocumentViewerPage` đúng trang, dòng mô tả dưới tiêu đề là tên tệp và hiệu lực của tài liệu. Quy tắc hiệu lực ở
[documents](documents.md).

### 5.9 Báo cáo của một lượt

`/analyst/artifact/<answer id>` (`ARTIFACT`, mục sáng là Hỏi đáp; `features/ask/report/AnswerReportPage.tsx`): câu
trả lời của một lượt đọc như một tài liệu. Báo cáo không phải dữ liệu mới và không có bản lưu riêng: trang đọc
`loadAnswerMessage(answerId)` (`GET /v1/answers/{id}`, cùng `AskMessage` chat vẽ) và `GET /v1/questions/{id}`, rồi vẽ
các khối ở `variant="document"` (§5.5). Mọi số, số bị che, nhãn tin cậy và "Đang kiểm tra" vì thế đúng như trong
chat; trang không mở thêm quyền đọc nào.

- Thanh nút (không in): Về cuộc trò chuyện, Hỏi lại, Kiểm lại số (khi có biên nhận), Xuất Excel (khi câu trả lời có
  kết quả; `ExcelExport`, cùng nút "Tạo tệp" của tab Tệp; job vừa tạo hiện cạnh nút, danh sách xuất chỉ đọc sau khi
  bấm), Tải PDF.
- Đầu trang: câu hỏi là tiêu đề, bỏ lời dặn của lệnh "/" (`commandSubject`: "/report doanh thu 2013" có tiêu đề
  "doanh thu 2013"; chữ lưu của câu hỏi giữ nguyên); Data Space, giờ hỏi và nhãn cách hỏi (`askedLabels`); "Trả lời
  bởi <agent> · v<phiên bản>" (`AnsweredBy`), nhãn tin cậy (`turnTrust`, như chat) và "Đang kiểm tra" khi
  `under_review`.
- Mục lục: các tiêu đề `##` của khối markdown, ngoài code block (`reportOutline`, hàm thuần; `###` không vào), chỉ
  khi có từ hai mục; bên trái từ 1280px, trên đầu khi hẹp hơn. Mỗi mục là link `#muc-<chữ của tiêu đề>`
  (`outlineId`); `MarkdownContent` của khối markdown ở báo cáo (`outlined`) đặt id đó cho `h2`.
- Bảng: mọi dòng khối mang (tối đa 200), không chia trang; khối mang ít dòng hơn kết quả thì dưới bảng ghi "200
  trong 15.000 dòng" (`row_count` của khối, như đầu bảng trong chat).
- Phụ lục: "Cách tính" (`HowCalculated`) mở sẵn, các nguồn (`CitationPanel`, trừ khi câu trả lời cũ đã vẽ khối
  `citations`), số biên nhận (link trang biên nhận); phụ lục rỗng thì không vẽ.
- Lượt bị từ chối hay agent đang hỏi lại: "Lượt này không có câu trả lời để làm báo cáo" kèm "Về cuộc trò chuyện".
  403 là `AccessDenied`, như mọi vùng dữ liệu.
- Trang luôn vẽ câu trả lời có id trên route: câu trả lời không bị viết lại, một câu trả lời chưa có khối thì vẽ
  những gì nó có, và trang không đọc lại. Câu hỏi đã trỏ tới câu trả lời khác (`answer_id` của `GET
  /v1/questions/{id}`: lượt được hỏi lại, chip được sửa) thì trên đầu có "Câu hỏi này đã được hỏi lại." kèm "Mở báo
  cáo mới" tới báo cáo của câu trả lời đó.

**PDF** là bản in của trình duyệt: "Tải PDF" gọi `window.print()`; `?print=1` (lối của tab Tệp) mở hộp in một lần khi
trang và biên nhận đã đọc xong, rồi bỏ tham số khỏi URL (tải lại hay Back không mở lại hộp in). Kiểu in ở
`report/report.css`, chỉ trang này import, và chỉ có hiệu lực khi trang báo cáo đang hiện (`:has(.answer-report)`):
khung app thôi cao bằng màn, cuộn trong và có padding, mọi thứ ngoài báo cáo bị ẩn; A4, lề 15 mm, số trang ở góc dưới
(`@page`, chỉ Chrome in; Safari và Firefox không in số trang). Không gì bị cắt ở mép: không vùng nào cuộn ngang khi
in, bảng rộng xuống dòng trong ô và chữ nhỏ lại, biểu đồ rộng cố định 640px (680px của trang trừ padding và viền của
khung hình) và vẽ không hoạt ảnh ở bản tài liệu, nên bản in có đủ cột và đường ngay khi hộp in mở. KPI, hình và dòng
bảng không bị cắt giữa trang, bảng dài lặp hàng đầu; đoạn văn thì chảy sang trang sau. Thanh nút và mục lục ẩn khi in
(`print:hidden`). Cuối bản in, một lần, là chân trang AC-01-06-01: "In bởi <người in> lúc <giờ in, đặt ở
`beforeprint` cho cả nút lẫn Ctrl+P> · <mốc của số> · Biên nhận <số>". Mốc của số theo cách đọc dữ liệu. Khi hỏi "Số đã chốt":
"số đã chốt kỳ <kỳ> (lần chốt <n>, ngày nghiệp vụ <ngày>)" cho mỗi lần chốt mà biên nhận đọc
(`filed_periods` của `GET /v1/answers/{id}/receipt`: lần chốt của các query run `period_snapshot` mà số trỏ tới, cũ trước).
Không có biên nhận thì "số đã chốt của kỳ kết thúc <ngày>" theo `question.as_of` (worker ghi ngày nghiệp vụ, AC-10-01-01).
Không đọc được kỳ nào thì nói vậy. Còn lại, "dữ liệu như đã biết tại <`knowledge_at`>" khi hỏi "Như tại…", không thì "dữ liệu
tới <giờ trả lời>". Bản in chỉ có những
gì người đọc thấy trên màn, qua đúng route và quyền của chat; biểu đồ là SVG, font tiếng Việt của trình duyệt.
Không có dòng audit "đã xuất PDF", và người dùng chọn "Lưu thành PDF" trong hộp in. PDF dựng ở server và ảnh PNG
của biểu đồ chưa làm.

**Hỏi lại** từ trang báo cáo về cuộc trò chuyện với `?rerun=<question id>`: `AskDataPage` mở lại cuộc trò chuyện,
bỏ tham số khỏi URL rồi gọi đúng hàm `retry` của nút "Hỏi lại" trên lượt đó một lần (cùng chữ, cùng cách hỏi, cùng
agent); lượt mới có báo cáo riêng. Không có lượt đó thì không gửi gì và báo "Không tìm thấy câu hỏi để hỏi lại.".
**Kiểm lại số** mở trang biên nhận ở phần "Chạy lại tại thời điểm cũ" (`?part=rerun`): cùng truy vấn, cùng mốc, so
từng số.

## 6. Dữ liệu: client và mock

### 6.1 Client có kiểu

`frontend/src/lib/v1/client.ts` là một client `openapi-fetch` có kiểu theo `schema.ts`, sinh từ OpenAPI của
api bằng `make api-types` (không sửa tay `openapi.json` hay `schema.ts`). `api.GET('/v1/…/{id}', …)` được
`tsc` kiểm đường dẫn, tham số và body. Middleware:

- thêm token Keycloak, `X-Data-Space`, `Idempotency-Key` cho mỗi POST;
- giữ ETag của lần GET cuối mỗi đường dẫn và gửi `If-Match` khi PATCH; với các tài nguyên bắt buộc
  `If-Match` mà tab chưa đọc thì đọc trước;
- kiểm mọi đường dẫn trước khi gửi; `{id}` điền qua `pathId()`, giá trị như `..` bị từ chối;
- biến lỗi problem+json thành `V1Error`.

Mỗi miền một module trong `lib/v1/` (một hàm cho mỗi endpoint). `ok(api.GET(…))` khi câu trả lời khớp
schema; `okAs<T>(…)` khi màn còn đọc trường PROPOSAL (đường dẫn và body vẫn được kiểm, câu trả lời thì
không); `v1Get` / `v1Send` không kiểu chỉ cho endpoint api chưa phục vụ, cùng `v1Upload`, `v1GetBlob`,
`v1Events` (SSE). Hợp đồng phía server ở [api](api.md).

### 6.2 Trường PROPOSAL

Trường hay endpoint mà màn cần nhưng api chưa có được khai ngay trong module của miền, đánh dấu
`PROPOSAL` (`lib/v1/types.ts`, `ProposalDisplay`, và các module như `adminAccess.ts`, `crawl.ts`,
`agentBuilder.ts`, `sources.ts`; `rg PROPOSAL frontend/src/lib/v1` là danh sách đầy đủ). Mẫu agent không còn
trong số đó: `lib/v1/agentTemplates.ts` gọi `/v1/agent-templates` có kiểu, `listTemplates` dựa trên onboarding và
dấu PROPOSAL của `template_ref` đã bỏ. Mock gửi chúng,
thường dưới `display`; trên api thật màn suy chúng từ các trường đã có hoặc để trống, không bịa. Các khối
còn thiếu hẳn API ở §7.

### 6.3 Mock

MSW chỉ cho dev và test (`frontend/src/mocks/`, `handlers.ts` gộp các mock theo miền):

- `VITE_MOCK_V1=1` (`.env`, chỉ khi `import.meta.env.DEV`): MSW trả lời các lời gọi `/v1` từ mock, trừ các
  nhóm A2 đã nối api thật (`mocks/integrated.ts`, đọc từ `openapi.json`), và danh tính (`getMe`,
  `listMyDataSpaces`) luôn thật. `VITE_MOCK_V1=all` mock cả các nhóm đó, để demo không cần backend.
- Đăng nhập vẫn qua Keycloak; bản build production không chứa mock.
- Test đơn vị (vitest) không nạp `integrated.ts`, nên dùng mock cho mọi nhóm.

## 7. Khoảng trống API

Khối và màn chưa có route `/v1` (không có trong `backend/services/api/catalogue/a2_endpoints.json`) là việc mở ở
[BACKLOG](../BACKLOG.md): UI-11 (Trang chủ, thay đổi gần đây, con số tổng của danh sách), UI-24 … UI-35.

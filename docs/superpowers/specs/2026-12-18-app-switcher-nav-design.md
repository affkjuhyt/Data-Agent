# Chuyển app: bốn app, mỗi app một sidebar và một subdomain

Ngày 18/12/2026. Bước 1 của ba bước sắp lại giao diện. Bước 2 bỏ trang "Cần bạn" và đặt việc chờ vào
đúng trang đối tượng. Bước 3 làm sâu từng trang (Trang chủ, Agents, Tools, Skills, Hub, Chat, Review,
Prompt → Agent, Agent → Agent, Prompt Studio, Semantic models, Fine-tune). Hai bước sau có spec riêng.

## Vì sao

Thanh trên đang có sáu khu vực bằng chữ. Mỗi khu vực có một cột trang (`AREA_RAILS`), nhưng nhiều trang
chỉ mở được như trang con của một trang khác (`DOOR_LINKS` trong `constants.ts`): Prompt → Agent,
Semantic models, Thuật ngữ, Tri thức, Pipelines. Chủ sản phẩm muốn chia sản phẩm thành các app lớn, chọn app bằng một nút "Chuyển app" (như
ClickHouse Cloud), và mỗi app có sidebar riêng chia mục có tiêu đề (như Databricks). Khi deploy, mỗi app
có subdomain riêng, nên URL phải theo app.

## Mục tiêu

- Bốn app: **Agents**, **Dữ liệu**, **Phân tích**, **Quản trị**. Trang chủ, Cài đặt cá nhân và đăng nhập
  ở domain gốc, không thuộc app nào.
- Mỗi app có subdomain riêng khi deploy (`agents.<domain>`, …). Khi chạy local thì dùng tiền tố đường
  dẫn (`localhost:5173/agents/team`).
- Một bản build và một image chạy được cả hai cách. Chọn cách nào chỉ là cấu hình lúc chạy.
- Mọi trang hiện có đều có lối vào trong sidebar app của nó, trừ trang chi tiết (mở từ trang cha).
- Link cũ (`/analysis/...`, link trong thông báo đã gửi, bookmark) vẫn mở đúng trang.

## Không làm trong bước này

- Không bỏ "Cần bạn" (bước 2). Trong bước 1, nó ở domain gốc như hiện nay: icon chuông vẫn dẫn tới đó.
- Không thêm trang mới (Agent Hub, Prompt Studio, Agent → Agent, Fine-tune: bước 3, cần backend).
- Không tách build theo app (micro-frontend), không ẩn app theo giấy phép.
- Backend không đổi: các link nó ghi vào thông báo (`/agents/run/<id>`, `/analysis/alerts/<id>`,
  `/needs-you/proposal/<id>`, …, xem `worker_agent/*.py`) vẫn là đường dẫn có tiền tố khu vực, frontend
  tự phân giải.

## Điều không được xảy ra

- Một link trong app dẫn tới "Không có màn hình này" vì sai host hay sai tiền tố.
- Đổi app làm mất Data Space đang chọn, hoặc bắt người dùng gõ lại mật khẩu.
- Người không có quyền quản trị thấy app Quản trị.

## Cách đã chọn (A) và các cách đã bỏ

| Cách | Mô tả | Kết luận |
| --- | --- | --- |
| **A. Một bản build, app theo hostname** | Cấu hình runtime có bảng `app → host`. Trên host của app, URL là `/<page>/<id>`. Không có bảng thì dùng tiền tố `/<app>/<page>/<id>` | **Chọn.** Một image, URL gọn, chạy được cả local lẫn subdomain |
| B. Luôn có tiền tố, subdomain chỉ là bí danh | `agents.<domain>/agents/team` | Bỏ: URL lặp tên app, subdomain vô nghĩa |
| C. Mỗi app một bản build | micro-frontend | Bỏ: nhân bốn khung, xác thực, ⌘K, thông báo cho một người làm |

## Thiết kế

### 1. App và địa chỉ

| App | Khu vực trong code (`AreaId`) | Subdomain | Tiền tố local |
| --- | --- | --- | --- |
| Agents | `agents` | `agents.<domain>` | `/agents` |
| Dữ liệu | `data` | `data.<domain>` | `/data` |
| Phân tích | `analyst` (đổi từ `analysis`) | `analyst.<domain>` | `/analyst` |
| Quản trị | `admin` | `admin.<domain>` | `/admin` |
| (gốc) Trang chủ, Cài đặt, Cần bạn | `home`, `account`, `needs-you` | `<domain>` | `/`, `/account`, `/needs-you` |

`analysis` đổi thành `analyst` cho khớp tên subdomain. `analysis` vẫn được nhận như bí danh cũ (mục 3).

**Địa chỉ trong code không đổi dạng:** mọi nơi vẫn gọi `navigate(area, page, id)` và
`<AppLink area page id>`. Chỉ một hàm mới, `hrefOf(area, page, id)` trong `routePath.ts`, quyết định
URL thật:

- Không có bảng host (local, test): `/<area>/<page>/<id>` như hôm nay.
- Có bảng host:
  - `area` thuộc host đang mở: `/<page>/<id>` (đường dẫn tương đối, SPA tự chuyển).
  - `area` thuộc host khác: `https://<host của area>/<page>/<id>?space=<id Data Space đang chọn>`, mở
    bằng chuyển trang thật (`window.location.assign`), không qua router.
  - `area` thuộc domain gốc: `https://<domain>/<area>/<page>/<id>`.

`navigate()` trong `AppStateContext.tsx` gọi `hrefOf` và tự chọn giữa router và chuyển trang thật.

**Bảng host** nằm trong cấu hình runtime (`lib/runtimeConfig.ts`, cùng file với `VITE_API_URL`), khóa mới
`VITE_APP_HOSTS`: JSON `{"root":"<domain>","agents":"agents.<domain>","data":…,"analyst":…,"admin":…}`.
Trống thì chạy theo tiền tố.

### 2. Router

`/` trên host gốc mở Trang chủ. Khi chạy theo tiền tố, `/` giữ như hôm nay (`landingFor()`).

`router.tsx` hiện khớp `/$area/$page/$id`. Thêm một bước đầu: xác định app của request.

- Có bảng host và host là của một app: `area` = app đó, đường dẫn là `/$page/$id`. `/` mở trang đầu của
  app (mục đầu tiên của sidebar).
- Host gốc hoặc không có bảng host: như hôm nay, `/$area/$page/$id`.

Cách làm: giữ cây route hiện tại và viết lại URL ở `beforeLoad` của route gốc, hoặc dùng
`basepath` của TanStack Router theo host. Cách nào là việc của người làm; test ở mục Test quyết định
đúng sai.

### 3. Link cũ

Một hàm `resolveLegacy(path)` biến một đường dẫn có tiền tố khu vực thành địa chỉ đúng:

- `/analysis/...` → `analyst`.
- Trên host gốc, đường dẫn `/<area>/...` mà `area` là một app có host riêng → chuyển hẳn sang host đó
  (`replace`). Đây là đường cho link backend ghi vào thông báo, email, Slack: chúng được ghép với domain
  gốc như hôm nay.
- Trên host của một app, đường dẫn có tiền tố trùng app (`agents.<domain>/agents/run/1`) → bỏ tiền tố.
- Ba link backend đang ghi trỏ vào trang không có (`/admin/access/policies[/<id>]`, `/data/datasets/<id>`).
  `resolveLegacy` nhận chúng như bí danh: `/admin/access/policies…` → `admin/POLICIES`, `/data/datasets/<id>`
  → `data/CATALOG` (quyết định của người viết spec; backend không đổi).
- Trung tâm thông báo (`NotificationDrawer`) đã đi theo `item.target` có cấu trúc
  (`notificationRoute.ts`), không đọc chuỗi `link`; nó chỉ cần đi qua `hrefOf`. `resolveLegacy` phục vụ link
  trong email, Slack, bookmark.

### 4. Khung màn hình

```
┌──┬──────────────────┬───────────────────────────────────────────┬─────────┐
│⋮⋮│ Agents        ▾  │ Tiêu đề trang              tab · tab [+ Tạo]│ Agent   │
│⌂ │ [Data Space ▾]   │ mô tả một dòng                            │ (bật/   │
│  │                  ├───────────────────────────────────────────┤  tắt)   │
│  │ XÂY DỰNG         │                                           │         │
│  │  Agents          │ nội dung trang                            │         │
│  │  Prompt → Agent  │                                           │         │
│  │  Tools           │                                           │         │
│  │  Skills          │                                           │         │
│⌘K│ PHỐI HỢP …       │                                           │         │
│🔔│                  │                                           │         │
│✦ │                  │                                           │         │
│Ⓐ │                  │                                           │         │
└──┴──────────────────┴───────────────────────────────────────────┴─────────┘
```

- **Cột icon** (56px, nền `--shell`, thay thanh trên 48px): trên cùng là nút **Chuyển app** (⋮⋮) mở
  popover liệt kê bốn app (tên + một dòng mô tả, như ảnh ClickHouse), app đang mở được đánh dấu; dưới là
  Trang chủ (⌂). Dưới cùng: ⌘K, thông báo (chuông, kèm số), nút Agent, tài khoản. Quản trị chỉ hiện trong
  popover cho `admin`, `compliance`, `audit_read` (như hôm nay).
- **Sidebar của app** (220px, `AreaSidebar`): tên app ở đầu, chọn Data Space ngay dưới (chuyển từ thanh
  trên), rồi các mục có tiêu đề in hoa nhỏ (như Databricks), mỗi mục có icon. Thu gọn, số đếm, trang con
  thụt vào, trang chi tiết làm sáng trang cha: giữ như hôm nay.
- Trang chủ và Cài đặt dùng cùng khung; Trang chủ không có sidebar, Cài đặt giữ sidebar "Cá nhân".
- Đầu trang, bảng Agent, breadcrumb: không đổi.
- **Điện thoại** (dưới 768px): thanh tab dưới giữ nguyên các tab hôm nay, đích của chúng đi qua `hrefOf`
  (`analysis` → `analyst`).

Thanh trên `AppTopBar.tsx` bị xóa; những gì nó chứa chuyển vào cột icon và sidebar.

### 5. Sidebar từng app

Trang đánh dấu "(mới)" là trang đã có nhưng trước đây không có lối vào trong sidebar. Danh sách hiển thị
cho người chỉ hỏi (`ASKER_*_HIDDEN` trong `constants.ts`) vẫn áp dụng; ID mới thêm vào đó khi trang là
việc của người chuẩn bị dữ liệu.

**Agents**
- Xây dựng: Agents (`TEAM`), Prompt → Agent (`BUILDER`, mới), Tools (`TOOLS`), Skills (`SKILLS`),
  Đề xuất kỹ năng (`SKILL_SUGGESTIONS`)
- Phối hợp & chất lượng: Agent → Agent (`ORCHESTRATION`, đổi tên từ "Điều phối"), Lượt chạy (`RUNS`),
  Agent Review (`EVALUATE`), Kỹ năng chờ duyệt (`SKILL_VERSIONS`), Vận hành (`OPERATIONS`)

**Dữ liệu**
- Nguồn: Cơ sở dữ liệu (`SOURCES`), Thu thập ngoài (`CRAWL`, mới), Tải tệp (`UPLOAD`), Lượt nạp (`JOBS`, mới)
- Tài liệu: Thư viện (`COLLECTIONS`), Hàng đợi chất lượng (`DOC_QUALITY`, mới), Sức khỏe kho tài liệu
  (`DOC_HEALTH`, mới), Schema trích xuất (`EXTRACTION_SCHEMAS`, mới)
- Ngữ nghĩa: Semantic models (`ENTITIES`, mới), Chỉ số (`METRIC_CATALOG`), Thuật ngữ (`GLOSSARY`, mới),
  Tri thức (`KNOWLEDGE`, mới), Câu hỏi mẫu (`EXAMPLES`, mới)
- Chuẩn bị: SQL (`SQL`), Pipelines (`PIPELINES`, mới), Data mart (`DATA_MARTS`, mới), Data products
  (`DATA_PRODUCTS`, mới), Quy tắc chất lượng (`QUALITY`, mới), Lineage (`LINEAGE`, mới), Ghi ngược
  (`WRITEBACK`, mới)
- Kỳ chốt: Kỳ chốt (`PERIOD`)

**Phân tích**
- Hỏi: Agent Chat (`ASK`), Phiên làm việc (`SESSIONS`)
- Phân tích: Dashboard (`DASHBOARD`), Khám phá (`EXPLORE`), Dự báo (`FORECAST`)
- Theo dõi & báo cáo: Theo dõi (`WATCH`), Cảnh báo (`ALERTS`), Báo cáo định kỳ (`REPORTS`), Bản tin (`DIGEST`)

**Quản trị**: giữ nguyên ba mục hiện có (Người & quyền, Hệ thống, Tuân thủ).

**Trang con (`DOOR_LINKS`)** (quyết định của người viết spec): trang đã đưa ra sidebar thì bỏ khỏi
`DOOR_LINKS` của trang cha, không để hai lối vào. Trang không có trong danh sách trên (DRIFT, ERRORS,
DOC_VALIDITY, CATALOG, AUTHORITY, RULE, KNOWLEDGE_REVIEW, CONTEXT_EVAL, ANSWER_PRODUCTS, ERROR_BOOK, RETRO,
COMPARE, CONNECT, CONNECT_API, DOCUMENTS, EXPLORE của Dữ liệu, MODELS, INTEGRATIONS, MONITORING, WATCH_NEW,
FORECAST_STUDIO, FORECAST_LEDGER, DATA_SPACE_NEW, PERMISSION_COMPARE…) giữ nguyên là trang con. Bước 3 xem
lại từng trang.

Trang đầu của mỗi app là mục đầu tiên nó hiện cho người xem. Các trang landing cũ của khu vực
(`DataPage`, `AnalysisPage`, `AdminPage`) không còn là trang đầu; trang nào không còn lối vào nào thì xóa
(§2 của CLAUDE.md: grep tên và chuỗi trước khi xóa).

`RAIL_PARENT` sửa cho khớp: trang nay có lối vào riêng thì không còn làm sáng trang cha cũ (ví dụ
`PIPELINES` không còn dưới `SQL`).

### 6. Data Space qua các app

`DATA_SPACE_STORAGE_KEY` nằm trong `localStorage`, tức là theo từng origin. Link sang app khác mang
`?space=<id>`; khi tải, `useInitialSpace` đọc `space` trong URL trước `localStorage`, rồi lưu lại và xóa
tham số khỏi URL. Một `space` người xem không có thì bỏ qua lặng lẽ, như một giá trị cũ trong
`localStorage` hôm nay. Các cờ giao diện khác (sidebar thu gọn, bảng Agent mở) để riêng từng app.

### 7. Đăng nhập

Token theo origin. Lần đầu vào một subdomain, `keycloak-js` khởi tạo bằng `check-sso` và lấy phiên SSO
của Keycloak, nên không cần gõ lại mật khẩu (có một lần chuyển hướng). Đăng xuất ở một app gọi
`keycloak.logout` với `redirectUri` là domain gốc (sửa `AuthProvider.tsx` và `NoAccount.tsx`, hôm nay là
`window.location.origin`). Các app khác đang mở thấy trang đăng nhập Keycloak ở lần làm mới token kế tiếp
(`onTokenExpired` → `keycloak.login()`); chấp nhận được, không bật lại check iframe hay front-channel
logout.

### 8. Deploy

- **Local (OrbStack, `make deploy-local`, `make tilt`):** không đặt `VITE_APP_HOSTS`, chạy theo tiền tố.
  Không đổi gì.
- **Production (`deploy/k8s/production`, overlay Argo CD, Ansible):**
  - **Ingress mới** `deploy/k8s/production/ingress.yaml` (repo chưa có Ingress nào; `deploy/k8s/README.md`
    §Ingress hôm nay ghi "không kèm", sửa theo):
    - năm host (gốc + bốn app) → service `frontend`; `api.<domain>` → `kong:8100`; `auth.<domain>` →
      `keycloak`. `kong-admin` không bao giờ ra ngoài.
    - `ingressClassName` và issuer TLS là giá trị cài đặt (`__INSTALL_VALUE__`, `make k8s-render` báo khi
      còn thiếu). Mặc định trong overlay: `nginx` (ingress-nginx) và annotation
      `cert-manager.io/cluster-issuer`, một secret TLS cho mọi host. Cluster dùng controller khác chỉ đổi
      hai giá trị đó.
    - Network policy: không cần luật mới, `frontend` (8280) và `keycloak` (8110) đã nhận từ mọi nguồn
      như Kong (`networkpolicy-service.yaml`); chỉ sửa chú thích "no ingress controller" ở đó.
    - `public_api_url`, `keycloak_public_url` của inventory trỏ vào `api.<domain>`, `auth.<domain>`.
    - Dev (`deploy/k8s/dev`, NodePort) không có Ingress, không đổi.
  - Runtime config của frontend: `VITE_APP_HOSTS` từ inventory (biến mới `app_hosts`).
  - Kong CORS: `frontend_origins` của inventory liệt kê đủ năm origin (cơ chế đã có,
    `deploy/docker/kong/kong-setup.sh` mục 8).
  - Keycloak client `aeroflow-frontend`: không cần code mới, `setup-audience-mappers.sh` §9 đã dựng
    `redirectUris`, `webOrigins` và post-logout URI từ `frontend_origins`.
- `docs/RUNBOOK.md` và `deploy/rollout/README.md`: thêm mục cấu hình subdomain.

## File bị chạm

- `frontend/src/components/shell/areas.ts`, `constants.ts`: `analysis` → `analyst`, mô tả từng app cho
  popover, sidebar mới (mục 5), `RAIL_PARENT`, `AREA_LANDING`.
- `frontend/src/routePath.ts`: `hrefOf`, `resolveLegacy`, đọc bảng host.
- `frontend/src/router.tsx`: xác định app theo host.
- `frontend/src/AppStateContext.tsx`: `navigate` qua `hrefOf`, chuyển trang thật khi khác host.
- `frontend/src/components/shell/`: `AppShell.tsx`, `AreaSidebar.tsx`, cột icon mới (`AppRail.tsx`) và
  popover Chuyển app (`AppSwitcher.tsx`); xóa `AppTopBar.tsx`, `SideRail.tsx` nếu không còn dùng;
  `AppLink.tsx`, `MobileTabBar.tsx`, `CommandPalette.tsx`, `breadcrumb.tsx` theo `hrefOf`.
- `frontend/src/features/notifications/notificationRoute.ts`: đích qua `hrefOf`.
- `frontend/src/lib/AuthProvider.tsx`, `features/auth/NoAccount.tsx`: đăng xuất về domain gốc.
- `frontend/src/lib/runtimeConfig.ts`, `frontend/scripts/write-runtime-config.mjs`: `VITE_APP_HOSTS`.
- `useInitialSpace.ts`: đọc `?space=`.
- Mọi `navigate('analysis', …)` và 13 đường dẫn viết tay (`'/data/…'`, `'/agents/…'`…) trong
  `frontend/src`: đổi sang `navigate`/`AppLink`/`hrefOf`.
- Deploy: manifest ingress production, inventory, Keycloak realm/setup, cấu hình runtime.
- Tài liệu: `docs/v3/05-ui-v3.md` §2 "Khung trang" viết lại theo mục 4 (bản cũ xóa, không giữ song song);
  `docs/RUNBOOK.md`.

## Test

- `hrefOf`: không bảng host; cùng host; khác host (có `?space=`); host gốc. Property test: với mọi
  `(area, page, id)` trong `ROUTE_MAP`, URL do `hrefOf` tạo được router phân giải về đúng `(area, page, id)`,
  ở cả hai chế độ.
- `resolveLegacy`: mỗi dạng link backend đang ghi (danh sách trong `worker_agent/*.py`), `/analysis/…`,
  tiền tố trùng app.
- Router: trên host `agents`, `/` mở trang đầu của Agents; `/run/1` mở `RunDetailPage`; trang không có
  → "Không có màn hình này".
- Sidebar: mỗi app hiện đúng mục cho người chuẩn bị và người chỉ hỏi; Quản trị không có trong popover
  khi thiếu quyền (`railCapabilities.test.tsx`, `shell.test.tsx` sửa theo).
- Mọi khóa trong `ROUTE_MAP` có lối vào: trong sidebar, trong `DOOR_LINKS`, hoặc có trang cha trong
  `RAIL_PARENT` (test mới); không trang nào vừa ở sidebar vừa ở `DOOR_LINKS`.
- `useInitialSpace`: `?space=` thắng `localStorage`.
- `make frontend-lint`, `make frontend-test`, `make k8s-render`.
- Kiểm bằng mắt qua harness screenshot (vite + MSW): mỗi app, popover, điện thoại.

## Xóa

- `AppTopBar.tsx`, và `SideRail.tsx` nếu không còn dùng.
- Các trang landing khu vực không còn lối vào (mục 5), sau khi grep.
- §2 cũ của `docs/v3/05-ui-v3.md`.

## Để người làm quyết

- Cách cài router theo host (mục 2).
- Icon từng mục sidebar (lucide, như phần còn lại của app).
- Câu mô tả một dòng của từng app trong popover.

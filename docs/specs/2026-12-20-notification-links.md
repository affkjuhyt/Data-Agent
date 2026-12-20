# Chuông thông báo điều hướng theo `link`

Trạng thái: chờ duyệt

Ngày 20/12/2026. Theo sau DF-21 và commit 3356adc7, commit này sửa link của thông báo nguồn, pipeline và dataset.

## 1. Hiện trạng (đo trên main, 20/12)

- **Backend:** mỗi `notify.notification` có cột `link`, là một đường dẫn trong app như `/data/source/<id>`.
  `GET /v1/me/notifications` trả cột này trong `NotificationView.link`.
- **Frontend bỏ qua `link`:**
  - `readNotification` (`frontend/src/lib/v1/notifications.ts`) chỉ giữ `target`, và chỉ tạo `target` khi
    `kind = hitl`, lấy từ `source_ref`.
  - `routeOf` (`features/notifications/notificationRoute.ts`) xử lý hai loại `hitl` và `run`. Nhưng api không bao
    giờ gửi `target`, nên loại `run` chỉ có trong mock.
  - Hệ quả: mọi thông báo không phải HITL đều bấm không đi đâu. Gồm cảnh báo job lỗi, cột mới, pipeline lỗi, eval
    giảm, run xong, báo cáo đã gửi, chính sách, skill.
- **Lý do của thiết kế cũ** (comment ở `AppNotification.target`): client tự dựng route từ loại và id, để một thông
  báo không bao giờ đưa người dùng tới một địa chỉ bất kỳ.
- **Router đã có bộ đọc link:**
  - `legacyTarget` (`frontend/src/appHosts.ts`) đổi một đường dẫn trong app thành `{area, page, id}` theo
    `ROUTE_MAP`. Nó dùng cho URL gõ tay, bookmark cũ và link trong email, Slack (`docs/design/ui.md` §3.2).
  - Đường dẫn nào nó không nhận ra thì trả `null`.
  - Nó không đọc phần `?query`, nên `/home?inbox=open` bị coi là khu vực tên `home?inbox=open` và trả `null`.
- **Link backend đối chiếu với `ROUTE_MAP`:** mười link dẫn đúng trang (cột "Đúng?" là "có" dưới đây). Năm link
  hỏng, và hai link của chính sách mở trang danh sách.

| Nơi ghi | Link | Đi tới | Đúng? |
| --- | --- | --- | --- |
| `ingest_notices.py` | `/data/source/<source>` | trang nguồn | có |
| `pipelines.py` | `/data/pipeline/<pipeline>` | trang pipeline | có |
| `schema_changes.py` | `/data/table/<dataset>` | trang bảng | có |
| `product_scope.py` | `/data/answer_products/<product>` | trang sản phẩm | có |
| `runs.py`, `background_tasks.py` | `/agents/run/<run>` | trang run | có |
| `agent_evals.py` | `/agents/agent/<agent>` | trang agent | có |
| `alert_delivery.py` | `/analysis/alerts/<alert>` | trang cảnh báo (`analysis` là bí danh của `analyst`) | có |
| `proposals.py` | `/home/request/<proposal>` | yêu cầu (`LegacyRequest`) | có |
| `runs.py`, `channels/gateway.py` | `/home?inbox=open` | `null` vì phần `?` | **không** |
| `behavior_rules.py` | `/admin/access/policies` | danh sách chính sách | có |
| `policy_backtests.py` | `/admin/access/policies/<policy>` | danh sách, mất id | **thiếu id** |
| `skill_runs.py` | `/skill_run/<skill>` | `null`: không có khu vực `skill_run` | **không** |
| `skill_evals.py` | `/agents/skills/<skill>` | thư viện skill, mất id | **không** |
| `report_runs.py` | `/reports/runs/<run>` | `null`: không có khu vực `reports` | **không** |
| `eval_jobs/scoring.py` | `/data-spaces/<space>/eval-runs/<run>` | `null` | **không** |

## 2. Thiết kế

**Mẫu:** một bộ phân giải duy nhất. Thông báo, URL gõ tay và link email cùng đi qua `legacyTarget`, nên luật "đường
dẫn nào mở trang nào" chỉ nằm ở một chỗ.

**Giữ an toàn của thiết kế cũ.** Chuông không mở URL. Nó gọi `legacyTarget(link)`, và chỉ đi tới khi kết quả là một
trang có trong `ROUTE_MAP`, bằng chính `navigate(area, page, id)` đang dùng. Link tuyệt đối (`https://…`, `//…`), link
không bắt đầu bằng `/`, và đường dẫn lạ đều cho `null`. Khi đó dòng thông báo chỉ để đọc, như hôm nay. Vì vậy một
`link` xấu trong DB không đưa được ai ra khỏi app.

**Frontend:**
- `legacyTarget(path)`:
  - tách phần `?…` thành `query` và trả kèm trong `Target`. Router đã truyền `query` qua `hrefOf`;
  - bỏ link không bắt đầu bằng một dấu `/` duy nhất;
  - `/admin/access/policies/<id>` giữ id, thành `admin/POLICIES/<id>` (`PoliciesPage` mở chi tiết khi có id);
  - `/data/datasets/<id>` thành `data/TABLE/<id>` thay vì `data/CATALOG`, vì trang bảng nhận dataset id. Thông báo
    cũ trong DB vì thế mở đúng bảng.
- `readNotification`:
  - `target` thành tuyến đã phân giải (`NotificationRoute | null`);
  - `kind = hitl` có `source_ref` vẫn mở yêu cầu (`requestTarget`), như hôm nay;
  - mọi thông báo khác lấy tuyến từ `legacyTarget(raw.link)`.
- `routeOf` chỉ còn trả `item.target`; nhánh `run` và kiểu `{kind, id}` bỏ đi. `NotificationDrawer` và `AppShell`
  không đổi, vì chúng đã nhận `NotificationRoute`.

**Backend:** năm link đổi sang trang đang có. Không thêm route mới.

| Nơi ghi | Link mới | Trang |
| --- | --- | --- |
| `skill_runs.py` | `/agents/skill_run/<skill>` | `SkillRunPage`, nhận skill id |
| `skill_evals.py` | `/agents/skill_tests/<skill>` | `SkillTestsPage`, kết quả kiểm định mới nhất của skill |
| `policy_backtests.py` | `/admin/policies/<policy>` | chi tiết chính sách |
| `report_runs.py` (thông báo và thẻ email) | `/analyst/digest/<run>` | `DigestPage`: `getReportRun(id)` hiện một lượt báo cáo |
| `eval_jobs/scoring.py` | `/data/context_eval/<eval set>` | `ContextEvalPage` của eval set (lấy từ `run.eval_set_id`), nơi chạy lại |

`/home?inbox=open` không đổi: sau thay đổi ở trên, `legacyTarget` đọc được nó.

**Thông báo cũ trong DB:** không migration. Bảng thông báo là luồng tin ngắn hạn.
- Link cũ mà `legacyTarget` đọc được thì mở trang danh sách hoặc trang đúng. Ví dụ `/data/sources/<id>` mở danh
  sách nguồn, `/data/datasets/<id>` mở trang bảng.
- Link không đọc được thì dòng đó chỉ để đọc, như hôm nay.

## 3. File

- `frontend/src/appHosts.ts`: `legacyTarget` đọc query, bỏ link ngoài app, thêm hai luật id. Khoảng 10 dòng.
- `frontend/src/lib/v1/notifications.ts`: `target` thành tuyến; bỏ kiểu `{kind, id}` và comment cũ.
- `frontend/src/features/notifications/notificationRoute.ts`: `routeOf` còn một dòng, hoặc bỏ hẳn nếu chỉ còn đọc
  `item.target`.
- `frontend/src/mocks/` (thông báo mẫu): thay `target` bằng `link`.
- Năm file worker ở bảng §2, mỗi file một dòng.
- Hợp đồng link (§5):
  - `frontend/src/features/notifications/backendLinks.json`, sinh ra;
  - `tests/unit/repo/test_notification_links.py`;
  - một ca vitest.
- Docs:
  - `docs/design/ui.md` §3.2: bỏ câu "Trung tâm thông báo đi theo `target` có cấu trúc", ghi rằng chuông đi theo
    `link` qua `legacyTarget`, và ghi hai luật id mới;
  - chỗ của `docs/design/` mô tả `notify.notification.link`, nếu có, nói rõ `link` là đường dẫn trong app.

## 4. Bất biến

- **Không rời app:** chỉ một trang có trong `ROUTE_MAP` mới được mở từ thông báo. Link tuyệt đối hoặc lạ cho `null`.
- **HITL không đổi:** thông báo `hitl` vẫn mở yêu cầu theo `source_ref`.
- **Một luật phân giải:** chuông và router cùng gọi `legacyTarget`, không có bảng thứ hai.
- **Mỗi link backend mở một trang có thật:** test hợp đồng ở §5 giữ điều này.

## 5. Kiểm thử

**Hợp đồng link backend ↔ frontend.** Phần này chạy ở hai job CI, vì job frontend không chạy khi chỉ worker đổi.
- `tests/unit/repo/test_notification_links.py`:
  - trích mọi mẫu link trong `backend/services/**/*.py`, cả `link=f"/…"` lẫn `link = f"/…"`;
  - thay `{…}` bằng `<id>`;
  - so với `backendLinks.json`; lệch thì fail, và in ra lệnh để sinh lại tệp.
- Vitest: mỗi mẫu trong `backendLinks.json` qua `legacyTarget` phải ra một trang có trong `ROUTE_MAP`. Mẫu có `<id>`
  thì tuyến phải giữ id.

**Vitest cho `legacyTarget`** (`appHosts` test):
- `/home?inbox=open` cho `home` kèm query `inbox=open`;
- `https://evil.example/x`, `//evil.example/x` và `javascript:…` cho `null`;
- `/admin/access/policies/p1` cho `POLICIES/p1`;
- `/data/datasets/d1` cho `TABLE/d1`;
- các ca cũ vẫn qua.

**Vitest cho thông báo** (`notifications.test.tsx`):
- một thông báo `alert` có `link: /data/source/s1` khi bấm gọi `onOpenTarget` với `data/SOURCE/s1`;
- `link` lạ hoặc rỗng: không có nút đi tới;
- `hitl` vẫn mở yêu cầu.

**Cổng:** `make frontend-lint`, `make frontend-test`, `make test-unit UNIT_SUITES=repo:…`, `make lint`, `make type-v3`,
test của các worker có link đổi (`make test-related`).

## 6. Xoá gì

- Kiểu `target: {kind: 'hitl' | 'run'}` cùng nhánh `run` của `routeOf`. Nhánh này chỉ mock dùng; api chưa từng
  gửi `target`.
- Comment "A resource kind and id rather than a URL…". Nó được thay bằng bất biến "Không rời app" ở §4, ghi trong
  `ui.md`.
- Luật `/data/datasets/<id>` → `CATALOG`.
- Năm mẫu link hỏng ở worker.

## 7. Cần anh quyết

1. **Báo cáo theo lịch mở `/analyst/digest/<run>`.**
   - Lý do: `DigestPage` là trang duy nhất hiện một lượt báo cáo (`GET /v1/report-runs/{id}`).
   - Bất tiện: tiêu đề và mục nav của nó là "Bản tin".
   - Cách khác: thêm trang `REPORT_RUN` riêng. Việc đó ngoài phạm vi spec này.
2. **Không migration thông báo cũ.** Thông báo đã ghi với link hỏng sẽ chỉ để đọc. Nếu anh muốn chúng bấm được, cần
   thêm một migration `UPDATE notify.notification SET link = …` cho năm mẫu hỏng.

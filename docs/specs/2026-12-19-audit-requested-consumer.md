# PL-27: `audit.requested` vào `audit.audit_log`

Trạng thái: chờ duyệt

Ngày 19/12/2026. Lỗi BACKLOG PL-27.

## 1. Hiện trạng (đo trên cluster và trên main, 19/12)

- `audit.requested` được ghi vào outbox ở 16 chỗ:
  - module api: `acquire/routes.py`, `catalog/routes.py`, `context/common.py`,
    `governance/admin_models.py`, `governance/policies.py`, `monitor/routes.py`, `org/admin/common.py`,
    `qa/scope.py`, `skill/routes.py`;
  - worker: `channels/actions.py`, `exports.py`;
  - trigger: `routines/governance.sql` (model_provider, model_route_decision), `routines/qa.sql`
    (receipt_replay).
- Không handler nào nhận: `worker_agent/main.py` `sources()` không đưa loại này vào source nào. Trên
  cluster đang có **402 sự kiện chưa phát** (query 386, context 9, org 7).
- Câu "`audit_log` không được ghi" trong BACKLOG không đúng hẳn. Bảng có 71.837 dòng, nhưng gần hết là
  access log `api.<operation>` (`kernel/access_log.py`). Cái thiếu là nhật ký **thay đổi**: ai sửa
  nguồn, chính sách, mô hình, phạm vi, skill, monitor, và các lần phát lại biên nhận.
- Hai đường ghi thẳng, đồng bộ, vẫn đúng và giữ nguyên:
  - `audit.public.append` / `record_self_approval` (api, vai trò `svc_audit`);
  - `kernel/access_log.py`.

  `org/admin/organization.py` gọi `append` trực tiếp, kèm chú thích "the org.outbox audit.requested
  event has no consumer".

## 2. Thiết kế

Mẫu: **outbox consumer** (ADR-06), giống mọi handler khác của worker-agent. Sự kiện đã nằm trong outbox
cùng giao dịch với thay đổi, nên chỉ cần một handler chép nó sang `audit_log`.

**Handler.** File mới `worker_agent/audit_requests.py`, `HANDLERS = {"audit.requested": record}`.
`sources()` thêm loại này vào **mọi** schema của `svc_outbox_relay`: trước hết là các schema đang phát nó,
và schema nào sau này phát nó cũng được nhận mà không phải sửa `sources()`.

**Nơi ghi.** Ghi vào `audit.audit_log` của CSDL `dataagent_audit` qua
`scoped_session("svc_audit_worker", event.org_id)`, nên RLS `org_isolation` giữ dòng trong đúng tổ
chức. Trigger `audit.chain_hash` tự điền `seq`, `prev_hash`, `hash`.

**Ánh xạ.**

| Cột `audit_log` | Lấy từ |
| --- | --- |
| `id` | `event.event_id` |
| `occurred_at` | `created_at` của dòng outbox: lúc thay đổi xảy ra, không phải lúc chép |
| `actor_kind`, `actor_id`, `on_behalf_of` | payload có `client_id` → `client`, `on_behalf_of = actor_id`; chỉ có `actor_id` → `user`; không có cả hai (sự kiện do trigger phát) → `system` |
| `service` | schema nguồn (`query`, `governance`, …) |
| `action`, `object_kind`, `object_id`, `data_space_id`, `before`, `after` | chép từ payload |
| `outcome` | `ok`: sự kiện chỉ có khi thay đổi đã commit |

**Giao được nhiều lần.** Dòng audit được ghi ở CSDL khác với outbox, nên không cùng một giao dịch. Nếu
ghi audit xong mà bước đánh dấu outbox lỗi, sự kiện sẽ được giao lại. Vì vậy câu ghi là
`INSERT … SELECT … WHERE NOT EXISTS (SELECT 1 FROM audit.audit_log WHERE id = :id)`:

- Lượt tìm theo `id` dùng được chỉ mục, vì `id` là cột đầu của khoá chính (id, occurred_at) trong
  từng partition.
- Hai worker không thể cùng xử lý một sự kiện: claim giữ khoá dòng outbox (`FOR UPDATE SKIP LOCKED`)
  suốt lúc handler chạy.

Một sự kiện giao lại không tạo dòng mới, nên chuỗi không có mắt xích thừa.

**Sửa nhỏ đi kèm.**

- `events.Event` thêm `created_at: datetime | None = None`, và câu claim của `OutboxTableSource` chọn
  thêm cột này. Mặc định `None` để các test và source khác không phải sửa; khi là `None`, handler
  dùng `now()`.
- `organization.py` giữ lời gọi `append` trực tiếp, vì thay đổi phải rollback được khi ghi audit lỗi.
  Chỉ sửa chú thích.

## 3. Quyết định cần anh chọn

Theo chú thích ở `routines/audit.sql`, `svc_audit_worker` "never writes audit_log". Handler cần một
vai trò có quyền INSERT trên `audit_log` trong CSDL audit. Có hai cách:

- **A (đề xuất):** `GRANT INSERT ON audit.audit_log TO svc_audit_worker`.
  - Không thêm thông tin đăng nhập, secret hay URL nào.
  - Tính chỉ ghi thêm vẫn giữ: vai trò không có UPDATE hay DELETE, và trigger tự tính lại seq và hash
    dù client gửi gì.
  - Đổi lại: vai trò xuất audit cũng ghi được audit, nên phải sửa chú thích D5.2.
- **B:** một vai trò mới `svc_audit_recorder`, chỉ có USAGE schema và INSERT `audit_log`.
  - Quyền hẹp nhất có thể.
  - Đổi lại: phải thêm một secret OpenBao, một URL kết nối của worker và một nhánh trong Ansible.

## 4. File

- `backend/services/worker_agent/audit_requests.py` (mới, khoảng 60 dòng);
- `worker_agent/main.py`: `HANDLERS`, `sources()`;
- `worker_agent/events.py`: `created_at`;
- `backend/schema/csdl/routines/audit.sql` và `gen_ddl.py`: thêm grant và sửa chú thích. Chạy lại để sinh
  `dataagent_audit.sql`; vì PL-36 nên sửa tay file sinh ra nếu cần, như lần 4f2e6f68;
- migration `v3_0090_audit_worker_records.py`: thêm grant trong CSDL audit theo mẫu psycopg của v3_0006,
  và downgrade bằng REVOKE. Số migration lấy số trống lúc làm. Nhánh feat/chat-history đang có một
  `v3_0089` riêng, trùng với `v3_0089_inbox_comments` đã ở main, nên nhánh đó phải đổi số;
- `org/admin/organization.py`: chú thích;
- docs:
  - `docs/design/database.md` §6: thêm đường ghi thứ ba, bỏ câu "chưa có handler";
  - bảng sự kiện của `docs/design/api.md` hoặc `ARCHITECTURE.md` §4, nếu có ghi consumer;
  - xoá dòng PL-27 trong BACKLOG.

## 5. Bất biến

- **BR-47, chỉ ghi thêm:** không UPDATE hay DELETE `audit_log`; `audit.verify_chain` không trả về mắt
  xích hỏng sau khi chép.
- **Cô lập tổ chức:** dòng audit mang `org_id` của sự kiện, và RLS từ chối một `org_id` khác với
  `app.org_id`.
- **Giao nhiều lần vẫn chỉ một dòng.**
- **Hai đường ghi đồng bộ hiện có không đổi.**

## 6. Hệ quả cần biết

- **Lần chạy đầu chép 402 sự kiện tồn.** Chúng nhận `seq` theo thứ tự chép, nên một vài dòng có
  `occurred_at` cũ hơn các dòng access log đã có `seq` nhỏ hơn. `seq` là thứ tự ghi vào sổ,
  `occurred_at` là lúc xảy ra. `verify_chain` đi theo `seq`, nên chuỗi vẫn đúng.
- **Không có bước che dữ liệu cá nhân.** Comment của cột `before`/`after` ghi "đã che dữ liệu cá
  nhân", nhưng cả `append` lẫn bên phát đều không che gì. Spec này chép nguyên như bên phát gửi và
  không đổi việc đó. Nếu anh muốn, tôi thêm một dòng BACKLOG riêng.

## 7. Kiểm thử

- **Unit** (`tests/unit/worker_agent/test_audit_requests.py`): ánh xạ user, client và system;
  `service` là schema nguồn; `occurred_at` lấy `created_at`.
- **Integration** (`tests/integration/worker_agent/test_audit_requests.py`, trên Postgres thật có hai
  CSDL):
  - một sự kiện `audit.requested` trong `governance.outbox`, sau một vòng relay, cho đúng một dòng
    `audit_log`, và `verify_chain` trả `null`;
  - giao cùng sự kiện hai lần vẫn chỉ có một dòng, `seq` không nhảy;
  - sự kiện của tổ chức A không đọc được khi đặt `app.org_id` là tổ chức B;
  - một sự kiện do trigger `model_provider` phát có `actor_kind = 'system'`.
- **Migrate** (`tests/integration/migrate/test_alembic.py`): sau upgrade, `svc_audit_worker` có INSERT
  và không có UPDATE hay DELETE; sau downgrade thì mất INSERT.
- **Cổng chạy:** `make test-related`, `make lint`, `make type`, design checklist.

## 8. Xoá gì

Câu "chưa có handler … (PL-27)" ở `database.md` §6, chú thích "has no consumer" ở `organization.py`, và
dòng PL-27 trong BACKLOG. Không xoá code nào.

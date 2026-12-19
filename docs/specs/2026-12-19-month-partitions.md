# PL-30: partition tháng được tạo đều đặn

Trạng thái: chờ duyệt

Ngày 19/12/2026. Lỗi BACKLOG PL-30.

## 1. Hiện trạng (đo trên cluster, 19/12)

- Tám bảng phân vùng theo tháng (`RANGE` trên một cột thời gian):
  - CSDL `dataagent`: `governance.model_usage`, `governance.model_route_decision`,
    `integration.webhook_delivery`, `integration.usage_counter`, `query.query_run`, `agent.agent_step`,
    `notify.notification`;
  - CSDL `dataagent_audit`: `audit.audit_log`.
- `public.da_ensure_month_partitions(months_ahead)` tạo partition cho tháng này và N tháng sau. Hàm
  có `SECURITY DEFINER` và chủ sở hữu là `da_owner`. Hàm chỉ được gọi **lúc cài**, ở ba chỗ:
  - `gen_ddl.py:356`;
  - `dataagent.sql:10890`;
  - `dataagent_audit.sql:322`.

  Không lịch, Job hay migration nào gọi lại hàm.
- Cluster đang có partition từ 202611 đến **202702**, cộng một partition `*_default` cho mỗi bảng. Mọi
  partition default hiện có 0 dòng.
- **Hạn chót: 01/03/2027.** Từ ngày đó mọi dòng mới rơi vào `*_default`.
- Có một lỗi ẩn: khi default đã có dòng của tháng M, câu `CREATE TABLE … PARTITION OF … FOR VALUES` cho
  tháng M **thất bại** ("updated partition constraint for default partition would be violated"). Nghĩa
  là lịch gọi hàm có trễ một lần thì những lần gọi sau cũng không cứu được tháng đó.
- Hàm không có `REVOKE`, nên mọi vai trò (PUBLIC) đều có quyền EXECUTE.

## 2. Thiết kế

Có hai phần: một lịch gọi hàm, và một hàm không bao giờ hỏng vì default đã có dòng.

### 2a. Lịch: k8s CronJob `partition-maintenance`

Mẫu: **tác vụ bảo trì định kỳ, idempotent**, khai báo bằng manifest (CLAUDE.md §5, mục 3).

- Chạy hằng ngày lúc 03:15 UTC. Hàm idempotent, nên chạy hằng ngày thì một lần lỗi được chữa ở lần
  sau, và luôn có sẵn 3 tháng phía trước.
- Đặt tại `deploy/k8s/{dev,production}/job/partition-maintenance.yaml`.
- Image `postgres:16-alpine`. Mỗi CSDL được gọi một lần: `psql -v ON_ERROR_STOP=1 -c "SELECT
  public.da_ensure_month_partitions(3)"`, cho `dataagent` rồi `dataagent_audit`. Log in ra số partition
  vừa tạo.
- Dùng lại ConfigMap `postgres-backup-env` (PGHOST, PGPORT) và Secret `postgres-backup-secrets` mà
  `postgres-backup` đang dùng. Không thêm secret mới.
- `concurrencyPolicy: Forbid`, `backoffLimit: 2`.
- Ansible áp manifest ở `roles/k8s_setup`, cạnh `postgres-backup`.

**Vì sao không dùng Temporal?** Lịch Temporal của worker (`schedules/targets.py`) chạy theo từng tổ
chức, còn partition là việc chung của cả CSDL. Ngoài ra, vai trò `svc_*` của worker sẽ phải được cấp
EXECUTE trên một hàm chạy quyền chủ sở hữu.

**Vì sao không dùng `pg_partman` hay `pg_cron`?** Cả hai là extension phải cài vào image Postgres và có
quyền superuser. Hàm sẵn có chỉ còn thiếu lịch gọi và bước chuyển dòng ở 2b. Mở thư viện ở đây không
bớt được code nào.

### 2b. Hàm: chuyển dòng khỏi default trước khi gắn partition

Hàm giữ nguyên chữ ký. Với mỗi tháng còn thiếu, các bước như sau, tất cả trong giao dịch của lời gọi:

1. `CREATE TABLE <schema>.<bảng>_YYYYMM (LIKE <cha> INCLUDING DEFAULTS INCLUDING CONSTRAINTS)`. Đây là
   bảng **chưa gắn**, nên chưa có trigger của bảng cha.
2. Nếu default có dòng trong khoảng của tháng: `WITH moved AS (DELETE FROM <default> WHERE <cột> >= m
   AND <cột> < m + 1 tháng RETURNING *) INSERT INTO <bảng mới> SELECT * FROM moved`.
3. `ALTER TABLE <cha> ATTACH PARTITION <bảng mới> FOR VALUES FROM (m) TO (m + 1 tháng)`. Chỉ mục, RLS
   và trigger của bảng cha được nhân sang lúc gắn.

Hàm đọc tên cột khoá phân vùng từ `pg_partitioned_table.partattrs`, vì mỗi bảng dùng một tên cột khác
nhau.

Bước 1 bắt buộc chèn vào bảng **chưa gắn**. Nếu chèn qua bảng cha, trigger `audit.chain_hash` sẽ tính lại
`seq` và `hash` của dòng `audit_log` được chuyển, và chuỗi băm sẽ gãy. Chèn vào bảng chưa gắn thì nội
dung dòng giữ nguyên từng byte.

Khi không có dòng nào cần chuyển (trường hợp bình thường), hàm làm đúng việc của nó hôm nay: `ATTACH`
cũng kiểm default như `CREATE … PARTITION OF`.

Thêm `REVOKE EXECUTE ON FUNCTION public.da_ensure_month_partitions(integer) FROM PUBLIC` ở cả hai CSDL.
Chỉ `admin` (Job) và `da_owner` (cài, migration) gọi hàm này.

## 3. File

- `backend/schema/csdl/gen_ddl.py`: thân hàm mới và REVOKE. Chạy lại để sinh `dataagent.sql` và
  `dataagent_audit.sql`; vì PL-36 nên sửa tay file sinh ra nếu cần;
- migration `v3_0091_month_partition_function.py` (lấy số trống lúc làm, sau PL-27):
  - `CREATE OR REPLACE` hàm và REVOKE, trong `dataagent` và `dataagent_audit` (mẫu psycopg của v3_0006);
  - downgrade đặt lại thân hàm cũ;
  - gọi hàm một lần, nên cluster được nối dài tới 202703 ngay khi deploy;
- `deploy/k8s/dev/job/partition-maintenance.yaml` và `deploy/k8s/production/job/partition-maintenance.yaml`
  (mới);
- `deploy/rollout/roles/k8s_setup/tasks/main.yml`: thêm một dòng `kubectl apply`;
- production overlay hoặc kustomization, nếu `make k8s-render` cần liệt kê file;
- docs:
  - `docs/design/database.md` §6 và phần phân vùng: ai tạo partition và khi nào;
  - `docs/RUNBOOK.md` §9a: một đoạn ngắn về `partition-maintenance`, cách chạy tay bằng
    `kubectl create job --from=cronjob/partition-maintenance`, và cách kiểm default rỗng;
  - xoá dòng PL-30 trong BACKLOG.

## 4. Bất biến

- **BR-47:** một dòng `audit_log` được chuyển khỏi default vẫn giữ `seq`, `prev_hash`, `hash`, và
  `verify_chain` vẫn trả `null`.
- **Không mất dòng:** tổng số dòng của mỗi bảng cha trước và sau lời gọi bằng nhau.
- **Idempotent:** gọi hai lần liền thì lần sau trả 0 và không đổi gì.
- **RLS:** partition mới có cùng chính sách với bảng cha, vì chính sách nằm trên bảng cha và áp cho
  mọi partition.

## 5. Kiểm thử

- **Migrate integration** (`tests/integration/migrate/test_core.py`, cạnh
  `test_agent_steps_land_in_month_partitions`):
  - Xoá partition của tháng M+3 nếu có. Chèn dòng có thời điểm trong tháng M+3, để chúng rơi vào
    default. Gọi hàm. Kiểm: partition tháng M+3 tồn tại, các dòng nằm trong nó, default rỗng.
  - Cùng kịch bản trên `audit.audit_log`, và `verify_chain` trả `null` sau khi chuyển.
  - Gọi lần hai trả 0.
  - `svc_query` (hay một vai trò `svc_*` bất kỳ) không còn quyền EXECUTE.
- **Alembic** (`test_alembic.py`): upgrade, downgrade, rồi upgrade lại; sau upgrade, thân hàm có
  bước `ATTACH`.
- **Manifest** (`tests/unit/repo/test_k8s_manifests.py`):
  - CronJob có ở cả dev lẫn production;
  - script gọi hàm trên đúng hai CSDL, với `ON_ERROR_STOP`;
  - dùng secret của backup;
  - `concurrencyPolicy: Forbid`.

  Phần kiểm "mọi script inline parse được" đã có sẵn và sẽ chạy cả file mới.
- **Cổng chạy:** `make test-related`, `make lint`, `make type`, `make k8s-render`.

## 6. Không làm

- Xoá partition cũ: chưa có quyết định lưu trữ bao lâu, nhất là với `audit_log`.
- Tạo bù partition cho tháng **đã qua**: hàm chỉ đi từ tháng hiện tại trở đi. Dòng của một tháng cũ đã
  nằm trong default thì cứ để đó; câu truy vấn vẫn thấy chúng.

## 7. Xoá gì

Không xoá code nào. Thân hàm cũ được thay. Xoá dòng PL-30 trong BACKLOG.

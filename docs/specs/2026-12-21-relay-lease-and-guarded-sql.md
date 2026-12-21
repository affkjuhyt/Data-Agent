# Relay outbox theo lease, làn xử lý, và một cửa chạy SQL có khoá

Trạng thái: chờ duyệt

Ngày: 21/12/2026. Nền: main 6ea16daa9. Nguồn: đợt rà soát toàn bộ code 21/12 (DB, query, runtime), đợt A.

## 1. Ý định

Đợt A sửa ba lỗi gốc, mỗi lỗi sinh ra nhiều bug quan sát được:

1. **Relay outbox giữ transaction claim suốt lúc handler chạy, và chỉ ghi `attempts` khi ra khỏi claim.**
   Process chết (OOM, segfault, SIGKILL khi rollout) thì sự kiện gây chết không bao giờ được đếm, nên crash lặp
   mãi, không vào DLQ; các sự kiện đã xử lý xong trong cùng batch chạy lại.
2. **Một vòng lặp tuần tự cho mọi loại sự kiện ở worker-agent.** Mười lượt Ask dài, hoặc một snapshot 20 triệu
   dòng, chặn HITL, cảnh báo, kênh chat, và câu hỏi của người khác.
3. **Mỗi nhánh thực thi SQL tự viết "khoá thứ hai" (READ ONLY + statement_timeout), và vài nhánh thiếu.** Không
   có trần mặc định nào ở phiên CSDL, nên một query quên timeout chạy đến khi có người kill.

Ngoài phạm vi (đợt sau): ngữ nghĩa replay của policy backtest (đợt B), parse upload và snapshot ngoài event loop
(đợt D), SQL Server READ ONLY (xem §7).

## 2. Hiện trạng (main 6ea16daa9)

| Lỗi | Chỗ |
|---|---|
| Claim `FOR UPDATE SKIP LOCKED` mở suốt các handler của batch; `published_at`, `attempts` chỉ ghi ở `settle()` khi ra khỏi khối | [worker_agent/events.py:62-99](../../backend/services/worker_agent/events.py), [outbox_relay.py](../../backend/libs/dataagent_db/outbox_relay.py) |
| Bốn bản `OutboxTableSource` gần như giống nhau (64 + 99 + 58 + 67 dòng), bốn vòng lặp chạy-handler-rồi-`fail` | `crawler/`, `worker_agent/`, `worker_document/`, `worker_ingest/` `events.py` và `main.py` |
| worker-agent chạy mọi nguồn, mọi sự kiện tuần tự trong một vòng | [worker_agent/main.py:129-153, 370-392](../../backend/services/worker_agent/main.py) |
| Nhánh workspace nội bộ: READ ONLY nhưng không `statement_timeout`, không `wait_for`; mọi org dùng chung một slot vì `secret_ref` của nguồn workspace là một id cố định | [query/executor.py:305-311, 744-759](../../backend/services/worker_agent/query/executor.py) |
| Policy backtest, nhánh workspace: không READ ONLY, không timeout, `fetchall` không trần | [policy_backtests.py:102-106](../../backend/services/worker_agent/policy_backtests.py) |
| `scoped_session`/`unscoped_session` không đặt `statement_timeout` hay `idle_in_transaction_session_timeout`; repo không đặt hai giá trị này ở đâu (vai trò, PgBouncer, DDL) | [dataagent_db/session.py:86-130](../../backend/libs/dataagent_db/session.py) |

Đúng sẵn, giữ nguyên: thử lại có backoff 5/15/60/180 phút, chết ở lần thứ 5, `outbox.dead_letter` vào
`integration.outbox`, timer bền qua `payload.not_before`, quyền cột của `svc_outbox_relay`.

## 3. Thiết kế

### 3.1 Claim theo lease (mẫu: Competing Consumers với visibility timeout, như SQS)

Một `OutboxTableSource` duy nhất trong `libs/dataagent_db/outbox_relay.py` thay bốn bản. Claim không còn là một
transaction ôm các handler:

1. **Claim** (một transaction ngắn, commit ngay):
   - Sự kiện đến hạn có `attempts >= DEAD_AFTER` là những sự kiện đã làm chết process từ lần trước. Chúng được
     đánh `dead_at` và ghi `outbox.dead_letter`, không giao cho handler.
   - Các sự kiện còn lại:
     `WITH due AS (SELECT id … FOR UPDATE SKIP LOCKED LIMIT :batch) UPDATE … SET attempts = attempts + 1,
     next_attempt_at = now() + :lease … RETURNING …`.
   - Cột `next_attempt_at` có sẵn làm hạn lease, nên không cần migration. Quyền `UPDATE (attempts,
     next_attempt_at)` và policy `outbox_relay_retry` của relay đã cho phép câu này.
2. **Chạy handler** ngoài mọi transaction của relay. Trong lúc chạy, một task heartbeat dời `next_attempt_at` của
   các sự kiện chưa xử lý trong batch, mỗi `lease/3` giây, để replica khác không nhận lại một sự kiện còn sống.
3. **Ack** từng sự kiện, mỗi lần một transaction ngắn:
   - Handler xong: `published_at = now()`.
   - Handler lỗi: `last_error` và `next_attempt_at` theo backoff. Nếu `attempts >= DEAD_AFTER` thì `dead_at` và
     ghi dead letter. Đây là phần còn lại của `settle()` hôm nay, viết thành `fail(session, schema, event, error)`.
4. **Process chết** thì lease hết hạn sau tối đa `lease` giây, sự kiện được claim lại, và `attempts` đã tính lần
   chạy đó. Sau `DEAD_AFTER` lần chết, sự kiện vào DLQ thay vì crash lặp.

`attempts` đổi nghĩa từ "số lần lỗi" sang "số lần bắt đầu". Số lần thử tối đa vẫn là 5. Mặc định `lease` 300 giây,
đổi bằng `OUTBOX_LEASE_SECONDS`.

API mới:

- `OutboxTableSource(schema, event_types, role="svc_outbox_relay", dead_letter=True)` có `claim(batch)` trả về
  danh sách `Event`.
- `relay(source, handlers, *, batch, wrap=None)` chạy một batch: heartbeat, gọi handler, ack hoặc fail từng sự
  kiện. Tham số `wrap` cho worker-agent bọc locale và metrics.
- `Event` là bản đầy đủ nhất hiện nay (bản của worker-agent, có `created_at` và `outbox`).
- Ba worker kia gọi `relay(...)` trong vòng lặp `main.py` của chúng. Cả bốn file `events.py` bị xoá.

Giao hàng vẫn là at-least-once như hôm nay: handler commit việc của nó trước, ack sau. Process chết ở giữa hai
bước thì sự kiện chạy lại. Các handler đã phải chịu được chuyện này vì nhiều replica và SKIP LOCKED.

### 3.2 Làn xử lý ở worker-agent (mẫu: Bulkhead)

Ba làn, mỗi làn là một task asyncio với vòng claim → relay riêng, chạy tuần tự trong làn:

| Làn | Loại sự kiện | Batch |
|---|---|---|
| `ask` | `questions.HANDLERS`, `replay.HANDLERS` | 1 |
| `heavy` | handler của uploads, snapshots, schema_scans, crawl_schemas, source_tests, derived, policy_backtests, report_runs, query_runs, skill_runs, pipelines, exports, writeback_exec | 1 |
| `default` | mọi loại còn lại (HITL, inbox, kênh, cảnh báo, audit, …) | `WORKER_AGENT_BATCH` (10) |

- Danh sách `ask` và `heavy` được khai báo rõ trong `main.py`. Loại không nằm trong hai danh sách đó rơi vào
  `default`.
- Một test đòi mọi loại có đúng một làn.
- `sources()` dựng các nguồn theo cặp (schema, làn), chỉ cho những cặp có loại sự kiện.
- Thứ tự giữa các làn không được đảm bảo, và hôm nay cũng không có đảm bảo đó (SKIP LOCKED, nhiều replica).
- Mỗi làn mặc định chạy một sự kiện một lúc. Muốn nhiều hơn thì làm sau, khi đã có số đo.

### 3.3 Một cửa chạy SQL có khoá (mẫu: Template Method gói trong một hàm)

`libs/sql_guard` thêm hai hàm, một cho mỗi kiểu kết nối:

- `async with guarded(conn, timeout_s)` cho asyncpg: `transaction(readonly=True)` và
  `SET LOCAL statement_timeout`.
- `await guard_session(session, timeout_s)` cho SQLAlchemy: `SET TRANSACTION READ ONLY` và
  `set_config('statement_timeout', …, true)`.

Bên ngoài có `asyncio.wait_for(timeout_s + 5)` để chặn cả khi server không trả lời.

Chỗ dùng:

- `executor.py`, nhánh Postgres (dòng 383–384): thay hai dòng viết tay.
- `executor.py`, nhánh workspace: thêm khoá; timeout lấy theo `source.query_timeout_s`.
- `policy_backtests.py`, nhánh workspace: thêm khoá; thêm trần dòng bằng `capped()`, đúng `MAX_ROWS` của executor.
- `_slot` của nguồn workspace đổi khoá thành `(org_id, source.id)`, để một org không chiếm hết 4 slot của mọi org.

### 3.4 Trần mặc định cho mọi phiên (phòng thủ chiều sâu)

`scoped_session` và `unscoped_session` đặt thêm hai giá trị trong cùng câu `set_config` sẵn có, nên không tốn
thêm round trip:

- `statement_timeout`: mặc định 900 giây, đổi bằng `DATAAGENT_DB_STATEMENT_TIMEOUT_S`.
- `idle_in_transaction_session_timeout`: mặc định 900 giây, đổi bằng `DATAAGENT_DB_IDLE_IN_TX_TIMEOUT_S`.

Cả hai đều `is_local = true`, nên chỉ sống trong transaction đó và hợp với PgBouncer chế độ transaction.
Câu nào cần lâu hơn tự `SET LOCAL` đè lên, như `semantic/reconcile.py` (600 giây) và `schema_scans.py` đã làm.
Bổ sung đè cho `snapshot/writer.py` (COPY tới 20 triệu dòng), với trần 3600 giây.

Vì sao chọn 900 giây: đủ rộng để không cắt việc hợp lệ nào đang có. Mục đích là chặn câu treo vô hạn, không phải
đặt ngân sách. Ngân sách chặt hơn nằm ở từng chỗ gọi (§3.3).

## 4. File

| File | Đổi |
|---|---|
| `backend/libs/dataagent_db/outbox_relay.py` | `OutboxTableSource`, `Event`, `relay`, claim theo lease, `fail` từng sự kiện, heartbeat |
| `backend/libs/dataagent_db/session.py` | hai trần mặc định trong `set_config` |
| `backend/libs/sql_guard/__init__.py` | `guarded`, `guard_session` |
| `backend/services/worker_agent/main.py` | ba làn, `sources()` theo làn, gọi `relay` |
| `backend/services/{crawler,worker_document,worker_ingest}/main.py` | gọi `relay` |
| `backend/services/*/events.py` (4 file) | **xoá**; chỗ import `Event`/`Handler` trỏ về `libs.dataagent_db.outbox_relay` |
| `backend/services/worker_agent/query/executor.py` | dùng `guarded`/`guard_session`, khoá slot theo org |
| `backend/services/worker_agent/policy_backtests.py` | nhánh workspace có khoá và trần dòng |
| `backend/libs/snapshot/writer.py` | `SET LOCAL statement_timeout` riêng cho COPY |
| `docs/ARCHITECTURE.md` §4, `docs/design/database.md` §3.1 và §7, `docs/RUNBOOK.md` §10b | lease, làn, trần mặc định; xoá câu "stamps published_at in the same transaction" |

Ước tính dòng, đo lại khi xong: relay giảm từ 427 dòng (4 file `events.py` cộng `outbox_relay.py`) xuống khoảng
220; bốn vòng lặp trong `main.py` gọn lại khoảng 60 dòng; phần thêm cho làn và khoá khoảng 80 dòng.

## 5. Bất biến

1. Sự kiện đã ack không bao giờ được giao lại. Sự kiện chưa ack thì được giao lại sau lease (at-least-once).
2. Mỗi lần giao tăng `attempts` đúng 1 và được commit trước khi handler chạy. Sau `DEAD_AFTER` lần giao, sự kiện
   có `dead_at` và một `outbox.dead_letter` (trừ CSDL audit).
3. Không transaction nào của relay mở trong lúc handler chạy.
4. Một sự kiện còn sống (heartbeat còn chạy) không bị replica khác claim.
5. Mọi SQL của người dùng hay LLM chạy qua executor hoặc backtest đều nằm trong READ ONLY và có timeout của server.
6. Không phiên CSDL nào của app chạy một câu hay ngồi idle trong transaction quá trần mặc định, trừ chỗ đè có tên.
7. Mọi loại sự kiện thuộc đúng một làn.

## 6. Kế hoạch test

- **Unit** (`tests/unit/worker_agent/test_main.py`, `test_outbox_relay.py` mới): làn phủ hết các loại và không
  trùng; `relay` ack từng sự kiện; handler lỗi thì `fail` và các sự kiện sau vẫn chạy; heartbeat dời hạn lease.
- **Integration trên Postgres thật** (`tests/integration/migrate/test_outbox_relay.py`, thêm vào):
  - claim commit `attempts + 1` trước handler;
  - mô phỏng process chết: claim rồi đóng kết nối không ack, lease hết hạn, sự kiện được claim lại với
    `attempts = 2`;
  - lần chết thứ 5 cho `dead_at` và một dead letter;
  - hai claimer đồng thời không bao giờ nhận cùng một sự kiện;
  - quyền của `svc_outbox_relay` đủ cho câu claim mới, và vẫn không sửa được `payload`.
- **Property** (Hypothesis, trên một relay giả trong bộ nhớ): với mọi chuỗi giao, lỗi, chết và hết lease ngẫu
  nhiên, bất biến 1, 2 và 4 luôn đúng.
- **Executor**: nhánh workspace với `SELECT pg_sleep(…)` vượt timeout thì bị hủy với lỗi timeout; một câu ghi
  trong nhánh workspace và trong backtest bị từ chối (READ ONLY); slot của org A không chặn org B.
- **Phiên**: `SHOW statement_timeout` và `SHOW idle_in_transaction_session_timeout` trong `scoped_session` trả
  đúng mặc định, và trong transaction sau vẫn đúng (không rò sang kết nối khác).
- **Cổng**: `make lint`, `make type`, `make test-related`; `make test-unit` và `make test-integration` của
  worker_agent, crawler, worker_document, worker_ingest, migrate; `make deadcode`.

## 7. Cần chủ sản phẩm quyết

1. **Mặc định lease 300 giây.** Process chết thì sự kiện chờ tối đa 5 phút mới được chạy lại; hôm nay là ngay khi
   khởi động lại. Giảm lease thì heartbeat dày hơn. Đề xuất: 300.
2. **Trần phiên 900 giây** cho cả `statement_timeout` và idle-in-transaction. Một upload rất lớn đang giữ
   `FOR UPDATE` trong lúc parse (đợt D sẽ sửa) có thể bị cắt nếu parse quá 15 phút. Đề xuất: 900, và ghi rõ trong
   RUNBOOK.
3. **Ba làn với một luồng mỗi làn**, hay cho làn `ask` 2 lượt song song ngay? Đề xuất: một luồng, đo rồi mới tăng.
4. **SQL Server không có transaction READ ONLY.** Cách thật là đăng nhập bằng tài khoản chỉ có `db_datareader`;
   `ApplicationIntent=ReadOnly` chỉ có tác dụng với replica phụ của Availability Group. Đề xuất: ghi rõ yêu cầu
   này trong RUNBOOK và trong form kết nối, không sửa code ở đợt A.

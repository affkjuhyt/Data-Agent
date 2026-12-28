# API /v1: khối `api`, kernel và hợp đồng

Khối `api` phục vụ mọi route `/v1` đồng bộ. Ranh giới khối, outbox và topology ở
[ARCHITECTURE](../ARCHITECTURE.md); bảng, vai trò và RLS ở [database](database.md); luồng một lượt hỏi và sự
kiện của nó ở [agent](agent.md); màn hình gọi API ra sao ở [ui](ui.md).

## 1. Bố cục mã

```text
backend/services/api/
  app.py            create_app(): FastAPI, middleware của kernel, router của mọi module; /healthz, /metrics
  config.py         API_OIDC_ISSUER, API_OIDC_AUDIENCE, API_OIDC_JWKS_URL
  kernel/           dùng chung, không import module hay catalogue (.importlinter api-kernel-is-a-leaf)
    auth.py         Principal, kiểm token JWKS, IdentityResolver, require(), CurrentDataSpace
    db.py           transaction(role, principal): scoped_session của libs.dataagent_db gắn với người gọi
    problems.py     Problem → application/problem+json; SQLSTATE → mã lỗi
    idempotency.py  Idempotency-Key cho mọi POST
    etag.py         ETag trên GET, If-Match, 428/412, still_current
    pagination.py   Page[T], page_request, order_by, keyset, next_page
    ratelimit.py    hạn mức mỗi người, within_quota cho route tốn kém
    access_log.py   một dòng audit.audit_log mỗi lời gọi
    sse.py          event_stream, Last-Event-ID, heartbeat
    screening.py    từ chối câu ra lệnh cho model
    approval.py     two_people(): người gọi có được tự duyệt không
    tracing.py, metrics.py         trace_id từ traceparent; đếm và đo theo route (Prometheus)
    redis_client.py, openbao.py    client Redis (fail_open, unavailable); client OpenBao (AppRole)
    dag.py, ingest_profile.py      đồ thị phụ thuộc (tile, pipeline); thân IngestProfile dùng chung
  catalogue/        bản chụp A2 và A3 của tab 4, endpoint(), cổng so OpenAPI (§4)
  modules/<schema>/ một package mỗi schema, mỗi package một `router`; đăng ký ở modules/__init__.py
```

Engine, URL CSDL và việc đặt `app.*` theo giao dịch nằm ở `libs/dataagent_db` (dùng chung với worker,
[database](database.md) §3); `kernel/db.py` chỉ gắn chúng với `Principal` của request. Một module gọi module
khác qua `public.py` của module đó. `/v1/openapi.json` và `/v1/docs` là spec sinh ra; `/healthz` và `/metrics`
nằm ngoài `/v1` (gateway chỉ route `/v1`).

### 1.1 Nhóm A2 và module

| Nhóm A2 | Module | Nhóm A2 | Module |
| --- | --- | --- | --- |
| Hỏi đáp, Truy vấn | `qa` | Nguồn và danh mục | `catalog` |
| Phiên làm việc | `workspace` | Nạp dữ liệu | `ingest` |
| Hộp duyệt và đánh giá | `inbox`, `eval` | Tài liệu | `document` |
| Agent | `agent` | Biến đổi dữ liệu | `pipeline`, `context` |
| Kỹ năng | `skill` | Lớp ngữ cảnh | `context` |
| Xung đột | `conflict` | Theo dõi, báo cáo, thông báo | `monitor`, `notify`, `agent` |
| Kỳ chốt | `period` | Thu thập | `acquire` |
| Dự báo | `forecast` | Chính sách | `governance` |
| Quản trị | `org`, `governance` | Tích hợp, Kiểm toán | `integration`, `audit` |

`POST /v1/data-products` có hai dòng A2 (Biến đổi dữ liệu và Lớp ngữ cảnh) và là một thao tác, trường `layer`
chọn biến thể (`context/routes_products.py`, `variant_guard`).

## 2. Danh tính và năng lực

### 2.1 Token

`api` tự kiểm access token Keycloak trên mọi request: chữ ký theo JWKS của realm, `iss`, `aud`, `exp`
(`JwksTokenVerifier`); gateway không thay việc này. Không đọc header danh tính nào client tự đặt được. Tổ chức
lấy từ claim `org_id`; token thiếu `org_id` nhận 403. `sub` là `org.app_user.external_id`. Claim `act` (token
exchange) cho `client_id` khi một client hành động thay người dùng. Thiếu `API_OIDC_ISSUER` thì mọi request bị
từ chối 503, không bao giờ nhận token chưa kiểm.

### 2.2 Năng lực

Năng lực không nằm trong token. Mỗi request `OrgIdentityResolver` (`modules/org/identity.py`, vai trò `svc_org`)
đổi `sub` thành `org.app_user` đang `active` của tổ chức đang `active`, rồi gom `role.capabilities`:

- toàn tổ chức: `user_role` còn hạn (dòng sinh từ group mapping chỉ tính khi mapping còn `active`) cộng
  `group_mapping` đang `active` không gắn Data Space của các nhóm người dùng thuộc;
- với header `X-Data-Space` (id hoặc mã): thêm vai trò của `data_space_member` còn hạn trong Data Space đó, theo
  người dùng hoặc nhóm. Vai trò trong một Data Space không cấp `admin`, `compliance`, `audit_read`.

Không phải thành viên hiện hành của Data Space được gọi tên thì trả 404 như Data Space không tồn tại; vai trò
toàn tổ chức, kể cả `admin`, không tự mở một Data Space. Đăng nhập Keycloak được mà không có `app_user` hoạt
động: 403. Route của tài nguyên thuộc Data Space khai `CurrentDataSpace`: thiếu header thì 400
`data_space_required`. Đổi vai trò có hiệu lực ở lời gọi kế tiếp, không đợi đăng nhập lại.

Danh sách năng lực là `kernel/auth.CAPABILITIES`: `ask`, `view_detail`, `upload`, `prepare_data`, `admin_data`,
`steward`, `approve`, `create_skill`, `run_agent`, `create_agent`, `writeback`, `admin`, `compliance`,
`audit_read`. `Principal.self_approval` mang công tắc tự duyệt của tổ chức; client hành động thay người dùng
không bao giờ tự duyệt. Đọc nó qua `kernel/approval.two_people()` ([database](database.md) §4.1).

### 2.3 Kênh và client

Cột "Quyền" của A2 có ba giá trị không phải năng lực: `—` (mọi người đã đăng nhập), `channel` và `client`. Route
`channel` hoặc `client` phải truyền `authenticate=` cho `endpoint()`, một dependency tự kiểm chữ ký kênh hoặc
token `api_client`; thiếu thì lỗi lúc import, vì token người dùng không thay được hai cách đó. Hai route
như vậy: `POST /v1/channels/{kind}/callback` (`notify/channels.py`, chữ ký kênh) và `POST /mcp`
(`integration/mcp.py`, client MCP với hạn mức riêng của `integration.api_client`).

## 3. Viết một endpoint

Route không chép lại A2: nhóm, tóm tắt, `x-use-cases`, `x-capability`, các phản hồi lỗi và cả phép kiểm năng
lực đều đọc từ `catalogue/a2_endpoints.json` qua `endpoint()` (`catalogue/__init__.py`). Đường dẫn không có trong
A2 thì lỗi ngay khi import.

```python
@router.get("/v1/conversations", **endpoint("GET", "/v1/conversations", operation_id="listConversations"))
async def list_conversations(
    principal: CurrentPrincipal,
    page: Annotated[PageRequest, Depends(page_request)],
) -> Page[ConversationSummary]:
    async with transaction("svc_qa", principal) as session:
        ...
```

- Lỗi: `raise Problem(409, "invalid_state", "...")`; không `HTTPException` tự chế, không lộ tên bảng (§5.2).
- Danh sách: `Page[T]`, `page_request`, và `order_by(...)` + `keyset(...)` khi có sắp xếp (§5.5).
- Việc lâu: 202, header `Location`, thân `{id, status, poll_after_ms}` (`JobAccepted`, `context/common.accepted`).
- Hành động chưa có bộ máy chạy: `raise not_available("…")` (501 `not_available`), sau các phép kiểm của route,
  không ghi gì, không phát sự kiện không ai nhận.
- Luồng: `event_stream(...)` với `id` mỗi sự kiện (§6).
- Thêm hoặc bỏ endpoint: sửa tab 4 A2 (`catalogue/source/tab4.md`) và `a2_endpoints.json` trong cùng PR. Docstring
  của route và model Pydantic vào `openapi.json`: đổi chúng thì chạy lại `make api-types` (§11).

## 4. Cổng A2 và A3

`catalogue/a2_endpoints.json` là bản chụp A2: mỗi dòng `group`, `method`, `path`, `summary`, `use_cases`,
`capability`. `tests/unit/api/test_catalogue.py` chạy `catalogue.check.compare` trên app thật và chặn khi:

- có thao tác không nằm trong A2;
- nhóm, `x-capability` hoặc `x-use-cases` lệch dòng A2;
- thiếu endpoint của một nhóm trong `COMPLETE_GROUPS` (`catalogue/check.py`). Mọi nhóm A2 đều ở đó, nên bỏ một
  endpoint A2 là lỗi.

`tests/unit/api/test_a3_contract.py` giữ hình dạng yêu cầu theo A3: với mọi thao tác, thân yêu cầu có đúng các
trường A3 ghi (trường `*` bắt buộc) và nhận đủ tham số `?tên` của A3; tham số lọc, `page_size`, `page_token`,
`order_by` thêm được. `catalogue/a3_contract.json` sinh từ `catalogue/source/tab4.md` bằng
`python -m services.api.catalogue.build_a3` (từ `backend`); lỗi riêng A3 ghi cho từng endpoint (413, 423, 503…)
vào `responses` của spec. Xem độ phủ: `python -m services.api.catalogue.check` trong image `api`.

## 5. Kernel: việc chung của mọi lời gọi

### 5.1 Thứ tự middleware

Từ ngoài vào: `metrics` → `trace_and_contain` (trace id, 500 thành problem có `trace_id`) → `access_log` →
`rate_limited` → `etag` → `idempotency` → route. Nhờ thứ tự này người vượt hạn mức không giữ khoá idempotency
nào, If-Match cũ trả 412 trước khi khoá bị giữ, và nhật ký thấy mã cuối cùng, kể cả 429 và 412.

### 5.2 problem+json

Mọi lỗi là `ProblemBody` (`kernel/problems.py`, RFC 9457): `{type, title, status, code, detail?, trace_id?,
errors?[]}`, `type` = `https://docs.dataagent/errors/<code>`, `errors[]` là `{field, code, message}`. `code` viết
`snake_case`; khi module không nêu, `DEFAULT_CODES` chọn theo status (400 `invalid_request`, 401 `unauthenticated`,
403 `forbidden`, 404 `not_found`, 409 `conflict`, 410 `gone`, 412 `precondition_failed`, 413 `payload_too_large`,
415 `unsupported_media_type`, 422 `validation_failed`, 423 `period_locked`, 428 `precondition_required`, 429
`rate_limited`, 501 `not_available`, 503 `source_unavailable`). Lỗi kiểm thân của FastAPI cũng thành 422
`validation_failed` với `errors[]`; lỗi không lường trước thành 500 `internal_error`.

Lỗi CSDL thành problem ở kernel, nên module không kiểm lại luật CSDL đã giữ:

| SQLSTATE | HTTP, code |
| --- | --- |
| 23514 (CHECK, trigger `check_violation`) | 422 `business_rule_violated`, kèm câu của trigger |
| 23505 (unique); 40001, 40P01 (tuần tự hoá, deadlock) | 409 `conflict` |
| 23503, 23502 (khoá ngoài, NOT NULL) | 422 `validation_failed` |
| 22P02 (giá trị sai dạng) | 400 `invalid_request` |
| 42501 (grant, RLS) | 403 `forbidden`, kèm câu của trigger |

Thông điệp của PostgreSQL có tên bảng hoặc ràng buộc (và "permission denied…", "new row violates…") không đi ra
ngoài; chỉ câu `RAISE` của trigger, viết cho người đọc, được trả. Mất Redis giữa chừng: 503 `source_unavailable`.

### 5.3 Idempotency-Key

`kernel/idempotency.py`, cho mọi POST dưới `/v1`. Khoá giữ trong `integration.idempotency_key` theo tổ chức và
người gửi (suy từ `sub`), ghi và commit trước khi handler chạy, nên bản trùng gửi lúc bản đầu còn chạy nhận 409.
Phản hồi đầu (mã, `Content-Type`, `Location`, `ETag`, thân) giữ 24 giờ ở Redis (`REDIS_URL`); gửi lại trả đúng
phản hồi đó kèm `Idempotent-Replayed: true`; cùng khoá khác thân: 422 `idempotency_mismatch`; 5xx nhả khoá.
Bản phát lại chỉ trả sau xác thực và kiểm năng lực của route (`replay_guard`, `endpoint()` gắn cho mọi POST),
nên người đã mất quyền nhận 401/403.

Fail-closed khi mất Redis: thiếu `REDIS_URL` hoặc Redis không trả lời `PING` thì POST có khoá nhận 503
`source_unavailable` kèm `Retry-After` trước khi ghi gì; đọc phản hồi cũ lỗi cũng 503. Redis mất sau khi handler
xong: client vẫn nhận 2xx, khoá giữ mã mà không thân, gửi lại nhận 409. `API_REDIS_FAIL_OPEN=true` (chỉ cho máy
không có Redis; manifest đặt `false`) bỏ qua header và nhả khoá.

### 5.4 ETag và If-Match

`kernel/etag.py`. Mọi GET 200 dạng JSON có `ETag` là băm thân trả về (luồng SSE thì không). PATCH, PUT và POST
`…/{id}:{động từ}` có `If-Match` được so với ETag của GET `…/{id}` mà chính người gọi đọc lúc đó (gọi trong tiến
trình, cùng `Authorization`, `X-Data-Space`, `Accept-Language`); lệch: 412 `precondition_failed` trước khi handler
chạy. Ghi không có GET tương ứng hoặc không gửi `If-Match` thì không kiểm ở đây.

PATCH của `pipelines`, `data-products`, `datasets`, `metrics`, `entities`, `workspaces`, `sources`, `collections` (`REQUIRED`)
bắt buộc `If-Match`: thiếu thì 428 `precondition_required`, chỉ khi người gọi đọc được tài nguyên đó (người không
đọc được nhận 404/403 của route). Phép so không phải khoá: route của các tài nguyên này khoá hàng `FOR UPDATE` rồi
gọi `still_current(request, row.updated_at)`, nên hai người sửa cùng một bản đọc thì người sau nhận 412. Route tự
kiểm `If-Match` của mình: `PUT /v1/datasets/{id}/contract` (so `version` của hợp đồng, 428 khi thiếu) và
`POST /v1/me/clients/{id}:confirm`.

### 5.5 Phân trang và sắp xếp

`kernel/pagination.py`. `?page_size=` (mặc định 50, tối đa 500), `?page_token=` (A3 gọi là `cursor` ở vài danh
sách; nhận cả hai), trả `{items, next_page_token}`, token rỗng là trang cuối. Token là base64url JSON của khoá
sắp xếp dòng cuối; không cần ký vì RLS vẫn giới hạn mọi dòng nó chạm. `?order_by=<trường> asc|desc`: route nêu
các trường được sắp (cột không NULL) và thứ tự mặc định qua `order_by(...)`; `keyset(...)` lo ORDER BY, id làm khoá
phụ và giới hạn trang. Trường ngoài danh sách: 422; token cấp cho thứ tự khác: 400.

### 5.6 Hạn mức

`kernel/ratelimit.py`. Mỗi người (tổ chức + `sub`) tối đa `API_RATE_LIMIT_PER_MINUTE` lời gọi mỗi phút (mặc định
120), cửa sổ một phút ở Redis, chung cho mọi pod. Mọi phản hồi `/v1` có `RateLimit-Limit`, `RateLimit-Remaining`,
`RateLimit-Reset`; vượt: 429 `rate_limited` kèm `Retry-After`. Request không có token hợp lệ không bị đếm. Route
tốn kém có hạn mức riêng qua `within_quota`: `POST /v1/questions` và `PATCH /v1/questions/{id}/plan` chung
`API_QUESTIONS_PER_MINUTE` (mặc định 10). Client `/mcp` dùng hạn mức của `integration.api_client`.

Mất Redis: lời gọi ghi (POST, PUT, PATCH, DELETE) nhận 503 `source_unavailable` kèm `Retry-After` và không chạy;
lời gọi đọc đi qua không đếm; hạn mức riêng luôn từ chối. `API_REDIS_FAIL_OPEN=true` tắt hạn mức.

### 5.7 Nhật ký truy cập

`kernel/access_log.py`: mọi lời gọi `/v1` thêm một dòng `audit.audit_log` sau khi có mã phản hồi, trong giao dịch
`svc_audit` riêng: `action` = `api.<operation_id>`, đối tượng là `{id}` của đường dẫn, `outcome` = `ok` (2xx/3xx),
`denied` (401, 403, 429) hoặc `error`. Không ghi thân. Ghi lỗi thì chỉ ghi log ứng dụng, vì lời gọi đã xảy ra;
thao tác bắt buộc có nhật ký trước khi làm (module `audit`, `/mcp`) tự ghi trong chính thao tác
([database](database.md) §6).

### 5.8 Câu ra lệnh cho model

`kernel/screening.refuse_instructions`: câu hỏi có câu tìm cách thay chỉ dẫn của model (`libs/pii/injection.py`)
bị trả 422 `validation_failed` (lỗi trường `text`, `instruction_override`) trước khi lưu, ở cả web lẫn `/mcp`
(`qa/questions.py` ghi câu hỏi cho cả hai).

## 6. Luồng SSE

`kernel/sse.py`: `text/event-stream`, mỗi sự kiện có `id`, `event`, một dòng `data` JSON; dòng chú thích
`: keep-alive` giữ proxy không đóng luồng; `Cache-Control: no-cache, no-transform` và `X-Accel-Buffering: no`.
Client mất kết nối nối lại với `Last-Event-ID`, producer chạy tiếp sau sự kiện đó.

Ba luồng: một lượt hỏi `GET /v1/questions/{id}/stream` (`qa/routes.py`, `qa/progress.py`), lượt chạy agent
`GET /v1/runs/{id}/events` (`agent/routes.py`), việc dự báo `GET /v1/forecasts/{id}/events` (`forecast/jobs.py`).
Luồng câu hỏi đọc Redis stream `sse:<question_id>` mà worker-agent ghi (`XREAD`, id dạng `<ms>-<n>`); không có Redis
hoặc nối lại bằng id số cũ thì suy sự kiện từ câu hỏi và câu trả lời trong Postgres. `Last-Event-ID` không phải id
luồng này đã gửi: 400. Người xem không phải người hỏi không nhận sự kiện `activity` và `plan`. Danh mục sự kiện
(commentary, interrupt, final) và payload ở [agent](agent.md).

## 7. Hợp đồng JSON

### 7.1 Phiên bản hợp đồng

`backend/libs/contracts/v1` là gói lá (chỉ import pydantic và `libs.language`; `.importlinter`
`contracts-is-a-leaf`) giữ hình dạng mà worker và màn hình cùng dùng mà không import nhau. Mọi model kế thừa
`ContractModel`: trường lạ bị từ chối (`extra="forbid"`), `SCHEMA_VERSION` tăng khi đổi không tương thích (bỏ,
đổi tên, thu hẹp trường, thêm trường bắt buộc). Hợp đồng viết bằng JSON Schema mang `contract_version` riêng
(`document_export.json`: `doc-export-1`). Hình dạng của route là model Pydantic của module, ra `openapi.json`.

Gói giữ `ErrorCode`/`Refusal` (`errors.py`, §9), `TrustCode` (`trust.py`, §7.2), `ResultEnvelope` (`result.py`,
§7.4), `ProviderRequest` (`provider.py`, đầu vào của provider truy vấn), `AnalysisPlan` (`analysis_plan.py`),
`VerificationFrame` (`verification.py`, kết quả kiểm tất định đi kèm câu trả lời), kế hoạch điều tra từ cảnh báo
(`investigation.py`, [analytics](analytics.md)) và `document_export.json` ([documents](documents.md)).
`libs/contracts/hitl_subject.py` giữ `SubjectKind`, đối tượng của yêu cầu HITL ([database](database.md) §4.5).

### 7.2 Câu trả lời và nhãn tin cậy

`GET /v1/answers/{id}` trả `AnswerView` (`qa/schemas.py`): các cột của `qa.answer` (`kind`, `text`, `figures`,
`chart_spec`, `citations`, `blocks`, `follow_ups`, `number_check`, `data_product_id`, `product_scope`, …) cộng
`trust_code` và `trust: AnswerTrust`, `under_review` khi câu trả lời đang được duyệt và `my_feedback` của người đọc
(§7.9).

`trust_code` (`TrustCode`; thang và quy tắc ở [agent](agent.md) §11.2) do worker đặt, CSDL giữ ở `qa.answer.trust_code`;
màn hình tự đổi ra chữ, không đọc mức từ nhãn tiếng Việt. `AnswerTrust` là `qa.answer.envelope`: `path` (`verified`,
`governed`, `agentic`, `explore`, `document`), mã của từng figure và block, `stopped`, `reconciliation` (§7.7) và
`refusal`. Câu trả lời cũ không có `path` được api tính mã lúc đọc (`qa/answer_trust.py`).

### 7.3 Figure và chart_spec

Mỗi số trong câu trả lời là một phần tử của `figures` có nguồn; văn bản chỉ nhắc số qua thẻ `{{F<n>}}`. Một figure:
`key` (`F1`…), `label`, `value` (số thập phân viết thành chuỗi, `null` khi không có), `unit`, `decimals`,
`dimensions`, `display_state` (`shown`, `masked_stale`, `not_available`), `trust` (nhãn), `query_run_id` và `source`
(`{query_run_id, row, col}`, `{compute_run_id, expr}` cho số tính từ số khác, hoặc nguồn dự báo). Figure không
`shown` là `INSUFFICIENT` và không được vẽ.

`chart_spec` của câu trả lời chép `spec` của block `chart` đầu tiên (`agentic/blocks.py`):
`{chart_type, title, x_key, y_keys, data, series?}`, khớp `ChartSpec` của `frontend/src/features/ask/types.ts`; bước
truy vấn của lượt chạy agent giữ đúng nó. Câu trả lời cũ còn dạng `{type, x, x_label, y, y_label, unit, series?}`
không chứa giá trị, client vẽ từ figure. Biểu đồ bị kiểm trước khi vẽ ([analytics](analytics.md)).

### 7.4 Kết quả truy vấn

Provider truy vấn trả `ResultEnvelope` (`contracts/v1/result.py`): `columns[{name, type}]`, `rows`, `row_count`,
`truncated`, `warnings[{code, message}]`, `provenance {query_run_id, source_id, trust, sql_sha256?}`, `error?`.
Trên API, một lượt truy vấn là `GET /v1/query-runs/{id}`, SQL ở `…/sql`, dòng ở `…/rows` (`qa/query.py`).

### 7.5 Phiên bản dataset: snapshot và hợp đồng

`GET /v1/datasets/{id}/versions` trả `DatasetVersionView` (`catalog/schemas.py`): `version`, `schema_hash`,
`change_kind`, `valid_from`/`valid_to`, chứng nhận, `physical_table`, `retained_until` và `snapshot: SnapshotView |
null` (`{id, status, sha256, row_count, byte_size, available_at, created_at}`; `skipped` không có file).
`GET`/`PUT /v1/datasets/{id}/contract` dùng `ContractView`/`ContractPut`: `status` (`none`, `draft`, `active`,
`broken`), `version` (OCC qua `If-Match`), `schema_hash_expected`, `freshness_sla {kind: max_age, value: "26h"}`,
`required_rules[{expectation, column?, columns?, severity}]` theo từ vựng GX, `broken_reason`. Ý nghĩa và cách
chạy ở [data](data.md) §4, §5, §8.3.

### 7.6 Tài liệu

`Passage` (`worker_agent/documents/retrieve.py`) là đơn vị truy hồi agent đọc: `chunk_id`, `document_id`, `title`,
`doc_no`, `section_path`, `page_from`, `page_to`, `text`, `effective_from`/`effective_to`, `superseded_by`,
`score`, `table_id` (chunk tóm tắt bảng), `time_from_ms`/`time_to_ms` (ghi âm). Trích dẫn ra câu trả lời ở
`qa.answer.citations`. Người đọc ngoài worker dùng `document_export.json`; cả hai ở [documents](documents.md).

### 7.7 ReconciliationNote

`documents/reconcile.Reconciliation.note()` so số của tài liệu với số của dữ liệu, tất định, không gọi model:
`{stage: "checked", target, basis, grain, rules[], identities[{lhs, rhs, holds, diff?}], residual {abs?, pct?,
tolerance_pct}, open[], assumptions[], sources[{figure_id, label, value, trust_code, as_of, unit_normalized,
period_normalized, authority, basis, cite?, wins?}], verdict, winner}`; `verdict` là `agree`, `authority`,
`conflict` hoặc `not_comparable`. Ghi vào `AnswerTrust.reconciliation`; luật so và hệ quả của `conflict` ở
[agent](agent.md) §10.4.

### 7.8 Hỏi lại

Không có hợp đồng `ClarificationRequest` riêng. Hỏi lại là kế hoạch `mode = ask` với `clarification` (câu hỏi) và
`options` (`agentic/plan.py`), giới hạn vòng và số lựa chọn theo người đọc ở `clarify_policy.py`; trên luồng là sự
kiện `clarification`, câu trả lời có `kind = clarification`. Chi tiết ở [agent](agent.md).

### 7.9 Phản hồi trên câu trả lời

`POST /v1/answers/{id}/feedback` nhận `rating` (`up`, `down`, `wrong`), `error_kind`, `expected_value`, `comment`
(`qa/routes.create_feedback`, dưới khoá dòng câu trả lời). `qa.feedback.status` là `open`, `in_review`, `confirmed`,
`rejected`, `superseded` ([D105](../DECISIONS.md)):

- Mỗi người một đánh giá hiện hành: một `up`/`down` hay `wrong` mới đổi các dòng `up`/`down` **`open`** của cùng người
  trên câu trả lời đó thành `superseded`, nên một người chỉ đếm một lần. Dòng `in_review`, dòng đã quyết và dòng
  `wrong` không bao giờ bị thay.
- Người gọi còn một `wrong` chưa quyết (`open`/`in_review`) trên câu trả lời thì `wrong` mới bị từ chối (409
  `invalid_state`); `my_report_pending` của `AnswerView` cho màn biết trước. Partial unique
  index `feedback_answer_id_user_id_key` `(answer_id, user_id) WHERE rating IN ('up','down') AND status = 'open'`.
- Dòng mở một yêu cầu duyệt là dòng người duyệt quyết, nên ghi `in_review` ngay trong giao dịch tạo nó: một báo sai
  (`wrong`, trigger `reported_wrong`), hoặc lượt `down` làm số người 👎 chạm đúng `DOWN_VOTES_FOR_REVIEW` (3) trong
  `DOWN_VOTE_WINDOW` (7 ngày; trigger `down_votes`). Không client nào PATCH một dòng sang `in_review`.
- Một vòng 👎 chỉ đếm các `down` chưa quyết (`open`/`in_review`) tạo sau lần quyết `down` gần nhất của câu trả lời;
  người bấm 👎 lại không là người mới. Đang có một `down` `in_review` trên câu trả lời thì không mở yêu cầu `down_votes`
  thứ hai; một báo sai đang mở không chặn nó.
- Yêu cầu `data_review` ghi `subject = ('feedback', <id>)`, giao cho steward, hoặc `admin_data` khi steward bị một
  chính sách quyền nhắm tới (`review.restricted`); người báo luôn bị loại.
- `under_review` của `AnswerView` (`review.under_review`): có dòng `wrong` ở `open`/`in_review`, hoặc dòng `down` ở
  `in_review`. Không hết hạn theo thời gian; hết khi dòng đó được quyết. `my_feedback` (`{id, rating, error_kind,
  status}`) là dòng mới nhất của người đọc, mọi `rating`, trừ `superseded`; chỉ `GET /v1/answers/{id}` có nó.
- `up` chỉ được lưu và đếm; `up` trên câu trả lời từ SQL khám phá (`plan.steps.path = exploratory_sql`) phát
  `feedback.liked`, `worker_agent/liked.py` biến nó thành truy vấn mẫu nháp cho steward duyệt.

Người giữ `approve` của Data Space:

- `GET /v1/feedback` (`qa/feedback_list.py`): lọc `id` (một dòng, mọi tuổi, cùng phạm vi và cùng che số; Data Space
  khác thì rỗng), `rating`, `status` (lặp được, không nhận `superseded`), `error_kind`, `from`, `to`; keyset `(created_at, id)`, mới nhất trước; `counts {up, down, wrong}` theo cùng bộ lọc trừ `rating`,
  bỏ `superseded` trừ khi lọc theo trạng thái. Mỗi dòng kèm câu hỏi, `answer_summary` (280 ký tự),
  `conversation_deleted`, `reporter_name`, `has_receipt` (biên nhận đã niêm phong) và `numbers_hidden`. Người đọc bị
  một chính sách quyền nhắm tới (`review.restricted`) thì `numbers_hidden` và mọi dãy chữ số trong `answer_summary`,
  `question`, `expected_value`, `comment` và `reason` thành "…".
- `PATCH /v1/feedback/{id}`: dòng `open` (`down`, `wrong`) → `confirmed`/`rejected`, ghi `reviewer_id`, `decided_at`,
  phát `feedback.confirmed`/`feedback.rejected`; quyết là cuối. Dòng `in_review` đã mở yêu cầu duyệt, nên PATCH trả
  409 `invalid_state` và yêu cầu đó quyết nó: `hitl.resolved` tới `worker_agent/feedback_reviews.py`, bỏ qua dòng đã
  quyết. `up` không được duyệt (409).
- `POST /v1/feedback/{id}:to-eval`: chỉ dòng `confirmed` chưa có `eval_item_id`, bộ eval đang mở của Data Space hoặc
  bộ mở toàn tổ chức (`eval/public.eval_set_accepts_items`);
  `expected` mặc định là `expected_value` của người báo, `expected_action` mặc định `answer` (khi đó thiếu đáp án là
  422). Giữ trước `eval_item_id` và phát `feedback.sent_to_eval`; mục eval tạo ở [evaluation](evaluation.md) §10.
- BR-62: người báo không PATCH hay `:to-eval` phản hồi của mình (403 `forbidden`, `kernel/approval.two_people`) trừ khi
  tổ chức bật tự duyệt; khi đó route ghi dòng kiểm toán `self_approval` (`feedback.review`, `feedback.to_eval`,
  [database](database.md) §4.1).

### 7.10 Hội thoại

`GET /v1/conversations/{id}` trả `ConversationDetail` (`qa/schemas.py`, `qa/conversations.py`): các cột của
`qa.conversation` và `turns`, mỗi câu hỏi theo `seq` một `ConversationTurnView`: `question_id`, `seq`, `text`,
`status`, `answer_id` (câu trả lời mới nhất), `received_at`, `answered_at` và cách câu được hỏi, đọc từ
`qa.question`: `answer_depth`, `knowledge_mode`, `knowledge_at`. Màn Hỏi đáp mở lại một cuộc trò chuyện từ đây
([ui](ui.md) §5.3).

### 7.11 Xuất câu trả lời

`POST /v1/answers/{id}/exports` (`format`, `include_detail_rows`) tạo một `qa.export_job` và trả 202 với `{id,
status}`: `queued`, hoặc `waiting_approval` khi có dòng chi tiết hay quá `EXPORT_APPROVAL_ROWS` dòng (BR-85); quá
`EXPORT_MAX_ROWS` thì 422. `GET /v1/answers/{id}/exports` trả `ExportList {items: ExportView[]}`: các lần xuất câu trả
lời đó do chính người gọi yêu cầu, mới nhất trước, tối đa 20 (`EXPORT_LIST_LIMIT`); câu trả lời người gọi không đọc
được thì 404. `GET /v1/exports/{id}` trả một job của người gọi. Cả hai route đọc job qua `qa/routes._export_view`: job
quá `expires_at` có `status: expired`; route đơn trả 410 cho job đó (BR-86).

Tệp tải qua `GET /v1/exports/{id}/file` (cũng vậy với bản xuất kiểm toán: `GET /v1/audit/exports/{id}/file`, chỉ
người yêu cầu, người khác 403): api đọc `da-exports` và stream tệp về (`kernel/export_files.py`, khoá phải nằm dưới
`{org_id}/`, `Content-Disposition: attachment`), vì link ký của MinIO trỏ vào máy trong cụm ([D116](../DECISIONS.md)).
Job chưa `ready` thì 409, quá hạn hay tệp đã xoá thì 410. Mỗi lần tải ghi audit `export.downloaded` trong giao dịch
mở tệp, nên tệp không mở được thì không có dòng audit (AC-01-06-05); đọc trạng thái job không ghi gì ([ui](ui.md)
§5.7).

## 8. Sự kiện outbox

Module ghi sự kiện vào `<schema>.outbox` trong giao dịch đổi dữ liệu; worker nhận và gọi handler
(`worker_agent/main.HANDLERS`). Cơ chế (claim, thử lại, sự kiện chết) ở [ARCHITECTURE](../ARCHITECTURE.md) §4.
Handler idempotent theo trạng thái: nhận lại sự kiện thì không làm gì thêm. Payload là khoá JSON do producer và
consumer cùng giữ trong mã (không có JSON Schema riêng). Payload của `dataset.version_created` ở [data](data.md) §4.3,
của `document.indexed` ở [documents](documents.md) §10.1.

Mỗi loại được ghi hoặc có handler, hoặc là **bản ghi** (`libs/contracts/events.RECORD_ONLY`): không ai phản ứng, relay
của worker-agent nhận bằng handler rỗng `main.acknowledge` để dòng không nằm chờ mãi, và dòng vẫn ở lại bảng. Vài bản
ghi được đọc như dữ liệu khi bảng không có cột cho nó: tác giả phiên bản chỉ số (`metric.created`,
`metric_version.created`), chỉ số của một digest (`report_schedule.*`). `tests/unit/worker_agent/test_event_registry.py`
đọc mã nguồn (`event_type=` của mọi `<schema>.Outbox`, tham số các hàm phụ chuyển tiếp tới đó, literal trong
`INSERT INTO <schema>.outbox` của routine) và đỏ khi một loại được ghi mà không thuộc nhóm nào. Các sự kiện qua ranh
giới khối:

| Sự kiện | Producer (outbox) | Consumer |
| --- | --- | --- |
| `question.received` | api `qa/questions.py` (`qa.outbox`; mang `agent_id` và `agent_config_version` khi hỏi theo agent) | `worker_agent/questions.py`: trả lời câu hỏi |
| `hitl.requested` | mọi module, payload từ `inbox/public.hitl_requested` | `worker_agent/hitl.py`: mở `inbox.hitl_request` |
| `hitl.resolved` | api `inbox/routes.py` (`inbox.outbox`) | `worker_agent/resolutions.py` |
| `run.status_changed` | api `agent/routes.py` (`agent.outbox`) | `worker_agent/runs.py`: chạy hoặc tiếp tục lượt |
| `dataset.version_created` | `libs/dataagent_db/versioning.announce` (`catalog.outbox`) | `worker_agent/snapshots.py` |
| `document.indexed` | `worker_document/handler.py` (`document.outbox`) | `worker_agent/documents/indexed.py` |
| `entity.created`, `entity.change_requested`, `entity.retire_requested` | api `context/routes_semantic.py` (`context.outbox`) | `worker_agent/semantic_review.py`: kiểm khoá, mở đề xuất `entity` (§8.1) |
| `knowledge_run.requested` | api `context/routes_knowledge.py` (`context.outbox`) | `worker_agent/knowledge_lint.py` |
| `feedback.sent_to_eval` | api `qa/routes.py` (`qa.outbox`): `feedback_id`, `eval_item_id`, `eval_set_id`, `question_id`, `conversation_id`, `expected`, `expected_action` | `worker_agent/feedback_to_eval.py`: tạo mục eval ([evaluation](evaluation.md) §10) |
| `job.failed` | `worker_ingest/worker.py` (`ingest.outbox`): lần lỗi thứ ba liên tiếp | `worker_agent/ingest_notices.py`: nguồn `needs_fix`, cảnh báo chủ nguồn ([data](data.md) §3.4) |
| `job.columns_added` | `worker_ingest/worker.py` (`ingest.outbox`): job `continue_and_notify` nhận cột mới | `worker_agent/ingest_notices.py`: cảnh báo chủ nguồn ([data](data.md) §3.3) |
| `audit.requested` | module api, worker, trigger (`qa`, `governance`) | worker `audit_requests.py`: một dòng `audit.audit_log` ([database](database.md) §6) |
| `outbox.dead_letter` | relay (`integration.outbox`): `schema`, `event_id`, `event_type`, `aggregate_type`, `aggregate_id`, `attempts`, `last_error` | `worker_agent/dead_letter.py`: báo admin |

Đổi payload của một sự kiện thì sửa producer và consumer trong cùng commit; consumer chấp nhận payload thiếu
trường mới.

Payload `hitl.requested` mang `subject {kind, id}`, đối tượng mà yêu cầu nói tới (thiếu thì cột để rỗng,
[database](database.md) §4.5). `GET /v1/inbox` lọc theo `subject_kind` + `subject_id` (cùng có hoặc cùng vắng;
khi có thì trả yêu cầu của mọi người được giao, trừ yêu cầu toàn tổ chức), `source_ref` (cho link cũ, cùng kiểm
quyền) và `status` (mặc định các trạng thái còn chờ, một trạng thái, hoặc `any`). Mỗi `HitlView` mang
`can_decide`: người xem qua được cổng `_hitl_gate` mà các route quyết định dùng (`inbox/routes.py`).

### 8.1 Thay đổi thực thể

Thực thể (`context.semantic_entity`) chỉ đổi qua duyệt; agent và trình biên dịch chỉ đọc thực thể `active`, cùng
chiều và measure của nó. Năm route của module `context`, năng lực `steward`:

- `POST /v1/entities` (201): `{code, name, description?, primary_dataset_id, key_columns}`; dòng mới ở `draft`.
  Mã khớp `^[A-Za-z][A-Za-z0-9_]{1,63}$` và không bao giờ dùng lại (cả mã đã ngừng dùng); 1–8 cột khoá khác nhau
  của bảng; mỗi bảng một thực thể chưa `retired`.
- `PATCH /v1/entities/{key}` (`If-Match` bắt buộc): chỉ các trường gửi lên; `description: null` là xoá mô tả.
  Bản nháp được sửa ngay (200) và gửi kiểm lại; thực thể `active` giữ nguyên dòng, cả `updated_at` (202), thay
  đổi chờ trong đề xuất.
- `POST /v1/entities/{key}:submit` (202): gửi lại bản nháp có lần kiểm khoá trượt, khi dữ liệu đã sửa.
- `POST /v1/entities/{key}:retire`: `{reason}` 1–500 ký tự. Thực thể `active` vẫn `active` tới khi đề xuất được
  nhận (202); bản nháp không có thay đổi chờ thì ngừng dùng ngay, không qua đề xuất (200): nó chưa từng tới agent,
  bảng của nó được giải phóng, lý do vào nhật ký kiểm toán.
- `POST /v1/entities/{key}/parts` (`updateEntityParts`, `If-Match` của thực thể bắt buộc, 428 khi thiếu):
  `{dimensions: [op], measures: [op]}`, ít nhất một op, mỗi mã nhiều nhất một op trên cả hai danh sách (422). Op
  `{op: "add" | "update" | "remove", code, …}`: chiều mang `name, expression, is_time`, measure `name, expression,
  aggregation, additivity, unit`; `update` chỉ gửi trường đổi kèm `before` (giá trị đã đọc; lệch thì 412), `remove`
  chỉ `op` và `code`. Mã `^[a-z][a-z0-9_]{1,63}$` còn trống trong Data Space ở cả bảng chiều và measure. Biểu thức
  parse bằng sqlglot theo dialect của nguồn và chỉ đọc cột của bảng chính (422); biểu thức measure không gộp được
  bọc thành `agg(expr)` (`common.aggregate`). Bản nháp không có thay đổi chờ ghi ngay (200 + `EntityDetail`);
  thực thể `active` không ghi bảng, đặt `pending_change {action: "parts", fields: {dimensions, measures}}` và phát
  `entity.change_requested` (202). Phần mà một phiên bản `certified` hay `pending_review` của chỉ số chưa
  `retired` dùng (measure trong biểu thức; chiều trong `allowed_dimensions`, `filters` hay là `time_dimension_id`)
  bị khoá: chiều chỉ đổi tên, measure chỉ tên và đơn vị (409 `in_use`). Không bỏ được (409) phần mà bất kỳ phiên
  bản chỉ số nào (kể cả nháp), từ đồng nghĩa `active`/`pending_review`, điều kiện nghiệp vụ hay chiều con dùng.
  Chi tiết thực thể nêu trên mỗi chiều, measure `in_use`, `removable`, `used_by` (`common.parts_in_use`).

Thay đổi đang chờ nằm trên dòng, `pending_change {action, fields, requested_by, requested_at, request_id,
proposal_id}`, đặt trong giao dịch phát sự kiện; `request_id` (uuid7) đi cùng sự kiện, `proposal_id` do worker
ghi khi mở đề xuất (màn đọc được qua `EntityPendingChange.proposal_id`). Mỗi thực thể một thay đổi một lúc (thêm
nữa: 409 `pending_change`); thay đổi chưa có `proposal_id` sau một giờ (sự kiện của nó đã mất) không còn tính là
đang chờ, và một yêu cầu mới thay được nó. Hàng bị khoá `FOR UPDATE`
trước khi đọc nó, nên hai người sửa cùng lúc thì người sau nhận 409 hoặc 412. Bảng và cột khoá của thực thể
`active` có chiều, measure hay chỉ số chưa `retired` dùng thì không đổi được, và thực thể đó không ngừng dùng
được: 409 `in_use`, kèm số mỗi loại.

Worker (`semantic_review.py`) kiểm bảng thuộc Data Space, không thực thể nào khác giữ bảng và khoá không lặp giá
trị, ghi kết quả vào `check_result {passed, reason, checked_at}`; trượt thì xoá `pending_change` và không mở đề
xuất. Nó chỉ làm việc với thay đổi có `request_id` của sự kiện: sự kiện phát lại của yêu cầu cũ gặp yêu cầu mới thì
không làm gì. Qua thì mở đề xuất `entity` (`target_ref` là id thực thể, yêu cầu HITL `subject_kind='entity'`), diff
`{action: "create" | "update" | "retire", code, …}`; bản `update` mang `before`, `after`, `base_updated_at`. Khi
quyết định, `apply` xoá `pending_change` chỉ khi `proposal_id` của nó là đề xuất này (quyết định phát lại của đề
xuất cũ không đụng tới thay đổi mới; nhận thì `apply_failed`); bản `update` không áp nếu `updated_at` đã khác
`base_updated_at`. Đề xuất hết hạn (`housekeeping.expire_proposals`, 30 ngày) cũng kết thúc thay đổi của nó. Người
khai báo bản nháp (`created_by`) không nhận đề xuất tạo của nó, dù người gửi sau cùng là người khác
(`evidence[0].authored_by`).
Chiều và measure (`action: "parts"`, `fields {dimensions, measures}` là các op): worker chạy chỉ đọc
`SELECT <biểu thức> FROM <bảng> LIMIT 1` cho mỗi biểu thức thêm hay đổi, với danh tính người yêu cầu; trượt thì
`check_result` nêu mã, không đề xuất. Diff `{action: "parts", dimensions, measures}`; `apply` kiểm mọi op trước khi
ghi (giá trị `before` còn khớp, mã thêm còn trống, phần bị khoá chỉ đổi tên, đơn vị, phần đang được dùng không bỏ:
cùng luật `parts_in_use` của api, đọc lại lúc áp), rồi ghi tất cả hoặc không gì. Đề xuất tạo của bản nháp cũng
chạy biểu thức của chiều, measure nó có, kèm chúng vào diff cùng `parts_digest` (sha256 của chúng, theo mã); nhận
mà chúng đã khác thì `apply_failed`, bản nháp giữ nguyên.
Inbox đọc diff thành câu (`inbox/describe.py`): tạo nêu mã, tên, bảng, cột khoá và biểu thức từng chiều, measure,
sửa nêu từng trường trước và sau, `parts` nêu từng op (thêm, sửa từng giá trị, bỏ), ngừng dùng nêu lý do.

Nạp YAML (`semantic_yaml.import_model`, `make semantic-import`) vẫn ghi thẳng, trừ thực thể có thay đổi đang chờ:
nó bị bỏ qua cùng chiều và measure của nó, báo cáo đếm `semantic_model: skipped_pending` và nêu mã.

## 9. Mã lỗi nghiệp vụ

`ErrorCode` (`libs/contracts/v1/errors.py`) là lý do một lượt agent kết thúc không có câu trả lời, ghi trong câu
trả lời `kind = refusal` dưới dạng `Refusal {code, message, next_action, detail_id}`. Nó khác `code` của problem+json
(§5.2), là lỗi của lời gọi HTTP. Màn hình rẽ nhánh theo `code`, không theo câu chữ; câu hiển thị là
`user_message(code, locale)` (`USER_MESSAGE_VI`, `USER_MESSAGE_EN`), không màn nào tự viết câu cho một mã.

| Code | HTTP | next_action | Code | HTTP | next_action |
| --- | --- | --- | --- | --- | --- |
| `NO_DATA_FOR_PERIOD` | 404 | rephrase | `AGENT_CONFIG_ERROR` | 503 | retry |
| `FREQUENCY_NOT_AVAILABLE` | 400 | rephrase | `PLANNER_ERROR` | 502 | rephrase |
| `SERIES_NOT_APPROVED` | 400 | contact_steward | `CONTRACT_MISMATCH` | 400 | rephrase |
| `STALE_SOURCE` | 400 | contact_steward | `NO_JOIN_PATH` | 400 | contact_steward |
| `ACCESS_DENIED` | 403 | contact_steward | `TOOL_UNAVAILABLE` | 503 | retry |
| `INSUFFICIENT_EVIDENCE` | 400 | rephrase | `CANCELLED` | 409 | retry |
| `UNRESOLVED_ENTITY` | 404 | rephrase | `QUALITY_BLOCKED` | 400 | contact_steward |
| `VERSION_CONFLICT` | 409 | retry | `SOURCE_CONFLICT` | 400 | contact_steward |

`HTTP_STATUS` không bao giờ là 422 (422 là hình dạng lỗi kiểm thân của FastAPI). Không đổi nghĩa hay HTTP của mã
đã có; thêm mã thì thêm cùng lúc vào `ErrorCode`, `HTTP_STATUS`, `USER_MESSAGE_VI`, `USER_MESSAGE_EN`,
`NEXT_ACTION`, test và bảng này.

## 10. Tương thích

Trường mới của một phản hồi có mặc định. Bỏ hay đổi nghĩa một trường thì giữ trường cũ (ghi cả hai) một release
rồi mới bỏ; hợp đồng ở `libs/contracts/v1` tăng `SCHEMA_VERSION` (hoặc `contract_version`). Đổi CSDL theo thứ tự
mở rộng rồi thu hẹp ([database](database.md) §8.3).

## 11. Client TypeScript của frontend

`make api-types` sinh `frontend/src/lib/v1/openapi.json` và `schema.ts` từ spec của api (lệnh ở `CLAUDE.md` §1); client
có kiểu, middleware và mock ở [ui](ui.md) §6. Middleware đặt `If-Match` theo đúng danh sách `REQUIRED` của
`kernel/etag.py` và giữ nguyên problem+json trong `V1Error` để màn hình rẽ nhánh theo `code`.

# Kiến trúc

Các khối triển khai, ranh giới giữa chúng, sự kiện, topology, môi trường và sổ tên. Sản phẩm và bất biến ở
[PRODUCT.md](PRODUCT.md); bố cục repo và quy tắc đặt tên trong mã ở `CLAUDE.md` §7 và §3; vận hành ở
[RUNBOOK.md](RUNBOOK.md); manifest ở `deploy/k8s/README.md`; đường deploy ở `deploy/rollout/README.md`.

## 1. Khối triển khai

Bảy khối ứng dụng, một SPA và một Job migration. Mỗi khối là một thư mục dưới `backend/services/` có
`Dockerfile` riêng, một Deployment, ConfigMap `<khối>-env`, Secret `<khối>-secrets` và ServiceAccount riêng.

| Khối | Mã | Việc | Vai trò CSDL |
| --- | --- | --- | --- |
| `api` | `backend/services/api` | Mọi module `/v1` phục vụ yêu cầu đồng bộ (21 package, mỗi package một schema), `POST /mcp`, cổng A2 | `svc_<schema>` của 21 schema, `svc_audit` |
| `worker-agent` | `backend/services/worker_agent` | Lượt agent (Ask), relay outbox của mọi schema, lịch và lượt eval trên Temporal, monitor, báo cáo, eval, mở yêu cầu HITL, claim và xung đột của tài liệu, ghi ngược, snapshot Parquet | hầu hết `svc_<schema>`, cùng `svc_inbox`, `svc_outbox_relay`, `svc_audit_worker` |
| `worker-ingest` | `backend/services/worker_ingest` | Nạp bảng nguồn vào workspace theo phiên bản, DLQ | `svc_ingest`, `svc_catalog` |
| `worker-document` | `backend/services/worker_document` | Đọc tài liệu (Docling mặc định, `DOC_EXTRACTOR`), phần tử, bảng và ô, chunk, embedding, phát `document.indexed` | `svc_document`, `svc_audit` |
| `crawler` | `backend/services/crawler` | Tải trang trong miền khai báo, chỉ qua egress proxy; bản gốc vào MinIO; trích bản ghi theo schema đã duyệt | `svc_acquire` |
| `ml-forecast` | `backend/services/ml_forecast` | Khớp dự báo cho chuỗi worker-agent gửi (`POST /fit`); không CSDL, không bí mật, không gọi ra | — |
| `python-sandbox` | `backend/services/python_sandbox` | Chạy code phân tích agent viết (`POST /run`); không mạng ra, không bí mật ([analytics](design/analytics.md) §8.2) | — |
| `frontend` | `frontend` | SPA, bốn app theo subdomain sau Ingress | — |
| `migrate` (Job) | `backend/alembic` | Áp migration Alembic trước khi khối chạy (`wait-for-migrations`) | tài khoản quản trị Postgres |

Image là `dataagent/<khối>`. Mỗi worker chạy relay chung (`libs/dataagent_db/outbox_relay.py`) cho outbox nó
tiêu thụ, cùng quy tắc ở §4. Một consumer hàng đợi mới vào worker sở hữu schema của nó, không thành service mới.

Khối nền tảng cùng cụm: `kong` (gateway), `keycloak` (định danh), `litellm` (cổng model), `temporal` và
`temporal-ui`, `prometheus`, `langfuse` và `langfuse-worker`, `egress-proxy` (Squid). Job: `db-init`,
`minio-init`, `temporal-schema`, `kong-migration`, `setup` (route Kong, audience Keycloak), `eval`; CronJob
`postgres-backup` và `store-backup`, Job `postgres-restore`.

## 2. Modular monolith

### 2.1 Ranh giới module

- Ranh giới là schema. Mỗi schema có một vai trò `svc_<schema>`; module chỉ ghi schema của mình. Ghi sang
  schema khác đi qua sự kiện (§4) hoặc qua API của module chủ.
- `api` chứa mọi module đồng bộ, một package `services/api/modules/<schema>` cho mỗi schema. Module gọi nhau
  chỉ qua `__init__` hoặc module công khai của package (ví dụ `inbox/public.py`), không qua hàm riêng.
- Worker không import `api`; worker và `api` gặp nhau ở bảng và sự kiện. Một việc cần cả hai thì logic nằm ở
  `backend/libs` hoặc ở khối sở hữu schema.
- Route lấy metadata và kiểm năng lực từ bản chụp A2 (`services/api/catalogue/`); route không có trong A2 lỗi
  ngay lúc import. Chi tiết kernel ở [design/api.md](design/api.md).
- Ngăn xếp: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 + asyncpg. CSDL sinh từ `backend/schema`
  ([design/database.md](design/database.md)).

### 2.2 Xác thực và cô lập tổ chức

- `api` tự kiểm token Keycloak; tổ chức từ claim `org_id`, năng lực từ vai trò trong CSDL ([api](design/api.md) §2).
- Mọi truy cập CSDL đi qua `scoped_session(role, org_id)`, RLS `org_isolation` theo tổ chức
  ([database](design/database.md) §3).
- Bí mật của nguồn là `secret_ref` vào OpenBao, không có chuỗi mật khẩu trong CSDL hay mã.

### 2.3 Kiểm bằng máy

`.importlinter` (`make lint-imports`) giữ: `libs.contracts` và `libs.shared` là lá; `services.api.kernel`
không phụ thuộc module hay catalogue; `services.worker_agent` không import `services.api`; `services.crawler`
không import `api` hay `worker_agent`. Quy tắc module gọi module chỉ qua package chưa có contract riêng (PL-29).

## 3. Hợp đồng giữa module

| Hợp đồng | Chủ | Người dùng | Ở đâu |
| --- | --- | --- | --- |
| Phiên bản dataset | Dữ liệu (worker-ingest, `api/ingest`) | Agent, phân tích, eval | `catalog.dataset_version`, bảng `workspace.<base>__v<n>` và view `workspace.<name>` (`libs/dataagent_db/versioning.py`) |
| Snapshot dataset | worker-agent (`snapshots.py`) | Biên nhận, replay | `catalog.dataset_snapshot`: Parquet + sha256 trong `da-snapshots`, `available_at` (`libs/snapshot`) |
| Hợp đồng và trạng thái chất lượng | Dữ liệu | Agent (`quality_gate.py`), data product | `catalog.dataset_contract`, `catalog.dataset.quality_state`; `blocked` ⇒ `QUALITY_BLOCKED` |
| Yêu cầu tới nguồn | Agent | Provider của nguồn | `ProviderRequest` (`libs/contracts/v1/provider.py`) |
| Kết quả truy vấn | Agent | Phân tích, frontend | `ResultEnvelope` + `ResultProvenance` (`query_run_id`, `sql_sha256`, `trust`) (`libs/contracts/v1/result.py`) |
| Phép tính dẫn xuất | Agent, sandbox | Biên nhận | `qa.compute_run`: hash code, input, phiên bản thư viện, hash đầu ra |
| Câu trả lời | worker-agent | `api`, frontend, eval | cột của `qa.answer` + `trust_code` + `envelope`; biên nhận `qa.answer_receipt` (`receipts.py`) |
| Kế hoạch phân tích | Agent | Frontend, investigation | `PlanStep` (`agentic/plan.py`), `AnalysisPlan` (`libs/contracts/v1/analysis_plan.py`) |
| Phần tử, bảng, ô tài liệu | worker-document | Agent (`documents/table_query.py`), xuất cho KB ngoài | `document.element`, `document.doc_table`, `document.table_cell`; `libs/contracts/v1/document_export.json` |
| Từ chối | Mọi khối | Frontend | `ErrorCode`, `Refusal` (`libs/contracts/v1/errors.py`), §10 |
| Sự kiện | Module ghi | Relay | `<schema>.outbox`, §4 |

## 4. Sự kiện qua outbox

- Module ghi sự kiện vào `<schema>.outbox` của mình **trong cùng giao dịch** đổi dữ liệu. Không publish trực
  tiếp sau commit.
- Mỗi worker claim các loại sự kiện nó xử lý thẳng từ bảng (`OutboxTableSource` và `relay` trong
  `libs/dataagent_db/outbox_relay.py`, vai `svc_outbox_relay`). Claim là **lease**: một giao dịch ngắn
  (`FOR UPDATE SKIP LOCKED`) đặt `attempts` + 1 và `next_attempt_at = now() + lease` (`OUTBOX_LEASE_SECONDS`, mặc
  định 300 giây) rồi commit trước khi handler chạy. Handler chạy ngoài mọi giao dịch của relay; heartbeat dời
  lease mỗi `lease/3` giây khi batch còn chạy. Xong thì từng sự kiện được ack (`published_at`) trong một giao dịch
  ngắn của riêng nó. Handler phải idempotent: sự kiện có thể đến hơn một lần.
- Handler lỗi thì `last_error`, không claim lại trước `next_attempt_at` (5, 15, 60, 180 phút sau lần thử thứ n);
  sự kiện phía sau vẫn chạy. Worker chết giữa chừng thì lease hết hạn và sự kiện được claim lại, lần thử đó đã
  được đếm. Lần thử thứ 5 lỗi, hoặc không bao giờ trả về, thì `dead_at`, ghi `outbox.dead_letter` vào
  `integration.outbox`, và worker-agent báo quản trị tổ chức (`dead_letter.py`). Nhờ vậy một sự kiện làm chết
  process không gây crash lặp. CSDL audit không có `integration.outbox`: sự kiện chết ở đó chỉ được log.
- worker-agent chạy ba làn, mỗi làn một vòng claim riêng, một sự kiện một lúc (`main.py`, `LANE_BATCH`):
  - `ask`: lượt hỏi và replay;
  - `heavy`: snapshot, upload, scan, backtest, báo cáo, pipeline, writeback…;
  - `default`: mọi loại còn lại (HITL, inbox, kênh, cảnh báo, audit).

  Vì vậy một lượt agent dài không chặn một duyệt hay một cảnh báo.
- Payload có `not_before` là timer bền: không claim trước giờ đó.
- Kafka là đích (Debezium đọc outbox, topic = `event_type`), chưa có Kafka Connect (PL-24); khi có, chỉ `OutboxTableSource`
  đổi. Truy vấn và thao tác tay: RUNBOOK §10b.

## 5. Đồng thời

- Nhiều người ghi cùng một aggregate khoá dòng cha bằng `SELECT … FOR UPDATE` trước khi đổi dòng con.
- Quy tắc "nhiều nhất một bản đang dùng" là partial unique index, không là kiểm trong mã, ví dụ
  `context.metric_version (metric_id) WHERE status = 'certified'`,
  `skill.skill_version (skill_id) WHERE status = 'published'`.
- Sửa tài sản ngữ cảnh dùng OCC: ETag và If-Match (bất biến 10, [api](design/api.md) §5.4).
- Duyệt hai người giữ ở CSDL bằng trigger `org.two_people` ([database](design/database.md) §4.1).

## 6. Topology và lưu trữ

### 6.1 Namespace và mạng

| Namespace | Chứa |
| --- | --- |
| `dataagent-database` | Postgres, PgBouncer, Redis, Qdrant, MinIO, OpenBao, Kafka, ClickHouse; Job restore |
| `dataagent-service` | gateway, định danh, các khối ứng dụng, worker, quan sát; mọi Job khác |

Mỗi namespace bắt đầu từ `default-deny-all`; từng luồng được mở ở cả hai đầu. Tên trong cụm là FQDN. Lối vào
duy nhất từ ngoài là Ingress → Kong (và Keycloak cho đăng nhập). `crawler` chỉ ra ngoài qua `egress-proxy`;
không pod nào khác của `dataagent-service` ra internet. `litellm` là pod duy nhất gọi máy GPU.
`ml-forecast` và `python-sandbox` chỉ nhận từ worker-agent và không đi đâu. Chi tiết: `deploy/k8s/README.md`.

### 6.2 Kho

| Kho | Dùng cho |
| --- | --- |
| PostgreSQL 16 qua PgBouncer | CSDL `dataagent` (mọi schema, bảng workspace theo phiên bản, FTS, biên nhận), `dataagent_audit` riêng; `temporal`, `temporal_visibility`, `litellm`, `langfuse` cùng cụm |
| MinIO (bản fork Silo, cùng định dạng và API S3) | Bucket khoá đối tượng: `raw`, `da-ingest`, `da-raw-docs`, `da-raw-crawl`, `da-snapshots`, `da-period-close`; còn lại: `da-results`, `da-exports` (hết hạn sau 1 ngày), `da-doc-derived`, `da-forecast-models` |
| Qdrant | Embedding của chunk |
| Redis | Luồng SSE, idempotency, giới hạn tần suất |
| OpenBao | Bí mật ứng dụng (KV v2, AppRole), `secret_ref` của nguồn theo tổ chức |
| Temporal | Mọi lịch chạy (job, pipeline, báo cáo, chất lượng, quét, crawl, agent, eval đêm): RUNBOOK §10e |
| Kafka, ClickHouse, Langfuse | Có manifest, bật bằng `enable_kafka`, `enable_langfuse`; chưa mã nào gửi tới (§12) |
| DuckDB | Trong tiến trình sandbox, không là service |

Model ở ngoài cụm: vLLM (Qwen) và TEI (embedding bge-m3, reranker) trên máy GPU; `litellm` ánh xạ vai
(`planner`, `responder`, …) sang model (`deploy/docker/litellm/config.yaml`).

### 6.3 Số bản chạy (`deploy/k8s/production`)

`frontend` 2, `litellm` 2, `kong` 2–6 (HPA); mọi khối và kho khác 1. Relay dùng `SKIP LOCKED` nên worker
chạy được nhiều bản; lịch Temporal đồng bộ idempotent.

## 7. Môi trường

| | Local (OrbStack) | Production |
| --- | --- | --- |
| Đường triển khai | `make deploy-local`: Ansible, inventory `k8s-local`, manifest `deploy/k8s/dev/` | Argo CD từ `deploy/k8s/overlays/production` (Kustomize trên `deploy/k8s/production`); `make k8s-render` lỗi khi còn `__INSTALL_VALUE__` |
| Chạy gì | Lát V3: bảy khối, `frontend`, `migrate`, gateway, `litellm`, `mailpit`; Kafka và Langfuse tắt | Toàn bộ manifest, Ingress theo subdomain |
| Image | `localhost:5001/dataagent/*:latest`, dựng từ working tree | Registry của bản cài |
| Bí mật, OpenBao, host | Ansible (`ansible-vault`, role `k8s_openbao`) | Ansible, tới khi chuyển sang External Secrets |

Hai bộ manifest `dev/` và `production/` chép tay; test `tests/unit/repo/test_k8s_manifests.py` giữ chúng khớp
ở các điểm quan trọng. Ansible là đường deploy duy nhất cho local: `deploy/rollout/README.md`,
`deploy/k8s/argocd/README.md`.

## 8. Một khối mới vào cụm

1. `backend/services/<khối>/` có `Dockerfile` và `requirements.txt`; image `dataagent/<khối>`.
2. Manifest trong `deploy/k8s/dev/service/` và `deploy/k8s/production/service/`: Deployment, ConfigMap
   `<khối>-env`, ServiceAccount không mount token, Secret `<khối>-secrets` chỉ chứa URL của đúng vai trò khối
   cần (`create-secrets.sh`, `deploy/rollout/inventories/*/group_vars/all/secrets.yml`).
3. NetworkPolicy mở luồng vào khối từ đúng bên gọi và luồng khối tới đúng kho.
4. Tên khối vào `service_workloads` (`deploy/rollout/roles/k8s_common/defaults/main.yml`); patch giá trị cài
   đặt trong overlay production nếu có.
5. Suite test `<khối>` trong `tests/run_suites.py`, `Makefile`, `.github/workflows/ci.yml`.
6. Nếu khối có outbox: relay theo §4; nếu có cổng `/metrics`: thêm vào `deploy/docker/monitoring/prometheus.yml`.

## 9. Quan sát

| Lớp | Hiện có |
| --- | --- |
| Chỉ số | `/metrics` (`libs/metrics`, prometheus_client) ở `api` 8290, worker-agent 8291, worker-ingest 8292, worker-document 8293; Prometheus scrape 5 s; luật ghi trong `deploy/docker/monitoring/rules.yml`; nhãn là route, loại sự kiện, kết quả, không bao giờ là id (RUNBOOK §4) |
| Dấu vết nghiệp vụ | `agent.agent_run` và `agent_step` theo bước, biên nhận, lineage: bản ghi của sản phẩm (`turn_trace.py`) |
| Dấu vết kỹ thuật | worker-agent phát span OTel của mỗi lần gọi model khi đặt `OTEL_EXPORTER_OTLP_ENDPOINT` (`telemetry.py`), không chứa prompt hay câu trả lời; chưa cụm nào đặt. Langfuse có manifest, chưa nhận gì; LiteLLM không bật callback Langfuse |
| Sức khoẻ worker | `dataagent_worker_last_poll_timestamp_seconds`; sự kiện chết `dataagent_outbox_dead_total` |

## 10. Lớp lỗi và phục hồi

| Lớp | Ở đâu | Phục hồi |
| --- | --- | --- |
| Bước của agent | `agentic/tools/base.py`: `arguments`, `transient`, `unavailable`, `forbidden`, `logic` | [agent](design/agent.md) §7.2 |
| Kế hoạch | `agentic/plan.py: PlanInvalid` | [agent](design/agent.md) §6.2 |
| Ngân sách lượt | `agentic/budget.py` | trả phần đã có ([agent](design/agent.md) §7.4); lượt agent theo lịch chờ người duyệt thêm ([D48](DECISIONS.md)) |
| Lượt chạy agent | `worker_agent/failures.py`: lớp lỗi → `refuse`, `clarify` hoặc `retry` | [agent](design/agent.md) §7.5 |
| Từ chối | `libs/contracts/v1/errors.py: ErrorCode` | [api](design/api.md) §9; không lộ SQL hay tên bảng |
| HTTP | `api/kernel` | `application/problem+json` ([api](design/api.md) §5.2) |
| Sự kiện | `outbox_relay.py` | §4 |
| Lịch | Temporal | lượt lỡ khi Temporal hoặc worker dừng được bù trong 15 phút, không muộn hơn |

## 11. Sổ tên

Tên trong mã (module, class, component, env) theo `CLAUDE.md` §3. Bảng dưới là tên hạ tầng và đối tượng dùng
chung giữa các khối.

### 11.1 Quy tắc

| Thứ | Quy tắc | Ví dụ |
| --- | --- | --- |
| Gói Python của khối | `snake_case`, trùng tên khối | `services/worker_agent` |
| Image, Deployment, Service, ConfigMap, Secret | `kebab-case`, trùng tên khối | `worker-agent`, `worker-agent-env`, `worker-agent-secrets` |
| Vai trò CSDL | `svc_<schema>`; relay `svc_outbox_relay` | `svc_qa` |
| URL CSDL theo vai | `DATAAGENT_DB_URL__SVC_<SCHEMA>` | `DATAAGENT_DB_URL__SVC_QA` |
| Loại sự kiện (cũng là topic) | `<aggregate>.<việc>`, `snake_case` trong từng phần | `question.received`, `dataset.snapshot_created` |
| Bucket MinIO | `da-<nội dung>` | `da-snapshots` |
| Chỉ số Prometheus | `dataagent_<đại lượng>_<đơn vị>` | `dataagent_http_request_seconds` |
| Lịch Temporal | `<loại>:<org>:<id>` | `job:<org>:<job>` |
| Bảng nạp | `workspace.<base>__v<n>`, view `workspace.<name>` | `workspace.sales__v3` |

### 11.2 Tên cũ còn gặp trong mã và migration

| Cũ | Nay |
| --- | --- |
| `auth_api` | module `org` và `integration` của `api` |
| `workflow_runtime` | `api` (agent, qa, workspace, inbox) và `worker-agent` (thực thi) |
| `sandbox_executor`, `sandbox-runner` | `python-sandbox` |
| `kb_backend`, `kb-worker` (`kb-promote-*`, `kb-structured-data`, `kb-conflict-resolution`) | `api` (document, catalog, conflict), `worker-document` (trang, chunk, index), `worker-agent` (claim, xung đột, trích trường) |
| `platform_workers` (audit, memory, schema-crawler, web-crawler), `llm-exporter` | audit: `api/modules/audit` và `worker-agent` vào `dataagent_audit`; memory: `worker-agent`; schema-crawler: quét nguồn của `worker-agent`; web-crawler: `crawler`; llm-exporter: chỉ số vLLM |
| `indicator_api` | `api`; `libs/indicator` còn giữ phần tất định |
| `model_service` | TEI (embedding, rerank) và LiteLLM (sinh văn bản) |
| Governed path, rule reader (`router.py` cũ) | agent trả lời mọi câu; `turn_mode.py` chỉ còn nhãn đếm và cờ chế độ ([D36](DECISIONS.md)) |

### 11.3 Đối tượng dữ liệu dùng chung

Cột của đối tượng dùng chung nằm ở file sở hữu: phiên bản, snapshot, hợp đồng dataset, hồ sơ cột ở
[data](design/data.md) §4, §5, §7, §8.3 và [api](design/api.md) §7.5; `qa.answer` ở [agent](design/agent.md) §11, §12;
`qa.compute_run` ở [analytics](design/analytics.md) §7.3; phần tử, bảng, ô, chunk ở [documents](design/documents.md) §4.1;
cột outbox ở [database](design/database.md) §7; trường case vàng ở [evaluation](design/evaluation.md) §3.1;
`query_run.executed_as` ở [data](design/data.md) §11; `monitor.alert` ở [analytics](design/analytics.md) §9.

### 11.4 Sự kiện

Danh mục sự kiện qua ranh giới khối, producer, consumer và payload: [api](design/api.md) §8.

### 11.5 Thư viện và module dùng chung

| Đường dẫn | Việc |
| --- | --- |
| `backend/libs/snapshot/` | ghi, đọc Parquet (pyarrow), sha256, IPC cho sandbox |
| `backend/libs/source_drivers/registry.py` | driver theo loại nguồn |
| `backend/libs/dataagent_db/versioning.py` | bảng theo phiên bản, đổi view, hạn giữ |
| `backend/libs/code_sandbox/` | kiểm tĩnh, chạy cục bộ, DuckDB khoá cấu hình (`duck.py`), wire tới `python-sandbox` |
| `backend/libs/sql_guard/` | chỉ SELECT, lineage (sqlglot) |
| `backend/libs/calibration/` | map hiệu chỉnh độ tin cậy, `maps/*.json` |
| `backend/libs/document_intake/` | nhận dạng loại tài liệu |
| `backend/libs/contracts/v1/` | hợp đồng §3, nhãn tin cậy, mã lỗi |

## 12. Hạ tầng dùng chung không được xoá

PostgreSQL và CSDL audit, PgBouncer, Kafka, Redis, MinIO, Qdrant, ClickHouse, Keycloak, Kong, OpenBao, Temporal,
LiteLLM và Prometheus là hạ tầng dùng chung. Kafka là đích của outbox; Langfuse và ClickHouse (chỉ phục vụ
Langfuse) là kho trace đích. Chúng ở lại dù chưa mã nào gửi tới ([D20](DECISIONS.md)). Một bản cài có thể tắt
chúng bằng `enable_kafka`, `enable_langfuse`; volume và Secret được giữ. MongoDB, Neo4j, Grafana, Jaeger không
còn; không thêm lại. Revision Alembic cũ chỉ xoá theo kế hoạch migration riêng, sau backup và khi baseline V3
đã nghiệm thu.

## 13. Kế hoạch bỏ script

`CLAUDE.md` §5: không thêm `.sh` mới để điều phối. Còn 15 file `.sh` được theo dõi, 1 573 dòng.

| Script | Dòng | Làm gì | Kế hoạch |
| --- | ---: | --- | --- |
| `deploy/docker/kong/kong-setup.sh` | 349 | Service, route, consumer, plugin JWT/ACL của Kong qua Admin API; chạy trong Job `setup` | decK: `kong.yaml` commit, `deck sync` từ Job |
| `deploy/k8s/create-secrets.sh` | 268 | Secret theo workload từ `secrets.env`; Ansible gọi | task `kubernetes.core.k8s` của Ansible, rồi External Secrets đọc OpenBao |
| `deploy/docker/keycloak/setup-audience-mappers.sh` | 223 | Audience mapper cho client của realm | gộp vào `realm-export.json` |
| `deploy/docker/certs/gen-certs.sh` | 101 | CA và chứng chỉ mTLS cho dev | giữ: chỉ dev |
| `deploy/k8s/bootstrap-openbao.sh` | 92 | Init, unseal OpenBao cho `dev/up.sh` | role `k8s_openbao` đã làm khi deploy; giữ làm bootstrap tay |
| `deploy/k8s/switch-gpu-containers-to-host-network.sh` | 84 | Chạy container vLLM/TEI `--gpus all` | manifest: GPU Operator + Deployment ghim tag |
| `deploy/k8s/gen-secrets-env.sh` | 84 | Sinh `secrets.env` cho `dev/up.sh` | như `create-secrets.sh` |
| `deploy/k8s/create-configmaps.sh` | 69 | ConfigMap từ `deploy/docker/**` và seed `tests/e2e/` | `configMapGenerator` của Kustomize |
| `deploy/k8s/fix-docker-userland-proxy.sh` | 60 | Sửa một lần daemon Docker của host | task Ansible + RUNBOOK, rồi xoá |
| `deploy/k8s/build-push-images.sh` | 56 | Build, push image | `deploy.yml` đã build; giữ làm đường tay tới khi CI build image |
| `deploy/k8s/ops/disk-alert.sh` | 51 | Cron kiểm `/data`, ghi syslog | xoá khi có luật cảnh báo đĩa của Prometheus |
| `deploy/k8s/dev/up.sh` | 50 | Dựng dev lần đầu | gộp vào `make deploy`, rồi xoá |
| `deploy/k8s/fix-pod-to-host-docker-networking.sh` | 42 | Sửa một lần mạng pod → Docker của host | như `fix-docker-userland-proxy.sh` |
| `deploy/k8s/ops/backup-registry.sh` | 26 | Cron backup registry | giữ tới khi có replication của registry |
| `deploy/k8s/gen-kafka-jaas-secret.sh` | 18 | Secret JAAS của Kafka | `deploy.yml` đã tạo; gộp vào đường secret |

Thứ tự: (1) GPU sang manifest, vì đây là cách chạy model duy nhất chưa được khai báo; (2) `kong-setup.sh`
sang decK; (3) bộ ba secret sang External Secrets; (4) xoá các `fix-*.sh` và `disk-alert.sh` khi phần thay đã
chạy.

## 14. Rủi ro

### 14.1 Phần đúng phải giữ

Không "cải tiến" những phần này khi việc không đòi:

- Ranh giới §2 và outbox §4.
- Semantic compiler (`worker_agent/semantic/compiler.py`): an toàn fan và chasm, additivity, năm tài chính,
  `compare_to`, tỷ trọng, luỹ kế; đối chiếu với SQL tay trên DS-AW
  (`tests/integration/worker_agent/test_adventureworks_reconciliation.py`).
- Quyền trước khi sinh, `libs/sql_guard` chỉ SELECT, `query/executor.py` READ ONLY + `statement_timeout` +
  giới hạn 10 000 dòng; chỉ mở rộng, không nới.
- Sandbox là pod `python-sandbox` ([D23](DECISIONS.md)).
- Kỷ luật eval ([evaluation](design/evaluation.md) §1) và bộ sinh CSDL ([database](design/database.md) §1).

### 14.2 Phần tốn công bảo trì

| Phần | Vì sao |
| --- | --- |
| Semantic compiler tự viết | mỗi dialect mới là công sức riêng |
| Gói ngôn ngữ regex `understand/packs/{vi,en}.py` và prompt tiếng Việt viết cứng trong `agentic/prompts.py` | thêm ngôn ngữ là sửa mã |
| `AGENT_PYTHON_SANDBOX=local` | đường chạy code trong tiến trình vẫn còn bên cạnh pod |
| Bộ sinh DDL/ORM từ tab 3/3b của thiết kế hệ thống | DDL sinh và migration viết tay có thể lệch nhau; routines viết tay phải đi cùng |
| Model của Docling trong image worker-document | image lớn, phải ghim phiên bản model |
| Hai bộ manifest `dev/` và `production/` chép tay | mỗi đổi phải sửa hai nơi |
| Mọi khối và kho một bản | Postgres, MinIO, Qdrant, OpenBao không có bản dự phòng; backup và restore drill ở RUNBOOK §9a |

# Operations Runbook — GTEL Data Agent

How to run, check and fix the Data Agent stack on the dev server. Start here.

| For | Read |
| --- | --- |
| How the deploy pipeline works, its flags, secrets, server-only state | [`deploy/rollout/README.md`](../deploy/rollout/README.md) |
| Manifest design: namespaces, ports, network policy, dev vs production | [`deploy/k8s/README.md`](../deploy/k8s/README.md) |
| Security posture | [`SECURITY.md`](./SECURITY.md) |

---

## 1. Where things are

| | |
| --- | --- |
| Dev server | `ndip`, `10.10.55.101`, single-node k3s |
| Deploy checkout | `/home/ndip/Data-Agent` — deploy from here, and only from here |
| Deploy command | `cd deploy/rollout && ansible-playbook deploy.yml` |
| Manifests applied | `deploy/k8s/dev/` |
| Image registry | `localhost:5000` (Docker container `registry` on the server) |
| Namespaces | `dataagent-database` (stores), `dataagent-service` (everything else) |
| LLM / embed / rerank | GPU services on `10.10.55.101`: vLLM main `:8001` (Qwen3.6-35B-A3B-AWQ since 11/12/2026, Qwen3-14B before; `make vllm-main`, §11), TEI embed `:8003`, TEI rerank `:8004` |
| Server-only secrets | `deploy/rollout/inventories/k8s-local/.secrets/`, `deploy/k8s/dev/{secrets.env,.openbao-keys.json,.openbao-env.yml}` — git-ignored, back them up |

## 2. URLs and logins

Every dev Service is a NodePort with `nodePort = port + 22000`. Open them from
any machine on the `10.10.55.x` network; no port-forwarding is needed.

| Service | URL |
| --- | --- |
| **Frontend** | http://10.10.55.101:30280 |
| Kong proxy — all API traffic | http://10.10.55.101:30100 |
| Keycloak (realm `aeroflow`) | http://10.10.55.101:30110 |
| Langfuse | http://10.10.55.101:30420 |
| Prometheus | http://10.10.55.101:30400 |
| Temporal UI: schedules and their workflows (namespace `dataagent`; dev only, production is port-forward) | http://10.10.55.101:30381 |
| LiteLLM (cluster-only: its management routes stay off the LAN) | `kubectl -n dataagent-service port-forward svc/litellm 30500:8500`, then http://localhost:30500 |
| MinIO console | http://10.10.55.101:30361 |
| Mailpit: the mail the channel gateway sends (kept, never delivered; cluster-only) | `kubectl -n dataagent-service port-forward svc/mailpit 8025:8025`, then http://localhost:8025 |
| Kong admin (dev only — never expose beyond the LAN) | http://10.10.55.101:30101 |

The full port table is in [`deploy/k8s/README.md`](../deploy/k8s/README.md#ports).

**App users** (realm `aeroflow`, all in tenant `a0000000-0000-0000-0000-000000000001`):
`helios-admin`, `helios-engineer`, `helios-viewer`, `platform-admin`,
`ai-engineer`, `executive-viewer`. Their passwords are set by the `setup` Job
from the `set_password` lines in
[`deploy/docker/kong/kong-setup.sh`](../deploy/docker/kong/kong-setup.sh).

**Admin consoles**: passwords come from the vault. Read them from the cluster:

```bash
kubectl -n dataagent-service get secret keycloak-secrets \
  -o jsonpath='{.data.KEYCLOAK_ADMIN_PASSWORD}' | base64 -d; echo   # Keycloak user: admin
```

### A production install (GEN-04 to GEN-06)

The production manifests carry no demo data and no address of the pilot: an inventory with
`k8s_env: production` sets the organisation (below), `seed_demo: false`, and the addresses
`llm_main_base_url`, `llm_fast_base_url`, `embedding_base_url` (each `http://<host>:<port>/v1`),
`document_embed_url`, `document_rerank_url` (the TEI services, `http://<host>:8003`, `:8004`),
`gpu_egress_cidr` (`<host>/32`) and `frontend_origins` (a list such as `["https://app.example.vn"]`).
Preflight stops on a missing one. The frontend is the built app (`frontend/Dockerfile`); its URLs and
realm come from `frontend-env` and `frontend-secrets` at pod start (`/runtime/config.js`), so one
image serves every install. With `seed_demo: false` db-init applies the grants only, `minio-init`
uploads no document and the realm imports no demo user; turning it off on an install that had it
stops loading demo data but does not delete what is already there.

### The organisation (GEN-07)

Every deploy makes sure the install has its organisation, its default roles and a first admin
(`deploy/rollout/roles/k8s_org`). An inventory other than k8s-local sets, with no default for any of
them: `org_id` (the uuid users carry as Keycloak's `tenant_id`), `org_code`, `org_name`, `org_locale`
(e.g. `vi-VN`), `org_time_zone` (e.g. `Asia/Ho_Chi_Minh`), `org_currency` (e.g. `VND`, kept in
`org.organization.settings`), `org_admin_username`, `org_admin_email`, and in the vault
`vault_org_admin_password`, the admin's temporary password, changed at first login.

| Role | Who | Capabilities |
| --- | --- | --- |
| AC01 | Người dùng nghiệp vụ | ask (an agent is seated with it) |
| AC02 | Lãnh đạo | ask (exec_vault removed with the executive vault, 13/12/2026) |
| AC03 | Người phụ trách dữ liệu | ask, view_detail, steward, approve |
| AC04 | Kỹ sư dữ liệu | ask, view_detail, upload, prepare_data, admin_data, writeback |
| AC05 | Quản trị hệ thống | admin |
| AC06 | Tuân thủ và pháp chế | compliance, audit_read |
| AC08 | Chuyên viên phân tích | ask, view_detail, upload, prepare_data, run_agent, create_skill |
| AC09 | Người dựng agent | ask, run_agent, create_agent, create_skill |
| AC10 | Kiểm toán nội bộ | audit_read |

The first admin gets AC05 only. Give AC06 to someone else (Quản trị › Người dùng): compliance is the
second approver of what an admin enables. A role an administrator changed is not reset by a later
deploy. Organisation users need `tenant_id` set to `org_id` in Keycloak; the realm keeps that
attribute, editable by admins only.

The organisation self-approval switch is at **Quản trị › Người dùng và vai trò**. Only an
organisation admin, in their own session (not an agent acting for them), can change it; turning it
on asks for confirmation. Each change is an `audit.audit_log` row with action
`organization.updated`, object `organization`, and `before`/`after` `{"allow_self_approval": …}`.

Every approval someone gives their own work while the switch is on is one row with action
`self_approval`; `after->>'step'` says which step it was:

```sql
-- in the audit database (dataagent_audit)
SELECT occurred_at, actor_id, after->>'step' AS step, object_kind, object_id
FROM audit.audit_log
WHERE org_id = :org AND action = 'self_approval'
ORDER BY seq;
```

| Step | What the person approved of their own |
| --- | --- |
| `proposal.review`, `proposal.accept_edit`, `proposal.second_step` | a proposal they made, an edit they wrote, or the second step after their own first |
| `hitl.approve`, `hitl.chain_step`, `hitl.excluded_approver` | an open request they raised, a second step of a chain they already decided, a request whose module named them as not to decide it |
| `dataset_version.certify` | a dataset version they created |
| `knowledge_page.certify` | a knowledge page version they wrote or reviewed |
| `data_product.owner`, `data_product.steward`, `data_product.publish` | naming themselves owner of a product they create, holding owner and steward at once, publishing a P06 product they drafted |
| `data_product.owner.proposed`, `data_product.steward.proposed` | the same, in a change of an active product that waits for review |
| `data_product.activate` | accepting the activation of a product they created, whoever submitted it |
| `example.confirm` | confirming an example they created or whose SQL they last changed |
| `policy.activate` | switching on a policy they wrote |
| `forecast_model.decide`, `formula_value.certify` | a forecast model version or a formula value they made |
| `period_number.approve.proposed` | a manual period number they filed |
| `access_request.decide` | their own access request |
| `model_provider.enable`, `model_provider.approve` | both halves of switching a model provider on |
| `crawl_source.legal_review` | the legal review of a crawl source they own |
| `session_report.approve` | a session report they wrote |

A row means the waiver was used. It is written to the audit database before the approval itself
commits, so in rare cases (the approval failed after the audit write) a row stands for an approval
that did not happen: check the object before acting on it.

## 3. Deploy a change

1. Commit on your branch. **Uncommitted edits are not deployed** (the pipeline
   diffs commits), and the run still reports success.
2. Run the pipeline from the deploy checkout:
   ```bash
   cd /home/ndip/Data-Agent/deploy/rollout
   ansible-playbook deploy.yml
   ```
3. Read the report near the top — `changed: N file(s)`, `secrets: … configmaps: …`,
   then `k8s_plan : Report the plan` (each image and Job with the path that
   triggered it) — to confirm it picked up what you expected. To see that
   before deploying: `ansible-playbook plan.yml` (builds nothing, no cluster).
   Images build 6 at a time; an image that comes out identical is not pushed
   and nothing running it restarts. Build logs: `/data/logs/dataagent-deploy/k8s-local/`.

| Change | Extra flags |
| --- | --- |
| Code in `backend/services/<svc>/` or `frontend/` | none — that image is rebuilt and its workload restarted. A `backend/services/` change also rebuilds `api`, `worker-agent` and `migrate` (their Dockerfiles copy all of `backend/services/`) |
| `backend/libs/` | none — every image that copies `backend/libs` rebuilds (11 of 19) — check disk first (§9) |
| `pyproject.toml`, `requirements-test.txt` | none — no image copies them, so nothing rebuilds |
| New Alembic revision | `-e apply_jobs=true` (reruns `migrate`, then `db-init` for the grants) |
| A Job manifest under `deploy/k8s/dev/job/`, a seed file, `deploy/docker/sql/` | `-e apply_jobs=true` (reruns only the Jobs that read it; `-e jobs_force=true` reruns all) |
| `deploy/docker/kong/kong-setup.sh`, Keycloak scripts or realm | nothing: the setup Job reruns when they change (`setup_inputs`) |
| A value in the vault | `-e secrets_changed=true` (§7) |
| Only one image, skip the rest | `-e images_only=worker-agent` |

The dev frontend runs the Vite dev server inside its pod (image from
`frontend/Dockerfile.dev`). The source is baked into the image, so a frontend
change still needs a rebuild, and `VITE_*` values are read when the pod starts.

## 4. Check the stack

```bash
kubectl get pods -A | grep -vE 'Running|Completed'     # anything not healthy
kubectl -n dataagent-service get jobs                  # every Job Complete
```

End-to-end, the way a browser goes (Keycloak → token → Kong → service):

```bash
KC=http://10.10.55.101:30110; API=http://10.10.55.101:30100
read -rsp 'platform-admin password: ' PW; echo
TOKEN=$(curl -s -X POST "$KC/realms/aeroflow/protocol/openid-connect/token" \
  -d grant_type=password -d client_id=aeroflow-frontend -d scope=openid \
  --data-urlencode username=platform-admin --data-urlencode "password=$PW" \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["access_token"])')
curl -s -o /dev/null -w 'frontend %{http_code}\n' http://10.10.55.101:30280/
curl -s -H "Authorization: Bearer $TOKEN" "$API/api/agents" | python3 -m json.tool | head -20
```

Expected: frontend `200`, and `/api/agents` lists `e2e-sql-agent` and
`Default Agent` when demo data is loaded.

Issuer check — both lines must print `http://10.10.55.101:30110/realms/aeroflow`:

```bash
curl -s "$KC/realms/aeroflow/.well-known/openid-configuration" \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["issuer"])'
curl -s "http://10.10.55.101:30101/plugins?size=1000" \
  | python3 -c 'import sys,json; print({p["config"]["issuer"] for p in json.load(sys.stdin)["data"] if p["name"]=="aeroflow-jwks"})'
```

**Agent turn routes.** `worker-agent` consumes `question.received` from the V3
outbox; every request goes through Kong (`$API`) with `Authorization: Bearer
$TOKEN` and `X-Data-Space`. Kong clears and re-injects identity headers from the
token, so sending your own identity headers is pointless.

| Method + path | Purpose |
| --- | --- |
| `POST /v1/questions` | records a question and returns `202` with `question_id`, `conversation_id` and `stream_url` |
| `GET /v1/questions/{id}` | polls the durable question state: `answered`, `clarifying`, `refused` or `failed` |
| `GET /v1/questions/{id}/stream` | SSE progress and terminal `done` event; reconnect with `Last-Event-ID` |
| `GET /v1/answers/{id}` | reads the answer, figures, trust label and provenance after `done` |

`make bench-e2e` breaks one real turn down per stage (`model/bench/e2e.py`).

**Which engine answers** (`backend/services/worker_agent/turn_mode.py`, decided 25/11/2026): the agent
(`agentic/engine.py`), for every question, an edited plan (UC-01-03, answered from its chips) and an
agent version's eval run (held to its `data_scope` by the tools). There is no rule path to roll back
to and no `ASK_ENGINE` setting since wave 2; a model that is down is a refusal with
`TOOL_UNAVAILABLE` and retry, never a rule answer. Every turn is counted in
`dataagent_ask_route_total{path,reason}` on worker-agent's `/metrics` (`reason`: `AGENT`, `DEEP`,
`INVESTIGATION`, `EDITED`, `SCOPED`, `FORBIDDEN`, `GONE`). The api adds the asker's
`audience` to `question.received` (AE-03): `executive` when they only ask, `analyst` when they also
read the detail, steward the data or build agents; it sets how often the agent may ask back.

**Query result cache.** `worker-agent` reuses a query result for `QUERY_CACHE_TTL_S` seconds
(default 600; `0` turns it off) when the Data Space, the source, the executed SQL (after row
policies and scopes), the column and mask policies applied (and none of them changed since) and the
as-of date are the same
(`backend/services/worker_agent/query/executor.py`). A reused run is still a `query.query_run` row
of its own, with `result_ref = 'query_run:<id of the run it reused>'` and its own copy of the
rows. Tile refreshes, receipt replays, period closes, pipelines and the internal workspace always
read the source. To see
how often answers are served from the cache:

```sql
SELECT count(*) FILTER (WHERE result_ref LIKE 'query_run:%') AS reused, count(*) AS runs
FROM query.query_run WHERE started_at > now() - interval '1 day';
```

**Provider boundary.** Data access behind a question is selected through the worker-agent provider
registry (`services/worker_agent/providers/`). The built-in `relational` provider is the only
provider currently enabled for AdventureWorks and delegates to the existing scoped
`query/executor.py` path. Provider results use the shared v1 envelope so future sources can be
added without changing question/SSE response shapes; the envelope keeps query-run provenance,
trust, warnings, truncation, and JSON-safe values.

### Metrics (PL-05)

Prometheus (`prometheus` in `dataagent-service`, port 8400) scrapes the api's `/metrics` (port
8290, outside /v1, so not through Kong) and each worker's (worker-agent 8291, worker-ingest 8292,
worker-document 8293) every 5 s; `deploy/docker/monitoring/rules.yml` records the numbers below once
a minute. `kubectl -n dataagent-service port-forward deploy/prometheus 8400` and open
http://localhost:8400:

| Query | What |
| --- | --- |
| `dataagent:question_seconds:p50_5m`, `…:p95_5m` | the time of a question: worker-agent's `question.received`, from claim to answer (the poll wait aside) |
| `dataagent:http_request_seconds:p95_5m` | the api's p95 per route template |
| `dataagent:http_5xx:ratio_5m` | the api's share of 5xx |
| `dataagent:events_error:ratio_5m` | the share of outbox events a handler failed, per worker and type |
| `time() - dataagent_worker_last_poll_timestamp_seconds` | seconds since a worker last finished a pass: a growing value is a stuck loop |
| `rate(dataagent_ingest_rows_total{outcome="dlq"}[1h])` vs `…{outcome="written"}` | DF-14: rows ingest runs set aside in the DLQ against those they wrote (`job_run.rows_written` is read minus DLQ) |
| `histogram_quantile(0.95, sum by (le, mode) (rate(dataagent_ingest_run_seconds_bucket[1h])))` | how long ingest runs take, per mode; `status="failed"` counts the failed ones |
| `sum by (code, severity) (increase(dataagent_chart_check_issues_total[1d]))` | AL-03: what the chart validator found in placed charts; `severity="block"` charts were shown as tables (`CHART_CHECK=off` on worker-agent turns it off) |
| `sum by (tool, outcome) (increase(dataagent_agent_tool_runs_total[1d]))`, `histogram_quantile(0.95, sum by (le, tool) (rate(dataagent_agent_tool_seconds_bucket[1h])))` | AL-15: runs of each agent tool in a turn (`insights`, `analyze`, `query_metric`, …) by outcome, `ok` or the failure (`arguments`, `transient`, `unavailable`, `forbidden`, `logic`), and their p95; a step's trace detail names its `tool` too |
| `sum by (mode, outcome) (increase(dataagent_compute_runs_total[1d]))` | AL-15: the analyze tool's Python by sandbox mode (`off`, `local`, `service`): `ok`, `refused` (CONTRACT_MISMATCH before the run), `rejected`, `error`, `contract_mismatch` (after the run), `off`; `dataagent_compute_seconds` times the sandbox |
| `increase(dataagent_causal_sentences_dropped_total[1d])` | AL-08/AL-15: sentences that worded a cause, dropped from answers before they were stored |

Labels are route templates, event types and outcomes, never an id (`libs/metrics`).

## 5. Demo data

With `seed_demo: true` (the dev inventory's setting) the `db-init` Job loads:

| Source | What |
| --- | --- |
| `deploy/docker/sql/v3-demo-seed.sql` | V3 demo organisation directory: `helios-engineer` (Data Engineer role) and `helios-viewer` (Viewer role: `ask` + `view_aggregate`, for the screen-audit harness). It opens no Data Space: the former `DS-DEMO` and the synthetic pilot `DS-BH` are archived on a cluster that still has them (their rows stay, hidden), DS-DEMO's membership is removed and the pilot's `workspace.pilot_*` tables are dropped. AdventureWorks is the only test data |
| `deploy/docker/sql/v3-adventureworks-seed.sql` | `DS-AW` "AdventureWorks": the Data Space the product is tested on and its PostgreSQL source, the database `adventureworks_dw` read as `app_user` (OpenBao `demo-postgres`). Members: engineer, admin, and viewer (narrow capabilities). The data itself is loaded by `make adventureworks` (below); the schema scan, the semantic model (`deploy/docker/semantic/ds-aw.yaml` through `make semantic-import`) and the reviews are left to the product. It also registers two untrained forecast definitions (no version): company `DOANH_THU`, monthly, and the same metric scoped to product category Bikes (`nhom_hang` = `Bikes`) |
| `deploy/docker/sql/v3-tlc-seed.sql` | `DS-TLC` "NYC Taxi": the real dataset of the evaluation (EV-01) and its PostgreSQL source, the database `tlc_trips` read as `app_user`. Same members as DS-AW. The data is loaded by `make tlc` (below); scan, semantic model (`deploy/docker/semantic/ds-tlc.yaml`) and reviews are left to the product |
| `deploy/docker/sql/v3-adventureworks-context.sql` | `DS-AW`: 28 verified queries (R1-08) and the eval set "Câu hỏi AdventureWorks" (R1-12, the 61 cases of `deploy/docker/eval/ds-aw-cases.yaml`, blind sheet `docs/eval/ds-aw-blind-sheet.md`). Seeded before the scan: a verified query's tables resolve to the scanned datasets when it runs |
| `deploy/docker/sql/v3-adventureworks-documents.sql` | `DS-AW`'s documents, two collections: Vietnamese business documents of the fictional Adventure Works Cycles (metric definitions and the decision that replaces them, promotions with the dates of `dim_promotion`, budget policy, call-centre procedure, a final and a contradicting preliminary quarterly report, a letter carrying a prompt injection) and the eight genuine AdventureWorks product manuals with an English return policy. The files are `deploy/docker/adventureworks-docs/`, put in `da-raw-docs` by `minio-init`; pages and chunks are generated with worker-document's own extractor and chunker by `make adventureworks-documents` (a stale seed fails the worker-document unit suite). `model/eval/cases/retrieval.jsonl` is scored over them (`make eval-retrieval`) |
| `deploy/docker/sql/v3-agent-seed.sql` | `DS-AW`: four agents (biên gộp Internet, doanh thu theo kênh, tồn kho, điều phối), their runs (running, waiting for a person, failed, succeeded, one lead run with two delegated ones), a rolling deployment, one skill waiting for review and one suggestion; the figures in their narratives are AdventureWorksDW's. Re-applied, the runs move back into the last day so the operations screen stays populated. Read by `tests/integration/test_agent_screens_e2e.py` |
| `deploy/docker/sql/v3-screen-audit-seed.sql` | `DS-AW`: sparse rows so screen-audit / empty rails open (open proposals & HITL requests, glossary, knowledge page, period close, crawl source, pipeline, optional mart/product/monitor when a dataset or active metric exists, report digest + notification, access request, extraction schema, quality rule). Applied after the agent seed |
| `k8s_openbao` role | OpenBao secret `secret/tenants/<tenant>/demo-postgres`, the demo PostgreSQL source's login |

**AdventureWorksDW** (Microsoft's sample warehouse of a bicycle maker, MIT) is the test dataset. `make adventureworks` fetches it at the commit pinned in `tests/e2e/adventureworks/sources.json` (sha256-checked, cached in `~/.cache/dataagent/adventureworks`), converts the SQL Server script to PostgreSQL (snake_case names) and reloads the database `adventureworks_dw` of the cluster in one transaction, granting `app_user` SELECT only. Then scan the DS-AW source and import its model:

```bash
make adventureworks
make semantic-import SEMANTIC_ORG=a0000000-0000-0000-0000-000000000001 SEMANTIC_SPACE=DS-AW \
     SEMANTIC_AS=helios-engineer SEMANTIC_FILE=deploy/docker/semantic/ds-aw.yaml SEMANTIC_APPLY=1
```

**NYC TLC trip records** (City of New York, nyc.gov terms of use: internal evaluation only, not redistributed) are the real dataset. `make tlc` fetches snapshot `TLC-2024Q1` pinned in `tests/e2e/tlc/sources.json` (yellow trips January–March 2024, green January–March 2023 and 2024, the zone table and the data dictionaries; ~170 MB, cached in `~/.cache/dataagent/tlc`) and reloads the database `tlc_trips` in one transaction (~9.7 million trips, about a minute), as published: the bad rows stay, they are what the quality checks and the eval are about. Then scan the DS-TLC source and import its model:

```bash
make tlc
make semantic-import SEMANTIC_ORG=a0000000-0000-0000-0000-000000000001 SEMANTIC_SPACE=DS-TLC \
     SEMANTIC_AS=helios-engineer SEMANTIC_FILE=deploy/docker/semantic/ds-tlc.yaml SEMANTIC_APPLY=1
```

Everything is idempotent. Beyond the DS-AW documents above, knowledge-base **documents** are not seeded; upload them through the UI (the files of `deploy/docker/adventureworks-docs/` are also the upload tests' inputs: html, docx, eml, pdf).

Check it:

```bash
kubectl -n dataagent-database exec postgres-0 -- psql -U admin -d dataagent \
  -Atc "select code, status from org.data_space order by code"
kubectl -n dataagent-database exec postgres-0 -- psql -U admin -d adventureworks_dw \
  -Atc "select 'fact_internet_sales', count(*) from fact_internet_sales"
```

**Reseed** without a full pipeline run (after `create-configmaps.sh` if a seed file changed):

```bash
bash deploy/k8s/create-configmaps.sh        # only if a seed file changed
kubectl -n dataagent-service delete job db-init --ignore-not-found
kubectl apply -f deploy/k8s/dev/job/db-init.yaml
kubectl -n dataagent-service wait --for=condition=complete job/db-init --timeout=10m
kubectl -n dataagent-service logs job/db-init --all-containers --tail=30
```

The OpenBao demo password is written by the pipeline, not the Job: if the vault
was reset, run `ansible-playbook deploy.yml` once.

## 6. Change the public URL

Needed when the server's IP or hostname changes, or when putting an ingress in front.

1. Edit `public_api_url`, `keycloak_public_url`, `langfuse_public_url` in
   `deploy/rollout/inventories/k8s-local/group_vars/all/main.yml`.
2. Add the new frontend origin where it is hard-coded:
   - Kong CORS: the `origins` lists in `deploy/docker/kong/kong-setup.sh`.
   - Keycloak client `aeroflow-frontend` redirect URIs and web origins:
     `deploy/docker/keycloak/realm-export.json` is imported only into a fresh
     realm, so on the running stack also add them in the Keycloak admin console
     (Clients → `aeroflow-frontend`).
3. Commit, then run:
   ```bash
   ansible-playbook deploy.yml -e apply_setup=true
   ```
   The `group_vars` change reapplies the Secrets and restarts the Deployments
   that read one that changed (new `KC_HOSTNAME_URL`, `VITE_*`, `NEXTAUTH_URL`); `apply_setup` updates Kong's
   JWT issuer and CORS.
4. Check with §4. Everyone has to log in again: existing tokens carry the old issuer.

### Subdomain theo app

Mỗi app của frontend (agents, data, analyst, admin) chạy trên subdomain riêng; gốc của domain là trang chọn app.

1. Trong inventory đặt `app_domain` (ví dụ `data-agent.example.com`), `ingress_class` và `tls_cluster_issuer` (ClusterIssuer của cert-manager). `frontend_origins`, `public_api_url`, `keycloak_public_url` tự suy ra từ `app_domain` nếu inventory không đặt (CORS của Kong và redirect URI của Keycloak lấy theo `frontend_origins`). Bản Argo: sửa các patch ví dụ trong `deploy/k8s/overlays/production/kustomization.yaml` (`frontend-env`, Ingress `data-agent`).
2. DNS: bảy bản ghi trỏ về ingress controller: `<domain>`, `agents.`, `data.`, `analyst.`, `admin.`, `api.`, `auth.`. Chứng chỉ `data-agent-tls` do cert-manager cấp cho cả bảy host.
2b. `make deploy` (Ansible, bước "Apply the ingress") áp `ingress.yaml` khi môi trường là production và `app_domain` đã đặt; bản Argo có sẵn Ingress trong overlay.
2c. Khi đó Service `keycloak` là ClusterIP (không còn NodePort `30110`): trình duyệt chỉ tới Keycloak qua `auth.<domain>` với `/realms/aeroflow` và `/resources`. Admin console: `kubectl -n dataagent-service port-forward svc/keycloak 8110:8110` rồi mở `http://localhost:8110/admin/`.
3. Không đặt `app_domain` (k8s-local) thì frontend giữ chế độ tiền tố đường dẫn như cũ.

## 7. Secrets

- Passwords live in the ansible-vault file
  `deploy/rollout/inventories/k8s-local/.secrets/vault.yml`:
  `ansible-vault edit deploy/rollout/inventories/k8s-local/.secrets/vault.yml`
  (from `deploy/rollout/`, the vault password is picked up automatically).
- The vault is outside git, so apply an edit with
  `ansible-playbook deploy.yml -e secrets_changed=true`.
- **Do not change** the Postgres admin, Keycloak admin, MinIO or
  ClickHouse passwords on a running stack: those stores only take the password
  when their storage is first created.
- Never run `deploy/k8s/create-secrets.sh` by hand from an env file you haven't
  compared with the cluster. It overwrites every Secret.

Details and the full flow: [`deploy/rollout/README.md` → Secrets](../deploy/rollout/README.md#secrets).

## 8. OpenBao

OpenBao holds warehouse and connector passwords. It **seals itself whenever its
pod restarts** (node reboot, eviction). While sealed, `api`, `worker-agent` and
the crawler cannot read secrets: source calls fail to authenticate and the logs show
`failed to read secret … from vault`.

```bash
kubectl -n dataagent-database exec statefulset/openbao -- bao status   # Sealed: true?
```

Unseal by running the pipeline once (any normal run unseals):

```bash
cd /home/ndip/Data-Agent/deploy/rollout && ansible-playbook deploy.yml
```

or by hand:

```bash
KEY=$(python3 -c 'import json; d=json.load(open("deploy/k8s/dev/.openbao-keys.json")); print((d.get("unseal_keys_b64") or d["keys_base64"])[0])')
kubectl -n dataagent-database exec statefulset/openbao -- bao operator unseal "$KEY"
```

Back up `deploy/k8s/dev/.openbao-keys.json` somewhere off the server. Without
it the vault can never be unsealed again.

## 9. Disk

Since 2026-09-27 all heavy state lives on the 1 TB data disk (`/dev/sdb1` on
`/data`), bind-mounted back onto the original paths so PVs, the registry
container and scripts are unchanged (entries in `/etc/fstab`):

| Path | Backed by | Holds |
| --- | --- | --- |
| `/var/lib/rancher` | `/data/rancher` | k3s images + every local-path PV |
| `/var/lib/kubelet` | `/data/kubelet` | pod emptyDirs |
| `/var/lib/containerd` | `/data/containerd` | Docker images (Docker 29 uses the containerd image store) |
| `/var/lib/docker` | `/data/docker` | Docker container state |
| `/home/ndip/data-agent-registry` | `/data/registry` | the `localhost:5000` registry |

systemd drop-ins (`/etc/systemd/system/{k3s,docker,containerd}.service.d/data-disk.conf`)
keep those services from starting if `/data` did not mount. `/` now only holds
the OS and home directories.

PVC sizes are not enforced by `local-path-provisioner`, so `/data` is the
limit that matters. kubelet starts garbage-collecting images at **85 %**
and evicts pods at **95 %**. On 2026-09-11 image rebuilds pushed `/` to 99 %,
the whole stack was evicted twice, and the evictions deleted the images the
pods needed to come back.

```bash
df -h / /data
docker system df
du -sh /data/registry-backups
```

- Before `deploy_full=true` (rebuilds every image) or a `backend/libs` change
  (rebuilds the 11 images that copy it), make sure usage is under ~70 %.
- Reclaim space with `docker image prune` (dangling images). Don't delete
  `localhost:5000/dataagent/*` images unless they are in the registry.
- Host cron scripts in `deploy/k8s/ops/`: `disk-alert.sh` (alerts above 80 %,
  `journalctl -t disk-alert`) and `backup-registry.sh` (daily registry backup).
  Install lines are in each script's header.

## 9a. Backups (PL-04)

Two CronJobs in `dataagent-service`, applied by the deploy (`k8s_setup`, `apply_maintenance_jobs`):

| Job | When | What | Where |
| --- | --- | --- | --- |
| `postgres-backup` | every 6 h at :00 | `pg_dump` of each database in `BACKUP_DATABASES` (`dataagent` with the `keycloak` schema, `dataagent_audit`, `temporal`, `temporal_visibility`, `litellm`; production adds `langfuse`), each checked for the completion marker, plus the roles without their passwords (`pg_dumpall --globals-only`) | PVC `postgres-backups`: `dumps/dump_<db>_<ts>.sql.gz`, `dumps/roles_<ts>.sql.gz`, 7 days |
| `store-backup` | every 6 h at :30 | MinIO: every bucket mirrored without `--remove`, so an object deleted in MinIO keeps its last copy; Qdrant: a snapshot of each collection, checked against the sha256 Qdrant gives (its size when it gives none), then removed from Qdrant | PVC `store-backups`: `minio/<bucket>/…`, `qdrant/<ts>/<collection>.snapshot`, 7 days |

Each waits up to 10 minutes for its stores, so a run that starts during a restart or a deploy
takes its backup late instead of failing. A database or collection that fails fails the run
(`kubectl -n dataagent-service get jobs`) and keeps the earlier files. The demo warehouses
`adventureworks_dw` and `tlc_trips` are not backed up: `make adventureworks` and `make tlc` reload
them from their pinned sources.

Not covered yet: **OpenBao**. Its `file` storage has no snapshot API; the raft migration (also
needed before OpenBao 2.7, which dropped `file`) comes first. Its unseal keys live outside the
cluster (`.openbao-keys.json` beside the deploy's `secrets.env`): keep a copy of that file.
**Alerting** on a failed run is not wired either (no kube-state-metrics); check the Jobs.

Run one now: `kubectl -n dataagent-service create job --from=cronjob/<name> <name>-manual`.

**Restore drill**: `make restore-drill` restores the latest backups into throwaway pods (label
`app=restore-drill`, one at a time) and compares them with the live stores; nothing live is
written. 17/11/2026 on the dev cluster: 68.8 s in all. Postgres 13.5 s, every live table present,
`dataagent` (365 tables, 72 561 rows) and `dataagent_audit` equal row for row. Temporal's and
LiteLLM's busy tables differed by a row or two, written after the dump. MinIO 44.8 s, every
bucket's objects equal. Qdrant's three collections restored (all three are empty, live too). A
drill that overwrites the live cluster is the next step, deliberately by hand.

Restore:

- **A database**: the suspended `postgres-restore` Job (`DUMP_FILE`, `TARGET_DB`) verifies the dump
  before it drops anything; see `deploy/k8s/README.md`. On a new server load `roles_<ts>` first.
  Then run the `migrate` Job before scaling the writers up.
- **MinIO**: from a pod that mounts `store-backups`, `mc mirror /backups/minio/<bucket> store/<bucket>`.
- **Qdrant**: upload a snapshot,
  `curl -X POST "$QDRANT/collections/<name>/snapshots/upload?priority=snapshot" -F snapshot=@<file>`.

### Monthly partitions

The month-partitioned tables (`audit.audit_log`, `query.query_run`, `agent.agent_step`,
`notify.notification`, `governance.model_usage`, `governance.model_route_decision`,
`integration.webhook_delivery`, `integration.usage_counter`) get their partitions from the CronJob
`partition-maintenance`. It runs daily at 03:15 UTC and calls `public.da_ensure_month_partitions(3)`
in `dataagent` and `dataagent_audit` as `svc_partition_maint` (a login that may call that function
and nothing else), so the current month and the next three exist; its log names
how many it created. A row whose month had no partition sits in `<table>_default`, and the next run
moves it into its month if that month is this one or later (the chain of `audit_log` is kept).
`SELECT count(*) FROM <schema>.<table>_default WHERE <time column> >= date_trunc('month', now())`
should be 0; rows of past months stay there by design.

Run one now: `kubectl -n dataagent-service create job --from=cronjob/partition-maintenance partition-maintenance-manual`.

## 9b. Raw buckets made before their object lock (DF-19)

`da-ingest` and `da-raw-docs` are created object-locked (GOVERNANCE 90 days on dev, COMPLIANCE in
production) by `minio-init`; deleting an upload marks it (`ingest.file_upload.deleted_at`) and
leaves its file. MinIO sets object lock only when a bucket is created, so a bucket that existed
before DF-19 stays unlocked: `minio-init` prints `WARNING: <bucket> has no object lock`. To lock
one, in a maintenance window (nothing writes uploads or documents meanwhile), from a pod with `mc`
on the root alias:

```sh
mc mb --with-lock local/<bucket>-locked
mc mirror --preserve local/<bucket> local/<bucket>-locked
mc rb --force local/<bucket>
mc mb --with-lock local/<bucket>
mc retention set --default GOVERNANCE 90d local/<bucket>
mc mirror --preserve local/<bucket>-locked local/<bucket>
```

then compare object counts (`mc ls --recursive … | wc -l`) before removing the copy. Take a
`store-backup` first (§9a).

## 10. Database migrations (Alembic)

In the cluster, migrations run as the `migrate` Job: rebuild the image and run
with `-e apply_jobs=true` (§3). Locally, through asyncpg like production:

```bash
alembic -c backend/alembic/alembic.ini upgrade head
alembic -c backend/alembic/alembic.ini current
alembic -c backend/alembic/alembic.ini downgrade -1
```

Before adding a revision, check its id is unique:
`grep -rl "revision.*=.*['\"]<new-id>['\"]" backend/alembic/versions/`.

- RLS is enforced via `enable_tenant_rls` + `rls_kb_child_tables` (FK-chain
  EXISTS policies for child tables without their own `tenant_id`). Never disable
  RLS on a tenant table to "fix" a query — scope the query by tenant.
- The chain is covered by the V3 migration suite under `tests/integration/migrate/`.

## 10a. Durable HITL reviews

Human-approval cards are recorded in `runtime.pending_review`, which is forced
through RLS using the transaction-local `app.tenant_id`. `worker-agent` resumes
by the durable conversation id, so a pod restart or a second replica does not
lose the review. If a resume returns `503`, check that the API and worker point
at the V3 database and that the pending-review migration has run; do not delete
the row manually before recovering the run.

## V3 MCP tool calls

MCP calls belong to `worker-agent`, not the retired workflow runtime. The worker
uses the official SDK over Streamable HTTP. A validated plan supplies the endpoint
id, tool name and arguments; the registry filters tools by `allowed_tools` before
discovery and execution. Legacy `POST .../execute` endpoints are refused.

Credentials are transient: `api_key_ref` names an OpenBao secret and the bearer
value must never be stored in Postgres, Redis, a plan, or logs. If discovery or a
call fails, the worker returns the structured `TOOL_UNAVAILABLE` refusal; it must
not silently fall back to another tool.

Useful checks:

```bash
kubectl -n dataagent-service logs deployment/worker-agent --tail=100 \
  | rg 'MCP|TOOL_UNAVAILABLE|OpenBao'
kubectl -n dataagent-database exec statefulset/openbao -- bao status
```

When adding an MCP endpoint, verify its OpenBao `api_key_ref`, protocol and
allow-list in the owning API/plan configuration. Never put the token itself in a
manifest, ConfigMap, plan payload or test fixture.

## 10b. Outbox (`<schema>.outbox`)

A module writes its events to its own `<schema>.outbox` in the transaction that changes the data
(ADR-06/32). The target is Debezium publishing them to Kafka; until Kafka Connect exists,
each worker claims them straight from the tables (`libs/dataagent_db/outbox_relay.py`, role
`svc_outbox_relay`). A claim is a lease committed at once (`attempts` + 1, `next_attempt_at = now() +
OUTBOX_LEASE_SECONDS`, default 300); the handler runs outside it and each event is then stamped
`published_at` on its own. A worker that dies mid-event lets the lease run out: the event comes back
within `OUTBOX_LEASE_SECONDS`, its try already counted. Handlers are idempotent.
worker-agent handles `question.received` (qa), `hitl.resolved` (inbox), `writeback.submitted`
(pipeline) and `hitl.requested` from every schema's outbox, the audit database's included.

An approved writeback is executed by worker-agent (`writeback_exec.py`,
`writeback.execute_requested`, due when its write window opens). To let a source take one:
PostgreSQL only; the table listed in the source's `writeback_tables`; `writeback_secret_ref`
pointing at an OpenBao secret (under the organisation's `secret/tenants/<org>/` path) for a login
with `SELECT, INSERT, UPDATE` on those tables and nothing else (no `DELETE`: BR-113; it needs
`TEMP` on the database for its staging table). The target's rows are kept before the write in
MinIO bucket `WRITEBACK_SNAPSHOT_BUCKET` (default `da-results`) under `writeback/<org>/<id>/`. A
request ends `executed`, `cancelled_mismatch` (staging totals differed; the target is untouched),
`failed` (window passed, table not allowed, source kind), or back in `draft` when a table moved
since its approved diff. The snapshot's place (`snapshot_ref`) is on the request before the target
is touched; a request whose worker died is recovered when its event comes back (design/data.md
§12). One left `executing` means its event died five times:

```sql
SELECT id, org_id, updated_at, snapshot_ref FROM pipeline.writeback_request
WHERE status = 'executing' AND updated_at < now() - interval '1 hour';
```

```sql
-- what is waiting in one schema (should be ~0 and drain within seconds)
SELECT event_type, count(*), min(created_at) FROM qa.outbox
WHERE published_at IS NULL AND dead_at IS NULL GROUP BY 1;
```

**A handler that fails** (PL-02, `libs/dataagent_db/outbox_relay.py`, every relay: worker-agent,
worker-ingest, worker-document, crawler) no longer holds its batch. The event is settled on its own:
`last_error`, and not claimed again before `next_attempt_at` (5, 15, 60, 180 minutes); the events
behind it go on. When its fifth try fails, or never returns (the worker died on it five times:
`last_error` "the worker stopped while handling it"), it is **dead** (`dead_at`): never claimed
again, written as `outbox.dead_letter` on `integration.outbox`, and worker-agent tells each admin
of the organisation once (`notify.notification`, kind `system`, high priority) and counts it
(`dataagent_outbox_dead_total`). The audit database has no `integration.outbox`: a dead audit event
is logged and counted only.

```sql
-- dead events of one organisation, as the database's administrator: the view reads with its
-- reader's rights (security_invoker) and no service role is granted it
SET app.org_id = '<org id>';
SELECT schema_name, event_type, attempts, last_error, dead_at FROM integration.v_outbox_dead;

-- events failing but not dead yet
SELECT event_type, attempts, next_attempt_at, last_error FROM qa.outbox
WHERE published_at IS NULL AND attempts > 0 AND dead_at IS NULL;

-- retry a dead event once its cause is fixed (it is claimed at the next poll)
UPDATE qa.outbox SET dead_at = NULL, attempts = 0, next_attempt_at = NULL WHERE id = '<event id>';
```

## 10c. Nightly eval runs

The Temporal schedule `nightly-evals` (§10e) fires at 02:00 Hà Nội time and worker-agent runs
`nightly_evals.request_all`. It requests one run (`trigger = nightly`, `subject_version =
context@nightly-<day>`) for every active context eval set of an `active` Data Space with an active
steward, requested for that steward; worker-agent starts its job from `eval.outbox`, and the
workflow `EvalRun` (task queue `evals`, id `eval-run-<run id>`) asks each item as the user who last
wrote it (an item whose author left fails). Every eval run, a proposal's evidence and an agent
version's gate included, is such a workflow: the Temporal UI shows how far one is. Terminated
there, its run stays `running` with the items scored so far; a Reset of the workflow in the UI
takes it up again and asks only the items left. The one cross-organisation read is the
SECURITY DEFINER `eval.nightly_eval_sets()`. A set that already had a nightly run in the last 20
hours is skipped, so running it again by hand is safe: trigger the schedule from the Temporal UI, or

```bash
kubectl -n dataagent-service exec deploy/worker-agent -- python -m services.worker_agent.nightly_evals
```

## 10d. Crawler (crawl sources, UC-14)

`crawler` (`backend/services/crawler`) works the runs of `/v1/crawl-sources`: it claims
`acquire.run.queued` from `acquire.outbox` (as `svc_outbox_relay`), fetches the source's seed URLs
(a `web_listing` is followed in its `allowed_domains` to `max_depth`), keeps each original in MinIO
`da-raw-crawl` under `<org>/<source>/<sha256>` (object lock, 400 days) and writes `crawl_page`, then
the records of the active schema version to `extracted_record` for review, all as `svc_acquire`.
The run stops at `in_review`; publishing is a person's action. Its event is `acquire.run.completed`.

- **Scope.** One request per second per domain whatever the sources ask, robots.txt honoured,
  redirects followed only inside the declared domains, nothing posted. One replica: the pace is held
  in the process.
- **Egress.** Every crawl request goes through `egress-proxy:8130` (Squid,
  `deploy/k8s/*/service/egress-proxy.yaml`; handed to the HTTP client, so `NO_PROXY` cannot exempt a
  crawl request), on dev as in production. The proxy resolves each destination and refuses an
  internal address, allows ports 80 and 443 only, caches nothing and logs every request to stdout:
  `kubectl -n dataagent-service logs deploy/egress-proxy` (`TCP_TUNNEL/200` went out, `TCP_DENIED/403`
  was refused). In production it is the only pod with a NetworkPolicy to the internet. The crawler
  also refuses internal names (`localhost`, `.svc`, `.cluster.local`, `.internal`, `.local`) and any
  host resolving to a private, loopback, link-local or reserved address, on the first request and
  every redirect; the api refuses such domains on the source. Run without a proxy
  (`CRAWLER_EGRESS_PROXY` empty), the connection is pinned to the checked address instead.
- **API keys.** A source with `auth_mode = api_key` names a key under
  `tenants/<org>/crawl-sources/` of the `secret` mount (the api refuses any other path); the value is
  in field `api_key`. The crawler's own AppRole (`dataagent-crawler-policy`) reads only those paths.
  The key is sent over https only and only to the origin it was first sent to: a redirect to
  another host, port or to http goes without it.
- **Missing intermediate CA** (`CERTIFICATE_VERIFY_FAILED`, e.g. hnx.vn): put the intermediate's
  PEM in a file mounted into the pod and point `CRAWLER_EXTRA_CA_FILE` (`crawler-env`) at it.
- **Blocked source.** Three runs in a row answered 403/429 pause the source
  (`acquire.source.status_changed`, reason `blocked`); resume it from the source screen.
- **A run stuck in `fetching`/`extracting`** after a crawler restart is failed when its event is
  claimed again (reason "abandoned"), which frees the source for a new run.
- **Scheduled runs**: an active source's `schedule_cron` is a Temporal schedule `crawl:<org>:<source>`
  (§10e), read in Hà Nội time; a firing queues a run with trigger `schedule`, skipped while a run
  is still going or once the legal review has lapsed.
- **Schema drift and proposed schemas** (KB-04, `services/crawler/inference.py`). A run whose
  required fields come out with a value in under 95% of the cells drifted: `acquire.schema_drift`
  (`acquire.schema.drift_detected`). Minor (80% or more, every key field still read): the run stays
  `in_review`. Major (under 80%, a key field lost, or no record at all): the run is `quarantined`,
  the source `paused` (reason `schema_drift`) and its owner gets an open request (`schema_drift`) on the source's page.
  One drift per source and version stays open; later runs that drift the same way add none. Either
  way the crawler sends `acquire.schema.inference_requested` (bounded excerpts of at most three
  pages, the rest kept back) to worker-agent (`crawl_schemas.py`, role `responder`), whose model
  answers `acquire.schema.draft_proposed`; the crawler compiles the draft, keeps an approved
  version's fields and takes only their locators, tests it on the pages kept back and writes it as
  a version: `testing` at 95% of required fields (the owner approves it with `:approve`, a minor
  drift's owner gets the request then), `rejected` below. What happened is on the drift's
  `signals.proposal` and in `acquire.schema.inferred` (`outcome`: `proposed`, `below_accuracy`,
  `invalid`, `no_draft`). Nothing is approved automatically; a source keeps extracting with its
  active version until a person approves another. A source with no schema gets its samples from
  `POST /v1/crawl-sources/{id}/schema-inference`: an inference run fetches the seed and sample URLs,
  ends `failed` (no schema, no record) with its pages kept, and asks for a proposal the same way.
  No worker-agent model configured (`LITELLM_BASE_URL`): the outcome is `no_draft`.

## 10e. Temporal (schedules, ADR-33)

Every schedule is a Temporal Schedule (ADR-33); Kafka stays the path of events. worker-agent
(`schedules/`) keeps them in step with the data every 30 s and runs their firings:

| Schedule id | Fires | Zone |
| --- | --- | --- |
| `job:<org>:<job>` | an active ingestion job's `schedule_cron` | UTC |
| `pipeline:<org>:<pipeline>` | an active pipeline's `cron`, skipped on its work calendar's days off | the calendar's, else UTC |
| `report:<org>:<schedule>` | an active report schedule's `cron` | Asia/Ho_Chi_Minh |
| `quality:<org>` | hourly: every active quality rule not checked in 24 h | UTC |
| `scan:<org>:<source>`, `profile:<org>:<source>` | an active source's `scan_cron` / `profile_cron`: a scan_run (trigger `schedule`) of that kind, not outside the source's `scan_window` (its peak hours), not on its calendar's days off, not while one of that kind runs | the calendar's, else UTC |
| `crawl:<org>:<source>` | an active crawl source's `schedule_cron`: a run (trigger `schedule`) unless one is still going or its legal review lapsed | Asia/Ho_Chi_Minh |
| `agent:<org>:<trigger>` | an enabled schedule trigger of a `running` agent: a run as the agent's account, held by `no_overlap`, `min_interval` and its work calendar | UTC |
| `housekeeping:<org>` | hourly at :20, an organisation with ingest jobs or uploaded tables (`housekeeping.py`): dead-letter records past `expires_at` deleted and counted (`dlq.expired`), uploaded tables reminded 7 days before `expires_at`, disabled on it, deleted 30 days after, sources past a job's freshness SLA to `needs_fix` (back to `active` once loaded) | UTC |
| `skill-suggestions:<org>` | 01:30, an organisation with analysis sessions: the skill-suggestion scan (`skill_suggestions.py`, UC-03-07), a step chain seen in 3 sessions of 2 people in 30 days; by hand `python -m services.worker_agent.skill_suggestions <org_id>` | Asia/Ho_Chi_Minh |
| `nightly-evals` | 02:00: the nightly eval runs (§10c) | Asia/Ho_Chi_Minh |

A firing re-reads its row, so a schedule paused, deleted or re-timed since the last sync fires into
nothing; a minute already served is recognised by the run it made. A firing missed while Temporal or
worker-agent was down is made within 15 minutes, never later. Temporal refuses `L` and `W` in a
cron, so the api does too; a cron restricting both day fields fires on either, as cron always has.
The pieces:

- **Server** `temporal` (`temporalio/server`, one pod running the frontend, history, matching and
  worker roles), its frontend at `temporal:8380`. Its state is in two databases of the shared
  Postgres, `temporal` and `temporal_visibility`, owned by the `temporal` login; `db-init` creates
  them and sets that login's password from `vault_temporal_db_password`.
- **Schema** Job `temporal-schema` (`temporalio/admin-tools`) creates and upgrades their tables; it
  is idempotent and reruns when its manifest changes. **Upgrade the server and admin-tools images
  together, in one commit**: the server refuses a schema older than it expects.
- **UI** `temporal-ui`: http://10.10.55.101:30381 on dev. Production has no NodePort (the UI can
  cancel and reset workflows and has no login of its own):
  `kubectl -n dataagent-service port-forward svc/temporal-ui 8381`.
- **`NUM_HISTORY_SHARDS`** (4 on dev, 512 in production) is fixed when the cluster first starts.
  Changing it later means a new pair of databases; do not edit it on a running cluster.

Check it (the server image has no CLI; admin-tools does):
`kubectl -n dataagent-service run temporal-cli --rm -i --restart=Never
--image=temporalio/admin-tools:1.32.1 -- temporal operator cluster health --address temporal:8380`
answers `SERVING`.

## 10e2. Source-table ingestion (worker-ingest)

A job's tables are in the schema of its Data Space, `ws_<the space's id as hex>` (AC-04-06-05,
`libs/dataagent_db/space_schema.py`), made on first write by `public.da_checked_schema`, the gate
every `da_*` writer goes through; uploads, pipelines and derived tables are still in the shared
`workspace`. Below, `workspace.` stands for whichever of the two a table is in.
A full ingestion job copies a source table into the workspace a batch at a time (RES-16): PostgreSQL
through an asyncpg server-side cursor in a read-only transaction, MySQL through a server-side cursor,
SQL Server through `fetchmany`, ClickHouse as one JSON row per line (`libs/source_drivers.stream`).
Each full run builds a new **version** (DF-02, `libs/dataagent_db/versioning.py`): its batches go into
`workspace.<base>__v<n>` (the base is the name up to 54 characters, else its first 38, `_` and 16 hex
of its sha256), and in the same transaction
`public.da_swap_version` points the view `workspace.<name>`, which every reader names, at it and
`catalog.dataset.current_version` moves to `n`. A run that fails half way leaves the view, the
version and the earlier tables as they were. The earlier versions stay readable as tables
(`catalog.dataset_version.physical_table`); past the 3 newest, a version is marked `retained_until`
its end plus 90 days, and nothing drops one yet (that needs its Parquet snapshot, DF-04). A table
loaded before versioning becomes `__v<its version>` at the next full run, renamed, never dropped.
An incremental run appends to the current version's table and refreshes the view, which then shows
a column it added. A version can be kept as an immutable Parquet file in the object-locked bucket
`da-snapshots` (DF-04, `libs/snapshot`, 90-day retention): every version written whole is
announced as `dataset.version_created` and worker-agent snapshots it (DF-05,
`services/worker_agent/snapshots.py`), recording `catalog.dataset_snapshot` as `ok` or `skipped`
(over `SNAPSHOT_MAX_ROWS`, store down; the reason is in worker-agent's log). An appended version
keeps the snapshot of when it was written. `SNAPSHOT_ENABLED=0` on worker-agent turns it off.
`GET /v1/datasets/{id}/versions/{v}/snapshot` hands out a 10-minute signed link to the file.
A dataset's contract (DF-09, `GET/PUT /v1/datasets/{id}/contract`, tab "Hợp đồng dữ liệu" of a
table's profile) is written by one steward and activated by another (PUT needs If-Match: 428
without, 412 when changed); a data product goes active only when every dataset in it has an
active contract. The quality gate (DF-08, `worker_agent/quality_gate.py`) holds back a dataset whose high-severity
rule failed and was not acknowledged within 24 h, or whose contract is `broken`: an approved
query refuses before running, the agent refuses a turn that read it (`present_gate`), a tile or
scheduled report leaves it out, a data product does not go active over it. A failing
lower rule is a caveat. `QUALITY_GATE=warn` on worker-agent turns every block into a caveat.
A quality rule (DF-07, `libs/quality_vocab`) is one GX expectation; a counting rule takes
`mostly` and `row_condition` (columns compared with constants), and its result is also kept in
GX's shape in `ingest.quality_result.result`. A receipt replay (DF-06) reads a workspace dataset at the version the answer read: its `__v<n>`
table while it stands, else its snapshot in DuckDB, with the asker's policies as on the live path
(query_run `route = history`); a source outside the workspace is still read as it is now. Uploads, saved pipelines and saved queries write the workspace the same way
(DF-03, worker-agent): an upload into an existing table writes its next version (`replace`, the
default) or appends to the current one (`keep`); saving a pipeline again writes the next version;
none of them drops a table. `INGEST_VERSIONED=0` (worker-ingest and worker-agent) keeps the old
replace-in-place path for one release. `INGEST_BATCH_ROWS` (default 5000)
sets the batch, `INGEST_MAX_ROWS` (default 2 000 000) the ceiling: a larger table fails with "more
than N rows; ingest it incrementally" and writes nothing. A driver's column types are read from the
first batch's values; a later value that does not fit (a number column turning to text) fails the run
naming the column.

An incremental job (`mode = incremental`, `cursor_column`) reads only the rows above the cursor it
reached last (RES-17): each run samples `MAX(cursor)` when it starts and reads `cursor > last AND
cursor <= that maximum`, so rows written meanwhile wait for the next run; every batch appends, and
`ingestion_job.cursor_value` (with `job_run.cursor_from/to`) is written in the same transaction as
the rows, never ahead of them. The cursor must only grow: rows updated in place under a "last
modified" cursor are appended again (there is no merge on a key yet), and rows deleted at the source
stay. Poll-CDC (`mode = cdc`) is the same cursor window on a dense schedule (default `*/1 * * * *`
UTC when create omits `schedule_cron`); it is not log-based CDC and still needs `cursor_column`.
`POST …/jobs?dry_run=true` returns 202 and `ingest.job_sample` (poll `GET /v1/job-samples/{id}`)
instead of inventing an empty sample in the api. A dated backfill sets `job_run.cursor_from/to`
and does not advance `ingestion_job.cursor_value`. DLQ rows are written on type-fit failures when
`on_invalid_record = quarantine_30d`; `POST /v1/dlq/{id}:replay` emits `dlq_record.replay_requested`.
Dữ liệu › Bản ghi lỗi acts on a job's records in one call: `POST /v1/jobs/{id}/dlq:replay`
(202, `{queued, skipped, refused}`) and `POST /v1/jobs/{id}/dlq:discard` (`reason`, 200,
`{discarded, skipped, refused}`), up to 10,000 `record_ids`. A record stays `pending` until
worker-ingest loads it; while its `replay_requested` sits unhandled in `ingest.outbox`
(`published_at` and `dead_at` null) it is "queued": the list shows `replay_queued` (filter
`?replay_queued=false`) and asking again queues nothing. A replay that died in the outbox frees
the record to be asked again. worker-ingest reads the record under `FOR UPDATE`, so two events of
one record load it once.

```sql
-- records of a job queued for replay and not handled yet
SELECT d.id, d.replay_count, o.attempts, o.last_error FROM ingest.dlq_record d
JOIN ingest.outbox o ON o.aggregate_id = d.id AND o.event_type = 'dlq_record.replay_requested'
WHERE d.job_id = '<job id>' AND o.published_at IS NULL AND o.dead_at IS NULL;
```

Before reading, the cursor is checked (RES-18): on PostgreSQL it must be a column of the table and
a number, a date or a timestamp; on the other drivers its maximum must be a number or an ISO moment.
Anything else fails the run as `failure_kind = config`. When an append's source columns differ from
the workspace table (migration v3_0030): a column the source gained is added, with NULL in earlier
rows, and catalogued after the others. A column the source dropped stays and is NULL from then on.
A column the source retyped (`numeric` → `text`) writes nothing: the run and the job go to
`schema_drift`, the cursor stays where it was, and the scheduler skips the job. Fix the source, or
rebuild the table with a full run; then pause and resume the job (a `schema_drift` job cannot be
resumed directly).

## 10f. python-sandbox (the agent's analysis code)

The dynamic agent's `analyze` tool (`worker_agent/agentic/tools/analyze.py`) has the model write
pandas over the turn's datasets. That code runs in the `python-sandbox` pod
(`services/python_sandbox`, `libs/code_sandbox`), never in worker-agent:

- `deploy/k8s/*/service/python-sandbox.yaml`: no secret or platform ConfigMap, no service account
  token, read-only root filesystem with an in-memory `/tmp`, user 10001, all capabilities dropped.
- `allow-python-sandbox` (`networkpolicy-service.yaml`): ingress from worker-agent on 8140 only, no
  egress at all (not even DNS). The dev namespace's allow-all policy excludes the pod.
- Inside, `libs/code_sandbox/local.py` still checks the code statically and runs it in a child under
  an audit hook with CPU, memory and time limits: inner layers, not the boundary.

worker-agent's `AGENT_PYTHON_SANDBOX` is `service` (with `AGENT_SANDBOX_URL`) in both manifests;
`off` removes the tool from the planner, `local` runs the code inside worker-agent (a trusted
install only). When the pod is down the tool's step fails and the planner works without it.
The datasets go to the pod as zstd Arrow IPC streams in a frame (AL-04: `libs/code_sandbox/wire.py`,
`libs/snapshot/ipc.py`; about a seventh of the JSON body). The result comes back as JSON: worker-agent
never unpacks a compressed stream the pod wrote (a decompression bomb from the code that ran there).
The code may write SQL over its datasets, `sql("SELECT … FROM d1 JOIN d2 …")` (AL-05): DuckDB 2.0.0 in
the child, configured and locked before the code runs (`libs/code_sandbox/duck.py`: no external
access, no local file system, no extension, 256 MB). Code that calls `sql()` runs with 8 GiB of
address space, which DuckDB reserves and does not use (under 4 GiB it segfaults), and with
`RLIMIT_DATA` at 1.5 GiB, which holds what the code allocates under the pod's 4.5 GiB.
A skill's Python step (UC-03-01) runs under its version's limits, at most 120 s, 2 vCPU and 4 GiB,
and never above the pod's own memory limit less 512 MiB (`/sys/fs/cgroup/memory.max`).
The code may run four statistical tests, `from scipy.stats import pearsonr` (or `spearmanr`,
`ttest_ind`, `mannwhitneyu`; AL-06), scipy 1.18.1; `SCIPY_STATS=off` on worker-agent and the pod takes
them away. A result of one is shown only as an `inference` block, never as a figure.
`AGENT_SANDBOX_TRANSPORT=json` on worker-agent sends the JSON body of before, which the pod still
answers; it goes after one release.
Check it: `kubectl -n dataagent-service exec deploy/worker-agent -- python -c "import asyncio,os;
from libs.code_sandbox import client; print(asyncio.run(client.run(os.environ['AGENT_SANDBOX_URL'],
'result = 1 + 1', {})))"`.

## 10g. ml-forecast (the forecast trainer)

Forecast fits (`libs/forecast_fit`: a rolling-origin backtest of naive, seasonal naive, ETS, Theta
and ARIMA) run in the stateless `ml-forecast` pod (`services/ml_forecast`), not in worker-agent,
whose image carries no statsforecast:

- `deploy/k8s/*/service/ml-forecast.yaml`: no secret, ConfigMap of the platform or service account
  token; read-only root filesystem, user 10001. Request 100m CPU and 256Mi, limit 1Gi; one fit at
  a time (a lock in the process), so scale with replicas.
- `allow-ml-forecast` (`networkpolicy-service.yaml`): ingress from worker-agent on 8150, no egress
  (not even DNS); the broad allow policies exclude the pod.
- worker-agent reads `FORECAST_SERVICE_URL`. `libs/forecast_fit/client.py` turns the service's 422
  into the `ValueError` `fit` raised and anything else (timeout of 60 s, 5xx, a body of the wrong
  shape or size) into `TrainerUnavailable("Dịch vụ dự báo không phản hồi")`. Unset, `fit_series`
  fits in-process (tests and local runs; it needs statsforecast).

**Training a forecast.** A definition is one `forecast.forecast_model` row: metric, scope,
frequency, owner, and no version until a job finishes. DS-AW ships two, both untrained
(`v3-adventureworks-seed.sql`): company revenue `DOANH_THU` monthly, and the same metric scoped
to category Bikes. `forecast.forecast_model` has no horizon column. Defining a model
(`POST /v1/forecast-models`, horizon 1–24) queues a job at that horizon. Retraining one that has
no published version (`POST /v1/forecast-models/{id}:retrain`) uses the monthly default of 12,
one seasonal cycle. The worker consumes `forecast.job.state_changed` with status `queued`, reads
the series as the metric owner, and calls this pod.

The job is `forecast.forecast_job`, read at `GET /v1/forecasts/{id}`. It moves
`preparing` → `training` → `backtesting` → `ready`. A refusal (the series is too short, nothing
beats seasonal naive) or a trainer error sets `failed`. The words are `progress.error` on that
GET, and the `error` event of `GET /v1/forecasts/{id}/events`.

**Approving it.** A version that beats seasonal naive is submitted and opens one inbox proposal
(`kind` `forecast_model`) for the metric owner. `GET /v1/inbox?kind=approve_proposal` lists it;
the request's `source_ref` is the proposal and `context.proposal_kind` is `forecast_model`.
Accept with `POST /v1/proposals/{id}:decide` and `{"decision":"accept"}` (reject needs a note).
Publishing retires the previous serving version and clears `is_experimental` on that version's
predictions. The builder does not approve their own version unless the organisation allows
self-approval. DS-AW does (`allow_self_approval` in the seed), so `helios-engineer` can accept a
model they trained. The same publish is `POST /v1/forecast-model-versions/{id}:approve`.

The path is `tests/e2e/test_forecast_e2e.py` (not the default `make e2e` file). It needs
`E2E_PASS` and writes a version:

```bash
E2E_TESTS=tests/e2e/test_forecast_e2e.py make e2e
```

## 11. LLM and model backend

The GPU services on `10.10.55.101` run outside k8s: vLLM main `:8001`
(QuantTrio/Qwen3.6-35B-A3B-AWQ since 11/12/2026, Qwen3-14B-AWQ before; LiteLLM role `agent-main`),
TEI embed `:8003`, TEI rerank `:8004`. The fast tier (`:8002`, `agent-fast`) is no longer served:
every chat role runs on agent-main.

**Serving agent-main.** `make vllm-main VLLM_MAIN=<name>`, on the GPU host, serves
`deploy/docker/vllm/<name>.args` (line 1 the image, pinned by digest; `env K=V` a container
variable; every other line one vLLM flag) as `agent-main` on `:8001`, in the container
`vllm-main-<name>` (today's model is the older `vllm-main`). The container on the port is stopped,
never removed, so going back is `make vllm-main VLLM_MAIN=qwen3.6-35b-a3b`: a `docker start`, no
download. The target waits for `/v1/models` (`VLLM_WAIT_S`, 900 s: the first start downloads the
model into `/data/models/huggingface`) and prints the last log lines when the model does not come
up. LiteLLM needs no change: the address and the name are the same, so only the roles' profile names
are switched, with `LLM_ROLE_MODELS` ("Đổi model cho agent" below). A new model is a new `.args`
file. The GPU has room for one LLM beside the two TEI services, not two.

The host's NVIDIA libraries (595.112) are newer than its loaded kernel module (595.91.07) until it
is rebooted, so `nvidia-smi` says "Driver/library version mismatch" and `docker run --gpus` fails.
While `/tmp/nvidia-595.91` (the module's own libcuda/libnvidia-ml) exists, the target passes the
`/dev/nvidia*` devices and mounts that folder with `LD_LIBRARY_PATH` instead; a reboot clears both
the mismatch and the folder, and the target falls back to `--gpus all`.

**Qwen4 trial** (`qwen4-35b-a3b.args`): Brian6145/Qwen4-35B-A3B-AWQ-INT4, the only 4-bit build
measured on an A100 40G, on the `qwen4` vLLM image (0.28 has no Qwen4); its 19 GiB n-gram table
stays in host RAM. Point every chat role at it for one deploy, the thinking ones at `-thinking`:

```bash
make vllm-main VLLM_MAIN=qwen4-35b-a3b
make deploy-local LLM_ROLE_MODELS='{"planner":"qwen4-35b-a3b","responder":"qwen4-35b-a3b-thinking",
  "judge":"qwen4-35b-a3b","text_to_sql":"qwen4-35b-a3b","orchestrator-planner":"qwen4-35b-a3b-thinking",
  "orchestrator-judge":"qwen4-35b-a3b","guardrail":"qwen4-35b-a3b","rewriter":"qwen4-35b-a3b",
  "suggester":"qwen4-35b-a3b","visualize":"qwen4-35b-a3b","orchestrator-summary":"qwen4-35b-a3b",
  "vision":"qwen4-35b-a3b","local-qwen":"qwen4-35b-a3b","local":"qwen4-35b-a3b"}'
kubectl -n dataagent-service rollout restart deploy/worker-agent
```

Back: `make vllm-main VLLM_MAIN=qwen3.6-35b-a3b`, then `make deploy-local` without the variable.

No service runs a local model. The api, worker-document and worker-agent embed through
LiteLLM's `embedder` (`DOCUMENT_EMBED_URL`, else `LITELLM_BASE_URL`), which LiteLLM sends
to TEI `:8003` (`EMBEDDING_V1_BASE_URL`); worker-agent reranks at TEI `:8004` directly
when `DOCUMENT_RERANK_URL` is set (dev only: production's egress policy lets only LiteLLM
reach the GPU box). LiteLLM reaches both vLLM tiers through
`LLM_MAIN_BASE_URL` / `LLM_FAST_BASE_URL` (`litellm-env`); its model routing is
`deploy/docker/litellm/config.yaml` (ConfigMap `litellm-config`). Embeddings are `bge-m3` (1024-dim): a knowledge base
ingested against another embedding model must be re-ingested.

worker-agent (`services/worker_agent/llm.py`) calls LiteLLM through PydanticAI. Every call names the
Pydantic model its answer must fit and, unless the role's model profile says `prompt` (the
thinking roles; "Đổi model cho agent" below), sends that model's JSON schema as
`response_format: json_schema`, which vLLM enforces with its structured-outputs
backend (xgrammar by default) — LiteLLM passes it through. The OpenAI SDK retries
429/5xx and dropped connections twice with backoff; an answer that still does not
validate is sent back once with its errors. Past that worker-agent raises
`ModelUnavailable` and keeps to its deterministic path (template text, extractive
answer, no model reading), so a run's trace showing `UnexpectedModelBehavior` means
the model could not produce the schema — check that the vLLM tier accepts
`response_format` (a 400 from vLLM shows as `ModelHTTPError`) before blaming the prompt.

V3 documents (UC-05-02/04) use the same TEI services directly on the local slice,
which has no LiteLLM: `DOCUMENT_EMBED_URL` (`:8003`) in `worker-document-env`,
`api-env` and `worker-agent-env`, and `DOCUMENT_RERANK_URL` (`:8004`) in
`worker-agent-env`; unset, both fall back to `LITELLM_BASE_URL` (embeddings) or to
no reranker. worker-document writes one Qdrant collection per document collection
(`collection.qdrant_collection`, point id = chunk id). When the embedding service
is down a document still becomes ready, keyword-only, with `chunk.qdrant_point_id`
NULL; the next processing of that document embeds those chunks. A scanned page
below OCR confidence 0,85 leaves the document `waiting_review` with a `low_ocr`
issue in the quality queue until someone corrects or drops the page.

If retrieval quality is poor, first check the GPU services answer, before
suspecting the pipeline.

Since 13/12/2026 worker-document reads PDF, DOCX, HTML and images with Docling
(`DOC_EXTRACTOR=docling` in `worker-document-env`; unset falls back to the pdfminer
pipeline, which finds no tables). Recordings and videos (media `audio`, DA-15) are
transcribed in the pod by faster-whisper large-v3-turbo, int8 on its CPUs: about
1 GB more memory while one is read; the model is in the image (`WHISPER_MODEL_DIR`).
Charts in documents (DA-16) are read by the LiteLLM role `vision`
(`DOCUMENT_VISION_MODEL`, `off` turns it off): agent-main reads images only when
`vllm-main` runs with `--limit-mm-per-prompt '{"image": 1}'`; until then vLLM answers
400 and the charts stay pictures (worker-document logs "vision model refused" once per
document). After turning either on, reprocess a collection in the pod:
`python -m services.worker_document.reprocess --org <id> --collection <id>`.

### Đổi model cho agent

Every chat role (`planner`, `responder`, `text_to_sql`, …) is a LiteLLM alias, today all on
QuantTrio/Qwen3.6-35B-A3B-AWQ (since 11/12/2026; Qwen3-14B-AWQ before, so an eval from re7 on is not
comparable with earlier ones), served by vLLM with `--max-model-len 32768` (since 02/12/2026); every
agent-main entry of `config.yaml` says so in `model_info.max_input_tokens`, and the two must change
together. A role can be pointed at another model without a code change;
the worker reads what the model can do from the alias's `model_info` (its **model profile**,
`services/worker_agent/model_profile.py`, read from LiteLLM's `/model/info` at start and again every
minute; of a role's deployments the lowest `order`, the one LiteLLM serves) and
shapes its calls and prompts to it. Nothing is switched by default.

**From the screen, without a deploy** (D117): Quản trị > Mô hình AI > Provider, "Thêm provider" from a
preset (OpenAI, Claude, Gemini, Qwen, DeepSeek, OpenRouter, Mistral, xAI, another OpenAI-compatible
API, vLLM or Ollama on site), paste the key (stored in OpenBao under `tenants/<org>/providers/<id>/`,
never shown again), "Kiểm tra khoá" lists the provider's models; a frontier provider is then approved
by compliance and enabled by another admin (AC06), and the AI policy lets the role's task go out.
Tab "Vai trò & model" points a role at one of the provider's models: the api adds a LiteLLM deployment
of that role with `order` 1 (`POST /model/new`, kept in the `litellm` database with
`STORE_MODEL_IN_DB`), which LiteLLM serves instead of `config.yaml`'s; "Về tại chỗ" deletes it. Only
the organisation named by the api's `LLM_GATEWAY_ORG_ID` may assign (one LiteLLM serves the
installation). Production's NetworkPolicy lets neither the api nor LiteLLM reach the internet, so a
frontier provider works there only once their egress is opened (through `egress-proxy`); that proxy's
allow-list is what holds at serving time, since LiteLLM resolves a provider's host itself on each call.

The guards an operator meets: an on-site provider must resolve to a private address, or be listed in
the api's `LLM_ONPREM_HOSTS` (comma-separated); loopback, link-local and cloud metadata addresses are
refused whatever the kind. Roles are assignable only while the installation has one organisation; with
a second one the screen says so and the api withdraws every assigned role. A change LiteLLM cannot
take (disabling a provider, a new key, the AI policy) answers 503 and is not saved. The api reconciles
LiteLLM every `MODEL_ROLES_RECONCILE_S` (300 s), deleting role deployments nobody asked for. Only
LiteLLM and the api hold the master key (`LITELLM_ADMIN_KEY` in `api-secrets`); the workers' key is
the virtual key `LITELLM_WORKER_KEY`, inference routes and role models only, made by the deploy
(`roles/k8s_litellm`). `LITELLM_SALT_KEY` encrypts the provider keys LiteLLM stores: on an install
that ran without it, set `vault_litellm_salt_key` to the old master key, or assign the roles again.

**The candidates** are in `deploy/docker/litellm/models.yaml`: `qwen3.6-35b-a3b` /
`qwen3.6-35b-a3b-thinking` (today's two entries), `qwen4-35b-a3b` / `qwen4-35b-a3b-thinking` (the Qwen4
trial, once `make vllm-main VLLM_MAIN=qwen4-35b-a3b` serves it, §11), `qwen3-large-thinking` (a larger self-hosted Qwen3,
served at `LLM_LARGE_BASE_URL`, which must first be added to `litellm-env`), `claude-opus-5-5`,
`claude-sonnet-5-5`, `gpt-5` (replace the id with OpenAI's current one). A new candidate is a new
entry there with its `litellm_params` and `model_info`.

**The profile** (`model_info` keys; a key left out keeps the Qwen3 default, sized on Qwen3-14B):

| Key | Default (Qwen3-14B) | What it changes |
| --- | --- | --- |
| `max_input_tokens` | 16 384 (32 768 set for agent-main in `config.yaml`) | the context window: every call's `max_tokens` (sized for 16k by its caller) grows by window / 16 384 up to `max_output_tokens`, and so does the planner's prompt (below) |
| `max_output_tokens` | 8 192 | the most one call asks for |
| `dataagent_structured_output` | `json_schema`; `prompt` for `responder`, `orchestrator-planner` | `json_schema`: the answer's schema goes as `response_format` (vLLM constrains decoding, Claude/GPT answer natively); `prompt`: the schema is in the prompt, the reply validated and repaired once |
| `dataagent_think_tags` | true | strip `<think>…</think>` before reading the JSON (Qwen3); false for a model with its own reasoning channel |
| `dataagent_reasoning_effort` | none | sent as `reasoning_effort` (`high` helps quality); LiteLLM maps it to OpenAI's parameter or Claude's thinking effort |
| `dataagent_send_temperature` | true | false for models that refuse a temperature (Claude with thinking, GPT reasoning models) |
| `dataagent_timeout_s` | 20 s, 120 s for prompted roles | one request's timeout |
| `dataagent_profile` | `qwen3-14b-awq` (`config.yaml` sets `qwen3.6-35b-a3b-awq`) | the name `make agent-eval` prints |

`LLM_MODEL_PROFILES` in `worker-agent-env` (JSON, `{"planner": {"max_input_tokens": 32768}}`)
overrides a key without touching LiteLLM, for a try.

**What scales by itself** with the planner's window (`model_profile.grown`, today's value on
16k, never above the ceiling): earlier turns of the conversation 5 → up to 20, approved queries
shown 20 → 100, a metric's description in the catalogue 200 → 2 000 characters, the space's
description 600 → 6 000, the corpus's tables 30 → 200, columns per table 40 → 200, documents and
pages 20 → 100. Every model call's output (planner 1 600, executor 1 500, review 1 200, reporter
8 192, …) grows with the role's own window up to its `max_output_tokens`, and is then cut to the
room the prompt leaves in that window: the gateway (`llm.py`, `_fit`) estimates the prompt from its
characters and the tokens per character the role's last answered call reported, with a 10% margin
(vLLM's refusal says only "at least <window − output>", never the prompt's real length). On a
`ContextWindowExceeded` the rate goes up by a fifth and the output is halved, never under 512
tokens. The turn's budgets
(`agentic/budget.py`) and the engine's step caps do not scale: they are set for quality, not size.

**Switching a role to Claude:**

1. Put the key in the ansible-vault (`deploy/rollout/inventories/k8s-local/.secrets/vault.yml`,
   `ansible-vault edit`): `vault_anthropic_api_key: sk-ant-…` (OpenAI: `vault_openai_api_key`). The
   deploy renders it into `secrets.env`, and `create-secrets.sh` puts it in the `litellm-secrets`
   Secret as `ANTHROPIC_API_KEY`, which `models.yaml` reads as `os.environ/ANTHROPIC_API_KEY`. It
   is never written in a file of the repo.
2. Deploy with the roles to switch:
   `make deploy-local LLM_ROLE_MODELS='{"planner":"claude-opus-5-5","responder":"claude-opus-5-5"}'`.
   The deploy checks every name, swaps those roles' entries of `config.yaml` for `models.yaml`'s
   under the role's own name, applies `litellm-config` and restarts LiteLLM. The make variable
   lasts one deploy: the next deploy without it puts every role back on `config.yaml`. To keep a
   switch, set `litellm_role_models` in `deploy/rollout/inventories/k8s-local/group_vars/all/main.yml`.
3. Restart worker-agent (`kubectl -n dataagent-service rollout restart deploy/worker-agent`): it
   reads the profiles once, when its gateway starts.
4. Check one turn: `make agent-eval AGENT_EVAL_ARGS="--limit 3"`. The report's first line names
   the profile each role ran on (`models: planner=claude-opus-5-5 (1000000 ctx), …`; `models` in
   `--json`). A `model_call` step with `ModelHTTPError 400` on every call means LiteLLM refused the
   request's shape: about `tool_choice`, set `dataagent_structured_output: prompt` for that model;
   about `budget_tokens`, replace `dataagent_reasoning_effort` with `output_config: {effort: high}`
   under its `litellm_params` (the comments in `models.yaml` say why).
5. Price it: set `LLM_PRICES` for the role (below), or its turns cost 0 and `max_cost_per_run`
   never stops them.

Roles worth switching first, for answer quality: `planner` (plans, executes, reviews: most calls
of a turn) and `responder` (writes the answer). `text_to_sql` and `judge` can follow; `embedder`
stays on bge-m3 (switching it means re-indexing every collection).

**Comparing models**: run `make agent-eval` on the same eval set before and after the switch
(`AGENT_EVAL_ARGS="--json"` keeps the report); the `models` line tells the runs apart, and the
golden set (`make golden-eval`) gives the rubric view. Tests and CI never call a model, and the
evals keep running on whatever the cluster serves, so switching back is the same deploy without
`LLM_ROLE_MODELS`.

### What a question cost (the turn trace)

Every Ask turn is written as a run of the Data Space's built-in agent "Agent Hỏi
đáp" (`agent.agent_def` code `QA`, created by the worker on the space's first
question, retired so that it can never be configured or run: turns run as the
asker; an agent a person created with code `QA` is not used, and turns are then
left untraced with a warning in the worker log):
one `agent.agent_run` with `trigger_ref = question:<id>`, whose `agent_step`
rows are the analyst steps (understand → query → narrate) and every model call
(`kind = llm_call`, `output` = model, tokens in and out, latency; never the
prompt, the answer or an error's message, only its type and HTTP status). `agent_run.tokens` and `cost` are the turn's totals.
Cost prices calls by `LLM_PRICES` in `worker-agent-env`, JSON per model, role
alias or `"*"` for every other call: a hosted model by its tokens
(`{"responder": {"input_per_1k": 0.002, "output_per_1k": 0.006}}`), a model served
on our own GPUs by the seconds the call held the GPU (`{"*": {"per_second": 0.0006}}`,
the manifests' default, PL-12); unset, calls cost 0. The organisation's
`max_cost_per_run` (admin AI settings, `governance.ai_setting`, in the same unit)
caps an agent turn's cost: past it the turn stops with `stop_reason = budget_cost`
and answers from what it found (AE-02); unset or 0, there is no cost limit.

```sql
SELECT r.trigger_ref, r.status, r.tokens, r.cost, s.seq, s.kind, s.name, s.duration_ms, s.output
FROM agent.agent_run r JOIN agent.agent_step s ON s.run_id = r.id
WHERE r.trigger_ref = 'question:<id>' ORDER BY s.seq;
```

A trace that cannot be written is logged ("the trace of question … was not
written") and never fails the answer.

A turn whose worker died mid-way (the pod was killed, the VM restarted) left its run `running`
for good; the redelivered event's new turn now closes it as `failed`, `stop_reason = error`,
`error = WorkerInterrupted`, before it starts its own (`turn_trace._start`). The steps it finished
stay with it. The new turn plans again, so its model calls are made again; a query it writes as
the dead turn did is answered from the query cache within `QUERY_CACHE_TTL_S`, not by the source.

**OTLP traces of model calls (ADR-40), off by default.** With `OTEL_EXPORTER_OTLP_ENDPOINT` set in
`worker-agent-env` (and the other standard `OTEL_EXPORTER_OTLP_*` variables, e.g. headers for
Langfuse's `/api/public/otel`), the worker emits a span per pydantic-ai run and model request, with
usage and timing and never the prompt or the answer (`services/worker_agent/telemetry.py`, BR-193).
Nothing receives them on the local cluster (`enable_langfuse: false`, no Tempo): set an endpoint
only where a collector runs. `OTEL_SDK_DISABLED=true` turns it off again.

## 12. Troubleshooting

| Symptom | Cause → fix |
| --- | --- |
| Browser stuck on "Connecting to Keycloak…", console shows `localhost:8110` / `localhost:8100` `ERR_CONNECTION_REFUSED` | The public URLs point at localhost → §6 |
| Login works, every API call returns `401` | Kong's JWT `issuer` differs from Keycloak's → rerun with `-e apply_setup=true`, check with §4 |
| CORS error in the browser | Frontend origin missing from `kong-setup.sh` → §6 step 2 |
| The UI loads but everything is empty | No demo data (`seed` Job didn't run with `SEED_DEMO=1`) → §5; or a wrong tenant in the token |
| Pipeline succeeded, change not live | Change not committed → §3 |
| Job stuck in `ImagePullBackOff` | Image no longer pullable (happened to `minio/mc`) → use a pinned image already on the node or in `localhost:5000` |
| `field is immutable` applying a Job | Delete the Job first: `kubectl -n dataagent-service delete job <name>` |
| Pod in `CreateContainerConfigError` | Its `<workload>-secrets` is missing a key → `kubectl -n <ns> describe pod <pod>` names it; rerun the pipeline with `-e secrets_changed=true` |
| DB-connector / warehouse nodes fail to authenticate | OpenBao sealed → §8 |
| Many pods `Evicted` at once | Disk pressure → §9 |
| `worker-agent` does not answer a question | Check `kubectl -n dataagent-service logs deployment/worker-agent`; then inspect the question's terminal refusal and the `qa.outbox`/Redis SSE path |
| A worker's Kafka producer times out on metadata ("Failed to update metadata after 60 secs") though SASL login succeeds | Kafka's ACLs are gone (ACLs live in the broker's metadata, lost with it). No V3 service is a Kafka client yet; when one is, its topics and ACLs need a Job that creates them (the old `kafka-topics` Job only dropped legacy topics and was removed on 01/11/2026) |
| litellm `429 No deployments available` for `embedder`, or `401 Incorrect API key ... platform.openai.com` | `EMBEDDING_V1_BASE_URL` missing from `litellm-env`, so the embedder calls OpenAI and goes into cooldown |
| `/v1/questions` returns `502` | Check `api` is Ready and not `OOMKilled`; then check Kong upstream logs and `worker-agent` logs. Do not restore the retired workflow runtime |
| The card says "Hệ thống chưa lập được cách trả lời…" (`PLANNER_ERROR`) | The planner model returned no valid plan twice (the second time at temperature 0). Check the `planner \| response is not a valid plan` lines for that conversation; usually `planner_max_tokens` too low or the model endpoint degraded |
| `Dockerfile cannot be empty` | A Dockerfile was truncated by a bad edit → `git checkout HEAD -- <path>` |

## 13. Pre-release checklist

- [ ] `make lint`: no new ruff findings in the files you touched (the tree is not clean yet, `CLAUDE.md` §1)
- [ ] `lint-imports` → contracts kept
- [ ] `make test` (unit then integration, one suite per service image) green; CI's combined coverage ≥ `fail_under` in `pyproject.toml`
- [ ] `make e2e` against the dev cluster after deploying (it writes data — see `tests/README.md`)
- [ ] `make frontend-lint` and `make frontend-test` clean
- [ ] CI `security-scan` reviewed (pip-audit + trivy) — no unexplained HIGH/CRITICAL
- [ ] Changes committed, `ansible-playbook deploy.yml` green, §4 checks pass

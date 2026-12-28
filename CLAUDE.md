# Working rules for this repo (humans and AI agents)

Read this before changing anything. This file owns conventions, cleanup policy and the
command surface.

## 1. Command surface

`make help` lists everything. Use the targets — they mirror `.github/workflows/ci.yml`,
so a green `make ci` is a green pipeline.

| Task | Command | Notes |
| --- | --- | --- |
| Lint / format | `make lint`, `make fmt` | ruff 0.6.9 (pinned in `pyproject.toml`), run inside the service image. `make lint` and CI's `python-lint` are a **ratchet** (`tests/ruff_ratchet.py`): they fail only on findings, per file and rule, that the change adds against its base (`LINT_BASE`, default `main`), and on files it leaves unformatted that were formatted before or are new. `make fmt` rewrites the whole tree — do not commit its output with a behaviour change. Import sorting (`I001`) is on and `combine-as-imports` is off, so ruff writes one `from x import (y as z,)` statement per alias — that is its output, not churn; do not hand-collapse it |
| Fast lint / types on V3 code | `make fmt-files FILES="…"`, `make type-v3`, `make lint-imports` | run in the cached `dataagent/dev-tools:local` image (`tests/dev-tools.Dockerfile`: ruff, mypy, import-linter and the V3 services' requirements, pinned), built once by `make dev-tools`; seconds per run instead of a PyPI install per run. `make lint` and `make fmt` use the same image |
| Types | `make type` | mypy 2.4.0 (pinned; `pyproject.toml` config, not strict) on the whole of `backend/libs` + `backend/services` — clean, see below. CI runs it, blocking, after the strict per-surface list in `.github/workflows/ci.yml` |
| Tests | `make test-related`, `make test-changed`, `make test-unit`, `make test-integration`, `make test` | one pytest suite per service (`tests/unit/<service>/`, `tests/integration/<service>/`), each run in **that service's image** (plus the cached test tooling, `tests/test-image.Dockerfile`) — no single image can import every service. Suites run in parallel (`TEST_JOBS=1` to serialise), and the api, worker_agent and ml_forecast unit suites on four pytest-xdist workers each (two workers, one suite at a time, and 3 CPUs per suite when the Docker daemon has 8 GiB or less — the laptop OrbStack VM also runs the cluster) (`PYTEST_ARGS="-n 0"` for one process, e.g. with `-s`; a parametrized id must not be random, or the workers collect different tests); `make test-related` runs only the test files the changes since `main` touch (changed tests, tests importing a changed module, an api module's `test_<module>*.py`) — use it while iterating; `make test-changed` runs those suites whole; `make test` before a merge. Test paths in `PYTEST_ARGS` replace the suite directory. **Host Python is 3.10, the service images run 3.12**: never run tests with the host interpreter (`tests/run_suites.py` only drives docker). One suite: `make test-unit UNIT_SUITES=worker_agent:worker-agent` |
| Dead code | `make deadcode` | vulture (python, in the dev-tools image, `min_confidence = 60`, the generated ORM excluded, vetted exceptions with their reason in `backend/.vulture_whitelist.py`, set in `pyproject.toml`) + knip (frontend, run from the root by `knip.json` so the hoisted binaries resolve); both run and the target fails if either finds something; CI blocks on both |
| Frontend | `make frontend-lint`, `make frontend-test` | `frontend-lint`: tsc in strict mode (the base `tsconfig.json`), prettier `--check` and knip, each blocking in CI; `frontend-test`: vitest. There is **no ESLint**: the config was v8-format, unreferenced and never ran, so it and its five devDeps were removed. Correctness is tsc's job, style is prettier's, unused code is knip's. Reintroducing ESLint means a flat `eslint.config.js`, an npm script and a CI step — all three or none |
| End-to-end | `make e2e` | `pytest -m e2e` against the **deployed dev cluster** over its LAN NodePorts (override with `E2E_KONG_URL` / `E2E_KEYCLOAK_URL`); `E2E_USER` / `E2E_PASS` from the environment. It **writes data**: agent turns create conversations. Needs the `seed_demo` data. See `tests/README.md` |
| Serving benchmark | `make bench` | TTFT / decode / throughput per LLM role against the GPU tiers (`model/bench/`). Needs `LLM_MAIN_BASE_URL` + `LLM_FAST_BASE_URL` reachable; pass args with `BENCH_ARGS="…"`. Measures cost, not quality — `model/eval` owns quality |
| Serve agent-main | `make vllm-main` | on the GPU host: serves `deploy/docker/vllm/<VLLM_MAIN>.args` (default `qwen3.6-35b-a3b`; `qwen4-35b-a3b` the Qwen4 trial) as `agent-main` on `:8001`, stopping, never removing, the container there, so going back is a `docker start`; waits for `/v1/models` (`VLLM_WAIT_S`). LiteLLM is unchanged: switch the roles' profiles with `LLM_ROLE_MODELS`. Mounts the module's own NVIDIA libraries while `/tmp/nvidia-595.91` exists (driver mismatch until a reboot). RUNBOOK §11 |
| Serving gate | `make bench-gate` | judges a bench report against `model/bench/thresholds.json`. Exit 0 pass / 1 fail / **2 inconclusive** — 2 means a budget could not be judged (shared GPU, missing metrics), re-run rather than widen |
| SQL expert ablation | `make sqlgen-ablation` | what each way of writing SQL (skeleton, examples, divide; all three is production) earns on a Data Space's eval set, with the served model, in the worker pod (`worker_agent/sqlgen/ablation.py`): answered, correct, precision, mean confidence of right and wrong answers. `ABLATION_ORG`, `ABLATION_SPACE` (default `DS-AW`), `ABLATION_AS`, `ABLATION_SET` (default its eval set "Câu hỏi AdventureWorks"), `ABLATION_ARGS` (`--limit N`, `--variants all,divide`, `--json`). Writes only query runs |
| Agent eval | `make agent-eval` | the agent (`worker_agent/agentic/evaluate.py`) on a Data Space's eval set, in the worker pod, scored by the eval runs' own scorer; per engine (`--engines router,agentic`: since wave 2 of 25/11/2026 every question is the agent's, so both are the production handler, two labels; there is no `governed` engine): passed, values right in any order, answered, mean steps, tokens, seconds, under a first line naming the model profile the planner and responder ran on (`models` in `--json`). `AGENT_EVAL_ORG` (id), `AGENT_EVAL_AS` (username), `AGENT_EVAL_SPACE` (default `DS-AW`), `AGENT_EVAL_ARGS` (`--set`, `--limit N`, `--offset N`, `--json`, `--concurrency N`: items asked at once, the report in the set's order; 1 by default). Writes what asking writes: a conversation, question, answer and run per item and engine |
| Eval case proposals | `make eval-propose` | DA-05: draft eval cases from a Data Space's certified metrics (`worker_agent/eval_proposals.py`, in the worker pod): per metric its last complete year in total, cut by one of its dimensions (whole when ≤ 12 members, top 3 otherwise), and one member in one quarter; the answer is the real compiler's, read as `EVAL_PROPOSE_AS`; the model only words the question and a wording that drops the year, quarter or member is replaced by a plain one. `EVAL_PROPOSE_ORG`, `EVAL_PROPOSE_SPACE` (default `DS-AW`), `EVAL_PROPOSE_OUT`, `EVAL_PROPOSE_ARGS` (`--per-metric N`, `--metrics A,B`, `--seed N`, `--no-model`). Every case is `verification_status: draft`: a person reviews the YAML, then `make eval-cases-import`. Writes only query runs |
| Golden eval | `make golden-eval` | EV-09: the golden cases of `model/eval/cases/golden/<GOLDEN_SET>/` (default `tlc`, Data Space `DS-TLC`; `aw` is DS-AW's conversation of 24/11, five turns replayed with their history) asked through the real `POST /v1/questions` on the cluster's NodePorts as a person (`EVAL_USER`/`EVAL_PASS`, or `EVAL_ACCESS_TOKEN`), scored by `model/eval/scorers/golden.py`: each case's rubric (§4 of `docs/design/evaluation.md`) and expected action, the trust code against the one allowed, causal wording; every row keeps `answer_id`, `trust_code`, `receipt_id`. `GOLDEN_ARGS` (`--case ID`, `--limit N`, `--no-judge`), report in `GOLDEN_OUT`. Writes what asking writes |
| Confidence calibration | `make calibrate` | EV-19 (`docs/design/evaluation.md` §9): how often a producer is right at each raw confidence (`model/eval/calibrate.py` over `backend/libs/calibration`, standard library, in the api image). `CALIBRATE_PRODUCER` `sqlgen_vote` (report of `make sqlgen-ablation ABLATION_ARGS="--variants all --json"`; the rule reading's `understanding` producer is gone with the rule path), `CALIBRATE_FROM` (the report file), `CALIBRATE_ARGS` (`--json`, `--write <map.json>`, `--r-answer`, `--r-review`; AE-23: `--revote` compares the vote by way of writing with the count vote on an ablation of all four variants, `--write-weights backend/libs/calibration/maps/sqlgen_vote.json` writes the weights the worker reads). Prints the raw score's ECE/Brier/AURC, the coverage and error of the bars in the code today, the cross-fitted calibrated map and the bars an accepted risk would set. Writes nothing unless `--write` |
| Review a space in one pass | `make approve-space-submit`, `make approve-space` | `services/api/modules/inbox/approve_space.py` in the api pod as `APPROVE_AS`, through the routes the screen uses: `approve-space-submit` sends every draft metric version of `APPROVE_SPACE` to preview (the worker opens each `metric_change` proposal a minute later), `approve-space` accepts every open proposal the route lets `APPROVE_AS` accept (maker-checker, BR-119 second step, BR-28 regressions still hold) and lists those left for a person. A list only unless `APPROVE_APPLY=1`; `APPROVE_KINDS` narrows it. A person still decides (invariant 5): the lot at once, after reading the list |
| Eval set YAML | `make eval-cases-import` | EV-08: a golden eval set as YAML (`services/api/modules/eval/cases_yaml.py`: question, expected, and the golden fields `expected_action`, `failure_category`, `rubric`, `verification_status`, `snapshot_ref`) loaded into a Data Space's eval set in the api pod. `EVAL_CASES_ORG` (id), `EVAL_CASES_SPACE` (code), `EVAL_CASES_AS` (username), `EVAL_CASES_FILE`; a dry run unless `EVAL_CASES_APPLY=1`. Item ids derive from the case ids, so a reload updates the same rows, retires a case that left the file and emits `eval_item.answer_changed` for a changed answer |
| Semantic model YAML | `make semantic-export`, `make semantic-import` | a Data Space's entities, dimensions, measures, relationships and metrics as MetricFlow-shaped YAML, with its synonyms and business glossary (the terms the agent's planner reads, `worker_agent/agentic/glossary.py`) (`services/api/modules/context/semantic_yaml.py`), run in the api pod. `SEMANTIC_ORG` (id), `SEMANTIC_SPACE` (code), `SEMANTIC_AS` (username), `SEMANTIC_FILE`; import is a dry run unless `SEMANTIC_APPLY=1` and approves nothing: relationships, synonyms and glossary terms stay `pending_review`, metrics get draft versions |
| Document retrieval eval | `make eval-retrieval` | runs `model/eval/cases/retrieval.jsonl` through the real `retrieve` in the worker-agent pod (`documents/retrieval_eval.py`): recall@1/3/10, MRR, not-found accuracy, forbidden (expired/replaced) rate, per tag. `RETRIEVAL_ORG` (id), `RETRIEVAL_SPACE` (code, default `DS-AW`), `RETRIEVAL_ARGS` (`--rewrite model`: each question, a follow-up with its `history`, first written as one sentence by the model, as `search_documents` does). The report names the halves that ran — a keyword-only run is not the full stack's baseline. The cases are over the DS-AW corpus (`deploy/docker/adventureworks-docs/`); their quotes and validity are held by `tests/integration/worker_agent/test_adventureworks_retrieval.py` |
| Test dataset | `make adventureworks` | AdventureWorksDW, the dataset the product is tested on (no industry demo data): fetched at the pinned commit of `tests/e2e/adventureworks/sources.json`, converted to PostgreSQL and loaded into the cluster's `adventureworks_dw` for the `DS-AW` Data Space; its model is `deploy/docker/semantic/ds-aw.yaml`, reconciled metric by metric in `tests/integration/worker_agent/test_adventureworks_reconciliation.py`. Its documents: `make adventureworks-documents` regenerates `deploy/docker/sql/v3-adventureworks-documents.sql` from `deploy/docker/adventureworks-docs/` with worker-document's own extractor and chunker |
| Real-data dataset | `make tlc` | NYC TLC Trip Record Data, the real dataset of the `DS-TLC` Data Space (snapshot `TLC-2024Q1`: yellow trips Jan–Mar 2024, green Jan–Mar 2023 and 2024, the zone table, the two data dictionaries), every file pinned by sha256 in `tests/e2e/tlc/sources.json`, cached in `TLC_CACHE` and loaded as published, bad rows included, into the cluster's `tlc_trips` (`tests/e2e/tlc/load.py`, ~40 s). nyc.gov terms: internal evaluation only, not redistributed |
| Real-data reconciliation | `make tlc-reconcile` | EV-03: each DS-TLC metric (`deploy/docker/semantic/ds-tlc.yaml`), compiled by the real compiler, against the hand-written SQL of `ds-tlc-reference.yaml`, both run on the cluster's `tlc_trips` from the worker pod (`worker_agent/semantic/reconcile.py`); `RECONCILE_ORG` (id). Reads only; exit 1 on a difference or a metric with no check |
| Golden TLC cases | `make tlc-cases` | EV-05: the 60 golden DS-TLC cases (`model/eval/cases/golden/tlc/*.jsonl`, their source) have their gold SQL run on the cluster's `tlc_trips` (`reconcile --sql`), values and `result_sha256` written back (`sql_run_on_snapshot`), and `deploy/docker/eval/ds-tlc-cases.yaml` regenerated (`tests/e2e/tlc/cases.py`); load it with `make eval-cases-import EVAL_CASES_SPACE=DS-TLC EVAL_CASES_FILE=deploy/docker/eval/ds-tlc-cases.yaml`. Edit the JSONL, never the YAML |
| TLC documents | `make tlc-documents` | EV-05: the two TLC data dictionaries (pinned in `tests/e2e/tlc/sources.json`, cached by `make tlc`, kept out of the repo by their terms) uploaded to DS-TLC's collection `tlc-dictionaries` through the upload route's own code, in the api pod, as `TLC_DOCUMENTS_AS` (`api/modules/document/import_files.py`); worker-document reads and indexes them. A file already there is answered by its document. Writes the cluster |
| TLC tables | `make tlc-tables` | BR-102: only an enabled table enters the context and can be asked of, and the seed leaves DS-TLC's scanned tables disabled, so the exploratory SQL path saw none. This enables every scanned table of the source through `POST /v1/sources/{id}:activate`'s own code (`services/api/modules/catalog/activate_tables.py`, in the api pod) as `TLC_DOCUMENTS_AS`, who must hold the route's A2 capability; the source's schedules stay as they are. `--table schema.table` names a subset, and the tables left out are disabled, as on the screen |
| Deleted sources' secrets | `make purge-deleted-sources` | deleting a source purges its write-back account in OpenBao, deleting a connection its account (`writeback-`/`account-` paths under `tenants/<org>/sources/<id>/`, all versions) after the commit; this sweeps what one deleted before that, or while OpenBao failed, left behind (`services/api/modules/catalog/purge_deleted.py`, in the api pod). `RECONCILE_ORG` (id); a list unless `PURGE_APPLY=1`. The api's policy lists and deletes that metadata and still reads no secret |
| Licences | `make licenses` | PL-15: every package the service images (last built) and the frontend's lock ship, with its licence, into `THIRD-PARTY-NOTICES.md` (commit it with a requirements change); fails on a forbidden licence (AGPL, SSPL, Elastic, BUSL, Commons Clause, non-commercial; `tools/licenses.json` holds the policy and vetted exceptions). CI runs the same check per service and on the npm lock |
| Backups | `make restore-drill` | the CronJobs `postgres-backup` (every database the stack writes, plus the roles) and `store-backup` (MinIO mirror as a read-only user, Qdrant snapshots), RUNBOOK §9a. The drill restores the latest backups into throwaway pods of the current kubectl context and compares them with the live stores; nothing live is written (`RESTORE_DRILL_ARGS=--keep` leaves the pods). OpenBao has no backup yet |
| Bake-off labelling | `make labelstudio`, `make bakeoff-render`, `make bakeoff-gold`, `make bakeoff-agree` | ground truth of the 30 Docling bake-off documents (PoC-1, DI-01): Label Studio 1.23.2 (pinned by digest) on `127.0.0.1:LABELSTUDIO_PORT`, its data in `LABELSTUDIO_DATA`, the documents in `BAKEOFF_DOCS` (both outside the repo); `bakeoff-render` makes page images, the tasks and `tests/data/docs-bakeoff/sources.json`; `bakeoff-gold EXPORT=… ANNOTATOR=…` checks one annotator's export and table sheets and writes nothing if anything is off; `bakeoff-agree A=… B=…` lists where two annotators differ (exit 1). Guide: `model/eval/docs/labelstudio/README.md` |
| SEC dataset | `make edgar`, `make edgar-verify` | EV-02: SEC EDGAR reports of the 20 companies of `tests/e2e/edgar/scope.json`, FY2021–2024 (10-K, 10-Q and their amendments, each `/A` linked to the filing it `supersedes`), as filed: primary inline XBRL + `MetaLinks.json`, `companyfacts`, FSDS quarters cut to the CIKs, as Parquet in `EDGAR_CACHE` (~2 GB first time), the manifest `edgar-<snapshot>.manifest.json` in `model/eval/snapshots/` (`tests/e2e/edgar/collect.py`, dev-tools image). `EDGAR_USER_AGENT="<Company> <email>"` from the environment (fair access, ≤ 10 req/s); `EDGAR_ARGS` (`--cik`, `--fy-from/--fy-to`, `--filed-to`, `--rate`, `--snapshot`). A 403 stops the pull; same id, other content: refused. `edgar-verify` lists the sources EDGAR changed since |
| Real-data snapshot (alternative) | `make nyc311-snapshot`, `make nyc311-drift` | NYC 311 (erm2-nwe9) pulled into a fixed, hashed snapshot for the real-data evaluation (`tests/e2e/nyc311/collect.py`, standard library): rows in `NYC311_CACHE` outside the repo (terms to be confirmed), the manifest in `model/eval/snapshots/`. `NYC311_SNAPSHOT` (default `S3-2025Q1`), `NYC311_START`, `NYC311_END`, `SOCRATA_APP_TOKEN` from the environment. Same id, other rows: refused. The portal answered 403 to the dev machine on 16/11/2026: pull from a host it accepts |
| Frontend API types | `make api-types` | dumps the api's OpenAPI to `frontend/src/lib/v1/openapi.json` and generates `schema.ts` (`frontend/scripts/api-types.mjs`, openapi-typescript: a defaulted field is required in an answer, optional in a request body); rerun when an api schema changes, never edit either file. `lib/v1` calls the api through the typed `api.GET('/v1/…')` of `client.ts` |
| Schema files | `make schema-check` | regenerates `definitions.json`, the DDL (`backend/alembic/sql`) and the ORM (`backend/libs/dataagent_db/models`) from `backend/schema/csdl/source/` in the dev-tools image and fails if any differs from git: those files are never edited by hand (`docs/design/database.md` §1, §8.2). CI runs it in `python-lint` |
| Design coverage | `make design-checklist`, `make design-audit` | what of the V3 system design exists: `docs/design/checklist/coverage.md`, generated from the design snapshot, code evidence and `docs/design/checklist/status.tsv`. Tag a test with the acceptance criterion it proves (`pytest.mark.req("AC-01-01-04")`), declare what code cannot show in `status.tsv`, regenerate in the same commit; CI fails a stale file or a status the evidence contradicts (`docs/design/checklist/README.md`) |
| Deploy | `make deploy-local` (OrbStack), `make deploy` (full stack) | Ansible is the only deploy path. The local cluster runs only the V3 slice: use `make deploy-local`. The git diff since the last deploy picks **which** images to rebuild, but each is built from the **working tree**, uncommitted edits included: to ship exactly a commit, deploy from a clean worktree. Check which branch the cluster runs first (`~/.dataagent-deploy/k8s-local/last_deployed_sha.txt`). `LLM_ROLE_MODELS='{"responder":"claude-opus-5-5"}'` points LiteLLM roles at models of `deploy/docker/litellm/models.yaml` for that deploy only (inventory `litellm_role_models` to keep it; unset = today's Qwen3.6-35B-A3B; RUNBOOK "Đổi model cho agent"). See `deploy/rollout/README.md` |
| Dev loop / production render | `make tilt`, `make k8s-render` | `make tilt` (Tiltfile) rebuilds only the service image you edit and syncs the frontend into the running Vite server, on top of the base layer `make deploy-local` laid down. Production is meant to be deployed by Argo CD from `deploy/k8s/overlays/production` (Kustomize over `deploy/k8s/production`; `deploy/k8s/argocd/README.md`): `make k8s-render` builds the overlay and fails while an `__INSTALL_VALUE__` is left. Ansible still owns secrets, OpenBao and the hosts until those move |

### Gate state

Measured on 18/12/2026 (ruff 0.6.9, mypy 2.4.0 in the dev-tools image): `ruff check .`,
`ruff format --check .` and whole-tree `mypy backend/libs backend/services` report **zero**
findings; a new finding is yours to fix, not pre-existing.

`make test-unit` and `make test-integration` are green (18/12/2026). A failing test is a real
regression — fix it or explain it, do not wave it through as pre-existing.

**GitHub CI is green** (all 20 jobs on `main` at 74c168a0, 18/12/2026) and runs on Python 3.12,
each job with the packages it imports; whole-tree mypy blocks. A red job is a regression.
Each job runs only when its part changed (the `changes` job's path filter; a change to
`ci.yml` runs all), and a run on `main` is never cancelled by the next push, so every push is
checked. A part's gates are then `make` targets of that part: run them before pushing.

## 2. Before you delete anything

The test suites are green per service, so a test that fails after your change is
evidence against it, and so is a new ruff or mypy finding (§1). When a gate needs a
before/after comparison, compare against a baseline:

```bash
git worktree add --detach /tmp/base <commit-before-your-change>
# run the same command in /tmp/base and in the working tree, diff the summary lines
```

Delete only with evidence: `ruff --select F401,F811,F841`, `vulture`, `knip`, plus a
repo-wide grep for the symbol **and** for its string form (dynamic imports, Kafka topic
names, k8s manifests, shell scripts, docs). Deleted code is recoverable from git —
commented-out code is not allowed to stay.

## 3. Naming

| Thing | Convention | Example |
| --- | --- | --- |
| Python modules, packages, functions, vars | `snake_case` | `warehouse_secrets.py`, `run_input_refine` |
| Python classes | `PascalCase` | `AnalyticalSlots` |
| Private helpers | leading `_`, module-local; do **not** re-export them from `__init__.py` | `_parse_source` |
| React components | `PascalCase.tsx`, one component per file | `AgentTeamPage.tsx` |
| Hooks | `useThing.ts` | `useAgentStream.ts` |
| Other TS modules | `camelCase.ts` | `apiClient.ts`, `formatVN.ts` |
| Kubernetes manifests, k8s objects, Kafka topics | `kebab-case` | `worker-agent.yaml`, `observation.published` |
| Docs | `SCREAMING-KEBAB.md` at `docs/`, plain ASCII `kebab-case` inside its folders (`docs/README.md` §2) | `docs/RUNBOOK.md`, `docs/design/agent.md` |
| Env vars | `SCREAMING_SNAKE`, prefixed by subsystem | `LITELLM_BASE_URL` |

Container images and k8s objects are kebab (`dataagent/worker-agent`); only Python packages
are snake_case (`services/worker_agent`).

Names say what the thing is, not how it is implemented; no Vietnamese identifiers, no
abbreviations that are not already in the domain (`kb`, `llm`, `dw` are fine).

## 4. Comments and names

Names carry the meaning: a variable, function or constant says what it holds or does without a
comment (`remaining_nodes`, not `budget`; `_finite_number`, not `_number`; no one-letter names
outside a short comprehension). Comments are rare and short, and only for **why**: a hidden
constraint, a workaround (what broke), a surprising choice. Never restate the code, never narrate
history or ticket ids, keep docstrings to a line or three. When you touch a file, shorten the
comments and rename the unclear names you pass; do not leave a note where a better name would do.
Write comments in the language the surrounding file uses.

## 5. Shell scripts

No new `.sh` for orchestration. A new operational step goes, in order of preference:

1. a `make` target,
2. an Ansible task/role (`deploy/rollout/`) — it already owns deploy, secrets, OpenBao,
3. declarative config consumed by an existing tool (Kong → decK, Kafka topics → a topic
   spec, k8s → a manifest/Job),
4. a small Python CLI under the service that owns it.

Bash stays only for host bootstrap that runs before those tools exist. The per-script
plan is §13 "Kế hoạch bỏ script" of [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## 6. Secrets

Never commit secrets. Application secrets live in OpenBao; deploy-time secrets come from
`ansible-vault` (`deploy/rollout/inventories/*/.secrets/`). `.env`, `secrets.env` and
`*.key` stay untracked. When a script needs a credential it reads it from the vault, not
from a literal.

## 7. Repo layout

```
backend/libs        shared libraries (shared, contracts, semantic, indicator, sql_guard, cron;
                    dataagent_db = generated V3 models + scoped_session)
backend/services    one deployable per directory, Dockerfile inside. `api` is the V3 modular monolith
                    (ADR-28, docs/ARCHITECTURE.md §2): every /v1 module goes there, one package per schema,
                    and its routes take their metadata and capability check from the A2 snapshot
                    (catalogue/). worker_agent, worker_ingest, worker_document, crawler, ml_forecast and
                    python_sandbox are the other blocks; every legacy service they replace has been
                    removed (docs/DECISIONS.md D20). A new queue consumer goes into
                    the worker that owns its schema, not into a new service

                    Events go through the outbox (ADR-06, docs/ARCHITECTURE.md §4, docs/RUNBOOK.md §10b): a module writes the
                    event to its <schema>.outbox in the transaction that changes the data, and
                    worker-agent's relay (services/worker_agent/events.py) claims it. Do not add a
                    direct publish after a commit.
                    Concurrent writers of one aggregate lock the parent row (FOR UPDATE) and the
                    "at most one active/published" rules are partial unique indexes
backend/schema      the V3 database generator: design export → definitions.json → DDL and ORM, plus the
                    hand-written routines/ (docs/design/database.md)
backend/alembic     Postgres migrations (the `migrate` image); alembic/sql holds the generated DDL
frontend/src        React app (features/, components/, lib/)
deploy/rollout      the deploy path (k8s-local inventory)
deploy/k8s          manifests: dev/ and production/
deploy/docker       build contexts for the keycloak, kong and setup images; files the
                    ConfigMaps and Jobs read (sql, kong, keycloak, litellm, monitoring)
model/eval          release gate: cases, scorers, thresholds
model/bench         serving benchmark + gate
tests/unit/<service>/, tests/integration/<service>/   one suite per service image
tests/integration/test_*.py                         e2e tests (make e2e)
docs                the only design; start at docs/README.md (index, conventions): PRODUCT,
                    ARCHITECTURE, DECISIONS, BACKLOG, design/<part>.md, specs/, eval/, research/,
                    RUNBOOK, SECURITY
```

## 8. Definition of done

- `make lint` (ruff), whole-tree mypy (`make type`), the strict mypy surfaces and
  `make frontend-lint` clean;
  `make test-unit` (and `make test-integration` when you touched what it covers) green.
- No new `# TODO` without an owner and a follow-up issue.
- Docs updated in the same commit when behaviour, commands or layout change.
- Deleted code is deleted, not commented out.
- Work done in a git worktree ends on `main`: commit it on the worktree's branch as you go
  (never straight to `main` while it is unfinished), and when it passes its gates merge the branch
  into `main`. Nothing finished stays uncommitted in a worktree, and `main` only gets finished work.

## 8b. How a piece of work is done

Standing rules of the owner (16/12/2026), for any non-trivial change:

1. **Half the code, same accuracy.** Aim to cut the lines of what you touch by about half and keep
   accuracy and completeness; report lines before/after. Never at the price of a test (§2 still
   holds: delete only with evidence).
2. **Spec first, reviewable.** Write the spec the owner reviews: goal, design and pattern chosen and
   why, files, invariants, test plan, what is deleted.
3. **Follow system design and design patterns** for code and architecture, and name the pattern.
4. **A cleanup agent** removes redundant code and optimises what the work touched.
5. **A supervisor agent** checks the diff against the spec, these rules and the gates, and returns
   a short notice for the owner (done, risky, needs a decision), relayed in the final reply.

6. **No stale design.** Remove old docs and old design/architecture when work makes them obsolete, in
   the same commit (git history keeps them), so an agent never builds from a design that is gone.
   `docs/` is the only design and follows `docs/README.md` §2: one topic per file, design files say
   what the code does now, a spec in `docs/specs/` waits for the owner's comments before any code
   changes, and is merged into `docs/design/` and deleted when the work is done.
7. **Frontend follows the new design on a popular kit.** Screens come from the current design
   (`docs/design/ui.md`) and are built with Tailwind 4 in shadcn/ui's look behind
   `frontend/src/design-system/` (React Aria for overlay behaviour; HeroUI removed 17/12/2026);
   no other UI kit.

A one-line edit skips 4 and 5.

## 9. Product work (Data Agent V3)

Since 06/10/2026 Data Agent is an enterprise product, not a POC. Any product, agent-core or
frontend work starts at `docs/README.md`: `docs/PRODUCT.md` holds scope (§5) and the invariants
(§9, 1–17, with the code that holds each), `docs/ARCHITECTURE.md` the blocks and their rules,
`docs/design/<part>.md` how each part works, `docs/DECISIONS.md` every decision, and
`docs/BACKLOG.md` only open work: the commit that finishes an item deletes its row and names the ID.

The invariants, in short: the twelve carried over from V2 (immutable raw, structured data never goes
through chunk/embedding, LLM proposes and deterministic checks plus a human decide, point-in-time by
`available_at`, OCC instead of last-write-wins, …) and V3's 13–17 (permissions checked before
generation, a trust label on every answer, query in place by default, an output contract before
execution, a statically validated plan DAG). An old ID still written in code (`R0-…`, `F-…`,
`ADR-V2-…`, `NC-…`) names a decision of that history; `docs/DECISIONS.md` §2 says where it lives now.

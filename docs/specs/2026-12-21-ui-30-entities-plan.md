# UI-30 Entities Through Review — Implementation Plan

Trạng thái: đang làm

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A steward creates, edits and retires a semantic entity on the Semantic models screen, every change taking effect only after a second person accepts its proposal.

**Architecture:** Command via outbox + Proposal (maker-checker), the pattern of `POST /v1/relationships/{id}:retire`. The api writes a `draft` row (create) or nothing but a `pending_change` marker (edit, retire) and emits an outbox event; worker-agent's `semantic_review` checks the key and opens an `entity` proposal holding the new values; `semantic_review.apply` writes them on acceptance with optimistic locking on `updated_at`.

**Tech Stack:** FastAPI + SQLAlchemy async (api `context` module, role `svc_context`), worker-agent event handlers, Alembic, React 19 + TanStack Query (`useV1`), vitest + MSW.

**Spec:** [2026-12-21-ui-30-entities.md](2026-12-21-ui-30-entities.md)

## Global Constraints

- Every change goes through review; agent and compiler read only `status='active'` entities (unchanged readers).
- Routes: `POST /v1/entities`, `PATCH /v1/entities/{key}` (If-Match), `POST /v1/entities/{key}:submit`, `POST /v1/entities/{key}:retire`; capability `steward`, use case `07-02`. Catalogue count in `tests/unit/api/test_catalogue.py` goes from 469 to 473.
- `code` matches `^[A-Za-z][A-Za-z0-9_]{1,63}$`; `name` 1–200 chars after trim; `key_columns` 1–8 distinct columns of the table; `:retire` `reason` required (1–500 after trim).
- One non-`retired` entity per table; a code is never reused (existing `UNIQUE (data_space_id, code)`).
- Table and key are locked (409) on an `active` entity that has a dimension, a measure, or a non-retired metric using it (the "metrics using it" query of `get_entity`); `:retire` refused on the same condition.
- One pending change per entity at a time, `draft` or `active`.
- Proposal kind `entity`; diff `{action: "create"|"update"|"retire", …}`; update diff carries `before`, `after`, `base_updated_at`.
- YAML import (`semantic_yaml.import_model`) skips an entity with a pending change (and its dimensions and measures), counting `semantic_model: skipped_pending`; otherwise unchanged.
- Migration `v3_0100`; schema edited by hand in `backend/schema/csdl/source/tab3b.md` + `definitions.json`, then `gen_ddl`/`gen_orm` in the dev-tools image (never `parse_d4`).
- Any api schema change runs `make api-types` + `make frontend-lint` in the same commit.
- Each task: gates green (`make lint`, `make type-v3`, `make lint-imports`, `make deadcode`, its tests via make targets — never the host Python), rebase on origin/main, push `HEAD:main`. No per-task review (owner rule 20/12). Stage explicit paths; never `git stash`, `git add -A` or reset.
- Commit trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

**Ruling (plan vs spec):** the spec reads open proposals "through inbox's public"; `svc_context` holds no `inbox_read`. Instead the pending state lives on the row: `context.semantic_entity.pending_change jsonb` (`{action, fields, requested_by, requested_at}`), set by the api in the transaction that emits the event, cleared by the worker when the check fails or the proposal is decided. Setting or clearing it never touches `updated_at`. Cost if wrong: one column to drop.

## Review Focus

1. A proposal that ends without `proposal.decided` reaching `apply` (expired) would leave `pending_change` set for good and lock the entity — Task 3 clears it on every `apply` outcome; a test pins that a rejected update clears it.
2. Two stewards PATCH the same `active` entity at once — the second must get 409, not a second proposal: lock the row `FOR UPDATE` before checking `pending_change` (Task 2 test).
3. An update accepted after a YAML import changed the row — `updated_at` moved, so apply fails and the row keeps the import's values (Task 3 test).
4. `PATCH` that sends only `description: null` on an entity with a description — clears it (a change), not a 422 (Task 2 test).
5. A `draft` whose key check failed shows why and can be resubmitted after its data is fixed (`:submit`, Task 2 + Task 4 tests).

---

### Task 1: Schema — `entity` proposal and subject kinds, `check_result`, `pending_change`

**Files:**
- Modify: `backend/schema/csdl/source/tab3b.md`, `backend/schema/csdl/definitions.json`, `backend/alembic/sql/dataagent.sql` (generated), `backend/libs/dataagent_db/models/context.py` (generated)
- Create: `backend/alembic/versions/v3_0100_entity_review.py`
- Modify: `backend/libs/contracts/hitl_subject.py` (add `"entity"`), `frontend/src/features/inbox/subjectRoute.ts` (`entity: { area: 'data', page: 'ENTITIES' }`), `frontend/src/lib/v1/openapi.json` + `schema.ts` (`make api-types`)
- Test: `tests/integration/migrate/test_entity_review.py`

**Interfaces:**
- Produces: `context.SemanticEntity.check_result: Any | None`, `context.SemanticEntity.pending_change: Any | None`; `inbox.proposal.kind` accepts `'entity'`; `hitl.subject_kind` accepts `'entity'`; `SubjectKind` includes `"entity"`.

- [ ] **Step 1:** Write `test_entity_review.py` (pattern of `tests/integration/migrate/test_ask_an_agent.py`): after upgrade, an `inbox.proposal` row with `kind='entity'` inserts; an `inbox.hitl_request` with `subject_kind='entity'` inserts; `context.semantic_entity` has nullable `check_result` and `pending_change` jsonb columns; downgrade removes both columns and the two CHECKs refuse `'entity'` again.
- [ ] **Step 2:** Run `make test-integration INTEGRATION_SUITES=migrate:migrate PYTEST_ARGS="tests/integration/migrate/test_entity_review.py"` — FAIL.
- [ ] **Step 3:** Edit tab3b.md + definitions.json (column comments in Vietnamese like their neighbours; `pending_change`: "thay đổi đang chờ duyệt: action, fields, requested_by, requested_at; null khi không có"), run gen_ddl/gen_orm, write the migration (CHECK drop/re-add for both enums, two `ADD COLUMN`).
- [ ] **Step 4:** Add `"entity"` to `SubjectKind`; `make api-types`; add the `SUBJECT_PAGE` entry; `make frontend-lint`.
- [ ] **Step 5:** Run the migrate test — PASS; `make lint type-v3 deadcode`.
- [ ] **Step 6:** Commit `feat(schema): entity proposals, their pending change and key check (UI-30)`, rebase, push.

### Task 2: API — create, edit, submit, retire; YAML skips pending

**Files:**
- Modify: `backend/services/api/modules/context/routes_semantic.py` (entity section), `schemas.py`, `semantic_yaml.py`
- Modify: `backend/services/api/catalogue/source/tab4.md`, `a2_endpoints.json`, `a3_contract.json` (regenerate: `docker run --rm -v "$PWD/backend:/app" localhost:5001/dataagent/api:latest python -m services.api.catalogue.build_a3`), `tests/unit/api/test_catalogue.py` (473), `docs/design/checklist/coverage.md` if `make design-checklist` changes it
- Modify: `frontend/src/lib/v1/openapi.json`, `schema.ts` (`make api-types`)
- Test: `tests/integration/api/test_entity_changes.py`, `tests/integration/api/test_semantic_yaml.py`

**Interfaces:**
- Consumes: Task 1 columns.
- Produces:
  - `EntityCreate {code, name, description: str|None = None, primary_dataset_id: UUID, key_columns: list[str]}`; `EntityPatch {name?, description?, primary_dataset_id?, key_columns?}` (only fields set count, `model_fields_set`); `EntityRetire {reason}`.
  - `EntityView` adds `pending_change: EntityPendingChange | None` (`action: Literal["create","update","retire"]`, `fields: dict[str, Any]`, `requested_at: datetime`) and `check_result: dict[str, Any] | None`.
  - Outbox events on aggregate `semantic_entity` id: `entity.created` `{entity_id, data_space_id}`; `entity.change_requested` `{entity_id, data_space_id, requested_by, before, after, base_updated_at}`; `entity.retire_requested` `{entity_id, data_space_id, requested_by, reason}`.
  - Operation ids `createEntity`, `updateEntity`, `submitEntity`, `retireEntity`.

- [ ] **Step 1: Failing tests** in `test_entity_changes.py` (fixtures as in `test_context_reads.py`):
  - `test_create_writes_a_draft_and_one_event`: 201, `status == "draft"`, `pending_change.action == "create"`, one `entity.created` outbox row; `GET /v1/entities/{code}` returns it.
  - `test_create_refuses`: parametrized — bad code → 422; code taken (also by a `retired` row) → 409; table of another Data Space → 422; table with a non-retired entity → 409; unknown key column, 0 or 9 columns, duplicate column → 422; caller without `steward` → 403.
  - `test_patch_active_keeps_the_row`: `If-Match` of `updated_at`; 202; row's `name` and `updated_at` unchanged; `pending_change == {action: "update", fields: {"name": …}, …}`; one `entity.change_requested` with `before`/`after`/`base_updated_at`.
  - `test_patch_needs_if_match` → 428; stale If-Match → 412.
  - `test_patch_draft_edits_in_place_and_resubmits`: draft whose `pending_change` was cleared (set it null in the test) → 200, row changed, new `entity.created`.
  - `test_one_pending_change_at_a_time`: second PATCH, `:submit` or `:retire` while `pending_change` is set → 409.
  - `test_table_and_key_locked_when_used`: active entity with a dimension (and separately with a metric on its table) → PATCH `key_columns` 409 naming the counts; PATCH `name` still 202; `:retire` 409.
  - `test_patch_description_null_is_a_change` and `test_patch_without_change_is_422`.
  - `test_submit_only_a_draft_without_pending`: active → 409; draft with cleared pending → 202 + `entity.created`.
  - `test_retire_needs_a_reason` → 422; unused active entity → 202, row still `active`, `pending_change.action == "retire"`.
  - In `test_semantic_yaml.py`, `test_import_skips_an_entity_with_a_pending_change`: entity with `pending_change` set, file changes its name and one of its dimensions → row and dimension unchanged, report counts `skipped_pending` and names the code.
- [ ] **Step 2:** `make test-integration INTEGRATION_SUITES=api:api PYTEST_ARGS="tests/integration/api/test_entity_changes.py tests/integration/api/test_semantic_yaml.py"` — FAIL.
- [ ] **Step 3:** Implement in `routes_semantic.py` with shared helpers (one each): `_entity_for_update(session, principal, data_space, key) -> SemanticEntity` (FOR UPDATE, 404), `_check_table_and_keys(session, data_space, dataset_id, key_columns, *, except_entity: UUID | None)` (columns read from `catalog.DatasetColumn` or whatever `GET /v1/datasets/{id}` reads), `_in_use(session, entity) -> tuple[int, int, int]` (dimensions, measures, metrics — factor the metrics query out of `get_entity` and reuse it there). Etag via the kernel helper the agent PATCH uses. In `semantic_yaml.import_model`, skip `sm` when the existing entity's `pending_change` is not null.
- [ ] **Step 4:** A2 rows in `tab4.md` + `a2_endpoints.json` (group "Lớp ngữ cảnh", capability `["steward"]`, use_cases `["07-02"]`), regenerate a3, count 473; `make api-types`; `tests/screen_audit/apis.yaml` untouched until Task 4.
- [ ] **Step 5:** Tests PASS; `make test-unit UNIT_SUITES=api:api PYTEST_ARGS="tests/unit/api/test_catalogue.py"`; `make lint type-v3 lint-imports deadcode frontend-lint`.
- [ ] **Step 6:** Commit `feat(context): create, edit and retire an entity as a proposal (UI-30)`, rebase, push.

### Task 3: Worker — check, propose, apply

**Files:**
- Modify: `backend/services/worker_agent/semantic_review.py`, `backend/services/worker_agent/proposals.py` (`SUBJECT_OF_PROPOSAL["entity"] = ("entity", None)`)
- Test: `tests/integration/worker_agent/test_entity_review.py`

**Interfaces:**
- Consumes: Task 2 events and payloads; Task 1 columns.
- Produces: handlers `ENTITY_CREATED = "entity.created"`, `ENTITY_CHANGE = "entity.change_requested"`, `ENTITY_RETIRE = "entity.retire_requested"` in `HANDLERS`; `"entity"` in `KINDS`; `apply` branch for `entity`.

- [ ] **Step 1: Failing tests** (pattern of `test_semantic_review.py`, calling the handlers and `apply` directly):
  - `test_created_with_repeating_key_records_the_check_and_proposes_nothing`: `check_result.passed is False`, reason names the table; `pending_change` null; no proposal.
  - `test_created_opens_an_entity_proposal`: proposal `kind == "entity"`, `target_ref == entity.id`, `subject_kind == "entity"`, diff `action == "create"`; `check_result.passed is True`.
  - `test_accepted_create_becomes_active_and_loads`: `status == "active"`, `pending_change` null, `semantic.loader.load` sees it.
  - `test_accepted_create_fails_when_the_table_was_taken`: another non-retired entity on the table meanwhile → `apply` returns False, row stays `draft`.
  - `test_rejected_create_stays_draft` with `pending_change` cleared.
  - `test_accepted_update_writes_after`; `test_update_after_the_row_moved_fails` (bump `updated_at` between propose and apply → False, row unchanged, `pending_change` cleared); `test_rejected_update_clears_pending`.
  - `test_accepted_retire`; `test_retire_fails_when_a_metric_now_uses_it`.
- [ ] **Step 2:** `make test-integration INTEGRATION_SUITES=worker_agent:worker-agent PYTEST_ARGS="tests/integration/worker_agent/test_entity_review.py"` — FAIL.
- [ ] **Step 3:** Implement: create handler reuses `_unique_keys` and `_record_check` (check_result on `SemanticEntity`) and `_open` (no eval run, `eval_run_id=None`); change handler re-checks keys only when table or keys change; titles "Thực thể mới <name>", "Sửa thực thể <name>", "Ngừng dùng thực thể <name>". `apply` for `entity` locks the row, branches on `_requested(proposal)["action"]`, clears `pending_change` on every path that finds the row, never sets `updated_at` on a rejection. The "in use" check for retire is a worker-side query equivalent to Task 2's `_in_use` (dimensions, measures, metrics on the table or using its dimensions).
- [ ] **Step 4:** Tests PASS; `make test-related`; `make lint type-v3 lint-imports deadcode`.
- [ ] **Step 5:** Commit `feat(worker): entity proposals are checked, opened and applied (UI-30)`, rebase, push.

### Task 4: Frontend — create, edit, retire on the Semantic models screen; docs

**Files:**
- Modify: `frontend/src/lib/v1/semanticLayer.ts` (client calls + model mapping: `status`, `pending_change`, `check_result`, `id`), `frontend/src/features/semantics/EntityModelPage.tsx`, `frontend/src/routes.tsx` (ENTITIES takes an optional id), `frontend/src/mocks/semanticLayer.ts`
- Create: `frontend/src/features/semantics/EntityDialog.tsx`, `frontend/src/features/semantics/entityChanges.test.tsx`
- Modify: `tests/screen_audit/apis.yaml` (the four routes on ENTITIES)
- Docs: `docs/design/ui.md` (Semantic models line), `docs/design/api.md` (entity routes and their review), `docs/DECISIONS.md` D108 (entity changes wait in the proposal and `pending_change`; table and key locked once used; YAML skips pending), `docs/BACKLOG.md` (delete UI-30, add UI-36 "Tạo và sửa chiều, measure của thực thể"), delete the spec and this plan.

**Interfaces:**
- Consumes: Task 2 operation ids and schemas via `api.POST('/v1/entities')`, `api.PATCH('/v1/entities/{key}')`, `:submit`, `:retire`.
- Produces: `createEntity(body)`, `updateEntity(key, patch, etag)`, `submitEntity(key)`, `retireEntity(key, reason)` in `semanticLayer.ts`; `EntityDialog({ mode: 'create' | 'edit', entity?, locked?: string, onClose })`.

- [ ] **Step 1: Failing tests** in `entityChanges.test.tsx` (MSW):
  - steward sees "Tạo thực thể"; non-steward does not;
  - create dialog posts `{code, name, description, primary_dataset_id, key_columns}` with the picked table and columns;
  - "Sửa" on an entity in use shows table and key disabled with the lock reason, and sends only changed fields with `If-Match`;
  - an entity with `pending_change` shows "Đang chờ duyệt: …", Sửa and Ngừng dùng disabled;
  - a draft node renders dashed with "nháp · chờ duyệt"; a failed draft shows `check_result.reason` and "Gửi duyệt lại" calls `:submit`;
  - "Ngừng dùng" requires a reason; retired entities are not drawn;
  - `/data/entities/<id>` focuses the entity with that id.
- [ ] **Step 2:** `make frontend-test` — FAIL.
- [ ] **Step 3:** Implement; `SubjectRequests` with `subjectKind="entity"` in the aside; React Aria overlays via `design-system/Dialog`; copy in Vietnamese as in the spec §3.3.
- [ ] **Step 4:** `make frontend-test frontend-lint deadcode`; `make test-unit UNIT_SUITES=repo:dataagent/dev-tools:local`.
- [ ] **Step 5:** Docs as listed; spec and plan deleted; commit `feat(frontend): create, edit and retire entities on Semantic models; docs (UI-30)`, rebase, push.

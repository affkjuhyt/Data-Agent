# UI-36 Entity Dimensions and Measures — Implementation Plan

Trạng thái: đang làm

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A steward adds, edits and removes an entity's dimensions and measures on Semantic models, through the entity's own review, with expressions locked once a certified metric uses them.

**Architecture:** Aggregate: the entity is the root; its dimensions and measures change only through it. A draft entity's parts are written directly (the loader ignores non-active entities' parts); an active entity's parts change as a `pending_change` with `action: "parts"`, checked and proposed by worker-agent's `semantic_review`, applied all-or-nothing with OCC — the UI-30 machinery (`docs/design/api.md` §8.1, D111).

**Tech Stack:** FastAPI + SQLAlchemy (api `context`, `svc_context`), sqlglot, worker-agent handlers, React 19 + TanStack Query, vitest + MSW.

**Spec:** [2026-12-21-ui-36-entity-parts.md](2026-12-21-ui-36-entity-parts.md)

## Global Constraints

- Route `POST /v1/entities/{key}/parts`, body `{dimensions: [op], measures: [op]}`, ≥1 op, `If-Match` of the entity; capability `steward`, use case `07-02`; catalogue count +1 (read the current count in `tests/unit/api/test_catalogue.py`).
- Op: `{op: "add"|"update"|"remove", code, …}`. Dimension fields `name, expression, is_time`; measure fields `name, expression, aggregation, additivity, unit`. `update` carries `before` (the values it was read with) for OCC. At most one op per code across both lists (422).
- `code` `^[a-z][a-z0-9_]{1,63}$`, unique in the Data Space across dimensions and measures (existing `UNIQUE (data_space_id, code)` per table; check both); `name` 1–200 after trim; `aggregation` ∈ sum, count, count_distinct, avg, min, max, last; `additivity` ∈ full, semi, none.
- Expression: parses with sqlglot in the source's dialect and reads only columns of the entity's primary table; a measure expression that does not aggregate is stored as `agg(expr)` (reuse `semantic_yaml.measure_expression` logic, `last` needs its own aggregate).
- Draft entity without a pending change: write directly, bump the entity's `updated_at`, 200 + `EntityDetail`, no event. Active: no table write, `pending_change {action: "parts", fields: {dimensions, measures}, request_id, requested_by, requested_at}`, emit `entity.change_requested` with `action: "parts"`, 202. Pending change present (any status): 409.
- Lock (approach A): in use = a non-retired metric whose `certified` or `pending_review` version names the measure code in its expression, or the dimension in `allowed_dimensions` / `filters`, or the metric's `time_dimension_id` is the dimension. In-use measure: only `name`, `unit` change (409 otherwise; `additivity` stays with the `measure_additivity` proposal). In-use dimension: only `name`.
- Remove refused (409) when any non-retired metric version (draft included) uses it, or for a dimension: a synonym `active`/`pending_review` targeting it or its values, a business condition leaf naming its code, a child dimension (`parent_dimension_id`). `value_index` rows cascade (accepted).
- Worker check before proposing: per add/update op run read-only `SELECT <expr> FROM <table> LIMIT 1` on the source as the requester (as `_unique_keys` does); failure → `check_result {passed: false, reason}` naming the code, clear `pending_change` (matching `request_id`), no proposal. A draft's create proposal also checks its parts' expressions.
- Apply `parts`: lock entity, match `proposal_id`, re-check every `before` and the in-use rules, write all ops in one transaction or none (`False` → `apply_failed`); bump the entity's `updated_at`.
- Loader: dimensions and measures only of the `active` entities it read.
- Gates per task: `make lint type-v3 lint-imports deadcode`, its tests via make targets (never host Python), `TEST_JOBS=1` (OrbStack VM short of memory), `make api-types` + `make frontend-lint` with any api schema change; rebase origin/main; push `HEAD:main`. No per-task review. Stage explicit paths; never `git stash`, reset or `git add -A`. Trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. A measure added and its metric certified while the remove proposal waits — apply must refuse (Task 3 test `test_remove_fails_when_a_metric_now_uses_it`).
2. Two ops on one code in one submission (`add x` + `remove x`) — 422, never applied half (Task 2 test).
3. A dimension expression valid SQL but naming a column of another table (`other.region`) — 422 at the api (Task 2 test).
4. A form opened before another steward's accepted change — stale `before` → `apply_failed`, nothing written (Task 3 test).
5. A draft entity's dimension is invisible to the agent until the entity is accepted (Task 1 test, loader).

---

### Task 1: Loader reads only active entities' parts

**Files:** Modify `backend/services/worker_agent/semantic/loader.py` (~L151-161). Test: `tests/integration/worker_agent/test_entity_review.py` (or the loader's own test file if one exists).

- [ ] **Step 1:** Test `test_loader_ignores_parts_of_entities_that_are_not_active`: a draft and a retired entity each with one dimension and one measure; `load(session, space)` exposes neither (its dimension list for the planner and its layer's measures/dimensions), while an active entity's parts are there.
- [ ] **Step 2:** Run `make test-integration TEST_JOBS=1 INTEGRATION_SUITES=worker_agent:worker-agent PYTEST_ARGS="<file>::<test>"` — FAIL.
- [ ] **Step 3:** Filter both queries with `entity_id.in_(<ids of the active entities already read>)`.
- [ ] **Step 4:** Test PASS; `make test-related TEST_JOBS=1` limited by `PYTEST_ARGS` to the worker semantic tests if the full run is long; gates.
- [ ] **Step 5:** Commit `fix(semantic): the layer reads only active entities' dimensions and measures (UI-36)`, rebase, push.

### Task 2: API — `POST /v1/entities/{key}/parts`

**Files:** Modify `backend/services/api/modules/context/routes_semantic.py`, `schemas.py`, `common.py`; catalogue `source/tab4.md`, `a2_endpoints.json`, a3 (regenerate in the api image: `docker run --rm -v "$PWD/backend:/app" localhost:5001/dataagent/api:latest python -m services.api.catalogue.build_a3`), `tests/unit/api/test_catalogue.py`; `frontend/src/lib/v1/openapi.json`, `schema.ts`. Test: `tests/integration/api/test_entity_parts.py`.

**Interfaces:**
- Produces: schemas `DimensionOp`, `MeasureOp`, `EntityParts {dimensions: list[DimensionOp], measures: list[MeasureOp]}`; `EntityDimension`/`EntityMeasure` gain `expression`, `in_use: bool`, (dimension) `is_time`, (measure) `aggregation`, `additivity`, `unit`; operation id `updateEntityParts`; `common.parts_in_use(session, entity) -> dict[str, InUse]` with `InUse(locked: bool, removable: bool, reasons: list[str])` keyed by code; the `entity.change_requested` payload with `action: "parts"`, `fields: {dimensions, measures}` (ops as sent, measure expressions normalised).

- [ ] **Step 1:** Tests: draft writes directly (rows exist, entity `updated_at` moved, no outbox event); active sets `pending_change.action == "parts"`, no rows changed, one event; 422 cases parametrized (bad code, code taken by a measure or a dimension, two ops on one code, unparsable expression, column of another table, bad aggregation, empty body); in-use measure: update `expression` 409, update `name` 202; in-use dimension update `is_time` 409; remove of a dimension with an active synonym 409, with a draft metric version using it 409; pending change → 409; no If-Match → 428; non-steward 403; detail shows `in_use` and the locked reasons.
- [ ] **Step 2:** `make test-integration TEST_JOBS=1 INTEGRATION_SUITES=api:api PYTEST_ARGS="tests/integration/api/test_entity_parts.py"` — FAIL.
- [ ] **Step 3:** Implement on UI-30's helpers (`_entity_for_update`, `_refuse_pending`, `_propose`, the If-Match helper). Column check reads the dataset's columns as `_check_table_and_keys` does; expression columns via sqlglot `exp.Column` nodes (a qualified column whose table is not the primary table's name → 422).
- [ ] **Step 4:** Catalogue row (group "Lớp ngữ cảnh", `["steward"]`, `["07-02"]`), a3, count; `make api-types`; tests PASS; gates incl. `make frontend-lint`.
- [ ] **Step 5:** Commit `feat(context): an entity's dimensions and measures change through it (UI-36)`, rebase, push.

### Task 3: Worker — check and apply `parts`; inbox wording

**Files:** Modify `backend/services/worker_agent/semantic_review.py`, `backend/services/api/modules/inbox/describe.py`. Test: `tests/integration/worker_agent/test_entity_parts_review.py`, the describe test next to the entity one in `tests/integration/api/test_inbox_eval.py`.

**Interfaces:** Consumes Task 2's event payload and `pending_change` shape. Produces the `parts` branch of `entity_change_requested` and `_apply_entity`, and a create proposal whose diff lists the draft's dimensions and measures.

- [ ] **Step 1:** Tests: an expression that fails to run → `check_result.passed is False` naming the code, no proposal, `pending_change` null; a good change opens an `entity` proposal with `diff.action == "parts"`; accepted → rows added, updated, removed, entity `updated_at` moved, loader sees the new dimension; stale `before` → `apply_failed`, nothing written; `test_remove_fails_when_a_metric_now_uses_it`; rejected → nothing written, marker cleared; a draft's create proposal fails its check when one of its measures does not run; describe lists each op ("Thêm measure x: SUM(y)", "Sửa chiều z: tên a → b", "Bỏ measure w").
- [ ] **Step 2:** Run the two files — FAIL.
- [ ] **Step 3:** Implement; reuse `_unique_keys`'s source and `run_query` path for the expression run; the in-use re-check calls the same rules as Task 2 (worker-side query; keep one definition per side).
- [ ] **Step 4:** Tests PASS; gates.
- [ ] **Step 5:** Commit `feat(worker): an entity's parts are checked, proposed and applied (UI-36)`, rebase, push.

### Task 4: Frontend and docs

**Files:** Create `frontend/src/features/semantics/EntityParts.tsx`, `entityParts.test.tsx`; modify `EntityModelPage.tsx`, `lib/v1/semanticLayer.ts`, `mocks/semanticLayer.ts`. Docs: `docs/design/api.md` §8.1, `docs/design/ui.md` (Semantic models line), `docs/DECISIONS.md` (next free id: dimensions and measures change through their entity; expression locked once certified or reviewed metrics use it), `docs/BACKLOG.md` (delete UI-36), delete the spec and this plan.

**Interfaces:** Consumes `updateEntityParts` and the detail's `in_use`/reasons.

- [ ] **Step 1:** Tests: steward sees add/edit/remove on both lists, non-steward none; ops gather in "Thay đổi chưa gửi" and one "Gửi duyệt" posts them together with If-Match (draft: button "Lưu"); an in-use measure's expression field is disabled with "Chỉ số <mã> dùng measure này — tạo measure mới rồi phiên bản chỉ số mới"; remove disabled with its reason; `pending_change.action == "parts"` lists the waiting ops and disables editing; a failed `check_result` shows its reason.
- [ ] **Step 2:** `make frontend-test` — FAIL.
- [ ] **Step 3:** Implement with `design-system/` components (Dialog, Field, Input, Select, Button, Notice); copy in Vietnamese.
- [ ] **Step 4:** `make frontend-test frontend-lint deadcode`; `make test-unit TEST_JOBS=1 UNIT_SUITES=repo:dataagent/dev-tools:local`.
- [ ] **Step 5:** Docs; delete spec and plan (no doc may link them); commits `feat(frontend): an entity's dimensions and measures on Semantic models (UI-36)` and `docs: entity parts through review; spec and plan merged (UI-36)`; rebase, push.

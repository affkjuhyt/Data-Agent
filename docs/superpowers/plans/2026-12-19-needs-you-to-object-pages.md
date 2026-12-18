# Pending requests on their object's page — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the "Cần bạn" page. Every open HITL request shows, with its actions, on the page of the object it concerns. All of them also stay listed in the bell and on Trang chủ.

**Architecture:**
- **Data.** `inbox.hitl_request` gains two columns, `subject_kind` and `subject_id`. The module that opens a request computes the subject and sends it in the `hitl.requested` payload, and `open_request` stores it.
- **API.** `GET /v1/inbox` filters by subject (and by `source_ref`, for old links). Every row carries `can_decide`.
- **Frontend.**
  - One `RequestDrawer` is mounted in `AppShell` and opened by `?request=<id>`.
  - `SubjectRequests` is a block placed on each object page.
  - The bell gets three tabs, and the `needs-you` area is deleted.

**Tech Stack:**
- Backend: FastAPI and SQLAlchemy (api), the worker_agent, crawler and worker_ingest handlers.
- Database: Alembic, plus the schema generator in `backend/schema/csdl`.
- Frontend: React 19, TanStack Router and vitest; the UI uses Tailwind 4 behind `frontend/src/design-system/`.

**Spec:** `docs/superpowers/specs/2026-12-19-needs-you-to-object-pages-design.md` (Vietnamese; read it whole).

## Global Constraints

**Subject kinds.** This exact set is used in the DB CHECK, in Python and in TypeScript:
`agent_run, metric, dataset, data_product, document, knowledge_page, skill, pipeline, forecast_model, period_close, source, report_schedule, agent`.

**Page of each subject kind.** Each pair is the area and page the frontend opens:

| Subject kind | Area / page |
| --- | --- |
| `agent_run` | `agents/RUN` |
| `metric` | `data/METRIC` |
| `dataset` | `data/TABLE` |
| `data_product` | `data/DATA_PRODUCTS` |
| `document` | `data/DOCUMENT` |
| `knowledge_page` | `data/KNOWLEDGE` |
| `skill` | `agents/SKILL_EDITOR` |
| `pipeline` | `data/PIPELINE` |
| `forecast_model` | `analyst/FORECAST_MODEL` |
| `period_close` | `data/PERIOD` |
| `source` | `data/SOURCE` |
| `report_schedule` | `analyst/REPORTS` |
| `agent` | `agents/AGENT` |

**Subject columns.**
- `subject_id` is the id that page reads from the URL. A metric is the metric id (`diff.metric_id`), never a metric_version.
- Both columns are null together or set together.

**`can_decide`.** True when all of these hold:
- the request is in `('open','reassigned')`;
- the viewer is the assignee, OR is in the `assignee_group`, OR holds the `assignee_capability` (org capabilities when `data_space_id` is null);
- the viewer is not in `context.excluded_approver_ids`.

**Visibility.** With `subject_kind`/`subject_id`, `GET /v1/inbox` returns every pending request on that subject in the caller's Data Space, whoever it is assigned to. Without them, the behaviour is unchanged.

**Migration.** The next revision is `v3_0087` (down_revision `v3_0086`). Never hand-edit generated files (`dataagent.sql`, `models/inbox.py`): change `backend/schema/csdl/source/tab3b.md`, then regenerate with `cd backend/schema && python3 -m csdl.parse_d4 && python3 -m csdl.gen_ddl && python3 -m csdl.gen_orm`. The generators are plain standard-library scripts, so host python is fine for them.

**Tests.** Never run pytest with the host interpreter.
- Python: `make test-unit UNIT_SUITES=<suite>:<image>` or `make test-related`.
- Integration: `make test-integration INTEGRATION_SUITES=migrate:...` (see `make help` for the exact suite names).
- Frontend: `make frontend-lint` and `make frontend-test`.

**Gates before every push.** These are run without pipes, and each exit code is checked:
- `make lint`
- `make type-v3`
- `make frontend-lint`
- `make frontend-test` (when the frontend changed)
- the touched Python suites
- `make test-unit UNIT_SUITES=repo:dataagent/dev-tools:local`

**Push flow, after the task review passes.**
1. `git fetch origin && git rebase origin/main`.
2. Rerun the task's gates.
3. `git push origin HEAD:main`.

**Git hygiene.**
- Stage explicit paths only, never `git add -A`.
- The shared main checkout is never stashed or reset.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

**Repo rules.**
- Comments are in English, rare, and say why (CLAUDE.md §4).
- Rule 8b.1: report lines before and after for each frontend area you touch.
- `features/needs-you` starts at 2101 lines; the request UI (block + drawer + bell tabs) targets ≤ ~1100.

**User-facing copy (Vietnamese, exact).**
- Block title: `Việc chờ bạn ở đây`
- Row button: `Xem và quyết định`
- Bell tabs: `Thông báo`, `Chờ bạn`, `Đã xử lý`
- A request someone else must decide shows `Giao cho <tên>` and no action buttons.
- Legacy link to a request that no longer exists: `Yêu cầu này đã được xử lý hoặc không còn`

## Review Focus

1. **Org-wide request with a subject filter.** An org-wide request (`data_space_id` null) must never appear on an object page, even if a subject is somehow set. Test in Task 3.
2. **A viewer from another Data Space.** Asking `GET /v1/inbox?subject_kind=metric&subject_id=<id>` for an object of another Data Space returns nothing. The `_in_scope(data_space)` check must stay. Test in Task 3.
3. **An excluded approver.** The filer, listed in `excluded_approver_ids`, sees the request with `can_decide=false`, even though they hold the capability. Test in Task 3.
4. **A legacy link for a proposal whose request is already closed.** It opens the drawer read-only, not "not found". The `source_ref` lookup must not force `status=open`. Test in Task 6.
5. **A `?request=` id the caller cannot see, or a malformed id.**
   - The drawer shows the not-found message and clears the param.
   - An id that is not a uuid never reaches the API (`client.ts` already guards path ids).

   Test in Task 4.

---

### Task 1: Subject columns, migration and backfill

**Files:**
- Modify: `backend/schema/csdl/source/tab3b.md` (the `hitl_request` table, around lines 1905–1933)
- Regenerate: `backend/schema/csdl/definitions.json`, `parse_report.md`, `backend/alembic/sql/dataagent.sql`, `backend/libs/dataagent_db/models/inbox.py`
- Create: `backend/alembic/versions/v3_0087_hitl_subject.py`
- Create: `backend/libs/contracts/hitl_subject.py`
- Test: `tests/integration/migrate/test_hitl_subject.py`

**Interfaces:**
- Produces:
  - `contracts.hitl_subject.SUBJECT_KINDS: tuple[str, ...]` (the Global Constraints set, in that order)
  - `SubjectKind = Literal[...]`
  - ORM attributes `inbox.HitlRequest.subject_kind: str | None` and `subject_id: uuid.UUID | None`

- [ ] **Step 1: Add the design rows.**
  - Add two rows to tab3b's `hitl_request` table, after `source_ref`:
    - `subject_kind | text | Loại đối tượng của yêu cầu (trang hiện nó); rỗng khi không có trang đối tượng`
    - `subject_id | uuid | logic → bảng của đối tượng theo subject_kind`
  - Append to its constraint line:
    - `CHECK (subject_kind IN (...13 kinds...))`
    - `CHECK ((subject_kind IS NULL) = (subject_id IS NULL))`
  - Add the index `(subject_kind, subject_id, status) WHERE status = 'open'`.
- [ ] **Step 2: Regenerate.** Run the three generators. `git diff --stat` should show only the hitl_request columns, constraints and index changing in the generated files. `coverage.md` should still say "None.".
- [ ] **Step 3: Write the failing migrate tests** in `tests/integration/migrate/test_hitl_subject.py`. Follow the fixture style of `test_core.py`.
  - `test_subject_columns_null_together`: inserting `subject_kind='metric'` with `subject_id NULL` raises a check violation.
  - `test_subject_kind_checked`: `subject_kind='bogus'` raises a check violation.
  - `test_backfill_sets_subjects`: seed one open request per backfill rule, run the backfill SQL, then assert each subject. Cover at least:
    - a checkpoint → `agent_run` with its `source_ref`;
    - an `approve_proposal` over a `metric_change` proposal → `metric` with `diff->>'metric_id'`;
    - an `approve_proposal` over a `schema_change` proposal → `dataset`;
    - a `period_exception` → `period_close` with `context->>'period_close_id'`;
    - a crawler `schema_drift` → `source` with `context->>'source_id'`;
    - a `report_publish` → `report_schedule`;
    - a `knowledge_finding` → `knowledge_page` with `context->>'page_id'`;
    - a closed request, which stays null;
    - an `approve_proposal` whose proposal row is missing, which stays null.
- [ ] **Step 4: Write `v3_0087_hitl_subject.py`.**
  - `ALTER TABLE` to add the columns, the two CHECKs and the index, matching the regenerated DDL byte-for-byte in names.
  - Run the backfill as one `UPDATE … FROM` per rule, for rows with `status IN ('open','reassigned')`. Map proposal kinds to subjects as in spec §2:
    - `metric_change` → `metric` (`diff.metric_id`)
    - `data_dictionary` and `schema_change` → `dataset` (`target_ref`)
    - `data_product` → `data_product`
    - `document_validity` → `document`
    - `knowledge_page` → `knowledge_page`: take the page id. If `target_ref` is a version id, join `context.knowledge_page_version` to get it.
    - `skill_publish` → `skill` (`diff.skill_id`)
    - `pipeline_steps` → `pipeline`
    - `forecast_model` → `forecast_model`
    - `checkpoint` and `budget` → `agent_run`
    - `clarification` with `source_service='worker-agent.background_tasks'` (check the real value in `background_tasks.py`) → `agent` (`context.agent_id`)
  - Rows the rules do not match stay null.
  - `downgrade` drops the index, the constraints and the columns.
- [ ] **Step 5: Add the contracts module.** Create `backend/libs/contracts/hitl_subject.py` with `SUBJECT_KINDS` and `SubjectKind`. Add a test, `test_subject_kinds_match_ddl`, in the same migrate file: it reads the CHECK from `pg_constraint` and compares it with `SUBJECT_KINDS`.
- [ ] **Step 6: Run the migrate integration suite.** It must pass, including `test_orm.py` (ORM matches DDL) and `test_alembic.py` (up/down).
- [ ] **Step 7: Commit, gates, push** (Global Constraints flow). Commit message: `feat(inbox): hitl_request records its subject (v3_0087)`.

### Task 2: Producers send the subject; `open_request` stores it

**Files:**
- Modify: `backend/services/api/modules/inbox/public.py` (`hitl_requested`: new keyword `subject: tuple[SubjectKind, uuid.UUID] | None = None`, written as `"subject": {"kind": k, "id": str(id)}` or `None`)
- Modify the callers of `hitl_requested`: `period/routes.py:653,839`. Do not change `qa/routes.py:1099` or `audit/routes.py:280`; they stay subject-less.
- Modify the dict-literal producers that have a subject (spec §2):
  - `worker_agent/runs.py:811` (`agent_run`)
  - `worker_agent/proposals.py:197`
  - `worker_agent/background_tasks.py:90` (`agent`)
  - `worker_agent/quality.py:367` (`dataset`)
  - `worker_agent/knowledge_lint.py:408` (`knowledge_page`)
  - `worker_agent/report_runs.py:568` (`report_schedule`)
  - `crawler/inference.py:327` (`source`)
- Unchanged (no subject): `worker_ingest/worker.py:1243`, `reviews.py:588`, `answer_conflicts.py:249`, `exports.py:110`, `monitor_versions.py:75`, `housekeeping.py:398`, and the channel files. Check `housekeeping.py`, `channels/actions.py` and `channels/quiet.py`: if any of them re-emits a request, it must carry `subject` through unchanged.
- Modify: `backend/services/worker_agent/hitl.py` `open_request`, which stores `subject_kind` and `subject_id` from `p.get("subject")`.
- Test:
  - `tests/integration/worker_agent/test_hitl_requests.py`
  - each producer's existing test file (find it with `make test-related` after the change)
  - a new `tests/unit/worker_agent/test_proposal_subject.py`

**Interfaces:**
- Consumes: `contracts.hitl_subject.SubjectKind` (Task 1).
- Produces: the payload key `subject: {"kind": str, "id": str} | None` on `hitl.requested`. Also `worker_agent.proposals.subject_of(kind: str, target_ref: uuid.UUID | None, diff: dict) -> tuple[SubjectKind, uuid.UUID] | None`.

- [ ] **Step 1: Write the failing `open_request` tests.**
  - `test_open_request_stores_subject`: a payload with `subject={"kind":"metric","id":X}` produces a row with `subject_kind='metric'` and `subject_id=X`.
  - `test_open_request_without_subject`: the same payload without the key produces both columns null.
- [ ] **Step 2: Write the failing `subject_of` tests.** Parametrize over the proposal kinds of spec §2, with fixed ids:
  - `metric_change` → `("metric", diff["metric_id"])`
  - `schema_change` and `data_dictionary` → `("dataset", target_ref)`
  - `data_product` → `("data_product", …)`
  - `document_validity` → `("document", …)`
  - `knowledge_page` → `("knowledge_page", page id)`
  - `skill_publish` → `("skill", diff["skill_id"])`
  - `pipeline_steps` → `("pipeline", …)`
  - `forecast_model` → `("forecast_model", …)`
  - `synonym`, `relationship`, `example`, `glossary`, `source_authority`, `writeback` and `feedback_fix` → `None`

  For each kind, read in `proposals.py` and its creators which field holds the object's id.
- [ ] **Step 3: Implement** `subject_of`, the `subject` argument and the `open_request` storage.
- [ ] **Step 4: Producers.** Pass `subject` at each producer listed above. Each producer's existing test asserts the new key on the payload it emits.
- [ ] **Step 5: Run the suites.** Run the worker_agent, api and crawler unit suites, and the worker_agent integration test file. All green.
- [ ] **Step 6: Commit, gates, push.** Commit message: `feat(inbox): every request names its subject`.

### Task 3: API — subject and `source_ref` filters, `can_decide`

**Files:**
- Modify:
  - `backend/services/api/modules/inbox/routes.py` (`list_inbox`, plus a helper `_can_decide(row, principal, org_caps) -> bool` next to `_assigned_to`)
  - `backend/services/api/modules/inbox/schemas.py` (`HitlView`: `subject_kind: str | None = None`, `subject_id: uuid.UUID | None = None`, `can_decide: bool = False`)
- Regenerate (`make api-types`):
  - `frontend/src/lib/v1/openapi.json`
  - `frontend/src/lib/v1/schema.ts`
  - `backend/services/api/catalogue/a3_contract.json`, if the catalogue test asks for it
- Test: `tests/unit/api/test_inbox_eval_routes.py`, or a new `tests/unit/api/test_inbox_subject.py` if that file's fixtures fit poorly.

**Interfaces:**
- Produces:
  - `GET /v1/inbox?subject_kind=&subject_id=&source_ref=` (`operationId` stays `listInbox`)
  - `HitlView.subject_kind`, `HitlView.subject_id`, `HitlView.can_decide`

**Rules.**
- `subject_kind` and `subject_id` come both or neither; one alone → 422 `validation_failed`, the route's existing error.
- With a subject:
  - the `assignee` default is dropped, so every assignee is included;
  - org-wide rows are excluded (`data_space_id IS NOT NULL`);
  - status defaults to `PENDING` as today.
- `source_ref`:
  - filters `hitl.source_ref == source_ref`;
  - is combinable with a `status` param that includes closed statuses — use `status=any` (new accepted value) to drop the status filter;
  - keeps today's `assignee` default only when no subject is given and `assignee` is not passed; when `source_ref` is given, `assignee` defaults to "any visible" instead.

  `source_ref` is for legacy links, so the caller must find a request decided by someone else. Visibility still goes through `_in_scope` and the org-wide rule.
- `can_decide` is computed per row in Python, by the Global Constraints rule.

- [ ] **Step 1: Write the failing tests.**
  - `test_subject_filter_returns_all_assignees`: two open requests on one metric, assigned to A and to B. A asks by subject and gets both. Its own row has `can_decide=True`; B's row has `can_decide=False`.
  - `test_subject_filter_needs_both_params`: 422.
  - `test_subject_filter_skips_org_wide` (Review Focus 1).
  - `test_subject_filter_other_space_empty` (Review Focus 2).
  - `test_excluded_approver_cannot_decide` (Review Focus 3).
  - `test_source_ref_finds_closed_request`: an approved request is returned with `status=any`.
  - `test_default_list_unchanged`: no new params gives the same result as before (assigned to me).
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Regenerate the api types.** Run `make api-types`, then `make frontend-lint`.
- [ ] **Step 4: Run the suites.** Run the api unit suite, `make test-related`, and the api integration tests that touch inbox (`test_conflict.py`, `test_agent.py`, `test_period.py`).
- [ ] **Step 5: Commit, gates, push.** Commit message: `feat(inbox): list requests by subject, with can_decide`.

### Task 4: `RequestDrawer` and the `SubjectRequests` block

**Files:**
- Create:
  - `frontend/src/features/inbox/RequestDrawer.tsx`: reads `?request=`, fetches the request, and renders the body for its kind.
  - `frontend/src/features/inbox/SubjectRequests.tsx`
  - `frontend/src/features/inbox/subjectRoute.ts`: the subject kind → page table, `SUBJECT_PAGE: Record<SubjectKind, {area: AreaId; page: string}>`, and `requestHref(req: {id: string; subject_kind?: string|null; subject_id?: string|null}): Address` (object page + `?request=id`, or home + `?request=id`).
- Move into `features/inbox/` as body components without their page shell:
  - `ProposalPage.tsx` → `ProposalBody.tsx`
  - `ConflictPage.tsx` → `ConflictBody.tsx`
  - `ApprovalChainPage.tsx` → `ApprovalChainBody.tsx`
  - `DecisionCard.tsx` and `decision.ts` move with them; `decision.ts` loses `detailRouteOf`.

  Each body takes `{ requestId: string; onDone(): void }`, or the proposal/conflict id its API needs, read from the request's `source_ref`.
- Modify:
  - `frontend/src/components/shell/AppShell.tsx`: mount `<RequestDrawer />` once.
  - `frontend/src/lib/v1/` inbox client: `listInbox` takes `subject_kind`, `subject_id`, `source_ref` and `status`.
- Place `<SubjectRequests subjectKind=… subjectId={routeId} />` at the top of the content of the 13 pages in the Global Constraints table. Find each component through `routes.tsx`. On `DATA_PRODUCTS`, only when a product is selected.
- Test:
  - `frontend/src/features/inbox/inbox.test.tsx` (new)
  - the old `details.test.tsx` and `approval.test.tsx`, moved and adapted

**Interfaces:**
- Consumes: `HitlView.subject_kind`, `subject_id` and `can_decide`, plus the `listInbox` params (Task 3).
- Produces: `requestHref`, `SUBJECT_PAGE` and `SubjectRequests` (used by Tasks 5 and 6).

- [ ] **Step 1: Write the failing tests** (vitest + MSW, in the style of the existing feature tests):
  - `SubjectRequests renders nothing when the list is empty`
  - `SubjectRequests lists rows titled "Việc chờ bạn ở đây" with "Xem và quyết định"`
  - `a row with can_decide=false shows "Giao cho <tên>" and no action buttons`
  - `clicking "Xem và quyết định" sets ?request=<id>`
  - `?request=<id> opens the drawer; deciding closes it, removes the param and refetches the block`
  - `?request=<unknown or malformed> shows "Yêu cầu này đã được xử lý hoặc không còn" and clears the param` (Review Focus 5)
  - `requestHref maps every SubjectKind to its page and falls back to home`
- [ ] **Step 2: Implement.** Keep behaviour of the moved bodies identical: approve, reject, request changes, chain steps, conflict resolution. Their old tests move with them and must pass unchanged in their assertions.
- [ ] **Step 3: Run the frontend gates.** `make frontend-lint` and `make frontend-test`, both green. Report the line counts of `features/inbox/` against the 2101-line baseline.
- [ ] **Step 4: Commit, gates, push.** Commit message: `feat(frontend): pending requests on their object's page`. At this point the `needs-you` area still exists and still works.

### Task 5: Bell tabs, home card, rules in Cài đặt, links

**Files:**
- Modify: `frontend/src/features/notifications/NotificationDrawer.tsx`, which gets three tabs:
  - `Thông báo`: today's content.
  - `Chờ bạn`: `RequestList`, moved to `features/inbox/`, listing every request pending for me.
  - `Đã xử lý`: `ResolvedList`, moved to `features/inbox/`.
- Modify: `frontend/src/features/home/NeedsYouCard.tsx`, whose links become `requestHref`.
- Modify:
  - `frontend/src/features/notifications/notificationRoute.ts`
  - every remaining `detailRouteOf` caller

  Links become `requestHref`. The `report_publish` target becomes `analyst/REPORTS` (the spec's bug fix).
- Move: `RulesPanel.tsx` (and its test) into the `account` area as a new page `RULES` in `routes.tsx` `account`, with a rail entry in `constants.ts` `AREA_RAILS.account`. The label is `Quy tắc tự trả lời`.
- Test: `notifications.test.tsx`, the home tests and `RulesPanel.test.tsx` (moved).

- [ ] **Step 1: Write the failing tests.**
  - `the bell has tabs Thông báo, Chờ bạn, Đã xử lý`
  - `a Chờ bạn row opens requestHref(row)`
  - `the home card links to the object page with ?request=`
  - `a report_publish notification opens analyst/REPORTS`
  - `account/RULES renders the rules panel`
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Run the frontend gates.** Both green.
- [ ] **Step 4: Commit, gates, push.** Commit message: `feat(frontend): the bell and home list pending requests`.

### Task 6: Delete the `needs-you` area; legacy links

**Files:**
- Delete:
  - `frontend/src/features/needs-you/` (whatever is left)
  - the `'needs-you'` route block in `routes.tsx`
- Modify, to remove `needs-you`:
  - `components/shell/areas.ts` (`AreaId`, `AREAS`)
  - `constants.ts` (`AREA_LANDING`)
  - `breadcrumb.tsx`, `CommandPalette.tsx`, `AgentPanel.tsx`
  - `MobileTabBar.tsx`: the tab becomes the bell
  - `HowItWorksPage.tsx`, `MobileHome.tsx`, `HomePage.tsx`, `ForecastJobPage.tsx`, `DecisionRulePage.tsx`, `DigestPage.tsx`
  - `AppStateContext.tsx` and `lib/v1/client.ts` comments
  - the shell, MobileTabBar, rules and reports tests
- Modify: `frontend/src/appHosts.ts`, where `legacyTarget`/`resolveLegacy` map the old paths:

  | Legacy path | New target |
  | --- | --- |
  | `/needs-you` | home with `?inbox=open`, which opens the bell on `Chờ bạn` |
  | `/needs-you/conflict/<id>` | home with `?request=…`: the conflict id is `source_ref`, so add a small `features/inbox/LegacyRequest.tsx` route that resolves it |
  | `/needs-you/approval/<id>` | `/needs-you/proposal/<id>` path (same resolution) |
  | `/needs-you/proposal/<id>` | `LegacyRequest` (below) |

  `LegacyRequest` is mounted at `home/REQUEST`. It reads the legacy `source_ref`, calls `listInbox({source_ref, status: 'any'})`, then `navigate(requestHref(first))`. When nothing is found, it goes home with the not-found message.
- Modify: `tests/screen_audit/apis.yaml` and `tests/unit/repo/test_screen_audit_catalog.py`, removing the `needs-you` keys and adding the new inbox route usage.
- Test:
  - `frontend/src/__tests__/appHosts.test.ts`
  - `features/inbox/inbox.test.tsx`
  - the shell tests

- [ ] **Step 1: Write the failing tests.**
  - `legacy /needs-you/proposal/<id> lands on the object page with ?request=`
  - `legacy link to a closed request opens it read-only` (Review Focus 4)
  - `legacy link to nothing shows the not-found message on home`
  - `no route or rail entry names needs-you`: grep `ROUTE_MAP` and `AREAS`.
- [ ] **Step 2: Delete and rewire.** Then `rg -n "needs-you|NeedsYou|needs_you" frontend/src`. The only hits allowed are the legacy mapping, the `NeedsYouCard` file name if kept, and the notification category `needs_you`, which is a backend value.
- [ ] **Step 3: Run the dead-code and repo gates.**
  - `make frontend-lint`, `make frontend-test` and `make deadcode`: no new knip findings beyond the pre-existing `DraftForm`/`ConnectDraft`.
  - The repo suite, green.
- [ ] **Step 4: Commit, gates, push.** Commit message: `refactor(frontend): remove the Cần bạn page`. Report the 8b.1 line counts.

### Task 7: Docs

**Files:**
- Modify:
  - `docs/v3/05-ui-v3.md`: remove the "Cần bạn" screen, and describe the block, the drawer and the three bell tabs.
  - `docs/v3/04-backlog.md`: a new R1 row, TT `done <commit>`.
  - `docs/v3/README.md`
  - `docs/RUNBOOK.md`
  - `docs/v3/11-asker-big-update.md`, if it mentions `/needs-you`
  - `docs/v3/07-database.md`, only if it lists hitl columns
- Run `rg -n "Cần bạn|needs-you" docs/` afterwards. The only hits allowed are history notes that say the page was removed, and the specs/plans in `docs/superpowers/`.

- [ ] **Step 1: Edit the docs.**
- [ ] **Step 2: Check the design checklist.** Run `make design-checklist`. If it regenerates `docs/v3/10-design-checklist.md`, commit it in the same commit (CI fails a stale file).
- [ ] **Step 3: Commit, gates, push.** Commit message: `docs(v3): pending requests live on their object's page`.

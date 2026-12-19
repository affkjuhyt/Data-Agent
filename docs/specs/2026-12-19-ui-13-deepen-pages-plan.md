# UI-13 deepen pages — Implementation Plan

Trạng thái: đang làm

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Nine screens use what the API already offers and follow the screen patterns of `docs/design/ui.md` §4.1. A few backend routes are added where a screen is meaningless without them.

**Architecture:**
- **Backend:** add four routes and one filter to the `api` monolith's `agent` module, through the A2 catalogue (`catalogue/source/tab4.md` + `a2_endpoints.json`). No migration.
- **Frontend:** deepen each screen inside its feature folder, using the shared `ManagePage` pattern and `design-system/` components.

**Tech Stack:** FastAPI, SQLAlchemy, pytest in the service images. React 19, TanStack Query (`useV1`), vitest + MSW. Tailwind 4 behind `frontend/src/design-system/`.

**Spec:** `docs/specs/2026-12-19-ui-13-deepen-pages.md` (Vietnamese; read it whole — §4 per screen, §5 backend, §6 constraints).

## Global Constraints

- **Gates before every push:** run each without pipes and check its exit code.
  - `make lint`, `make type-v3`, `make frontend-lint`, `make frontend-test`
  - `make test-unit UNIT_SUITES=repo:dataagent/dev-tools:local`
  - for backend tasks, the api unit suite and the api integration files the change touches
  - `make api-types` when an api schema changes
- **Push flow:** after the task review passes, `git fetch origin && git rebase origin/main`, rerun the gates, then `git push origin HEAD:main`.
- **Never run pytest with the host interpreter.**
- **Staging:** stage explicit paths only, never `git add -A`.
- **Commit trailer:** `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Comments:** in English, rare, why-only (CLAUDE.md §4).
- **No fake numbers:** a field the API lacks is not drawn. No hardcoded `null`/`[]` stand-ins.
- **Capability-gated actions:** an action the viewer lacks the A2 capability for is hidden.
- **Line counts (rule 8b.1):** report each touched screen's line count before and after. Replacing a hand-rolled table with `ManagePage` must shrink it; explain any growth.
- **UI kit (rule 8b.7):** Tailwind 4 in shadcn's look, behind `design-system/`. No other UI kit.
- **Vietnamese copy:** follow the screen's existing wording. New labels are listed in each task.
- **Repo rule:** when `graphify-out/graph.json` exists, run `graphify query` before the first grep for a codebase question.

## Review Focus

1. **Another Data Space's deployments.** `GET /v1/deployments` and `/{id}` never return a deployment of another Data Space. Test in Task 1.
2. **Concurrent edits.** `PATCH /v1/agents/{id}` with a stale ETag is refused, not silently last-write-wins (invariant 6). Test in Task 1.
3. **Bulk action partial failure.** When one agent in a bulk retire is refused (409), the others still go through, and the refused row is named. Test in Task 2.
4. **A viewer without the capability.**
   - Bulk retire and lock buttons are hidden without the agent-management capability (Task 2).
   - "Tạo quan hệ" is hidden without `steward` (Task 6).
   - The event stream is not opened without `steward` (Task 5).
5. **A screen whose list is empty.**
   - Agent Review with no deployment shows the existing empty copy "Chưa có phiên bản nào đang thử" and still shows the three cards with 0 (Task 3).
   - Agent → Agent with no orchestration shows "Chưa có lượt điều phối nào" (Task 5).

---

### Task 1: Backend — deployments list/read, agent PATCH and retire, runs has_children

**Files:**
- Modify:
  - `backend/services/api/catalogue/source/tab4.md` and `catalogue/a2_endpoints.json`: rows for `GET /v1/deployments`, `GET /v1/deployments/{id}`, `PATCH /v1/agents/{id}` and `POST /v1/agents/{id}:retire`. Capabilities follow their sibling rows, recorded in the commit message.
  - `backend/services/api/modules/agent/routes.py` and `schemas.py`.
- Regenerate: `make api-types` (`frontend/src/lib/v1/openapi.json`, `schema.ts`).
- Test: `tests/integration/api/test_agent.py`, or a new `tests/integration/api/test_agent_deployments.py`.

**Interfaces:**
- Produces:
  - `GET /v1/deployments?agent_id=&status=` returns `Page[DeploymentView]`.
    - `operationId` is `listDeployments`. Reuse the existing deployment response model if `PATCH /v1/deployments/{id}` has one, and add `agent_name`.
    - Fields: `id`, `agent_id`, `agent_name`, `config_version`, `previous_version`, `traffic_pct`, `gates`, `observed`, `status`, `rollback_reason`, `started_at`, `finished_at`, `created_at`.
  - `GET /v1/deployments/{id}` returns `DeploymentView` (`getDeployment`).
  - `PATCH /v1/agents/{id}` takes body `{name?, monthly_budget?}` and `If-Match`, and returns `AgentView` (`patchAgent`).
  - `POST /v1/agents/{id}:retire` takes body `{reason?}` and returns `AgentView` (`retireAgent`).
  - `GET /v1/runs?has_children=true`.

**Rules (spec §5):**
- **`PATCH /v1/agents/{id}`:**
  - It edits only `name` and `monthly_budget`; `goal` is versioned in `agent_config` and is not editable here.
  - OCC uses the repo's existing `If-Match`/ETag helper (find how other PATCH routes do it). Derive the agent's ETag from `updated_at` if it has none.
- **`:retire`:**
  - It follows the precedent of `:lock`.
  - It returns 409 `invalid_state` when the agent:
    - has a run `running` or `waiting_human`;
    - has a deployment `rolling` or `pending_approval`;
    - is the target of another agent's `agent_call` trigger. This 409 lists those agents.
  - Retired agents are never triggered; their data, runs and account are kept. The change is audited.
- **Deployments:** the routes are scoped by the Data Space header and the org exactly as `GET /v1/agents` is.

- [ ] **Step 1: Write the failing integration tests.**
  - `test_list_deployments_filters_and_pages`
  - `test_deployments_other_space_hidden` (Review Focus 1)
  - `test_get_deployment`
  - `test_patch_agent_name_budget`
  - `test_patch_agent_stale_etag_refused` (Review Focus 2)
  - `test_patch_agent_without_capability_403`
  - `test_retire_refused_while_running`
  - `test_retire_refused_while_agent_call_target`, whose 409 names the caller agent
  - `test_retire_sets_retired_and_audits`
  - `test_runs_has_children`
- [ ] **Step 2: Run them.** They fail (RED).
- [ ] **Step 3: Implement** the A2 rows, schemas and routes.
- [ ] **Step 4: Run the tests and the gates.**
  - The api unit suite, including `test_catalogue.py` and `test_a3_contract.py`.
  - `tests/integration/api/test_agent*.py`.
  - `make api-types` then `make frontend-lint`.
  - `make lint`, `make type-v3`, and the repo suite.
- [ ] **Step 5: Commit.** Message: `feat(agent): list deployments, edit and retire an agent`.

### Task 2: Agents — list on ManagePage, detail tabs

**Files:**
- Modify: `frontend/src/features/agents/AgentTeamPage.tsx`, `frontend/src/features/agent-builder-v3/AgentConfigPage.tsx` and their `lib/v1` clients.
- Test: their existing tests.

**Interfaces:**
- Consumes: `patchAgent`, `retireAgent` and `listDeployments` from Task 1, plus the existing `:lock`/`:unlock`, `GET/POST /v1/agents/{id}/configs`, `POST /v1/deployments/{id}:rollback` and `POST /v1/agents/{id}/eval-runs`.
- Uses: `SubjectRequests` (`features/inbox/SubjectRequests.tsx`, kind `agent`).

**Requirements:**
- **List page (spec §4.1):**
  - Move the list to `ManagePage`: a status filter with counts, and columns for owner, monthly budget, spent this month and running config version.
  - Bulk actions are "Khoá", "Mở khoá" and "Cho nghỉ hưu". The client calls each route in turn and reports refused rows by name.
  - A right-side detail panel.
- **Detail page:**
  - The Cấu hình tab shows goal, skills, limits and budget. Name and budget are edited via `patchAgent`; goal is edited by a new config version.
  - A new tab "Phiên bản" holds the config history with `change_note`, the active deployment, and rollback.
  - A button "Đánh giá" starts an eval run and links to Agent Review.
  - Both pages show `SubjectRequests`.

- [ ] **Step 1: Write the failing tests.**
  - `the list shows owner, budget, spent and config version`
  - `status filter counts`
  - `bulk retire reports the refused agent and retires the others` (Review Focus 3)
  - `bulk actions hidden without capability` (Review Focus 4)
  - `detail edits name and budget with If-Match`
  - `Phiên bản tab lists config versions and rolls back`
  - `Đánh giá starts an eval run`
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Run the frontend gates.** Report the line counts.
- [ ] **Step 4: Commit.** Message: `feat(frontend): agents list and detail use what the api has`.

### Task 3: Agent Review — pattern E

**Files:** `frontend/src/features/agent-ops/EvaluatePage.tsx`, `agentOps.ts` (`findRollout` is deleted) and their tests.

**Interfaces:** consumes `listDeployments`/`getDeployment` (Task 1) and the existing eval routes: `GET /v1/eval-sets/{id}` (runs[], failures[]), `POST /v1/eval-sets/{id}/runs`, `PATCH /v1/eval-items/{id}` (check the method in openapi), `PATCH /v1/deployments/{id}` and `:rollback`.

**Requirements (spec §4.4):**
- Three cards: "Đang triển khai", "Chờ duyệt" and "Rollback 30 ngày" (counted on `finished_at`).
- Tab "Hiện tại" is the table of `rolling` + `pending_approval` deployments. Selecting a row opens today's detail. The route id becomes the deployment id; an old agent-id link resolves to that agent's active deployment.
- Tab "Dòng thời gian" lists eval runs and failures, "Chạy lại" re-runs a set, and a case can be edited.

- [ ] **Step 1: Write the failing tests.**
  - `cards count deployments`
  - `Hiện tại lists several deployments and opens one`
  - `empty list keeps the empty copy and zero cards` (Review Focus 5)
  - `Dòng thời gian shows runs and failures`
  - `Chạy lại posts a run`
  - `an old /agents/evaluate/<agent id> link opens that agent's deployment`
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Run the gates.**
- [ ] **Step 4: Commit.** Message: `feat(frontend): agent review lists every rollout`.

### Task 4: Tools and Skills

**Files:**
- Tools: `frontend/src/features/skills/SkillsToolsPage.tsx`.
- Skills: `SkillLibraryPage.tsx`, `skill-authoring/SkillVersionsPage.tsx`, `SkillSuggestionsPage.tsx`.
- Clients: `lib/v1/skills.ts`.

**Requirements (spec §4.2–4.3):**
- **Tools:** move to `ManagePage` with a detail panel showing `default_checkpoint` and the agents using the tool (from each agent's `config.tools[]`: permission level, checkpoint, allowed targets).
- **Skills list:**
  - It shows category, origin, runnable and its reason, has-testing-version, replaced-by and updated.
  - Delete the hardcoded `agent_count: null`, `pass_rate_pct: null` and `used_by: []` (skills.ts ~104-107 and ~415) and their columns.
- **Wire the two existing routes:**
  - `POST /v1/skill-versions/{id}:retire` on the versions page;
  - `POST /v1/skill-suggestions/{id}:accept` on the suggestions page.

- [ ] **Step 1: Write the failing tests.**
  - `tool panel lists the agents using it`
  - `skills list shows runnable reason and replaced-by`
  - `no agent_count or pass_rate column`
  - `retire a skill version`
  - `accept a skill suggestion`
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Run the gates.**
- [ ] **Step 4: Commit.** Message: `feat(frontend): tools and skills show what the api has`.

### Task 5: Agent → Agent

**Files:** `frontend/src/features/agent-ops/OrchestrationPage.tsx`, `agentOps.ts` (`findOrchestration` is deleted), and reuse of `agents/PlanEditDrawer.tsx` and `agents/RunTrace.tsx`.

**Requirements (spec §4.5):**
- A list of orchestration runs from `GET /v1/runs?has_children=true` (Task 1). Selecting one shows today's tree.
- On a branch: cancel or retry. On the lead run: edit the plan (`PUT /v1/runs/{id}/plan` through `PlanEditDrawer`).
- The live event stream (`GET /v1/runs/{id}/events`) is opened only for viewers with `steward`. Others get a reload.
- `RunTrace` is shown for a selected branch.

- [ ] **Step 1: Write the failing tests.**
  - `lists orchestration runs`
  - `empty list copy` (Review Focus 5)
  - `cancel and retry a branch`
  - `edit the lead plan`
  - `no event stream without steward` (Review Focus 4)
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Run the gates.**
- [ ] **Step 4: Commit.** Message: `feat(frontend): agent to agent lists runs and acts on branches`.

### Task 6: Semantic models

**Files:** `frontend/src/features/semantics/EntityModelPage.tsx`, `MetricCatalogPage.tsx`, `lib/v1/semanticLayer.ts`, `metricCatalog.ts`.

**Requirements (spec §4.9):**
- **Entities (pattern D):**
  - zoom and node search;
  - the panel shows measures and dimensions in full;
  - "Tạo quan hệ" via `POST /v1/relationships`, steward only; it creates a `pending_review` relationship;
  - entity-link decisions via `GET /v1/entity-links` and `:decide`, for `admin_data` or `steward`.
- **Metrics:**
  - owner, `made_of`/`part_of` and usage are shown;
  - the domain filter is removed (every row has domain `''` today);
  - every status the API returns is shown.

- [ ] **Step 1: Write the failing tests.**
  - `entity search focuses a node`
  - `panel lists measures`
  - `create relationship hidden without steward` (Review Focus 4)
  - `create relationship posts pending_review`
  - `decide an entity link`
  - `metric shows owner and usage`
  - `no domain filter`
  - `archived status shown`
- [ ] **Step 2: Implement.**
- [ ] **Step 3: Run the gates.**
- [ ] **Step 4: Commit.** Message: `feat(frontend): semantic models show measures and propose relationships`.

### Task 7: Trang chủ, Prompt → Agent, Agent Chat

**Files:** `features/home/HomePage.tsx` (and `ReadinessCard.tsx`), `features/agent-builder-v3/CreateAgentPage.tsx`, `lib/v1/agentBuilder.ts`, `features/ask/AskDataPage.tsx` and its interpretation chips, plus the `EvidencePanel`/`EvidenceStrip` files.

**Requirements (spec §4.6–4.8):**
- **Trang chủ:**
  - The desktop page renders the digest `briefing` and `data_note`, as MobileHome does.
  - Onboarding progress from `GET /v1/me/onboarding` is shown while it is unfinished.
  - `ReadinessCard`: mount it if `docs/design/ui.md` still lists readiness on Trang chủ. Otherwise delete it and the stale sentence in AskDataPage.
- **Prompt → Agent:**
  - Every corrected proposal line is actually sent if `POST /v1/agents` accepts that field.
  - A field it does not accept is shown read-only with "Sửa sau khi tạo".
  - Remove the `PROPOSAL` markers in agentBuilder.ts ~100-125 that become real.
- **Agent Chat:**
  - Editing an interpretation chip and re-running goes through the question's plan route (check the method in openapi).
  - Delete `EvidencePanel`, `EvidenceStrip`, `answerLayout` and `resultSets.ts` if unused (UI-15). Follow CLAUDE.md §2: delete with evidence (`knip`, grep).

- [ ] **Step 1: Write the failing tests.**
  - `home shows the briefing on desktop`
  - `onboarding progress shown until done`
  - `corrected draft lines are sent`
  - `unsupported line is read-only`
  - `edit an interpretation chip and re-run`
- [ ] **Step 2: Implement and delete.**
- [ ] **Step 3: Run the gates.** `make deadcode` must not get worse.
- [ ] **Step 4: Commit.** Message: `feat(frontend): home briefing, real agent drafts, editable interpretation`.

### Task 8: Docs and closing

**Files:**
- Modify:
  - `docs/design/ui.md`: merge what this spec made true, per screen, under its § (plus §7 API gaps).
  - `docs/design/api.md` and the agent section of `docs/design/agent.md`, if they list agent routes.
  - `docs/BACKLOG.md`:
    - delete rows UI-13 and UI-15;
    - add step-3b rows: `agent_id` on questions; entity create/update; metric `domain`; `from_session`. UI-11 and UI-27 already exist.
- Delete: `docs/specs/2026-12-19-ui-13-deepen-pages.md` and this plan (docs/README.md §2 item 5).

- [ ] **Step 1: Edit and delete.** Then run `make design-checklist`, and commit its output if it changes.
- [ ] **Step 2: Run the docs tests.** Run the repo suite; `tests/unit/repo/test_docs.py` checks links and spec states. If the shared checkout has an untracked `docs/research/research_notes/…` folder, run the suite from the clean worktree.
- [ ] **Step 3: Commit.** Message: `docs: UI-13 pages live in design/ui.md`. Body: `UI-13, UI-15`.

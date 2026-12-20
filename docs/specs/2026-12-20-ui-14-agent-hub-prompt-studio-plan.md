# UI-14 Agent Hub and Prompt Studio — Implementation Plan

Trạng thái: đang làm

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Agent templates you can browse and use, agents you can copy, and a Studio where you try an unsaved goal on a test run and compare runs.

**Architecture:**
- **Backend:** a new table `agent.agent_template` (org templates only) plus three built-in templates in code (`agent/templates.py`). New routes go in the `api` monolith's `agent` module, through the A2 catalogue. `agent.agent_run.goal` holds an unsaved goal, and only on a test run. worker-agent reads a run's goal through one function (Strategy).
- **Frontend:** `AgentHubPage` uses pattern A (ManagePage + DetailPanel). `PromptStudioPage` uses pattern B (workbench) and reuses `RunTrace`/`useSpanPick` and `getTestRun`.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, pytest in the service images. React 19, TanStack Query (`useV1`), vitest + MSW. Tailwind 4 behind `frontend/src/design-system/`.

**Spec:** `docs/specs/2026-12-20-ui-14-agent-hub-prompt-studio.md` (Vietnamese, approved). Read it whole. It is the authority, and this plan only adds the decisions it leaves to the implementer (spec §8) and the deviations listed under "Deviations".

## Global Constraints

**Spec values, verbatim:**
- **Test-run goal:**
  - `goal` is 1–4000 characters, like `ConfigCreate.goal`.
  - Only a test run carries one: `CHECK (goal IS NULL OR is_test)`.
  - The worker picks `run.goal`, then `goal_of(run)`, then `config.goal`.
- **One test run at a time:** a second test run of an agent answers 409 with the running run's id while one is `queued`, `planning` or `running`. A run that is `waiting_human` or `paused` does not block. This is its own set (`rules.TRIAL_BLOCKING`), not `ACTIVE_RUN`.
- **Template contents:**
  - The config snapshot has exactly `goal`, `skill_ids`, `autonomy`, `checkpoints`, `denied_actions`, `limits`, `model_by_task` and `tools`.
  - It holds **no** `data_scope`: `CHECK (NOT (config ? 'data_scope'))`. It holds no memory, runs, budget or account either.
- **Built-in templates:**
  - The three are in code only and never written to the table.
  - Their ids are `uuid5` of the template code (`analysis`, `reconcile`, `report`) in one fixed namespace.
  - PATCH or DELETE of a built-in id answers 409.
- **PATCH of a template:** If-Match is required, and a request without it answers 428. Only `name` and `description` change.
- **Creating from a template:**
  - A `kind` different from the template's answers 422.
  - Skills the target Data Space cannot see are dropped and named in `skipped_skills`.
  - `use_count` goes up **only when an agent is created** (`POST /v1/agents` with `template_ref`, or `:try-agent`). A draft does not count.
- **`:copy`:**
  - The new agent is a draft in the same Data Space, owned by the person copying.
  - The config comes from the serving version, `data_scope` included.
  - Another person's `personal` skills are dropped and named in `skipped_skills`.
  - Triggers, memory, budget and runs are not copied. A duplicate code answers 409.
- **Audit and outbox:** every write calls `audit.append(...)` and `_emit(...)`. The events are `agent_template.saved`, `agent_template.updated`, `agent_template.deleted` and `agent.copied`.

**Repo rules:**
- **Gates:** `make lint`, `make type-v3`, `make lint-imports`, `make frontend-lint`, `make frontend-test`, `make deadcode`, the repo suite (`make test-unit UNIT_SUITES=repo:dataagent/dev-tools:local`) and `make test-related`. Run each without pipes and check its exit code.
- **Never run pytest or the generators with the host interpreter.** Suites:
  - api unit: `make test-unit UNIT_SUITES=api:api PYTEST_ARGS="…"`
  - api integration: `make test-integration INTEGRATION_SUITES=api:api PYTEST_ARGS="…"`
  - worker: `make test-integration INTEGRATION_SUITES=worker_agent:worker-agent PYTEST_ARGS="…"`
  - migrate: `make test-integration INTEGRATION_SUITES=migrate:migrate PYTEST_ARGS="…"`
- **Database workflow (`docs/design/database.md` §1, §8.2):**
  - Edit `tab3b.md` and `definitions.json` by hand. **Never run `parse_d4`.**
  - Then run `gen_ddl` and `gen_orm` in the dev-tools image: `docker run --rm -v "$PWD:/src" -w /src/backend/schema dataagent/dev-tools:local python -m csdl.gen_ddl`, then the same with `csdl.gen_orm`.
  - The migration is `v3_0096`, with `down_revision = "v3_0095"`.
- **A2 catalogue (`docs/design/api.md` §3–4):**
  - Every new route has a row in `catalogue/source/tab4.md` (A2 and A3, plus the group header count) and in `a2_endpoints.json`.
  - Regenerate `a3_contract.json` with `docker run --rm -v "$PWD/backend:/app" localhost:5001/dataagent/api:latest python -m services.api.catalogue.build_a3`.
  - Then `make design-checklist`.
  - `tests/unit/api/test_catalogue.py` goes from 462 to **468**.
- **Commits:**
  - Stage explicit paths only, never `git add -A`.
  - If tooling rewrites `frontend/public/mockServiceWorker.js`, revert it.
  - Trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Language:**
  - Code and comments are in English. Comments are rare, short and why-only (CLAUDE.md §4).
  - Docs are in Vietnamese where the file is Vietnamese. Screen copy follows `docs/design/ui.md`.
- **Rule 8b.1:** report the line counts before and after of each touched file over 200 lines. Explain any growth.
- **graphify:** run `graphify query` (in the main checkout) before the first grep for a codebase question.

## Deviations (code facts the spec did not cover)

1. **`use_count` of a built-in template.** A built-in template has no row to store a count. Its `use_count` is counted at read time: the `agent.agent_def` rows of the organisation whose `template_ref` is its id. An org template keeps the column.
2. **Onboarding badges.** The `badge` ("Đề xuất cho bạn") has no field in a template. The onboarding page shows the built-in templates and preselects the first; the badge goes.
3. **The data-quality flow.** It reads `config.goal` directly (`worker_agent/runs.py` `_audit_flow`, about lines 983 and 995). The goal function feeds it too, so Studio works for `data_quality` agents.
4. **`:retry` of a run.** It copies `is_test` (`routes.py` about line 2395). It now copies `goal` as well.
5. **Hiding buttons per owner, steward or creator.** The frontend has neither the viewer's id nor the Data Space steward. The api adds:
   - `AgentSummary.can_manage`: the viewer is the owner or the steward, as `_require_owner` decides.
   - `TemplateSummary.can_edit` (the creator) and `can_delete` (the creator, or `admin`).
6. **428 needs the path listed.** The 428 only applies to paths that `kernel/etag.py` `REQUIRED` and `lib/v1/client.ts` `IF_MATCH_REQUIRED` list. `agent-templates` is added to both.
7. **Drafting from a template.** Today `POST /v1/agents:draft-from-text` ignores `template_ref`, and the Create page sends string refs (`"analysis"`) where the api expects a uuid, so it gets a 422.
   - With a template, the draft becomes the template's snapshot, with only the skills the target space can see.
   - The dropped skill names go in the existing `ConfigDraft.out_of_scope`.
8. **The 409 must carry an id.** `Problem` has no field for one. The run id goes in `errors=[FieldError(field="run_id", code="active_test_run", message=str(run_id))]`, and the detail names it too.
9. **`POST /v1/agents` with `template_ref` *and* `config`** (the Create form sends both after "Dùng mẫu này"):
   - The kind check and `use_count` apply as well.
   - The skills the client sent are checked by `_check_scope`, and an invisible one is a 422. The form only sends the visible ones.
10. **The new CHECK's name.** The migration must use the name a fresh install gives the `agent_run` CHECK. Expect `agent_run_check2`, and confirm it against a fresh install (`tests/integration/migrate/test_structure.py` compares the two).

## Review Focus

1. **A template never carries `data_scope`, and it is a snapshot.**
   - `test_save_as_template_drops_data_scope_and_is_a_snapshot` (Task 2).
   - `test_agent_template_refuses_data_scope` (Task 1).
2. **An unsaved goal stays a test and never becomes a version.**
   - `test_trial_goal_is_stored_and_no_config_is_added` (Task 4).
   - `test_agent_run_goal_only_on_test_runs` (Task 1).
   - `test_trial_run_uses_run_goal` (worker, Task 4).
3. **One test run at a time, under the agent row lock.**
   - `test_second_trial_while_running_is_409_with_run_id` and `test_trial_allowed_while_waiting_human` (Task 4).
4. **Templates do not leak across organisations or Data Spaces.**
   - `test_template_of_other_org_is_404` (Task 2).
   - `test_use_template_in_other_space_skips_invisible_skills` (Task 3).
5. **Built-in templates are immutable, and only the creator or `admin` may write.**
   - `test_builtin_patch_and_delete_are_409` and `test_rename_others_template_403_admin_deletes` (Task 2).
   - `test_patch_template_without_if_match_is_428` (Task 2).

---

### Task 1: Schema — `agent.agent_template`, `agent.agent_run.goal`

**Files:**
- Modify:
  - `backend/schema/csdl/source/tab3b.md` (D4.8: the new table `agent.agent_template` after `agent_def`, and the column `goal` of `agent_run`);
  - `backend/schema/csdl/definitions.json`, by hand: a table entry shaped like its neighbours, with `common_columns` all six; and the `agent_run` column `goal` plus its check;
  - `backend/schema/csdl/coverage.md` stays "None.".
- Regenerate: `backend/alembic/sql/dataagent.sql` and `backend/libs/dataagent_db/models/agent.py` (gen_ddl and gen_orm, dev-tools image).
- Create:
  - `backend/alembic/versions/v3_0096_agent_template.py`;
  - `tests/integration/migrate/test_agent_template.py`, modelled on `test_question_answer_depth.py`.

**Interfaces:**
- **Table `agent.agent_template`:**
  - columns `id`, `org_id`, `created_at`, `created_by`, `updated_at`, `updated_by`;
  - `name text NOT NULL`, `description text`, `kind text NOT NULL` (the same CHECK list as `agent_def.kind`);
  - `config jsonb NOT NULL` with `CHECK (NOT (config ? 'data_scope'))`; the expected name is `agent_template_config_check`;
  - `from_agent_id uuid` (no FK), `use_count integer NOT NULL DEFAULT 0 CHECK (use_count >= 0)`, `deleted_at timestamptz`;
  - an index on `(org_id, created_at)` `WHERE deleted_at IS NULL`;
  - RLS `org_isolation`, and the grants gen_ddl produces (`svc_agent` read and write, `agent_read` select).
- **Column `agent.agent_run.goal text`:** `CHECK (goal IS NULL OR is_test)`. Its comment: "Mục tiêu chưa lưu của lượt chạy thử (Prompt Studio)".
- **Migration:**
  - The UP is the generated DDL of the table and the column, made idempotent: `CREATE TABLE IF NOT EXISTS`, `ADD COLUMN IF NOT EXISTS`, `DROP CONSTRAINT IF EXISTS` then `ADD`, `DROP POLICY IF EXISTS` then `CREATE`.
  - It is wrapped in `SET LOCAL ROLE da_owner; … RESET ROLE;` and writes no rows.
  - The DOWN drops the column and the table.

- [ ] **Step 1: Write the failing migrate tests.**
  - `test_v3_0096_matches_fresh_install`: upgrade from `v3_0095` and compare the table, the column and the constraint names with a fresh install.
  - `test_agent_template_refuses_data_scope`: inserting a `config` of `{"goal":"x","data_scope":{}}` raises `CheckViolation`.
  - `test_agent_run_goal_only_on_test_runs`: `goal` with `is_test = false` raises `CheckViolation`; with `is_test = true` it is accepted.
  - `test_agent_template_org_isolation`: a row of another org is invisible under `app.org_id`.
- [ ] **Step 2: Run them.** `make test-integration INTEGRATION_SUITES=migrate:migrate PYTEST_ARGS="tests/integration/migrate/test_agent_template.py"`. Expect FAIL.
- [ ] **Step 3: Implement.** Edit the source, then `definitions.json`, then gen_ddl, gen_orm and the revision. The ORM class is `agent.AgentTemplate`, and `AgentRun.goal` appears.
- [ ] **Step 4: Run the tests and the gates.**
  - The same migrate test, plus `tests/integration/migrate/test_structure.py` and `test_orm.py`.
  - `make lint` and `make type-v3`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(schema): agent.agent_template and the unsaved goal of a test run (UI-14)`.

### Task 2: Templates module and the template routes

**Files:**
- Create:
  - `backend/services/api/modules/agent/templates.py`: the built-ins, resolve, visibility and the routes. Include its router the way `agent/__init__.py` includes `tasks.router`. List `instantiate` and `count_use` (Task 3) in that docstring's public interface, since `org/me.py` calls them.
  - `tests/integration/api/test_agent_templates.py`: reuse `AgentWorld`, `client`, `owner_headers`, `other_headers`, `new_agent` and `execute` from `test_agent.py`, as `test_agent_deployments.py` reuses `test_agent_lock_retry`.
- Modify:
  - `agent/schemas.py`;
  - `agent/routes.py`: `_check_scope` uses `visible_skills`, and `_screen_agents` sets `can_manage`;
  - `kernel/etag.py`: `REQUIRED` gains `agent-templates`;
  - the catalogue files (tab4.md, `a2_endpoints.json`, `a3_contract.json`, `test_catalogue.py` count);
  - `docs/design/checklist/coverage.md`.

**Interfaces (schemas):**
- `class TemplateConfig(BaseModel)`:
  - `goal: str = Field(min_length=1, max_length=4_000)`;
  - `skill_ids`, `autonomy`, `checkpoints`, `denied_actions`, `limits`, `model_by_task` and `tools: list[ToolIn]`, with the same defaults as today.
- `class ConfigCreate(TemplateConfig)`: adds `data_scope` and `change_note`. Its fields and their validation are unchanged.
- `TemplateSource = Literal["builtin", "org"]`.
- `class TemplateSummary(_Row)`:
  - `id`, `name`, `description: str | None`, `source: TemplateSource`, `kind: AgentKind`;
  - `skill_count: int`, `use_count: int`;
  - `created_by: uuid.UUID | None`, `created_at: datetime.datetime | None`;
  - `can_edit: bool = False`, `can_delete: bool = False`.
- `class TemplateSkill(BaseModel)`: `id`, `name: str | None`, `visible: bool`.
- `class TemplateView(TemplateSummary)`: `config: TemplateConfig`, `skills: list[TemplateSkill]`, `from_agent_id: uuid.UUID | None`.
- `class TemplatePage(BaseModel)`: `items: list[TemplateSummary]`, `next_page_token: str | None`, `counts: dict[TemplateSource, int]`.
- `class TemplateSave(BaseModel)`: `name: str | None` (1–500; defaults to the agent's name), `description: str | None` (≤ 4000), `config_version: int | None` (≥ 1).
- `class TemplatePatch(BaseModel)`:
  - `extra="forbid"`;
  - `name` (1–500, an explicit null is 422, as in `AgentPatch`) and `description` (≤ 4000).
- `AgentSummary.can_manage: bool = False`.

**Interfaces (`templates.py`):**
- `NAMESPACE: uuid.UUID`, a fixed literal.
- `@dataclass(frozen=True) class Template`:
  - `id`, `name`, `description`, `kind`, `config: TemplateConfig`;
  - `source: TemplateSource`, `created_by`, `from_agent_id`, `use_count`.
- `BUILTIN: tuple[Template, ...]`. It holds three entries, rewritten from `org/me.py` `_TEMPLATES`:
  - kinds `analysis`, `reconcile` and `report`;
  - the goal is today's description;
  - `autonomy="propose_approve"`;
  - `checkpoints=["before_write_derived","send_external"]`;
  - `denied_actions=["modify_source_data","send_external"]`;
  - `tools=[ToolIn(tool="query", permission_level="read")]`;
  - id `uuid.uuid5(NAMESPACE, code)`.
- `async def resolve(session, principal, template_id: uuid.UUID) -> Template | None`: a built-in, or a live org row.
- `async def visible_skills(session, skill_ids: Sequence[uuid.UUID], data_space: uuid.UUID, owner_user_id: uuid.UUID) -> list[uuid.UUID]`. The kept ids, in order, by today's `_check_scope` rule (org, or this space's `data_space` scope, or the owner's own `personal` scope in this space).
- `async def skill_names(session, ids) -> dict[uuid.UUID, str]`.

**Interfaces (routes, operation ids):**
- `GET /v1/agent-templates` (`listAgentTemplates`, capability `ask`):
  - query `q` (ILIKE on name and description), `source`, `page_size` and `page_token`;
  - the built-ins (filtered) come first on the first page and are not counted in `page_size`;
  - org rows are keyset on `created_at desc, id`;
  - `counts` covers the filters except `source`.
- `GET /v1/agent-templates/{id}` (`getAgentTemplate`, `ask`): returns `TemplateView`, and the skills' `visible` is for this Data Space and the viewer. An unknown id, or one of another org, is 404.
- `POST /v1/agents/{id}:save-as-template` (`saveAgentAsTemplate`, `create_agent`, 201):
  - `_owned_agent`, then `_serving_config` (or the `config_version` asked for), then a snapshot of `TemplateConfig` with the tools from `agent_tool`;
  - writes the row, audit `agent_template.saved` and the outbox;
  - returns `TemplateView`.
- `PATCH /v1/agent-templates/{id}` (`patchAgentTemplate`, `create_agent`):
  - a built-in id is 409 `invalid_state`;
  - someone other than `created_by` gets 403;
  - lock the row, then `still_current(request, row.updated_at)`;
  - audit and the event `agent_template.updated`.
- `DELETE /v1/agent-templates/{id}` (`deleteAgentTemplate`, A2 capability `create_agent, admin`, 204):
  - a built-in is 409;
  - neither the creator nor `admin` is 403;
  - sets `deleted_at`, audit, the event `agent_template.deleted`.

- [ ] **Step 1: Write the failing tests** in `test_agent_templates.py`:
  - `test_builtins_listed_for_a_new_org_without_rows`: three items with `source == "builtin"` and `counts["builtin"] == 3`, and `SELECT count(*) FROM agent.agent_template` is 0.
  - `test_save_as_template_drops_data_scope_and_is_a_snapshot`:
    - the agent's config has `data_scope={"metrics":[…]}`;
    - the template's `config` has no `data_scope` key;
    - a later `POST …/configs` with a new goal leaves the template's `config.goal` unchanged.
  - `test_steward_saves_others_agent_as_template` returns 201, and a plain `create_agent` user who is not the owner gets 403.
  - `test_template_detail_marks_invisible_skills`.
  - `test_list_filters_source_and_q`.
  - `test_builtin_patch_and_delete_are_409`: the PATCH with a valid If-Match is 409, and the DELETE is 409.
  - `test_patch_template_without_if_match_is_428`.
  - `test_rename_others_template_403_admin_deletes`: the PATCH by another user is 403, the DELETE by `admin` is 204, and the list then excludes the row.
  - `test_template_of_other_org_is_404`.
  - `test_template_writes_audit_and_outbox`.
- [ ] **Step 2: Run them.** `make test-integration INTEGRATION_SUITES=api:api PYTEST_ARGS="tests/integration/api/test_agent_templates.py"`. Expect FAIL.
- [ ] **Step 3: Implement** the schemas, `templates.py`, the routes, the A2 and A3 rows (A3 lists the 409, 403, 428 and 404), the build_a3 run and `make design-checklist`.
- [ ] **Step 4: Run the tests and the gates.**
  - The test above, plus `tests/integration/api/test_agent.py` (whose `_check_scope` behaviour is unchanged).
  - `make test-unit UNIT_SUITES=api:api PYTEST_ARGS="tests/unit/api/test_catalogue.py tests/unit/api/test_a3_contract.py"`.
  - `make lint`, `make type-v3` and `make lint-imports`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(agent): agent templates, built-in in code and saved per organisation (UI-14)`.

### Task 3: Create from a template, draft from a template, `:copy`, `:try-agent`

**Files:**
- Modify:
  - `agent/routes.py`: `create_agent`, `draft_agent` and the new `copy_agent`;
  - `agent/schemas.py` and `agent/templates.py`;
  - `org/me.py`: delete `_TEMPLATES`; `:try-agent` uses `templates.py`;
  - `org/schemas.py`: delete `AgentTemplateChoice` and `OnboardingView.templates`; `OnboardingAgentRequest.template_ref: uuid.UUID`;
  - the catalogue (the `:copy` row, the A3 of `POST /v1/agents`, `:try-agent` and `GET /v1/me/onboarding`);
  - `test_catalogue.py`;
  - `tests/integration/api/test_agent.py` (the onboarding test).
- Test: `tests/integration/api/test_agent_templates.py` (extended).

**Interfaces:**
- `class AgentCreated(AgentView)`: `skipped_skills: list[str] = Field(default_factory=list)`. It is the response of `POST /v1/agents` and of `:copy`.
- `class AgentCopy(BaseModel)`: `code` (1–100), `name` (1–500).
- In `templates.py`:
  - `@dataclass class Instance`: `kind: str`, `config: ConfigCreate`, `skipped_skills: list[str]`;
  - `async def instantiate(session, principal, template_id, data_space, owner_user_id, kind: str | None) -> Instance`:
    - an unknown id is 422 `validation_failed` on field `template_ref`;
    - a `kind` that differs from the template's is 422 on field `kind`;
    - the config gets `data_scope={}`.
  - `async def count_use(session, template: Template) -> None`: `use_count + 1` on an org row; a no-op for a built-in (deviation 1).
- **`create_agent`:** with `template_ref`, it calls `instantiate`:
  - without a body `config`, it uses `instance.config`;
  - it always calls `count_use`.
- **`draft_agent`:** with `template_ref`, it returns the template snapshot (`out_of_scope` = the skipped names) and does not count.
- **`POST /v1/agents/{id}:copy`** (`copyAgent`, `create_agent`, 201):
  - it reads the source with `_agent` (anyone who can read it);
  - the new `AgentDef` has `status="draft"`, the body's code and name, `owner_user_id=principal.user_id` and `template_ref=None`;
  - its config is the serving version through `_add_config`, after `visible_skills(owner=principal.user_id)`;
  - its tools are copied; no triggers, memory, budget or runs;
  - it writes `open_agent_account` after the commit, as `create_agent` does;
  - audit and the event `agent.copied`, with `from_agent_id` in the payload.
- **`:try-agent`:**
  - it calls `instantiate(kind=None)` and `count_use`;
  - the agent's `name` is the template's name and its `kind` the template's kind;
  - its config is the full snapshot (with `agent_tool` rows);
  - an unknown template is 422 `invalid_request`, as A3 says.

- [ ] **Step 1: Write the failing tests:**
  - `test_create_from_template_uses_snapshot_and_counts`: no `config`, so the agent's config matches the template and `use_count` is 1.
  - `test_use_template_in_other_space_skips_invisible_skills`: the template has a `data_space`-scope skill of space A, is used in space B, and the answer's `skipped_skills == [<name>]`.
  - `test_create_from_template_kind_mismatch_is_422`.
  - `test_draft_from_template_does_not_count`: `use_count` stays 0, and `goal` equals the template goal.
  - `test_builtin_use_count_counts_agents`: after a `:try-agent` with a built-in, the list shows `use_count == 1`.
  - `test_try_agent_with_template_id_creates_full_config`: the tools and checkpoints of the snapshot are there, and the run is `is_test`.
  - `test_try_agent_unknown_template_is_422`.
  - `test_copy_is_a_draft_owned_by_copier_with_data_scope`.
  - `test_copy_skips_triggers_memory_runs`.
  - `test_copy_duplicate_code_is_409`.
  - `test_copy_drops_others_personal_skills`.
  - `test_onboarding_has_no_templates_field`.
  - In `test_agent.py`, the onboarding test now posts a built-in uuid and no longer asserts `templates`.
- [ ] **Step 2: Run them.** `make test-integration INTEGRATION_SUITES=api:api PYTEST_ARGS="tests/integration/api/test_agent_templates.py tests/integration/api/test_agent.py"`. Expect FAIL.
- [ ] **Step 3: Implement.** Grep for `AgentTemplateChoice`, `_TEMPLATES` and `"templates"` repo-wide (CLAUDE.md §2) before deleting.
- [ ] **Step 4: Run the tests and the gates.**
  - The tests above, the api unit catalogue tests, `make lint`, `make type-v3` and `make lint-imports`.
  - `make deadcode`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(agent): create or try an agent from a template, copy an agent (UI-14)`.

### Task 4: Test run with an unsaved goal (api and worker)

**Files:**
- Modify:
  - `agent/rules.py`: `TRIAL_BLOCKING = frozenset({"queued", "planning", "running"})`;
  - `agent/schemas.py`;
  - `agent/routes.py`: `create_test_run`, `list_runs` and `retry_run`;
  - `worker_agent/runs.py`;
  - the catalogue A3 rows of `test-runs` and `GET /v1/runs`.
- Test:
  - `tests/integration/api/test_agent_templates.py`, or a new `test_agent_trials.py`;
  - `tests/integration/worker_agent/test_runs.py`.

**Interfaces:**
- `TrialRunCreate.goal: str | None = Field(default=None, min_length=1, max_length=4_000)`.
- `RunSummary.goal: str | None = None`, read from the row, so `RunView` carries it too.
- **`create_test_run`:**
  - under the `_owned_agent` lock, an agent with a test run whose status is in `TRIAL_BLOCKING` gets `Problem(409, "invalid_state", …, errors=[FieldError(field="run_id", code="active_test_run", message=str(id))])`;
  - otherwise `AgentRun(goal=body.goal, …)`.
- `GET /v1/runs` takes `is_test: bool | None`.
- `retry_run` copies `goal`.
- **Worker:**
  - `async def run_goal(session, run: agent.AgentRun, config: agent.AgentConfig) -> str` in `runs.py` returns `run.goal or await background_tasks.goal_of(session, run) or config.goal`;
  - the line about 837 uses it;
  - `_audit_flow` takes `goal: str` in place of reading `config.goal` (deviation 3).

- [ ] **Step 1: Write the failing tests:**
  - `test_trial_goal_is_stored_and_no_config_is_added`: the run's `goal` equals the body goal, `GET /v1/runs/{id}` returns `goal`, and the count of `agent_config` rows is unchanged.
  - `test_trial_goal_length_is_validated`: an empty goal and one of 4001 characters are both 422.
  - `test_second_trial_while_running_is_409_with_run_id`: set the first run's status to each of `queued`, `planning` and `running` in turn, and `errors[0].message` equals the first run's id.
  - `test_trial_allowed_while_waiting_human`: also with `paused`.
  - `test_runs_filter_is_test`.
  - `test_retry_keeps_goal`.
  - Worker `test_trial_run_uses_run_goal`: a test run with `goal="X"` plans its questions from "X", not from `config.goal`.
  - Worker `test_data_quality_trial_uses_run_goal`.
- [ ] **Step 2: Run them.** The api integration suite with the test file, and `make test-integration INTEGRATION_SUITES=worker_agent:worker-agent PYTEST_ARGS="tests/integration/worker_agent/test_runs.py"`. Expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the gates.**
  - Both suites, plus `tests/unit/api/test_agent_rules*.py` if it exists.
  - The catalogue unit tests, `make lint` and `make type-v3`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(agent): a test run can try an unsaved goal, one at a time (UI-14)`.

### Task 5: Types, clients, mocks, onboarding and Create agent

**Files:**
- Regenerate: `make api-types` (`openapi.json`, `schema.ts`).
- Create:
  - `frontend/src/lib/v1/agentTemplates.ts`;
  - `frontend/src/lib/v1/agentTemplates.test.ts`.
- Modify:
  - `lib/v1/client.ts` (`IF_MATCH_REQUIRED` gains `agent-templates`);
  - `lib/v1/agentBuilder.ts`: delete `listTemplates`, the `AgentTemplate` PROPOSAL interface and `template_ref`'s PROPOSAL note; add `startTrial`;
  - `lib/v1/api.ts`: `listRuns` takes `is_test`, and `readRun` maps `goal`;
  - `lib/v1/types.ts`: `AgentRun.goal`, `AgentDef.can_manage`;
  - `lib/v1/explore.ts`: `Onboarding` loses `templates`; `tryOnboardingAgent(templateId: string)`;
  - the mocks: `mocks/agentBuilder.ts` (templates, `:copy`, `:save-as-template`, test-runs `goal` and 409, `?is_test`) and `mocks/explore.ts` (drop `templates`; `:try-agent` takes a built-in id);
  - `features/onboarding/OnboardingPage.tsx` and `features/agent-builder-v3/CreateAgentPage.tsx`, with their tests.

**Interfaces:**
- **`agentTemplates.ts`:**
  - `listAgentTemplates(query?: { q?: string; source?: 'builtin' | 'org'; page_token?: string }) => Promise<Schemas['TemplatePage']>`
  - `getAgentTemplate(id) => Promise<Schemas['TemplateView']>`
  - `saveAsTemplate(agentId, body: Schemas['TemplateSave'])`
  - `renameTemplate(id, body: Schemas['TemplatePatch'])`: If-Match comes from the client.
  - `deleteTemplate(id)`
  - `copyAgent(agentId, body: Schemas['AgentCopy']) => Promise<Schemas['AgentCreated']>`
- **`agentBuilder.ts`:**
  - `startTrial(agentId, body: { goal?: string; config_version?: number }) => Promise<Schemas['RunAccepted']>`;
  - `startTestRun` calls it.
- **Create agent:** `CreateAgentPage` reads `routeId` as a template id (`/agents/builder/<template id>`, opened by "Dùng mẫu này"):
  - its template list is `listAgentTemplates()`;
  - picking one sends `template_ref` (the uuid) to the draft and to the create call;
  - the proposal's `kind` is the template's.
- **Onboarding:** lists `listAgentTemplates({ source: 'builtin' })`, preselects the first, and sends its id.
- **MSW:**
  - The mocks refuse what the api refuses: PATCH or DELETE of a built-in is 409, a PATCH without If-Match is 428, a kind mismatch is 422, and a second trial while one is `running` is 409 with `errors[0].message`.
  - Built-in ids in the mock are the same uuid5 values as `templates.py`, copied as literals.

- [ ] **Step 1: Write the failing tests:**
  - `agentTemplates.test.ts`: `lists templates with counts`, `rename sends If-Match`, `copy returns skipped_skills`, `mock refuses builtin delete with 409`, `mock refuses rename without If-Match with 428`.
  - The `CreateAgentPage` test: `a template from the url prefills the draft and sends its uuid`.
  - The onboarding test: `tries the first built-in template by id`.
- [ ] **Step 2: Run them.** `make frontend-test`. Expect FAIL.
- [ ] **Step 3: Implement.** Run `make api-types` first; never edit `openapi.json` or `schema.ts`.
- [ ] **Step 4: Run** `make frontend-lint`, `make frontend-test` and `make deadcode` (knip catches the deleted `listTemplates` users). Expect PASS.
- [ ] **Step 5: Commit.** `feat(frontend): agent template clients and mocks; onboarding and Create agent read real templates (UI-14)`.

### Task 6: Agent Hub page, plus Copy and Save as template on the agent pages

**Files:**
- Create:
  - `frontend/src/features/agents/AgentHubPage.tsx`;
  - `frontend/src/features/agents/agentHub.test.tsx`;
  - `frontend/src/features/agents/CopyAgentDialog.tsx`: the code and name form, used by the Hub, the Agents list and the agent page.
- Modify:
  - `frontend/src/routes.tsx`: `HUB` is `AgentHubPage`;
  - `frontend/src/constants.ts`: `{ id: 'HUB', label: 'Agent Hub', icon: 'layers' }` (or the nearest existing icon) in "Xây dựng", after `BUILDER`;
  - `components/shell/shell.test.tsx` if it counts rail items;
  - `features/agents/AgentTeamPage.tsx` (row menu) and `features/agent-builder-v3/AgentConfigPage.tsx` (header actions): "Sao chép" and "Lưu thành mẫu".

**Requirements (spec §4.4):**
- **Tab "Mẫu":**
  - a `ManagePage` with a `source` facet and its counts from `counts`, and search on `q`;
  - columns: tên, nguồn, loại, số kỹ năng, số lần dùng, người tạo (`personNames`);
  - the row opens a `DetailPanel` with the goal, the skills (an invisible skill gets a "Không thấy trong Data Space này" badge), the tools, the limits and the checkpoints;
  - "Dùng mẫu này" navigates `('agents', 'BUILDER', template.id)`;
  - "Đổi tên" (when `can_edit`) and "Xoá" (when `can_delete`, through `ConfirmDialog`).
- **Tab "Agent trong Data Space":**
  - `listAgents()` without retired agents;
  - row actions "Sao chép" (when `create_agent`) and "Lưu thành mẫu" (when `create_agent` and `can_manage`).
- A 403 shows "Thiếu quyền". A copy's `skipped_skills` is shown in the success toast.

- [ ] **Step 1: Write the failing tests:**
  - `lists templates and filters by source`;
  - `panel marks a skill not visible in this Data Space`;
  - `Dùng mẫu này opens Create agent with the template`;
  - `copy and save-as-template hidden without capability or can_manage`;
  - `a 403 shows Thiếu quyền`;
  - `copy names skipped skills`;
  - in `agentTeam.test.tsx`: `row menu offers Sao chép and Lưu thành mẫu`.
- [ ] **Step 2: Run them.** `make frontend-test`. Expect FAIL.
- [ ] **Step 3: Implement.** Use only `design-system/` components and add no new table.
- [ ] **Step 4: Run** `make frontend-lint`, `make frontend-test` and `make deadcode`. Report the line counts of `AgentTeamPage` and `AgentConfigPage`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(frontend): Agent Hub, copy and save an agent as a template (UI-14)`.

### Task 7: Prompt Studio page and the docs

**Files:**
- Create:
  - `frontend/src/features/agents/PromptStudioPage.tsx`;
  - `frontend/src/features/agents/promptStudio.test.tsx`.
- Modify:
  - `routes.tsx` (`STUDIO`) and `constants.ts` (`RAIL_PARENT.agents.STUDIO = 'TEAM'`);
  - `AgentConfigPage.tsx`: a "Thử mục tiêu" button navigates `('agents', 'STUDIO', agent.id)`; and an initial tab from `?tab=versions`, which Studio's save opens.
- Docs:
  - `docs/design/ui.md`: §3.1 lists the addresses `/agents/hub` and `/agents/studio/<id>`; §4.5 describes Hub (pattern A) and Studio (pattern B); §6 notes `listTemplates` and its PROPOSAL are gone.
  - `docs/design/agent.md`: a new §18 "Mẫu agent, sao chép và chạy thử mục tiêu": Prototype templates, the built-ins in code, the goal order (Strategy), `TRIAL_BLOCKING`.
  - `docs/DECISIONS.md`: one row D105, "Mẫu agent là bản chụp, không chứa `data_scope`; mẫu builtin nằm trong code, không ghi vào bảng".
  - `docs/BACKLOG.md`: delete the UI-14 row.
  - Delete this plan and the spec once their content is in `design/`.

**Requirements (spec §4.5):**
- **Left column:**
  - `listRuns({ agent_id, is_test: true })`, newest first;
  - each row shows the time, the goal label, the status and the cost;
  - the goal label is "v<N>" when `run.goal ?? run.title` equals the goal of config N (from `listConfigs`), otherwise "bản đang sửa".
- **Goal box:**
  - prefilled with the serving config's goal;
  - "Thử" calls `startTrial(id, { goal })`;
  - while a listed run is `queued`, `planning` or `running`, or on a 409, the button is disabled and the box links to that run.
- **Compare:**
  - the default pair is the newest run and the newest run whose goal is the serving version's;
  - when there is no such run, an offer "Chạy mục tiêu của v<N>";
  - each side uses `getTestRun` (technical view): the agent's questions, the answer with its trust label, the steps, the duration and the cost;
  - the tab "Vết" is `TraceWaterfall` + `SpanDetail` with `useSpanPick`.
- **"Lưu thành phiên bản":**
  - a dialog with a required `change_note`;
  - `createConfig` sends the serving config's fields with `goal` replaced;
  - then it navigates to the agent with `?tab=versions`.
- **Who sees what:**
  - "Thử" and "Lưu" need `create_agent` and `can_manage`;
  - a viewer who lacks them sees the runs and the compare, but not the buttons.

- [ ] **Step 1: Write the failing tests:**
  - `Thử sends the edited goal`;
  - `Thử is disabled while a trial is running`;
  - `compares the two selected runs`;
  - `default compare pairs newest with the serving version's run`;
  - `Lưu thành phiên bản requires change_note and sends serving fields with the new goal`;
  - `buttons hidden without create_agent or can_manage`.
- [ ] **Step 2: Run them.** `make frontend-test`. Expect FAIL.
- [ ] **Step 3: Implement the page, then the docs.**
- [ ] **Step 4: Run every gate once on the branch:**
  - `make lint`, `make type-v3`, `make lint-imports`, `make frontend-lint`, `make frontend-test` and `make deadcode`;
  - the repo suite and `make design-audit`;
  - `make test-related`, plus the api and worker integration files of Tasks 2–4.
  - Expect PASS.
- [ ] **Step 5: Commit.** `feat(frontend): Prompt Studio tries an unsaved goal and compares runs; docs (UI-14)`.

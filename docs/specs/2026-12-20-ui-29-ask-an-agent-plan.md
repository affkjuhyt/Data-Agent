# UI-29 Ask an agent in Agent Chat — Implementation Plan

Trạng thái: đang làm

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In Agent Chat a person picks a running agent of the Data Space and sees that agent's suggested questions. The agent answers within its serving version's scope, with the asker's own rights. The agent's owner writes the suggestions on the agent page.

**Architecture:**
- **Backend:**
  - New columns: `agent.agent_def.suggested_questions`, and `qa.question.agent_id` + `agent_config_version`.
  - Agent rules live in the `agent` module. One **Specification**, `askable`, is used both by the `GET /v1/agents?askable=true` filter and by the check in `POST /v1/questions`. The qa module reaches it only through `agent/public.py`.
  - worker-agent builds `data_scope` from the question's own columns, in `prepare.py`, through the existing `asking.config_scope`. `question.received` and `plan.edited` both go through `prepare.py`, so neither can skip the narrowing.
- **Frontend:**
  - `AskDataPage` (pattern H) gets an agent picker and `?agent=`.
  - The suggestions come from a **Strategy** in `lib/sampleQuestion.ts`: the owner's questions, else questions built from the scope, else today's starters.
  - An answer given by an agent carries a badge.
  - `AgentConfigPage` gets a suggested-questions editor and a "Hỏi agent này" button.

**Tech Stack:** FastAPI, SQLAlchemy, Alembic, pytest in the service images. React 19, TanStack Query (`useV1`), vitest + MSW. Tailwind 4 behind `frontend/src/design-system/`.

**Spec:** `docs/specs/2026-12-20-ui-29-ask-an-agent.md` (Vietnamese, approved). Read it whole. It is the authority. This plan only adds the choices the spec leaves to the implementer (spec §8) and the deviations listed under "Deviations".

## Global Constraints

**Spec values, verbatim:**
- **Suggested questions:**
  - `agent.agent_def.suggested_questions` is jsonb, an array of strings, default `[]`, with `CHECK (jsonb_typeof(suggested_questions) = 'array')`.
  - At most 6 questions, each 1–300 characters, no duplicates. Each question is trimmed at both ends.
  - An empty question, one over 300 characters, a duplicate, or more than 6 questions answers 422.
  - The suggestions are **not** part of the config version. They are edited like the name, through `PATCH /v1/agents/{id}`, with the same permission (`create_agent` and the owner or steward) and the same If-Match rule (missing is 428, stale is 412). The list replaces the whole set.
- **Who answered:**
  - `qa.question.agent_id uuid NULL` and `qa.question.agent_config_version integer NULL`, with a CHECK that both are null or both are set.
  - There is no foreign key into schema `agent` (ADR-28). The api checks the agent when the question is created.
- **`askable`:** `status = 'running'` and the agent has a serving version (`serving_config` does not refuse). An agent that is `locked`, `paused`, `draft`, `testing` or `retired` cannot be asked.
- **`POST /v1/questions` with `agent_id`**, in this order:
  1. The agent is in the question's Data Space and the asker has `ask` there (`space_agent`). Otherwise the answer is 404, as for an agent that does not exist.
  2. An agent that is not askable answers 409 `invalid_state`.
  3. The question records `agent_id` and `agent_config_version`, and `question.received` carries both.
  - Each question carries its own agent. A conversation may change agent between questions.
- **`QuestionView.agent`** is `{id, name, config_version}` on a question asked of an agent, and `null` otherwise. `AnswerView` does not change.
- **Worker:**
  - The scope comes from the question's **columns**, never from the event payload: `data_scope = asking.config_scope(session, config)` of exactly that version.
  - The asker stays the event's `user_id`. The agent's `account_user_id` is never used.
  - Documents are not narrowed. They are only searched when the agent holds `doc.search`.
  - A version that cannot be read fails the question (`agent_unavailable`). It is never answered without the narrowing.
  - The agent's goal, autonomy, checkpoints and `model_by_task` are not used.
- **Screen:**
  - The picker's first option is "Hệ thống chọn", which sends no `agent_id`. The list is `GET /v1/agents?askable=true`.
  - The URL carries `?agent=<id>`.
  - Labels: "Gợi ý cho agent này" over the owner's questions, and "Gợi ý tự động từ phạm vi của agent" over the questions built from the scope.
  - The fallback runs `starterQuestions` on the metrics in `data_scope.metrics`; with no metric list it uses the whole Data Space. `documentStarterQuestions` runs only when the agent holds `doc.search`, over the documents of the whole Data Space.
  - The badge reads "Trả lời bởi <tên agent> · v<phiên bản>" and opens the agent page.
  - A 409 shows a short notice and sets the picker back to "Hệ thống chọn".
  - The agent page edits at most 6 questions (add, delete, reorder), saved by PATCH with If-Match. The editor is shown only to someone who may manage the agent; everyone else reads.
  - "Hỏi agent này" opens `/analyst/ask?agent=<id>`.
- **Out of scope:** MCP gets no `agent_id`; there is no document scope key, no model-written suggestions and no suggestions taken from the eval set.

**Repo rules:**
- **Gates:**
  - `make lint`, `make type-v3`, `make lint-imports`, `make frontend-lint`, `make frontend-test` and `make deadcode`.
  - The repo suite: `make test-unit UNIT_SUITES=repo:dataagent/dev-tools:local`.
  - `make test-related`.
  - Run each without pipes and check its exit code.
- **Never run pytest or the generators with the host interpreter.** Suites:
  - api unit: `make test-unit UNIT_SUITES=api:api PYTEST_ARGS="…"`
  - api integration: `make test-integration INTEGRATION_SUITES=api:api PYTEST_ARGS="…"`
  - worker: `make test-integration INTEGRATION_SUITES=worker_agent:worker-agent PYTEST_ARGS="…"`
  - migrate: `make test-integration INTEGRATION_SUITES=migrate:migrate PYTEST_ARGS="…"`
- **Database workflow (`docs/design/database.md` §1, §8.2):**
  - Edit `tab3b.md` and `definitions.json` by hand. **Never run `parse_d4`.**
  - Then run `gen_ddl` and `gen_orm` in the dev-tools image: `docker run --rm -v "$PWD:/src" -w /src/backend/schema dataagent/dev-tools:local python -m csdl.gen_ddl`, then the same with `csdl.gen_orm`.
  - The migration is `v3_0098_ask_an_agent.py`, with `revision = "v3_0098"` and `down_revision = "v3_0097"`. If `v3_0098` exists on main by then, take the next number.
- **A3 catalogue (`docs/design/api.md` §3–4):**
  - **No new route.** `a2_endpoints.json` does not change, because it lists no parameters.
  - Edit the A3 rows in `catalogue/source/tab4.md`: `POST /v1/questions` (line ~695), `GET /v1/questions/{id}` (~696), `GET /v1/agents` (~1152), `GET /v1/agents/{id}` (~1155) and `PATCH /v1/agents/{id}` (~1156).
  - Regenerate `a3_contract.json` with `docker run --rm -v "$PWD/backend:/app" localhost:5001/dataagent/api:latest python -m services.api.catalogue.build_a3`.
  - Then `make design-checklist`.
  - Recount `tests/unit/api/test_catalogue.py` from the file at the time. It is **469** today and stays 469.
- **API schema changes:** every commit that changes an api schema runs `make api-types` and `make frontend-lint` in that same commit (Tasks 2 and 3). Never edit `openapi.json` or `schema.ts` by hand.
- **Screen audit:** no new screen route is planned. If one appears, it needs a row in `tests/screen_audit/apis.yaml` (the repo suite checks it). `analyst/ASK` keeps `primary_gets: ["/v1/conversations"]`.
- **Dead code:** if `make deadcode` flags a field or parameter that only the api writes for the screens, add it to `backend/.vulture_whitelist.py` with its reason. Do not delete it.
- **Commits:**
  - Stage explicit paths only, never `git add -A`.
  - If tooling rewrites `frontend/public/mockServiceWorker.js`, revert it.
  - Trailer: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Language:**
  - Code and comments are in English. Comments are rare, short and why-only (CLAUDE.md §4).
  - Docs are in Vietnamese where the file is Vietnamese. Screen copy follows `docs/design/ui.md`.
- **Rule 8b.1:** report the line counts before and after of each touched file over 200 lines. Explain any growth. Today:
  - `qa/routes.py` 1539, `qa/schemas.py` 613;
  - `agent/routes.py` 2332, `agent/schemas.py` 461, `agent/common.py` 332;
  - `prepare.py` 354;
  - `AskDataPage.tsx` 363, `AgentConfigPage.tsx` 674, `useQuestionStream.ts` ~700.
- **graphify:** run `graphify query` in `/Users/thiennlinh/Dev/Projects/Data-Agent` before the first grep for a codebase question.

## Deviations (code facts the spec did not cover)

1. **The agent check runs in its own transaction.**
   - Code fact: the qa module runs as `svc_qa`, and `definitions.json` `cross_reads.svc_qa` does not include `agent`. Other modules reach the agent module only through `agent/public.py`, as `turn_steps` and `run_usage` do.
   - So `POST /v1/questions` calls `agent.public.asked_agent(...)`, a `svc_agent` transaction, just **before** the qa transaction, not inside it.
   - Granting `svc_qa` read on `agent` was rejected because it widens the grants.
   - The race this leaves (the agent is retired between the two transactions) is harmless. The recorded version is immutable and the worker reads exactly that version.
2. **Reading the agent's name.** `GET /v1/questions/{id}` reads the name through `agent.public.agent_names(...)`, after the qa transaction closes.
3. **The stream frames are not built from the whole `QuestionView`.** They carry the plan, the status and the ids (`_stream_events`). So no frame changes. The screen already calls `GET /v1/questions/{id}` after the `answer` frame and on reopen (`useQuestionStream.ts`), and reads `agent` there.
4. **`agent_unavailable` has no `ErrorCode`.**
   - `ErrorCode` is a pinned shared contract. The `Refusal` docstring already says that "an agent that was never published is AGENT_CONFIG_ERROR".
   - So the worker ends the turn through `_end_with(..., Refusal.of(ErrorCode.AGENT_CONFIG_ERROR, message="Agent đã chọn không còn phiên bản này; hãy chọn lại agent.", next_action=NextAction.REPHRASE, detail_id=str(question_id)), status="failed")`.
   - It also logs `agent_unavailable` with the question id.
5. **The worker's role for agent tables.** The worker reads `agent.agent_config` under `turn_trace.AGENT_ROLE` (`svc_agent`) in its own session, as `notebook_agent.py` does. The question's columns are read under `svc_qa` in the existing first session of `prepare`.
6. **Columns against the payload's `data_scope`.** When `question.agent_id` is set, the columns decide and the payload's `data_scope` is ignored. Eval and notebook questions set no columns, so their payload scope keeps working unchanged.
7. **The agent page.**
   - `AgentConfigPage` is `frontend/src/features/agent-builder-v3/AgentConfigPage.tsx`, not `features/agents/`.
   - It has no "Tổng quan" tab; its tabs are Cấu hình, Phiên bản, Lượt chạy and Ghi nhớ. The "Câu hỏi gợi ý" section goes in the "Cấu hình" tab, under "Thông tin".
   - Editing is gated as the page's other owner actions are: `useCapabilities().has('create_agent') && agent.can_manage`.
8. **Where the fallback reads the scope.** The `GET /v1/agents` summaries carry neither `data_scope` nor tools. So the page reads the chosen agent with `getAgent(id)` (`AgentView.current_config.data_scope` and `.tools[].tool`).
9. **When "Hỏi agent này" shows.** The spec says "chưa nghỉ hưu và có phiên bản đang chạy". The button uses the same `askable` rule as the picker (`status === 'running' && current_config_version != null`), because a button that opens a picker which cannot hold that agent is useless.
10. **`?agent=` and navigation.**
    - `navigate()` keeps the current query string, so `?agent=` survives `navigate('analyst', 'ASK', conversationId)`.
    - `navigate()` cannot delete a key. "Hệ thống chọn" therefore writes `agent=` as an empty value, with `navigate('analyst', 'ASK', routeId, { replace: true, query: { agent: '' } })`, and the page reads an empty value as none. `AppStateContext` gets no new API.
11. **The CHECK names of a fresh install.**
    - On `qa.question`, the multi-column `question_check` already exists (`knowledge_mode`/`knowledge_at`), so the new paired check is expected to be `question_check1`.
    - On `agent.agent_def`, the new check is expected to be `agent_def_suggested_questions_check`.
    - Confirm both against a fresh install (`test_structure.py`).
12. **MCP.** `insert_question` gets a keyword `agent: AskedAgent | None = None` that `qa/public.py` never passes.

## Review Focus

1. **The scope only narrows, and the asker stays the person.** `test_a_question_asked_of_an_agent_is_held_to_its_versions_scope` (Task 4):
   - the out-of-scope metric is absent from the planner's catalogue and never read;
   - the `query.query_run` rows are the asker's, not the agent account's.
2. **Every answer path narrows, and an unreadable version never answers unscoped.** `test_an_edited_plan_of_an_agents_question_stays_in_its_scope` and `test_an_agents_question_whose_version_is_gone_fails` (Task 4).
3. **One predicate for the list and the check.** `test_askable_list_and_question_check_agree`, parametrized over `draft`, `testing`, `running`, `paused`, `locked`, `retired` and running without a version (Task 3).
4. **No agent of another Data Space, and no blind write.** `test_question_with_agent_of_another_space_is_404` (Task 3), and `test_patch_suggested_questions_owner_steward_other_and_428` (Task 2).
5. **A question always knows who answered it.** `test_question_agent_columns_null_together` (Task 1), and `test_question_records_agent_version_and_event` (Task 3).

---

### Task 1: Schema — `agent_def.suggested_questions`, `question.agent_id` and `agent_config_version`

**Files:**
- Modify:
  - `backend/schema/csdl/source/tab3b.md`:
    - D4.8 `agent.agent_def`: the column `suggested_questions | jsonb, bắt buộc, mặc định '[]' | câu hỏi gợi ý do chủ agent viết, tối đa 6; không theo phiên bản cấu hình`, plus its CHECK in the constraints line;
    - D4.6 `qa.question`: `agent_id | uuid | logic → agent.agent_def: agent đã trả lời` and `agent_config_version | integer | phiên bản cấu hình đã trả lời`, plus `CHECK ((agent_id IS NULL) = (agent_config_version IS NULL))` at the **end** of the constraints line.
  - `backend/schema/csdl/definitions.json`, by hand: the three columns and the two checks, shaped like their neighbours.
  - `backend/schema/csdl/coverage.md` stays "None.".
- Regenerate (gen_ddl, gen_orm):
  - `backend/alembic/sql/dataagent.sql`;
  - `backend/libs/dataagent_db/models/agent.py` and `models/qa.py`.
- Create:
  - `backend/alembic/versions/v3_0098_ask_an_agent.py`;
  - `tests/integration/migrate/test_ask_an_agent.py`, modelled on `test_question_answer_depth.py`.

**Interfaces:**
- The ORM gets `AgentDef.suggested_questions: Mapped[Any]`, `Question.agent_id: Mapped[uuid.UUID | None]` and `Question.agent_config_version: Mapped[int | None]`.
- **Migration:**
  - The UP is wrapped in `SET LOCAL ROLE da_owner; … RESET ROLE;` and made idempotent:
    - `ADD COLUMN IF NOT EXISTS`;
    - `DROP CONSTRAINT IF EXISTS question_check1` then `ADD CONSTRAINT question_check1 CHECK (...)`;
    - the same for `agent_def_suggested_questions_check`;
    - `COMMENT ON COLUMN` for each new column.
  - It writes no rows.
  - The DOWN drops the three columns.

- [ ] **Step 1: Write the failing migrate tests:**
  - `test_suggested_questions_default_empty_array_and_must_be_array`: a new `agent_def` reads `[]`, and a value of `'{"a":1}'` raises `CheckViolation` (use `ins`/`refused` from `test_core`).
  - `test_question_agent_columns_null_together`: both null and both set are accepted. `agent_id` alone, and `agent_config_version` alone, are both refused.
  - `test_v3_0098_upgrade_and_downgrade`: `_fresh` → upgrade to `v3_0097` → drop the three columns as a v3_0097 cluster has them → upgrade to `v3_0098` → the columns and both constraint names exist → downgrade to `v3_0097` → they are gone.
- [ ] **Step 2: Run them.** `make test-integration INTEGRATION_SUITES=migrate:migrate PYTEST_ARGS="tests/integration/migrate/test_ask_an_agent.py"`. Expect FAIL.
- [ ] **Step 3: Implement.** Edit the source, then `definitions.json`, then run gen_ddl and gen_orm, then write the revision.
- [ ] **Step 4: Run the tests and the gates.**
  - The same migrate file, plus `tests/integration/migrate/test_structure.py` and `test_orm.py`. These confirm the constraint names of deviation 11.
  - `make lint` and `make type-v3`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(schema): an agent's suggested questions, and who answered a question (UI-29)`.

### Task 2: Agent api — suggested questions, `askable`, and the public interface

**Files:**
- Modify:
  - `backend/services/api/modules/agent/schemas.py`: `AgentPatch` and its docstring ("only these three"), and `AgentSummary`.
  - `backend/services/api/modules/agent/common.py`: the `askable` Specification.
  - `backend/services/api/modules/agent/routes.py`: `list_agents` and `patch_agent`.
  - `backend/services/api/modules/agent/public.py` and `agent/__init__.py`: the docstring's public interface and `__all__`.
  - `catalogue/source/tab4.md`: the rows `GET /v1/agents`, `GET /v1/agents/{id}` and `PATCH /v1/agents/{id}`. Then run build_a3 and `make design-checklist`.
  - `make api-types` (`openapi.json`, `schema.ts`).
- Test:
  - Create `tests/integration/api/test_ask_an_agent.py`. Reuse `AgentWorld`, `client`, `owner_headers`, `other_headers`, `new_agent` and `execute` from `test_agent.py`.
  - Add a helper `async def askable_agent(api, world, seed, **extra) -> dict[str, Any]`: `new_agent` with a config, then `UPDATE agent.agent_def SET status = 'running'`.

**Interfaces:**
- **`schemas.py`:**
  - `SuggestedQuestion = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]`.
  - `AgentPatch.suggested_questions: list[SuggestedQuestion] | None = Field(default=None, max_length=6)`.
  - A `field_validator` refuses an explicit null, as `name` does, and duplicates after trimming (`ValueError("duplicate question")`).
  - `AgentSummary.suggested_questions: list[str] = Field(default_factory=list)`, read from the row.
- **`common.py`:**
  - `ASKABLE_STATUS = "running"`.
  - `def askable() -> ColumnElement[bool]`: `AgentDef.status == ASKABLE_STATUS AND AgentDef.current_config_version IS NOT NULL`.
  - `async def askable_config(session, row: agent.AgentDef) -> agent.AgentConfig`:
    - it answers `Problem(409, "invalid_state", "The agent cannot be asked now.")` unless `row.status == ASKABLE_STATUS`;
    - otherwise it returns `await serving_config(session, row, None)`, which keeps its own 409s.
  - These two are the only definition of "askable".
- **`routes.py`:**
  - `list_agents` takes `askable: Annotated[bool | None, Query()] = None`. With `True`, it adds `.where(askable())`.
  - `patch_agent`:
    - with `"suggested_questions" in body.model_fields_set`, it sets `owner.suggested_questions = body.suggested_questions`;
    - the `agent.updated` payload gains `suggested_questions`;
    - the permission and If-Match code does not change.
- **`public.py`:**
  - `@dataclass(frozen=True) class AskedAgent`: `id: uuid.UUID`, `name: str`, `config_version: int`.
  - `async def asked_agent(principal: Principal, data_space: uuid.UUID, agent_id: uuid.UUID) -> AskedAgent`:
    - runs in a `svc_agent` transaction;
    - calls `space_agent`, so a missing agent is 404;
    - then `askable_config`, so an agent that cannot be asked is 409;
    - returns `AskedAgent(row.id, row.name, config.version)`.
  - `async def agent_names(principal: Principal, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]`: the org's agents, soft-deleted ones included.

- [ ] **Step 1: Write the failing tests** in `test_ask_an_agent.py`:
  - `test_patch_suggested_questions_owner_steward_other_and_428`:
    - the owner gets 200 and reads the list back trimmed;
    - the steward, on an agent owned by `other`, gets 200;
    - `other` on the owner's agent gets 403;
    - a request without If-Match gets 428.
  - `test_patch_suggested_questions_validation`: 7 questions, `"  "`, 301 characters, two questions equal after trimming, and an explicit `null` are each 422.
  - `test_get_agent_and_list_carry_suggested_questions`.
  - `test_list_askable_drops_retired_and_versionless`.
- [ ] **Step 2: Run them.** `make test-integration INTEGRATION_SUITES=api:api PYTEST_ARGS="tests/integration/api/test_ask_an_agent.py"`. Expect FAIL.
- [ ] **Step 3: Implement** the schemas, the Specification, the routes, `public.py`, the A3 rows (`?askable`; the PATCH lists the 422 for `suggested_questions` and the 428), build_a3, `make design-checklist`, then `make api-types`.
- [ ] **Step 4: Run the tests and the gates.**
  - The file above, plus `tests/integration/api/test_agent.py`.
  - `make test-unit UNIT_SUITES=api:api PYTEST_ARGS="tests/unit/api/test_catalogue.py tests/unit/api/test_a3_contract.py"`, with the count still 469.
  - `make lint`, `make type-v3`, `make lint-imports` and `make frontend-lint`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(agent): an agent's suggested questions and the askable rule (UI-29)`.

### Task 3: Questions api — `agent_id` on `POST /v1/questions`, `QuestionView.agent`

**Files:**
- Modify:
  - `backend/services/api/modules/qa/schemas.py`: `QuestionCreate`, `QuestionView` and the new `QuestionAgent`.
  - `backend/services/api/modules/qa/questions.py`: `insert_question`.
  - `backend/services/api/modules/qa/routes.py`: `create_question` and `get_question`.
  - `catalogue/source/tab4.md`: the rows `POST /v1/questions` and `GET /v1/questions/{id}`. Then run build_a3, `make design-checklist` and `make api-types`.
- Test: `tests/integration/api/test_ask_an_agent.py` (extended).

**Interfaces:**
- `QuestionCreate.agent_id: uuid.UUID | None = None`.
- `class QuestionAgent(BaseModel)`: `id: uuid.UUID`, `name: str | None`, `config_version: int`.
- `QuestionView.agent: QuestionAgent | None = None`.
- **`insert_question(..., agent: AskedAgent | None = None)`:**
  - it sets `question.agent_id` and `question.agent_config_version`;
  - the `question.received` payload gains `"agent_id"` and `"agent_config_version"`, which are null without an agent.
- **`create_question`:**
  - when `body.agent_id` is set, it calls `asked = await asked_agent(principal, data_space, body.agent_id)` **before** `async with transaction(...)` (deviation 1);
  - it passes `agent=asked` to `insert_question`;
  - the parent, conversation and workspace checks do not change.
- **`get_question`:**
  - after the transaction, when `question.agent_id` is set, `view.agent = QuestionAgent(id=..., name=(await agent_names(principal, {id})).get(id), config_version=...)`;
  - `_question_view` and `_stream_events` do not change (deviation 3).

- [ ] **Step 1: Write the failing tests:**
  - `test_question_records_agent_version_and_event`:
    - `qa.question` has the agent's id and `current_config_version`;
    - the `qa.outbox` `question.received` payload has both;
    - `GET /v1/questions/{id}` returns `agent == {id, name, config_version}`.
  - `test_question_without_agent_has_null_agent`.
  - `test_question_with_agent_of_another_space_is_404`: also an unknown id is 404.
  - `test_askable_list_and_question_check_agree`:
    - parametrized over `draft`, `testing`, `running`, `paused`, `locked`, `retired` and "running, `current_config_version` null";
    - for each case, the agent is in `GET /v1/agents?askable=true` exactly when `POST /v1/questions` answers 202, and otherwise the POST answers 409 `invalid_state`.
  - `test_follow_up_may_change_agent`: two questions in one conversation, with agent A and then no agent, each record their own.
  - `test_unknown_field_still_refused`: `agent` (not `agent_id`) is 422, since `extra="forbid"` is kept.
- [ ] **Step 2: Run them.** `make test-integration INTEGRATION_SUITES=api:api PYTEST_ARGS="tests/integration/api/test_ask_an_agent.py"`. Expect FAIL.
- [ ] **Step 3: Implement.** The A3 of `POST /v1/questions` adds `agent_id`, `404 not_found (agent không có trong Data Space)` and `409 invalid_state (agent không hỏi được)`. The A3 of `GET /v1/questions/{id}` adds "Kèm agent đã trả lời (id, tên, phiên bản) khi hỏi theo agent".
- [ ] **Step 4: Run the tests and the gates.**
  - The file above, plus `tests/integration/api/test_conversations.py` and `test_qa_query.py`, and the api unit catalogue tests.
  - `make lint`, `make type-v3`, `make lint-imports` and `make frontend-lint`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(qa): a question can be asked of an agent, and says which version answered (UI-29)`.

### Task 4: Worker — the scope from the question's columns

**Files:**
- Modify:
  - `backend/services/worker_agent/asking.py`: add `asked_scope` next to `config_scope`.
  - `backend/services/worker_agent/agentic/turn/prepare.py`: `prepare`.
  - Its docstring line "a person's question carries none" becomes the new rule.
  - `backend/services/worker_agent/turn_mode.py`: `decide` already reads the question. Its `SCOPED` test becomes `event.payload.get("data_scope") or question.agent_id is not None`, so the route metric counts these turns as scoped. Update the module docstring to match.
- Test:
  - `tests/integration/worker_agent/test_agent_every_question.py`. Reuse `_bank`, `Agent`, `_agent`, `_step`, `answer_of`, `_runs` and `_step_statuses`. Seed the `agent_def`, `agent_config` and `agent_tool` rows, and set the question's two columns.
  - `tests/unit/worker_agent/test_turn_mode.py`: `test_a_question_asked_of_an_agent_is_scoped`.

**Interfaces:**
- `async def asked_scope(org_id: uuid.UUID, user_id: uuid.UUID, agent_id: uuid.UUID, version: int) -> dict[str, Any] | None`:
  - it opens `scoped_session(turn_trace.AGENT_ROLE, org_id, user_id)`;
  - reads the `agent.AgentConfig` with that `agent_id`, that `version` and the org's `AgentDef`;
  - returns `await config_scope(session, config)`, or `None` when the config is not found.
- **`prepare`:**
  - the first session also keeps `question.agent_id` and `question.agent_config_version`;
  - after the `forbidden` check, with an agent, it sets `raw_scope = await asking.asked_scope(...)`; without one, `raw_scope = payload.get("data_scope")`;
  - with an agent and `raw_scope is None`, it logs `agent_unavailable`, calls `_end_with(... AGENT_CONFIG_ERROR ..., status="failed", edited_plan_id=s.edited_plan_id)` (deviation 4), sets `s.ended = True` and returns;
  - `DataScope.of(raw_scope)` and the code after it do not change;
  - if importing `asking` from `prepare.py` makes a cycle, move `config_scope` and `asked_scope` into `data_scope.py` and update `agent_evals.py` and `notebook_agent.py` (one place either way).

- [ ] **Step 1: Write the failing tests:**
  - `test_a_question_asked_of_an_agent_is_held_to_its_versions_scope`:
    - the version's `data_scope = {"metrics": ["DU_NO"]}` with a `query.semantic` grant, and the event payload carries **no** `data_scope`;
    - `NPL_RATIO` is not in the planner's system prompt;
    - the NPL version is never read;
    - the `query_run` rows have `created_by` equal to the asker, not the account's `account_user_id`.
  - `test_an_edited_plan_of_an_agents_question_stays_in_its_scope`: a `plan.edited` event (with no `data_scope`) on that question still leaves `NPL_RATIO` out.
  - `test_an_agent_without_doc_search_does_not_search_documents`: the planner is offered no `search_documents`.
  - `test_an_agents_answer_keeps_its_trust_code_and_sql`: `qa.answer.trust_code` is not null, and its figures name a `query_run_id` (invariant 14).
  - `test_an_agents_question_whose_version_is_gone_fails`:
    - the columns name version 9, which does not exist;
    - the question's status is `failed`;
    - `asking.refusal_code(answer) == "AGENT_CONFIG_ERROR"`;
    - no `query_run` row exists.
- [ ] **Step 2: Run them.** `make test-integration INTEGRATION_SUITES=worker_agent:worker-agent PYTEST_ARGS="tests/integration/worker_agent/test_agent_every_question.py"`. Expect FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests and the gates.**
  - The file above, plus `test_agent_evals.py` and `test_notebook_agent.py`, whose payload-scope path must be unchanged.
  - `make test-unit UNIT_SUITES=worker_agent:worker-agent PYTEST_ARGS="tests/unit/worker_agent/test_turn_mode.py"`.
  - `make lint`, `make type-v3` and `make lint-imports`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(agent): a question asked of an agent is answered within that version's scope (UI-29)`.

### Task 5: Frontend — clients, mocks, the Agent Chat picker, suggestions and the badge

**Files:**
- Modify:
  - `frontend/src/lib/v1/api.ts`: `listAgents(query?: { askable?: boolean })`.
  - `lib/v1/types.ts` and `readAgent`: `AgentDef.suggested_questions: string[]`.
  - `lib/v1/questions.ts`: `askQuestion(..., opts?: { sessionId?; answerDepth?; agentId?: string | null })` sends `agent_id` only when it is set.
  - `lib/sampleQuestion.ts`: the Strategy.
  - `features/ask/hooks/useQuestionStream.ts`:
    - the options `useQuestionStream({ agentId?: string | null; onAgentRefused?: () => void })`;
    - `AskMessage.answeredBy` is filled from `getQuestion(...).agent` on the answer path and on hydrate.
  - `features/ask/types.ts`: `answeredBy?: { id: string; name: string; configVersion: number }`.
  - `features/ask/AskDataPage.tsx`:
    - the picker, `?agent=` and the suggestions;
    - delete the comment "The agent that answers is chosen by the system: POST /v1/questions has no agent field (A3)".
  - `features/ask/chat/EmptyChat.tsx`: `startersLabel?: string` drawn over the list.
  - `features/ask/chat/AssistantTurn.tsx` (or `TurnFooter.tsx`): the badge.
  - The mocks:
    - the `GET /v1/agents` handler honours `?askable=true`, and its agents have `suggested_questions`;
    - `mocks/questions.ts`: the POST takes `agent_id` (an unknown id is 404, a retired or paused agent is 409 `invalid_state`), and `GET /v1/questions/:id` returns `agent`.
- Create:
  - `frontend/src/features/ask/chat/AgentPicker.tsx`: a design-system `Select`, with "Hệ thống chọn" plus the askable agents;
  - `frontend/src/lib/sampleQuestion.test.ts`.

**Interfaces:**
- In `lib/sampleQuestion.ts`:
  - `export type SuggestionSource = 'owner' | 'scope' | 'space'`.
  - `export function agentSuggestions(input: { agent: AgentDetail | null | undefined; model: ExploreModel | null | undefined; documentTitles: string[] }): { source: SuggestionSource; label: string | null; questions: string[] }`. In order:
    1. `agent.suggested_questions` when it is not empty → `'owner'`, "Gợi ý cho agent này";
    2. an agent → `'scope'`, "Gợi ý tự động từ phạm vi của agent":
       - `starterQuestions` over the model restricted to metrics whose `code` or `id` is in `current_config.data_scope.metrics` (the whole model when that list is absent or empty);
       - plus `documentStarterQuestions(documentTitles)` only when `current_config.tools` has `tool === 'doc.search'`;
    3. no agent → `'space'`, `label: null`, today's `[...starterQuestions(model, 3), ...documentStarterQuestions(titles)]`.
  - `export const isAskable = (agent: { status: string; current_config_version: number | null }) => agent.status === 'running' && agent.current_config_version != null`, used by the agent page (deviation 9).
- **`AskDataPage`:**
  - `agentId = new URLSearchParams(searchStr).get('agent') || null`; an empty value is none (deviation 10);
  - `useV1(['listAgents', 'askable'], () => listAgents({ askable: true }))`, and `useV1(['getAgent', agentId], agentId ? () => getAgent(agentId) : null)`;
  - picking an agent calls `navigate('analyst', 'ASK', routeId, { replace: true, query: { agent: id } })`, and "Hệ thống chọn" sends `agent: ''`;
  - `onAgentRefused` raises a toast (or `Notice`) "Agent này không còn hỏi được; đã chuyển về Hệ thống chọn." and sets the picker to "Hệ thống chọn".
- **Badge:** "Trả lời bởi {name} · v{configVersion}", a ghost link that calls `navigate('agents', 'AGENT', id)` (another app: a page load).

- [ ] **Step 1: Write the failing tests:**
  - `sampleQuestion.test.ts`:
    - `owner questions win over the scope`;
    - `scope metrics when the owner wrote none`;
    - `whole space metrics when the scope names none`;
    - `documents only with doc.search`;
    - `space starters without an agent`.
  - `useQuestionStream.test.tsx`:
    - `posts agent_id of the chosen agent`;
    - `posts no agent_id for Hệ thống chọn`;
    - `a 409 for the chosen agent calls onAgentRefused`;
    - `answeredBy comes from the question's agent`.
  - `AskDataPage.test.tsx`:
    - `?agent= preselects the agent and shows its owner's questions under Gợi ý cho agent này`;
    - `an agent without questions shows Gợi ý tự động từ phạm vi của agent`;
    - `clicking a suggestion asks it`;
    - `the picker lists only askable agents`;
    - `the answer badge names the agent and version`.
- [ ] **Step 2: Run them.** `make frontend-test`. Expect FAIL.
- [ ] **Step 3: Implement.** Use only `design-system/` components.
- [ ] **Step 4: Run** `make frontend-lint`, `make frontend-test` and `make deadcode`. Report the line counts of `AskDataPage.tsx` and `useQuestionStream.ts`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(frontend): ask an agent in Agent Chat, with its suggested questions (UI-29)`.

### Task 6: The agent page and the docs

**Files:**
- Modify:
  - `frontend/src/features/agent-builder-v3/AgentConfigPage.tsx`:
    - a "Câu hỏi gợi ý" section in the "Cấu hình" tab, under "Thông tin";
    - a "Hỏi agent này" header action.
  - `frontend/src/features/agent-builder-v3/agentBuilder.test.tsx`.
  - The agent mock `PATCH */v1/agents/:id` (`mocks/agentBuilder.ts`): it takes `suggested_questions` and refuses more than 6 questions, or an empty or duplicate one, with 422.
- Docs:
  - `docs/design/ui.md`:
    - §5.1/§5.2: the picker, `?agent=`, the three suggestion sources and their labels, the badge and the 409;
    - §4.5: the agent page's "Câu hỏi gợi ý" and "Hỏi agent này".
  - `docs/design/agent.md`:
    - a new §19 "Hỏi một agent ở Agent Chat": the scope from the question's columns, only narrowing, the asker stays the person, no goal or autonomy, `AGENT_CONFIG_ERROR` when the version is gone, the `askable` Specification;
    - fix the §2 line "`api` ghi câu hỏi và phát `question.received`" to name the two new fields;
    - the §1 `SCOPED` row also covers a question asked of an agent.
  - `docs/design/api.md`, the event table (line ~374): `question.received` carries `agent_id` and `agent_config_version`.
  - `docs/DECISIONS.md`: one row **D107**, "Câu gợi ý của agent không theo phiên bản cấu hình; hỏi theo agent chỉ thu hẹp phạm vi, người hỏi vẫn là người". It links to `[agent](design/agent.md)` §19.
  - `docs/BACKLOG.md`: delete the UI-29 row.
  - Do **not** delete the spec or this plan. The controller deletes them after the final review.

**Interfaces:**
- **Editor:**
  - a local `string[]` copy of `agent.suggested_questions`;
  - per row: an `Input` (maxLength 300), "Lên", "Xuống" and "Xoá"; "Thêm câu hỏi" is disabled at 6;
  - "Lưu câu hỏi gợi ý" sends `patchAgent(agent.id, { suggested_questions })`, with If-Match from the client, and invalidates `['getAgent']` and `['listAgents']`; a 412 reads the agent again, as `saveInfo` does;
  - a 422 shows the api's message;
  - without `canManage && agent.can_manage`, the list is read-only and has no buttons.
- **"Hỏi agent này":** shown when `isAskable(agent)`. It calls `navigate('analyst', 'ASK', undefined, { query: { agent: agent.id } })`.

- [ ] **Step 1: Write the failing tests** in `agentBuilder.test.tsx`:
  - `edits, reorders and saves suggested questions when the viewer may manage`;
  - `suggested questions are read-only without can_manage`;
  - `adding is disabled at six questions`;
  - `Hỏi agent này opens Agent Chat with the agent`, which asserts `navigate('analyst', 'ASK', undefined, { query: { agent: id } })`;
  - `Hỏi agent này is hidden for a paused agent`.
- [ ] **Step 2: Run them.** `make frontend-test`. Expect FAIL.
- [ ] **Step 3: Implement the page, then the docs.**
- [ ] **Step 4: Run every gate once on the branch:**
  - `make lint`, `make type-v3`, `make lint-imports`, `make frontend-lint`, `make frontend-test` and `make deadcode`;
  - the repo suite and `make design-audit`;
  - `make test-related`, plus the migrate, api and worker integration files of Tasks 1–4.
  - Report the line count of `AgentConfigPage.tsx`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(frontend): suggested questions on the agent page and Hỏi agent này; docs (UI-29)`.

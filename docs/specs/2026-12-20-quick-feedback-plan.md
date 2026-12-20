# Phản hồi nhanh — Implementation Plan

Trạng thái: chờ duyệt

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Readers rate every answer with 👍/👎, and 👎 can carry a reason or a report. Stewards review the
reports on one page and send a confirmed one into an eval set, where it becomes a real, scored eval item.

**Architecture:**
- The api module `qa` keeps one current up/down per person and answer. `under_review` and the three-thumbs count
  skip superseded rows.
- A new list route serves the steward page.
- `feedback.sent_to_eval` gets its missing consumer in worker-agent (outbox → consumer, ADR-06).
- The frontend replaces `ReportDialog` with an inline `TurnFeedback` popover, and adds a pattern-A page
  `data/FEEDBACK`.

**Tech Stack:** FastAPI + SQLAlchemy async, Alembic raw SQL, worker-agent outbox consumers, React 19 + TanStack
Query + React Aria, MSW, vitest, pytest (testcontainers).

**Spec:** `docs/specs/2026-12-20-quick-feedback.md` (approved 20/12/2026).

## Global Constraints

**Rules**
- Repo rules: `CLAUDE.md` §1 command surface, §2 deletion with evidence, §4 comments say why, §8 definition of
  done.
- Host Python 3.10 never runs the tests. Use the make targets, which run in the service images.
- Migration: `backend/alembic/versions/v3_0094_feedback_superseded.py`, `down_revision = "v3_0093"`.
  Renumber at merge if `main` has moved.

**Data rules**
- `qa.feedback.status` values: `open`, `in_review`, `confirmed`, `rejected`, `superseded`.
- Partial unique index `feedback_answer_id_user_id_idx` on `qa.feedback (answer_id, user_id)
  WHERE rating IN ('up','down') AND status <> 'superseded' AND decided_at IS NULL`.
- Supersede rule: a new `up`/`down` row turns the same person's undecided `up`/`down` rows on that answer into
  `superseded`. A `wrong` row and a decided row are never superseded.
- `my_feedback` = the reader's newest row for the answer, any rating, superseded excluded.
- `error_kind` values, with their chip labels:

  | `error_kind` | Chip |
  | --- | --- |
  | `wrong_scope` | Hiểu sai câu hỏi |
  | `wrong_metric` | Sai chỉ số |
  | `wrong_period` | Sai kỳ |
  | `wrong_number` | Sai con số |
  | `wrong_document` | Sai tài liệu |
  | `other` | Khác |
- HITL subject kind `feedback` (added to `libs/contracts/hitl_subject.py`, to the inbox CHECK and to
  `SUBJECT_PAGE` → `{ area: 'data', page: 'FEEDBACK' }`).

**Eval item**
- Eval item from feedback:
  - `origin = 'feedback'`, `origin_ref` = feedback id;
  - `status = 'active'`, `verification_status = 'draft'`;
  - `input = pii.mask_deep({"question": text, "history": [{"role": "user", "text": …}, …]})`;
  - `expected = {"value": <expected>}` unless already a dict;
  - id = the `eval_item_id` reserved by `:to-eval`.

**Routes**
- `GET /v1/feedback` and the existing PATCH and `:to-eval` need capability `approve`.

**Copy**

| Thing | Text |
| --- | --- |
| Toast after 👍 | Cảm ơn phản hồi |
| Popover's accessible name | Vì sao chưa tốt? |
| Popover fields | Sai ở đâu?, Ghi chú, Con số hoặc cách hiểu đúng |
| Checkbox | Gửi người phụ trách dữ liệu xem; nếu đúng, thêm vào bộ câu hỏi chuẩn |
| Popover button | Gửi |
| Page title | Phản hồi câu trả lời |
| Panel actions | Từ chối, Xác nhận, Xác nhận và thêm vào bộ eval |
| Deleted-conversation note | (hội thoại đã xoá) |

## Review Focus

1. **A reader flips 👎 → 👍 → 👎 quickly.**
   - Expected: exactly one non-superseded up/down row, and `my_feedback` is the last.
   - Two concurrent POSTs must not both pass the unique index into a 500. The answer row is already locked
     `FOR UPDATE`. Test the sequence (Task 2).
2. **The third thumbs-down comes from someone who earlier voted down, switched to up, and comes back down.**
   - Expected: still exactly one review, not two. Cover it in Task 2's threshold test.
3. **A reader whose answer cells are masked opens the steward page.**
   - Expected: the summary carries no masked number (invariant 13). Task 3 test with a masked figure.
4. **`:to-eval` is called while the eval set gets archived before the consumer runs.**
   - Expected: the consumer dead-letters instead of creating an item in an archived set. Task 4 test.
5. **The steward opens `/data/feedback/<id>` for a feedback of another Data Space.**
   - Expected: 404, and the panel shows "không tìm thấy". There is no leak. Task 3 api test and a Task 6 vitest.

---

### Task 1: Migration and schema mirrors

**Files:**
- Create: `backend/alembic/versions/v3_0094_feedback_superseded.py`
- Modify:
  - `backend/schema/csdl/` sources, as D100 did by hand: the qa.feedback status comment and CHECK, the index,
    and the `inbox.hitl_request` subject CHECK;
  - `backend/alembic/sql/dataagent.sql`;
  - `backend/libs/dataagent_db/models/qa.py` and `models/inbox.py` (comments, `__table_args__` index);
  - `backend/libs/contracts/hitl_subject.py`: add `"feedback"`.
- Test: `tests/integration/migrate/test_feedback_superseded.py` (new). Copy the helpers pattern of
  `test_conversation_history.py`.

**Interfaces:**
- Produces: status `superseded`, index `feedback_answer_id_user_id_idx`, subject kind `feedback`.

Steps:

- [ ] **Step 1: Write the failing migrate tests.**
  - `test_superseded_is_a_status`: after upgrading to v3_0094, an UPDATE to `superseded` succeeds. At v3_0093 it
    raises `CheckViolation`.
  - `test_one_current_vote_per_person`: two `up`/`down` rows with `status='open'` for the same
    `(answer_id, user_id)` raise `UniqueViolation`. A `wrong` row plus an `up` row succeed, and so does a
    superseded `down` plus an `open` `up`.
  - `test_feedback_is_a_subject_kind`: inserting `inbox.hitl_request` with `subject_kind='feedback'` succeeds.
  - `test_downgrade_returns_superseded_to_open`: after a downgrade, a superseded row is `open`.
    - The index is gone. The duplicates the downgrade could create are allowed again, because the index no
      longer exists.
    - Subject rows of kind `feedback` get `subject_kind` and `subject_id` set to NULL.
- [ ] **Step 2: Run** `make test-integration INTEGRATION_SUITES="migrate:migrate"
  PYTEST_ARGS="tests/integration/migrate/test_feedback_superseded.py"`. Expect FAIL (no revision v3_0094).
- [ ] **Step 3: Write the migration.**
  - Make it idempotent and give it a real downgrade.
  - Before creating the index, UPDATE existing duplicates: per `(answer_id, user_id)`, keep the newest undecided
    up/down row and mark the older ones `superseded`.
  - The subject CHECK is rebuilt from `SUBJECT_KINDS`, like v3_0088. Import the list from the contract, or
    copy it with `feedback` added. If you copy it, say why in one comment line.
- [ ] **Step 4: Mirror by hand into the schema sources and `dataagent.sql`.** Do NOT run the generator: it drops
  hand-added schema (D100 ruling).
- [ ] **Step 5: Run** the migrate suite whole: `make test-integration INTEGRATION_SUITES="migrate:migrate"`.
  Expect PASS, including test_alembic's head checks.
- [ ] **Step 6: Commit.** `feat(qa): feedback keeps one current vote per person; feedback is a request subject`.

### Task 2: One current vote, threshold and under-review, `my_feedback`, review subject

**Files:**
- Modify:
  - `backend/services/api/modules/qa/routes.py` (`create_feedback`, `_review_request`, the answer read at
    `read_answer`);
  - `qa/review.py`;
  - `qa/schemas.py` (`MyFeedback`, `AnswerView.my_feedback`).
- Test: `tests/integration/api/test_qa_answers.py`, next to `test_three_thumbs_down_open_one_review`.

**Interfaces:**
- Produces:
  - `class MyFeedback(_Row): id: uuid.UUID; rating: str; error_kind: str | None; status: str`;
  - `AnswerView.my_feedback: MyFeedback | None = None`, filled by `GET /v1/answers/{id}` for the caller.

Steps:

- [ ] **Step 1: Write the failing tests.**
  - `test_a_new_vote_supersedes_the_old_one`: up, then down. The first row is `superseded`, and
    `GET /v1/answers/{id}`.`my_feedback.rating == "down"`.
  - `test_a_report_is_never_superseded`: wrong, then up. The wrong row stays `open`, `my_feedback.rating == "up"`,
    and `under_review` is still true.
  - `test_a_decided_vote_is_never_superseded`: down, confirm it via PATCH, then up. The down row stays
    `confirmed`.
  - `test_switching_away_from_down_leaves_the_count`:
    - users A and B vote down, and A switches to up;
    - user C votes down, and no `feedback.reported` is emitted;
    - user D votes down, and exactly one `feedback.reported` with `trigger="down_votes"` is emitted.
  - `test_down_up_down_counts_once` (Review Focus 2):
    - user A votes down, up, down; users B and C vote down;
    - exactly one review is opened, `under_review` is true, and A has exactly one non-superseded down.
  - `test_under_review_ignores_superseded`: a superseded down row does not count as "decided", so the answer is
    not taken out of review.
  - `test_review_request_names_its_subject`: the `hitl.requested` payload has
    `subject == {"kind": "feedback", "id": <feedback id>}`.
  - `test_my_feedback_is_only_mine`: B reads A's answer (same space, A's conversation is shared) and sees
    `my_feedback is None`. If answers are owner-only, assert that through A's second account instead. Read
    `_answer` scope first.
- [ ] **Step 2: Run them** with `make test-integration INTEGRATION_SUITES="api:api"
  PYTEST_ARGS="tests/integration/api/test_qa_answers.py -n 0"`. Expect FAIL.
- [ ] **Step 3: Implement.**
  - In `create_feedback`, under the answer lock and before the insert, when the rating is `up` or `down`,
    UPDATE the caller's undecided up/down rows of the answer to `superseded`.
  - The voters and `already` counts add `status <> 'superseded'`.
  - `_review_request` passes `subject=("feedback", feedback.id)`.
  - `review.under_review` skips `superseded` rows entirely.
  - `read_answer` fills `my_feedback` with one select: newest non-superseded row by `created_at` for
    `principal.user_id`.
- [ ] **Step 4: Run** the qa answer tests and the whole api integration suite. Expect PASS.
- [ ] **Step 5: Commit.** `feat(qa): one current thumbs per person; my_feedback on the answer (spec quick feedback)`.

### Task 3: Steward list route and `:to-eval` with an answer key

**Files:**
- Create: `backend/services/api/modules/qa/feedback_list.py` (router included from `qa/__init__.py`, as
  `conversations.py` is).
- Modify:
  - `qa/schemas.py`;
  - `qa/routes.py` (`send_feedback_to_eval`);
  - `catalogue/source/tab4.md` (A2 row `GET /v1/feedback`, capability `approve`; A3 row; the group header
    count);
  - `a2_endpoints.json`;
  - `a3_contract.json` (`python -m services.api.catalogue.build_a3`);
  - `tests/unit/api/test_catalogue.py` (count +1);
  - `docs/design/checklist/coverage.md` (`make design-checklist`);
  - frontend `openapi.json` and `schema.ts` (`make api-types`).
- Test: `tests/integration/api/test_feedback_list.py` (new).

**Interfaces:**
- Produces:
  - `GET /v1/feedback` (operation `listFeedback`).
    - Query: `rating`, `status` (repeatable), `error_kind`, `from`, `to`, `page_size`, `page_token`.
    - Returns `FeedbackPage {items: FeedbackRow[], next_page_token, counts: {up, down, wrong}}`.
    - Newest first, keyset on `(created_at, id)`.
    - `counts` are over the same filters minus `rating`, superseded excluded.
  - `FeedbackRow(FeedbackView)` adds:
    - `question: str`;
    - `answer_summary: str | None`;
    - `conversation_deleted: bool`;
    - `reporter_name: str | None` (the existing person-name lookup).
  - `FeedbackToEval` adds:
    - `expected: Any | None = None` (default: the feedback's `expected_value`; 422 if both are empty and
      `expected_action == "answer"`);
    - `expected_action: Literal["answer","clarify","refuse_missing_source","refuse_permission","handover","flag_conflict"] = "answer"`.

    Both go in the `feedback.sent_to_eval` payload, along with `question_id` and `conversation_id`.

Steps:

- [ ] **Step 1: Write the failing tests.**
  - `test_list_newest_first_with_keyset`: 3 rows across 2 pages, then none.
  - `test_filters_and_counts`: rating, status, error_kind, from/to; superseded rows are never listed.
  - `test_list_needs_approve`: a reader with only `ask` gets 403 (A2 kernel check).
  - `test_other_space_is_invisible` (Review Focus 5): a row of space B is not listed in space A, and
    `PATCH /v1/feedback/{id}` from A gets 404.
  - `test_masked_answer_has_no_number_in_summary` (Review Focus 3): the answer's figure lies in a column masked
    for the steward, so `answer_summary` does not contain the number. Build the summary from the answer as the
    reader may read it. Reuse the masked read the answer route uses, and read it before writing.
  - `test_deleted_conversation_still_listed`: `conversation_deleted is True`.
  - `test_to_eval_defaults_expected_to_reported_value`: the event payload has `expected == "123"` and
    `expected_action == "answer"`.
  - `test_to_eval_without_any_expected_is_422`: no `expected_value`, no `expected`, `expected_action="answer"`.
- [ ] **Step 2: Run** with `PYTEST_ARGS="tests/integration/api/test_feedback_list.py -n 0"`. Expect FAIL.
- [ ] **Step 3: Implement.**
  - Use `scope.feedback_in`.
  - Fetch `question` and `answer_summary` in one join over `qa.answer` and `qa.question`, not per row.
  - The summary is the answer text cut at 280 characters, after the reader's masking.
- [ ] **Step 4: Run** the catalogue, contract and api tests, `make api-types`, `make design-checklist`, and
  `make design-audit`. Expect PASS, apart from audit lines that are already red on main.
- [ ] **Step 5: Commit.** `feat(qa): stewards list a Data Space's feedback; :to-eval takes the answer key`.

### Task 4: `feedback.sent_to_eval` consumer

**Files:**
- Create: `backend/services/worker_agent/feedback_to_eval.py`.
- Modify: `backend/services/worker_agent/main.py` (`HANDLERS`).
- Test: `tests/unit/worker_agent/test_feedback_to_eval.py`, plus one integration test in
  `tests/integration/worker_agent/` if that suite already covers a qa-outbox consumer end to end (check
  `liked.py`'s tests first and mirror them).

**Interfaces:**
- Consumes: the Task 3 payload.
- Produces: `HANDLERS = {"feedback.sent_to_eval": to_eval}`; `async def to_eval(event: Event) -> None`.

Steps:

- [ ] **Step 1: Write the failing tests.**
  - `test_creates_the_reserved_item`:
    - one `eval.eval_item` with `id == payload.eval_item_id`, `origin == "feedback"` and
      `origin_ref == feedback_id`;
    - `status == "active"`, `verification_status == "draft"`;
    - `expected == {"value": "123"}`, and `expected_action` from the payload.
  - `test_input_has_the_history`:
    - the conversation's earlier user questions (seq < this one), in order, as `history`;
    - the question itself as `question`.
  - `test_input_is_masked`: a question containing a CCCD number is stored masked (`pii.mask_deep`).
  - `test_replay_is_a_no_op`: the same event twice gives one item.
  - `test_archived_set_dead_letters` (Review Focus 4): the set is archived after `:to-eval`, so the handler
    raises the error type the relay dead-letters. Read `events.py` for the right exception, and no item is
    written.
- [ ] **Step 2: Run** `make test-unit UNIT_SUITES=worker_agent:worker-agent
  PYTEST_ARGS="tests/unit/worker_agent/test_feedback_to_eval.py -n 0"`. Expect FAIL.
- [ ] **Step 3: Implement.**
  - Read question and history with `scoped_session("svc_qa", …)`.
  - Write with `scoped_session("svc_eval", …)` (`eval_runs.ROLE`).
  - Use the history shape that `eval_runs.history_turns` reads.
- [ ] **Step 4: Run** the worker_agent unit suite and, if added, the integration test. Expect PASS.
- [ ] **Step 5: Commit.** `fix(eval): a feedback sent to an eval set becomes its item (nothing consumed feedback.sent_to_eval)`.

### Task 5: Reader's 👍/👎 (`TurnFeedback`)

**Files:**
- Create:
  - `frontend/src/design-system/icons/thumbs-up.svg` and `thumbs-down.svg`: 16×16, `stroke="#17212B"`,
    stroke-width 1.5, in the existing icons' format; add the names to `IconName`;
  - `frontend/src/lib/v1/feedback.ts`: `rateAnswer(answerId, body: FeedbackCreate)`, `type MyFeedback`,
    `type ErrorKind`, `ERROR_KINDS` (labels as in Global Constraints);
  - `frontend/src/features/ask/chat/TurnFeedback.tsx`.
- Modify:
  - `design-system/Popover.tsx`: optional `onOpenChange?: (open: boolean) => void`, passed to `DialogTrigger`;
  - `features/ask/chat/TurnFooter.tsx`: drop `onReport`/`reported`, take `answerId`, `myFeedback`; fix its
    comment;
  - `AssistantTurn.tsx`: `reported` becomes `message.myFeedback?.rating === 'wrong' || message.underReview`;
  - `AskDataPage.tsx`: drop the `reported` state, `ReportDialog` and `onReported`;
  - `answerMessage.ts` and `types.ts`: `myFeedback` from `my_feedback`;
  - `mocks/feedback.ts`.
- Delete:
  - `features/ask/components/ReportDialog.tsx` and its test;
  - `lib/v1/answerReports.ts`.
  - Grep first for both names, per CLAUDE.md §2.
- Test: `frontend/src/features/ask/chat/TurnFeedback.test.tsx`, plus `answerMessage.test.ts`.

**Interfaces:**
- Consumes: `AnswerView.my_feedback` (Task 2, regenerated types from Task 3).
- Produces: `<TurnFeedback answerId: string; initial: MyFeedback | null />`. It owns its own state, starts from
  `initial`, and is optimistic, reverting with an error toast on failure.

Steps:

- [ ] **Step 1: Write the failing tests.**
  - `thumbs up sends up and stays pressed`: POST body `{rating:'up'}`, `aria-pressed="true"` on 👍, toast
    "Cảm ơn phản hồi".
  - `thumbs down sends down at once and opens the reasons`: POST `{rating:'down'}`; the dialog "Vì sao chưa tốt?"
    is visible.
  - `sending a reason posts down with it`: choose "Sai kỳ", type a note, press Gửi. The second POST is
    `{rating:'down', error_kind:'wrong_period', comment:'…'}`.
  - `sending to the steward posts wrong and needs a reason`: tick the checkbox, and Gửi is disabled until a chip
    is chosen. Then POST `{rating:'wrong', error_kind, expected_value}`.
  - `initial vote is shown`: `initial={rating:'down'}` makes 👎 pressed with no request.
  - `a failed vote reverts`: POST 503 leaves no button pressed and shows an error toast.
  - In `answerMessage.test.ts`: `my_feedback` maps to `myFeedback`.
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/features/ask/chat/TurnFeedback.test.tsx`. Expect FAIL.
- [ ] **Step 3: Implement**, then delete the old dialog and client. `make frontend-lint` (knip) must find nothing
  unused.
- [ ] **Step 4: Run** `make frontend-lint && make frontend-test`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(ask): 👍/👎 on every answer, reasons inline; the report dialog goes (D101)`.

### Task 6: Steward page `data/FEEDBACK`

**Files:**
- Create:
  - `frontend/src/features/feedback/FeedbackPage.tsx`: pattern A over `ManagePage` and `useTableView`, with a
    detail panel;
  - `features/feedback/FeedbackPanel.tsx` if `FeedbackPage` passes about 250 lines;
  - `lib/v1/feedback.ts` additions: `listFeedback`, `reviewFeedback`, `sendFeedbackToEval`, and the Data
    Space's open eval sets via the existing `listEvalSets`;
  - mocks.
- Modify:
  - `routes.tsx`: `FEEDBACK` in the data area, lazy;
  - `constants.ts`: `DOOR_LINKS.data.METRIC_CATALOG` gets `{ id: 'FEEDBACK', label: 'Phản hồi câu trả lời',
    requires: 'approve' }`, checking how `Requires` names capabilities;
  - `features/inbox/subjectRoute.ts`: `feedback: { area: 'data', page: 'FEEDBACK' }`;
  - the screen-audit list that Task 7 of UI-16 had to extend (`tests/…` route audit); find it by grepping
    `CONVERSATIONS`.
  - wherever the frontend labels an eval item's `origin` (grep `real_run`), add `feedback: 'Từ phản hồi'`.
    If no screen labels origins, skip it and say so in the report.
- Test: `frontend/src/features/feedback/FeedbackPage.test.tsx`.

**Interfaces:**
- Consumes: Task 3 routes.
- Produces: route `/data/feedback[/<id>]`. An id opens the panel of that feedback.

Steps:

- [ ] **Step 1: Write the failing tests.**
  - `shows counts and rows`: 👍/👎/Báo sai counts from `counts`; rows show question, rating, chip label and
    status.
  - `filters go to the server`: choosing "Báo sai" sends `rating=wrong`.
  - `reject needs a reason`: Từ chối with an empty reason sends nothing and shows the error under the field.
  - `confirm and add sends PATCH then to-eval with the chosen set`: PATCH `{status:'confirmed'}`, then
    `:to-eval` `{eval_set_id, expected, expected_action:'answer'}`, in that order.
  - `own feedback has no decision buttons`: `user_id` equals the current user, so no Từ chối or Xác nhận.
  - `unknown id shows not found` (Review Focus 5): `/data/feedback/<id>` whose GET is 404 shows "Không tìm thấy
    phản hồi này".
  - `without approve the page is AccessDenied`.
- [ ] **Step 2: Run** the test. Expect FAIL.
- [ ] **Step 3: Implement.**
  - The panel's request block is `SubjectRequests` with `subject_kind='feedback'`.
  - The add-to-eval form is a `Dialog` with ≤ 4 fields (`FormRow`).
- [ ] **Step 4: Run** `make frontend-lint && make frontend-test`, and the repo suite
  `make test-unit UNIT_SUITES=repo:dataagent/dev-tools:local`. Expect PASS.
- [ ] **Step 5: Commit.** `feat(feedback): stewards review answer feedback and send it to an eval set`.

### Task 7: Docs, cleanup, gates

**Files:**
- `docs/design/ui.md`:
  - §5.1 point 9: TurnFooter with 👍/👎, no "Báo sai";
  - a short "Phản hồi câu trả lời" page entry where the data-area pages are listed;
  - §3.7 subject list.
- `docs/design/evaluation.md`: feedback → eval item, `origin=feedback`, scored on the next run.
- `docs/DECISIONS.md`:
  - D101 (20/12/2026): "👍/👎 trên mọi câu trả lời; mỗi người một đánh giá hiện hành; báo sai không bị thay;
    phản hồi đã xác nhận vào bộ eval được chấm ngay", why "phản hồi người dùng là nguồn ca eval thật", status
    hiệu lực;
  - D65 becomes "thay bởi D101".
- `docs/design/checklist/status.tsv` if an AC of UC-01-05 changes state, then `make design-checklist`.
- Delete `docs/specs/2026-12-20-quick-feedback.md` and this plan, after folding what still matters into
  design/.

Steps:

- [ ] **Step 1:** Cleanup pass over the touched files: shorter comments, unclear names, dead code.
- [ ] **Step 2:** Gates.
  - Run: `make lint`, `make type`, `make type-v3`, `make frontend-lint`, `make deadcode`, `make design-audit`,
    `make frontend-test`, `make test-unit`, `make test-integration INTEGRATION_SUITES="api:api migrate:migrate
    worker_agent:worker-agent"`.
  - Report the exit code of each, and lines before and after.
- [ ] **Step 3: Commit.** `docs: quick feedback is the design (D101); its spec goes`.

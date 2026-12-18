# Agent cleanup, wave 2: the turn mode module, dangling references, `compose.py` split

Date: 19/12/2026. Owner review before code (CLAUDE.md §8b; the 19/12 rule: spec, then wait).
Follows `2026-12-19-agent-engine-split-design.md` (done, 7d447044). No behaviour change in any
of the three parts.

## 1. `router.py` → `turn_mode.py`

**Why.** `services/worker_agent/router.py` (74 lines) is named for a choice it stopped making on
25/11/2026: every question goes to the agent (`Route.path` is the literal `"agentic"`). What it
still does is read the turn's mode (AGENT, DEEP, INVESTIGATION, EDITED, SCOPED) and refuse a
FORBIDDEN asker or a GONE question before anything runs (invariant 13). The name sends a reader
looking for routing logic that is not there.

**Design.** Rename the module to `services/worker_agent/turn_mode.py` and `Route` to `TurnMode`.
`decide()` and `count()` keep their names and signatures. Pattern: none new; a rename that makes
the name say what the module is (§4).

**Kept as is, on purpose.**
- The metric `dataagent_ask_route_total{path,reason}` and its label values: dashboards and alerts
  read them. Renaming it is a separate decision, because it breaks their history.
- The log line `"question %s: routed to %s (%s)"`: a log query may match it.
- The `agent-eval` engine label `router` (`agentic/evaluate.py` `ENGINES`, `--engines`): it then
  names a module that is gone. That is item 5 of the earlier list (two labels for one handler),
  kept for its own decision because changing it changes the report's shape.

**Files.** `router.py` → `turn_mode.py`; `questions.py` (import and the two calls);
`tests/unit/worker_agent/test_router.py` → `test_turn_mode.py`;
`tests/integration/worker_agent/test_alert_investigation.py`; comments that name `router.py`
(`agentic/engine.py`, `agentic/investigation.py`, `questions.py`); `docs/RUNBOOK.md` §"Which
engine answers". The `docs/blueprint/` and old `docs/superpowers/` files that name `router.py` are
left to the docs consolidation (107ad92c), which rewrites those trees. Editing them now would
collide with that work.

## 2. Dangling references in comments and docstrings

**Why.** The supervisor of the engine split found comments naming functions that do not exist
(`compose._readings`, `_names_what_was_asked`). A comment that sends a reader to nothing is
worse than none.

**Method.** A scanner over the comments and docstrings of `backend/`, `tests/` and `model/`. It
reads references shaped like a path (`a/b.py`, `routines/x.sql`) or a module and private name
(`questions._refuse`), and checks each against `git ls-files` and against the names the module
defines. A run on main (19/12) leaves 24 hits. Read by hand, they come to:

| Kind | Hits | Example |
| --- | --- | --- |
| Gone file | 7 | `worker_agent/ops/dead_letter.py` (2), `sqlgen/answer.py` (3), `warehouse_secrets.py`, `model/bench/client.py` → `runtime_services/llm_call.py` |
| Gone name | 3 | `questions._refuse` (turn/state.py:276), `questions._find_values` (understand/resolver.py:115), `ask/describe.answer_overview` (tools/space.py:1) |
| Stale V2 paths in `model/bench/profiles.py` | 8 | `handlers/data.py`, `responder.py` |
| Not stale | 6 | `fit.py` (the ml-forecast service's file), the three OmniDocBench sources `model/eval/docs/*` cite (another repo), a generated output (`tests/screen_audit/out/`), `docs/v3/checklist/status.tsv` (exists, outside the index the scan read) |

Each real hit gets one of two fixes. Where the thing moved, the reference points to where it now
lives. Where it is gone, the clause is cut, or the whole comment when nothing is left. No new
comments are written (§4). The scanner is a one-off in the scratchpad, not a new gate: making it
a gate means a CI step and a maintenance cost, which is a separate decision. Prose names (a
function named without its module) are not caught, and are not chased.

## 3. Split `turn/compose.py` (920 lines)

**Why.** After the engine split it is the largest module of the turn, and it holds four jobs that
change for different reasons. One is the compose node itself. The second is whether the answer
stands on data the turn read. The third is the writer's draft review and its rewrite. The fourth
is the final text checks and follow-up chips.

**Design.** The same pattern as the engine split: modules of the turn package in one
dependency order, and code moved unchanged, checked by AST compare.

| Module | Holds | Lines |
| --- | --- | --- |
| `turn/grounding.py` | `_unnamed_quantity`, `_dropped_members`, `_grounded`, `_SPACE_TOOLS`, `_holds_figures`, `_read_nothing`, `_drop_empty_shown`, `_shown_dataset`, `_measure`, `_numbers_read`, `_data_block`, `_DATA_BLOCKS`, `_changes_text` | 278 |
| `turn/drafts.py` | `_blocks_kept`, `_draft_errors`, `AnswerReview`, `_reviewed`, `NO_TEXT`, `MAX_LOST_QUOTED`, `LOST_CHARS`, `_draft_texts`, `_quoted`, `_all_text_lost`, `_rewritten` | 193 |
| `turn/text_checks.py` | `_label_only`, `MAX_FOLLOW_UPS`, `_cut_exists`, `runnable_follow_ups`, `_checked`, `_no_cause`, `_chart_said` | 197 |
| `turn/compose.py` | the `compose` node, `_gate`, `_code`, `_no_figure`, `_facts_text` | 330 |

Order: state < figures < grounding < drafts < text_checks < compose < persist. `drafts` reads
`_DATA_BLOCKS` from `grounding`. `persist` then imports `_grounded` and `_read_nothing` from
`grounding` instead of `compose`.

**Tests.** `tests/unit/worker_agent/turn_modules.py` gains the three modules in `MODULES`. The
tests read and patch through `turn.*`, so they need no edit beyond that.

## Invariants

1. No behaviour change. The AST compare finds every top-level definition of the base in the new
   files, with the same source. The only edits are imports, the renames of part 1, and comment
   text in part 2.
2. Imports stay one-way: no cycle, and no turn module imports `engine`. import-linter's
   contracts hold.
3. Metric names, label values, log lines and the agent-eval report keep their shape.

## Test plan

- Baseline on main first, then the same after: `make test-unit UNIT_SUITES=worker_agent:worker-agent`
  (1774 passed on 7d447044) and `make test-integration INTEGRATION_SUITES=worker_agent:worker-agent`
  (596 passed, 1 skipped, 1 xfailed).
- `make lint`, `make type`, `make type-v3`, `make lint-imports`, vulture: clean.
- The AST compare of part 3, the scanner re-run after part 2 (only the "not stale" rows left),
  and `grep -rn "worker_agent.router\|import router"` over backend and tests returning nothing.
- A supervisor agent checks the diff against this spec (§8b.5).

## Deleted

`router.py` and `test_router.py` (renamed, history kept with `git mv`), the dangling clauses of
part 2. Nothing else.

## Lines

Parts 1 and 3 move code: the total stays flat, plus 78 lines of imports and module docstrings for part 3. The
largest turn module goes from 920 lines to 686 (`planning.py`). Part 2 removes a few lines.

## Out of scope

- The metric and log names of part 1, and the agent-eval label (item 5).
- The `understand/packs` word lists (item 4): that changes behaviour and needs agent-eval.

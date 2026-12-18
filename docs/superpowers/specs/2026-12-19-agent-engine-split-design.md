# Split `agentic/engine.py` by graph node

Date: 19/12/2026. Owner review before code (CLAUDE.md §8b).

## Goal

`backend/services/worker_agent/agentic/engine.py` is 3,684 lines, 118 functions, and 65 commits since
25/11 (44 of them fixes) touch it. Everything about a turn lives there: state, prompts, plan
checks, step execution, composition, figures and persistence. Split it so that each part of
the turn is its own module. Behaviour must stay exactly as it is.

## Pattern

The file already describes a **state graph** (`prepare → plan → act ⟲ → review → compose →
persist`) over one shared `State`. The split keeps that design: **one module per node**, each a
function of `State`. `engine.py` stays the **composition root**: it wires the graph, runs it and
handles cancel and the end of a turn. The plan checks are a **chain of guards**. Each guard sees
the plan, may replan once, and keeps the first plan if the second is no better. They get a module
of their own, because they change for different reasons than the planner prompt does.

Dependencies point one way, in the order state < prepare < planner < planning < act and
state < figures < compose < persist. A module imports only modules before it; no node imports
`engine`; `engine` imports the nodes. A helper used by two modules lives in the lower one, which
moved five of them: `_vocab` and `_end_with` to `state`, `_matching` to `prepare`, `_named_members`
and `_members_hint` to `planner`, and the constant `MODEL_DOWN` to `state`.

## Modules (in `agentic/turn/`), as built

| Module | Lines | Holds |
| --- | --- | --- |
| `state.py` | 305 | limits (`MAX_*`), reply models, `State`, `_open`, `_plan_row`, `_end_with`, `_vocab`, `MODEL_DOWN` |
| `prepare.py` | 349 | the `prepare` node, history, `_registry`, `_validated`, `_bind_clarify`, `_matching` |
| `planner.py` | 301 | the planner prompt (`_planner_system`, `_situation`, …), member hints, `_ask_plan` |
| `planning.py` | 686 | the seven `_check_*` guards and the `plan` node that runs them (one module, so the guards and the node that replans on them do not import each other) |
| `act.py` | 499 | `act`, step and tool running, budgets, `replan`, `review` and its routers |
| `figures.py` | 420 | caveats, conflicts, the figures an answer shows, `_text` |
| `compose.py` | 920 | the present gate, `compose`, drafts, rewrite, follow-ups |
| `persist.py` | 276 | the `persist` node |
| `engine.py` | 229 | docstring, `GRAPH`, `run`, cancel, `_remember` |

## Invariants

1. No behaviour change. The code moves; the only edits are import lines. The supervisor's AST
   compare found the base's 152 top-level definitions, with the same source, in the new modules.
2. `engine.run`, `engine.GRAPH` and `engine.State` keep working for callers outside `agentic/`
   (only questions.py calls `engine.run`). The node functions engine imports to wire the graph are
   not a public surface; callers do not use them.
3. A test that patches a private function patches it in every module that now holds it, as
   patching the one engine module did: `tests/unit/worker_agent/turn_modules.py` (`turn.patch`,
   and `turn.X` to read a name from the module that holds it). The
   targets today: `_situation` (10 tests), `publish` (7), `_planner_system` (7), `_ask_plan` (7),
   `_run_step` (4), `is_cancel_requested`, `_progress`, `_check_args`, `TRANSIENT_PAUSE_SECONDS`,
   `run`, `dataclasses`, `CANCEL_POLL_SECONDS`, `_run_tool`, `_figures`, `_cuts_of`. A patch that
   no longer hits its target is a test that passes without testing: with `turn.patch` cut to
   one module, the suites that patch fail.
4. import-linter's contracts still hold, with no new import cycle.

## Test plan

- `make test-unit UNIT_SUITES=worker_agent:worker-agent` and
  `make test-integration INTEGRATION_SUITES=worker_agent:worker-agent`: the same counts as on main
  before the split.
- `make type-v3`, `make type`, `make lint`, `make lint-imports`, `make deadcode`: clean.
- The patches of invariant 3: for each test that patches, break the patched function on purpose
  once and confirm the test fails.
- `make agent-eval` on DS-AW: not needed for a pure move. The owner may still ask for it before
  a deploy.

## Deleted

- Nothing in behaviour. Whatever vulture or ruff (F401, F811, F841) finds dead once the file is
  split goes, with that evidence (§2).
- `agentic/graphify-out/` (an untracked graphify output inside the source tree): deleted locally;
  the root `.gitignore` already ignores it.

## Lines

The target of "half the code" (§8b.1) does not apply to a move: the total stays about the same
(3,684 lines, plus about 150 lines of imports across the new modules). What shrinks is the
largest unit: from 3,684 lines in one file to at most about 920. The cleanup pass reports
before/after for anything it deletes.

## Out of scope (separate decisions)

- `router.py` is named for a choice it no longer makes, but it does resolve the turn's mode and
  refuses a FORBIDDEN asker early (invariant 13). Renaming it to `modes.py` is a separate change.
- `make agent-eval --engines router,agentic` scores the same handler under two labels. Dropping
  one is a separate change (it changes the eval report's shape).
- The `understand/packs` word lists the plan checks still read (`_CUT_FILLER`, grain units)
  against the 25/11 rule "no word lists". Removing them changes behaviour and needs agent-eval.

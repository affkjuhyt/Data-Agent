# Agent hooks

The project keeps one dependency-free hook implementation in
`.agent-hooks/agent_hook.py`; each client's settings call it. The hooks are deliberately fast: they do not build Docker images,
install packages, run the full test suite, or read secrets.

## What runs

- Session start injects the repository working rules and the current change scope.
- After an edit, `git diff --check` catches whitespace errors and records the changed files.
- At stop, code changes receive a reminder to run `make test-changed`.

The checks fail open. A hook process error must never prevent the agent from working.
Run `make test-changed` explicitly before handing off a code change; hooks are a fast
feedback aid, not a replacement for the repository gates in `CLAUDE.md` §1.

## Adapters

No adapter is committed: `.claude/` stays local to each machine. In Claude Code,
`.claude/settings.json` runs `AGENT_HOOK_EVENT=<SessionStart|PostToolUse|Stop> python3
.agent-hooks/agent_hook.py` for each event. Another client copies only that call into
its own hook settings and keeps the shared script.

# Wire what is outside the agent into it: MCP servers, the document query, tiles and agent runs

Trạng thái: đang làm

Date: 19/12/2026. Reviewed by the owner on 19/12 (decisions below). Parts B and C are done (C on branch feat/tiles-runs-through-agent, folded into design/agent.md, analytics.md, evaluation.md); A follows.

The owner's decision of 19/12/2026: what is not wired into the agent gets wired in. Documents and
MCP are parts of the agent and cannot stay outside it. This settles the open product decision of
13/12 on the MCP adapter: keep it and wire it, do not delete it. It also extends the decision of
25/11 ("the agent answers everything") to the three features that still answer beside the agent.

## What is outside today (measured on main, 19/12)

| Piece | Where | State |
| --- | --- | --- |
| MCP client | `worker_agent/tools/mcp.py` (266 lines), `tools/plan.py` (76) | Imported only by `test_mcp.py`. Nothing stores an org's MCP servers: no table, route or screen |
| Document query, model version (RG-07) | `documents/retrieval_query.py` (75) | Imported only by its test. The merge of 13/12 (79f26f78) kept the regex version `documents/query_rewrite.py` (113, Vietnamese phrase patterns) in `search_documents` instead |
| Workspace question tile (UC-02-02) | `metric_answer.py` (156) | Reads by rule (`resolver.understand`), then `understand/llm_reader` when the rules place nothing. It is not the agent |
| Agent runs (UC-13-04/06: test-runs, triggers, try-agent) | `runs.py` `_plan_step` (L375) | Same reading: rule, then `llm_reader` |
| A proposal's before/after evidence (UC-07-03/13) | `evaluation.py` (409) | Same rule reader, plus `understand/condition`, `analysis`, `comparison`. So a person approves on evidence the production path does not produce |

The rest of `documents/` is wired: every other module is reached from an agent tool or from the
worker's consumers.

## Part A. MCP servers as agent tools

**Goal.** An org admin registers an external MCP server (Streamable HTTP). The agent can then use
its tools in the Data Spaces it is granted to, under the same guards as its own tools.

**Design.** Pattern: **adapter** (`tools/mcp.py` speaks MCP) behind one **gateway tool** of the
agent. The static `TOOLS` registry keeps its fixed set. It gains one tool, `use_external_tool(server,
tool, arguments)`. The planner sees the granted servers' tools as cards in a `<external_tools>`
section (`tools/plan.prompt_section`), and `plan.validate` checks each call against that catalog
(`tools/plan.validate_tool_calls`). An invented server or tool never runs. One gateway tool,
rather than one `Tool` class per discovered MCP tool, keeps the registry static, the plan
validator's capability check unchanged, and the budgets per tool meaningful.

- **Data** (generator: `definitions.json` → DDL/ORM, migration v3_0089):
  - `integration.mcp_server`: org, name, url (https only), `secret_ref` (OpenBao
    `tenants/<org>/mcp/<id>`, the token itself never in the database), status
    (`draft`/`active`/`paused`), created_by/at, an OCC version.
  - `integration.mcp_server_space`: the Data Spaces granted.
  - `integration.mcp_tool`: the tools discovered, with the admin's `allowed` flag and its
    `effect` (`read` or `write`), refreshed on a sync.
- **Api** (module `integration`, A2 snapshot, new capability `integration.mcp_server.manage`):
  CRUD, `:sync` (discover the tools), `:test` (one `list_tools` call), allow or deny a tool. Writing
  the token goes to OpenBao through the existing secrets path, and the token is never read back.
- **Screen.** Admin app, "Tích hợp → Máy chủ MCP": a list with CRUD, paging, filter and search,
  and a detail page with the tools and their switches. Built on the current design system.
- **Worker.** `use_external_tool` resolves the token through OpenBao only when it calls, reuses
  `MCPRegistry` (with its cache), and treats the result as **untrusted data**:
  - The result goes to the model inside `<external_result>`, never as instructions.
  - Text and rows are kept, at most 200 rows.
  - The answer's trust label is at best "from an external tool", never certified.
  - A number the reporter quotes from it is traced to the step like any figure.

**Guards (invariants §5).**
- Permissions come before generation: a server's tools are shown only in granted spaces, and only
  `allowed` tools.
- The LLM proposes, a person decides: a tool with `effect: write` is not offered in R1 (see
  decision 1).
- Egress: https only, and the resolved address must be public. This reuses
  `libs/rest_source.public`, the same check the REST source uses, against SSRF to the cluster.
- There is a timeout per call, and each call counts as one step of the turn budget.
- Secrets appear in no prompt, log, trace or receipt.

**Tests.**
- Unit: the gateway tool with a fake session (allowed, denied, invented tool, write tool refused,
  token missing, non-public address).
- Integration: the api CRUD with its capability and the OpenBao write, and the migration.
- An e2e against a local MCP test server in the integration suite.
- `make agent-eval` on DS-AW and DS-TLC before and after: the agent must not get worse when no
  server is registered.

## Part B. The document query is the model's, not regex

**Design.** `search_documents` calls `retrieval_query` (the model version, one sentence, the
question itself when the model is down) in place of `query_rewrite.retrieval_query`. Then
`query_rewrite.py` and its test are deleted.

**Why.** The regex version is a word list on the Ask path. The 25/11 rule says no word lists and
no follow-up rewrite by rule. The model version was written for this and lost in a merge.

**Measure.** Run `make eval-retrieval` (recall@1/3/10, MRR) and `make agent-eval` on the document
items, before and after. If recall drops, the owner decides.

**Done (19/12).** The measurement is [eval/2026-12-19-retrieval-rewrite.md](../eval/2026-12-19-retrieval-rewrite.md); the design is [documents](../design/documents.md) §6.1.

## Part C. Tiles, agent runs and proposal evidence through the agent

**Design.**
- **Tile.** It asks the agent as a question does (a question recorded for the tile's owner,
  answered by `engine.run`), and keeps the tile's figures from the answer's figures.
- **Agent run step.** It plans through the agent with the config's data scope (as `SCOPED` eval
  runs do), and drops `_plan_step`'s own reading.
- **Proposal evidence.** It runs the eval set's questions through the agent on the layer as the
  proposal would leave it. `eval_runs.py` already does this for eval runs ("through the production
  question path"), so `evaluation.py` uses that path with an overlay layer.

When all three are moved, the rule reader is deleted: `understand/llm_reader` (231 lines),
`compaction` (93), `condition` (120), `analysis` (55), `comparison` (34), and `resolver.understand`
with what only it uses (the resolver's helpers the guards and tools call stay). The deletion is
proved by vulture and grep (§2). Lines before and after are reported.

**Measure.**
- Agent-eval as above.
- The tile and agent-run tests, rewritten to the agent path with a scripted model.
- The proposal-evidence tests (`test_semantic_review`, `test_reviews`).
- Latency is not a criterion (decision of 02/12).

## Order

B first (small, measured on its own), then C (deletes the rule reader), then A (a new feature,
the largest). Each part is its own commit or branch on `main`, with its gates and its eval. A and
C need a deploy and the GPU for agent-eval.

## Decisions (owner, 19/12/2026)

1. MCP tools that write are not offered in R1; read tools only.
2. An org admin with `integration.mcp_server.manage` registers a server, active at once.
3. Tiles and agent-run steps go through the agent, whatever the cost; the rule reader is deleted.
4. Order B → C → A.
5. Proposal evidence through the agent on the overlay layer, against the set's last completed run;
   an item that passed there and fails here is asked once more, and is a regression only if it fails
   again (an agent turn is not deterministic; DS-AW's 61 items take about 3.5 h).

## Deleted

`documents/query_rewrite.py` and its test (B); the rule reader listed in C, with its tests; the
vulture whitelist entries of the MCP adapter (A, which wires it in). Nothing is deleted before the
part that replaces it passes its eval.

## Out of scope

The `understand/packs` word lists that the plan guards read, and the agent-eval label `router`:
these are separate items, already listed.

import type { components } from '../../lib/v1/schema';
import type { MyFeedback } from '../../lib/v1/feedback';
import type { AskOptions } from '../../lib/v1/questions';
import type { TurnStep } from './steps';
/**
 * Wire types for one answer from the orchestrator SSE stream
 * (backend/services/workflow_runtime/orchestrator/routers/stream.py) and the frames the
 * workflow_runtime forwards through it (runtime_services/conversation_runner.py).
 *
 * Nothing here is invented client-side: every field maps to something the
 * backend already writes into state — the point of the Ask screen is to show
 * what exists, not to add a second source of truth.
 */

import type { DecompositionProposal, Drill } from './dataAnswer';
import type { ReadingChip } from './interpretation';
import type { AnswerTrust } from './trust';
import type { AnswerLayout } from './answerLayout';

export interface ChartSpec {
  chart_type: 'bar' | 'line' | 'area' | 'pie' | 'scatter' | 'radar' | 'radialBar' | 'composed';
  title: string;
  x_key: string;
  y_keys: string[];
  data: Record<string, unknown>[];
  /** only for chart_type === 'composed' */
  series?: Array<{ key: string; type: 'bar' | 'line' | 'area'; axis?: 'left' | 'right' }>;
}

export type CitationType = 'mcp' | 'db' | 'web' | 'tool' | 'document';

export interface Citation {
  index: number;
  source: string;
  type: CitationType;
  score?: number | null;
  snippet: string;
  url?: string | null;
  doc_id?: string | null;
  /** first page of the cited passage, for a V3 document citation (type 'document'). */
  page?: number | null;
  /** the cited table cell's box on that page, top-left in page points (DI-12). */
  box?: { x: number; y: number; w: number; h: number } | null;
  provenance?: DataProvenance | null;
  truncation?: Truncation | null;
  aggregation?: AggregationReport | null;
}

/** backend/libs/semantic — how the number was DEFINED (approved metric contract). */
export interface MetricProvenance {
  /** "doanh_thu_thuan@3" — key@version */
  metric: string;
  matched_term?: string;
  definition?: string;
  aggregation?: string;
  unit?: string | null;
  grain?: string | null;
  dimensions?: string[];
  filters?: unknown[];
  business_date_column?: string | null;
  owner?: string | null;
}

/** A table's governance as V2's libs/shared/freshness wrote it (TableGovernance.to_dict). */
interface TableGovernance {
  table: string;
  owner?: string | null;
  classification?: string | null;
  upstream?: string[];
  data_as_of?: string | null;
  freshness_column?: string | null;
  freshness_checked_at?: string | null;
  freshness_sla_seconds?: number | null;
  last_crawled_at?: string | null;
}

/** How CURRENT the data is, as V2's libs/shared/freshness wrote it (Provenance.to_dict). */
export interface DataProvenance {
  status: 'fresh' | 'stale' | 'unknown' | string;
  as_of?: string | null;
  age_seconds?: number | null;
  classification?: string | null;
  owners?: string[];
  stale_tables?: string[];
  unknown_tables?: string[];
  lineage?: unknown;
  tables?: TableGovernance[];
}

/** handlers/data.py — result was cut by the sandbox caps. */
export interface Truncation {
  reason: 'row_limit' | 'byte_limit' | 'cell_limit' | string;
  rows_returned?: number;
  rows_total?: number | null;
  result_bytes?: number | null;
  cells_truncated?: number;
}

export interface ResultColumn {
  name: string;
  type: 'text' | 'number' | 'date' | 'datetime' | 'bool' | 'json' | string;
  unit?: string | null;
}

export interface ResultColumnStats {
  nulls: number;
  min?: string | number | null;
  max?: string | number | null;
  sum?: string | number | null;
  distinct?: string[] | null;
  distinct_count?: number | null;
}

/** First-class query result sent in one `__result_set` frame. */
export interface ResultSet {
  result_id: string;
  kind: 'table' | 'scalar' | 'series' | string;
  columns: ResultColumn[];
  row_count: number;
  rows_preview: Record<string, unknown>[];
  stats: Record<string, ResultColumnStats>;
  provenance: {
    connection_id: string;
    engine: string;
    sql?: string | null;
    sql_hash?: string | null;
    tables: string[];
    executed_at: string;
    watermark?: string | null;
    truncation?: Truncation | null;
    generated_by: 'semantic_layer' | 'verified_query' | 'llm' | string;
    metric?: MetricProvenance | null;
    freshness?: DataProvenance | null;
    aggregation?: AggregationReport | null;
  };
  trust: 'VERIFIED' | 'GOVERNED' | 'EXPLORATORY' | string;
  warnings: Array<{ code: string; detail: string }>;
  full_rows_available: boolean;
  citation_index?: number | null;
}

/** V2's libs/shared/aggregation_check report (AggregationReport.to_dict). */
export interface AggregationReport {
  findings: Array<{ kind: string; detail: string; expression?: string }>;
  structurally_safe: boolean;
  aggregates: string[];
  joins: number;
}

/** One SQL execution the answer was built from — `__evidence.runs[]`. */
export interface EvidenceRun {
  id?: string | null;
  kind: 'sql' | string;
  db_name?: string | null;
  db_type?: string | null;
  sql: string;
  sql_hash?: string | null;
  executed_at?: string | null;
  watermark?: string | null;
  row_count?: number | null;
  /** "semantic_layer" = compiled from an approved metric; "llm" = model-written. */
  generated_by: 'semantic_layer' | 'llm' | string;
  trust?: 'VERIFIED' | 'GOVERNED' | 'EXPLORATORY' | string;
  metric?: MetricProvenance | null;
  provenance?: DataProvenance | null;
  truncation?: Truncation | null;
  aggregation?: AggregationReport | null;
  columns: string[];
  column_units?: Record<string, string>;
  rows: Record<string, unknown>[];
  rows_capped?: boolean;
  result_warnings?: Array<{ code: string; detail: string }>;
  stats?: Record<string, ResultColumnStats>;
  export?: {
    result_id: string;
    preview_rows: number;
    total_rows: number;
    full_available: boolean;
    xlsx_available: boolean;
    file_name?: string;
    sheets?: string[];
  };
  /** which [n] marker in the answer text this run backs */
  citation_index?: number;
}

/** backend/libs/semantic/ambiguity.Question.to_dict() */
export interface ClarificationQuestion {
  reason?: 'missing_time_range' | 'ambiguous_metric' | 'comparison_without_baseline' | string;
  text: string;
  options?: string[];
}

export interface Evidence {
  runs: EvidenceRun[];
  clarifications: ClarificationQuestion[];
  /** kind "assumption": a default reading applied instead of asking again (carries `reason`) */
  warnings: Array<{ kind: string; detail: string; expression?: string; reason?: string }>;
}

export interface VerificationCheck {
  name: string;
  passed: boolean;
  detail: string;
}

export interface VerificationFrame {
  checks: VerificationCheck[];
  verdict: 'PASS' | 'FAIL';
  iteration: number;
  confidence: number | null;
  /** For a query the model wrote: how many of the ways it was written gave the same result. */
  consensus?: { agreeing: number; written: number };
}

/**
 * Why a turn ended without an answer — the `__refusal` frame, shape of
 * backend/libs/contracts/v1/errors.py `Refusal`. Screens branch on `code` and
 * `next_action`, never on `message` (which is the user-facing sentence).
 */
export type RefusalNextAction = 'retry' | 'rephrase' | 'contact_steward';

export interface Refusal {
  /** ErrorCode, e.g. AGENT_CONFIG_ERROR, PLANNER_ERROR — an open set */
  code: string;
  message: string;
  /** an unknown value (a newer backend) renders as no action, never as a wrong one */
  next_action: RefusalNextAction | string;
  /** finds the turn's trace for whoever operates the platform */
  detail_id?: string;
  /** checks that failed, for a plan refused before it ran (R0-10) */
  issues?: string[];
}

/**
 * Two ways the backend asks before answering:
 *  - `resume`: the orchestrator graph is interrupted; the answer must go to
 *    POST /api/orchestrate/resume/stream with the session id.
 *  - `followup`: the agent answered with a question (deterministic rules in
 *    backend/libs/semantic/ambiguity.py, or a responder <OPTIONS> block); the answer
 *    is simply the next user turn and the backend merges it into the slots.
 */
export type Clarification =
  | { kind: 'resume'; sessionId: string; questions: ClarificationQuestion[] }
  /** `query`: the question as sent on the turn that asked, so the answer can
   *  be sent as that question plus the answer instead of the bare answer. */
  | { kind: 'followup'; questions: ClarificationQuestion[]; query?: string };

/** An option picked on the card — backend workflow_runtime.schemas.ClarificationAnswer. */
export interface ClarificationAnswer {
  reason: string;
  value: string;
}

/** What answering a clarification card produces. `answers` is empty for a
 *  free-text reply or options that carry no reason. */
export interface ClarificationReply {
  text: string;
  answers: ClarificationAnswer[];
}

export interface PendingReviewInfo {
  convId: string;
  payload: { title?: string; description?: string; detail?: unknown } | null;
}

/**
 * PROPOSAL, A1 question stream event `progress` ("v3.1 · Trạng thái · Agent đang chạy",
 * 2076:5351): the agent at work, its steps so far, and a result still arriving. Sent as
 * `{"__progress": {...}}` on the legacy stream; absent, the answer streams as before.
 */
export interface AgentProgress {
  agent: string;
  steps: {
    title: string;
    detail?: string;
    state: 'done' | 'running' | 'waiting';
    duration?: string;
  }[];
  /** A result card still filling in: its title, meta line, the step behind it and how far it got. */
  partial?: {
    title: string;
    meta: string;
    step_title: string;
    step_detail: string;
    received: string;
  };
}

/**
 * PROPOSAL, A1 question stream event `understood` ("v3.1 · Semantic · Agent hiểu câu hỏi",
 * 2088:7584): how the question was read — the sentence with its pieces marked, each slot with the
 * value chosen, where it came from and how sure the agent is, an ambiguous term's readings and the
 * plan. Sent as `{"__understood": {...}}`; with `check_required` the turn waits for the person.
 */
export interface Understanding {
  session_id: string;
  agent: string;
  parts: { text: string; kind?: 'metric' | 'filter' | 'ambiguous' | 'period' }[];
  slots: {
    slot: string;
    value: string;
    source: string;
    confidence: number | null;
    divider?: boolean;
  }[];
  ambiguity: { term: string; options: { key: string; label: string }[]; selected: string } | null;
  plan: string;
  check_required: boolean;
}

export type AnswerBlockView = NonNullable<components['schemas']['AnswerView']['blocks']>[number];

export interface AskMessage {
  /** client id of the bubble */
  id: string;
  /** the server's question (POST /v1/questions) behind an assistant turn */
  questionId?: string;
  /** the server's answer: what 👍/👎, Lưu tri thức and Biên nhận act on */
  answerId?: string;
  /** qa.answer.product_scope: in_scope, out_of_scope (labelled, still with its receipt), not_applicable */
  productScope?: string;
  /** GET /v1/answers/{id} under_review: reported wrong and not decided yet (UC-01-05) */
  underReview?: boolean;
  /** GET /v1/answers/{id} my_feedback: the reader's own current vote or report */
  myFeedback?: MyFeedback;
  /** GET /v1/answers/{id} my_report_pending: the reader's report waits for its reviewer */
  myReportPending?: boolean;
  role: 'user' | 'assistant';
  content: string;
  /** ISO timestamp */
  timestamp: string;
  status?: 'streaming' | 'done' | 'error';
  /** A question's depth and way of reading the data, labelled under it. */
  asked?: AskOptions;
  /** The agent version that answered (GET /v1/questions/{id} agent); absent when none is named. */
  answeredBy?: { id: string; name: string; configVersion: number };
  /** Presentation preference selected by a chat command; answer data remains server-owned. */
  layout?: AnswerLayout;
  sessionId?: string;
  suggestions?: string[];
  chartSpecs?: ChartSpec[];
  resultSets?: ResultSet[];
  citations?: Citation[];
  evidence?: Evidence;
  verification?: VerificationFrame;
  /** the label the server gave the answer's figures; without it the label comes from the runs */
  trust?: AnswerTrust;
  /** "Hệ thống hiểu là" from the server's plan; without it the chips come from the runs */
  reading?: ReadingChip[];
  /** the plan's chips and version, for editing a chip and running the question again */
  plan?: { version: number; chips: Record<string, unknown>[] };
  /** a follow-up that inherited nothing: the reading says "Câu hỏi mới" (AC-01-04-03) */
  newQuestion?: boolean;
  /** where a picked bar can be drilled (UC-01-04) */
  drill?: Drill;
  /** the decomposition a "vì sao" question proposes, run once the person confirms (UC-03-01) */
  proposal?: DecompositionProposal;
  clarification?: Clarification;
  pendingReview?: PendingReviewInfo;
  /** set instead of an answer: the turn was refused with a code */
  refusal?: Refusal;
  /** while streaming: what the agent is doing (cleared from view once the answer is done) */
  progress?: AgentProgress;
  /** Structured server-side milestones shown while a question is running. */
  activities?: ChatActivity[];
  /** the agent's reading of the question; waits for a check when `check_required` */
  understanding?: Understanding;
  latencyMs?: number;
  /** What the agent did on this turn, live then read back (steps.ts). */
  steps?: TurnStep[];
  /** False for a turn recorded before steps were kept: the timeline says so instead. */
  stepsRecorded?: boolean;
  /** OP-8 operator line from plan.steps.operator.why (fail / replan / handover). */
  operatorWhy?: string;
  /** The answer as the server's blocks (GET /v1/answers/{id} blocks[]). */
  blocks?: AnswerBlockView[];
  /** The question this turn answers, kept so "Hỏi lại" can ask it again. */
  questionText?: string;
  /** When the turn started and how long it took, for "Đã làm trong …". */
  startedAt?: string;
  durationMs?: number;
}

export interface ChatActivity {
  kind: string;
  stage?: string;
  status?: string;
  label?: string;
  detail?: string;
}

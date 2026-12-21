/**
 * Turn a stored AnswerView into the AskMessage shape the evidence panel and chips draw.
 * Shared by Ask hydrate and Notebook tiles saved from an answer.
 */
import { getAnswer, type Answer } from '../../lib/v1/questions';
import { figureChart, figureDrill, figureRun, readChartSpec, readFigures } from './dataAnswer';
import { interpretationChips } from './interpretation';
import { trustOfCode } from './trust';
import type { AskMessage, Citation, Refusal, VerificationFrame } from './types';

/** One entry of qa.answer.citations as worker-agent writes it. */
interface AnswerCitationWire {
  n: number;
  document_id: string;
  document_title: string | null;
  doc_no: string | null;
  section_path: string | null;
  page_from: number;
  superseded_by: string | null;
  quote: string;
  score?: number | null;
  /** DI-12: the table cell a number was read from; its box is top-left, in page points. */
  cell?: {
    page: number | null;
    bbox: { l: number; t: number; r: number; b: number } | null;
  } | null;
}

export function citationsOf(answer: Pick<Answer, 'citations'>): Citation[] {
  const wire = Array.isArray(answer.citations) ? (answer.citations as AnswerCitationWire[]) : [];
  return wire.map((c) => ({
    index: c.n,
    source: [
      c.document_title ?? c.doc_no ?? 'Tài liệu',
      c.section_path,
      `trang ${c.page_from}`,
      c.superseded_by ? `đã được thay thế bởi ${c.superseded_by}` : null,
    ]
      .filter(Boolean)
      .join(' · '),
    type: 'document',
    snippet: c.quote,
    doc_id: c.document_id,
    page: c.cell?.page ?? c.page_from,
    // Only a cell citation carries a box: a passage citation keeps its shape.
    ...(c.cell?.bbox
      ? {
          box: {
            x: c.cell.bbox.l,
            y: c.cell.bbox.t,
            w: c.cell.bbox.r - c.cell.bbox.l,
            h: c.cell.bbox.b - c.cell.bbox.t,
          },
        }
      : {}),
    score: c.score ?? null,
  }));
}

/** The deterministic checks the worker wrote with the answer (number_check.verification, R0-8).
 *  Anything not of that shape is left out rather than drawn as a verdict. */
export function readVerification(numberCheck: unknown): VerificationFrame | undefined {
  if (!numberCheck || typeof numberCheck !== 'object') return undefined;
  const raw = (numberCheck as { verification?: unknown }).verification;
  if (!raw || typeof raw !== 'object') return undefined;
  const { checks, verdict, iteration, confidence, consensus } = raw as Record<string, unknown>;
  if ((verdict !== 'PASS' && verdict !== 'FAIL') || !Array.isArray(checks)) return undefined;
  const vote =
    consensus && typeof consensus === 'object' ? (consensus as Record<string, unknown>) : {};
  return {
    verdict,
    iteration: typeof iteration === 'number' ? iteration : 1,
    // Only a query the model wrote has one: how many of its ways of writing agree (R1-14).
    confidence: typeof confidence === 'number' ? confidence : null,
    ...(typeof vote.agreeing === 'number' &&
      typeof vote.written === 'number' && {
        consensus: { agreeing: vote.agreeing, written: vote.written },
      }),
    checks: checks.flatMap((check) => {
      if (!check || typeof check !== 'object') return [];
      const { name, passed, detail } = check as Record<string, unknown>;
      if (typeof name !== 'string' || typeof passed !== 'boolean') return [];
      return [{ name, passed, detail: typeof detail === 'string' ? detail : '' }];
    }),
  };
}

const NEXT_ACTIONS = new Set(['retry', 'rephrase', 'contact_steward']);

/** The code and what the person can do about it, as the worker keeps them with a refusal
 *  (number_check.refusal, R0-7), so the card offers retry or rephrase on reload too. An answer
 *  from before that, or anything not of that shape, is the server's message alone. */
export function readRefusal(answer: Pick<Answer, 'text' | 'number_check'>): Refusal {
  const check = answer.number_check;
  const kept =
    check && typeof check === 'object' ? (check as { refusal?: unknown }).refusal : undefined;
  const { code, next_action } = (kept && typeof kept === 'object' ? kept : {}) as Record<
    string,
    unknown
  >;
  return {
    code: typeof code === 'string' && code ? code : 'REFUSED',
    message: answer.text,
    next_action:
      typeof next_action === 'string' && NEXT_ACTIONS.has(next_action) ? next_action : '',
  };
}

/** The answer as the Ask screen draws it. */
export function fromAnswer(answer: Answer): Partial<AskMessage> {
  if (answer.kind === 'refusal') {
    return { content: '', refusal: readRefusal(answer) };
  }
  // The worker's question back carries its choices in its text; the card gives a box to answer
  // it, and the answer is the next question of the conversation (UC-01-04).
  // The dynamic agent offers its choices as follow-ups: each one is asked as it is clicked.
  const suggestions = (answer.follow_ups ?? []).filter((q): q is string => typeof q === 'string');
  if (answer.kind === 'clarification') {
    // E4: the question back and its choices in one card (choose, or "Khác…", then Xác nhận);
    // they were the text above an empty box and chips under it.
    return {
      content: '',
      clarification: { kind: 'followup', questions: [{ text: answer.text, options: suggestions }] },
    };
  }
  const citations = citationsOf(answer);
  const verification = readVerification(answer.number_check);
  const drawn: Partial<AskMessage> = {
    content: answer.text,
    productScope: answer.product_scope,
    // UC-01-05: reported wrong and not decided yet, by anyone; everyone sees "Đang kiểm tra".
    ...(answer.under_review && { underReview: true }),
    ...(answer.my_feedback && { myFeedback: answer.my_feedback }),
    ...(answer.my_report_pending && { myReportPending: true }),
    // The answer as the server's blocks: the chat draws these (chat/blocks/AnswerBlocks).
    ...(answer.blocks && { blocks: answer.blocks }),
    ...(citations.length > 0 && { citations }),
    ...(verification && { verification }),
    ...(suggestions.length > 0 && { suggestions }),
    // AE-06: the badge is the code the server set, for every kind of answer.
    trust: trustOfCode(answer.trust_code, answer.trust),
  };
  if (answer.kind !== 'data') return drawn;
  const figures = readFigures(answer.figures);
  const spec = readChartSpec(answer.chart_spec);
  const check = answer.number_check as { rows_total?: unknown } | null | undefined;
  const run = figureRun(
    figures,
    spec,
    typeof check?.rows_total === 'number' ? check.rows_total : null,
    answer.trust_code,
  );
  const chart = figureChart(figures, spec);
  const drill = figureDrill(spec);
  return {
    ...drawn,
    ...(drill && { drill }),
    ...(run && { evidence: { runs: [run], clarifications: [], warnings: [] } }),
    ...(chart && { chartSpecs: [chart] }),
  };
}

/** "Biên nhận" (UC-01-07): an answer with a server id and words. One outside a data product keeps
 *  its receipt too (AE-05; decided 13/12/2026 over AC-01-07-03): its label says it is outside, the
 *  receipt still says what was read. */
export const hasReceipt = (msg: Pick<AskMessage, 'answerId' | 'content'>) =>
  !!(msg.answerId && msg.content);

/** A finished answer with something to read opens as a report (docs/design/ui.md §5.9): not a
 *  refusal, a question back or a turn that failed. */
export const hasReport = (
  msg: Pick<AskMessage, 'answerId' | 'status' | 'refusal' | 'clarification' | 'content' | 'blocks'>,
) =>
  !!msg.answerId &&
  msg.status === 'done' &&
  !msg.refusal &&
  !msg.clarification &&
  !!(msg.content || msg.blocks?.length);

/** Load one answer for Notebook "Cách tính", interpretation chips and the turn's report. */
export async function loadAnswerMessage(answerId: string): Promise<AskMessage> {
  const answer = await getAnswer(answerId);
  const drawn = fromAnswer(answer);
  const run = drawn.evidence?.runs[0];
  const reading = drawn.reading ?? interpretationChips(run);
  return {
    id: `a-${answerId}`,
    role: 'assistant',
    content: drawn.content ?? answer.text ?? '',
    timestamp: answer.created_at,
    status: 'done',
    answerId,
    questionId: answer.question_id,
    ...drawn,
    ...(reading.length ? { reading } : {}),
  };
}

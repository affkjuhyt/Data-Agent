import { getQuerySql } from './explore';
import { askQuestion, getAnswer, getQuestion } from './questions';

/*
 * SQL Assist in the SQL workbench (AN-07, after Elton's "SQL Assist"): the analyst says what they
 * want in words and gets the SQL to edit and run. No second text-to-SQL path: the request is a
 * question to the agent (POST /v1/questions), which plans, writes and checks its SQL as it does for
 * any question, under the asker's permissions; the SQL handed back is what its run executed, read
 * through /v1/query-runs/{id}/sql (permission-checked and audited). The analyst runs it again from
 * the editor, where the policy applies once more.
 */

export interface SqlDraft {
  sql: string;
  conversationId: string;
}

export class SqlDraftFailed extends Error {
  constructor(
    message: string,
    /** The conversation where the agent's answer can be read, when there is one. */
    readonly conversationId: string | null,
  ) {
    super(message);
    this.name = 'SqlDraftFailed';
  }
}

const ENDED = new Set(['answered', 'refused', 'failed', 'clarifying']);

const wait = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener('abort', () => {
      clearTimeout(timer);
      reject(new DOMException('Đã huỷ', 'AbortError'));
    });
  });

type Block = { type?: unknown; query_run_id?: unknown };
type Figure = { query_run_id?: unknown };

/** The query run the answer stands on: the SQL block's, else the first figure's. */
export function runOf(answer: { blocks?: unknown; figures?: unknown }): string | null {
  const blocks = Array.isArray(answer.blocks) ? (answer.blocks as Block[]) : [];
  const sql = blocks.find((b) => b.type === 'sql' && typeof b.query_run_id === 'string');
  if (sql) return sql.query_run_id as string;
  const figures = Array.isArray(answer.figures) ? (answer.figures as Figure[]) : [];
  const figure = figures.find((f) => typeof f.query_run_id === 'string' && f.query_run_id);
  return figure ? (figure.query_run_id as string) : null;
}

export async function draftSql(
  request: string,
  opts: { signal?: AbortSignal; pollMs?: number; timeoutMs?: number } = {},
): Promise<SqlDraft> {
  const { signal, pollMs = 2000, timeoutMs = 240_000 } = opts;
  const accepted = await askQuestion(request, null);
  const conversationId = accepted.conversation_id;
  const deadline = Date.now() + timeoutMs;
  let question = await getQuestion(accepted.question_id);
  while (!ENDED.has(question.status)) {
    if (Date.now() > deadline) {
      throw new SqlDraftFailed(
        'Agent chưa xong sau 4 phút. Xem tiếp trong Hỏi đáp.',
        conversationId,
      );
    }
    await wait(pollMs, signal);
    question = await getQuestion(accepted.question_id);
  }
  if (question.status === 'clarifying') {
    throw new SqlDraftFailed(
      'Agent cần hỏi lại cho rõ yêu cầu. Trả lời trong Hỏi đáp.',
      conversationId,
    );
  }
  if (question.status !== 'answered' || !question.answer_id) {
    throw new SqlDraftFailed('Agent không trả lời được yêu cầu này.', conversationId);
  }
  const answer = await getAnswer(question.answer_id);
  const run = runOf(answer as { blocks?: unknown; figures?: unknown });
  if (!run) {
    throw new SqlDraftFailed(
      'Câu trả lời không dựa trên câu SQL nào (ví dụ chỉ từ tài liệu).',
      conversationId,
    );
  }
  const { sql_generated: sql } = await getQuerySql(run);
  return { sql, conversationId };
}

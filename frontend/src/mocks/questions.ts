import { http, HttpResponse } from 'msw';
import { isAskable } from '../lib/sampleQuestion';
import type { Answer, Conversation } from '../lib/v1/questions';
import type { components } from '../lib/v1/schema';
import { agentsFixture } from './fixtures';

type QuestionCreate = components['schemas']['QuestionCreate'];

/*
 * MSW handlers for Hỏi đáp's question flow (POST /v1/questions, its stream, GET /v1/answers/{id}),
 * for tests and the mock dev mode. Like the api, the stream sends the state recorded so far and
 * closes: the first read gets understood + progress, the next one the answer and done, so a
 * client must poll with Last-Event-ID the way it does against worker-agent.
 */
/** How a run ended: with an answer, or without one (the stream ends in `error` or `cancelled`). */
type Outcome = 'answered' | 'failed' | 'cancelled';

interface Asked {
  conversationId: string;
  text: string;
  reads: number;
  answerId: string;
  seq: number;
  /** The plan version: an edit of the chips makes the next one. */
  version: number;
  /** The plan versions run before this one, with the answer each gave. */
  earlier: { version: number; answerId: string; outcome: Outcome }[];
  outcome: Outcome;
  edited?: Record<string, unknown>[];
  /** How it was asked, as the question row keeps it. */
  asked: Pick<QuestionCreate, 'answer_depth' | 'knowledge_mode' | 'knowledge_at'>;
  /** The agent version the question was put to, when one was named. */
  agent?: { id: string; name: string; config_version: number };
}

/** The worker's plan for a question (questions.py _plan_ir, resolver follow_up): a follow-up
 *  inherits the metric and the month; "vì sao" adds the decomposition awaiting a yes. */
function planOf(q: Asked) {
  const from = q.seq > 1 ? 'inherited' : 'default';
  const steps: Record<string, unknown>[] = [
    {
      id: 's1',
      kind: 'semantic_query',
      tool: 'query.semantic',
      checkpoint: 'none',
      explain: 'Tính Tỷ lệ nợ xấu',
    },
  ];
  if (/vì sao|tại sao/i.test(q.text))
    steps.push({
      id: 's2',
      kind: 'skill',
      tool: 'skill.run',
      checkpoint: 'confirm',
      depends_on: ['s1'],
      explain: 'Phân rã biến động Tỷ lệ nợ xấu theo vùng so với tháng trước',
      args: {
        category: 'decomposition',
        params: {
          metric: 'NPL_RATIO',
          dimension: 'vung',
          period: '2026-09',
          base_period: '2026-08',
        },
      },
    });
  return {
    version: q.version,
    chips: q.edited ?? [
      { kind: 'metric', value: 'NPL_RATIO', label: 'Tỷ lệ nợ xấu', source: from, confidence: 1 },
      {
        kind: 'period',
        value: '2026-09-01/2026-10-01',
        label: 'tháng 9/2026',
        source: from,
        confidence: 1,
      },
      { kind: 'dimension', value: 'vung', label: 'vùng', source: 'default', confidence: 1 },
    ],
    steps: { version: 2, steps },
  };
}

const sse = (events: { id: string; event: string; data: unknown }[]) =>
  new HttpResponse(
    events
      .map((e) => `id: ${e.id}\nevent: ${e.event}\ndata: ${JSON.stringify(e.data)}\n\n`)
      .join(''),
    { headers: { 'Content-Type': 'text/event-stream' } },
  );

function stepEvent(
  stepId: string,
  seq: number,
  action: string,
  title: string,
  status: string,
  detail: Record<string, unknown> | null = null,
) {
  return {
    kind: 'step',
    step_id: stepId,
    seq,
    action,
    title,
    target: '',
    chips: [],
    status,
    started_at: '2026-11-02T10:00:00Z',
    duration_ms: status === 'running' ? null : 120,
    detail,
    parent: null,
  };
}

const QUERY_RUN_ID = '0192f0c4-7a1e-7c00-9a51-5e1f00000001';
const REGIONS: [string, string][] = [
  ['Đồng bằng sông Hồng', '1.84'],
  ['Duyên hải Bắc Bộ', '2.31'],
  ['Đông Nam Bộ', '1.52'],
];

function dataAnswer(id: string, questionId: string, text: string): Answer {
  return {
    id,
    question_id: questionId,
    plan_id: crypto.randomUUID(),
    kind: 'data',
    text,
    under_review: false,
    my_report_pending: false,
    figures: REGIONS.map(([vung, value], i) => ({
      key: `F${i + 1}`,
      label: `Tỷ lệ nợ xấu, Vùng ${vung}, tháng 9/2026`,
      value,
      unit: '%',
      decimals: 2,
      dimensions: { vung },
      display_state: 'shown',
      source: { query_run_id: QUERY_RUN_ID, row: i, col: 'value' },
      query_run_id: QUERY_RUN_ID,
      metric_version_id: 'mv-npl-3',
      trust: 'Theo chỉ số chuẩn',
    })),
    chart_spec: {
      type: 'bar',
      x: 'vung',
      x_label: 'Vùng',
      y: 'value',
      y_label: 'Tỷ lệ nợ xấu',
      unit: '%',
      drill: [{ code: 'chi_nhanh', name: 'chi nhánh' }],
    },
    citations: [],
    filed_vs_current: null,
    reconcile_badge: null,
    agent_name: 'Agent Hỏi đáp',
    latency_ms: 1200,
    lineage_hash: null,
    data_product_id: null,
    product_scope: 'not_applicable',
    forecast_job_id: null,
    // As the worker sets it (AE-04): every figure certified.
    trust_code: 'GOVERNED',
    trust: {
      version: 1,
      path: 'governed',
      trust_code: 'GOVERNED',
      figures: { F1: 'GOVERNED', F2: 'GOVERNED', F3: 'GOVERNED' },
      blocks: [],
      stopped: null,
    },
    // As worker_agent/answer/verification.py writes it with the answer (R0-8).
    number_check: {
      numbers_total: 3,
      traced: 3,
      untraceable_final: 0,
      verification: {
        verdict: 'PASS',
        iteration: 1,
        checks: [
          {
            name: 'Số trong câu có nguồn',
            passed: true,
            detail: '3/3 số trong câu trả lời có nguồn',
          },
          { name: 'Mỗi số có lần chạy', passed: true, detail: '3 số, mỗi số có lần chạy truy vấn' },
          { name: 'Khớp số đã nộp', passed: true, detail: 'Kỳ này chưa có số đã nộp' },
        ],
      },
    },
    created_at: new Date().toISOString(),
  } as Answer;
}

const GONE = { code: 'gone', status: 410, title: 'Gone', type: 'about:blank' };

const problem = (body: Record<string, unknown>) =>
  HttpResponse.json(body, {
    status: Number(body.status),
    headers: { 'Content-Type': 'application/problem+json' },
  });

/** `seed` is the conversations the list starts with; asking a question adds its conversation. */
export function createQuestionHandlers(seed: Conversation[] = []) {
  const conversations = new Map<string, Conversation>(seed.map((c) => [c.id, c]));
  const questions = new Map<string, Asked>();
  const turns = new Map<string, number>();
  const exports = new Map<string, components['schemas']['ExportView']>();
  const answers = new Map<string, Answer>([
    [
      'answer-npl-session',
      dataAnswer(
        'answer-npl-session',
        'q-npl-session',
        'Nợ xấu bán lẻ T9 tăng 0,22 điểm; DH Bắc Bộ đóng góp nhiều nhất.',
      ),
    ],
  ]);

  return [
    http.post('*/v1/questions', async ({ request }) => {
      if (!request.headers.get('X-Data-Space'))
        return HttpResponse.json(
          {
            type: 'https://docs.dataagent/errors/data_space_required',
            title: 'Data Space required',
            status: 400,
            code: 'data_space_required',
            detail: 'Chọn Data Space.',
          },
          { status: 400, headers: { 'Content-Type': 'application/problem+json' } },
        );
      const body = (await request.json()) as QuestionCreate;
      const named = body.agent_id ? agentsFixture().find((a) => a.id === body.agent_id) : undefined;
      if (body.agent_id && !named)
        return problem({ status: 404, code: 'not_found', title: 'not_found' });
      if (named && !isAskable(named))
        return problem({ status: 409, code: 'invalid_state', title: 'invalid_state' });
      const id = crypto.randomUUID();
      const conversationId = body.conversation_id ?? crypto.randomUUID();
      const seq = (turns.get(conversationId) ?? 0) + 1;
      turns.set(conversationId, seq);
      if (!conversations.has(conversationId)) {
        const now = new Date().toISOString();
        conversations.set(conversationId, {
          id: conversationId,
          data_space_id: 'ds',
          api_client_id: null,
          channel: 'web',
          title: body.text,
          workspace_id: null,
          last_question_at: now,
          created_at: now,
          updated_at: now,
          pinned_at: null,
          deleted_at: null,
          question_count: 1,
          running: false,
        } as Conversation);
      }
      questions.set(id, {
        conversationId,
        text: body.text,
        reads: 0,
        answerId: crypto.randomUUID(),
        seq,
        version: 1,
        earlier: [],
        outcome: 'answered',
        asked: {
          answer_depth: body.answer_depth ?? 'fast',
          knowledge_mode: body.knowledge_mode ?? 'latest',
          knowledge_at: body.knowledge_at ?? null,
        },
        ...(named && {
          agent: { id: named.id, name: named.name, config_version: named.current_config_version! },
        }),
      });
      return HttpResponse.json(
        {
          id,
          question_id: id,
          conversation_id: conversationId,
          status: 'received',
          poll_after_ms: 250,
          stream_url: `/v1/questions/${id}/stream`,
        },
        { status: 202, headers: { Location: `/v1/questions/${id}` } },
      );
    }),
    // The worker's Redis stream (progress.py): every event of every plan version, Redis-style
    // ids. A Last-Event-ID that is not `ms-seq` has no cursor, so the whole stream is read again.
    http.get('*/v1/questions/:id/stream', ({ params, request }) => {
      const q = questions.get(String(params.id));
      if (!q) return undefined;
      const header = request.headers.get('Last-Event-ID');
      const cursor = header && /^\d+-\d+$/.test(header) ? header : null;
      q.reads += 1;
      const run = (version: number, answerId: string, finished: boolean, outcome: Outcome) => {
        const at = (n: number) => `${version}-${n}`;
        const log: { id: string; event: string; data: unknown }[] = [
          { id: at(1), event: 'understood', data: { plan: { version, chips: [] } } },
          { id: at(2), event: 'progress', data: { status: 'planning' } },
          {
            id: at(3),
            event: 'activity',
            data: stepEvent('s1', 1, 'understand', 'Hiểu câu hỏi', 'running'),
          },
        ];
        if (outcome !== 'answered')
          return [
            ...log.slice(0, 2),
            outcome === 'cancelled'
              ? { id: at(4), event: 'cancelled', data: { question_id: String(params.id) } }
              : { id: at(4), event: 'error', data: { question_id: String(params.id) } },
            { id: at(7), event: 'done', data: { status: outcome } },
          ];
        if (finished)
          log.push(
            {
              id: at(4),
              event: 'activity',
              data: stepEvent('s1', 1, 'understand', 'Hiểu câu hỏi', 'done', { reading: [] }),
            },
            {
              id: at(5),
              event: 'activity',
              data: stepEvent('s2', 2, 'query', 'Truy vấn', 'done', {
                row_count: 3,
                query_run_id: QUERY_RUN_ID,
              }),
            },
            { id: at(6), event: 'answer', data: { answer_id: answerId, kind: 'data' } },
            { id: at(7), event: 'done', data: { status: 'answered', answer_id: answerId } },
          );
        return log;
      };
      const finished = q.reads > 1 || q.outcome !== 'answered';
      if (finished && q.outcome === 'answered')
        answers.set(
          q.answerId,
          dataAnswer(
            q.answerId,
            String(params.id),
            `Trả lời cho “${q.text}”: tỷ lệ nợ xấu bán lẻ tháng 9/2026 là 1,84%.`,
          ),
        );
      const log = [
        ...q.earlier.flatMap((past) => run(past.version, past.answerId, true, past.outcome)),
        ...run(q.version, q.answerId, finished, q.outcome),
      ];
      const tuple = (id: string) => id.split('-').map(Number);
      const later = (id: string) => {
        const [ms, seq] = tuple(id);
        const [cursorMs, cursorSeq] = tuple(cursor!);
        return ms > cursorMs || (ms === cursorMs && seq > cursorSeq);
      };
      // The api reads at most 100 entries of the stream at a time (qa/progress.py).
      return sse((cursor ? log.filter((e) => later(e.id)) : log).slice(0, 100));
    }),
    // PATCH /v1/questions/{id}/plan as the api does: a stale version is a 409, a chip it cannot
    // apply a 422, and an accepted edit is a new plan version the question runs again on.
    http.patch('*/v1/questions/:id/plan', async ({ params, request }) => {
      const q = questions.get(String(params.id));
      if (!q) return undefined;
      const body = (await request.json()) as {
        chips?: Record<string, unknown>[];
        base_version?: number;
      };
      const problem = (status: number, code: string, detail: string) =>
        HttpResponse.json(
          { type: `https://docs.dataagent/errors/${code}`, title: code, status, code, detail },
          { status, headers: { 'Content-Type': 'application/problem+json' } },
        );
      if (!body.chips?.length) return problem(422, 'validation_failed', 'Cần ít nhất một chip.');
      if (body.base_version !== q.version)
        return problem(409, 'conflict', `Kế hoạch đang ở phiên bản ${q.version}.`);
      const unreadable = body.chips.find((chip) => {
        const value = String(chip.value ?? '');
        if (chip.kind === 'period')
          return !/^(\d{4}(-[Qq][1-4]|-\d{2}(-\d{2})?)?|\d{4}-\d{2}-\d{2}\/\d{4}-\d{2}-\d{2})$/.test(
            value,
          );
        if (chip.kind === 'compare')
          return !['previous_period', 'same_period_last_year'].includes(value);
        if (chip.kind === 'analysis') return !['share_of_total', 'running_total'].includes(value);
        return false;
      });
      if (unreadable)
        return problem(422, 'validation_failed', `Chip ${String(unreadable.kind)} không đọc được.`);
      q.earlier.push({ version: q.version, answerId: q.answerId, outcome: q.outcome });
      // A period of 2019 or 2020 is a run that ends without an answer: cancelled, failed.
      const ends = body.chips.find((chip) => chip.kind === 'period')?.value;
      q.outcome = ends === '2019' ? 'cancelled' : ends === '2020' ? 'failed' : 'answered';
      q.version += 1;
      q.answerId = crypto.randomUUID();
      q.edited = body.chips;
      q.reads = 0;
      return HttpResponse.json(
        {
          id: String(params.id),
          status: 'planning',
          poll_after_ms: 250,
          plan_id: crypto.randomUUID(),
          version: q.version,
        },
        { status: 202 },
      );
    }),
    http.get('*/v1/questions/:id', ({ params }) => {
      const q = questions.get(String(params.id));
      if (!q) return undefined;
      return HttpResponse.json({
        id: String(params.id),
        conversation_id: q.conversationId,
        seq: q.seq,
        text: q.text,
        parent_question_id: null,
        as_of: null,
        ...q.asked,
        agent: q.agent ?? null,
        purpose: null,
        status: q.reads > 1 ? 'answered' : 'planning',
        received_at: new Date().toISOString(),
        answered_at: null,
        plan: {
          id: `plan-${String(params.id)}`,
          question_id: String(params.id),
          confidence: 1,
          edited_by_user: false,
          edit_note: null,
          created_at: new Date().toISOString(),
          ...planOf(q),
        },
        answer_id: q.reads > 1 ? q.answerId : null,
      });
    }),
    http.get('*/v1/query-runs/:id/sql', ({ params }) =>
      params.id === QUERY_RUN_ID
        ? HttpResponse.json({
            sql_generated: 'SELECT vung, avg(npl) AS value FROM du_no GROUP BY vung',
            sql_executed: 'SELECT vung, avg(npl) AS value FROM du_no GROUP BY vung',
            policies_applied: [],
          })
        : undefined,
    ),
    http.get('*/v1/answers/:id', ({ params }) => {
      const answer = answers.get(String(params.id));
      return answer ? HttpResponse.json(answer) : undefined;
    }),
    // An export is built by the next read of the list, as the worker would in a moment.
    http.post('*/v1/answers/:id/exports', ({ params }) => {
      const id = `export-${exports.size + 1}`;
      exports.set(id, {
        id,
        answer_id: String(params.id),
        artifact_id: null,
        requested_by: 'u-asker',
        format: 'xlsx',
        include_detail_rows: false,
        row_count: 3,
        status: 'queued',
        hitl_request_id: null,
        expires_at: null,
        created_at: new Date().toISOString(),
      });
      return HttpResponse.json({ id, status: 'queued' }, { status: 202 });
    }),
    http.get('*/v1/answers/:id/exports', ({ params }) => {
      const items = [...exports.values()].filter((job) => job.answer_id === String(params.id));
      for (const job of items)
        if (job.status === 'queued')
          exports.set(job.id, {
            ...job,
            status: 'ready',
            expires_at: new Date(Date.now() + 86_400_000).toISOString(),
          });
      return HttpResponse.json({ items: items.reverse() });
    }),
    http.get('*/v1/exports/:id', ({ params }) => {
      const job = exports.get(String(params.id));
      return job ? HttpResponse.json(job) : undefined;
    }),
    http.get('*/v1/exports/:id/file', ({ params }) => {
      const job = exports.get(String(params.id));
      if (job?.status !== 'ready') return undefined;
      return new HttpResponse(new Blob([`Bản xuất ${job.id}`]), {
        headers: { 'Content-Type': 'application/octet-stream' },
      });
    }),
    http.get('*/v1/questions/:id/steps', ({ params }) => {
      const q = questions.get(String(params.id));
      if (!q) return undefined;
      return HttpResponse.json({
        question_id: String(params.id),
        run_id: `run-${String(params.id)}`,
        status: 'succeeded',
        duration_ms: 2400,
        tokens: 296,
        steps: [
          {
            ...stepEvent('s1', 1, 'understand', 'Hiểu câu hỏi', 'done', { reading: [] }),
            summary: null,
          },
          {
            ...stepEvent('s2', 2, 'query', 'Truy vấn', 'done', {
              row_count: 3,
              query_run_id: QUERY_RUN_ID,
            }),
            summary: null,
          },
        ],
      });
    }),
    http.get('*/v1/conversations', ({ request }) => {
      const url = new URL(request.url);
      const text = (url.searchParams.get('q') ?? '').toLowerCase();
      const pinned = url.searchParams.get('pinned');
      const deleted = url.searchParams.get('state') === 'deleted';
      const channels = url.searchParams.getAll('channel');
      const size = Number(url.searchParams.get('page_size') ?? 20);
      const start = Number(url.searchParams.get('page_token') || 0);
      const matching = [...conversations.values()]
        .filter((c) => (c.deleted_at !== null) === deleted)
        .filter((c) => !text || (c.title ?? '').toLowerCase().includes(text))
        .filter((c) => pinned === null || (c.pinned_at !== null) === (pinned === 'true'))
        .filter((c) => channels.length === 0 || channels.includes(c.channel))
        .sort((a, b) => b.last_question_at.localeCompare(a.last_question_at));
      const end = start + size;
      return HttpResponse.json({
        items: matching.slice(start, end),
        next_page_token: end < matching.length ? String(end) : '',
      });
    }),
    http.patch('*/v1/conversations/:id', async ({ params, request }) => {
      const found = conversations.get(String(params.id));
      if (!found) return new HttpResponse(null, { status: 404 });
      if (found.deleted_at) return problem(GONE);
      const patch = (await request.json()) as { title?: string; pinned?: boolean };
      const next = {
        ...found,
        ...(patch.title !== undefined ? { title: patch.title } : {}),
        ...(patch.pinned !== undefined
          ? { pinned_at: patch.pinned ? new Date().toISOString() : null }
          : {}),
      };
      conversations.set(found.id, next);
      return HttpResponse.json(next);
    }),
    http.delete('*/v1/conversations/:id', ({ params }) => {
      const found = conversations.get(String(params.id));
      if (!found) return new HttpResponse(null, { status: 404 });
      if (!found.deleted_at)
        conversations.set(found.id, { ...found, deleted_at: new Date().toISOString() });
      return new HttpResponse(null, { status: 204 });
    }),
    http.post('*/v1/conversations/:idRestore', ({ params }) => {
      const id = String(params.idRestore).replace(/:restore$/, '');
      const found = conversations.get(id);
      if (!found) return new HttpResponse(null, { status: 404 });
      const restored = { ...found, deleted_at: null };
      conversations.set(id, restored);
      return HttpResponse.json(restored);
    }),
    http.get('*/v1/conversations/:id', ({ params }) => {
      const id = String(params.id);
      if (conversations.get(id)?.deleted_at) return problem(GONE);
      const turns = [...questions.entries()]
        .filter(([, q]) => q.conversationId === id)
        .sort((a, b) => a[1].seq - b[1].seq)
        .map(([qid, q]) => ({
          question_id: qid,
          seq: q.seq,
          text: q.text,
          status: 'answered',
          answer_id: q.answerId,
          received_at: new Date().toISOString(),
          answered_at: new Date().toISOString(),
          ...q.asked,
          agent_id: q.agent?.id ?? null,
        }));
      if (turns.length === 0) return new HttpResponse(null, { status: 404 });
      return HttpResponse.json({
        id,
        data_space_id: 'ds',
        user_id: 'u',
        channel: 'web',
        api_client_id: null,
        title: turns[0]?.text ?? null,
        workspace_id: null,
        last_question_at: new Date().toISOString(),
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
        turns,
      });
    }),
  ];
}

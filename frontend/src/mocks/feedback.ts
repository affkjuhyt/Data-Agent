import { http, HttpResponse } from 'msw';
import type { components } from '../lib/v1/schema';

type Feedback = components['schemas']['FeedbackView'];
type FeedbackRow = components['schemas']['FeedbackRow'];

/*
 * MSW handlers for feedback on answers (A2 · Hỏi đáp, UC-01-05), for tests and the mock dev mode.
 * Same rules as the api: `wrong` needs an error_kind (422) and starts in review; the steward's list
 * counts per rating over the other filters; only an open down or report is decided here (one in
 * review is decided on its inbox request), a rejection needs a reason, and only a confirmed one
 * goes to an eval set.
 */
const problem = (status: number, code: string, detail: string) =>
  HttpResponse.json(
    {
      type: `https://docs.dataagent/errors/${code}`,
      title: code,
      status,
      code,
      detail,
      trace_id: 'mock',
    },
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  );

export function createFeedbackHandlers(rows: FeedbackRow[] = []) {
  const store = new Map(rows.map((row) => [row.id, { ...row }]));
  return [
    http.post('*/v1/answers/:id/feedback', async ({ params, request }) => {
      const body = (await request.json()) as Partial<Feedback>;
      if (body.rating === 'wrong' && !body.error_kind)
        return problem(422, 'validation_failed', 'Chọn câu trả lời sai ở đâu.');
      const feedback: Feedback = {
        id: crypto.randomUUID(),
        answer_id: String(params.id),
        user_id: 'u-mock',
        rating: body.rating ?? 'down',
        error_kind: body.error_kind ?? null,
        expected_value: body.expected_value ?? null,
        comment: body.comment ?? null,
        status: body.rating === 'wrong' ? 'in_review' : 'open',
        reviewer_id: null,
        decided_at: null,
        reason: null,
        proposal_id: null,
        eval_item_id: null,
        created_at: new Date().toISOString(),
      } as Feedback;
      return HttpResponse.json(feedback, { status: 201 });
    }),
    http.get('*/v1/feedback', ({ request }) => {
      const query = new URL(request.url).searchParams;
      const statuses = query.getAll('status');
      const kind = query.get('error_kind');
      const id = query.get('id');
      const from = query.get('from');
      const filtered = [...store.values()].filter(
        (row) =>
          (statuses.length === 0 || statuses.includes(row.status)) &&
          (!kind || row.error_kind === kind) &&
          (!id || row.id === id) &&
          (!from || row.created_at >= from),
      );
      const counts = { up: 0, down: 0, wrong: 0 };
      for (const row of filtered) counts[row.rating as keyof typeof counts] += 1;
      const rating = query.get('rating');
      return HttpResponse.json({
        items: filtered.filter((row) => !rating || row.rating === rating),
        next_page_token: '',
        counts,
      });
    }),
    http.patch('*/v1/feedback/:id', async ({ params, request }) => {
      const row = store.get(String(params.id));
      if (!row) return problem(404, 'not_found', 'Không có phản hồi này.');
      const body = (await request.json()) as { status: string; reason?: string };
      if (row.status === 'in_review')
        return problem(409, 'invalid_state', 'Quyết ở yêu cầu duyệt trong Hộp việc.');
      if (
        row.status !== 'open' ||
        row.rating === 'up' ||
        !['confirmed', 'rejected'].includes(body.status)
      )
        return problem(409, 'invalid_state', `Feedback in status ${row.status}.`);
      if (body.status === 'rejected' && !body.reason)
        return problem(422, 'validation_failed', 'Từ chối cần lý do.');
      const decided = {
        ...row,
        status: body.status,
        reason: body.reason ?? row.reason,
        decided_at: new Date().toISOString(),
      };
      store.set(row.id, decided);
      return HttpResponse.json(decided);
    }),
    http.post('*/v1/feedback/:idToEval', async ({ params, request }) => {
      const id = String(params.idToEval).replace(/:to-eval$/, '');
      const row = store.get(id);
      if (!row) return problem(404, 'not_found', 'Không có phản hồi này.');
      if (row.status !== 'confirmed')
        return problem(409, 'invalid_state', 'Chỉ phản hồi đã xác nhận mới vào bộ eval.');
      const body = (await request.json()) as { eval_set_id: string };
      const item = crypto.randomUUID();
      store.set(id, { ...row, eval_item_id: item });
      return HttpResponse.json(
        {
          id: item,
          eval_set_id: body.eval_set_id,
          feedback_id: id,
          status: 'pending',
          poll_after_ms: 1000,
        },
        { status: 202 },
      );
    }),
  ];
}

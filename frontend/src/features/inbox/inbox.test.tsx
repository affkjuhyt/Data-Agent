/**
 * The requests on an object's page and the drawer that decides them, under the app's router: the
 * block lists what waits on the subject, ?request= opens the drawer, a decision closes it.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { createMemoryHistory, RouterProvider, useRouterState } from '@tanstack/react-router';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { AppStateProvider, useAppState } from '../../AppStateContext';
import { ToastProvider } from '../../design-system/Toast';
import type { HitlRequest, ResolveHitl } from '../../lib/v1/types';
import { inboxFixture, proposalsFixture } from '../../mocks/fixtures';
import { createAppRouter } from '../../router';
import LegacyRequest from './LegacyRequest';
import { RequestDrawer } from './RequestDrawer';
import { SubjectRequests } from './SubjectRequests';
import { SUBJECT_PAGE, requestHref } from './subjectRoute';

vi.mock('../../lib/AuthProvider', () => ({ useAuth: () => ({ user: null, me: null }) }));

const METRIC = '0192f0aa-0000-7000-8000-00000000a001';
const LONG = '0192f0aa-0000-7000-8000-0000000000b7';
const clarification = inboxFixture().find((r) => r.id === 'hitl-npl-definition')!;
const onMetric = (fields: Partial<HitlRequest> = {}): HitlRequest => ({
  ...clarification,
  subject_kind: 'metric',
  subject_id: METRIC,
  ...fields,
});

let rows: HitlRequest[] = [];
let inboxQueries: URLSearchParams[] = [];
let detailReads: string[] = [];
let resolved: ResolveHitl[] = [];

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  rows = [];
  inboxQueries = [];
  detailReads = [];
  resolved = [];
  server.resetHandlers(
    http.get('*/v1/inbox', ({ request }) => {
      const query = new URL(request.url).searchParams;
      inboxQueries.push(query);
      const source = query.get('source_ref');
      const items = rows.filter((r) =>
        source
          ? r.source_ref === source && query.get('status') === 'any'
          : r.subject_kind === query.get('subject_kind') &&
            r.subject_id === query.get('subject_id') &&
            (r.status === 'open' || r.status === 'reassigned'),
      );
      return HttpResponse.json({ items, next_page_token: '' });
    }),
    http.get('*/v1/hitl-requests/:id', ({ params }) => {
      detailReads.push(String(params.id));
      const row = rows.find((r) => r.id === params.id);
      return row
        ? HttpResponse.json(row)
        : HttpResponse.json(
            { status: 404, code: 'not_found', detail: 'Không có.' },
            { status: 404 },
          );
    }),
    http.post('*/v1/hitl-requests/:action', async ({ params, request }) => {
      const [id] = String(params.action).split(':');
      const body = (await request.json()) as ResolveHitl;
      resolved.push(body);
      rows = rows.map((r) => (r.id === id ? { ...r, status: 'answered' } : r));
      return HttpResponse.json({ ...rows.find((r) => r.id === id), can_decide: false });
    }),
    http.get('*/v1/proposals/:id', ({ params }) => {
      const found = proposalsFixture().find((p) => p.id === params.id);
      return found ? HttpResponse.json(found) : new HttpResponse(null, { status: 404 });
    }),
    http.get('*/v1/principals', () =>
      HttpResponse.json({
        items: [{ id: LONG, kind: 'user', display_name: 'Phạm Đức Long' }],
        next_page_token: '',
      }),
    ),
  );
});
afterAll(() => server.close());

function MetricPage() {
  const { routeId, activeModule } = useAppState();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  if (activeModule === 'home') {
    return pathname.startsWith('/home/request') ? <LegacyRequest /> : <p>Trang chủ</p>;
  }
  return <SubjectRequests subjectKind="metric" subjectId={routeId} />;
}

const at = (path: string) => {
  const router = createAppRouter({
    history: createMemoryHistory({ initialEntries: [path] }),
    layout: () => (
      <AppStateProvider>
        <ToastProvider>
          <MetricPage />
          <RequestDrawer />
        </ToastProvider>
      </AppStateProvider>
    ),
  });
  render(<RouterProvider router={router} />);
  return router;
};

const requestParam = (router: ReturnType<typeof at>) =>
  new URLSearchParams(router.state.location.searchStr).get('request');

describe('SubjectRequests', () => {
  it('renders nothing when the list is empty', async () => {
    at(`/data/metric/${METRIC}`);
    await waitFor(() => expect(inboxQueries).toHaveLength(1));
    expect(inboxQueries[0].get('subject_kind')).toBe('metric');
    expect(inboxQueries[0].get('subject_id')).toBe(METRIC);
    expect(screen.queryByText('Việc chờ bạn ở đây')).not.toBeInTheDocument();
  });

  it('lists rows titled "Việc chờ bạn ở đây" with "Xem và quyết định"', async () => {
    rows = [onMetric()];
    at(`/data/metric/${METRIC}`);
    const block = await screen.findByRole('region', { name: /Việc chờ bạn ở đây/ });
    expect(within(block).getByText(clarification.title)).toBeInTheDocument();
    expect(within(block).getByRole('button', { name: 'Xem và quyết định' })).toBeInTheDocument();
  });

  it('a row with can_decide=false shows "Giao cho <tên>" and a read-only "Xem" that opens the drawer', async () => {
    rows = [onMetric({ can_decide: false, assignee_id: LONG })];
    const router = at(`/data/metric/${METRIC}`);
    const block = await screen.findByRole('region', { name: /Việc chờ bạn ở đây/ });
    expect(await within(block).findByText('Giao cho Phạm Đức Long')).toBeInTheDocument();
    expect(within(block).queryByRole('button', { name: 'Xem và quyết định' })).toBeNull();
    fireEvent.click(within(block).getByRole('button', { name: 'Xem' }));
    await waitFor(() => expect(requestParam(router)).toBe(clarification.id));
    const drawer = await screen.findByRole('dialog');
    expect(within(drawer).queryByRole('button', { name: 'Xác nhận lựa chọn' })).toBeNull();
  });

  it('clicking "Xem và quyết định" sets ?request=<id>', async () => {
    rows = [onMetric()];
    const router = at(`/data/metric/${METRIC}`);
    fireEvent.click(await screen.findByRole('button', { name: 'Xem và quyết định' }));
    await waitFor(() => expect(requestParam(router)).toBe(clarification.id));
    expect(router.state.location.pathname).toBe(`/data/metric/${METRIC}`);
  });
});

describe('RequestDrawer', () => {
  it('closing a drawer opened in the app goes back; a pasted ?request= is replaced in place', async () => {
    rows = [onMetric({ can_decide: false, assignee_id: LONG })];
    const router = at(`/data/metric/${METRIC}`);
    fireEvent.click(await screen.findByRole('button', { name: 'Xem' }));
    const drawer = await screen.findByRole('dialog');
    const entries = router.history.length;
    fireEvent.keyDown(drawer, { key: 'Escape' });
    await waitFor(() => expect(requestParam(router)).toBeNull());
    expect(router.history.length).toBe(entries);
    router.history.forward();
    await waitFor(() => expect(requestParam(router)).toBe(clarification.id));
  });

  it('closing a drawer opened from a pasted URL replaces the entry', async () => {
    rows = [onMetric({ can_decide: false, assignee_id: LONG })];
    const router = at(`/data/metric/${METRIC}?request=${clarification.id}`);
    const drawer = await screen.findByRole('dialog');
    fireEvent.keyDown(drawer, { key: 'Escape' });
    await waitFor(() => expect(requestParam(router)).toBeNull());
    expect(router.history.length).toBe(1);
  });

  it('?request=<id> opens the drawer; deciding closes it, removes the param and refetches the block', async () => {
    rows = [onMetric()];
    const router = at(`/data/metric/${METRIC}?request=${clarification.id}`);
    const drawer = await screen.findByRole('dialog');
    expect(await within(drawer).findByText(clarification.title)).toBeInTheDocument();
    fireEvent.click(within(drawer).getByRole('button', { name: 'Xác nhận lựa chọn' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(resolved).toEqual([{ decision: 'answer', option: 'npl-v4' }]);
    expect(requestParam(router)).toBeNull();
    await waitFor(() =>
      expect(screen.queryByRole('region', { name: /Việc chờ bạn ở đây/ })).not.toBeInTheDocument(),
    );
    expect(inboxQueries.length).toBeGreaterThan(1);
  });

  it('a request someone else must decide opens without its actions', async () => {
    rows = [onMetric({ can_decide: false, assignee_id: LONG })];
    at(`/data/metric/${METRIC}?request=${clarification.id}`);
    const drawer = await screen.findByRole('dialog');
    expect(await within(drawer).findByText('Giao cho Phạm Đức Long')).toBeInTheDocument();
    expect(within(drawer).queryByRole('button', { name: 'Xác nhận lựa chọn' })).toBeNull();
  });

  it('offers a correction of what a rule answered', async () => {
    rows = [onMetric({ status: 'answered', response: { option: 'npl-v4', by_rule: 'r-1' } })];
    at(`/data/metric/${METRIC}?request=${clarification.id}`);
    const drawer = await screen.findByRole('dialog');
    expect(await within(drawer).findByText(/Một quy tắc đã trả lời/)).toBeInTheDocument();
    fireEvent.click(within(drawer).getByLabelText(/Nhóm 2–5/));
    fireEvent.click(within(drawer).getByRole('button', { name: 'Sửa câu trả lời' }));
    await waitFor(() => expect(resolved).toEqual([{ decision: 'answer', option: 'npl-internal' }]));
  });

  it.each([
    ['an unknown id', '0192f0aa-0000-7000-8000-00000000dead'],
    ['a malformed id', '..%2Fadmin'],
  ])(
    '?request=<%s> shows "Yêu cầu này đã được xử lý hoặc không còn" and clears the param',
    async (_, id) => {
      const router = at(`/data/metric/${METRIC}?request=${id}`);
      expect(
        await screen.findByText('Yêu cầu này đã được xử lý hoặc không còn'),
      ).toBeInTheDocument();
      await waitFor(() => expect(requestParam(router)).toBeNull());
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      if (id.startsWith('..')) expect(detailReads).toEqual([]);
    },
  );
});

describe('RequestDrawer by kind', () => {
  const open = async (row: HitlRequest) => {
    rows = [row];
    const router = at(`/data/metric/${METRIC}?request=${row.id}`);
    return { router, drawer: await screen.findByRole('dialog') };
  };
  const actions = (drawer: HTMLElement) =>
    within(within(drawer).getByRole('article'))
      .queryAllByRole('button')
      .map((b) => b.textContent);

  it('decides an approve_proposal request on its proposal, from source_ref', async () => {
    const adjust = inboxFixture().find((r) => r.kind === 'approve_proposal')!;
    const { drawer } = await open(onMetric({ ...adjust, source_ref: 'pr-0318' }));
    expect(
      await within(drawer).findByRole('heading', { name: /NPL_RATIO v5/ }),
    ).toBeInTheDocument();
    expect(within(drawer).getByRole('button', { name: 'Chấp nhận' })).toBeInTheDocument();
  });

  it('compares the sources of a conflict', async () => {
    const conflict = inboxFixture().find((r) => r.id === 'hitl-core-vs-dwh')!;
    const { drawer } = await open(onMetric({ ...conflict }));
    expect(await within(drawer).findByText('2.296,4 tỷ')).toBeInTheDocument();
    expect(within(drawer).getByRole('button', { name: 'Chọn phương án' })).toBeInTheDocument();
  });

  it('keeps the action set of the decision card for each kind', async () => {
    const { drawer } = await open(onMetric());
    await within(drawer).findByText(clarification.title);
    expect(actions(drawer)).toEqual(['Hỏi thêm', 'Xác nhận lựa chọn']);
  });

  it('an approval with no detail page can only wait', async () => {
    const { drawer } = await open(onMetric({ kind: 'budget', options: [] }));
    await within(drawer).findByText(clarification.title);
    expect(actions(drawer)).toEqual(['Để sau']);
  });

  it('a review opens the object it is about', async () => {
    const { drawer, router } = await open(
      onMetric({ kind: 'data_review', subject_kind: 'dataset', subject_id: 't-1' }),
    );
    await within(drawer).findByText(clarification.title);
    expect(actions(drawer)).toEqual(['Mở']);
    fireEvent.click(within(drawer).getByRole('button', { name: 'Mở' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/data/table/t-1'));
    expect(requestParam(router)).toBeNull();
  });

  it('a settled request shows its outcome, who decided and when, and no action', async () => {
    const { drawer } = await open(
      onMetric({
        status: 'answered',
        can_decide: false,
        resolved_by: LONG,
        resolved_at: '2026-12-18T03:00:00Z',
        response: { decision: 'answer', option: 'npl-v4' },
      }),
    );
    expect(
      await within(drawer).findByText(
        /Kết quả: Đã trả lời · Nhóm 3–5 · NPL_RATIO v4 · bởi Phạm Đức Long · 18\/12\/2026/,
      ),
    ).toBeInTheDocument();
    expect(actions(drawer)).toEqual([]);
  });

  it('a server error keeps the param and offers a retry', async () => {
    rows = [onMetric()];
    server.use(
      http.get('*/v1/hitl-requests/:id', () =>
        HttpResponse.json({ status: 500, code: 'internal', detail: 'Lỗi.' }, { status: 500 }),
      ),
    );
    const router = at(`/data/metric/${METRIC}?request=${clarification.id}`);
    const drawer = await screen.findByRole('dialog');
    expect(await within(drawer).findByRole('button', { name: /Thử lại/ })).toBeInTheDocument();
    expect(requestParam(router)).toBe(clarification.id);
    expect(screen.queryByText('Yêu cầu này đã được xử lý hoặc không còn')).toBeNull();
  });
});

describe('LegacyRequest', () => {
  it('legacy /needs-you/proposal/<id> lands on the object page with ?request=', async () => {
    rows = [onMetric({ source_ref: 'pr-0318' })];
    const router = at('/needs-you/proposal/pr-0318');
    await waitFor(() => expect(router.state.location.pathname).toBe(`/data/metric/${METRIC}`));
    expect(requestParam(router)).toBe(clarification.id);
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
  });

  it('legacy link to a closed request opens it read-only', async () => {
    rows = [
      onMetric({
        source_ref: 'pr-0318',
        status: 'answered',
        can_decide: false,
        resolved_by: LONG,
        resolved_at: '2026-12-18T03:00:00Z',
        response: { decision: 'answer', option: 'npl-v4' },
      }),
    ];
    at('/needs-you/approval/pr-0318');
    const drawer = await screen.findByRole('dialog');
    expect(await within(drawer).findByText(/Kết quả: Đã trả lời/)).toBeInTheDocument();
    expect(within(drawer).queryByRole('button', { name: 'Xác nhận lựa chọn' })).toBeNull();
  });

  it('legacy link with a non-uuid id (422) is gone too', async () => {
    server.use(
      http.get('*/v1/inbox', () =>
        HttpResponse.json({ status: 422, code: 'invalid', detail: 'x' }, { status: 422 }),
      ),
    );
    const router = at('/needs-you/proposal/not-a-uuid');
    expect(await screen.findByText('Yêu cầu này đã được xử lý hoặc không còn')).toBeInTheDocument();
    await waitFor(() => expect(router.state.location.pathname).toBe('/home'));
  });

  it('legacy link with no id goes home with the not-found message', async () => {
    const router = at('/home/request');
    expect(await screen.findByText('Yêu cầu này đã được xử lý hoặc không còn')).toBeInTheDocument();
    await waitFor(() => expect(router.state.location.pathname).toBe('/home'));
  });

  it('legacy link to nothing shows the not-found message on home', async () => {
    const router = at('/needs-you/proposal/pr-gone');
    expect(await screen.findByText('Yêu cầu này đã được xử lý hoặc không còn')).toBeInTheDocument();
    await waitFor(() => expect(router.state.location.pathname).toBe('/home'));
    expect(screen.getByText('Trang chủ')).toBeInTheDocument();
  });
});

describe('requestHref', () => {
  it('maps every SubjectKind to its page and falls back to home', () => {
    expect(
      Object.fromEntries(
        Object.entries(SUBJECT_PAGE).map(([kind, { area, page }]) => [kind, `${area}/${page}`]),
      ),
    ).toEqual({
      agent_run: 'agents/RUN',
      metric: 'data/METRIC',
      dataset: 'data/TABLE',
      data_product: 'data/DATA_PRODUCTS',
      document: 'data/DOCUMENT',
      knowledge_page: 'data/KNOWLEDGE',
      skill: 'agents/SKILL_EDITOR',
      pipeline: 'data/PIPELINE',
      forecast_model: 'analyst/FORECAST_MODEL',
      period_close: 'data/PERIOD',
      source: 'data/SOURCE',
      report_schedule: 'analyst/REPORTS',
      agent: 'agents/AGENT',
      feedback: 'data/FEEDBACK',
      entity: 'data/ENTITIES',
    });
    for (const [kind, { area, page }] of Object.entries(SUBJECT_PAGE))
      expect(requestHref({ id: 'r-1', subject_kind: kind, subject_id: 'o-1' }).href).toBe(
        `/${area}/${page.toLowerCase()}/o-1?request=r-1`,
      );
    expect(requestHref({ id: 'r-1' }).href).toBe('/home?request=r-1');
    expect(requestHref({ id: 'r-1', subject_kind: 'toString', subject_id: 'o-1' }).href).toBe(
      '/home?request=r-1',
    );
  });
});

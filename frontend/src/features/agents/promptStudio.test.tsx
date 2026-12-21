/**
 * Prompt Studio: the goal box and "Thử", the one-trial-at-a-time lock, the comparison of two
 * runs, "Lưu thành phiên bản" and the capability / can_manage gates.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { getAgent } from '../../lib/v1/agentBuilder';
import { queryClient } from '../../lib/v1/queryClient';
import { createHandlers } from '../../mocks/handlers';
import PromptStudioPage from './PromptStudioPage';

const AGENT_ID = 'agent-reconcile';
const navigate = vi.fn();
const held = vi.hoisted(() => ({ capabilities: new Set<string>() }));
vi.mock('../../AppStateContext', () => ({
  useAppState: () => ({
    navigate,
    routeId: 'agent-reconcile',
    dataSpace: { id: 'ds-rr', name: 'Rủi ro tín dụng' },
    openRequest: vi.fn(),
  }),
}));
vi.mock('../../components/shell/useCapabilities', () => ({
  useCapabilities: () => held.capabilities,
}));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  queryClient.clear();
  held.capabilities = new Set(['create_agent']);
  server.resetHandlers(
    http.get('*/v1/principals', () => HttpResponse.json({ items: [], next_page_token: '' })),
    ...createHandlers(),
  );
});
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

/** Local time, as the page prints it. */
const at = (hour: number, minute: number) => new Date(2026, 11, 20, hour, minute).toISOString();

const SLOW = { timeout: 5000 };
const wrap = () =>
  render(
    <ToastProvider>
      <PromptStudioPage />
    </ToastProvider>,
  );

/** A test run as GET /v1/runs sends it, with the steps GET /v1/runs/{id}?view=technical adds. */
const runWire = (
  id: string,
  goal: string,
  startedAt: string,
  status = 'succeeded',
  summary = `Kết quả của ${id}`,
) => ({
  id,
  agent_id: AGENT_ID,
  data_space_id: 'ds-rr',
  config_version: 1,
  status,
  trigger_kind: 'test',
  trigger_ref: null,
  current_step: null,
  cost: '9200',
  tokens: 0,
  depth: 0,
  is_test: true,
  parent_run_id: null,
  initiated_by: null,
  as_of: null,
  goal,
  started_at: startedAt,
  finished_at: status === 'succeeded' ? startedAt : null,
  created_at: startedAt,
  hitl_count: 0,
  steps: [
    {
      seq: 1,
      kind: 'query',
      name: 'ask',
      status: 'ok',
      summary,
      duration_ms: 1200,
      started_at: startedAt,
      input: {},
      output: { question: `Câu hỏi của ${id}`, answer_id: `ans-${id}` },
    },
  ],
});

const serveRuns = (runs: ReturnType<typeof runWire>[]) =>
  server.use(
    http.get('*/v1/runs', ({ request }) =>
      new URL(request.url).searchParams.get('is_test') === 'true'
        ? HttpResponse.json({ items: runs, next_page_token: '' })
        : undefined,
    ),
    http.get('*/v1/runs/:id', ({ params }) => {
      const run = runs.find((r) => r.id === params.id);
      return run ? HttpResponse.json(run) : undefined;
    }),
    http.get('*/v1/answers/:id', () =>
      HttpResponse.json({ trust_code: 'GOVERNED', trust: { figures: {} } }),
    ),
  );

const bodiesOf = (path: string) => {
  const bodies: unknown[] = [];
  server.use(
    http.post(path, async ({ request }) => {
      bodies.push(await request.clone().json());
      return undefined;
    }),
  );
  return bodies;
};

const goalBox = async () =>
  (await screen.findByLabelText('Mục tiêu', {}, SLOW)) as HTMLTextAreaElement;

describe('Prompt Studio', () => {
  it('Thử sends the edited goal', async () => {
    const bodies = bodiesOf('*/v1/agents/:id/test-runs');
    wrap();
    const box = await goalBox();
    await waitFor(() => expect(box.value).not.toBe(''));
    fireEvent.change(box, { target: { value: 'Mục tiêu đang sửa' } });
    fireEvent.click(screen.getByRole('button', { name: 'Thử' }));
    await waitFor(() => expect(bodies).toEqual([{ goal: 'Mục tiêu đang sửa' }]), SLOW);
  });

  it('Thử is disabled while a trial is running', async () => {
    serveRuns([runWire('run-open', 'Mục tiêu A', at(14, 2), 'running')]);
    wrap();
    const button = await screen.findByRole('button', { name: 'Thử' }, SLOW);
    await waitFor(() => expect(button).toHaveAttribute('aria-disabled', 'true'));
    expect(screen.getByRole('button', { name: 'Xem lượt này' })).toBeInTheDocument();
  });

  it('compares the two selected runs', async () => {
    serveRuns([
      runWire('run-new', 'Mục tiêu mới', at(14, 2)),
      runWire('run-old', 'Mục tiêu cũ', at(11, 15)),
    ]);
    wrap();
    fireEvent.click(await screen.findByRole('button', { name: /11:15/ }, SLOW));
    expect(await screen.findByText('Kết quả của run-old', {}, SLOW)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /14:02/ }));
    await screen.findByText('Kết quả của run-new', {}, SLOW);
    // The second side is the run of the serving goal when there is one, else chosen in "So với".
    fireEvent.click(screen.getByRole('button', { name: 'So với' }));
    fireEvent.click(await screen.findByRole('option', { name: /11:15/ }));
    expect(await screen.findByText('Kết quả của run-old', {}, SLOW)).toBeInTheDocument();
    expect(screen.getByText('Kết quả của run-new')).toBeInTheDocument();
    expect(await screen.findAllByText('Có quản trị', {}, SLOW)).toHaveLength(2);
    fireEvent.click(screen.getByRole('tab', { name: 'Vết' }));
    expect((await screen.findAllByText('ask', {}, SLOW)).length).toBeGreaterThan(0);
  });

  it("default compare pairs newest with the serving version's run", async () => {
    const { goal: serving, version } = (await getAgent(AGENT_ID)).config!;
    serveRuns([
      runWire('run-edit', 'Một mục tiêu khác', at(14, 2)),
      runWire('run-mid', 'Nữa', at(13, 50)),
      runWire('run-serving', serving, at(13, 40)),
    ]);
    wrap();
    await screen.findByText('Kết quả của run-edit', {}, SLOW);
    expect(await screen.findByText('Kết quả của run-serving', {}, SLOW)).toBeInTheDocument();
    expect(screen.queryByText('Kết quả của run-mid')).toBeNull();
    expect(
      screen.getByRole('heading', { name: new RegExp(`↔ 13:40 \\(v${version}\\)`) }),
    ).toBeInTheDocument();
  });

  it('offers the serving goal when no run has it', async () => {
    const bodies = bodiesOf('*/v1/agents/:id/test-runs');
    const { version } = (await getAgent(AGENT_ID)).config!;
    serveRuns([runWire('run-edit', 'Một mục tiêu khác', at(14, 2))]);
    wrap();
    fireEvent.click(
      await screen.findByRole('button', { name: `Chạy mục tiêu của v${version}` }, SLOW),
    );
    await waitFor(() => expect(bodies).toHaveLength(1), SLOW);
  });

  it('Lưu thành phiên bản requires change_note and sends serving fields with the new goal', async () => {
    const bodies = bodiesOf('*/v1/agents/:id/configs');
    wrap();
    const box = await goalBox();
    await waitFor(() => expect(box.value).not.toBe(''));
    fireEvent.change(box, { target: { value: 'Mục tiêu mới đã sửa' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu thành phiên bản' }));
    const dialog = await screen.findByRole('dialog');
    const save = within(dialog).getByRole('button', { name: 'Lưu' });
    expect(save).toHaveAttribute('aria-disabled', 'true');
    fireEvent.change(within(dialog).getByRole('textbox'), { target: { value: 'Thử câu gọn hơn' } });
    expect(save).not.toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(save);
    await waitFor(() => expect(navigate).toHaveBeenCalled(), SLOW);
    expect(bodies[0]).toMatchObject({
      goal: 'Mục tiêu mới đã sửa',
      change_note: 'Thử câu gọn hơn',
      autonomy: expect.any(String),
      tools: expect.any(Array),
    });
    expect(navigate).toHaveBeenCalledWith('agents', 'AGENT', AGENT_ID, {
      query: { tab: 'versions' },
    });
  });

  it('Lưu thành phiên bản sends the serving config back whole, only the goal changed', async () => {
    const base = await (await fetch(`http://api.test/v1/agents/${AGENT_ID}`)).json();
    const serving = {
      ...base.current_config,
      skill_ids: ['skill-variance-v4'],
      checkpoints: [
        'before_write_derived',
        { id: 'cp-material', text: 'Hai nguồn lệch', enabled: true },
      ],
      model_by_task: { plan: 'main', respond: 'fast' },
      tools: [
        {
          id: 'tool-1',
          tool: 'notify',
          permission_level: 'send_external',
          requires_checkpoint: true,
          allowed_targets: ['00000000-0000-4000-8000-000000000001'],
        },
      ],
    };
    server.use(
      http.get('*/v1/agents/:id', () => HttpResponse.json({ ...base, current_config: serving })),
    );
    const bodies = bodiesOf('*/v1/agents/:id/configs');
    wrap();
    const box = await goalBox();
    await waitFor(() => expect(box.value).toBe(serving.goal));
    fireEvent.change(box, { target: { value: 'Mục tiêu mới' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu thành phiên bản' }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.change(within(dialog).getByRole('textbox'), { target: { value: 'Gọn hơn' } });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(bodies).toHaveLength(1), SLOW);
    const { id: _id, ...tool } = serving.tools[0];
    expect(bodies[0]).toEqual({
      goal: 'Mục tiêu mới',
      change_note: 'Gọn hơn',
      autonomy: serving.autonomy,
      checkpoints: serving.checkpoints,
      denied_actions: serving.denied_actions,
      tools: [tool],
      data_scope: serving.data_scope,
      skill_ids: serving.skill_ids,
      limits: serving.limits,
      model_by_task: serving.model_by_task,
    });
  });

  it('a 409 that is not an open trial says why', async () => {
    server.use(
      http.post('*/v1/agents/:id/test-runs', () =>
        HttpResponse.json(
          { code: 'invalid_state', detail: 'The agent is retired.', status: 409 },
          { status: 409, headers: { 'Content-Type': 'application/problem+json' } },
        ),
      ),
    );
    wrap();
    const box = await goalBox();
    await waitFor(() => expect(box.value).not.toBe(''));
    fireEvent.click(screen.getByRole('button', { name: 'Thử' }));
    expect(
      await screen.findByText('Không thử được: The agent is retired.', {}, SLOW),
    ).toBeInTheDocument();
  });

  it('keeps the order of the api, a queued run first', async () => {
    serveRuns([
      { ...runWire('run-queued', 'Mục tiêu mới', at(14, 2), 'queued'), started_at: null },
      runWire('run-old', 'Mục tiêu cũ', at(11, 15)),
    ] as ReturnType<typeof runWire>[]);
    wrap();
    const list = await screen.findByRole('navigation', { name: 'Lượt thử' });
    await waitFor(() => expect(within(list).getAllByRole('button')).toHaveLength(2), SLOW);
    expect(within(list).getAllByRole('button')[0]).toHaveTextContent('—');
  });

  it('buttons hidden without create_agent or can_manage', async () => {
    held.capabilities = new Set();
    serveRuns([runWire('run-1', 'Mục tiêu', at(14, 2))]);
    wrap();
    await screen.findByText('Kết quả của run-1', {}, SLOW);
    expect(screen.queryByRole('button', { name: 'Thử' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Lưu thành phiên bản' })).toBeNull();
  });
});

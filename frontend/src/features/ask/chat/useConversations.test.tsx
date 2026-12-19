import { act, renderHook, screen, waitFor } from '@testing-library/react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import type { ReactNode } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { ToastProvider } from '../../../design-system/Toast';
import { setDataSpace } from '../../../lib/v1/client';
import { queryClient } from '../../../lib/v1/queryClient';
import type { Conversation } from '../../../lib/v1/questions';
import { createQuestionHandlers } from '../../../mocks/questions';
import { useConversationActions, useConversations } from './useConversations';

const conversation = (n: number): Conversation => {
  const at = new Date(Date.UTC(2026, 11, 19, 0, 0, 0) - n * 60_000).toISOString();
  return {
    id: `c-${n}`,
    data_space_id: 'ds',
    api_client_id: null,
    channel: 'web',
    title: `Hội thoại ${n}`,
    workspace_id: null,
    last_question_at: at,
    created_at: at,
    updated_at: at,
    pinned_at: null,
    deleted_at: null,
    question_count: 1,
    running: false,
  } as Conversation;
};

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  setDataSpace('ds-rr');
  server.use(...createQuestionHandlers(Array.from({ length: 5 }, (_, i) => conversation(i))));
});
afterEach(() => {
  server.resetHandlers();
  queryClient.clear();
  setDataSpace(null);
});
afterAll(() => server.close());

const wrapper = ({ children }: { children: ReactNode }) => (
  <ToastProvider>{children}</ToastProvider>
);

describe('useConversations', () => {
  it('loadMore appends the next page', async () => {
    const { result } = renderHook(() => useConversations({}, { pageSize: 3 }), { wrapper });
    expect(result.current.firstLoad).toBe(true);
    await waitFor(() => expect(result.current.rows).toHaveLength(3));
    expect(result.current.firstLoad).toBe(false);
    expect(result.current.hasMore).toBe(true);
    act(() => result.current.loadMore());
    await waitFor(() => expect(result.current.rows).toHaveLength(5));
    expect(result.current.hasMore).toBe(false);
  });

  it('remove drops the row and the toast undoes it', async () => {
    const { result } = renderHook(
      () => ({ list: useConversations({}), actions: useConversationActions() }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.list.rows).toHaveLength(5));
    act(() => result.current.actions.remove('c-0'));
    await waitFor(() => expect(result.current.list.rows.map((r) => r.id)).not.toContain('c-0'));
    expect(result.current.list.rows).toHaveLength(4);

    const undo = await screen.findByRole('button', { name: 'Hoàn tác' });
    expect((await screen.findAllByText('Đã xoá')).length).toBeGreaterThan(0);
    act(() => undo.click());
    await waitFor(() => expect(result.current.list.rows.map((r) => r.id)).toContain('c-0'));
  });

  it('a refused delete keeps the row and says why in an error toast', async () => {
    server.use(
      http.delete('*/v1/conversations/:id', () =>
        HttpResponse.json(
          {
            type: 'about:blank',
            title: 'Unavailable',
            status: 503,
            code: 'service_unavailable',
            detail: 'Question cancellation is temporarily unavailable.',
          },
          { status: 503, headers: { 'Content-Type': 'application/problem+json' } },
        ),
      ),
    );
    const { result } = renderHook(
      () => ({ list: useConversations({}), actions: useConversationActions() }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.list.rows).toHaveLength(5));
    act(() => result.current.actions.remove('c-0'));
    expect(
      await screen.findByText('Không xoá được: Question cancellation is temporarily unavailable.'),
    ).toBeInTheDocument();
    expect(screen.queryByText('Đã xoá')).toBeNull();
    expect(result.current.list.rows.map((r) => r.id)).toContain('c-0');
  });

  it('a short list beside a long one keeps its own page size', async () => {
    server.use(...createQuestionHandlers(Array.from({ length: 8 }, (_, i) => conversation(i))));
    const { result } = renderHook(
      () => ({
        panel: useConversations({ pinned: false }),
        recent: useConversations({ pinned: false }, { pageSize: 5 }),
      }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.panel.rows).toHaveLength(8));
    await waitFor(() => expect(result.current.recent.rows).toHaveLength(5));
  });
});

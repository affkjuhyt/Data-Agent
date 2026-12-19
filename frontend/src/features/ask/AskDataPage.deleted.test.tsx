import { fireEvent, render, screen } from '@testing-library/react';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { setDataSpace } from '../../lib/v1/client';
import { queryClient } from '../../lib/v1/queryClient';
import type { Conversation } from '../../lib/v1/questions';
import { createQuestionHandlers } from '../../mocks/questions';
import AskDataPage from './AskDataPage';

vi.mock('../../AppStateContext', () => ({
  useAppState: () => ({
    user: { id: 'u1', name: 'Yến' },
    navigate: vi.fn(),
    routeId: 'c-gone',
    spaceScope: undefined,
  }),
}));

const at = '2026-12-19T00:00:00Z';
const deleted = {
  id: 'c-gone',
  data_space_id: 'ds',
  api_client_id: null,
  channel: 'web',
  title: 'Đã xoá nhầm',
  workspace_id: null,
  last_question_at: at,
  created_at: at,
  updated_at: at,
  pinned_at: null,
  deleted_at: at,
  question_count: 0,
  running: false,
} as Conversation;

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'bypass' }));
beforeEach(() => {
  setDataSpace('ds-rr');
  server.use(...createQuestionHandlers([deleted]));
});
afterEach(() => {
  server.resetHandlers();
  queryClient.clear();
  setDataSpace(null);
});
afterAll(() => server.close());

describe('AskDataPage on a deleted conversation', () => {
  it('says so, and Khôi phục opens the thread again', async () => {
    render(
      <ToastProvider>
        <AskDataPage />
      </ToastProvider>,
    );
    expect(await screen.findByText('Hội thoại này đã xoá')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Khôi phục' }));
    await screen.findByRole('heading', { level: 1 });
    expect(screen.queryByText('Hội thoại này đã xoá')).not.toBeInTheDocument();
  });
});

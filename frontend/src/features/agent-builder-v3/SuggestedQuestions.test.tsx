import { fireEvent, render, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { SuggestedQuestions } from './SuggestedQuestions';

// The client reads the agent's ETag before a write (client.ts If-Match).
const server = setupServer(
  http.get('*/v1/agents/ag-1', () => HttpResponse.json({}, { headers: { ETag: '"ag-1-1"' } })),
  http.patch('*/v1/agents/ag-1', () =>
    HttpResponse.json(
      {
        type: 'x',
        title: 'x',
        status: 412,
        code: 'precondition_failed',
        detail: 'Đã có người sửa.',
      },
      { status: 412, headers: { 'Content-Type': 'application/problem+json' } },
    ),
  ),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());

const editor = (saved: string[]) => (
  <ToastProvider>
    <SuggestedQuestions agentId="ag-1" saved={saved} editable />
  </ToastProvider>
);
const first = () => screen.getByRole('textbox', { name: 'Câu hỏi gợi ý 1' });

describe('SuggestedQuestions', () => {
  it('an unedited list follows the server copy', () => {
    const { rerender } = render(editor(['A']));
    rerender(editor(['B']));
    expect(first()).toHaveValue('B');
  });

  it('an edit in progress is kept when the server copy changes', () => {
    const { rerender } = render(editor(['A']));
    fireEvent.change(first(), { target: { value: 'Mine' } });
    rerender(editor(['B']));
    expect(first()).toHaveValue('Mine');
  });

  it("after a 412 the other person's list replaces the stale edit", async () => {
    const { rerender } = render(editor(['A']));
    fireEvent.change(first(), { target: { value: 'Mine' } });
    fireEvent.click(screen.getByRole('button', { name: 'Lưu câu hỏi gợi ý' }));
    expect(await screen.findByText(/Đã có người sửa\./)).toBeInTheDocument();
    rerender(editor(['Theirs']));
    expect(first()).toHaveValue('Theirs');
  });
});

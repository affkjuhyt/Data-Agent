/** "Lưu vào phiên" with a new session (AN-11): made only when Lưu is pressed, then saved into. */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { SaveToSessionDialog } from './SaveToSessionDialog';

const created: unknown[] = [];
const server = setupServer(
  http.get('*/v1/workspaces', () =>
    HttpResponse.json({
      items: [{ id: 'ws-1', title: 'Nợ xấu T9', status: 'active', created_from: 'blank' }],
      next_page_token: '',
    }),
  ),
  http.post('*/v1/workspaces', async ({ request }) => {
    const body = (await request.json()) as { title: string };
    created.push(body);
    return HttpResponse.json(
      { id: 'ws-new', title: body.title, status: 'active', created_from: 'blank' },
      { status: 201 },
    );
  }),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());

describe('SaveToSessionDialog', () => {
  it('makes the new session only on Lưu, then saves into it', async () => {
    const onSave = vi.fn(async () => undefined);
    const onSaved = vi.fn();
    render(
      <SaveToSessionDialog
        newTitle="Bảng kênh Internet 2013"
        onClose={() => {}}
        onSave={onSave}
        onSaved={onSaved}
      />,
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Phiên đích' }));
    fireEvent.click(
      await screen.findByRole('option', { name: 'Phiên mới: Bảng kênh Internet 2013' }),
    );
    expect(created).toEqual([]);
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }));
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith('ws-new', 'Bảng kênh Internet 2013'));
    expect(created).toEqual([{ title: 'Bảng kênh Internet 2013', created_from: 'blank' }]);
    expect(onSave).toHaveBeenCalledWith('ws-new');
  });
});

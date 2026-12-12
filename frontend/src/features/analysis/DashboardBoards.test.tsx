/** Boards on the Dashboard (AN-11): built by asking, kept as sessions, opened as notebooks. */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { BuildBoard, YourBoards } from './DashboardBoards';

const board = (id: string, title: string, updated: string) => ({
  id,
  title,
  status: 'active',
  created_from: 'blank',
  tile_count: 3,
  last_refreshed_at: null,
  updated_at: updated,
});
const server = setupServer(
  http.get('*/v1/workspaces', () =>
    HttpResponse.json({
      items: [
        board('ws-old', 'Nợ xấu T9', '2026-12-01T09:00:00+07:00'),
        board('ws-new', 'Kênh Internet 2013', '2026-12-12T09:00:00+07:00'),
      ],
      next_page_token: '',
    }),
  ),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());

describe('BuildBoard', () => {
  it('asks Hỏi đáp for the board described, and nothing when it is empty', () => {
    const onAsk = vi.fn();
    render(<BuildBoard onAsk={onAsk} />);
    const build = screen.getByRole('button', { name: 'Dựng bảng' });
    fireEvent.click(build);
    expect(onAsk).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText('Bảng cần dựng'), {
      target: { value: 'Doanh thu Internet theo tháng năm 2013' },
    });
    fireEvent.click(build);
    expect(onAsk).toHaveBeenCalledWith('Doanh thu Internet theo tháng năm 2013');
  });
});

describe('YourBoards', () => {
  it('lists the sessions newest first and opens one', async () => {
    const onOpen = vi.fn();
    render(<YourBoards onOpen={onOpen} />);
    const list = await screen.findByRole('region', { name: 'Bảng của bạn' });
    const items = within(list).getAllByRole('button');
    expect(items.map((b) => b.textContent)).toEqual([
      expect.stringContaining('Kênh Internet 2013'),
      expect.stringContaining('Nợ xấu T9'),
    ]);
    fireEvent.click(items[0]);
    expect(onOpen).toHaveBeenCalledWith('ws-new');
  });
});

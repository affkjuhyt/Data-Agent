/**
 * Dữ liệu landing: the six doors list what the api returns, and a row opens that record.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { queryClient } from '../../lib/v1/queryClient';
import { createHandlers } from '../../mocks/handlers';
import DataPage from './DataPage';

const navigate = vi.fn();
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId: '' }) }));
let held = new Set(['admin_data']);
vi.mock('../../components/shell/useCapabilities', () => ({ useCapabilities: () => held }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  queryClient.clear();
  server.resetHandlers(...createHandlers());
});
afterEach(() => {
  navigate.mockReset();
  held = new Set(['admin_data']);
});
afterAll(() => server.close());

const door = (name: string) => screen.getByRole('heading', { name }).closest('section')!;

describe('DataPage', () => {
  it('lists the records each door holds and opens one', async () => {
    render(<DataPage />);
    const sources = door('Nguồn');
    expect(
      await within(sources).findByRole('button', { name: /Core banking/ }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Cơ sở dữ liệu, kho dữ liệu/)).toBeNull();
    const files = door('Tải tệp');
    expect(await within(files).findByRole('button', { name: 'Tải tệp' })).toBeInTheDocument();
    expect(within(files).queryByText(/Chưa có/)).toBeNull();
    expect(
      within(door('Bộ sưu tập')).getByRole('button', { name: /Hồ sơ tín dụng/ }),
    ).toBeInTheDocument();
    expect(
      within(door('SQL')).getByRole('button', { name: /Chuẩn hoá khoản vay bán lẻ/ }),
    ).toBeInTheDocument();
    expect(
      within(door('Chỉ số')).getByRole('button', { name: /Tỷ lệ nợ xấu/ }),
    ).toBeInTheDocument();
    expect(within(door('Kỳ chốt')).getByRole('button', { name: /T10\/2026/ })).toBeInTheDocument();

    fireEvent.click(within(sources).getByRole('button', { name: /Core banking/ }));
    expect(navigate).toHaveBeenCalledWith('data', 'SOURCE', 'src-core');
    fireEvent.click(within(sources).getByRole('button', { name: 'Mở' }));
    expect(navigate).toHaveBeenCalledWith('data', 'SOURCES');
    fireEvent.click(within(door('Chỉ số')).getByRole('button', { name: /Tỷ lệ nợ xấu/ }));
    expect(navigate).toHaveBeenCalledWith('data', 'METRIC', 'metric-npl-ratio');
    fireEvent.click(within(files).getByRole('button', { name: 'Tải tệp' }));
    expect(navigate).toHaveBeenCalledWith('data', 'UPLOAD');
  });

  it('offers one next step when the space has no source and no upload', async () => {
    server.use(
      http.get('*/v1/sources', () => HttpResponse.json({ items: [], next_page_token: '' })),
    );
    render(<DataPage />);

    const empty = (
      await screen.findByRole('heading', { name: 'Chưa có dữ liệu trong Data Space này' })
    ).parentElement!;
    expect(
      within(empty).getByText(
        'Nối một kho, tải một tệp CSV hoặc Excel, hoặc tạo bộ sưu tập cho văn bản.',
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Dữ liệu' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Nguồn' })).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Tải tệp' })).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Bộ sưu tập' })).toBeNull();
    expect(screen.queryByRole('heading', { name: 'SQL' })).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Chỉ số' })).toBeNull();
    expect(screen.queryByRole('heading', { name: 'Kỳ chốt' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Mở' })).toBeNull();

    fireEvent.click(within(empty).getByRole('button', { name: 'Kết nối nguồn' }));
    expect(navigate).toHaveBeenCalledWith('data', 'SOURCES');
    fireEvent.click(within(empty).getByRole('button', { name: 'Tải tệp' }));
    expect(navigate).toHaveBeenCalledWith('data', 'UPLOAD');
  });

  it('names the action on an empty door when another door already has rows', async () => {
    server.use(
      http.get('*/v1/sources', () => HttpResponse.json({ items: [], next_page_token: '' })),
      http.get('*/v1/uploads', () =>
        HttpResponse.json({
          items: [
            {
              id: 'up-1',
              file_name: 'no-xau.xlsx',
              size_bytes: 1200,
              status: 'uploaded',
              target_dataset_id: null,
              created_at: '2026-12-01T00:00:00Z',
            },
          ],
          next_page_token: '',
        }),
      ),
    );
    render(<DataPage />);

    const sources = door('Nguồn');
    const connect = await within(sources).findByRole('button', { name: 'Kết nối nguồn' });
    expect(within(sources).queryByText(/Chưa có/)).toBeNull();
    expect(
      await within(door('Tải tệp')).findByRole('button', { name: /no-xau.xlsx/ }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('heading', { name: 'Chưa có dữ liệu trong Data Space này' }),
    ).toBeNull();

    fireEvent.click(connect);
    expect(navigate).toHaveBeenCalledWith('data', 'SOURCES');
  });

  it('offers no source door to someone without admin_data, and does not ask for sources', async () => {
    // GET /v1/sources is admin_data's: a member without it got a 403 door and a CTA to a list
    // that refuses them.
    held = new Set(['ask', 'upload']);
    let asked = false;
    server.use(
      http.get('*/v1/sources', () => {
        asked = true;
        return HttpResponse.json({ type: 'about:blank', status: 403 }, { status: 403 });
      }),
    );
    render(<DataPage />);

    expect(await screen.findByRole('heading', { name: 'Tải tệp' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Nguồn' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Kết nối nguồn' })).toBeNull();
    expect(asked).toBe(false);
  });
});

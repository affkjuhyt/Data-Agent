/**
 * Dữ liệu landing: the six doors list what the api returns, and a row opens that record.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { createHandlers } from '../../mocks/handlers';
import DataPage from './DataPage';

const navigate = vi.fn();
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId: '' }) }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.resetHandlers(...createHandlers()));
afterEach(() => navigate.mockReset());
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
    expect(within(door('Tải tệp')).getByText('Chưa có tệp nào.')).toBeInTheDocument();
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
  });
});

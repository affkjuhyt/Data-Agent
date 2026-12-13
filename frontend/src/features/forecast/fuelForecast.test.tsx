/**
 * P15 sổ dự báo giá xăng dầu against the v1 mock: the ledger keeps its missed periods and scores
 * calibration over the model's fixed N whatever window is shown.
 */
import type { ReactElement } from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { getForecastLedger } from '../../lib/v1/forecast';
import { createForecastHandlers, depositMetricsListHandler } from '../../mocks/forecast';
import ForecastLedgerPage, { calibrationStats } from './ForecastLedgerPage';
import { ledgerChartRows } from './FuelCharts';
import { hasInterval } from './fuelParts';

const navigate = vi.fn();
let routeId = '';
vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate, routeId }) }));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  routeId = '';
  server.resetHandlers(depositMetricsListHandler(), ...createForecastHandlers());
});
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

const show = (page: ReactElement) => render(<ToastProvider>{page}</ToastProvider>);

// The id the api's resources give a ledger: its model and product.
const E5_LEDGER = 'ledger~fm-deposit-retail~xang';

describe('fuel forecast shapes', () => {
  it('accepts only nested, finite intervals', () => {
    const ok = { lo95: 1, lo80: 2, median: 3, hi80: 4, hi95: 5 };
    expect(hasInterval(ok)).toBe(true);
    expect(hasInterval({ ...ok, hi95: Number.NaN })).toBe(false);
    expect(hasInterval({ ...ok, lo80: 0.5, lo95: 1 })).toBe(false);
  });

  it('reads the ledger chart oldest first', async () => {
    const l = await getForecastLedger(E5_LEDGER);
    const rows = ledgerChartRows(l.rows);
    expect(rows[0].label).toBe('19/02');
    expect(rows[rows.length - 1].label).toBe('02/07');
    expect(rows.filter((r) => r.missed).map((r) => r.label)).toEqual(['09/04', '11/06']);
  });
});

describe('ForecastLedgerPage', () => {
  beforeEach(() => {
    routeId = E5_LEDGER;
  });

  it('scores calibration over the fixed N and keeps the missed periods', async () => {
    show(<ForecastLedgerPage />);
    expect(await screen.findByText(/Sổ dự báo · Số dư huy động bán lẻ · xang/)).toBeInTheDocument();
    expect(screen.getByText('16/20 kỳ trong khoảng')).toBeInTheDocument();
    expect(screen.getByText('19/20 kỳ trong khoảng')).toBeInTheDocument();
    expect(screen.getByText('134 nghìn tỷ đồng')).toBeInTheDocument();
    expect(screen.getByText('−38%')).toBeInTheDocument();
    expect(screen.getByText('N = 20 kỳ · cố định theo mô hình')).toBeInTheDocument();
    // The period menu, not the table's sortable "Kỳ" header (a button too since 9957e802): only
    // the menu's trigger carries aria-expanded.
    expect(screen.getByRole('button', { name: 'Kỳ', expanded: false }).textContent).toContain(
      'Kỳ: 20 kỳ gần nhất · 19/02 – 02/07/2026',
    );

    const table = screen.getByRole('table', { name: 'Sổ dự báo · mới nhất trước' });
    expect(within(table).getAllByRole('row')).toHaveLength(21);

    fireEvent.click(screen.getByRole('checkbox', { name: 'Chỉ kỳ trượt' }));
    const missed = within(screen.getByRole('table', { name: 'Sổ dự báo · mới nhất trước' }));
    expect(missed.getAllByRole('row')).toHaveLength(3);
    expect(missed.getByText('EB-0031')).toBeInTheDocument();
    expect(missed.getByText('fund')).toBeInTheDocument();
    expect(missed.getByText('Không / Không')).toBeInTheDocument();
  });

  it('shows a shorter window without changing the calibration', async () => {
    routeId = E5_LEDGER;
    show(<ForecastLedgerPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Kỳ', expanded: false }));
    fireEvent.click(screen.getByRole('menuitem', { name: '10 kỳ gần nhất' }));
    await waitFor(() =>
      expect(
        within(screen.getByRole('table', { name: 'Sổ dự báo · mới nhất trước' })).getAllByRole(
          'row',
        ),
      ).toHaveLength(11),
    );
    expect(screen.getByText('16/20 kỳ trong khoảng')).toBeInTheDocument();
  });

  it('switches fuel from the menu', async () => {
    show(<ForecastLedgerPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Chuỗi' }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Số dư huy động bán lẻ · mazut' }));
    expect(navigate).toHaveBeenCalledWith(
      'analysis',
      'FORECAST_LEDGER',
      'ledger~fm-deposit-retail~mazut',
    );
  });

  it('says when the model is no better than the naive forecast', async () => {
    const l = await getForecastLedger(E5_LEDGER);
    const stats = calibrationStats({
      ...l,
      calibration: { ...l.calibration, crps_vs_naive: 0.05 },
    });
    expect(stats[3]).toMatchObject({ value: '+5%', tone: 'error' });
  });
});

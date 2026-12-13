/**
 * Theo dõi against the v1 mock: the list with its filters and pausing, creating a monitor on a
 * published metric, and one alert.
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { listAlerts } from '../../lib/v1/alerts';
import { listMonitors } from '../../lib/v1/monitors';
import { useV1 } from '../../lib/v1/useV1';
import { createHandlers } from '../../mocks/handlers';
import AlertPage from './AlertPage';
import WatchCreatePage from './WatchCreatePage';
import WatchListPage from './WatchListPage';
import { whenText } from './whenText';

const navigate = vi.fn();
let routeId = '';
vi.mock('../../AppStateContext', () => ({
  useAppState: () => ({ navigate, routeId, dataSpace: { id: 'ds-rr', name: 'Rủi ro tín dụng' } }),
}));

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  routeId = '';
  server.resetHandlers(...createHandlers());
});
afterEach(() => navigate.mockReset());
afterAll(() => server.close());

const wrap = (ui: React.ReactNode) => render(<ToastProvider>{ui}</ToastProvider>);

describe('WatchListPage', () => {
  it('lists the monitors, filters them, and pauses one', async () => {
    wrap(<WatchListPage />);
    expect(
      await screen.findByText(/^14 theo dõi trong Rủi ro tín dụng · 3 đang cảnh báo/),
    ).toBeInTheDocument();
    expect(screen.getAllByRole('row')).toHaveLength(15);

    fireEvent.click(screen.getByRole('checkbox', { name: 'Đang cảnh báo' }));
    expect(screen.getAllByRole('row')).toHaveLength(4);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Tôi' }));
    expect(screen.getAllByRole('row')).toHaveLength(2);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Đang cảnh báo' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Tôi' }));

    fireEvent.change(screen.getByRole('textbox', { name: 'Tìm theo dõi' }), {
      target: { value: 'tỷ lệ thu hồi' },
    });
    const row = screen.getByRole('row', { name: /Tỷ lệ thu hồi nợ/ });
    fireEvent.click(within(row).getByRole('button', { name: /Thao tác với/ }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Tạm dừng' }));
    expect(await screen.findByText('Đã tạm dừng Tỷ lệ thu hồi nợ')).toBeInTheDocument();
    expect(
      await within(screen.getByRole('row', { name: /Tỷ lệ thu hồi nợ/ })).findByText('Tạm dừng'),
    ).toBeInTheDocument();
  });

  it('opens the latest alert of a monitor', async () => {
    wrap(<WatchListPage />);
    const row = await screen.findByRole('row', { name: /Nợ xấu bán lẻ · DH Bắc Bộ/ });
    fireEvent.click(within(row).getByRole('button', { name: /Thao tác với/ }));
    fireEvent.click(screen.getByRole('menuitem', { name: 'Mở cảnh báo gần nhất' }));
    expect(navigate).toHaveBeenCalledWith('analysis', 'ALERTS', 'alert-npl-north');
  });
});

describe('WatchCreatePage', () => {
  it('watches the metric it was opened from (Theo dõi on a metric page)', async () => {
    const metric = (id: string, code: string) => ({
      id,
      code,
      display_name: code,
      certified: true,
    });
    server.use(
      http.get('*/v1/metrics', () =>
        HttpResponse.json({
          items: [metric('metric-npl-ratio', 'NPL_RATIO'), metric('metric-casa', 'CASA_RATIO')],
          next_page_token: '',
        }),
      ),
    );
    routeId = 'metric-casa';
    wrap(<WatchCreatePage />);
    expect(await screen.findByRole('button', { name: 'Chỉ số' })).toHaveTextContent('CASA_RATIO');
  });

  it('creates a monitor on a published metric with the rule in A3 words', async () => {
    let sent: Record<string, unknown> | undefined;
    server.use(
      http.post('*/v1/monitors', async ({ request }) => {
        sent = (await request.clone().json()) as Record<string, unknown>;
        return undefined;
      }),
    );
    wrap(<WatchCreatePage />);
    expect(await screen.findByRole('button', { name: 'Chỉ số' })).toHaveTextContent('NPL_RATIO');
    // The splits are the dimensions of the metric's current version, named; the worker reads the
    // split as a dimension code.
    fireEvent.click(await screen.findByRole('button', { name: 'Tách theo' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Vùng' }));
    expect(screen.queryByRole('radio', { name: 'Dự báo' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Tạo theo dõi' }));
    expect(await screen.findByText('Đã tạo theo dõi NPL_RATIO')).toBeInTheDocument();
    expect(navigate).toHaveBeenCalledWith('analysis', 'WATCH');
    expect(sent).toMatchObject({
      metric_id: 'metric-npl-ratio',
      scope_filter: { split: 'vung' },
      rule_kind: 'threshold',
      rule: { direction: 'above', value: 2 },
      notify_mode: 'with_analysis',
      recipients: [
        {
          principal_type: 'user',
          principal_id: '01920000-0000-7000-8000-00000000a5c1',
          channels: ['teams', 'email'],
        },
      ],
    });
  });
});

describe('AlertPage', () => {
  it('opens the newest open alert from the rail, with its cause, and investigates it', async () => {
    wrap(<AlertPage />);
    expect(
      await screen.findByRole('heading', { level: 1, name: /Nợ xấu bán lẻ DH Bắc Bộ vượt 2,0%/ }),
    ).toBeInTheDocument();
    expect(screen.getByText('Đang cảnh báo')).toBeInTheDocument();
    expect(
      screen.getByRole('row', { name: /Tiêu dùng không TSBĐ · CN Hải Phòng \+0,24/ }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Xem [\d.]+ bản ghi/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Xem truy vấn' }));
    expect(screen.getByText(/FROM mart.npl_daily/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Mở điều tra' }));
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith('analysis', 'SESSIONS', 'ws-alert-alert-npl-north'),
    );
  });

  it('closes as a false alarm with the reason the agent learns from, then reopens', async () => {
    routeId = 'alert-npl-north';
    let sent: Record<string, unknown> | undefined;
    server.use(
      http.post('*/v1/alerts/:action', async ({ request }) => {
        sent = (await request.clone().json()) as Record<string, unknown>;
        return undefined;
      }),
    );
    wrap(<AlertPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Đóng do báo nhầm' }));
    const dialog = screen.getByRole('alertdialog', { name: 'Đóng #A-2291 do báo nhầm?' });
    // A false alarm needs its reason (BR-124): the agent learns from it.
    fireEvent.click(within(dialog).getByRole('button', { name: 'Đóng cảnh báo' }));
    expect(
      await within(dialog).findByText('Ghi vì sao đây là báo nhầm; agent học từ ghi chú này.'),
    ).toBeInTheDocument();
    fireEvent.change(within(dialog).getByLabelText('Lý do (bắt buộc)'), {
      target: { value: '19 khoản tái cơ cấu đã được điều chỉnh, số thật dưới ngưỡng.' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Đóng cảnh báo' }));
    expect(await screen.findByText(/Đã đóng/)).toBeInTheDocument();
    expect(sent).toEqual({
      close_note: '19 khoản tái cơ cấu đã được điều chỉnh, số thật dưới ngưỡng.',
      kind: 'false_positive',
    });
    fireEvent.click(screen.getByRole('button', { name: 'Mở lại' }));
    const reopen = screen.getByRole('alertdialog', { name: 'Mở lại #A-2291?' });
    fireEvent.click(within(reopen).getByRole('button', { name: 'Mở lại' }));
    expect(await within(reopen).findByText('Ghi vì sao mở lại.')).toBeInTheDocument();
    fireEvent.change(within(reopen).getByLabelText('Lý do (bắt buộc)'), {
      target: { value: 'Sổ cái điều chỉnh lại, số vượt ngưỡng trở lại.' },
    });
    fireEvent.click(within(reopen).getByRole('button', { name: 'Mở lại' }));
    expect(await screen.findByText('Đang cảnh báo')).toBeInTheDocument();
  });

  it('names the monitor from the monitor list and leaves out what AlertView does not carry', async () => {
    routeId = 'alert-wire';
    server.use(
      http.get('*/v1/alerts', () =>
        HttpResponse.json({
          items: [
            {
              id: 'alert-wire',
              monitor_id: 'mon-npl-north',
              kind: 'threshold',
              status: 'open',
              summary: 'Nợ xấu vượt ngưỡng\nDo khoản tái cơ cấu\nXem lại phân loại',
              fired_at: new Date().toISOString(),
              occurrences: 1,
              value: '2.1',
              threshold_value: '2.0',
              period_label: null,
              assigned_to: null,
              close_note: null,
              closed_at: null,
              dedup_key: 'k',
              skill_run_id: null,
              created_at: new Date().toISOString(),
              updated_at: new Date().toISOString(),
            },
          ],
          next_page_token: '',
        }),
      ),
    );
    wrap(<AlertPage />);
    expect(await screen.findByText(/theo dõi “Nợ xấu bán lẻ · DH Bắc Bộ”/)).toBeInTheDocument();
    expect(screen.queryByText(/đã gửi/)).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Hoạt động' })).not.toBeInTheDocument();
  });

  it('hands the alert to someone else', async () => {
    routeId = 'alert-npl-north';
    wrap(<AlertPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Giao cho người khác' }));
    const dialog = screen.getByRole('alertdialog', { name: 'Giao #A-2291 cho người khác' });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Người nhận' }));
    const option = (await screen.findAllByRole('option'))[0];
    const name = option.textContent ?? '';
    fireEvent.click(option);
    fireEvent.click(within(dialog).getByRole('button', { name: 'Giao' }));
    expect(await screen.findByText(`Đã giao #A-2291 cho ${name}`)).toBeInTheDocument();
  });
});

/** What another screen shows from the alert and monitor lists, read through the shared cache. */
function ListsProbe() {
  const monitors = useV1(['listMonitors'], listMonitors);
  const alerts = useV1(['listAlerts', 'unresolved', 'probe'], () => listAlerts('unresolved'));
  const monitor = monitors.data?.items.find((m) => m.id === 'mon-npl-north');
  const open = alerts.data?.items.some((a) => a.id === 'alert-npl-north');
  return (
    <p data-testid="lists">
      {monitor ? `monitor ${monitor.state}` : '…'} · {open === undefined ? '…' : `open ${open}`}
    </p>
  );
}

describe('AlertPage keeps the lists in step', () => {
  it('a closed alert leaves the unresolved list; a paused monitor reads paused', async () => {
    routeId = 'alert-npl-north';
    wrap(
      <>
        <AlertPage />
        <ListsProbe />
      </>,
    );
    await waitFor(() =>
      expect(screen.getByTestId('lists')).toHaveTextContent('monitor alerting · open true'),
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Tạm dừng theo dõi' }));
    await waitFor(() => expect(screen.getByTestId('lists')).toHaveTextContent('monitor muted'));
    fireEvent.click(screen.getByRole('button', { name: 'Đóng do báo nhầm' }));
    const dialog = screen.getByRole('alertdialog', { name: 'Đóng #A-2291 do báo nhầm?' });
    fireEvent.change(within(dialog).getByLabelText('Lý do (bắt buộc)'), {
      target: { value: 'Số thật dưới ngưỡng.' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Đóng cảnh báo' }));
    await waitFor(() => expect(screen.getByTestId('lists')).toHaveTextContent('open false'));
  });

  it('stays on the alert it opened from the rail after closing it', async () => {
    // Opened with no id it shows the newest unresolved alert; closing that one refreshes the
    // list, whose first item is then another alert. The page must not swap under the toast.
    routeId = '';
    wrap(<AlertPage />);
    const title = (await screen.findByRole('heading', { level: 1 })).textContent;
    fireEvent.click(screen.getByRole('button', { name: 'Đóng do báo nhầm' }));
    const dialog = await screen.findByRole('alertdialog');
    fireEvent.change(within(dialog).getByLabelText('Lý do (bắt buộc)'), {
      target: { value: 'Số thật dưới ngưỡng.' },
    });
    fireEvent.click(within(dialog).getByRole('button', { name: 'Đóng cảnh báo' }));
    expect(await screen.findByText('Đã đóng · báo nhầm')).toBeInTheDocument();
    // The heading carries the status badge, which changed; the alert's own words did not.
    const words = (title ?? '').replace('Đang cảnh báo', '');
    expect(words).not.toBe('');
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(words);
  });

  it('says the unresolved list failed instead of drawing nothing', async () => {
    server.use(
      http.get('*/v1/alerts', () =>
        HttpResponse.json({ code: 'internal', title: 'Lỗi máy chủ' }, { status: 500 }),
      ),
    );
    wrap(<AlertPage />);
    expect(await screen.findByText(/Không tải được cảnh báo/)).toBeInTheDocument();
  });
});

describe('whenText', () => {
  it('writes today, yesterday and older moments the way the lists do', () => {
    const now = new Date(2026, 9, 11, 12, 0);
    expect(whenText(new Date(2026, 9, 11, 7, 15).toISOString(), now)).toBe('07:15 hôm nay');
    expect(whenText(new Date(2026, 9, 10, 18, 0).toISOString(), now)).toBe('hôm qua 18:00');
    expect(whenText(new Date(2026, 9, 3, 9, 0).toISOString(), now)).toBe('03/10');
  });
});

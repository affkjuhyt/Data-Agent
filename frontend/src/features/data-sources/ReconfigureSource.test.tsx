/** /data/connect/<connection>?nguon=<source>: steps 4–5 on a source in use, and its menu entry. */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import type { ReactNode } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import { ToastProvider } from '../../design-system/Toast';
import { createHandlers } from '../../mocks/handlers';
import ConnectPage from './ConnectPage';
import SourcesPage from './SourcesPage';

const app = vi.hoisted(() => ({
  navigate: vi.fn(),
  routeId: 'conn-core' as string | undefined,
  searchStr: '?nguon=src-shop',
}));
vi.mock('../../AppStateContext', () => ({ useAppState: () => app }));

const SPACE = 'ds-rui-ro-tin-dung';
const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => server.use(...createHandlers()));
afterEach(() => {
  server.resetHandlers();
  app.navigate.mockReset();
});
afterAll(() => server.close());

const show = (page: ReactNode) => render(<ToastProvider>{page}</ToastProvider>);
const page = (items: object[]) => HttpResponse.json({ items, next_page_token: '' });

it('opens on the current choice, and asks before it drops a table', async () => {
  const written: string[] = [];
  const dataset = (id: string, schema_name: string, table_name: string, enabled: boolean) => ({
    id,
    schema_name,
    table_name,
    enabled,
    data_space_id: SPACE,
    source_id: 'src-shop',
    steward_id: 'user-0',
    row_estimate: 4,
  });
  server.use(
    http.get('*/v1/sources/:id', () =>
      HttpResponse.json({
        id: 'src-shop',
        name: 'Shop',
        mode: 'ingest',
        status: 'active',
        data_space_id: SPACE,
        scan_schemas: ['shop'],
        scan_cron: '0 2 * * *',
        profile_cron: '15 4 * * *',
      }),
    ),
    http.get('*/v1/datasets', ({ request }) =>
      page(
        request.headers.get('X-Data-Space') === SPACE || !request.headers.get('X-Data-Space')
          ? [
              dataset('orders', 'shop', 'orders', true),
              dataset('customers', 'shop', 'customers', true),
              dataset('copy', 'ws_dsruirotindung', 'ingest_orders', true),
            ]
          : [],
      ),
    ),
    http.get('*/v1/datasets/:id', ({ params }) =>
      HttpResponse.json({ id: params.id, columns: [] }),
    ),
    http.get('*/v1/jobs', ({ request }) =>
      page(
        request.headers.get('X-Data-Space') === SPACE
          ? [
              {
                id: 'j1',
                source_object: 'shop.orders',
                target_dataset_id: 'copy',
                mode: 'full',
                status: 'active',
                schedule_cron: '5 5 * * *',
                freshness_sla: 'PT4H',
                on_schema_change: 'pause_and_ask',
                last_run: { status: 'succeeded' },
              },
            ]
          : [],
      ),
    ),
    http.post('*/v1/jobs/:action', ({ params }) => {
      written.push(String(params.action));
      return HttpResponse.json({});
    }),
    http.patch('*/v1/datasets/:id', async ({ params, request }) => {
      written.push(`${params.id} ${JSON.stringify(await request.json())}`);
      return HttpResponse.json({});
    }),
  );
  show(<ConnectPage />);
  const orders = await screen.findByRole('checkbox', { name: /shop\.orders/ });
  expect(orders).toBeChecked();
  expect(screen.getAllByRole('checkbox')).toHaveLength(2);

  fireEvent.click(screen.getByRole('button', { name: 'Gán Data Space' }));
  // A schedule outside the usual options shows as it is.
  expect(await screen.findByRole('button', { name: 'Lịch nạp' })).toHaveTextContent('5 5 * * *');
  expect(screen.getByText('Chưa có gì thay đổi.')).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'Quay lại' }));
  fireEvent.click(screen.getByRole('checkbox', { name: /shop\.orders/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Gán Data Space' }));
  const save = screen.getByRole('button', { name: 'Lưu thay đổi' });
  await waitFor(() => expect(save).not.toHaveAttribute('aria-disabled', 'true'));
  fireEvent.click(save);
  const ask = await screen.findByRole('alertdialog');
  expect(within(ask).getByText('shop.orders ở Rủi ro tín dụng')).toBeInTheDocument();
  expect(written).toEqual([]);
  fireEvent.click(within(ask).getByRole('button', { name: 'Bỏ và lưu' }));
  await waitFor(() => expect(app.navigate).toHaveBeenCalledWith('data', 'SOURCE', 'src-shop'));
  expect(written).toEqual(['j1:pause', 'copy {"enabled":false}', 'orders {"enabled":false}']);
});

it('is offered only on a source through a connection that is in use', async () => {
  const source = (name: string, over: object) => ({
    id: `src-${name}`,
    name,
    kind: 'mysql',
    mode: 'ingest',
    status: 'active',
    connection_id: 'conn-core',
    data_space_id: SPACE,
    ...over,
  });
  server.use(
    http.get('*/v1/sources', () =>
      page([
        source('Shop', {}),
        source('Dừng', { status: 'paused' }),
        source('Tệp', { kind: 'csv', connection_id: null }),
      ]),
    ),
  );
  show(<SourcesPage />);
  const entry = 'Chọn lại bảng và Data Space';
  const open = async (name: string) =>
    fireEvent.click(
      await screen.findByRole('button', { name: new RegExp(`(Thao tác|Menu).*${name}`) }),
    );
  for (const name of ['Dừng', 'Tệp']) {
    await open(name);
    await screen.findByRole('menuitem', { name: 'Sửa thiết lập' });
    expect(screen.queryByRole('menuitem', { name: entry })).toBeNull();
    fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull());
  }
  await open('Shop');
  fireEvent.click(await screen.findByRole('menuitem', { name: entry }));
  expect(app.navigate).toHaveBeenCalledWith('data', 'CONNECT', 'conn-core', {
    query: { nguon: 'src-Shop' },
  });
});

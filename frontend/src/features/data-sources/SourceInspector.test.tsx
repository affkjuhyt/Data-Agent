/**
 * The source inspector beside the list: picking another source must not draw the first
 * source's tables under the second one's header while the second one's tables load.
 */
import { render, screen } from '@testing-library/react';
import { delay, http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import type { SourceRow } from '../../lib/v1/sources';
import { SourceInspector } from './SourceInspector';

vi.mock('../../AppStateContext', () => ({ useAppState: () => ({ navigate: vi.fn() }) }));

const at = '2026-10-12T08:00:00Z';
const wire = (id: string, name: string) => ({
  id,
  data_space_id: 'ds-1',
  name,
  kind: 'postgresql',
  mode: 'federated',
  status: 'active',
  status_reason: null,
  host: 'db',
  port: 5432,
  database_name: 'dw',
  conn_options: {},
  scan_schemas: [],
  created_at: at,
  updated_at: at,
});
const row = (id: string, name: string) =>
  ({
    ...wire(id, name),
    connector: 'postgresql',
    connector_label: 'PostgreSQL',
    endpoint: 'db:5432/dw',
    refresh_text: null,
    status_label: 'Đang hoạt động',
    schema_drift: false,
    drift_id: null,
    lag_seconds: null,
    held_records: null,
    data_spaces: [],
    last_test: null,
    last_refreshed_at: null,
  }) as unknown as SourceRow;

const empty = () => HttpResponse.json({ items: [], next_page_token: '' });
const server = setupServer(
  http.get('*/v1/sources/:id', async ({ params }) => {
    // B answers late, as a slow source would.
    if (params.id === 'b') await delay(300);
    return HttpResponse.json(wire(String(params.id), params.id === 'a' ? 'Kho A' : 'Kho B'));
  }),
  http.get('*/v1/datasets', ({ request }) => {
    const source = new URL(request.url).searchParams.get('source_id');
    return HttpResponse.json({
      items: [
        {
          id: `d-${source}`,
          data_space_id: 'ds-1',
          source_id: source,
          origin: 'source',
          schema_name: 'public',
          table_name: source === 'a' ? 'bang_cua_a' : 'bang_cua_b',
          display_name: null,
          description: null,
          row_estimate: 1,
        },
      ],
      next_page_token: '',
    });
  }),
  // A table row reads its columns' profile; none here.
  http.get('*/v1/datasets/:id', () => HttpResponse.json({ columns: [] })),
  http.get('*/v1/data-spaces', empty),
  http.get('*/v1/schema-drifts', empty),
  http.get('*/v1/jobs', empty),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('SourceInspector', () => {
  it('never draws one source’s tables under another source’s header', async () => {
    const view = render(
      <SourceInspector
        source={row('a', 'Kho A')}
        onCheck={() => {}}
        checking={false}
        onClose={() => {}}
      />,
    );
    expect(await screen.findByText('public.bang_cua_a')).toBeInTheDocument();
    view.rerender(
      <SourceInspector
        source={row('b', 'Kho B')}
        onCheck={() => {}}
        checking={false}
        onClose={() => {}}
      />,
    );
    expect(screen.getByRole('heading', { name: 'Kho B' })).toBeInTheDocument();
    expect(screen.queryByText('public.bang_cua_a')).toBeNull();
    expect(await screen.findByText('public.bang_cua_b')).toBeInTheDocument();
  });
});

import { http, HttpResponse } from 'msw';
import type { ConnectionCreate, ConnectionPatch } from '../lib/v1/connections';
import type { components } from '../lib/v1/schema';

type Wire = components['schemas']['ConnectionDetail'];

const problem = (status: number, code: string, detail: string, field?: string) =>
  HttpResponse.json(
    {
      type: `https://docs.dataagent/errors/${code}`,
      title: code,
      status,
      code,
      detail,
      errors: field ? [{ field, code, message: detail }] : [],
    },
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  );

const connection = (over: Partial<Wire>): Wire => ({
  id: 'conn-core',
  data_space_id: 'ds-rui-ro-tin-dung',
  shared: false,
  name: 'Core banking',
  kind: 'postgresql',
  host: 'core-db.noibo',
  port: 5432,
  database_name: 'core',
  config: { sslmode: 'verify-full' },
  has_credentials: true,
  status: 'ok',
  status_reason: null,
  last_checked_at: '2026-10-08T08:00:00+07:00',
  db_version: 'PostgreSQL 16.4',
  last_test: PASSES,
  source_count: 1,
  sources: [{ id: 'src-core', name: 'Core banking', status: 'active' }],
  created_by: null,
  created_at: '2026-09-01T09:00:00+07:00',
  updated_at: '2026-10-01T09:00:00+07:00',
  ...over,
});

const PASSES = {
  checks: [{ key: 'login', title: 'Kết nối và đăng nhập', ok: true, detail: 'Đăng nhập được.' }],
  fix: null,
  latency_ms: 5,
};
const WRITES = {
  checks: [
    ...PASSES.checks,
    {
      key: 'read_only',
      title: 'Không có quyền ghi',
      ok: false,
      detail: 'agent_ro có quyền INSERT, UPDATE trên CARD.CARD_LIMITS',
    },
  ],
  fix: {
    reason: 'Tài khoản kết nối phải chỉ đọc: thu hồi quyền ghi rồi kiểm tra lại.',
    sql: 'REVOKE INSERT, UPDATE ON CARD.CARD_LIMITS FROM agent_ro;',
  },
  latency_ms: 5,
};
const SCHEMAS: Record<string, { name: string; tables: number }[] | undefined> = {
  postgresql: [
    { name: 'dbo', tables: 5 },
    { name: 'sales-2024', tables: 1 },
    { name: 'sales', tables: 2 },
  ],
  sqlserver: [{ name: 'dbo', tables: 5 }],
};

const connectionsFixture = (): Wire[] => [
  connection({}),
  connection({
    id: 'conn-card',
    name: 'Kho thẻ',
    kind: 'mysql',
    host: 'card-db.noibo',
    port: 3306,
    database_name: 'cards',
    status: 'failed',
    status_reason: 'Sai tài khoản hoặc mật khẩu.',
    source_count: 0,
    sources: [],
  }),
  connection({
    id: 'conn-shared',
    data_space_id: 'ds-khac',
    shared: true,
    name: 'Kho tập đoàn',
    host: 'edw.noibo',
    source_count: 2,
    sources: [],
  }),
];

/** The rules of the api a screen leans on: a moved address needs the account, one in use stays. */
export function createConnectionsHandlers() {
  let connections = connectionsFixture();
  const find = (id: unknown) => connections.find((c) => c.id === id);
  const missing = () => problem(404, 'not_found', 'Connection not found.');
  // As the worker: the result is there at the first read after the test was asked for. The card
  // database's account may write until it is tested a second time.
  const writers = new Set<string>();
  const settle = (c: Wire) => {
    const refused = c.id.startsWith('conn-new') && c.host === 'card-db.noibo' && !writers.has(c.id);
    if (refused) writers.add(c.id);
    Object.assign(c, {
      status: refused ? 'failed' : 'ok',
      status_reason: refused ? 'Tài khoản nguồn có quyền ghi.' : null,
      last_checked_at: new Date().toISOString(),
      last_test: refused ? WRITES : { ...PASSES, schemas: SCHEMAS[c.kind] },
    });
  };

  return [
    http.get('*/v1/connections', () =>
      HttpResponse.json({ items: connections, next_page_token: '' }),
    ),
    http.post('*/v1/connections', async ({ request }) => {
      const { credentials, sslmode, ...body } = (await request.json()) as ConnectionCreate;
      if (connections.some((c) => c.name === body.name))
        return problem(409, 'conflict', 'The name is taken.');
      const made = connection({
        ...body,
        id: `conn-new-${connections.length}`,
        config: { sslmode },
        has_credentials: Boolean(credentials),
        status: 'untested',
        last_checked_at: null,
        last_test: null,
        source_count: 0,
        sources: [],
      });
      connections = [made, ...connections];
      return HttpResponse.json(made, { status: 201 });
    }),
    http.get('*/v1/connections/:id', ({ params }) => {
      const found = find(params.id);
      if (!found) return missing();
      if (found.status === 'testing') settle(found);
      return HttpResponse.json(found, { headers: { ETag: `"${found.updated_at}"` } });
    }),
    http.patch('*/v1/connections/:id', async ({ params, request }) => {
      const found = find(params.id);
      if (!found) return missing();
      if (request.headers.get('If-Match') !== `"${found.updated_at}"`)
        return problem(412, 'precondition_failed', 'The connection changed.');
      const { credentials, sslmode, ...body } = (await request.json()) as ConnectionPatch;
      const moved =
        (body.host !== undefined && body.host !== found.host) ||
        (body.port !== undefined && body.port !== found.port);
      if (moved && found.has_credentials && !credentials)
        return problem(
          422,
          'validation_failed',
          'Another host or port needs the account.',
          'credentials',
        );
      const endpoint = moved || sslmode || credentials || body.database_name !== undefined;
      Object.assign(
        found,
        body,
        sslmode && { config: { sslmode } },
        endpoint && { status: 'testing' },
      );
      return HttpResponse.json(found);
    }),
    http.delete('*/v1/connections/:id', ({ params }) => {
      const found = find(params.id);
      if (!found) return missing();
      if (found.source_count > 0) return problem(409, 'invalid_state', 'In use.', 'sources');
      connections = connections.filter((c) => c !== found);
      return new HttpResponse(null, { status: 204 });
    }),
    http.post('*/v1/connections/:action', ({ params }) => {
      const found = find(String(params.action).replace(/:test$/, ''));
      if (!found) return missing();
      found.status = 'testing';
      return HttpResponse.json(
        { id: found.id, status: 'testing', poll_after_ms: 1 },
        { status: 202 },
      );
    }),
  ];
}

import { api, ok, V1Error, type Page } from './client';
import { allPages } from './dataPrep';
import { personNames } from './me';
import type { components } from './schema';
import {
  CONNECTOR_LABEL,
  endpointOf,
  sleep,
  type ConnectionCheck,
  type SourceLastTest,
  type SslMode,
} from './sources';

type Wire = components['schemas']['ConnectionView'];
type DetailWire = components['schemas']['ConnectionDetail'];
export type ConnectionPatch = components['schemas']['ConnectionPatch'];
export type ConnectionCreate = components['schemas']['ConnectionCreate'];

/** GET /v1/connections as the list shows it; `config` narrowed to the one option the four kinds have. */
export interface ConnectionRow extends Omit<Wire, 'config' | 'last_test'> {
  config: { sslmode?: SslMode };
  last_test: (SourceLastTest & { checks: ConnectionCheck[] }) | null;
  kind_label: string;
  endpoint: string;
  created_by_name: string;
}

export interface ConnectionDetail extends ConnectionRow {
  sources: DetailWire['sources'];
  /** The ETag of this read; an edit made on it sends it back. */
  version: string | null;
}

const readRow = (raw: Wire, people?: Map<string, string>): ConnectionRow => ({
  ...raw,
  config: (raw.config ?? {}) as ConnectionRow['config'],
  last_test: (raw.last_test ?? null) as ConnectionRow['last_test'],
  kind_label: CONNECTOR_LABEL[raw.kind] ?? raw.kind,
  endpoint: endpointOf(raw),
  created_by_name: people?.get(raw.created_by ?? '') ?? '',
});

export const listConnections = async (): Promise<Page<ConnectionRow>> => {
  const page = await allPages((query) =>
    ok<Page<Wire>>(api.GET('/v1/connections', { params: { query } })),
  );
  const people = await personNames(page.items.map((c) => c.created_by));
  return { ...page, items: page.items.map((raw) => readRow(raw, people)) };
};

export const getConnection = async (id: string): Promise<ConnectionDetail> => {
  const { data, response } = await api.GET('/v1/connections/{id}', { params: { path: { id } } });
  const raw = data as DetailWire;
  return { ...readRow(raw), sources: raw.sources, version: response.headers.get('ETag') };
};

/** The refusals a person can act on, by status and field, said in the screen's words. */
const REFUSED: Record<string, string> = {
  '422 credentials': 'Đổi máy chủ hoặc cổng thì phải nhập lại tài khoản và mật khẩu.',
  '409 shared': 'Data Space khác còn nguồn dùng kết nối này, nên chưa tắt dùng chung được.',
  '409 host':
    'Có nguồn đang giữ tài khoản ghi ngược cho máy chủ này, nên không đổi được máy chủ hay cổng.',
};

async function written<T>(send: () => Promise<T>): Promise<T> {
  try {
    return await send();
  } catch (error) {
    if (!(error instanceof V1Error)) throw error;
    const message =
      error.status === 412
        ? 'Người khác vừa sửa kết nối này. Đóng form và mở lại để xem bản mới.'
        : error.code === 'conflict'
          ? 'Đã có kết nối cùng tên trong Data Space này. Hãy đặt tên khác.'
          : (REFUSED[`${error.status} ${error.field}`] ?? error.message);
    throw new V1Error(error.status, error.code, message, error.traceId, undefined, error.field);
  }
}

export const createConnection = (body: ConnectionCreate) =>
  written(() => ok<DetailWire>(api.POST('/v1/connections', { body })));

/** `version` is that of the read the edit was made on: a newer one is refused, not overwritten. */
export const patchConnection = (id: string, body: ConnectionPatch, version: string | null) =>
  written(() =>
    ok<DetailWire>(
      api.PATCH('/v1/connections/{id}', {
        params: { path: { id } },
        body,
        headers: version ? { 'If-Match': version } : undefined,
      }),
    ),
  );

/** A connection in use is not deleted; the refusal names the sources the viewer may see. */
export const deleteConnection = async (id: string): Promise<void> => {
  try {
    await ok<void>(api.DELETE('/v1/connections/{id}', { params: { path: { id } } }));
  } catch (error) {
    if (!(error instanceof V1Error && error.status === 409)) throw error;
    const { source_count, sources } = await getConnection(id);
    const names = sources.map((s) => s.name).join(', ');
    throw new V1Error(
      409,
      error.code,
      `còn ${source_count} nguồn dùng${names && ` (${names})`}, kể cả nguồn đã lưu trữ`,
    );
  }
};

/** Reads the connection until the worker has written the result, for up to about half a minute. */
export async function connectionTested(id: string, everyMs = 2000): Promise<ConnectionDetail> {
  for (let attempt = 0; attempt < 15; attempt++) {
    await sleep(everyMs);
    const connection = await getConnection(id);
    if (connection.status !== 'testing') return connection;
  }
  throw new V1Error(504, 'timeout', 'Kiểm tra kết nối chưa có kết quả, hãy thử lại sau.');
}

export const testConnection = async (id: string): Promise<ConnectionDetail> => {
  const accepted = await ok<{ poll_after_ms?: number }>(
    api.POST('/v1/connections/{id}:test', { params: { path: { id } } }),
  );
  return connectionTested(id, accepted.poll_after_ms);
};

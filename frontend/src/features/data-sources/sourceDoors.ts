import type { Connector } from '../../lib/v1/sources';
import { isRestConnector } from './sourceFormat';

/*
 * The ways this screen can actually read data. A door is offered only when the catalogue
 * connector has a set-up screen (targetOf). Oracle, SFTP, GIS, SharePoint and the rest stay
 * off the add flow even if an older fixture still lists them: nothing here can read them.
 */
export type Door = 'warehouse' | 'file' | 'api';

const WAREHOUSE = new Set(['postgresql', 'mysql', 'sqlserver', 'clickhouse']);

/** Connectors with no connect/upload screen for table or file ingest yet (Slice 6). */
export const TABLE_INGEST_UNSUPPORTED = new Set([
  'kafka_cdc',
  'sftp',
  'sharepoint',
  'object_store',
]);

/** Where a connector card leads, or null when it has no set-up screen yet. */
export function targetOf(connector: Connector): { page: string; id?: string } | null {
  // The live catalogue uses SourceCreate's canonical values (`file`, `rest_api`).
  // Keep the old aliases so cached fixtures or an older gateway remain navigable.
  if (TABLE_INGEST_UNSUPPORTED.has(connector.code)) return null;
  if (connector.code === 'file' || connector.code === 'csv') return { page: 'UPLOAD' };
  if (isRestConnector(connector.code)) return { page: 'CONNECT_API' };
  if (connector.form) return { page: 'CONNECT', id: connector.code };
  return null;
}

export function doorOf(code: string): Door | null {
  if (WAREHOUSE.has(code)) return 'warehouse';
  if (code === 'file' || code === 'csv') return 'file';
  if (isRestConnector(code)) return 'api';
  return null;
}

export function offerable(connector: Connector): boolean {
  return doorOf(connector.code) !== null && targetOf(connector) !== null;
}

export const DOORS: { id: Door; title: string; hint: string }[] = [
  {
    id: 'warehouse',
    title: 'Kho đang có',
    hint: 'PostgreSQL, MySQL, SQL Server hoặc ClickHouse. Hỏi tại chỗ, tài khoản chỉ đọc.',
  },
  {
    id: 'file',
    title: 'Tệp tháng',
    hint: 'Một tệp CSV, XLSX hoặc XLS. Không nối Excel như một hệ thống.',
  },
  {
    id: 'api',
    title: 'API nạp về',
    hint: 'HTTP, khoá trong OpenBao. Không phải cửa CMIS hay OMS.',
  },
];

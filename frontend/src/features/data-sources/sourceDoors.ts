import { isRestConnector } from './sourceFormat';

/* The ways this product reads data: a database through a connection, a file, or a REST API. */
type Door = 'warehouse' | 'file' | 'api';

const WAREHOUSE = new Set(['postgresql', 'mysql', 'sqlserver', 'clickhouse']);

export function doorOf(code: string): Door | null {
  if (WAREHOUSE.has(code)) return 'warehouse';
  if (code === 'file' || code === 'csv') return 'file';
  if (isRestConnector(code)) return 'api';
  return null;
}

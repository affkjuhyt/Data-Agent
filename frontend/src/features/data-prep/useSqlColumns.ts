import { useEffect, useRef, useState } from 'react';
import { loadSqlColumns, type SqlColumn } from '../../lib/v1/dataPrep';
import { sqlBrowseTree, type SqlBrowseTable } from '../../lib/sqlText';

const PARALLEL_LOADS = 4;

/**
 * Columns of every catalog table. The first table of the tree loads first and `onFirst` gets its
 * columns (empty when they failed) to seed the statement. The rest load in the background so a
 * column search sees them before anyone opens the folder, a few at a time so a wide catalog does
 * not flood the api. `ensure` loads one table now, or retries one that failed.
 */
export function useSqlColumns(
  tables: SqlBrowseTable[] | undefined,
  onFirst: (table: SqlBrowseTable, columns: SqlColumn[]) => void,
) {
  const [columns, setColumns] = useState<Record<string, SqlColumn[]>>({});
  const [failedIds, setFailedIds] = useState<Set<string>>(new Set());
  const columnsRef = useRef(columns);
  const inflight = useRef(new Set<string>());
  const onFirstRef = useRef(onFirst);
  columnsRef.current = columns;
  onFirstRef.current = onFirst;

  const needs = (id: string) => !columnsRef.current[id] && !inflight.current.has(id);

  const load = async (id: string): Promise<SqlColumn[]> => {
    inflight.current.add(id);
    try {
      const loaded = await loadSqlColumns(id);
      setColumns((current) => (current[id] ? current : { ...current, [id]: loaded }));
      return loaded;
    } catch {
      setFailedIds((current) => new Set(current).add(id));
      return [];
    } finally {
      inflight.current.delete(id);
    }
  };

  useEffect(() => {
    if (!tables?.length) return;
    const first = sqlBrowseTree(tables)[0]?.schemas[0]?.tables[0];
    const queue = (
      first ? [first, ...tables.filter((table) => table.id !== first.id)] : tables
    ).filter((table) => needs(table.id));
    if (!queue.length) return;
    // Queued tables count as in flight, so opening one does not fetch it a second time.
    for (const table of queue) inflight.current.add(table.id);
    let live = true;
    const worker = async () => {
      for (let table = queue.shift(); live && table; table = queue.shift()) {
        const loaded = await load(table.id);
        if (live && table.id === first?.id) onFirstRef.current(table, loaded);
      }
    };
    for (let i = 0; i < Math.min(PARALLEL_LOADS, queue.length); i++) void worker();
    return () => {
      live = false;
      for (const table of queue) inflight.current.delete(table.id);
    };
  }, [tables]);

  const ensure = (id: string) => {
    if (!needs(id)) return;
    setFailedIds((current) => {
      if (!current.has(id)) return current;
      const next = new Set(current);
      next.delete(id);
      return next;
    });
    void load(id);
  };

  return { columns, failedIds, ensure };
}

import { useEffect, useMemo, useRef, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { Button } from '../../design-system/Button';
import { MatrixTable } from '../../design-system/tableView';
import { Menu } from '../../design-system/Menu';
import { Notice } from '../../design-system/Notice';
import { Segmented } from '../../design-system/Segmented';
import { Select } from '../../design-system/Select';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { ChartRenderer } from '../ask/components/ChartRenderer';
import {
  formatSql,
  getSqlCatalog,
  listSqlMetrics,
  loadSqlColumns,
  runSql,
  saveSqlToSession,
  type SqlColumn,
  type SqlResult,
} from '../../lib/v1/dataPrep';
import { useV1 } from '../../lib/v1/useV1';
import {
  chartFromGrid,
  columnKinds,
  mentionedMetric,
  sqlBrowseTree,
  sqlDefaultSchema,
  sqlErrorLine,
  sqlSchemaTree,
  statementAround,
  type SqlBrowseTable,
} from '../../lib/sqlText';
import { SaveDatasetDialog } from './SaveDatasetDialog';
import { SaveToSessionDialog } from '../explore/SaveToSessionDialog';
import { SqlAssistBar } from './SqlAssistBar';
import { SqlCatalog } from './SqlCatalog';
import { SqlEditor, type SqlEditorHandle } from './SqlEditor';
import { Group, Panel, Separator } from 'react-resizable-panels';

/*
 * "v3.1 · Dữ liệu · SQL" (2082:6880, UC-06-01 SQL branch, UC-06-02): an analyst workbench.
 * The catalog is a schema tree (react-arborist): a click selects and opens a branch.
 * It does not write into the statement. CodeMirror completes names as the analyst types.
 * Columns load when a table is opened.
 * ⌘↵ runs the selection, or the statement under the caret. The result is a table, a chart when the grid has a category
 * and a number, and the SQL the policy actually ran. A certified metric named in the text opens
 * that definition. Runs stay in this browser session because GET /v1/query-runs does not list them.
 */
const HISTORY_KEY = 'da.sql.history';
const NO_TABLES: SqlBrowseTable[] = [];

interface SqlHistoryEntry {
  id: string;
  sql: string;
  at: string;
  rowCount: number;
  durationMs: number;
}

const seconds = (ms: number) => `${(ms / 1000).toFixed(1).replace('.', ',')}`;

/*
 * What the policy did to the run, as far as the api says: QueryRunView carries only the ids of
 * the policies applied, so the scope and masked columns show only when a reader has them.
 */
const policyText = (result: SqlResult) =>
  [
    result.permission_scope && `Quyền: ${result.permission_scope}`,
    result.masked_columns.length > 0 && `cột ${result.masked_columns.join(', ')} đã che`,
    result.masked_columns.length === 0 &&
      result.policies_applied > 0 &&
      `đã áp ${result.policies_applied} chính sách dữ liệu`,
  ]
    .filter(Boolean)
    .join('; ');

const quoteIdentifier = (value: string) => `"${value.replaceAll('"', '""')}"`;

const starterFor = (table: { name: string; columns: { name: string }[] }) => {
  const columns = table.columns
    .slice(0, 12)
    .map((column) => `  ${quoteIdentifier(column.name)}`)
    .join(',\n');
  return `SELECT\n${columns || '  *'}\nFROM ${table.name}\nLIMIT 100;`;
};

const readHistory = (): SqlHistoryEntry[] => {
  try {
    const raw = sessionStorage.getItem(HISTORY_KEY);
    const parsed = raw ? (JSON.parse(raw) as SqlHistoryEntry[]) : [];
    return Array.isArray(parsed) ? parsed.slice(0, 8) : [];
  } catch {
    return [];
  }
};

const remember = (entry: SqlHistoryEntry) => {
  const next = [entry, ...readHistory().filter((item) => item.id !== entry.id)].slice(0, 8);
  try {
    sessionStorage.setItem(HISTORY_KEY, JSON.stringify(next));
  } catch {
    /* a private window that refuses storage still shows the result */
  }
  return next;
};

type ResultTab = 'table' | 'chart' | 'sql' | 'history';

export default function SqlPage() {
  const { navigate } = useAppState();
  const catalog = useV1(['getSqlCatalog'], getSqlCatalog);
  const metrics = useV1(['listSqlMetrics'], listSqlMetrics);
  const toast = useToast();
  const [sql, setSql] = useState('');
  const [columns, setColumns] = useState<Record<string, SqlColumn[]>>({});
  const [failedColumns, setFailedColumns] = useState<Set<string>>(new Set());
  const [result, setResult] = useState<SqlResult>();
  const [tab, setTab] = useState<ResultTab>('table');
  const [category, setCategory] = useState<string | null>(null);
  const [measure, setMeasure] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string>();
  const [selection, setSelection] = useState(false);
  const [saving, setSaving] = useState(false);
  const [session, setSession] = useState(false);
  const [history, setHistory] = useState<SqlHistoryEntry[]>(readHistory);
  const [pickedId, setPickedId] = useState<string | null>(null);
  const caret = useRef<{ start: number; end: number } | null>(null);
  const editorRef = useRef<SqlEditorHandle>(null);
  const columnsRef = useRef(columns);
  const inflight = useRef(new Set<string>());
  columnsRef.current = columns;

  useEffect(() => {
    const tables = catalog.data?.tables;
    if (!tables?.length) return;
    const first = sqlBrowseTree(tables)[0]?.schemas[0]?.tables[0];
    const todo = (
      first ? [first, ...tables.filter((table) => table.id !== first.id)] : tables
    ).filter((table) => !columnsRef.current[table.id] && !inflight.current.has(table.id));
    if (!todo.length) return;
    for (const table of todo) inflight.current.add(table.id);
    let live = true;
    const loadOne = async (table: SqlBrowseTable) => {
      try {
        const loaded = await loadSqlColumns(table.id);
        if (!live) return;
        setColumns((current) => (current[table.id] ? current : { ...current, [table.id]: loaded }));
        if (table.id === first?.id) {
          setSql((current) =>
            current ? current : starterFor({ name: table.qualified, columns: loaded }),
          );
        }
      } catch {
        if (!live) return;
        setFailedColumns((current) => new Set(current).add(table.id));
        if (table.id === first?.id) {
          setSql((current) =>
            current ? current : starterFor({ name: table.qualified, columns: [] }),
          );
        }
      } finally {
        inflight.current.delete(table.id);
      }
    };
    // The statement needs the first table at once. The rest load so a column search can see them
    // before anyone opens the folder. Four at a time keeps a wide catalog from flooding the api.
    const queue = [...todo];
    const workers = Array.from({ length: Math.min(4, queue.length) }, async () => {
      while (live && queue.length > 0) {
        const table = queue.shift();
        if (table) await loadOne(table);
      }
    });
    void Promise.all(workers);
    return () => {
      live = false;
    };
  }, [catalog.data]);

  const ensureColumns = (id: string) => {
    if (columnsRef.current[id] || inflight.current.has(id)) return;
    inflight.current.add(id);
    setFailedColumns((current) => {
      if (!current.has(id)) return current;
      const next = new Set(current);
      next.delete(id);
      return next;
    });
    void loadSqlColumns(id)
      .then((loaded) => setColumns((current) => ({ ...current, [id]: loaded })))
      .catch(() => setFailedColumns((current) => new Set(current).add(id)))
      .finally(() => {
        inflight.current.delete(id);
      });
  };

  const textToRun = () => {
    const range = caret.current;
    if (range && range.end > range.start)
      return sql.slice(range.start, Math.min(range.end, sql.length));
    return statementAround(sql, range?.start ?? 0);
  };

  const run = async () => {
    if (running) return;
    const statement = textToRun();
    setRunning(true);
    setError(undefined);
    try {
      const res = await runSql(statement);
      setResult(res);
      setTab('table');
      const kinds = columnKinds(res.columns, res.rows);
      setCategory(kinds.text[0] ?? null);
      setMeasure(kinds.numeric[0] ?? null);
      setHistory(
        remember({
          id: res.id,
          sql: statement,
          at: new Date().toISOString(),
          rowCount: res.row_count,
          durationMs: res.duration_ms,
        }),
      );
      toast({
        tone: 'success',
        message: `Truy vấn xong: ${res.capped ? `${res.row_count} dòng đầu (giới hạn)` : `${res.row_count} dòng`} trong ${seconds(res.duration_ms)} giây`,
      });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setRunning(false);
    }
  };

  const format = async () => {
    caret.current = null;
    const before = sql;
    try {
      const { sql: formatted } = await formatSql(sql);
      setSql(formatted);
      toast({
        tone: 'success',
        message: 'Đã định dạng SQL',
        action: { label: 'Hoàn tác', onClick: () => setSql(before) },
      });
    } catch (e) {
      toast({ tone: 'error', message: `Không định dạng được: ${(e as Error).message}` });
    }
  };

  const tables = catalog.data?.tables ?? NO_TABLES;
  const lintTables = useMemo(() => tables.map((table) => ({ name: table.qualified })), [tables]);
  const schema = useMemo(
    () =>
      sqlSchemaTree(
        tables.map((table) => ({
          name: table.qualified,
          columns: columns[table.id] ?? [],
        })),
      ),
    [tables, columns],
  );
  const defaultSchema = useMemo(() => sqlDefaultSchema(schema), [schema]);
  const hint = mentionedMetric(sql, metrics.data ?? []);
  const kinds = result ? columnKinds(result.columns, result.rows) : { text: [], numeric: [] };
  const chart =
    result && category && measure
      ? chartFromGrid(result.columns, result.rows, category, measure)
      : null;

  const picked = tables.find((item) => item.id === pickedId);
  const composeFrom = () => {
    if (!picked) return;
    const before = sql;
    setSql(starterFor({ name: picked.qualified, columns: columns[picked.id] ?? [] }));
    toast({
      tone: 'success',
      message: `Đã soạn câu đọc ${picked.name}.`,
      ...(before.trim() ? { action: { label: 'Hoàn tác', onClick: () => setSql(before) } } : {}),
    });
  };

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden lg:flex-row">
      <SqlCatalog
        tables={tables}
        columns={columns}
        failedIds={failedColumns}
        loading={catalog.loading}
        error={catalog.error?.message}
        onExpand={ensureColumns}
        onPickTable={(id) => {
          ensureColumns(id);
          setPickedId(id);
        }}
      />
      <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-card">
        <div className="flex h-12 shrink-0 items-center gap-2 border-b border-border px-4">
          <h1 className="min-w-0 truncate text-[14px] font-semibold">Truy vấn chưa lưu</h1>
          {result?.permission_scope && (
            <span className="truncate text-[12px] text-muted-foreground">
              trong {result.permission_scope}
            </span>
          )}
          <span className="flex-1" />
          {picked && (
            <Button kind="ghost" onClick={composeFrom}>
              Soạn từ {picked.name}
            </Button>
          )}
          <Button kind="ghost" onClick={format}>
            Định dạng
          </Button>
          <Button onClick={() => setSaving(true)} disabled={!sql.trim()}>
            Lưu thành dataset
          </Button>
          <Menu
            label="Thêm thao tác với truy vấn"
            items={[
              { label: 'Lưu vào phiên', onSelect: () => setSession(true) },
              { label: 'Mở trong Khám phá', onSelect: () => navigate('analysis', 'EXPLORE') },
            ]}
            disabled={!result}
          />
          <Button
            kind="primary"
            icon="play"
            aria-busy={running || undefined}
            className={running ? 'pointer-events-none bg-primary-hover' : 'active:bg-primary-hover'}
            onClick={() => void run()}
          >
            {selection ? 'Chạy vùng chọn' : 'Chạy'}
            <kbd className="font-mono text-[11px] opacity-70">⌘↵</kbd>
          </Button>
        </div>
        <Group orientation="vertical" className="min-h-0 flex-1">
          <Panel defaultSize="45%" minSize="20%" className="flex min-h-0 flex-col gap-2 p-3">
            {hint && (
              <Notice tone="info">
                Câu này nhắc chỉ số đã chứng nhận {hint.code}
                {hint.version != null ? ` v${hint.version}` : ''}.{' '}
                <Button
                  kind="ghost"
                  size="sm"
                  className="h-auto px-0 py-0 underline"
                  onClick={() => navigate('data', 'METRIC', hint.id)}
                >
                  Mở {hint.code}
                </Button>
              </Notice>
            )}
            <SqlAssistBar
              onDraft={(draft, request) => {
                const before = sql;
                setSql(`-- ${request.replace(/\s+/g, ' ')}\n${draft}`);
                toast({
                  tone: 'success',
                  message: 'Đã nạp câu SQL agent viết. Đọc lại rồi chạy.',
                  ...(before.trim()
                    ? { action: { label: 'Hoàn tác', onClick: () => setSql(before) } }
                    : {}),
                });
              }}
              onOpenAnswer={(id) => navigate('analysis', 'ASK', id)}
            />
            <SqlEditor
              ref={editorRef}
              value={sql}
              onChange={setSql}
              onRun={() => void run()}
              errorLine={error ? sqlErrorLine(error) : null}
              onSelect={setSelection}
              onCaret={(start, end) => {
                caret.current = { start, end };
              }}
              schema={schema}
              defaultSchema={defaultSchema}
              tables={lintTables}
              running={running}
            />
          </Panel>
          <Separator
            aria-label="Đổi chiều cao trình soạn và kết quả"
            className="h-1.5 shrink-0 border-y border-border bg-muted transition-colors hover:bg-accent data-[separator=active]:bg-accent"
          />
          <Panel minSize="20%" className="flex min-h-0 flex-col">
            <div className="flex h-10 shrink-0 items-center gap-3 border-b border-border px-3">
              <Segmented<ResultTab>
                variant="outline"
                label="Cách xem kết quả"
                value={tab}
                onChange={setTab}
                items={[
                  { value: 'table', label: 'Bảng' },
                  { value: 'chart', label: 'Biểu đồ' },
                  { value: 'sql', label: 'SQL đã chạy' },
                  { value: 'history', label: `Lịch sử (${history.length})` },
                ]}
              />
              {result && (
                <p className="min-w-0 truncate text-[12px] text-muted-foreground">
                  <span className="tabular-nums text-foreground">
                    {result.capped
                      ? `${result.row_count} dòng đầu, có thể còn nữa`
                      : `${result.row_count} dòng`}
                  </span>{' '}
                  trong {seconds(result.duration_ms)} giây
                  {policyText(result) ? `. ${policyText(result)}` : ''}
                </p>
              )}
            </div>
            <div className="flex min-h-0 flex-1 flex-col overflow-hidden p-3">
              {error && <Notice tone="error">{error}</Notice>}
              {!error && !result && tab !== 'history' && (
                <p className="text-[13px] text-muted-foreground">
                  Chạy một câu (⌘↵) để xem kết quả ở đây. Chọn một đoạn để chỉ chạy đoạn đó.
                </p>
              )}
              {result && tab === 'table' && (
                <MatrixTable
                  fill
                  columnFilter={false}
                  columns={result.columns}
                  rows={result.rows}
                  className="border-collapse font-mono text-[12px]"
                  searchLabel="Tìm trong kết quả"
                />
              )}
              {result &&
                tab === 'chart' &&
                (chart ? (
                  <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-hidden">
                    <div className="flex shrink-0 flex-wrap gap-2">
                      <Select
                        size="sm"
                        label="Cột nhóm"
                        value={category}
                        options={kinds.text.map((name) => ({ value: name, label: name }))}
                        onChange={setCategory}
                      />
                      <Select
                        size="sm"
                        label="Cột số"
                        value={measure}
                        options={kinds.numeric.map((name) => ({ value: name, label: name }))}
                        onChange={setMeasure}
                      />
                    </div>
                    <div className="min-h-0 flex-1 overflow-auto">
                      <ChartRenderer spec={chart} />
                    </div>
                  </div>
                ) : (
                  <Notice tone="info">Biểu đồ cần một cột chữ và một cột số.</Notice>
                ))}
              {result && tab === 'sql' && (
                <pre className="min-h-0 flex-1 overflow-auto rounded-md bg-muted p-3 font-mono text-[12px]">
                  {result.sql_executed ?? 'Không đọc được SQL đã chạy sau chính sách.'}
                </pre>
              )}
              {tab === 'history' && (
                <section aria-label="Câu đã chạy" className="min-h-0 flex-1 overflow-y-auto">
                  {history.length === 0 ? (
                    <p className="text-[13px] text-muted-foreground">
                      Chưa có câu nào trong phiên này.
                    </p>
                  ) : (
                    <ol className="flex flex-col">
                      {history.map((item) => (
                        <li key={item.id} className="border-b border-border last:border-b-0">
                          <button
                            type="button"
                            onClick={() => {
                              caret.current = null;
                              setSql(item.sql);
                            }}
                            className="flex w-full items-center gap-3 px-2 py-2 text-left hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
                          >
                            <span className="min-w-0 flex-1 truncate font-mono text-[12px]">
                              {item.sql.replace(/\s+/g, ' ')}
                            </span>
                            <span className="shrink-0 text-[12px] tabular-nums text-muted-foreground">
                              {item.rowCount} dòng, {seconds(item.durationMs)} giây
                            </span>
                          </button>
                        </li>
                      ))}
                    </ol>
                  )}
                </section>
              )}
            </div>
          </Panel>
        </Group>
      </div>
      <SaveDatasetDialog
        open={saving}
        sql={sql}
        suggestedName="loans_npl_by_region"
        onClose={() => setSaving(false)}
        onSaved={(table) => {
          setSaving(false);
          toast({ tone: 'success', message: `Đã tạo bảng ${table.name}` });
        }}
      />
      {session && result && (
        <SaveToSessionDialog
          onClose={() => setSession(false)}
          onSave={(workspaceId) =>
            saveSqlToSession(
              workspaceId,
              result.id,
              sql.trim().split('\n')[0]?.slice(0, 80) || 'Truy vấn SQL',
            )
          }
          onSaved={(workspaceId, title) => {
            setSession(false);
            toast({
              tone: 'success',
              message: `Đã lưu vào ${title}`,
              action: {
                label: 'Mở phiên',
                onClick: () => navigate('analysis', 'SESSIONS', workspaceId),
              },
            });
          }}
        />
      )}
    </div>
  );
}

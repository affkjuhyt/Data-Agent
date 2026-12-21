import { useInfiniteQuery } from '@tanstack/react-query';
import { useEffect, useMemo, useRef, useState } from 'react';
import { Badge } from '../../../design-system/Badge';
import { Button } from '../../../design-system/Button';
import { Icon } from '../../../design-system/Icon';
import { formatDateTime, formatNumber } from '../../../lib/formatVN';
import { currentDataSpace, V1Error } from '../../../lib/v1/client';
import { getQueryRows, getQueryRun, type QueryRunWire } from '../../../lib/v1/explore';
import { queryClient } from '../../../lib/v1/queryClient';
import { useV1 } from '../../../lib/v1/useV1';
import type { ExploreHandoff } from '../../explore/handoff';
import { DataGrid } from '../components/DataGrid';
import { csvFileName, downloadCsv, toCsv } from '../exportCsv';
import type { AskMessage } from '../types';
import { exploreHandoff, isComposed } from './blocks/ComposedBlocks';
import { RunSql } from './RunSql';
import { seconds } from './StepTimeline';

/*
 * The turn panel's "Dữ liệu" tab: every query of the turn, its SQL and its rows. Rows come only
 * from /v1/query-runs/{id}/rows and the SQL only from /sql, so the server decides who reads what
 * (docs/design/ui.md §5.7): a refusal is said, never filled in with the answer's rows. Only an
 * older (not composed) answer's evidence run that no step names shows the rows it carried.
 */

const PAGE = 50;
// The worker stores at most this many rows of a run; `truncated` says it cut there.
const STORED_ROWS = 10_000;
// A run that ended so has no stored rows: /rows answers 410, which would read as expired.
const NO_ROWS = new Set(['failed', 'timeout', 'cancelled']);
const str = (v: unknown) => (typeof v === 'string' ? v : '');

type Row = Record<string, unknown>;

interface TurnQuery {
  id: string;
  title: string;
  trust: string;
  /** A block of the answer, or its evidence, was built from it. */
  used: boolean;
  explore: ExploreHandoff | null;
  attached?: { columns: string[]; rows: Row[] };
}

const runIdsOf = (block: Record<string, unknown>) =>
  [
    str(block.query_run_id),
    ...(Array.isArray(block.query_run_ids) ? block.query_run_ids.map(str) : []),
  ].filter(Boolean);

/** The turn's queries, once each: those its steps ran, in order, then those only a block names
 *  (a comparison's second run, or steps the reader may not read), then an older answer's
 *  evidence runs. */
export function turnQueries(message: AskMessage): TurnQuery[] {
  const blocks = (message.blocks ?? []) as Record<string, unknown>[];
  const evidence = message.evidence?.runs ?? [];
  const titles = new Map<string, string>();
  for (const step of message.steps ?? []) {
    const id = str(step.detail?.query_run_id);
    if (id && !titles.has(id))
      titles.set(id, [step.title, step.target].filter(Boolean).join(' · '));
  }
  const byStep = new Set(titles.keys());
  for (const block of blocks)
    for (const id of runIdsOf(block))
      if (!titles.has(id)) titles.set(id, str(block.title) || 'Truy vấn của câu trả lời');
  for (const run of evidence)
    if (run.id && !titles.has(run.id))
      titles.set(run.id, run.metric?.matched_term || 'Truy vấn của câu trả lời');
  const older = !isComposed(message.blocks);
  return [...titles].map(([id, title]) => {
    const block = blocks.find((b) => runIdsOf(b).includes(id));
    const run = evidence.find((r) => r.id === id);
    return {
      id,
      title,
      trust: str(block?.trust_label) || (run ? (message.trust?.label ?? '') : ''),
      used: !!block || !!run,
      explore: block ? exploreHandoff(block) : null,
      ...(older &&
        run &&
        !byStep.has(id) && { attached: { columns: run.columns, rows: run.rows } }),
    };
  });
}

const ROWS_REFUSED: Record<number, string> = {
  409: 'Truy vấn đang chạy',
  410: 'Kết quả chỉ giữ 30 ngày; hỏi lại để chạy lại',
  404: 'Chỉ người hỏi xem được dòng của truy vấn này',
};

function runLine(run: QueryRunWire) {
  if (NO_ROWS.has(run.status)) return `Lỗi: ${run.error || run.status}`;
  return [
    run.row_count !== null ? `${formatNumber(run.row_count)} dòng` : null,
    run.duration_ms !== null ? `${seconds(run.duration_ms)} giây` : null,
    formatDateTime(run.started_at),
  ]
    .filter(Boolean)
    .join(' · ');
}

function QueryBody({
  query,
  onOpenExplore,
}: {
  query: TurnQuery;
  onOpenExplore?: (handoff: ExploreHandoff) => void;
}) {
  const meta = useV1(
    ['getQueryRun', query.id],
    query.attached ? null : () => getQueryRun(query.id),
  );
  const run = meta.data;
  const ended = run !== undefined && NO_ROWS.has(run.status);
  const pages = useInfiniteQuery(
    {
      queryKey: ['v1', currentDataSpace(), 'queryRows', query.id],
      queryFn: ({ pageParam }) => getQueryRows(query.id, PAGE, pageParam || undefined),
      initialPageParam: '',
      getNextPageParam: (last) => last.next_page_token || undefined,
      enabled: !query.attached && (run !== undefined || meta.error !== undefined) && !ended,
      // A run's stored rows do not change; reading them again only writes another view_rows.
      staleTime: Infinity,
    },
    queryClient,
  );
  const [sqlOpen, setSqlOpen] = useState(false);
  const columns = query.attached?.columns ?? pages.data?.pages[0]?.columns.map((c) => c.name);
  const rows = useMemo(
    () =>
      query.attached?.rows ??
      pages.data?.pages.flatMap((page) =>
        page.rows.map((r) => Object.fromEntries(page.columns.map((c, i) => [c.name, r[i]]))),
      ),
    [query.attached, pages.data],
  );
  const status = pages.error instanceof V1Error ? pages.error.status : 0;
  const refused = pages.error && !pages.data;

  return (
    <div className="flex flex-col gap-da-sm">
      {run && (
        <p className={`m-0 da-caption ${ended ? 'text-error' : 'text-muted-foreground'}`}>
          {runLine(run)}
        </p>
      )}
      <Button
        kind="ghost"
        size="sm"
        aria-expanded={sqlOpen}
        onClick={() => setSqlOpen((v) => !v)}
        className="h-auto w-fit gap-da-xs px-0 py-0 text-muted-foreground da-caption"
      >
        <Icon name={sqlOpen ? 'chevron-down' : 'chevron-right'} size={12} />
        SQL
      </Button>
      {sqlOpen && <RunSql queryRunId={query.id} />}
      {ended ? null : refused ? (
        <p className="m-0 text-muted-foreground da-caption">
          {ROWS_REFUSED[status] ?? 'Không tải được dòng kết quả.'}
        </p>
      ) : !columns || !rows ? (
        <p className="m-0 text-muted-foreground da-caption">Đang tải dòng kết quả…</p>
      ) : (
        <DataGrid
          title="Dòng kết quả"
          columns={columns}
          rows={rows}
          rowCount={run?.row_count ?? rows.length}
          truncation={
            pages.data?.pages.at(-1)?.truncated
              ? { reason: 'row_limit', rows_returned: STORED_ROWS }
              : null
          }
          onExport={() => downloadCsv(csvFileName(query.title), toCsv(columns, rows))}
        />
      )}
      {(pages.hasNextPage || pages.isFetchNextPageError || (query.explore && onOpenExplore)) && (
        <div className="flex flex-wrap items-center gap-da-sm">
          {pages.hasNextPage && (
            <Button
              kind="secondary"
              size="sm"
              disabled={pages.isFetchingNextPage}
              onClick={() => void pages.fetchNextPage()}
            >
              Tải thêm
            </Button>
          )}
          {pages.isFetchNextPageError && (
            <span className="text-error da-caption">Không tải thêm được.</span>
          )}
          {query.explore && onOpenExplore && (
            <Button
              kind="ghost"
              size="sm"
              icon="compare"
              onClick={() => onOpenExplore(query.explore!)}
            >
              Mở trong Khám phá
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

function QueryCard({
  query,
  focused,
  onOpenExplore,
}: {
  query: TurnQuery;
  focused: boolean;
  onOpenExplore?: (handoff: ExploreHandoff) => void;
}) {
  const [open, setOpen] = useState(focused);
  const header = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!focused) return;
    setOpen(true);
    const button = header.current;
    button?.scrollIntoView?.({ block: 'nearest' });
    // "Xem dữ liệu" left the panel with no focus (its tab went away): the card takes it, so Esc
    // still closes the panel. Focus on an opener in the thread is left for DetailPanel.
    const active = document.activeElement;
    if (!active || active === document.body || button?.closest('aside')?.contains(active))
      button?.focus();
  }, [focused]);
  return (
    <section
      aria-label={query.title}
      className="flex flex-col gap-da-sm rounded-md border border-border p-da-sm"
    >
      <Button
        wrap
        ref={header}
        kind="ghost"
        size="sm"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="h-auto w-full justify-start gap-da-sm px-0 py-0 text-left"
      >
        <Icon name={open ? 'chevron-down' : 'chevron-right'} size={14} className="shrink-0" />
        <span className="min-w-0 flex-1 truncate text-foreground da-body-strong">
          {query.title}
        </span>
        {query.trust && <Badge>{query.trust}</Badge>}
        {!query.used && <Badge>Không dùng trong câu trả lời</Badge>}
      </Button>
      {open && <QueryBody query={query} onOpenExplore={onOpenExplore} />}
    </section>
  );
}

export function TurnQueries({
  queries,
  focus,
  onOpenExplore,
}: {
  queries: TurnQuery[];
  /** The query_run_id a way in asked for: opened, scrolled to and focused. */
  focus?: string;
  onOpenExplore?: (handoff: ExploreHandoff) => void;
}) {
  return (
    <div className="flex flex-col gap-da-sm">
      {queries.map((q) => (
        <QueryCard key={q.id} query={q} focused={q.id === focus} onOpenExplore={onOpenExplore} />
      ))}
    </div>
  );
}

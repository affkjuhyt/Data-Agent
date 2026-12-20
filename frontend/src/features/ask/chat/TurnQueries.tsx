import { useEffect, useRef, useState } from 'react';
import { Badge } from '../../../design-system/Badge';
import { Button } from '../../../design-system/Button';
import { Icon } from '../../../design-system/Icon';
import { formatCell, formatDateTime, formatNumber } from '../../../lib/formatVN';
import { V1Error } from '../../../lib/v1/client';
import { getQueryRows, getQueryRun, type QueryRunWire } from '../../../lib/v1/explore';
import { useV1 } from '../../../lib/v1/useV1';
import type { ExploreHandoff } from '../../explore/handoff';
import { csvFileName, downloadCsv, toCsv } from '../exportCsv';
import type { AskMessage } from '../types';
import { exploreHandoff } from './blocks/ComposedBlocks';
import { RunSql } from './RunSql';
import { seconds } from './StepTimeline';

/*
 * The turn panel's "Dữ liệu" tab: every query of the turn, its SQL and its rows. Rows come only
 * from /v1/query-runs/{id}/rows and the SQL only from /sql, so the server decides who reads what
 * (docs/design/ui.md §5.7): a refusal is said, never filled in with the answer's rows. Only an
 * older answer, whose steps name no query, shows the rows it carried.
 */

const PAGE = 50;
const str = (v: unknown) => (typeof v === 'string' ? v : '');

interface TurnQuery {
  id: string;
  title: string;
  trust: string;
  /** A block of the answer, or its evidence, was built from it. */
  used: boolean;
  explore: ExploreHandoff | null;
  /** An older answer's query: only its SQL and the rows the answer carried. */
  attached?: { columns: string[]; rows: unknown[][] };
}

const runIdsOf = (block: Record<string, unknown>) => [
  str(block.query_run_id),
  ...(Array.isArray(block.query_run_ids) ? block.query_run_ids.map(str) : []),
];

/** The turn's queries: its steps that ran one, in order and once each; for an older answer whose
 *  steps name none, the runs of its evidence. */
export function turnQueries(message: AskMessage): TurnQuery[] {
  const blocks = (message.blocks ?? []) as Record<string, unknown>[];
  const evidence = message.evidence?.runs ?? [];
  const seen = new Set<string>();
  const fromSteps = (message.steps ?? []).flatMap((step) => {
    const id = str(step.detail?.query_run_id);
    if (!id || seen.has(id)) return [];
    seen.add(id);
    const block = blocks.find((b) => runIdsOf(b).includes(id));
    const inEvidence = evidence.some((r) => r.id === id);
    return [
      {
        id,
        title: [step.title, step.target].filter(Boolean).join(' · '),
        trust: str(block?.trust_label) || (inEvidence ? (message.trust?.label ?? '') : ''),
        used: !!block || inEvidence,
        explore: block ? exploreHandoff(block) : null,
      },
    ];
  });
  if (fromSteps.length) return fromSteps;
  return evidence.flatMap((run) =>
    run.id
      ? [
          {
            id: run.id,
            title: run.metric?.matched_term || 'Truy vấn của câu trả lời',
            trust: message.trust?.label ?? '',
            used: true,
            explore: null,
            attached: {
              columns: run.columns,
              rows: run.rows.map((r) => run.columns.map((c) => r[c])),
            },
          },
        ]
      : [],
  );
}

const ROWS_REFUSED: Record<number, string> = {
  409: 'Truy vấn đang chạy',
  410: 'Kết quả chỉ giữ 30 ngày; hỏi lại để chạy lại',
  404: 'Chỉ người hỏi xem được dòng của truy vấn này',
};

function runLine(run: QueryRunWire) {
  if (run.error) return `Lỗi: ${run.error}`;
  return [
    run.row_count !== null ? `${formatNumber(run.row_count)} dòng` : null,
    run.duration_ms !== null ? `${seconds(run.duration_ms)} giây` : null,
    formatDateTime(run.started_at),
  ]
    .filter(Boolean)
    .join(' · ');
}

interface Rows {
  columns: string[];
  rows: unknown[][];
  next: string;
  truncated: boolean;
}

type CardActions = {
  /** "Xuất…": the answer's own export, offered on the queries it was built from. */
  onExport?: () => void;
  onOpenExplore?: (handoff: ExploreHandoff) => void;
};

function QueryBody({ query, onExport, onOpenExplore }: { query: TurnQuery } & CardActions) {
  const run = useV1(
    ['getQueryRun', query.id],
    query.attached ? null : () => getQueryRun(query.id),
  ).data;
  const [rows, setRows] = useState<Rows | null>(
    query.attached ? { ...query.attached, next: '', truncated: false } : null,
  );
  const [problem, setProblem] = useState<string | null>(null);
  const [sqlOpen, setSqlOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const live = useRef(true);
  const load = (cursor?: string) => {
    setLoading(true);
    return getQueryRows(query.id, PAGE, cursor)
      .then((page) => {
        if (!live.current) return;
        setRows((before) => ({
          columns: page.columns.map((c) => c.name),
          rows: [...(cursor ? (before?.rows ?? []) : []), ...page.rows],
          next: page.next_page_token,
          truncated: page.truncated,
        }));
      })
      .catch((e) => {
        if (!live.current) return;
        const status = e instanceof V1Error ? e.status : 0;
        setProblem(ROWS_REFUSED[status] ?? 'Không tải được dòng kết quả.');
      })
      .finally(() => live.current && setLoading(false));
  };
  useEffect(() => {
    live.current = true;
    if (!query.attached) void load();
    return () => {
      live.current = false;
    };
  }, [query.id]);

  const csv = () =>
    rows &&
    downloadCsv(
      csvFileName(query.title),
      toCsv(
        rows.columns,
        rows.rows.map((r) => Object.fromEntries(rows.columns.map((c, i) => [c, r[i]]))),
      ),
    );

  return (
    <div className="flex flex-col gap-da-sm">
      {run && (
        <p className={`m-0 da-caption ${run.error ? 'text-error' : 'text-muted-foreground'}`}>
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
      {problem ? (
        <p className="m-0 text-muted-foreground da-caption">{problem}</p>
      ) : !rows ? (
        <p className="m-0 text-muted-foreground da-caption">Đang tải dòng kết quả…</p>
      ) : (
        <>
          <div className="max-h-[320px] overflow-auto rounded-md border border-border">
            <table className="w-full border-collapse da-caption">
              <thead className="sticky top-0 bg-subtle">
                <tr>
                  {rows.columns.map((c) => (
                    <th key={c} className="whitespace-nowrap px-da-sm py-[4px] text-left">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.rows.map((r, i) => (
                  <tr key={i} className="border-t border-border">
                    {r.map((v, j) => (
                      <td key={j} className="whitespace-nowrap px-da-sm py-[3px]">
                        {formatCell(v, rows.columns[j])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {rows.truncated && (
            <p className="m-0 text-muted-foreground da-caption">Kết quả bị cắt ở 10 000 dòng</p>
          )}
          <div className="flex flex-wrap items-center gap-da-sm">
            {rows.next && (
              <Button
                kind="secondary"
                size="sm"
                disabled={loading}
                onClick={() => void load(rows.next)}
              >
                Tải thêm
              </Button>
            )}
            {rows.rows.length > 0 && (
              <Button kind="ghost" size="sm" icon="download" onClick={csv}>
                Tải CSV
              </Button>
            )}
            {query.used && onExport && (
              <Button kind="ghost" size="sm" icon="external-link" onClick={onExport}>
                Xuất…
              </Button>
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
        </>
      )}
    </div>
  );
}

function QueryCard({
  query,
  focused,
  ...actions
}: { query: TurnQuery; focused: boolean } & CardActions) {
  const [open, setOpen] = useState(focused);
  const card = useRef<HTMLElement>(null);
  useEffect(() => {
    if (focused) card.current?.scrollIntoView?.({ block: 'nearest' });
  }, [focused]);
  return (
    <section
      ref={card}
      aria-label={query.title}
      className="flex flex-col gap-da-sm rounded-md border border-border p-da-sm"
    >
      <Button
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
      {open && <QueryBody query={query} {...actions} />}
    </section>
  );
}

export function TurnQueries({
  queries,
  focus,
  ...actions
}: {
  queries: TurnQuery[];
  /** The query_run_id a way in asked for: drawn open and scrolled to. */
  focus?: string;
} & CardActions) {
  return (
    <div className="flex flex-col gap-da-sm">
      {queries.map((q) => (
        <QueryCard key={q.id} query={q} focused={q.id === focus} {...actions} />
      ))}
    </div>
  );
}

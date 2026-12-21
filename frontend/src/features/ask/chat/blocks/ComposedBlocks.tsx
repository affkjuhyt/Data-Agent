import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { Button } from '../../../../design-system/Button';
import { BlockBoundary } from '../../../../design-system/ErrorBoundaries';
import { Icon, type IconName } from '../../../../design-system/Icon';
import { formatNumber } from '../../../../lib/formatVN';
import { MarkdownContent } from '../../components/MarkdownContent';
import type { ExploreHandoff } from '../../../explore/handoff';
import { csvFileName, downloadCsv, toCsv } from '../../exportCsv';
import type { AnswerBlockView, ChartSpec, Citation } from '../../types';
import { CaveatsBlock } from './CaveatsBlock';
import { filterQuestion, periodOf, PointMenu, whyQuestion } from './PointMenu';
import { ResultCard, type AnswerVariant } from './ResultCard';

/*
 * An answer the dynamic agent composed (worker_agent/agentic/): its blocks drawn one by one, in
 * the order the agent chose, as they arrive on the stream and the same after reload. Each block
 * type has a renderer in RENDERERS; a type this screen does not know yet is shown as its data,
 * never dropped. The figures of a KPI, chart or table were filled by the server from the turn's
 * datasets, so this only draws them.
 */

const str = (v: unknown) => (typeof v === 'string' ? v : '');
const arr = <T,>(v: unknown) => (Array.isArray(v) ? (v as T[]) : []);
const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null);

/** "Tải CSV" on a block downloads that block's rows: the answer's figures are only the first
 *  table or the KPIs, so exporting them from every block gave a table's reader the KPI values. */
const blockCsv = (ctx: Ctx, { title, columns, rows }: ReturnType<typeof tableOf>) =>
  ctx.onExportCsv && rows.length
    ? () => void downloadCsv(csvFileName(title), toCsv(columns, rows))
    : undefined;

const tableOf = (block: Block) => ({
  title: str(block.title) || 'Bảng dữ liệu',
  columns: arr<string>(block.columns),
  rows: arr<Record<string, unknown>>(block.rows),
});

/** A table or chart block's title and the rows it carries, as its "Tải CSV" and the Tệp tab take
 *  them; null for any other block. */
export function blockData(block: Block) {
  if (block.type === 'table') return tableOf(block);
  const spec = block.spec as ChartSpec | undefined;
  if (block.type !== 'chart' || !spec || !Array.isArray(spec.data)) return null;
  return {
    title: spec.title || str(block.title) || 'Biểu đồ',
    columns: [spec.x_key, ...spec.y_keys],
    rows: spec.data,
  };
}

/** A block the agent composed carries `composed: true` (blocks.py). */
export const isComposed = (blocks: AnswerBlockView[] | undefined) =>
  !!blocks?.some((b) => (b as Record<string, unknown>).composed === true);

type Ctx = {
  citations?: Citation[];
  onOpenCitation?: (citation: Citation) => void;
  onExportCsv?: () => void;
  onSaveToSession?: () => void;
  /** A follow-up question from a block (a chart's point menu); absent while the agent is busy. */
  onAsk?: (question: string) => void;
  onOpenExplore?: (handoff: ExploreHandoff) => void;
  /** The question this answer answers: a chart point's filter narrows it. */
  question?: string;
  variant?: AnswerVariant;
};
type Block = Record<string, unknown>;

/** Whether the answer's blocks carry more than one trust label. When they all say the same, the
 *  answer's own trust line says it once (it read "Theo chỉ số chuẩn" under every block and again
 *  under the answer); a block's own note only tells blocks of different trust apart. */
const MixedTrust = createContext(true);

const trustLabels = (blocks: Block[]) =>
  new Set(
    blocks
      .flatMap((b) => [str(b.trust_label), ...arr<Block>(b.items).map((i) => str(i.trust_label))])
      .filter(Boolean),
  );

function TrustNote({ block }: { block: Block }) {
  const mixed = useContext(MixedTrust);
  const label = str(block.trust_label);
  if (!label || !mixed) return null;
  const tone = block.trust === 'certified' ? 'text-success' : 'text-warning';
  return (
    <span className="inline-flex items-center gap-da-xs text-muted-foreground da-caption">
      <Icon name={block.trust === 'certified' ? 'shield' : 'alert'} size={12} className={tone} />
      {label}
    </span>
  );
}

function Kpis({ block }: { block: Block }) {
  const items = arr<Block>(block.items);
  return (
    <div className="grid grid-cols-[repeat(auto-fit,minmax(180px,1fr))] gap-da-md">
      {items.map((item, i) => {
        const value = num(item.value);
        const change = num(item.change_pct);
        const up = change !== null && change >= 0;
        return (
          <div
            key={`${str(item.label)}-${i}`}
            role="group"
            aria-label={str(item.label)}
            className="flex flex-col gap-[2px] rounded-lg border border-border bg-card px-da-lg py-da-md"
          >
            <span className="text-muted-foreground da-caption">{str(item.label)}</span>
            <span className="text-foreground da-metric">
              {value === null ? '—' : formatNumber(value)}
              {str(item.unit) && (
                <span className="ml-da-xs text-muted-foreground da-body-small">
                  {str(item.unit)}
                </span>
              )}
            </span>
            {change !== null && (
              <span
                className={`inline-flex items-center gap-da-xs da-caption ${up ? 'text-success' : 'text-error'}`}
              >
                <Icon name={up ? 'trending-up' : 'trending-down'} size={12} />
                {up ? '+' : ''}
                {formatNumber(change)}% so với {str(item.compare_label) || 'kỳ so sánh'}
              </span>
            )}
            <TrustNote block={item} />
          </div>
        );
      })}
    </div>
  );
}

/** The reading Khám phá can open again (blocks._explore): only a certified metric's carries one. */
export function exploreHandoff(block: Block): ExploreHandoff | null {
  const e = block.explore as Block | undefined;
  if (!e || !str(e.metric_id)) return null;
  return {
    metric_id: str(e.metric_id),
    group_by: arr<string>(e.group_by),
    filters: (e.filters && typeof e.filters === 'object' ? e.filters : {}) as Record<
      string,
      string[]
    >,
    time_cuts: arr<string>(e.time_cuts),
    period: str(e.period) || null,
    grain: (str(e.grain) || null) as ExploreHandoff['grain'],
  };
}

function exploreOf(block: Block, ctx: Ctx): (() => void) | undefined {
  const handoff = exploreHandoff(block);
  return handoff && ctx.onOpenExplore ? () => ctx.onOpenExplore!(handoff) : undefined;
}

const CHART_LABEL: Record<string, string> = {
  line: 'Đường',
  bar: 'Cột',
  area: 'Vùng',
  pie: 'Tròn',
  scatter: 'Phân tán',
  composed: 'Kết hợp',
};

function ChartBlock({ block, ctx }: { block: Block; ctx: Ctx }) {
  const spec = block.spec as ChartSpec | undefined;
  // The types the same rows fit, checked by the server (blocks.fitting_charts): changing one
  // redraws the chart from its own data, nothing is asked again (WrenAI's chart adjustment).
  const asDocument = ctx.variant === 'document';
  const alternatives = asDocument
    ? []
    : arr<string>(block.alternatives).filter((t) => t in CHART_LABEL);
  const [chosen, setChosen] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  // Points the reader left out of this chart (E3 "Loại bỏ điểm này"): hidden here, not re-read.
  const [hidden, setHidden] = useState<string[]>([]);
  // A pick is let go by a click outside the chart and its menu, or by Esc.
  const area = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (picked === null) return;
    const away = (e: MouseEvent) => {
      if (area.current && !area.current.contains(e.target as Node)) setPicked(null);
    };
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && setPicked(null);
    document.addEventListener('mousedown', away);
    document.addEventListener('keydown', esc);
    return () => {
      document.removeEventListener('mousedown', away);
      document.removeEventListener('keydown', esc);
    };
  }, [picked]);
  if (!spec || !Array.isArray(spec.data)) return null;
  const type = (chosen ?? spec.chart_type) as ChartSpec['chart_type'];
  const carried = blockData(block)!;
  const { title } = carried;
  const measure = spec.y_keys[0] ?? '';
  const categoryOf = (row: Record<string, unknown>) => String(row[spec.x_key] ?? '');
  const data = hidden.length
    ? spec.data.filter((row) => !hidden.includes(categoryOf(row)))
    : spec.data;
  const points = data.map((row) => ({
    category: categoryOf(row),
    value: num(row[measure]),
    series: spec.y_keys.map((k) => ({ name: k, value: num(row[k]) })),
  }));
  const timeAxis = points.length > 0 && periodOf(points[0].category) !== null;
  const ask = ctx.onAsk;
  const shown: ChartSpec = {
    ...spec,
    data,
    chart_type: type,
    // The server's series keep their axes (DA-01: a second unit on the right axis).
    ...(type === 'composed' && {
      series:
        spec.series ??
        spec.y_keys.map((key, i) => ({
          key,
          type: i === 0 ? ('bar' as const) : ('line' as const),
        })),
    }),
  };
  return (
    <div ref={area} className="flex flex-col gap-da-xs">
      {alternatives.length > 1 && (
        <div role="group" aria-label="Kiểu biểu đồ" className="flex flex-wrap gap-da-xs">
          {alternatives.map((t) => (
            <Button
              key={t}
              kind="secondary"
              size="sm"
              aria-pressed={t === type}
              onClick={() => setChosen(t)}
              className={`h-auto rounded-md border px-da-sm py-[2px] da-caption ${
                t === type
                  ? 'border-primary bg-primary/10 text-foreground'
                  : 'border-border text-muted-foreground'
              }`}
            >
              {CHART_LABEL[t]}
            </Button>
          ))}
        </div>
      )}
      <ResultCard
        key={type}
        title={title}
        // The reading was computed over every row: with points left out it no longer describes
        // the chart, so it waits until they are back.
        subtitle={(!hidden.length && str(block.insight)) || undefined}
        // The card's header carries the title: drawn again inside the chart it showed twice.
        chart={{ ...shown, title: '' }}
        columns={[spec.x_key, ...spec.y_keys]}
        rows={data}
        rowCount={data.length}
        reading={[]}
        queryRunId={arr<string>(block.query_run_ids)[0] ?? null}
        onExportCsv={blockCsv(ctx, carried)}
        onSaveToSession={ctx.onSaveToSession}
        onOpenExplore={exploreOf(block, ctx)}
        // A second click on the picked point lets it go.
        onPick={asDocument ? undefined : (c) => setPicked((p) => (p === c ? null : c))}
        selected={picked}
        variant={ctx.variant}
      />
      {hidden.length > 0 && (
        <p className="m-0 flex flex-wrap items-center gap-da-sm text-muted-foreground da-caption">
          Đã ẩn {hidden.join(', ')}.
          <Button
            kind="ghost"
            size="sm"
            className="h-auto px-0 py-0 text-primary underline-offset-2 hover:underline"
            onClick={() => setHidden([])}
          >
            Hiện lại
          </Button>
        </p>
      )}
      {!asDocument && (
        <PointMenu
          axis={spec.x_key}
          measure={measure}
          unit={str(block.unit) || undefined}
          points={points}
          picked={picked}
          onPick={setPicked}
          onFilter={
            ask && ((c) => ask(filterQuestion(measure, ctx.question || title, spec.x_key, c)))
          }
          onExclude={
            points.length > 1
              ? (c) => {
                  setHidden((h) => [...h, c]);
                  setPicked(null);
                }
              : undefined
          }
          onWhy={ask && ((c) => ask(whyQuestion(measure, spec.x_key, points, c, timeAxis)))}
        />
      )}
      <TrustNote block={block} />
    </div>
  );
}

function TableBlock({ block, ctx }: { block: Block; ctx: Ctx }) {
  const table = tableOf(block);
  return (
    <div className="flex flex-col gap-da-xs">
      <ResultCard
        {...table}
        chart={null}
        rowCount={num(block.row_count)}
        reading={[]}
        queryRunId={arr<string>(block.query_run_ids)[0] ?? null}
        onExportCsv={blockCsv(ctx, table)}
        onSaveToSession={ctx.onSaveToSession}
        onOpenExplore={exploreOf(block, ctx)}
        variant={ctx.variant}
      />
      <TrustNote block={block} />
    </div>
  );
}

/** AL-08: possible causes, the one place an answer names one. Unchecked, each has no number; its
 *  "Kiểm tra" asks the question that would check it, as a follow-up turn. */
function HypothesisBlock({ block, ctx }: { block: Block; ctx: Ctx }) {
  const items = arr<Record<string, unknown>>(block.items);
  return (
    <section
      className="flex flex-col gap-da-xs"
      data-testid="hypothesis-block"
      aria-label="Giả thuyết"
    >
      <span className="inline-flex items-center gap-da-xs text-muted-foreground da-caption">
        <Icon name="sparkles" size={12} className="text-primary" />
        Giả thuyết · chưa kiểm tra
      </span>
      <ul className="m-0 flex list-none flex-col gap-da-xs p-0">
        {items.map((item, i) => (
          <li
            key={i}
            className="flex items-start justify-between gap-da-sm rounded-md border border-border px-da-md py-da-sm"
          >
            <span className="text-foreground">{str(item.text)}</span>
            {ctx.onAsk && str(item.check) && (
              <Button
                kind="secondary"
                size="sm"
                className="h-auto shrink-0 px-da-sm py-[2px] da-caption"
                onClick={() => ctx.onAsk?.(str(item.check))}
                title={str(item.check)}
              >
                Kiểm tra
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** AL-08: actions the numbers suggest, advisory: what, when, what to watch. */
function RecommendationBlock({ block }: { block: Block }) {
  const items = arr<Record<string, unknown>>(block.items);
  return (
    <section
      className="flex flex-col gap-da-xs"
      data-testid="recommendation-block"
      aria-label="Khuyến nghị"
    >
      <span className="inline-flex items-center gap-da-xs text-muted-foreground da-caption">
        <Icon name="info" size={12} className="text-primary" />
        Khuyến nghị · để tham khảo
      </span>
      <ul className="m-0 flex flex-col gap-da-xs pl-da-md">
        {items.map((item, i) => (
          <li key={i} className="text-foreground">
            {str(item.action)}
            {str(item.condition) && (
              <span className="text-muted-foreground"> · khi {str(item.condition)}</span>
            )}
            {str(item.watch) && (
              <span className="text-muted-foreground"> · theo dõi {str(item.watch)}</span>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

const VERDICT: Record<string, { label: string; icon: IconName; tone: string }> = {
  agree: { label: 'Khớp', icon: 'check', tone: 'text-success' },
  authority: { label: 'Lệch · theo chỉ số chuẩn', icon: 'compare', tone: 'text-warning' },
  conflict: { label: 'Lệch · chưa rõ số nào đúng', icon: 'alert', tone: 'text-warning' },
  not_comparable: { label: 'Chưa so được', icon: 'info', tone: 'text-muted-foreground' },
};

/** AE-13: a document's figure checked against the data's (worker_agent/documents/reconcile.py).
 *  The server wrote the sentence and the note; this draws the verdict, the two sources and, on
 *  request, the rules, assumptions and what is left open. */
function ReconciliationBlock({ block, ctx }: { block: Block; ctx: Ctx }) {
  const [open, setOpen] = useState(ctx.variant === 'document');
  const note = (block.note ?? {}) as Record<string, unknown>;
  const verdict = VERDICT[str(note.verdict)] ?? VERDICT.not_comparable;
  const sources = arr<Record<string, unknown>>(note.sources);
  const details = [
    ...arr<unknown>(note.rules),
    ...arr<unknown>(note.assumptions).map((a) => `Giả định: ${String(a)}`),
    ...arr<unknown>(note.open).map((o) => `Chưa so được: ${String(o)}`),
  ].map(String);
  return (
    <section
      className="flex flex-col gap-da-xs rounded-md border border-border px-da-md py-da-sm"
      data-testid="reconciliation-block"
      aria-label={str(block.title) || 'Đối chiếu nguồn'}
    >
      <span className="inline-flex items-center gap-da-xs da-label">
        <Icon name={verdict.icon} size={14} className={verdict.tone} />
        {str(block.title) || 'Đối chiếu nguồn'} · {verdict.label}
      </span>
      <MarkdownContent
        text={str(block.content)}
        citations={ctx.citations}
        onOpenCitation={ctx.onOpenCitation}
      />
      {sources.length > 0 && (
        <ul className="m-0 flex flex-col gap-da-xs pl-da-md da-body-small text-muted-foreground">
          {sources.map((s) => (
            <li key={str(s.figure_id)}>
              {str(s.label)}: {str(s.value)} {str(s.unit_normalized)}
              {str(s.period_normalized) && ` · ${str(s.period_normalized)}`}
              {s.wins === true && ' · được dùng'}
            </li>
          ))}
        </ul>
      )}
      {details.length > 0 && (
        <>
          <Button
            wrap
            kind="ghost"
            size="sm"
            onClick={() => setOpen((o) => !o)}
            aria-expanded={open}
            className="h-auto justify-start gap-da-xs px-0 py-0 text-left text-muted-foreground da-caption"
          >
            <Icon name={open ? 'chevron-down' : 'chevron-right'} size={12} />
            Cách đối chiếu ({details.length})
          </Button>
          {open && (
            <ul className="m-0 list-disc pl-da-lg da-body-small text-foreground">
              {details.map((d) => (
                <li key={d}>{d}</li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}

/** AL-06: a statistical test's result, drawn apart from the figures: its rows, the method and
 *  the note that it is an inference (correlation is not cause), never a kpi or a chart. */
function InferenceBlock({ block, ctx }: { block: Block; ctx: Ctx }) {
  const method = str(block.method);
  return (
    <div className="flex flex-col gap-da-xs" data-testid="inference-block">
      <span className="inline-flex items-center gap-da-xs text-muted-foreground da-caption">
        <Icon name="sparkles" size={12} className="text-primary" />
        {method ? `Suy luận thống kê · ${method}` : 'Suy luận thống kê'}
      </span>
      <TableBlock block={{ ...block, trust_label: '' }} ctx={ctx} />
      <Callout block={{ tone: 'info', content: str(block.note) }} ctx={ctx} />
    </div>
  );
}

const TONE_ICON: Record<string, { icon: IconName; className: string }> = {
  positive: { icon: 'trending-up', className: 'text-success' },
  negative: { icon: 'trending-down', className: 'text-error' },
  neutral: { icon: 'sparkles', className: 'text-primary' },
};

function Insights({ block, ctx }: { block: Block; ctx: Ctx }) {
  return (
    <section aria-label={str(block.title) || 'Nhận định'} className="flex flex-col gap-da-sm">
      <span className="text-foreground da-label">{str(block.title) || 'Nhận định'}</span>
      <ul className="m-0 flex list-none flex-col gap-da-sm p-0">
        {arr<Block>(block.items).map((item, i) => {
          const tone = TONE_ICON[str(item.tone)] ?? TONE_ICON.neutral;
          return (
            <li key={i} className="flex items-start gap-da-sm">
              <Icon name={tone.icon} size={14} className={`mt-[3px] shrink-0 ${tone.className}`} />
              <MarkdownContent
                text={str(item.text)}
                citations={ctx.citations}
                onOpenCitation={ctx.onOpenCitation}
              />
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Callout({ block, ctx }: { block: Block; ctx: Ctx }) {
  const warning = block.tone === 'warning';
  return (
    <aside
      role="note"
      className={`flex items-start gap-da-sm rounded-md border px-da-md py-da-sm ${
        warning ? 'border-warning/30 bg-warning-subtle' : 'border-border bg-subtle'
      }`}
    >
      <Icon
        name={warning ? 'alert' : 'info'}
        size={14}
        className={`mt-[3px] shrink-0 ${warning ? 'text-warning' : 'text-primary'}`}
      />
      <div className="flex flex-col gap-da-xs">
        {str(block.title) && <span className="text-foreground da-label">{str(block.title)}</span>}
        <MarkdownContent
          text={str(block.content)}
          citations={ctx.citations}
          onOpenCitation={ctx.onOpenCitation}
        />
      </div>
    </aside>
  );
}

// A report is read on paper too: what is folded in the chat is open there.
function CodeBlock({ block, ctx }: { block: Block; ctx: Ctx }) {
  const [open, setOpen] = useState(ctx.variant === 'document');
  const code = str(block.content);
  return (
    <section className="rounded-md border border-border">
      <Button
        wrap
        kind="ghost"
        size="sm"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="h-auto w-full justify-start gap-da-sm rounded-none px-da-md py-da-sm text-left text-foreground da-label"
      >
        <Icon name={open ? 'chevron-down' : 'chevron-right'} size={14} />
        {str(block.title) || 'Cách tính (Python)'}
      </Button>
      {open && (
        <div className="relative border-t border-border">
          <Button
            kind="ghost"
            size="sm"
            icon="copy"
            aria-label="Sao chép code"
            onClick={() => void navigator.clipboard?.writeText(code)}
            className="absolute right-da-sm top-da-sm size-7 min-w-7 px-0 text-muted-foreground"
          />
          <pre className="m-0 overflow-x-auto p-da-md da-caption">
            <code>{code}</code>
          </pre>
        </div>
      )}
    </section>
  );
}

function Unknown({ block }: { block: Block }) {
  return (
    <pre className="m-0 overflow-x-auto rounded-md border border-border p-da-md text-muted-foreground da-caption">
      {JSON.stringify(block, null, 2)}
    </pre>
  );
}

const RENDERERS: Record<string, (block: Block, ctx: Ctx) => ReactNode> = {
  markdown: (b, ctx) => (
    <MarkdownContent
      text={str(b.content)}
      citations={ctx.citations}
      onOpenCitation={ctx.onOpenCitation}
      outlined={ctx.variant === 'document'}
    />
  ),
  kpi: (b) => <Kpis block={b} />,
  chart: (b, ctx) => <ChartBlock block={b} ctx={ctx} />,
  table: (b, ctx) => <TableBlock block={b} ctx={ctx} />,
  insights: (b, ctx) => <Insights block={b} ctx={ctx} />,
  // A callout with a heading and nothing under it ("Lưu ý:" alone) was drawn as an empty box.
  callout: (b, ctx) => (str(b.content).trim() ? <Callout block={b} ctx={ctx} /> : null),
  code: (b, ctx) => <CodeBlock block={b} ctx={ctx} />,
  inference: (b, ctx) => <InferenceBlock block={b} ctx={ctx} />,
  hypothesis: (b, ctx) => <HypothesisBlock block={b} ctx={ctx} />,
  recommendation: (b) => <RecommendationBlock block={b} />,
  reconciliation: (b, ctx) => <ReconciliationBlock block={b} ctx={ctx} />,
  caveats: (b) => <CaveatsBlock items={arr<unknown>(b.items).map(String)} />,
  // The next questions are drawn under the answer from the answer's follow_ups.
  follow_ups: () => null,
};

/** One block, drawn as its own component: a renderer that throws does so inside BlockBoundary,
 *  not in ComposedBlocks, so the other blocks of the answer stay. */
function ComposedBlock({ block, index, ctx }: { block: Block; index: number; ctx: Ctx }) {
  const type = str(block.type);
  const render = RENDERERS[type];
  const node = render ? render(block, ctx) : <Unknown block={block} />;
  if (node === null) return null;
  return (
    <div key={str(block.id) || `${type}-${index}`} data-testid="answer-block" data-type={type}>
      {node}
    </div>
  );
}

export function ComposedBlocks({ blocks, ...ctx }: { blocks: AnswerBlockView[] } & Ctx) {
  return (
    <MixedTrust.Provider value={trustLabels(blocks as Block[]).size > 1}>
      <div className="flex flex-col gap-da-lg">
        {blocks.map((raw, i) => {
          const block = raw as Block;
          return (
            <BlockBoundary key={str(block.id) || `${str(block.type)}-${i}`}>
              <ComposedBlock block={block} index={i} ctx={ctx} />
            </BlockBoundary>
          );
        })}
      </div>
    </MixedTrust.Provider>
  );
}

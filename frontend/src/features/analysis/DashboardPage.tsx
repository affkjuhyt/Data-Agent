import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Input } from '../../design-system/Input';
import { BuildBoard, YourBoards } from './DashboardBoards';
import { StatusChip } from '../../design-system/StatusChip';
import { folds } from '../../lib/fold';
import { formatCompact, formatPercent } from '../../lib/formatVN';
import { type KpiTile, getKpiBoard, whyQuestion } from '../../lib/v1/kpiBoard';
import { listCatalogMetrics, type CatalogMetric } from '../../lib/v1/metricCatalog';
import { useV1 } from '../../lib/v1/useV1';

/*
 * The analysis board: the Data Space's certified metrics, each asked as a question, with its
 * latest complete month, the change from the month before and the last twelve months (AN-11,
 * lib/v1/kpiBoard: read through the explorer; a month the data stops in, or a total newer than
 * one of its parts, is named instead of shown). A moved metric also asks why it moved. A pin and
 * a refresh schedule are sessions' (Lưu vào phiên → Phiên mới).
 */
const SEARCH_AFTER = 6;

function askQuestion(name: string): string {
  return `Cho tôi ${name}`;
}

function matchesQuery(metric: CatalogMetric, query: string): boolean {
  return folds(`${metric.name} ${metric.code}`, query);
}

function CertifiedMetricCard({
  metric,
  tile,
  loading,
  onAsk,
  onAskWhy,
  onDefine,
}: {
  metric: CatalogMetric;
  tile: KpiTile | undefined;
  loading: boolean;
  onAsk: () => void;
  onAskWhy: (question: string) => void;
  onDefine: () => void;
}) {
  const why = tile ? whyQuestion(metric.name, tile) : null;
  return (
    <article className="flex h-full flex-col items-start gap-da-sm rounded-lg border border-border bg-card p-da-xl">
      <span className="text-muted-foreground da-caption">{metric.code}</span>
      <span className="text-foreground da-heading-3">{metric.name}</span>
      <Figure tile={tile} loading={loading} />
      <StatusChip tone="success">Chứng nhận</StatusChip>
      {metric.usage_text && (
        <span className="text-muted-foreground da-caption">{metric.usage_text}</span>
      )}
      <div className="mt-auto flex flex-wrap items-center gap-da-sm pt-da-sm">
        <Button kind="primary" size="sm" onClick={onAsk}>
          Hỏi chỉ số này
        </Button>
        <Button kind="ghost" size="sm" onClick={onDefine}>
          Xem định nghĩa
        </Button>
        {why && (
          <Button kind="ghost" size="sm" onClick={() => onAskWhy(why)}>
            Vì sao thay đổi?
          </Button>
        )}
      </div>
    </article>
  );
}

export default function DashboardPage() {
  const { navigate } = useAppState();
  const metrics = useV1(['listCatalogMetrics'], listCatalogMetrics);
  const [query, setQuery] = useState('');

  // Hỏi đáp asks ?q= once on arrival (AskDataPage), as Trang chủ's bar hands over.
  const handOver = (question: string) => {
    window.history.replaceState(null, '', `/analysis/ask?q=${encodeURIComponent(question)}`);
    navigate('analysis', 'ASK');
  };
  const ask = (name: string) => handOver(askQuestion(name));

  return (
    <div className="flex flex-col gap-[20px] px-da-3xl py-da-xl max-[767px]:px-da-lg">
      <PageHeader
        title="Dashboard"
        description="Các chỉ số đã chứng nhận của Data Space này, với số tháng gần nhất. Hỏi một chỉ số để xem chi tiết."
      />
      <BuildBoard onAsk={handOver} />
      <YourBoards onOpen={(id) => navigate('analysis', 'SESSIONS', id)} />
      <AsyncRegion state={metrics} what="chỉ số">
        {(page) => {
          const certified = page.items.filter((metric) => metric.status === 'certified');
          if (certified.length === 0) {
            return (
              <EmptyState
                icon="chart"
                title="Chưa có chỉ số để hỏi"
                description="Khi một chỉ số được chứng nhận, bạn hỏi giá trị của nó ở đây."
                action={
                  <Button kind="secondary" onClick={() => navigate('data', 'METRIC_CATALOG')}>
                    Mở danh mục chỉ số
                  </Button>
                }
              />
            );
          }
          const searchable = certified.length > SEARCH_AFTER;
          const shown =
            searchable && query.trim()
              ? certified.filter((metric) => matchesQuery(metric, query))
              : certified;
          return (
            <div className="flex flex-col gap-da-lg">
              {searchable && (
                <Input
                  className="w-[300px] max-[639px]:w-full"
                  icon="search"
                  type="search"
                  placeholder="Tìm theo tên hoặc mã…"
                  aria-label="Tìm chỉ số"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                />
              )}
              {shown.length === 0 ? (
                <p className="text-muted-foreground da-body">Không có chỉ số khớp.</p>
              ) : (
                <Board
                  certified={certified}
                  shown={shown}
                  onAsk={ask}
                  onAskWhy={handOver}
                  onDefine={(id) => navigate('data', 'METRIC', id)}
                />
              )}
            </div>
          );
        }}
      </AsyncRegion>
    </div>
  );
}

function Board({
  certified,
  shown,
  onAsk,
  onAskWhy,
  onDefine,
}: {
  certified: CatalogMetric[];
  shown: CatalogMetric[];
  onAsk: (name: string) => void;
  onAskWhy: (question: string) => void;
  onDefine: (id: string) => void;
}) {
  // Every certified metric's figures, read once: a search narrows the cards, not the reads.
  const ids = certified.map((m) => m.id);
  const board = useV1(['kpiBoard', ...ids], () => getKpiBoard(certified));
  return (
    <ul
      aria-label="Chỉ số đã chứng nhận"
      className="grid grid-cols-3 gap-da-lg max-[1023px]:grid-cols-2 max-[767px]:grid-cols-1"
    >
      {shown.map((metric) => (
        <li key={metric.id} className="h-full">
          <CertifiedMetricCard
            metric={metric}
            tile={board.data?.get(metric.code)}
            loading={!board.data && !board.error}
            onAsk={() => onAsk(metric.name)}
            onAskWhy={onAskWhy}
            onDefine={() => onDefine(metric.id)}
          />
        </li>
      ))}
    </ul>
  );
}

function Figure({ tile, loading }: { tile: KpiTile | undefined; loading: boolean }) {
  if (!tile || tile.value === null) {
    return (
      <span className="text-muted-foreground da-caption">
        {loading ? 'Đang đọc số…' : 'Chưa đọc được số theo tháng'}
      </span>
    );
  }
  const up = tile.change !== null && tile.change > 0;
  const down = tile.change !== null && tile.change < 0;
  return (
    <span className="flex w-full flex-col gap-da-xs" aria-label={`Số tháng ${tile.period}`}>
      <span className="flex items-baseline gap-da-sm">
        <span className="text-foreground da-heading-2 tabular-nums">
          {formatCompact(tile.value)}
        </span>
        <span className="text-muted-foreground da-caption">tháng {tile.period}</span>
      </span>
      {tile.change !== null && (
        <span className="text-muted-foreground da-caption tabular-nums">
          {up ? '▲' : down ? '▼' : '■'} {formatPercent(Math.abs(tile.change))} so với tháng{' '}
          {tile.previous_period}
        </span>
      )}
      <Spark values={tile.series} />
      {tile.partial_note && (
        <span className="text-muted-foreground da-caption">{tile.partial_note}</span>
      )}
    </span>
  );
}

/** The last months as small bars, scaled to their own range. */
function Spark({ values }: { values: number[] }) {
  if (values.length < 2) return null;
  const max = Math.max(...values.map(Math.abs)) || 1;
  return (
    <svg viewBox={`0 0 ${values.length * 6} 24`} className="h-[24px] w-full" aria-hidden="true">
      {values.map((v, i) => {
        const h = Math.max(1, (Math.abs(v) / max) * 24);
        return (
          <rect
            key={i}
            x={i * 6}
            y={24 - h}
            width={4}
            height={h}
            className={i === values.length - 1 ? 'fill-primary' : 'fill-muted-foreground/40'}
          />
        );
      })}
    </svg>
  );
}

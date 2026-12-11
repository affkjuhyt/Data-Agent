import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { EmptyState } from '../../design-system/EmptyState';
import { StatusDot } from '../../design-system/StatusDot';
import { formatCompact, formatPercent } from '../../lib/formatVN';
import { type KpiTile, getKpiBoard, whyQuestion } from '../../lib/v1/kpiBoard';
import { type CatalogMetric, listCatalogMetrics } from '../../lib/v1/metricCatalog';
import { useV1 } from '../../lib/v1/useV1';

/*
 * The analysis board: the Data Space's certified metrics, each opening its definition, with its
 * latest complete month, the change from the month before and the last twelve months (AN-11,
 * lib/v1/kpiBoard: read through the explorer, a month the data stops in is named, not shown).
 * A pin and a refresh schedule still need the dashboard API.
 */
export default function DashboardPage() {
  const { navigate } = useAppState();
  const metrics = useV1(['listCatalogMetrics'], listCatalogMetrics);
  return (
    <div className="flex flex-col gap-[20px] px-da-3xl py-da-xl max-[767px]:px-da-lg">
      <PageHeader
        title="Dashboard"
        description="Các chỉ số đã chứng nhận của Data Space này. Bấm một thẻ để mở định nghĩa."
      />
      <AsyncRegion state={metrics} what="chỉ số">
        {(page) => {
          const certified = page.items.filter((metric) => metric.status === 'certified');
          if (certified.length === 0) {
            return (
              <EmptyState
                icon="chart"
                title="Chưa có chỉ số đã chứng nhận"
                description="Khi một chỉ số được chứng nhận, nó hiện ở đây."
              />
            );
          }
          return (
            <Board
              metrics={certified}
              onOpen={(id) => navigate('data', 'METRIC', id)}
              onAsk={(question) => {
                // Hỏi đáp asks ?q= once on arrival (AskDataPage), as Trang chủ's bar hands over.
                window.history.replaceState(
                  null,
                  '',
                  `/analysis/ask?q=${encodeURIComponent(question)}`,
                );
                navigate('analysis', 'ASK');
              }}
            />
          );
        }}
      </AsyncRegion>
    </div>
  );
}

function Board({
  metrics,
  onOpen,
  onAsk,
}: {
  metrics: CatalogMetric[];
  onOpen: (id: string) => void;
  onAsk: (question: string) => void;
}) {
  const ids = metrics.map((m) => m.id);
  // The cards show at once; the figures follow when the explorer has read them.
  const board = useV1(['kpiBoard', ...ids], () => getKpiBoard(metrics));
  const tiles = board.data;
  return (
    <ul className="grid grid-cols-3 gap-da-lg max-[1023px]:grid-cols-2 max-[767px]:grid-cols-1">
      {metrics.map((metric) => {
        const tile = tiles?.get(metric.code);
        const why = tile ? whyQuestion(metric.name, tile) : null;
        return (
          <li
            key={metric.id}
            className="flex flex-col rounded-lg border border-border bg-card hover:border-border-strong"
          >
            <button
              type="button"
              onClick={() => onOpen(metric.id)}
              className="flex h-full w-full flex-col items-start gap-da-sm p-da-xl text-left"
            >
              <span className="text-muted-foreground da-caption">{metric.code}</span>
              <span className="text-foreground da-heading-3">{metric.name}</span>
              <Figure tile={tile} loading={!tiles && !board.error} />
              <StatusDot tone="success">Chứng nhận</StatusDot>
              {metric.usage_text && (
                <span className="text-muted-foreground da-caption">{metric.usage_text}</span>
              )}
            </button>
            {why && (
              // Elton's dashboards end in a question: the agent explains the move it shows.
              <button
                type="button"
                onClick={() => onAsk(why)}
                className="mx-da-xl mb-da-lg self-start text-primary da-caption hover:underline"
              >
                Vì sao thay đổi?
              </button>
            )}
          </li>
        );
      })}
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

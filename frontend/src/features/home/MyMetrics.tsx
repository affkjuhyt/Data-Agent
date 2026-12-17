import { Button } from '../../design-system/Button';
import { KpiCard } from '../../design-system/KpiCard';
import { StatusChip } from '../../design-system/StatusChip';
import { cn } from '../../lib/utils';
import type { MyMetric } from '../../lib/v1/home';

/*
 * "Chỉ số của bạn" of "v3.1 · Trang chủ" (2132:15338): the metrics the viewer follows, three
 * across — value, how it moved, why in one line and the last periods as small bars, coloured by
 * whether the move is good. The card's action asks that metric for its number. The definition
 * stays a text action. With none followed, one sentence points at the question bar — the value
 * is never invented, and a metric with no value is left out.
 */
const EMPTY = 'Gõ một câu hỏi vào thanh phía trên để hỏi một số.';

function metricName(metric: MyMetric): string {
  return (metric.label || metric.short_label)
    .replace(/@/g, '')
    .replace(/[{}]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

export function MyMetrics({
  metrics,
  onAsk,
  onOpen,
}: {
  metrics: MyMetric[];
  onAsk: (question: string) => void;
  onOpen: (metricId: string) => void;
}) {
  const shown = metrics
    .map((metric) => ({ metric, name: metricName(metric) }))
    .filter((row) => row.name !== '' && row.metric.value.trim() !== '')
    .slice(0, 3);
  if (shown.length === 0) {
    return (
      <section aria-label="Chỉ số của bạn">
        <p className="text-muted-foreground da-body">{EMPTY}</p>
      </section>
    );
  }
  return (
    <section
      aria-label="Chỉ số của bạn"
      className="grid grid-cols-3 gap-da-lg max-[1023px]:grid-cols-1"
    >
      {shown.map(({ metric: m, name }) => (
        <KpiCard
          key={m.metric_id}
          label={m.label}
          value={m.value}
          delta={m.delta}
          status={m.certified ? <StatusChip tone="success">Chứng nhận</StatusChip> : undefined}
        >
          {m.note && <span className="text-muted-foreground da-caption">{m.note}</span>}
          {m.series.length > 0 && (
            <Bars series={m.series} bad={!m.delta.good && m.delta.direction !== 'flat'} />
          )}
          <span className="flex flex-wrap items-center gap-da-md">
            <Button
              kind="secondary"
              size="sm"
              aria-label={`Hỏi chỉ số này, ${name}`}
              onClick={() => onAsk(`${name} là bao nhiêu?`)}
            >
              Hỏi chỉ số này
            </Button>
            <Button
              kind="ghost"
              size="sm"
              aria-label={`Xem định nghĩa ${name}`}
              onClick={() => onOpen(m.metric_id)}
              className="h-auto px-0 py-0 text-primary da-body-strong underline-offset-2 hover:underline"
            >
              Xem định nghĩa
            </Button>
            {m.why && (
              // AN-11: the move the card shows, asked as the Dashboard's cards ask it.
              <Button
                kind="ghost"
                size="sm"
                onClick={() => onAsk(m.why!)}
                className="h-auto px-0 py-0 text-primary da-body-strong underline-offset-2 hover:underline"
              >
                Vì sao thay đổi?
              </Button>
            )}
          </span>
        </KpiCard>
      ))}
    </section>
  );
}

function Bars({ series, bad }: { series: number[]; bad: boolean }) {
  const min = Math.min(...series);
  const max = Math.max(...series);
  return (
    <span aria-hidden className="flex h-5 items-end gap-[3px]">
      {series.map((v, i) => (
        <span
          key={i}
          className={cn('w-[9px] rounded-[1px]', bad ? 'bg-warning' : 'bg-muted-foreground')}
          style={{ height: `${max === min ? 50 : 30 + ((v - min) / (max - min)) * 70}%` }}
        />
      ))}
    </span>
  );
}

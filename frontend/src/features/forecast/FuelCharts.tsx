import type React from 'react';
import {
  Bar,
  CartesianGrid,
  Cell,
  ComposedChart,
  ResponsiveContainer,
  Scatter,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { formatWhole, type ForecastLedgerRow } from '../../lib/v1/forecast';
import { dayMonth, dayMonthPadded, hasInterval } from './fuelParts';

/*
 * The ledger chart of the fuel-price ledger, drawn with token colours only: its medians and
 * intervals against the published prices (2424:15479).
 */

const AXIS = 'var(--muted-foreground)';

const tooltipStyle: React.CSSProperties = {
  background: 'var(--card)',
  border: '1px solid var(--border)',
  borderRadius: 'var(--radius-md)',
  boxShadow: 'var(--shadow-md)',
  fontSize: 12,
  color: 'var(--foreground)',
};

/* ─── Sổ dự báo ─────────────────────────────────────────────────────── */

interface LedgerChartRow {
  label: string;
  band95: [number, number];
  band80: [number, number];
  median: number;
  actual?: number;
  missed: boolean;
}

/** Oldest first, as the chart reads left to right; only rows that carry both intervals. */
export function ledgerChartRows(rows: ForecastLedgerRow[]): LedgerChartRow[] {
  return [...rows]
    .filter((r) => hasInterval(r))
    .sort((a, b) => a.period_date.localeCompare(b.period_date))
    .map((r) => ({
      label: dayMonthPadded(r.period_date),
      band95: [r.lo95, r.hi95],
      band80: [r.lo80, r.hi80],
      median: r.median,
      actual: r.actual ?? undefined,
      missed: r.missed,
    }));
}

const tone = (missed: boolean) => (missed ? 'var(--error)' : 'var(--info)');

function MedianDot(props: { cx?: number; cy?: number; payload?: LedgerChartRow }) {
  const { cx, cy, payload } = props;
  if (cx === undefined || cy === undefined) return <g />;
  return (
    <circle
      cx={cx}
      cy={cy}
      r={3.5}
      fill="var(--card)"
      stroke={tone(!!payload?.missed)}
      strokeWidth={1.5}
    />
  );
}

function ActualDot(props: { cx?: number; cy?: number; payload?: LedgerChartRow }) {
  const { cx, cy, payload } = props;
  if (cx === undefined || cy === undefined || payload?.actual === undefined) return <g />;
  return (
    <circle cx={cx} cy={cy} r={3} fill={payload.missed ? 'var(--error)' : 'var(--foreground)'} />
  );
}

const ledgerTooltip = (value: unknown) =>
  Array.isArray(value)
    ? `${formatWhole(Number(value[0]))} – ${formatWhole(Number(value[1]))}`
    : typeof value === 'number'
      ? formatWhole(value)
      : String(value ?? '');

export function LedgerChart({
  rows,
  productLabel,
}: {
  rows: ForecastLedgerRow[];
  productLabel: string;
}) {
  const data = ledgerChartRows(rows);
  const first = rows[rows.length - 1];
  const last = rows[0];
  return (
    <figure
      className="m-0 h-[180px] w-full"
      aria-label={`Sổ dự báo ${productLabel}${first && last ? ` từ ${dayMonth(first.period_date)} đến ${dayMonth(last.period_date)}` : ''}: trung vị, khoảng 80% và 95% của mỗi kỳ cạnh giá công bố`}
    >
      <ResponsiveContainer
        width="100%"
        height="100%"
        initialDimension={{ width: 1134, height: 180 }}
      >
        <ComposedChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--border)" vertical={false} />
          <XAxis
            xAxisId="wide"
            dataKey="label"
            stroke={AXIS}
            fontSize={11}
            axisLine={false}
            tickLine={false}
            interval="preserveStartEnd"
            minTickGap={36}
          />
          {/* The 80% box shares the period with the 95% whisker: a second, hidden axis lets the
              two bars overlap instead of standing side by side. */}
          <XAxis xAxisId="box" dataKey="label" hide />
          <YAxis
            stroke={AXIS}
            fontSize={11}
            axisLine={false}
            tickLine={false}
            width={44}
            domain={['auto', 'auto']}
            tickFormatter={(v: number) => formatWhole(v)}
          />
          <Tooltip contentStyle={tooltipStyle} formatter={(v: unknown) => ledgerTooltip(v)} />
          <Bar
            xAxisId="wide"
            dataKey="band95"
            name="Khoảng 95%"
            barSize={2}
            isAnimationActive={false}
          >
            {data.map((r) => (
              <Cell key={r.label} fill={tone(r.missed)} fillOpacity={0.5} />
            ))}
          </Bar>
          <Bar
            xAxisId="box"
            dataKey="band80"
            name="Khoảng 80%"
            barSize={12}
            isAnimationActive={false}
          >
            {data.map((r) => (
              <Cell key={r.label} fill={tone(r.missed)} fillOpacity={r.missed ? 0.45 : 0.35} />
            ))}
          </Bar>
          <Scatter
            xAxisId="wide"
            dataKey="median"
            name="Trung vị dự báo"
            shape={MedianDot}
            isAnimationActive={false}
          />
          <Scatter
            xAxisId="wide"
            dataKey="actual"
            name="Giá công bố"
            shape={ActualDot}
            isAnimationActive={false}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </figure>
  );
}

/** The legend of the ledger chart (2424:15458): whisker, box, hollow and filled dots, miss. */
export function LedgerLegend() {
  return (
    <ul className="flex flex-wrap items-center gap-da-xl" aria-label="Chú giải">
      <LegendItem label="Khoảng 95%">
        <span className="h-[10px] w-[2px] bg-info opacity-50" />
      </LegendItem>
      <LegendItem label="Khoảng 80%">
        <span className="size-[10px] bg-info opacity-35" />
      </LegendItem>
      <LegendItem label="Trung vị dự báo">
        <span className="size-[8px] rounded-full border-[1.5px] border-info bg-card" />
      </LegendItem>
      <LegendItem label="Giá công bố">
        <span className="size-[7px] rounded-full bg-foreground" />
      </LegendItem>
      <LegendItem label="Kỳ trượt">
        <span className="size-[10px] bg-error opacity-60" />
      </LegendItem>
    </ul>
  );
}

function LegendItem({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <li className="flex items-center gap-da-sm">
      <span className="flex h-[10px] w-[14px] items-center justify-center" aria-hidden>
        {children}
      </span>
      <span className="text-muted-foreground da-caption">{label}</span>
    </li>
  );
}

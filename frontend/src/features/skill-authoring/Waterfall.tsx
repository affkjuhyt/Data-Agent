import type { CSSProperties } from 'react';
import {
  Bar,
  BarChart,
  Cell,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { WaterfallBar } from '../../lib/v1/skillAuthoring';

/*
 * The waterfall of "P03 · Chạy kỹ năng · Phân rã biến động" (2293:18322): the two totals in
 * chart-6, increases in chart-3, decreases in chart-2. Each step floats on a transparent stack
 * from the running total. As in the frame, the value axis starts below the smaller total (a
 * change of 0,22 on 1,62 would be invisible from zero); the totals carry their values as labels
 * so nothing is read off a scale. Values and labels stay in text colours; the bar colour only
 * says up/down/total.
 */

const AXIS = 'var(--muted-foreground)';
const tooltipStyle: CSSProperties = {
  background: 'var(--card)',
  border: '1px solid var(--border)',
  borderRadius: 'var(--radius-md)',
  fontSize: 12,
  color: 'var(--foreground)',
  padding: '6px 8px',
};

const FILL = { total: 'var(--chart-6)', up: 'var(--chart-3)', down: 'var(--chart-2)' } as const;

interface Row {
  key: string;
  name: string;
  base: number;
  bar: number;
  label: string;
  fill: string;
}

function rowsOf(start: WaterfallBar, steps: WaterfallBar[], end: WaterfallBar): Row[] {
  let running = start.value;
  const floating = steps.map((step) => {
    const from = running;
    running += step.value;
    return {
      ...step,
      lo: Math.min(from, running),
      hi: Math.max(from, running),
      tone: step.value < 0 ? ('down' as const) : ('up' as const),
    };
  });
  const lowTotal = Math.min(start.value, end.value);
  const top = Math.max(start.value, end.value, ...floating.map((step) => step.hi));
  const span = Math.max(top - lowTotal, 0.0001);
  const axis = lowTotal - span * 0.55;
  const draft = [
    {
      name: start.label,
      lo: axis,
      hi: start.value,
      tone: 'total' as const,
      text: start.value_text,
    },
    ...floating.map((step) => ({
      name: step.label,
      lo: step.lo,
      hi: step.hi,
      tone: step.tone,
      text: step.value_text,
    })),
    { name: end.label, lo: axis, hi: end.value, tone: 'total' as const, text: end.value_text },
  ];
  // A step that dips below both totals would otherwise start under the cut axis.
  const shift = Math.min(0, ...draft.map((row) => row.lo - axis));
  return draft.map((row, index) => ({
    key: `${row.name}-${index}`,
    name: row.name,
    base: row.lo - axis - shift,
    bar: Math.max(row.hi - row.lo, 0),
    label: row.text,
    fill: FILL[row.tone],
  }));
}

function Tip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: ReadonlyArray<{ payload?: Row }>;
}) {
  const row = payload?.[0]?.payload;
  if (!active || !row) return null;
  return (
    <div style={tooltipStyle}>
      {row.name}: {row.label}
    </div>
  );
}

export function Waterfall({
  start,
  steps,
  end,
}: {
  start: WaterfallBar;
  steps: WaterfallBar[];
  end: WaterfallBar;
}) {
  const rows = rowsOf(start, steps, end);
  const width = Math.max(360, rows.length * 96);
  return (
    <figure
      className="m-0 w-full max-w-[820px] overflow-x-auto"
      aria-label={`Thác đóng góp từ ${start.label} ${start.value_text} đến ${end.label} ${end.value_text}`}
    >
      <ResponsiveContainer width={width} height={240}>
        <BarChart
          data={rows}
          margin={{ top: 20, right: 8, bottom: 0, left: 0 }}
          barCategoryGap="28%"
        >
          <XAxis
            dataKey="name"
            stroke={AXIS}
            fontSize={12}
            tickLine={false}
            interval={0}
            axisLine={{ stroke: 'var(--border)' }}
          />
          <YAxis hide domain={[0, 'dataMax']} />
          <Tooltip content={Tip} />
          <Bar dataKey="base" stackId="w" isAnimationActive={false}>
            {rows.map((row) => (
              <Cell key={`${row.key}-base`} fill="transparent" />
            ))}
          </Bar>
          <Bar dataKey="bar" stackId="w" minPointSize={2} isAnimationActive={false}>
            {rows.map((row) => (
              <Cell key={row.key} fill={row.fill} />
            ))}
            <LabelList dataKey="label" position="top" fontSize={12} fill="var(--foreground)" />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </figure>
  );
}

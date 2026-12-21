/**
 * Renders one chart_spec from the Visualization node. Eight chart types, all
 * fed from real result rows — the node never invents data, so neither can this.
 */
import { cloneElement, useState, type CSSProperties, type ReactElement } from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  PolarAngleAxis,
  PolarGrid,
  PolarRadiusAxis,
  Radar,
  RadarChart,
  RadialBar,
  RadialBarChart,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { MouseHandlerDataParam } from 'recharts';
import { formatCompact, formatNumber } from '../../../lib/formatVN';
import type { ChartSpec } from '../types';
import { chartColor } from './AnswerTheme';

// Axis ticks: compact units ("600M") so long amounts do not overflow the
// axis; tooltips keep the full number.
const tickFormatter = (v: unknown) =>
  typeof v === 'number'
    ? Math.abs(v) >= 10_000
      ? formatCompact(v)
      : formatNumber(v)
    : String(v ?? '');
const CHART_HEIGHT = 220;
const valueFormatter = (v: unknown) => (typeof v === 'number' ? formatNumber(v) : String(v ?? ''));

/** DA-01: the axis a series of a composed chart is drawn against when the server put a second unit
 *  on the right (one shared axis flattened the smaller series: a margin in % beside revenue in
 *  billions); undefined when the chart has one axis. */
export function yAxisOf(spec: ChartSpec, key: string): 'left' | 'right' | undefined {
  if (spec.chart_type !== 'composed' || !spec.series?.some((s) => s.axis === 'right'))
    return undefined;
  return spec.series.find((s) => s.key === key)?.axis === 'right' ? 'right' : 'left';
}

/** `onPick`: a point clicked — a bar, a point of a line or area, a slice — by its category on the
 *  x axis (the answer's "Đi sâu", UC-01-04, and the chat's point menu, E3). `selected` stays
 *  marked on the chart after the pointer leaves: a line, its dot, or the other bars dimmed. */
export function ChartRenderer({
  spec,
  onPick,
  selected,
  width,
}: {
  spec: ChartSpec;
  onPick?: (category: string) => void;
  selected?: string | null;
  /** A fixed width in px: ResponsiveContainer measures 0 while the browser lays out a print. */
  width?: number;
}) {
  const colors = Array.from({ length: 6 }, (_, i) => chartColor(i));
  const grid = 'var(--border)';
  const axis = 'var(--muted-foreground)';
  const tooltipStyle: CSSProperties = {
    background: 'var(--card)',
    border: '1px solid var(--border)',
    borderRadius: 'var(--radius-md)',
    boxShadow: 'var(--shadow-md)',
    fontSize: 12,
    color: 'var(--foreground)',
  };
  // The leave count remounts the tooltip, which then goes back to the picked point.
  const [left, setLeft] = useState(0);

  if (!Array.isArray(spec?.data) || spec.data.length === 0) return null;

  // A click anywhere over a category of a cartesian chart picks it, not only on the mark: a line's
  // point is a few pixels wide.
  // By the hovered label: on the dev cluster a click's activeIndex was 0 wherever it landed.
  const pickAt = (state: MouseHandlerDataParam) => {
    if (onPick && state.activeLabel !== undefined && state.activeLabel !== null)
      onPick(String(state.activeLabel));
  };
  // The accessibility layer keeps the plot in the tab order (arrow keys move the tooltip).
  // A click also focuses it; the frame below drops the browser outline and draws the token ring
  // only for keyboard focus.
  const clickable = onPick
    ? { onClick: pickAt, onMouseLeave: () => setLeft((n) => n + 1), style: { cursor: 'pointer' } }
    : {};

  // A print takes the page as it is when the dialog opens: a document's chart is drawn finished.
  const still = width ? { isAnimationActive: false } : {};

  const axisOf = (key: string) => yAxisOf(spec, key);
  const dual = axisOf(spec.y_keys[0] ?? '') !== undefined;

  const pickedIndex =
    selected == null
      ? -1
      : spec.data.findIndex((row) => String(row[spec.x_key] ?? '') === selected);
  const picked = pickedIndex < 0 ? undefined : spec.data[pickedIndex];
  // The picked point's values stay shown, not only while the pointer is over it.
  const pinned = picked
    ? { key: `${selected}-${left}`, active: true, defaultIndex: pickedIndex }
    : {};
  const dimmed = (row: Record<string, unknown>) => (picked && row !== picked ? 0.35 : 1);
  const marker = picked && (
    <>
      <ReferenceLine
        x={picked[spec.x_key] as string}
        stroke="var(--primary)"
        strokeDasharray="4 3"
      />
      {spec.y_keys.map((k, i) =>
        typeof picked[k] === 'number' ? (
          <ReferenceDot
            key={k}
            x={picked[spec.x_key] as string}
            y={picked[k] as number}
            r={5}
            {...(dual && { yAxisId: axisOf(k) })}
            fill={colors[i % colors.length]}
            stroke="var(--card)"
            strokeWidth={2}
          />
        ) : null,
      )}
    </>
  );
  // A bar chart's picked bar keeps its colour, the others fade.
  const barCells = (i: number) =>
    picked
      ? spec.data.map((row, j) => (
          <Cell key={j} fill={colors[i % colors.length]} fillOpacity={dimmed(row)} />
        ))
      : null;

  // Every member of a short category axis is labelled: recharts dropped the ones that would
  // overlap, so "United Kingdom" had a bar and no name. Long names lean instead.
  const fewMembers = spec.data.length <= 24;
  const longNames =
    fewMembers &&
    spec.data.length > 6 &&
    spec.data.some((row) => String(row[spec.x_key] ?? '').length > 9);
  const axes = (numericX = false) => (
    <>
      <CartesianGrid strokeDasharray="3 3" stroke={grid} vertical={false} />
      <XAxis
        dataKey={spec.x_key}
        type={numericX ? 'number' : 'category'}
        stroke={axis}
        fontSize={12}
        axisLine={false}
        tickLine={false}
        {...(!numericX && fewMembers && { interval: 0 })}
        {...(!numericX && longNames && { angle: -25, textAnchor: 'end', height: 56 })}
      />
      <YAxis
        {...(dual && { yAxisId: 'left' })}
        stroke={axis}
        fontSize={12}
        axisLine={false}
        tickLine={false}
        tickFormatter={tickFormatter}
        width={72}
      />
      {dual && (
        <YAxis
          yAxisId="right"
          orientation="right"
          stroke={axis}
          fontSize={12}
          axisLine={false}
          tickLine={false}
          tickFormatter={tickFormatter}
          width={56}
        />
      )}
      <Tooltip
        contentStyle={tooltipStyle}
        formatter={(v: unknown) => valueFormatter(v)}
        {...pinned}
      />
      {(spec.series?.length ?? spec.y_keys.length) > 1 && (
        <Legend iconType="square" iconSize={10} wrapperStyle={{ fontSize: 12, color: axis }} />
      )}
    </>
  );

  const body: ReactElement<{ width?: number; height?: number }> = (() => {
    switch (spec.chart_type) {
      case 'line':
        return (
          <LineChart data={spec.data} {...clickable}>
            {axes()}
            {spec.y_keys.map((k, i) => (
              <Line
                {...still}
                key={k}
                type="monotone"
                dataKey={k}
                stroke={colors[i % colors.length]}
                strokeWidth={2}
                dot={false}
              />
            ))}
            {marker}
          </LineChart>
        );
      case 'area':
        return (
          <AreaChart data={spec.data} {...clickable}>
            {axes()}
            {spec.y_keys.map((k, i) => (
              <Area
                {...still}
                key={k}
                type="monotone"
                dataKey={k}
                stroke={colors[i % colors.length]}
                fill={colors[i % colors.length]}
                fillOpacity={0.2}
              />
            ))}
            {marker}
          </AreaChart>
        );
      case 'pie':
        return (
          <PieChart onMouseLeave={() => setLeft((n) => n + 1)}>
            <Tooltip
              contentStyle={tooltipStyle}
              formatter={(v: unknown) => valueFormatter(v)}
              {...pinned}
            />
            <Pie
              {...still}
              data={spec.data}
              dataKey={spec.y_keys[0]}
              nameKey={spec.x_key}
              outerRadius={80}
              cursor={onPick ? 'pointer' : undefined}
              onClick={
                onPick
                  ? (entry: { payload?: Record<string, unknown> }) =>
                      onPick(String(entry.payload?.[spec.x_key] ?? ''))
                  : undefined
              }
            >
              {spec.data.map((row, i) => (
                <Cell key={i} fill={colors[i % colors.length]} fillOpacity={dimmed(row)} />
              ))}
            </Pie>
          </PieChart>
        );
      case 'scatter':
        return (
          <ScatterChart>
            <CartesianGrid strokeDasharray="3 3" stroke={grid} />
            <XAxis
              dataKey={spec.x_key}
              type="number"
              stroke={axis}
              fontSize={12}
              axisLine={false}
              tickLine={false}
            />
            <YAxis
              dataKey={spec.y_keys[0]}
              type="number"
              stroke={axis}
              fontSize={12}
              axisLine={false}
              tickLine={false}
              tickFormatter={tickFormatter}
              width={72}
            />
            <Tooltip contentStyle={tooltipStyle} cursor={{ strokeDasharray: '3 3' }} />
            <Scatter {...still} data={spec.data} fill={colors[0]} />
          </ScatterChart>
        );
      case 'radar':
        return (
          <RadarChart data={spec.data}>
            <PolarGrid stroke={grid} />
            <PolarAngleAxis dataKey={spec.x_key} stroke={axis} fontSize={12} />
            <PolarRadiusAxis stroke={axis} fontSize={12} />
            <Tooltip contentStyle={tooltipStyle} />
            {spec.y_keys.map((k, i) => (
              <Radar
                {...still}
                key={k}
                dataKey={k}
                stroke={colors[i % colors.length]}
                fill={colors[i % colors.length]}
                fillOpacity={0.25}
              />
            ))}
          </RadarChart>
        );
      case 'radialBar':
        return (
          <RadialBarChart data={spec.data} innerRadius="20%" outerRadius="90%">
            <Tooltip contentStyle={tooltipStyle} />
            <RadialBar {...still} dataKey={spec.y_keys[0]} background>
              {spec.data.map((_, i) => (
                <Cell key={i} fill={colors[i % colors.length]} />
              ))}
            </RadialBar>
            <Legend iconSize={8} wrapperStyle={{ fontSize: 12, color: axis }} />
          </RadialBarChart>
        );
      case 'composed':
        if (spec.series) {
          return (
            <ComposedChart data={spec.data} {...clickable}>
              {axes()}
              {spec.series.map((s, i) => {
                const color = colors[i % colors.length];
                const onAxis = dual ? { yAxisId: axisOf(s.key) } : {};
                if (s.type === 'line')
                  return (
                    <Line
                      {...still}
                      {...onAxis}
                      key={s.key}
                      type="monotone"
                      dataKey={s.key}
                      stroke={color}
                      strokeWidth={2}
                      dot={false}
                    />
                  );
                if (s.type === 'area')
                  return (
                    <Area
                      {...still}
                      {...onAxis}
                      key={s.key}
                      type="monotone"
                      dataKey={s.key}
                      stroke={color}
                      fill={color}
                      fillOpacity={0.2}
                    />
                  );
                return (
                  <Bar
                    {...still}
                    {...onAxis}
                    key={s.key}
                    dataKey={s.key}
                    fill={color}
                    radius={[2, 2, 0, 0]}
                  >
                    {barCells(i)}
                  </Bar>
                );
              })}
              {marker}
            </ComposedChart>
          );
        }
        // fall through to bar when series are missing
        return (
          <BarChart data={spec.data}>
            {axes()}
            {spec.y_keys.map((k, i) => (
              <Bar
                {...still}
                key={k}
                dataKey={k}
                fill={colors[i % colors.length]}
                radius={[2, 2, 0, 0]}
              />
            ))}
          </BarChart>
        );
      case 'bar':
      default:
        return (
          <BarChart data={spec.data} {...clickable}>
            {axes()}
            {spec.y_keys.map((k, i) => (
              <Bar
                {...still}
                key={k}
                dataKey={k}
                fill={colors[i % colors.length]}
                radius={[2, 2, 0, 0]}
              >
                {barCells(i)}
              </Bar>
            ))}
          </BarChart>
        );
    }
  })();

  return (
    <figure className="m-0 flex flex-col gap-da-md rounded-md border border-border bg-card px-da-xl py-da-lg">
      {spec.title && (
        <figcaption className="text-foreground da-body-strong">{spec.title}</figcaption>
      )}
      <div className="h-[220px] w-full [&_:focus]:outline-none [&_:focus-visible]:shadow-[var(--focus-ring)]">
        {width ? (
          cloneElement(body, { width, height: CHART_HEIGHT })
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            {body}
          </ResponsiveContainer>
        )}
      </div>
    </figure>
  );
}

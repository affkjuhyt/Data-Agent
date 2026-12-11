import { api, ok } from './client';
import { type QueryRunWire, awaitQueryRun, getAllQueryRows } from './explore';
import { getMetricTree } from './metrics';
import type { components } from './schema';

type Schemas = components['schemas'];

/*
 * The dashboard's figures (AN-11, after Elton's dashboards): each certified metric's latest
 * complete month, the month before and its last twelve months, read through the explorer
 * (POST /v1/explore/queries, the metric compiled as everywhere else), not a figure of its own.
 *
 * A month the data stops in the middle of is not the latest: AdventureWorks ends on 28/01/2014,
 * and January read as a month fell 90% against December. The last month is read again by day,
 * and when its last day with data is not the month's last, the month before is shown and the
 * cut month is named.
 */
export interface KpiTile {
  code: string;
  /** "2013-12": the latest complete month; null when the metric has no figure. */
  period: string | null;
  value: number | null;
  previous_period: string | null;
  previous: number | null;
  /** (value − previous) / |previous|; null when there is no previous or it is zero. */
  change: number | null;
  /** The last twelve complete months, oldest first. */
  series: number[];
  /** "Tháng 2014-01 chưa đủ dữ liệu (đến 28/01)": the month left out. */
  partial_note: string | null;
}

const MONTHS_SHOWN = 12;

const numberOf = (value: unknown): number | null => {
  const n = typeof value === 'number' ? value : typeof value === 'string' ? Number(value) : NaN;
  return Number.isFinite(n) ? n : null;
};

const daysIn = (month: string) => {
  const [year, m] = month.split('-').map(Number);
  return new Date(Date.UTC(year, m, 0)).getUTCDate();
};

/** A sum the metric tree reads in the formulas: `metric` = the parts added (libs.metric_tree). */
export interface SumOf {
  metric: string;
  parts: { code: string; name: string }[];
}

/**
 * The tiles of the explorer's long results: `monthly` rows are [metric code, "YYYY-MM", value],
 * `daily` rows [metric code, "YYYY-MM-DD", value] over each metric's last month and the month
 * before it; `sums` the metric tree's sums, so a total is not shown for a month a part has not.
 */
export function kpiTiles(
  monthly: unknown[][],
  daily: unknown[][],
  sums: SumOf[] = [],
): Map<string, KpiTile> {
  const months = new Map<string, Map<string, number>>();
  for (const [code, period, value] of monthly) {
    const n = numberOf(value);
    if (typeof code !== 'string' || typeof period !== 'string' || n === null) continue;
    const key = period.slice(0, 7);
    if (!/^\d{4}-\d{2}$/.test(key)) continue;
    if (!months.has(code)) months.set(code, new Map());
    months.get(code)!.set(key, n);
  }
  const days = new Map<string, Set<string>>();
  for (const [code, day, value] of daily) {
    if (typeof code !== 'string' || typeof day !== 'string' || numberOf(value) === null) continue;
    if (!days.has(code)) days.set(code, new Set());
    days.get(code)!.add(day.slice(0, 10));
  }
  const kept = new Map<string, { periods: string[]; note: string | null }>();
  for (const [code, byMonth] of months) {
    let periods = [...byMonth.keys()].sort();
    let note: string | null = null;
    const last = periods[periods.length - 1];
    const before = periods[periods.length - 2];
    const seen = [...(days.get(code) ?? [])].sort();
    const lastDayOf = (month: string | undefined) =>
      month ? seen.filter((d) => d.startsWith(month)).pop() : undefined;
    const end = lastDayOf(last);
    const usualEnd = lastDayOf(before);
    // A month is cut when its data stops before the month ends and before the day the month
    // before stopped: AdventureWorks' Internet sales run to the 31st and stop on 28/01/2014,
    // while its resellers order on the 29th or 30th of most months and November ending on the
    // 29th is whole. A series stamped once a month or with no month before cannot tell.
    if (
      last &&
      end &&
      usualEnd &&
      Number(end.slice(8, 10)) < daysIn(last) &&
      Number(end.slice(8, 10)) < Number(usualEnd.slice(8, 10))
    ) {
      note = `Tháng ${last} chưa đủ dữ liệu (đến ${end.slice(8, 10)}/${end.slice(5, 7)})`;
      periods = periods.slice(0, -1);
    }
    kept.set(code, { periods, note });
  }
  // A total is not newer than its parts: DS-AW's revenue for December 2013 was the Internet
  // channel alone, resellers having stopped in November, and read as a 64% fall.
  for (const sum of sums) {
    const total = kept.get(sum.metric);
    if (!total) continue;
    const lasts = sum.parts.map((p) => ({ part: p, last: kept.get(p.code)?.periods.at(-1) }));
    if (lasts.some((x) => !x.last)) continue;
    const cap = lasts.map((x) => x.last!).sort()[0];
    const latest = total.periods.at(-1);
    if (latest && latest > cap) {
      const missing = lasts.filter((x) => x.last! < latest).map((x) => x.part.name);
      total.note = `Tháng ${latest} thiếu ${missing.join(', ')}`;
      total.periods = total.periods.filter((p) => p <= cap);
    }
  }
  const tiles = new Map<string, KpiTile>();
  for (const [code, byMonth] of months) {
    const { periods, note } = kept.get(code)!;
    const period = periods[periods.length - 1] ?? null;
    const previousPeriod = periods[periods.length - 2] ?? null;
    const value = period ? byMonth.get(period)! : null;
    const previous = previousPeriod ? byMonth.get(previousPeriod)! : null;
    tiles.set(code, {
      code,
      period,
      value,
      previous_period: previousPeriod,
      previous,
      change: value !== null && previous ? (value - previous) / Math.abs(previous) : null,
      series: periods.slice(-MONTHS_SHOWN).map((p) => byMonth.get(p)!),
      partial_note: note,
    });
  }
  return tiles;
}

const explore = async (body: Schemas['ExploreQueryCreate']) => {
  const accepted = await ok<QueryRunWire>(api.POST('/v1/explore/queries', { body }));
  const run = await awaitQueryRun(accepted);
  return (await getAllQueryRows(run.id)).rows;
};

/** One explorer run for every metric; when one of them cannot be read by month (no time, another
 *  source), each on its own, the ones that cannot left out. */
const allOrEach = async (
  ids: string[],
  body: Omit<Schemas['ExploreQueryCreate'], 'metric_ids'>,
) => {
  try {
    return await explore({ ...body, metric_ids: ids });
  } catch {
    const each = await Promise.allSettled(ids.map((id) => explore({ ...body, metric_ids: [id] })));
    return each.flatMap((r) => (r.status === 'fulfilled' ? r.value : []));
  }
};

const monthAfter = (month: string) => {
  const [year, m] = month.split('-').map(Number);
  return m === 12 ? `${year + 1}-01` : `${year}-${String(m + 1).padStart(2, '0')}`;
};
const monthBefore = (month: string) => {
  const [year, m] = month.split('-').map(Number);
  return m === 1 ? `${year - 1}-12` : `${year}-${String(m - 1).padStart(2, '0')}`;
};

/** The tiles of these metrics (at most 20, the explorer's bound), keyed by metric code. */
export async function getKpiBoard(
  metrics: { id: string; code: string }[],
): Promise<Map<string, KpiTile>> {
  const shown = metrics.slice(0, 20);
  if (shown.length === 0) return new Map();
  const monthly = await allOrEach(
    shown.map((m) => m.id),
    { grain: 'month' },
  );
  // Each metric's own last month is read by day, with the month before it to tell a daily series
  // from one stamped once a month: the latest month of all of them is another metric's (DS-AW's
  // stock runs to 2014-06 while its sales stop on 28/01/2014). Metrics ending in the same month
  // are read together.
  const lastOf = new Map<string, string>();
  for (const [code, period] of monthly) {
    if (typeof code !== 'string' || typeof period !== 'string') continue;
    const month = period.slice(0, 7);
    if (/^\d{4}-\d{2}$/.test(month) && month > (lastOf.get(code) ?? '')) lastOf.set(code, month);
  }
  const byLast = new Map<string, string[]>();
  for (const m of shown) {
    const last = lastOf.get(m.code);
    if (last) byLast.set(last, [...(byLast.get(last) ?? []), m.id]);
  }
  // Without the day reading a month is shown as it is: better a cut month named by its label
  // than no figure.
  const daily = await Promise.all(
    [...byLast].map(([last, ids]) =>
      allOrEach(ids, {
        grain: 'day',
        period: `${monthBefore(last)}-01/${monthAfter(last)}-01`,
      }).catch(() => []),
    ),
  );
  // The tree's sums cap a total at its parts' month; without it a total is shown as it is.
  const sums = await getMetricTree()
    .then((all) =>
      all
        .filter((i) => i.kind === 'sum')
        .map((i) => ({
          metric: i.metric.code,
          parts: i.parts.map((p) => ({ code: p.code, name: p.name })),
        })),
    )
    .catch((): SumOf[] => []);
  return kpiTiles(monthly, daily.flat(), sums);
}

const monthWords = (period: string) => `tháng ${Number(period.slice(5, 7))}/${period.slice(0, 4)}`;

/** The question a card hands to Hỏi đáp: why the latest month moved from the one before. The
 *  agent finds the figures itself (explain_change, split by component metrics), so the question
 *  names the months, not the change. Null when there is no move to explain. */
export function whyQuestion(name: string, tile: KpiTile): string | null {
  if (!tile.period || !tile.previous_period || tile.change === null || tile.change === 0)
    return null;
  return `Vì sao ${name} ${monthWords(tile.period)} ${tile.change > 0 ? 'tăng' : 'giảm'} so với ${monthWords(tile.previous_period)}?`;
}

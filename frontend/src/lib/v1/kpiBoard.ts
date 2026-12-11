import { api, ok } from './client';
import { type QueryRunWire, awaitQueryRun, getAllQueryRows } from './explore';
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

/**
 * The tiles of the explorer's long results: `monthly` rows are [metric code, "YYYY-MM", value],
 * `daily` rows [metric code, "YYYY-MM-DD", value] over the latest month.
 */
export function kpiTiles(monthly: unknown[][], daily: unknown[][]): Map<string, KpiTile> {
  const months = new Map<string, Map<string, number>>();
  for (const [code, period, value] of monthly) {
    const n = numberOf(value);
    if (typeof code !== 'string' || typeof period !== 'string' || n === null) continue;
    const key = period.slice(0, 7);
    if (!/^\d{4}-\d{2}$/.test(key)) continue;
    if (!months.has(code)) months.set(code, new Map());
    months.get(code)!.set(key, n);
  }
  const lastDay = new Map<string, string>();
  for (const [code, day, value] of daily) {
    if (typeof code !== 'string' || typeof day !== 'string' || numberOf(value) === null) continue;
    const date = day.slice(0, 10);
    if (!lastDay.has(code) || date > lastDay.get(code)!) lastDay.set(code, date);
  }
  const tiles = new Map<string, KpiTile>();
  for (const [code, byMonth] of months) {
    let periods = [...byMonth.keys()].sort();
    let partial: string | null = null;
    const last = periods[periods.length - 1];
    const seen = lastDay.get(code);
    if (last && seen?.startsWith(last) && Number(seen.slice(8, 10)) < daysIn(last)) {
      partial = `Tháng ${last} chưa đủ dữ liệu (đến ${seen.slice(8, 10)}/${seen.slice(5, 7)})`;
      periods = periods.slice(0, -1);
    }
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
      partial_note: partial,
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

/** The tiles of these metrics (at most 20, the explorer's bound), keyed by metric code. */
export async function getKpiBoard(metricIds: string[]): Promise<Map<string, KpiTile>> {
  const ids = metricIds.slice(0, 20);
  if (ids.length === 0) return new Map();
  const monthly = await allOrEach(ids, { grain: 'month' });
  const latest = monthly
    .map((r) => (typeof r[1] === 'string' ? r[1].slice(0, 7) : ''))
    .filter((p) => /^\d{4}-\d{2}$/.test(p))
    .sort()
    .pop();
  // Without the day reading the latest month is shown as it is: better a cut month named by its
  // label than no figure.
  const daily = latest
    ? await allOrEach(ids, { grain: 'day', period: latest }).catch(() => [])
    : [];
  return kpiTiles(monthly, daily);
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

type RecencyGroup = 'today' | 'yesterday' | 'week' | 'month' | 'older';

export const RECENCY_LABEL: Record<RecencyGroup, string> = {
  today: 'Hôm nay',
  yesterday: 'Hôm qua',
  week: '7 ngày qua',
  month: '30 ngày qua',
  older: 'Cũ hơn',
};

const ORDER: RecencyGroup[] = ['today', 'yesterday', 'week', 'month', 'older'];
const DAY_MS = 86_400_000;

const calendarDay = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Ho_Chi_Minh',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
});

/** Whole days since the epoch of the Ho Chi Minh calendar date of `date`. */
function dayNumber(date: Date): number {
  return Date.parse(calendarDay.format(date)) / DAY_MS;
}

function groupOfDaysBack(daysBack: number): RecencyGroup {
  if (daysBack <= 0) return 'today';
  if (daysBack === 1) return 'yesterday';
  if (daysBack < 7) return 'week';
  if (daysBack <= 30) return 'month';
  return 'older';
}

export function groupByRecency<T extends { last_question_at: string }>(
  rows: T[],
  now: Date,
): Array<{ group: RecencyGroup; rows: T[] }> {
  const today = dayNumber(now);
  const buckets = new Map<RecencyGroup, T[]>();
  for (const row of rows) {
    const group = groupOfDaysBack(today - dayNumber(new Date(row.last_question_at)));
    buckets.set(group, [...(buckets.get(group) ?? []), row]);
  }
  return ORDER.filter((group) => buckets.has(group)).map((group) => ({
    group,
    rows: buckets.get(group) ?? [],
  }));
}

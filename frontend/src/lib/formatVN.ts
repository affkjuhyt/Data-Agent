/**
 * Vietnamese number / currency / date formatting — one place, no locale guessing.
 *
 * Everything user-facing in the data agent goes through here instead of
 * `toLocaleString()` without arguments (which formats according to the
 * viewer's browser, so the same number reads "1,284,560" on one laptop and
 * "1.284.560" on the next). The rules follow US convention:
 *
 *   - thousands grouped with "."  → 1.284.560.000
 *   - decimals with ","           → 1,28
 *   - currency suffixed with "₫"  → 1.284.560.000 ₫
 *   - compact form                → 1,28B · 12,5M · 3,2K
 *   - dates as dd/MM/yyyy, weeks start on Monday
 *
 * The layout is written here (grouping, compact suffixes, date order) so it stays the design's;
 * the marks themselves come from Intl, i.e. CLDR, the same data the server's libs/language reads
 * through Babel, so a figure reads the same on the screen and in an answer.
 */

// The organisation's marks (GEN-41): vi-VN's until /v1/me says otherwise, set once by
// AuthProvider through setNumberLocale, so the 70-odd screens that format numbers follow the
// organisation without each one being told.
let GROUP = '.';
let DECIMAL = ',';
let CURRENCY = '₫';
let CURRENCY_FIRST = false;
let MONTH_FIRST = false;

// A currency's sign; a code no sign is listed for is written as the code.
const CURRENCY_SIGN: Record<string, string> = { VND: '₫', USD: '$', EUR: '€', GBP: '£', JPY: '¥' };
// Numeric dates written month first (as libs/tabular.profile reads them).
const MONTH_FIRST_LOCALES = new Set(['en-US', 'en-PH', 'en-CA']);

/** A locale's thousands separator and decimal mark as CLDR writes them (Intl); vi-VN's when the
 *  runtime does not know the tag. Two hand-kept lists here and on the server used to disagree. */
function marksOf(tag: string): [string, string] {
  try {
    const parts = new Intl.NumberFormat(tag).formatToParts(12345.6);
    const group = parts.find((p) => p.type === 'group')?.value;
    const decimal = parts.find((p) => p.type === 'decimal')?.value;
    if (group && decimal) return [group, decimal];
  } catch {
    // An unknown tag: fall through to vi-VN's marks.
  }
  return ['.', ','];
}

/** Write numbers, dates and money the organisation's way: `locale`'s marks ("vi-VN" → 1.284,5;
 *  "en-US" → 1,284.5), its date order, and `currency`'s sign (₫ after the figure in a
 *  comma-decimal locale, $ before it otherwise). */
export function setNumberLocale(locale: string | null | undefined, currency?: string | null): void {
  const tag = locale || 'vi-VN';
  MONTH_FIRST = MONTH_FIRST_LOCALES.has(tag);
  [GROUP, DECIMAL] = marksOf(tag);
  const code = (currency || 'VND').toUpperCase();
  CURRENCY = CURRENCY_SIGN[code] ?? code;
  CURRENCY_FIRST = DECIMAL !== ',' && code !== 'VND';
}
const DASH = '—';

/** getDay() index for the first day of the week (Monday === 1). */
export const WEEK_STARTS_ON = 1;

type Numeric = number | string | bigint | null | undefined;

interface NumberOptions {
  /** Maximum fraction digits (default: 0 for integers, 2 otherwise). */
  maxFractionDigits?: number;
  /** Always show at least this many fraction digits. */
  minFractionDigits?: number;
}

/** Coerce to a finite number, or null. Accepts numeric strings ("1200.50"). */
export function toNumber(value: Numeric): number | null {
  if (value === null || value === undefined) return null;
  if (typeof value === 'bigint') return Number(value);
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  const s = value.trim();
  if (!/^[-+]?(\d+(\.\d+)?|\.\d+)([eE][-+]?\d+)?$/.test(s)) return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

/** "1.000" read with `mark` as the grouping: 1-3 digits, then groups of exactly three. */
const groupedBy = (digits: string, mark: string) =>
  new RegExp(`^\\d{1,3}(?:\\${mark}\\d{3})*$`).test(digits);

/**
 * A number as a person types it, read with the organisation's marks; null when it is not one.
 * Both "." and "," present: the last is the decimal mark. One of them only: the locale's decimal
 * mark is decimal; the locale's grouping mark groups when every group after it has three digits
 * ("1.000", "12.500.000" in vi-VN), and is otherwise the decimal point typed out of habit
 * ("1.5"). A strict locale parser (@internationalized/number) reads "1.5" as 15 in vi-VN, so a
 * budget typed that way would be ten times over: this rule mirrors libs/tabular's instead.
 */
export function parseNumber(text: string): number | null {
  const typed = text.trim().replace(/[\s  ]/g, '');
  const match = /^([-+]?)([\d.,]+)$/.exec(typed);
  if (!match || !/\d/.test(match[2])) return null;
  const [, sign, body] = match;
  let plain: string | null = null;
  if (body.includes('.') && body.includes(',')) {
    const decimal = body.lastIndexOf('.') > body.lastIndexOf(',') ? '.' : ',';
    const [whole, fraction, ...rest] = body.split(decimal);
    const group = decimal === '.' ? ',' : '.';
    if (!rest.length && /^\d+$/.test(fraction) && groupedBy(whole, group))
      plain = `${whole.split(group).join('')}.${fraction}`;
  } else if (body.includes('.') || body.includes(',')) {
    const mark = body.includes('.') ? '.' : ',';
    const parts = body.split(mark);
    const groups = groupedBy(body, mark);
    if (parts.length > 2) plain = groups ? parts.join('') : null;
    else if (mark !== DECIMAL && GROUP === mark && groups) plain = parts.join('');
    else if (/^\d*$/.test(parts[0]) && /^\d+$/.test(parts[1]))
      plain = `${parts[0] || '0'}.${parts[1]}`;
  } else {
    plain = body;
  }
  if (plain === null) return null;
  const n = Number(`${sign}${plain}`);
  return Number.isFinite(n) ? n : null;
}

// One formatter per fraction-digit range: the layout (groups of three, the sign only when the
// rounded figure is not zero) is Intl's, read as parts so the organisation's marks replace en-US's.
const PLAIN = new Map<string, Intl.NumberFormat>();
function plain(min: number, max: number): Intl.NumberFormat {
  const key = `${min}:${max}`;
  let found = PLAIN.get(key);
  if (!found) {
    found = new Intl.NumberFormat('en-US', {
      minimumFractionDigits: min,
      maximumFractionDigits: max,
      signDisplay: 'negative',
    });
    PLAIN.set(key, found);
  }
  return found;
}

/** 1284560000 → "1,284,560,000"; 1.2845 → "1.28"; "1200.50" → "1,200.5". */
export function formatNumber(value: Numeric, opts: NumberOptions = {}): string {
  const n = toNumber(value);
  if (n === null) return DASH;
  const max = opts.maxFractionDigits ?? (Number.isInteger(n) ? 0 : 2);
  const min = Math.min(opts.minFractionDigits ?? 0, max);
  return plain(min, max)
    .formatToParts(n)
    .map((part) => (part.type === 'group' ? GROUP : part.type === 'decimal' ? DECIMAL : part.value))
    .join('');
}

const COMPACT_UNITS: Array<[number, string]> = [
  [1e9, 'B'],
  [1e6, 'M'],
  [1e3, 'K'],
];

/** 1284560000 → "1.28B"; 12500000 → "12.5M"; 950 → "950". */
export function formatCompact(value: Numeric, maxFractionDigits = 2): string {
  const n = toNumber(value);
  if (n === null) return DASH;
  const abs = Math.abs(n);
  for (const [threshold, unit] of COMPACT_UNITS) {
    if (abs >= threshold) {
      return `${formatNumber(n / threshold, { maxFractionDigits })}${unit}`;
    }
  }
  return formatNumber(n);
}

/** "1,284,560,000 ₫" — or, with `compact`, "1.28B ₫" for tight cells. */
export function formatCurrency(
  value: Numeric,
  opts: { compact?: boolean; currency?: string } = {},
): string {
  const n = toNumber(value);
  if (n === null) return DASH;
  const symbol = opts.currency ?? CURRENCY;
  const body = opts.compact ? formatCompact(n) : formatNumber(n, { maxFractionDigits: 0 });
  return CURRENCY_FIRST && opts.currency === undefined ? `${symbol}${body}` : `${body} ${symbol}`;
}

/** 0.125 → "12.5%". Takes a ratio, not a percentage. */
export function formatPercent(ratio: Numeric, maxFractionDigits = 1): string {
  const n = toNumber(ratio);
  if (n === null) return DASH;
  return `${formatNumber(n * 100, { maxFractionDigits })}%`;
}

type DateInput = Date | string | number | null | undefined;

export function toDate(value: DateInput): Date | null {
  if (value === null || value === undefined || value === '') return null;
  const d = value instanceof Date ? value : new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

const pad = (n: number) => String(n).padStart(2, '0');

/** dd/MM/yyyy */
export function formatDate(value: DateInput): string {
  const d = toDate(value);
  if (!d) return DASH;
  return MONTH_FIRST
    ? `${pad(d.getMonth() + 1)}/${pad(d.getDate())}/${d.getFullYear()}`
    : `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()}`;
}

/** HH:mm (24h) */
export function formatTime(value: DateInput, withSeconds = false): string {
  const d = toDate(value);
  if (!d) return DASH;
  const base = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return withSeconds ? `${base}:${pad(d.getSeconds())}` : base;
}

/** dd/MM/yyyy HH:mm */
export function formatDateTime(value: DateInput): string {
  const d = toDate(value);
  if (!d) return DASH;
  return `${formatDate(d)} ${formatTime(d)}`;
}

/** 850 → "850 ms"; 3200 → "3.2s"; 72000 → "1m 12s". */
export function formatDuration(ms: Numeric): string {
  const n = toNumber(ms);
  if (n === null || n < 0) return DASH;
  if (n < 1000) return `${formatNumber(Math.round(n))} ms`;
  if (n < 60_000) return `${formatNumber(n / 1000, { maxFractionDigits: 1 })}s`;
  const minutes = Math.floor(n / 60_000);
  const seconds = Math.round((n % 60_000) / 1000);
  return seconds ? `${minutes}m ${seconds}s` : `${minutes}m`;
}

/**
 * Money in the short form of the v3 screens: 1_200_000 → "1,2 triệu đ", 3_500_000_000 → "3,5 tỷ đ",
 * 8000 → "8.000 đ". Amounts arrive as decimal strings (A1.1).
 */
export function formatMoneyShort(value: Numeric): string {
  const n = toNumber(value);
  if (n === null) return DASH;
  const abs = Math.abs(n);
  if (abs >= 1e9) return `${formatNumber(n / 1e9, { maxFractionDigits: 1 })} tỷ đ`;
  if (abs >= 1e6) return `${formatNumber(n / 1e6, { maxFractionDigits: 1 })} triệu đ`;
  return `${formatNumber(Math.round(n))} đ`;
}

/**
 * How long something has waited, in the words of the v3 screens: 30 → "vừa xong",
 * 360 → "6 phút", 7500 → "2 giờ 05 phút", 270000 → "3 ngày".
 */
export function formatElapsed(seconds: Numeric): string {
  const n = toNumber(seconds);
  if (n === null || n < 0) return DASH;
  if (n < 60) return 'vừa xong';
  const minutes = Math.floor(n / 60);
  if (minutes < 60) return `${minutes} phút`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) {
    const rest = minutes % 60;
    return rest ? `${hours} giờ ${String(rest).padStart(2, '0')} phút` : `${hours} giờ`;
  }
  return `${Math.floor(hours / 24)} ngày`;
}

/**
 * "3 giờ trước", "vừa xong" — for timestamps in lists. Vietnamese like every other formatter here:
 * it is put into sentences ("làm mới 3 giờ trước"), where the old English "3h ago" read as a slip.
 */
export function formatRelative(value: DateInput, now: Date = new Date()): string {
  const d = toDate(value);
  if (!d) return DASH;
  const diff = Math.max(0, now.getTime() - d.getTime());
  const s = Math.floor(diff / 1000);
  if (s < 45) return 'vừa xong';
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} phút trước`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} giờ trước`;
  const days = Math.floor(h / 24);
  if (days < 7) return `${days} ngày trước`;
  return formatDate(d);
}

const ISO_DATE_RE =
  /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/;

/** A column that names a year or an identifier: its whole numbers are labels, not figures. */
const LABEL_WORD_RE = /(?:^|_)(?:year|nam|năm|id|key|code)(?:_|$)/i;
const LABEL_CAMEL_RE = /[a-z](?:Year|Id|ID|Key|Code)$/;
const isLabelColumn = (column: string) => LABEL_WORD_RE.test(column) || LABEL_CAMEL_RE.test(column);

/**
 * Format one table cell of unknown type the way a Vietnamese reader expects.
 * Numeric strings (Postgres NUMERIC arrives as "1284560000.00") are treated as
 * numbers; ISO dates become dd/MM/yyyy (with HH:mm when a time is present).
 * Given its column, a whole number in a year or key column is kept as written (2013, not 2.013).
 */
export function formatCell(value: unknown, column?: string): string {
  if (value === null || value === undefined) return DASH;
  if (typeof value === 'boolean') return value ? 'Có' : 'Không';
  if (column && isLabelColumn(column)) {
    const whole = typeof value === 'string' ? value.trim() : value;
    if ((typeof whole === 'number' && Number.isInteger(whole)) || typeof whole === 'bigint')
      return String(whole);
    if (typeof whole === 'string' && /^[-+]?\d+$/.test(whole)) return whole;
  }
  if (typeof value === 'number' || typeof value === 'bigint') return formatNumber(value);
  if (value instanceof Date) return formatDateTime(value);
  if (typeof value === 'string') {
    const asNumber = toNumber(value);
    if (asNumber !== null && /^[-+]?\d/.test(value.trim())) return formatNumber(asNumber);
    if (ISO_DATE_RE.test(value)) {
      return value.length > 10 ? formatDateTime(value) : formatDate(value);
    }
    return value;
  }
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value);
    } catch {
      return String(value);
    }
  }
  return String(value);
}

/** True when a column's values are all numbers / numeric strings (for right-aligning). */
export function isNumericColumn(values: unknown[]): boolean {
  let seen = 0;
  for (const v of values) {
    if (v === null || v === undefined || v === '') continue;
    if (typeof v === 'number' || typeof v === 'bigint') {
      seen++;
      continue;
    }
    if (typeof v === 'string' && toNumber(v) !== null && /^[-+]?\d/.test(v.trim())) {
      seen++;
      continue;
    }
    return false;
  }
  return seen > 0;
}

import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import {
  formatCell,
  formatCompact,
  formatCurrency,
  formatDate,
  formatDateTime,
  formatDuration,
  formatElapsed,
  formatMoneyShort,
  formatNumber,
  formatPercent,
  formatRelative,
  formatTime,
  isNumericColumn,
  parseNumber,
  setNumberLocale,
  toDate,
  toNumber,
  WEEK_STARTS_ON,
} from './formatVN';

describe('setNumberLocale', () => {
  it("writes numbers with the organisation's marks, vi-VN's by default", () => {
    try {
      setNumberLocale('en-US');
      expect(formatNumber(1284.5)).toBe('1,284.5');
      setNumberLocale('de-DE');
      expect(formatNumber(1284.5)).toBe('1.284,5');
      // The marks are CLDR's (Intl), as the server's are (Babel): Swiss German writes a point,
      // French groups with a narrow no-break space, Romanian a dot and a comma.
      setNumberLocale('de-CH');
      // The CI runner's Node 20 groups with an ASCII apostrophe, Node 20.19.4 with U+2019: the
      // ICU data differs between builds and either is Swiss German.
      expect(formatNumber(1284.5)).toMatch(/^1['’]284\.5$/);
      setNumberLocale('fr-FR');
      expect(formatNumber(1284.5)).toBe('1\u202f284,5');
      setNumberLocale('ro-RO');
      expect(formatNumber(1284.5)).toBe('1.284,5');
      setNumberLocale('en-US', 'USD');
      expect(formatCurrency(1284)).toBe('$1,284');
      expect(formatDate(new Date(2026, 9, 31))).toBe('10/31/2026');
    } finally {
      setNumberLocale(null);
    }
    expect(formatNumber(1284.5)).toBe('1.284,5');
    expect(formatCurrency(1284)).toBe('1.284 ₫');
    expect(formatDate(new Date(2026, 9, 31))).toBe('31/10/2026');
  });
});

describe('formatNumber', () => {
  it('groups thousands with a dot', () => {
    expect(formatNumber(1284560000)).toBe('1.284.560.000');
    expect(formatNumber(999)).toBe('999');
    expect(formatNumber(1000)).toBe('1.000');
    expect(formatNumber(0)).toBe('0');
  });

  it('uses a comma for decimals and strips trailing zeros', () => {
    expect(formatNumber(1.2845)).toBe('1,28');
    expect(formatNumber(2.5)).toBe('2,5');
    expect(formatNumber(2.5, { minFractionDigits: 2 })).toBe('2,50');
    expect(formatNumber(1234.5678, { maxFractionDigits: 3 })).toBe('1.234,568');
  });

  it('accepts numeric strings as Postgres returns them', () => {
    expect(formatNumber('1284560000.00')).toBe('1.284.560.000');
    expect(formatNumber('1200.50')).toBe('1.200,5');
    expect(formatNumber('  42 ')).toBe('42');
  });

  it('handles negatives and rounding to zero', () => {
    expect(formatNumber(-1500)).toBe('-1.500');
    expect(formatNumber(-0.001)).toBe('0');
    expect(formatNumber(-0.004, { maxFractionDigits: 2 })).toBe('0');
  });

  it('renders a dash for nothing', () => {
    expect(formatNumber(null)).toBe('—');
    expect(formatNumber(undefined)).toBe('—');
    expect(formatNumber('abc')).toBe('—');
    expect(formatNumber(NaN)).toBe('—');
    expect(formatNumber(Infinity)).toBe('—');
  });

  it('does not fall into exponent notation for very large values', () => {
    expect(formatNumber(1e21)).toBe('1.000.000.000.000.000.000.000');
    expect(formatNumber(BigInt(12345))).toBe('12.345');
  });
});

describe('formatCompact / formatCurrency', () => {
  it('abbreviates with US units', () => {
    expect(formatCompact(1284560000)).toBe('1,28B');
    expect(formatCompact(12500000)).toBe('12,5M');
    expect(formatCompact(3200)).toBe('3,2K');
    expect(formatCompact(950)).toBe('950');
    expect(formatCompact(-2_000_000)).toBe('-2M');
    expect(formatCompact(null)).toBe('—');
  });

  it('suffixes the currency sign', () => {
    expect(formatCurrency(1284560000)).toBe('1.284.560.000 ₫');
    expect(formatCurrency(1284560000, { compact: true })).toBe('1,28B ₫');
    expect(formatCurrency(1234.56)).toBe('1.235 ₫');
    expect(formatCurrency(10, { currency: 'USD' })).toBe('10 USD');
    expect(formatCurrency(undefined)).toBe('—');
  });

  it('formats ratios as percentages', () => {
    expect(formatPercent(0.125)).toBe('12,5%');
    expect(formatPercent(1)).toBe('100%');
    expect(formatPercent(0.33333, 2)).toBe('33,33%');
    expect(formatPercent(null)).toBe('—');
  });
});

describe('dates', () => {
  const d = new Date(2026, 5, 30, 14, 2, 9); // 06/30/2026 14:02:09 local

  it('uses dd/MM/yyyy and 24h time', () => {
    expect(formatDate(d)).toBe('30/06/2026');
    expect(formatTime(d)).toBe('14:02');
    expect(formatTime(d, true)).toBe('14:02:09');
    expect(formatDateTime(d)).toBe('30/06/2026 14:02');
  });

  it('accepts ISO strings and epoch numbers', () => {
    expect(formatDate('2026-01-05T00:00:00')).toBe('05/01/2026');
    expect(formatDate(d.getTime())).toBe('30/06/2026');
  });

  it('is a dash for invalid input', () => {
    expect(formatDate('not a date')).toBe('—');
    expect(formatDate(null)).toBe('—');
    expect(formatTime('')).toBe('—');
    expect(formatDateTime(undefined)).toBe('—');
    expect(toDate('x')).toBeNull();
  });

  it('starts the week on Monday', () => {
    expect(WEEK_STARTS_ON).toBe(1);
  });

  it('describes relative time in Vietnamese, as the sentences it is put in', () => {
    const now = new Date(2026, 5, 30, 12, 0, 0);
    expect(formatRelative(new Date(2026, 5, 30, 11, 59, 40), now)).toBe('vừa xong');
    expect(formatRelative(new Date(2026, 5, 30, 11, 45), now)).toBe('15 phút trước');
    expect(formatRelative(new Date(2026, 5, 30, 9, 0), now)).toBe('3 giờ trước');
    expect(formatRelative(new Date(2026, 5, 28, 9, 0), now)).toBe('2 ngày trước');
    expect(formatRelative(new Date(2026, 5, 1), now)).toBe('01/06/2026');
    expect(formatRelative(null, now)).toBe('—');
  });

  it('never answers in English, whatever the gap (a later clock included)', () => {
    const now = new Date(2026, 5, 30, 12, 0, 0);
    const week = 7 * 24 * 3600 * 1000;
    // Biased to the bucket edges (45 s, 1 h, 1 day, 7 days) where the wording changes.
    const edges = [0, 44_999, 45_000, 3_599_999, 3_600_000, 86_399_999, 86_400_000, week - 1, week];
    const gap = fc.oneof(fc.constantFrom(...edges), fc.integer({ min: -week, max: 2 * week }));
    fc.assert(
      fc.property(gap, (ms) => {
        const text = formatRelative(new Date(now.getTime() - ms), now);
        expect(text).toMatch(/^(vừa xong|\d+ (phút|giờ|ngày) trước|\d{2}\/\d{2}\/\d{4})$/);
      }),
    );
  });
});

describe('formatDuration', () => {
  it('scales units', () => {
    expect(formatDuration(850)).toBe('850 ms');
    expect(formatDuration(3200)).toBe('3,2s');
    expect(formatDuration(72000)).toBe('1m 12s');
    expect(formatDuration(120000)).toBe('2m');
    expect(formatDuration(-1)).toBe('—');
    expect(formatDuration(null)).toBe('—');
  });
});

describe('formatCell', () => {
  it('formats by runtime type', () => {
    expect(formatCell(null)).toBe('—');
    expect(formatCell(undefined)).toBe('—');
    expect(formatCell(true)).toBe('Có');
    expect(formatCell(false)).toBe('Không');
    expect(formatCell(1284560000)).toBe('1.284.560.000');
    expect(formatCell('1284560000.00')).toBe('1.284.560.000');
    expect(formatCell('2026-06-30')).toBe('30/06/2026');
    expect(formatCell('2026-06-30T14:02:00')).toBe('30/06/2026 14:02');
    expect(formatCell('Northern Region')).toBe('Northern Region');
    expect(formatCell(new Date(2026, 0, 2, 3, 4))).toBe('02/01/2026 03:04');
    expect(formatCell({ a: 1 })).toBe('{"a":1}');
  });

  it('keeps a year or a key as written, a figure grouped', () => {
    expect(formatCell(2013, 'year')).toBe('2013');
    expect(formatCell('2013', 'CalendarYear')).toBe('2013');
    expect(formatCell(2013, 'nam')).toBe('2013');
    expect(formatCell(2013, 'fiscal_year')).toBe('2013');
    expect(formatCell(11000, 'CustomerKey')).toBe('11000');
    expect(formatCell(12345, 'order_id')).toBe('12345');
    expect(formatCell(2013, 'revenue')).toBe('2.013');
    expect(formatCell(2013)).toBe('2.013');
    expect(formatCell(2013.5, 'year')).toBe('2.013,5');
    expect(formatCell(2013, 'name')).toBe('2.013');
    expect(formatCell(2013, 'paid')).toBe('2.013');
    expect(formatCell(2013, 'Vietnam')).toBe('2.013');
    expect(formatCell(11000, 'ProductID')).toBe('11000');
  });

  it('does not treat order codes as numbers', () => {
    expect(formatCell('SO-001')).toBe('SO-001');
    expect(toNumber('12abc')).toBeNull();
  });
});

describe('isNumericColumn', () => {
  it('detects numeric columns including numeric strings and nulls', () => {
    expect(isNumericColumn([1, '2.5', null])).toBe(true);
    expect(isNumericColumn(['a', 1])).toBe(false);
    expect(isNumericColumn([null, undefined])).toBe(false);
    expect(isNumericColumn([])).toBe(false);
  });
});

describe('formatElapsed', () => {
  it('says how long something waited in Vietnamese', () => {
    expect(formatElapsed(30)).toBe('vừa xong');
    expect(formatElapsed(360)).toBe('6 phút');
    expect(formatElapsed(3600)).toBe('1 giờ');
    expect(formatElapsed(7500)).toBe('2 giờ 05 phút');
    expect(formatElapsed(270000)).toBe('3 ngày');
  });

  it('shows a dash for nothing to measure', () => {
    expect(formatElapsed(null)).toBe('—');
    expect(formatElapsed(-1)).toBe('—');
  });
});

describe('formatMoneyShort', () => {
  it('writes money the short Vietnamese way', () => {
    expect(formatMoneyShort('1200000')).toBe('1,2 triệu đ');
    expect(formatMoneyShort(3_500_000_000)).toBe('3,5 tỷ đ');
    expect(formatMoneyShort(8000)).toBe('8.000 đ');
  });
});

describe('parseNumber', () => {
  it('reads what a person types in Vietnamese: grouping dots, a decimal comma', () => {
    // A dot followed by groups of three digits groups them: "1.000" is a thousand, not one.
    expect(parseNumber('1.000')).toBe(1000);
    expect(parseNumber('12.500.000')).toBe(12500000);
    expect(parseNumber('1.234,5')).toBe(1234.5);
    expect(parseNumber('0,25')).toBe(0.25);
    expect(parseNumber('-3,5')).toBe(-3.5);
    expect(parseNumber('1 000 000')).toBe(1000000);
  });

  it('takes a dot not followed by groups of three as the decimal point it was typed as', () => {
    expect(parseNumber('1.5')).toBe(1.5);
    expect(parseNumber('0.25')).toBe(0.25);
  });

  it('says what is not a number', () => {
    expect(parseNumber('')).toBeNull();
    expect(parseNumber('abc')).toBeNull();
    expect(parseNumber('1,2,3')).toBeNull();
    expect(parseNumber('1.2.3')).toBeNull();
  });

  it('follows the organisation’s marks', () => {
    try {
      setNumberLocale('en-US');
      expect(parseNumber('1,000')).toBe(1000);
      expect(parseNumber('1,234.5')).toBe(1234.5);
      expect(parseNumber('1,5')).toBe(1.5);
    } finally {
      setNumberLocale(null);
    }
  });
});

import fc from 'fast-check';
import { afterEach, describe, expect, it } from 'vitest';
import { formatNumber, setNumberLocale } from './formatVN';

/*
 * formatNumber on Intl.NumberFormat (13/12/2026). The reference is the server's rule
 * (libs/language.number: Decimal(str(value)) rounded half up): the figure's shortest decimal
 * text, rounded half up, grouped by three in the organisation's marks. The hand-written version
 * this replaced rounded the double's binary value with toFixed, so 8712137267.398415 to five
 * places read …39841 on screen and …39842 in an answer; fast-check found it.
 */
function reference(n: number, max: number, min: number, group: string, decimal: string): string {
  const [whole, fraction = ''] = Math.abs(n).toString().split('.');
  const digits = BigInt(whole + fraction.padEnd(max + 1, '0').slice(0, max + 1));
  let kept = digits / 10n;
  if (digits % 10n >= 5n) kept += 1n;
  const text = kept.toString().padStart(max + 1, '0');
  const intPart = max ? text.slice(0, -max) : text;
  let fracPart = max ? text.slice(-max) : '';
  while (fracPart.length > min && fracPart.endsWith('0')) fracPart = fracPart.slice(0, -1);
  const sign = n < 0 && kept !== 0n ? '-' : '';
  let grouped = '';
  for (let i = 0; i < intPart.length; i++) {
    const fromEnd = intPart.length - i;
    grouped += intPart[i];
    if (fromEnd > 1 && (fromEnd - 1) % 3 === 0) grouped += group;
  }
  return fracPart ? `${sign}${grouped}${decimal}${fracPart}` : `${sign}${grouped}`;
}

const LOCALES: Array<[string, string, string]> = [
  ['vi-VN', '.', ','],
  ['en-US', ',', '.'],
];

describe('formatNumber on Intl', () => {
  afterEach(() => setNumberLocale('vi-VN'));

  it("rounds and groups as the server's answers do", () => {
    fc.assert(
      fc.property(
        fc.oneof(
          fc
            .double({ min: -1e15, max: 1e15, noNaN: true, noDefaultInfinity: true })
            .filter((x) => !x.toString().includes('e')),
          fc.integer({ min: -1e9, max: 1e9 }),
          // Halves at every place, where rounding differs between implementations if it does.
          fc.integer({ min: -99999, max: 99999 }).map((k) => k / 1000 + 0.0005),
        ),
        fc.integer({ min: 0, max: 6 }),
        fc.integer({ min: 0, max: 6 }),
        fc.constantFrom(...LOCALES),
        (n, max, minAsked, [tag, group, decimal]) => {
          setNumberLocale(tag);
          const min = Math.min(minAsked, max);
          expect(formatNumber(n, { maxFractionDigits: max, minFractionDigits: minAsked })).toBe(
            reference(n, max, min, group, decimal),
          );
        },
      ),
      { numRuns: 3000 },
    );
  });
});

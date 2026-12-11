/** The dashboard's figures (AN-11): the latest complete month, never one the data stops in. */
import { describe, expect, it } from 'vitest';
import { kpiTiles, whyQuestion } from './kpiBoard';

const months = (code: string, values: Record<string, number>) =>
  Object.entries(values).map(([period, value]) => [code, period, String(value)]);

describe('kpiTiles', () => {
  it('reads the latest month, its change and the last twelve months', () => {
    const monthly = months(
      'DOANH_THU',
      Object.fromEntries(
        Array.from({ length: 14 }, (_, i) => [`2013-${String((i % 12) + 1).padStart(2, '0')}`, i]),
      ),
    ).concat(months('SO_DON', { '2013-11': 200, '2013-12': 150 }));
    const tiles = kpiTiles(monthly, []);
    const orders = tiles.get('SO_DON')!;
    expect(orders.period).toBe('2013-12');
    expect(orders.previous_period).toBe('2013-11');
    expect(orders.change).toBeCloseTo(-0.25);
    expect(orders.partial_note).toBeNull();
    expect(tiles.get('DOANH_THU')!.series).toHaveLength(12);
  });

  it('leaves out a month the data stops in, and names it', () => {
    const monthly = months('DOANH_THU', { '2013-11': 100, '2013-12': 120, '2014-01': 12 });
    const daily = [
      ['DOANH_THU', '2014-01-01', '1'],
      ['DOANH_THU', '2014-01-28', '2'],
    ];
    const tile = kpiTiles(monthly, daily).get('DOANH_THU')!;
    expect(tile.period).toBe('2013-12');
    expect(tile.value).toBe(120);
    expect(tile.change).toBeCloseTo(0.2);
    expect(tile.partial_note).toBe('Tháng 2014-01 chưa đủ dữ liệu (đến 28/01)');
  });

  it('keeps a month whose last day has data, and has no change without a month before', () => {
    const tile = kpiTiles(months('X', { '2014-01': 5 }), [['X', '2014-01-31', '1']]).get('X')!;
    expect(tile.period).toBe('2014-01');
    expect(tile.change).toBeNull();
    expect(tile.partial_note).toBeNull();
  });

  it('asks why the latest month moved from the one before, naming the months only', () => {
    const tile = kpiTiles(months('X', { '2013-11': 100, '2013-12': 80 }), []).get('X')!;
    expect(whyQuestion('Doanh thu Internet', tile)).toBe(
      'Vì sao Doanh thu Internet tháng 12/2013 giảm so với tháng 11/2013?',
    );
    const alone = kpiTiles(months('Y', { '2013-12': 80 }), []).get('Y')!;
    expect(whyQuestion('Y', alone)).toBeNull();
  });
});

import { describe, expect, it } from 'vitest';
import { groupByRecency, RECENCY_LABEL } from './recency';

const NOW = new Date('2026-12-19T01:00:00+07:00');
const row = (id: string, last_question_at: string) => ({ id, last_question_at });
const groupOf = (at: string, now = NOW) => groupByRecency([row('x', at)], now)[0].group;

describe('groupByRecency', () => {
  it('cuts days at midnight in Ho Chi Minh time', () => {
    expect(groupOf('2026-12-18T23:59:00+07:00')).toBe('yesterday');
    expect(groupOf('2026-12-19T00:00:00+07:00')).toBe('today');
  });

  it('buckets by calendar days back', () => {
    expect(groupOf('2026-12-13T12:00:00+07:00')).toBe('week');
    expect(groupOf('2026-12-12T12:00:00+07:00')).toBe('month');
    expect(groupOf('2026-11-19T12:00:00+07:00')).toBe('month');
    expect(groupOf('2026-11-18T12:00:00+07:00')).toBe('older');
  });

  it('puts a future time in today', () => {
    expect(groupOf('2026-12-25T12:00:00+07:00')).toBe('today');
  });

  it('does not depend on the zone `now` is written in', () => {
    const utc = new Date('2026-12-18T18:00:00Z');
    expect(groupOf('2026-12-18T23:59:00+07:00', utc)).toBe('yesterday');
    expect(groupOf('2026-12-19T00:00:00+07:00', utc)).toBe('today');
  });

  it('returns nothing for nothing and keeps input order inside a group', () => {
    expect(groupByRecency([], NOW)).toEqual([]);
    const out = groupByRecency(
      [
        row('a', '2026-12-19T00:30:00+07:00'),
        row('b', '2026-12-18T10:00:00+07:00'),
        row('c', '2026-12-19T00:10:00+07:00'),
      ],
      NOW,
    );
    expect(out.map((g) => [g.group, g.rows.map((r) => r.id)])).toEqual([
      ['today', ['a', 'c']],
      ['yesterday', ['b']],
    ]);
  });

  it('labels every group in Vietnamese', () => {
    expect(Object.values(RECENCY_LABEL)).toEqual([
      'Hôm nay',
      'Hôm qua',
      '7 ngày qua',
      '30 ngày qua',
      'Cũ hơn',
    ]);
  });
});

import { describe, expect, it } from 'vitest';
import { chipDraft, chipEditor, chipValue, periodFromText, periodText } from './chipEdit';

describe('chipEdit', () => {
  it('reads a period as a person writes it, and sends what the api takes', () => {
    expect(periodText('2026-09-01/2026-10-01')).toBe('09/2026');
    expect(periodText('2026-12-01/2027-01-01')).toBe('12/2026');
    expect(periodText('2026-Q3')).toBe('Q3/2026');
    expect(periodText('2026-09-01/2026-09-15')).toBeNull();
    expect(periodFromText('09/2026')).toBe('2026-09');
    expect(periodFromText('9/2026')).toBe('2026-09');
    expect(periodFromText('Q3/2026')).toBe('2026-Q3');
    expect(periodFromText('30/09/2026')).toBe('2026-09-30');
    expect(() => periodFromText('31/02/2026')).toThrow('Kỳ viết');
    expect(() => periodFromText('13/2026')).toThrow('Kỳ viết');
  });

  it('edits a filter by its member and keeps its dimension', () => {
    const filter = { kind: 'filter', value: 'vung=bac_bo' };
    expect(chipEditor(filter)?.type).toBe('text');
    expect(chipDraft(filter)).toBe('bac_bo');
    expect(chipValue(filter, ' trung_bo ')).toBe('vung=trung_bo');
  });

  it('offers no editor for a metric, a dimension or a free range', () => {
    expect(chipEditor({ kind: 'metric', value: 'NPL' })).toBeNull();
    expect(chipEditor({ kind: 'dimension', value: 'vung' })).toBeNull();
    expect(chipEditor({ kind: 'period', value: '2026-09-01/2026-09-15' })).toBeNull();
    expect(chipEditor({ kind: 'analysis', value: 'running_total' })?.type).toBe('choice');
  });
});

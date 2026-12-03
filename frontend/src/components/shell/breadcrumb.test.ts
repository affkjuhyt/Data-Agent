import { describe, expect, it } from 'vitest';
import { combineCrumbs, routeCrumbs } from './breadcrumb';

describe('breadcrumb', () => {
  it('builds a trail of links down to the current page', () => {
    const crumbs = combineCrumbs(routeCrumbs('data', 'LINEAGE'), null);
    expect(crumbs.map((c) => c.label)).toEqual(['Dữ liệu', 'SQL', 'Dòng dữ liệu']);
    expect(crumbs[0].area).toBe('data');
    expect(crumbs[0].current).toBeUndefined();
    expect(crumbs[1]).toMatchObject({ area: 'data', page: 'SQL' });
    expect(crumbs[2]).toMatchObject({ current: true });
    expect(crumbs[2].area).toBeUndefined();
  });

  it('keeps the record name and leaves its parents as links', () => {
    const crumbs = combineCrumbs(routeCrumbs('data', 'SOURCE'), ['Dữ liệu', 'Nguồn', 'Kho AC']);
    expect(crumbs.map((c) => [c.label, Boolean(c.area), Boolean(c.current)])).toEqual([
      ['Dữ liệu', true, false],
      ['Nguồn', true, false],
      ['Kho AC', false, true],
    ]);
  });

  it('drops a stale group name when the door already covers it', () => {
    const crumbs = combineCrumbs(routeCrumbs('data', 'GLOSSARY'), [
      'Dữ liệu',
      'Ngữ nghĩa',
      'Từ điển nghiệp vụ',
    ]);
    expect(crumbs.map((c) => c.label)).toEqual(['Dữ liệu', 'Chỉ số', 'Từ điển nghiệp vụ']);
    expect(crumbs[2].current).toBe(true);
  });

  it('is a single crumb on an area landing', () => {
    expect(combineCrumbs(routeCrumbs('analysis', undefined), null)).toEqual([
      { label: 'Phân tích', current: true },
    ]);
  });
});

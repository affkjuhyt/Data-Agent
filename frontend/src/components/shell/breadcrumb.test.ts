import { render, screen } from '@testing-library/react';
import { createElement } from 'react';
import { afterEach, describe, expect, it } from 'vitest';
import { combineCrumbs, CrumbNav, routeCrumbs } from './breadcrumb';

describe('breadcrumb', () => {
  it('builds a trail of links down to the current page', () => {
    const crumbs = combineCrumbs(routeCrumbs('data', 'LINEAGE'), null);
    expect(crumbs.map((c) => c.label)).toEqual(['Dữ liệu', 'Lineage']);
    expect(crumbs[0].area).toBe('data');
    expect(crumbs[0].current).toBeUndefined();
    expect(crumbs[1]).toMatchObject({ current: true });
    expect(crumbs[1].area).toBeUndefined();
  });

  it('keeps the record name and leaves its parents as links', () => {
    const crumbs = combineCrumbs(routeCrumbs('data', 'SOURCE'), [
      'Dữ liệu',
      'Cơ sở dữ liệu',
      'Kho AC',
    ]);
    expect(crumbs.map((c) => [c.label, Boolean(c.area), Boolean(c.current)])).toEqual([
      ['Dữ liệu', true, false],
      ['Cơ sở dữ liệu', true, false],
      ['Kho AC', false, true],
    ]);
  });

  it('drops a stale group name when the door already covers it', () => {
    const crumbs = combineCrumbs(routeCrumbs('data', 'CATALOG'), [
      'Dữ liệu',
      'Ngữ nghĩa',
      'Danh mục',
    ]);
    expect(crumbs.map((c) => c.label)).toEqual(['Dữ liệu', 'Chỉ số', 'Danh mục']);
    expect(crumbs[2].current).toBe(true);
  });

  it('is a single crumb on an area landing', () => {
    expect(combineCrumbs(routeCrumbs('analyst', undefined), null)).toEqual([
      { label: 'Phân tích', current: true },
    ]);
  });
});

describe('breadcrumb outside the shell', () => {
  type Config = { __DATA_AGENT_CONFIG__?: Record<string, string> };
  afterEach(() => delete (window as Window & Config).__DATA_AGENT_CONFIG__);

  it("links a crumb to its app's own host", () => {
    (window as Window & Config).__DATA_AGENT_CONFIG__ = {
      VITE_APP_HOSTS: JSON.stringify({ root: 'x.com', data: 'data.x.com' }),
    };
    render(
      createElement(CrumbNav, { crumbs: combineCrumbs(routeCrumbs('data', 'LINEAGE'), null) }),
    );
    expect(screen.getByRole('link', { name: 'Dữ liệu' })).toHaveAttribute(
      'href',
      'https://data.x.com/',
    );
  });
});

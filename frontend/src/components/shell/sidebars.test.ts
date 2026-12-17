import { describe, expect, it } from 'vitest';
import { AREA_RAILS, DOOR_LINKS, firstPageOf, RAIL_PARENT, visibleRails } from '../../constants';
import { ROUTE_MAP, SINGLE_SCREEN } from '../../routes';
import type { AreaId } from './areas';

const railIds = (area: AreaId) =>
  (AREA_RAILS[area] ?? []).flatMap((group) => group.items.map((item) => item.id));

describe('sidebars', () => {
  const apps: AreaId[] = ['agents', 'data', 'analyst', 'admin'];

  it.each(apps)('reaches every page of %s from its sidebar', (area) => {
    const doors = Object.values(DOOR_LINKS[area] ?? {}).flatMap((links) =>
      links.map((link) => link.id),
    );
    const reachable = new Set([
      ...railIds(area),
      ...doors,
      ...Object.keys(RAIL_PARENT[area] ?? {}),
    ]);
    const missing = Object.keys(ROUTE_MAP[area]).filter(
      (page) => page !== SINGLE_SCREEN && !reachable.has(page),
    );
    expect(missing).toEqual([]);
  });

  it.each(apps)('lists no page of %s both on the rail and as a door link', (area) => {
    const doors = Object.values(DOOR_LINKS[area] ?? {}).flatMap((links) =>
      links.map((link) => link.id),
    );
    expect(doors.filter((id) => railIds(area).includes(id))).toEqual([]);
  });

  it('shows an asker in Dữ liệu what they see today', () => {
    const ids = visibleRails('data', 'ask')?.flatMap((group) => group.items.map((i) => i.id));
    expect(ids).toEqual(['SOURCES', 'UPLOAD', 'COLLECTIONS']);
  });

  it('opens each app on the first page the viewer sees', () => {
    expect(firstPageOf('agents')).toBe('TEAM');
    expect(firstPageOf('analyst')).toBe('ASK');
    expect(firstPageOf('data', 'ask', [])).toBe('UPLOAD');
    expect(firstPageOf('data')).toBe('SOURCES');
    expect(firstPageOf('home')).toBeUndefined();
  });
});

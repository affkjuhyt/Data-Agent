import { legacyTarget } from '../../appHosts';
import type { AreaId } from '../../components/shell/areas';
import type { AppNotification } from '../../lib/v1/notifications';
import { ROUTE_MAP } from '../../routes';
import { requestTarget } from '../inbox/subjectRoute';

export interface NotificationRoute {
  area: AreaId;
  page?: string;
  id?: string;
  query?: Record<string, string>;
}

const isArea = (area: string): area is AreaId => Object.hasOwn(ROUTE_MAP, area);

/** Where a notification row leads: its request, else the app page its link names; null when it only informs. */
export function routeOf(item: AppNotification): NotificationRoute | null {
  if (item.request) return requestTarget({ id: item.request });
  const target = item.link ? legacyTarget(item.link) : null;
  if (!target || !isArea(target.area)) return null;
  if (target.page && !Object.hasOwn(ROUTE_MAP[target.area], target.page)) return null;
  return { ...target, area: target.area };
}

/** "Hôm nay", "Hôm qua", then the date for anything older. */
export function dayGroupOf(createdAt: string, now: Date): string {
  const day = new Date(createdAt);
  const startOf = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOf(now) - startOf(day)) / 86_400_000);
  if (days <= 0) return 'Hôm nay';
  if (days === 1) return 'Hôm qua';
  return `${String(day.getDate()).padStart(2, '0')}/${String(day.getMonth() + 1).padStart(2, '0')}`;
}

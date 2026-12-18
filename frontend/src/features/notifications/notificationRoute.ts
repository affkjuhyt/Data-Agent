import type { AreaId } from '../../components/shell/areas';
import type { AppNotification } from '../../lib/v1/notifications';
import { requestTarget, type RequestTarget } from '../inbox/subjectRoute';

export interface NotificationRoute {
  area: AreaId;
  page?: string;
  id?: string;
  query?: RequestTarget['query'];
}

/** Where a notification row leads; null when it only informs. */
export function routeOf(item: AppNotification): NotificationRoute | null {
  const target = item.target;
  if (!target) return null;
  switch (target.kind) {
    case 'run':
      return { area: 'agents', page: 'RUN', id: target.id };
    case 'proposal':
    case 'hitl':
      // The notification carries the request's id, not its object: the drawer opens on Trang chủ.
      return requestTarget({ id: target.id });
  }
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

import { Button } from '../../design-system/Button';
import { Icon, type IconName } from '../../design-system/Icon';
import { cn } from '../../lib/utils';
import type { AreaId } from './areas';

/*
 * Under 768px the sidebar hides and these tabs take its place. An asker gets the four doors.
 * A steward gets Hỏi, Dữ liệu, the bell and Bản tin. Dữ liệu opens Nguồn; the other data doors
 * stay on the desktop sidebar. The bell opens on "Chờ bạn" and counts what waits.
 */
type MobileTab = 'ask' | 'pinned' | 'mine' | 'digest' | 'sources' | 'bell';

// The bell has no area: it opens the notification drawer over the current page.
type Tab = { id: MobileTab; label: string; icon: IconName; area?: AreaId; page?: string };
const ASK: Tab = { id: 'ask', label: 'Hỏi', icon: 'chat', area: 'analyst', page: 'ASK' };
const DIGEST: Tab = {
  id: 'digest',
  label: 'Bản tin',
  icon: 'file',
  area: 'analyst',
  page: 'DIGEST',
};

const TABS: Tab[] = [
  ASK,
  { id: 'sources', label: 'Dữ liệu', icon: 'database', area: 'data', page: 'SOURCES' },
  { id: 'bell', label: 'Thông báo', icon: 'bell' },
  DIGEST,
];

const ASKER_TABS: Tab[] = [
  ASK,
  { id: 'pinned', label: 'Ghim', icon: 'bookmark', area: 'analyst', page: 'DASHBOARD' },
  { id: 'mine', label: 'Của tôi', icon: 'users', area: 'analyst', page: 'SESSIONS' },
  DIGEST,
];

/** The tab a page belongs to. A steward's Dữ liệu covers the data doors; other areas have none. */
export const mobileTabOf = (
  area: AreaId,
  page: string | undefined,
  canPrepare = false,
): MobileTab | undefined => {
  if (area === 'analyst') {
    if (page === 'ASK' || page === 'RECEIPT') return 'ask';
    if (page === 'DIGEST') return 'digest';
    if (!canPrepare && (page === 'DASHBOARD' || page === 'WATCH')) return 'pinned';
    if (!canPrepare && page === 'SESSIONS') return 'mine';
    return undefined;
  }
  if (canPrepare && area === 'data') return 'sources';
  return undefined;
};

export function MobileTabBar({
  active,
  needsYouCount,
  canPrepare = false,
  onSelect,
  onOpenInbox,
}: {
  active: MobileTab | undefined;
  needsYouCount?: number;
  /** A steward gets Dữ liệu and the bell. Everyone else gets Ghim and Của tôi. */
  canPrepare?: boolean;
  onSelect: (area: AreaId, page?: string) => void;
  onOpenInbox: () => void;
}) {
  const tabs = canPrepare ? TABS : ASKER_TABS;
  return (
    <nav
      aria-label="Điều hướng"
      className="fixed inset-x-0 bottom-0 z-[var(--z-topbar)] flex justify-between border-t border-border bg-card px-da-lg pb-[max(8px,env(safe-area-inset-bottom))] pt-da-md min-[768px]:hidden"
    >
      {tabs.map((tab) => {
        const current = tab.id === active;
        const count = tab.id === 'bell' ? needsYouCount : undefined;
        return (
          <Button
            key={tab.id}
            kind="ghost"
            size="sm"
            aria-current={current ? 'page' : undefined}
            onClick={() => (tab.area ? onSelect(tab.area, tab.page) : onOpenInbox())}
            className={cn(
              'relative h-auto w-[72px] flex-col gap-da-xs px-0 py-0 da-label',
              current ? 'text-primary' : 'text-muted-foreground',
            )}
          >
            <Icon name={tab.icon} />
            {tab.label}
            {count !== undefined && count > 0 && (
              <span className="absolute -top-1 left-[calc(50%+4px)] min-w-4 rounded-full bg-warning px-1 text-center da-caption text-primary-foreground">
                {count}
              </span>
            )}
          </Button>
        );
      })}
    </nav>
  );
}

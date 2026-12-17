import { Bell, Bot, Home, Search } from 'lucide-react';
import type { ReactNode } from 'react';
import { Avatar } from '../../design-system/Avatar';
import { Menu } from '../../design-system/Menu';
import { cn } from '../../lib/utils';
import { AppLink } from './AppLink';
import { AppSwitcher } from './AppSwitcher';
import type { AreaDef, AreaId } from './areas';

const ICON = { className: 'size-5', strokeWidth: 1.5, 'aria-hidden': true } as const;
const RAIL_BUTTON =
  'relative inline-flex size-10 shrink-0 items-center justify-center rounded-md text-shell-muted transition-colors duration-150 hover:bg-shell-hover hover:text-shell-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-shell-foreground';
const RAIL_ACTIVE = 'bg-shell-hover text-shell-foreground';

/**
 * The dark column on every screen: the app switcher and Trang chủ on top; search, notifications,
 * the agent and the account at the bottom. Under 768px it lies flat as a bar along the top.
 * `spaceMenu` shows on a phone always, and on a desktop only when no sidebar holds one
 * (`spaceInSidebar` false: Trang chủ, a collapsed sidebar).
 */
export function AppRail({
  apps,
  active,
  needsYouCount,
  onPickApp,
  appHref,
  onOpenCommand,
  onOpenNotifications,
  agentOpen,
  onToggleAgent,
  userName,
  onOpenAccount,
  onLogout,
  spaceMenu,
  spaceInSidebar = false,
}: {
  apps: AreaDef[];
  active: AreaId;
  needsYouCount?: number;
  onPickApp: (app: AreaId) => void;
  appHref: (app: AreaId) => string;
  onOpenCommand: () => void;
  onOpenNotifications: () => void;
  agentOpen: boolean;
  onToggleAgent: () => void;
  userName: string;
  onOpenAccount?: (page: string) => void;
  onLogout?: () => void;
  spaceMenu?: ReactNode;
  spaceInSidebar?: boolean;
}) {
  const unread = needsYouCount !== undefined && needsYouCount > 0 ? needsYouCount : 0;
  return (
    <aside
      aria-label="Ứng dụng"
      className="z-[var(--z-topbar)] flex w-14 shrink-0 flex-col items-center gap-1 bg-shell py-2 text-shell-foreground max-[767px]:h-12 max-[767px]:w-full max-[767px]:flex-row max-[767px]:px-2 max-[767px]:py-0"
    >
      <nav aria-label="Điều hướng app" className="contents">
        <AppSwitcher
          apps={apps}
          active={active}
          onPick={onPickApp}
          hrefOf={appHref}
          triggerClassName={RAIL_BUTTON}
        />
        <AppLink
          area="home"
          aria-label="Trang chủ"
          aria-current={active === 'home' ? 'page' : undefined}
          className={cn(RAIL_BUTTON, active === 'home' && RAIL_ACTIVE)}
        >
          <Home {...ICON} />
        </AppLink>
      </nav>
      {spaceMenu && (
        <div data-rail-space className={cn('min-w-0', spaceInSidebar && 'min-[768px]:hidden')}>
          {spaceMenu}
        </div>
      )}
      <span className="flex-1" aria-hidden />
      <button
        type="button"
        onClick={onOpenCommand}
        aria-label="Tìm mọi thứ (⌘K)"
        title="Tìm mọi thứ (⌘K)"
        className={RAIL_BUTTON}
      >
        <Search {...ICON} />
      </button>
      <button
        type="button"
        onClick={onOpenNotifications}
        aria-label={unread ? `Thông báo, ${unread} việc chờ bạn` : 'Thông báo'}
        title="Thông báo"
        className={RAIL_BUTTON}
      >
        <Bell {...ICON} />
        {unread > 0 && (
          <span
            aria-hidden
            className="absolute right-0.5 top-0.5 min-w-4 rounded-sm bg-shell-foreground px-1 text-[10px] font-medium leading-4 text-shell tabular-nums"
          >
            {unread}
          </span>
        )}
      </button>
      <button
        type="button"
        onClick={onToggleAgent}
        aria-pressed={agentOpen}
        aria-label="Agent (phím .)"
        title="Agent (phím .)"
        className={cn(
          RAIL_BUTTON,
          agentOpen && 'bg-shell-foreground text-shell hover:bg-shell-foreground hover:text-shell',
        )}
      >
        <Bot {...ICON} />
      </button>
      <Menu
        label="Tài khoản"
        triggerKind="custom"
        triggerClassName={RAIL_BUTTON}
        trigger={<Avatar name={userName} />}
        placement="right bottom"
        items={[
          { label: 'Hồ sơ', icon: 'users', onSelect: () => onOpenAccount?.('PROFILE') },
          { label: 'Thông báo', icon: 'bell', onSelect: () => onOpenAccount?.('NOTIFICATIONS') },
          { label: 'Phím tắt', onSelect: () => onOpenAccount?.('SHORTCUTS') },
          { kind: 'separator' },
          { label: 'Đăng xuất', onSelect: () => onLogout?.() },
        ]}
      />
    </aside>
  );
}

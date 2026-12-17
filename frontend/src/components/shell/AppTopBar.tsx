import { Bell, Bot, ChevronDown, Search } from 'lucide-react';
import { Avatar } from '../../design-system/Avatar';
import { Menu } from '../../design-system/Menu';
import { cn } from '../../lib/utils';
import { AppLink } from './AppLink';
import type { AreaId } from './areas';

interface Workspace {
  id: string;
  name: string;
}

const ICON = { className: 'size-4', strokeWidth: 1.5, 'aria-hidden': true } as const;
const SHELL_BUTTON =
  'inline-flex h-8 items-center gap-2 rounded-md px-2 text-[13px] text-shell-muted transition-colors duration-150 hover:bg-shell-hover hover:text-shell-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-shell-foreground';

/** The dark bar on every screen: Data Space, the areas, search, Cần bạn, the agent, the account. */
export function AppTopBar({
  areas,
  activeArea,
  needsYouCount,
  workspaceName,
  workspaces,
  onWorkspace,
  onOpenCommand,
  onOpenNotifications,
  onOpenAccount,
  onLogout,
  agentOpen,
  onToggleAgent,
  userName,
}: {
  areas: { id: AreaId; label: string }[];
  activeArea: AreaId;
  needsYouCount?: number;
  workspaceName: string;
  workspaces: Workspace[];
  onWorkspace: (id: string) => void;
  onOpenCommand: () => void;
  onOpenNotifications?: () => void;
  onOpenAccount?: (page: string) => void;
  onLogout?: () => void;
  agentOpen: boolean;
  onToggleAgent: () => void;
  userName: string;
}) {
  return (
    <header className="sticky top-0 z-[var(--z-topbar)] flex h-12 shrink-0 items-center gap-1 bg-shell px-3 text-shell-foreground">
      <AppLink
        area="home"
        aria-label="Data Agent, trang chủ"
        className="mr-2 flex h-8 items-center rounded-md px-1 text-[15px] font-semibold tracking-tight focus-visible:outline-2 focus-visible:outline-shell-foreground"
      >
        Data Agent
      </AppLink>
      <WorkspaceSwitcher name={workspaceName} workspaces={workspaces} onSelect={onWorkspace} />
      <span className="mx-2 h-5 w-px bg-shell-hover max-[767px]:hidden" aria-hidden />

      <nav
        aria-label="Khu vực"
        className="flex min-w-0 items-center gap-0.5 overflow-x-auto max-[767px]:hidden"
      >
        {areas.map((area) => (
          <AppLink
            key={area.id}
            area={area.id}
            aria-current={area.id === activeArea ? 'page' : undefined}
            className={cn(
              SHELL_BUTTON,
              'shrink-0 px-2.5',
              area.id === activeArea && 'bg-shell-hover text-shell-foreground',
            )}
          >
            {area.label}
            {area.id === 'needs-you' && needsYouCount !== undefined && needsYouCount > 0 && (
              <span className="rounded-sm bg-shell-foreground px-1 text-[11px] font-medium leading-4 text-shell tabular-nums">
                {needsYouCount}
              </span>
            )}
          </AppLink>
        ))}
      </nav>

      <span className="flex-1" aria-hidden />

      <button
        type="button"
        onClick={onOpenCommand}
        aria-label="Tìm mọi thứ (⌘K)"
        className={cn(SHELL_BUTTON, 'w-[240px] bg-shell-hover max-[1279px]:w-auto')}
      >
        <Search {...ICON} />
        <span className="flex-1 text-left max-[1279px]:hidden">Tìm trang, dữ liệu, chỉ số…</span>
        <kbd className="font-mono text-[11px] max-[1279px]:hidden">⌘K</kbd>
      </button>
      <button
        type="button"
        onClick={onToggleAgent}
        aria-pressed={agentOpen}
        aria-label="Agent (phím .)"
        className={cn(
          SHELL_BUTTON,
          agentOpen && 'bg-shell-foreground text-shell hover:bg-shell-foreground hover:text-shell',
        )}
      >
        <Bot {...ICON} />
        <span className="max-[1023px]:hidden">Agent</span>
      </button>
      <button
        type="button"
        onClick={onOpenNotifications}
        aria-label="Thông báo"
        className={SHELL_BUTTON}
      >
        <Bell {...ICON} />
      </button>
      <Menu
        label="Tài khoản"
        trigger={<Avatar name={userName} />}
        items={[
          { label: 'Hồ sơ', icon: 'users', onSelect: () => onOpenAccount?.('PROFILE') },
          { label: 'Thông báo', icon: 'bell', onSelect: () => onOpenAccount?.('NOTIFICATIONS') },
          { label: 'Phím tắt', onSelect: () => onOpenAccount?.('SHORTCUTS') },
          { kind: 'separator' },
          { label: 'Đăng xuất', onSelect: () => onLogout?.() },
        ]}
      />
    </header>
  );
}

function WorkspaceSwitcher({
  name,
  workspaces,
  onSelect,
}: {
  name: string;
  workspaces: Workspace[];
  onSelect: (id: string) => void;
}) {
  if (workspaces.length <= 1)
    return <span className="px-2 text-[13px] text-shell-muted">{name}</span>;
  return (
    <Menu
      label={`Data Space: ${name}`}
      triggerKind="custom"
      trigger={
        <>
          <span className="max-w-[180px] truncate">{name}</span>
          <ChevronDown {...ICON} />
        </>
      }
      triggerClassName={SHELL_BUTTON}
      placement="bottom start"
      items={workspaces.map((ws) => ({
        label: ws.name,
        selected: ws.name === name,
        onSelect: () => onSelect(ws.id),
      }))}
    />
  );
}

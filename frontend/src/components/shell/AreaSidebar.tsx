import { PanelLeftClose } from 'lucide-react';
import { doorLinksFor, railFor, railItemOf, type Surface, visibleRails } from '../../constants';
import { Icon, type IconName } from '../../design-system/Icon';
import { cn } from '../../lib/utils';
import { AppLink } from './AppLink';
import type { AreaId } from './areas';
import { SpaceMenu, type SpaceOption } from './SpaceMenu';

/**
 * The open app's sidebar: its name and Data Space, then every page in titled sections, each rail
 * page followed by the pages that hang off it.
 */
export function AreaSidebar({
  area,
  page,
  surface,
  capabilities,
  counts,
  onCollapse,
  appLabel,
  workspaceName,
  workspaces,
  onWorkspace,
}: {
  area: AreaId;
  page: string | undefined;
  surface: Surface;
  capabilities: string[];
  counts: Record<string, number>;
  onCollapse: () => void;
  appLabel: string;
  workspaceName: string;
  workspaces: SpaceOption[];
  onWorkspace: (id: string) => void;
}) {
  const groups = railFor(visibleRails(area, surface), capabilities)?.map((group) => ({
    ...group,
    items: group.items.map((item) => ({
      ...item,
      children: doorLinksFor(area, item.id, capabilities),
    })),
  }));
  if (!groups) return null;
  const listed = new Set(
    groups.flatMap((group) =>
      group.items.flatMap((item) => [item.id, ...item.children.map((child) => child.id)]),
    ),
  );
  // A detail page (one source, one table) lights the page it belongs to.
  const activeId = page && listed.has(page) ? page : railItemOf(area, page);
  return (
    <nav
      aria-label="Trang của khu vực"
      className="flex w-[220px] shrink-0 flex-col border-r border-border bg-muted max-[767px]:hidden"
    >
      <div className="flex shrink-0 flex-col gap-1 border-b border-border px-2 pb-3 pt-3">
        <h2 className="px-2 text-[15px] font-semibold leading-6 tracking-tight text-foreground">
          {appLabel}
        </h2>
        <SpaceMenu
          name={workspaceName}
          options={workspaces}
          onSelect={onWorkspace}
          className="flex h-8 w-full items-center gap-2 rounded-md border border-border bg-card px-2 text-[13px] text-foreground hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring"
        />
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-2 py-3">
        {groups.map((group) => (
          <div key={group.label} className="flex flex-col">
            <span className="px-2 pb-1 text-[11px] font-medium uppercase leading-4 tracking-wider text-muted-foreground">
              {group.label}
            </span>
            {group.items.map((item) => (
              <div key={item.id} className="flex flex-col">
                <SidebarLink
                  area={area}
                  id={item.id}
                  label={item.label}
                  icon={item.icon}
                  active={activeId === item.id}
                  count={counts[item.id]}
                />
                {item.children.map((child) => (
                  <SidebarLink
                    key={child.id}
                    area={area}
                    id={child.id}
                    label={child.label}
                    active={activeId === child.id}
                    nested
                  />
                ))}
              </div>
            ))}
          </div>
        ))}
      </div>
      <button
        type="button"
        onClick={onCollapse}
        className="flex h-10 shrink-0 items-center gap-2 border-t border-border px-4 text-[13px] text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
      >
        <PanelLeftClose className="size-4" strokeWidth={1.5} aria-hidden />
        Thu gọn
      </button>
    </nav>
  );
}

function SidebarLink({
  area,
  id,
  label,
  icon,
  active,
  count,
  nested = false,
}: {
  area: AreaId;
  id: string;
  label: string;
  icon?: IconName;
  active: boolean;
  count?: number;
  nested?: boolean;
}) {
  return (
    <AppLink
      area={area}
      page={id}
      aria-current={active ? 'page' : undefined}
      className={cn(
        'flex h-8 items-center gap-2 rounded-md px-2 text-[13px] leading-5 transition-colors duration-150',
        nested && 'pl-[30px]',
        active
          ? 'bg-card font-medium text-foreground shadow-[inset_0_0_0_1px_var(--border)]'
          : 'text-muted-foreground hover:bg-accent hover:text-foreground',
      )}
    >
      {icon && <Icon name={icon} size={14} />}
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {count !== undefined && <span className="shrink-0 text-[12px] tabular-nums">{count}</span>}
    </AppLink>
  );
}

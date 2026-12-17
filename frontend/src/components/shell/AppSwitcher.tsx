import { LayoutGrid } from 'lucide-react';
import { Icon } from '../../design-system/Icon';
import { Popover } from '../../design-system/Popover';
import { cn } from '../../lib/utils';
import type { AreaDef, AreaId } from './areas';

/**
 * The button at the top of the icon column: every app the viewer may open, with one line each.
 * Each row is a real link (a new tab, a copied address); a plain click goes through `onPick`.
 */
export function AppSwitcher({
  apps,
  active,
  onPick,
  hrefOf,
  triggerClassName,
}: {
  apps: AreaDef[];
  active: AreaId;
  onPick: (app: AreaId) => void;
  hrefOf: (app: AreaId) => string;
  triggerClassName?: string;
}) {
  return (
    <Popover
      label="Chuyển app"
      triggerLabel="Chuyển app"
      triggerClassName={triggerClassName}
      trigger={<LayoutGrid className="size-5" strokeWidth={1.5} aria-hidden />}
      placement="right top"
      className="w-80 p-da-xs"
    >
      {(close) => (
        <div className="flex flex-col">
          <p className="px-da-md pb-da-xs pt-da-sm text-[12px] font-medium text-muted-foreground">
            Chuyển app
          </p>
          {apps.map((app) => (
            <a
              key={app.id}
              href={hrefOf(app.id)}
              aria-current={app.id === active ? 'page' : undefined}
              onClick={(event) => {
                if (
                  event.button !== 0 ||
                  event.metaKey ||
                  event.ctrlKey ||
                  event.shiftKey ||
                  event.altKey
                )
                  return;
                event.preventDefault();
                close();
                onPick(app.id);
              }}
              className={cn(
                'flex items-start gap-da-md rounded-sm px-da-md py-da-sm text-left outline-none hover:bg-subtle focus-visible:bg-subtle',
                app.id === active && 'bg-accent',
              )}
            >
              {app.icon && (
                <span className="mt-0.5 inline-flex size-7 shrink-0 items-center justify-center rounded-md border border-border bg-background text-foreground">
                  <Icon name={app.icon} />
                </span>
              )}
              <span className="flex min-w-0 flex-col">
                <span className="text-[13px] font-medium text-foreground">{app.label}</span>
                <span className="text-[12px] leading-4 text-muted-foreground">
                  {app.description}
                </span>
              </span>
            </a>
          ))}
        </div>
      )}
    </Popover>
  );
}

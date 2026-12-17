import { LayoutGrid } from 'lucide-react';
import { Icon } from '../../design-system/Icon';
import { Popover } from '../../design-system/Popover';
import { cn } from '../../lib/utils';
import { AppLink } from './AppLink';
import type { AreaDef, AreaId } from './areas';

/**
 * The button at the top of the icon column: every app the viewer may open, with one line each,
 * opened on `landing` (the app's first page this viewer sees).
 */
export function AppSwitcher({
  apps,
  active,
  landing,
  triggerClassName,
}: {
  apps: AreaDef[];
  active: AreaId;
  landing: (app: AreaId) => string | undefined;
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
        // A row's click is the link's; the list then closes, whichever way it opened.
        <div className="flex flex-col" onClick={close}>
          <p className="px-da-md pb-da-xs pt-da-sm text-[12px] font-medium text-muted-foreground">
            Chuyển app
          </p>
          {apps.map((app) => (
            <AppLink
              key={app.id}
              area={app.id}
              page={landing(app.id)}
              aria-current={app.id === active ? 'page' : undefined}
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
            </AppLink>
          ))}
        </div>
      )}
    </Popover>
  );
}

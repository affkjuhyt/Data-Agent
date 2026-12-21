import { useContext, useLayoutEffect, type ReactNode } from 'react';
import { KindTile, type ObjectKind } from '../../design-system/KindTile';
import { cn } from '../../lib/utils';
import { BreadcrumbTail, CrumbNav, crumbKey, crumbsFromLabels, tailFromKey } from './breadcrumb';

/**
 * Title, one line of description, the page's own tabs and at most one primary action
 * (docs/design/ui.md §3.3). A breadcrumb passed here extends the trail the shell draws.
 */
export function PageHeader({
  title,
  description,
  breadcrumb,
  actions,
  bordered = false,
  kind,
  tabs,
  className,
}: {
  title: ReactNode;
  kind?: ObjectKind;
  /** The page's own views ("Hiện tại", "Dòng thời gian"), right of the title. */
  tabs?: ReactNode;
  description?: ReactNode;
  breadcrumb?: string[];
  actions?: ReactNode;
  bordered?: boolean;
  className?: string;
}) {
  const setTail = useContext(BreadcrumbTail);
  const key = crumbKey(breadcrumb);
  useLayoutEffect(() => {
    if (!setTail) return;
    setTail(tailFromKey(key));
    return () => setTail(null);
  }, [setTail, key]);
  return (
    <header
      className={cn(
        'flex flex-col gap-1',
        bordered && 'border-b border-border bg-card px-8 py-4 max-[767px]:px-3',
        className,
      )}
    >
      {breadcrumb && breadcrumb.length > 0 && !setTail && (
        <CrumbNav crumbs={crumbsFromLabels(breadcrumb)} />
      )}
      <div className="flex flex-wrap items-center gap-3">
        {kind && <KindTile kind={kind} size="lg" />}
        <div className="min-w-0 flex-1">
          <h1 className="break-words text-[20px] font-semibold leading-7 tracking-tight text-foreground">
            {title}
          </h1>
          {description && (
            <p className="text-[13px] leading-5 text-muted-foreground">{description}</p>
          )}
        </div>
        {tabs && <div className="flex shrink-0 items-center">{tabs}</div>}
        {actions && <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div>}
      </div>
    </header>
  );
}

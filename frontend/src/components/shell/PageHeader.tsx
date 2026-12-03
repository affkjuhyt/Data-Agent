import { useContext, useLayoutEffect, type ReactNode } from 'react';
import { cn } from '../../lib/utils';
import { BreadcrumbTail, CrumbNav, crumbKey, crumbsFromLabels, tailFromKey } from './breadcrumb';

/*
 * Page header of the v3.1 screens: the title in DA/Heading 1 with actions on the right
 * (at most one Primary), and one muted line below. A breadcrumb the page passes is a trail of
 * links; inside the shell that trail is drawn once, above the page, so a record name still
 * extends it. Detail screens draw the header with a bottom border and 20/16 × 32 padding
 * ("P13 · Đội agent"); area landings draw it without a border, inside the page padding.
 */
export function PageHeader({
  title,
  description,
  breadcrumb,
  actions,
  bordered = false,
  className,
}: {
  title: ReactNode;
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
        'flex flex-col gap-da-xs',
        bordered && 'border-b border-border px-da-3xl pb-da-xl pt-[20px] max-[767px]:px-da-lg',
        className,
      )}
    >
      {breadcrumb && breadcrumb.length > 0 && !setTail && (
        <CrumbNav crumbs={crumbsFromLabels(breadcrumb)} />
      )}
      {/* The actions wrap under the title when both do not fit (a phone), not beside it. */}
      <div className="flex flex-wrap items-center gap-[10px]">
        <h1 className="text-foreground da-heading-1">{title}</h1>
        <span className="flex-1" />
        {actions && <div className="flex shrink-0 flex-wrap items-center gap-da-md">{actions}</div>}
      </div>
      {description && <p className="text-muted-foreground da-body-small">{description}</p>}
    </header>
  );
}

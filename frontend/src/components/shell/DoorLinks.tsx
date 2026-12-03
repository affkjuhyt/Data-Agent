import { AppLink } from './AppLink';
import { doorLinksFor } from '../../constants';
import { cn } from '../../lib/utils';
import type { AreaId } from './areas';

/*
 * Pages that left the rail stay one tap away, on the door they belong to: Job nạp sits with
 * Nguồn, Pipeline with SQL. A link the viewer may not open (Ghi ngược without writeback) is
 * left out, the same way the rail used to hide it.
 */
export function DoorLinks({
  area,
  page,
  capabilities,
}: {
  area: AreaId;
  page: string | undefined;
  capabilities: string[];
}) {
  const links = doorLinksFor(area, page, capabilities);
  if (links.length === 0) return null;
  return (
    <nav
      aria-label="Trong nhóm này"
      className="flex gap-da-sm overflow-x-auto border-b border-border px-da-lg py-da-sm"
    >
      {links.map((link) => {
        const current = link.id === page;
        return (
          <AppLink
            key={link.id}
            area={area}
            page={link.id}
            aria-current={current ? 'page' : undefined}
            className={cn(
              'shrink-0 rounded-sm px-da-md py-da-xs da-caption',
              current ? 'bg-subtle text-foreground' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {link.label}
          </AppLink>
        );
      })}
    </nav>
  );
}

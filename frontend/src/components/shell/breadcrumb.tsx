import { createContext, useContext } from 'react';
import { AppLink } from './AppLink';
import { AREAS, type AreaId } from './areas';
import { AREA_RAILS, doorLinksFor, railItemOf } from '../../constants';
import { routePath } from '../../routePath';

/*
 * A crumb is a link while it names a place the viewer can open, and plain text when it is the
 * page they are on or a record name only that page knows (a source, a metric code).
 */
interface Crumb {
  label: string;
  area?: AreaId;
  page?: string;
  current?: boolean;
}

/** The page a breadcrumb word opens, when that word is a place rather than a record name. */
const TARGET = new Map<string, { area: AreaId; page?: string }>();

const remember = (label: string, target: { area: AreaId; page?: string }) => {
  const previous = TARGET.get(label);
  if (!previous) TARGET.set(label, target);
  // An app's first page may share the app's name (Agents): the app keeps the word.
  else if (previous.page === undefined && previous.area === target.area) return;
  else if (previous.area !== target.area || previous.page !== target.page) TARGET.delete(label);
};

for (const area of AREAS) remember(area.label, { area: area.id });
const CAPABILITIES = ['admin', 'admin_data', 'writeback', 'audit_read', 'compliance'];
for (const area of AREAS) {
  for (const item of (AREA_RAILS[area.id] ?? []).flatMap((group) => group.items)) {
    remember(item.label, { area: area.id, page: item.id });
    for (const link of doorLinksFor(area.id, item.id, CAPABILITIES)) {
      remember(link.label, { area: area.id, page: link.id });
    }
  }
}

// Words the screens already write that are not the rail's own label.
const ALIAS: Record<string, { area: AreaId; page?: string }> = {
  'Ngữ nghĩa': { area: 'data', page: 'METRIC_CATALOG' },
  Phiên: { area: 'analyst', page: 'SESSIONS' },
  'Kỹ năng': { area: 'agents', page: 'SKILLS' },
  'Kỹ năng & công cụ': { area: 'agents', page: 'TOOLS' },
  'Tài liệu': { area: 'data', page: 'COLLECTIONS' },
  'Data product': { area: 'data', page: 'ANSWER_PRODUCTS' },
  'Tạo agent': { area: 'agents', page: 'BUILDER' },
  Duyệt: { area: 'needs-you', page: 'APPROVAL' },
  'Duyệt thay đổi': { area: 'needs-you', page: 'PROPOSAL' },
  'Hồ sơ': { area: 'account', page: 'PROFILE' },
  'Thông báo': { area: 'account', page: 'NOTIFICATIONS' },
  'Phím tắt': { area: 'account', page: 'SHORTCUTS' },
  'So sánh': { area: 'data', page: 'COMPARE' },
};
for (const [label, target] of Object.entries(ALIAS)) TARGET.set(label, target);

const labelTarget = (label: string) => TARGET.get(label);

const labelOf = (area: AreaId, page: string): string | undefined => {
  for (const [label, target] of TARGET) {
    if (target.area === area && target.page === page) return label;
  }
  return undefined;
};

/** Area, then the rail door, then the page, for wherever the viewer is. */
export function routeCrumbs(area: AreaId, page: string | undefined): Crumb[] {
  const areaDef = AREAS.find((item) => item.id === area);
  if (!areaDef) return [];
  const crumbs: Crumb[] = [{ label: areaDef.label, area }];
  if (!page) return crumbs;
  const door = railItemOf(area, page);
  if (door && door !== page) {
    const doorLabel = labelOf(area, door);
    if (doorLabel) crumbs.push({ label: doorLabel, area, page: door });
  }
  const self = labelOf(area, page);
  if (self) crumbs.push({ label: self, area, page });
  return crumbs;
}

/**
 * The route trail, plus the record names the page adds. A word the route already covers,
 * including an old group name that now points at the same door, is not repeated.
 */
export function combineCrumbs(route: Crumb[], tail: string[] | null): Crumb[] {
  const extras = (tail ?? []).filter((label) => {
    if (route.some((crumb) => crumb.label === label)) return false;
    const target = labelTarget(label);
    return !(
      target && route.some((crumb) => crumb.area === target.area && crumb.page === target.page)
    );
  });
  const linked = extras.length > 0 ? route : route.slice(0, -1);
  const last = extras.length > 0 ? null : route[route.length - 1];
  const extraCrumbs: Crumb[] = extras.map((label, index) => {
    const target = labelTarget(label);
    const current = index === extras.length - 1;
    if (current || !target) return { label, current };
    return { label, area: target.area, page: target.page };
  });
  return [...linked, ...(last ? [{ label: last.label, current: true }] : []), ...extraCrumbs];
}

export function crumbsFromLabels(labels: string[]): Crumb[] {
  return labels.map((label, index) => {
    const target = TARGET.get(label);
    const current = index === labels.length - 1;
    if (current || !target) return { label, current };
    return { label, area: target.area, page: target.page };
  });
}

/** What a page's own breadcrumb words add on top of the route. Null clears it. */
export const BreadcrumbTail = createContext<((labels: string[] | null) => void) | null>(null);

export function CrumbNav({ crumbs }: { crumbs: Crumb[] }) {
  const inShell = useContext(BreadcrumbTail) !== null;
  return (
    <nav aria-label="Đường dẫn" className="text-muted-foreground da-caption">
      {crumbs.map((crumb, index) => (
        <span key={`${crumb.label}-${index}`}>
          {index > 0 && <span aria-hidden> / </span>}
          <CrumbItem crumb={crumb} inShell={inShell} />
        </span>
      ))}
    </nav>
  );
}

function CrumbItem({ crumb, inShell }: { crumb: Crumb; inShell: boolean }) {
  if (crumb.current || !crumb.area) {
    return (
      <span aria-current={crumb.current ? 'page' : undefined} className="text-foreground">
        {crumb.label}
      </span>
    );
  }
  const className = 'hover:text-foreground';
  if (!inShell) {
    return (
      <a href={routePath(crumb.area, crumb.page)} className={className}>
        {crumb.label}
      </a>
    );
  }
  return (
    <AppLink area={crumb.area} page={crumb.page} className={className}>
      {crumb.label}
    </AppLink>
  );
}

export function BreadcrumbBar({ crumbs }: { crumbs: Crumb[] }) {
  if (crumbs.length < 2) return null;
  return (
    <div className="min-w-0 flex-1 px-4 py-2">
      <CrumbNav crumbs={crumbs} />
    </div>
  );
}

export function crumbKey(labels: readonly string[] | undefined): string {
  return labels?.join('\0') ?? '';
}

export function tailFromKey(key: string): string[] | null {
  return key ? key.split('\0') : null;
}

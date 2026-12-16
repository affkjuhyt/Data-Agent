import {
  Bot,
  Box,
  Database,
  FileText,
  ShieldCheck,
  Table2,
  Workflow,
  type LucideIcon,
} from 'lucide-react';
import { useContext, useLayoutEffect, type ReactNode } from 'react';
import { cn } from '../../lib/utils';
import { BreadcrumbTail, CrumbNav, crumbKey, crumbsFromLabels, tailFromKey } from './breadcrumb';

type ObjectKind =
  | 'source'
  | 'dataset'
  | 'pipeline'
  | 'model'
  | 'quality'
  | 'document'
  | 'agent';

const KIND: Record<ObjectKind, { icon: LucideIcon; tone: string }> = {
  source: { icon: Database, tone: 'text-kind-source bg-kind-source/12' },
  dataset: { icon: Table2, tone: 'text-kind-dataset bg-kind-dataset/12' },
  pipeline: { icon: Workflow, tone: 'text-kind-pipeline bg-kind-pipeline/12' },
  model: { icon: Box, tone: 'text-kind-model bg-kind-model/12' },
  quality: { icon: ShieldCheck, tone: 'text-kind-quality bg-kind-quality/12' },
  document: { icon: FileText, tone: 'text-kind-document bg-kind-document/12' },
  agent: { icon: Bot, tone: 'text-kind-agent bg-kind-agent/12' },
};

/** The 24px or 40px tile that says what kind of object a row or a page is. */
function KindTile({ kind, size = 'sm' }: { kind: ObjectKind; size?: 'sm' | 'lg' }) {
  const { icon: KindIcon, tone } = KIND[kind];
  return (
    <span
      aria-hidden
      className={cn(
        'inline-flex shrink-0 items-center justify-center rounded-md',
        size === 'lg' ? 'size-10' : 'size-6',
        tone,
      )}
    >
      <KindIcon className={size === 'lg' ? 'size-5' : 'size-3.5'} strokeWidth={1.5} />
    </span>
  );
}

/**
 * Title, one line of description, the page's own tabs and at most one primary action
 * (docs/v3/05-ui-v3.md §2). A breadcrumb passed here extends the trail the shell draws.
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
          <h1 className="text-[20px] font-semibold leading-7 tracking-tight text-foreground">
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

import { Button } from '../../design-system/Button';
import { StatusChip } from '../../design-system/StatusChip';
import { formatElapsed } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import type { HitlRequest } from '../../lib/v1/types';
import { DECISION, LIST_LABEL, decisionKindOf } from './decision';

/*
 * Pending requests, one item each (8px padding, radius-md): the kind as a status dot, the title
 * in Body Strong and "<agent> · <waiting>"; the open one is outlined. The bell's "Chờ bạn" tab
 * lists them; `className` makes it the side list of the old conflict screen.
 */
export function RequestList({
  requests,
  activeId,
  onOpen,
  className,
}: {
  requests: HitlRequest[];
  activeId?: string;
  onOpen: (request: HitlRequest) => void;
  className?: string;
}) {
  return (
    <nav aria-label="Việc cần bạn" className={cn('flex flex-col gap-da-xs', className)}>
      {requests.map((request) => {
        const kind = decisionKindOf(request);
        const waited = (Date.now() - new Date(request.created_at).getTime()) / 1000;
        const active = request.id === activeId || request.source_ref === activeId;
        return (
          <Button
            wrap
            key={request.id}
            kind="ghost"
            aria-current={active ? 'page' : undefined}
            onClick={() => onOpen(request)}
            className={cn(
              'h-auto w-full flex-col items-start gap-da-xs rounded-md border p-da-md text-left',
              active ? 'border-border' : 'border-transparent hover:bg-subtle',
            )}
          >
            <StatusChip tone={DECISION[kind].dot}>{LIST_LABEL[kind]}</StatusChip>
            <span className="text-foreground da-body-strong">{request.title}</span>
            <span className="text-muted-foreground da-caption">
              {[request.agent?.name, formatElapsed(waited)].filter(Boolean).join(' · ')}
            </span>
          </Button>
        );
      })}
    </nav>
  );
}

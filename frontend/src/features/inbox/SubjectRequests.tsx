import { useAppState } from '../../AppStateContext';
import { Button } from '../../design-system/Button';
import { StatusChip } from '../../design-system/StatusChip';
import { cn } from '../../lib/utils';
import { listInbox } from '../../lib/v1/api';
import { personNames } from '../../lib/v1/me';
import { useV1 } from '../../lib/v1/useV1';
import { assignedTo, dueOf } from './decision';
import type { SubjectKind } from './subjectRoute';

/*
 * "Việc chờ bạn ở đây": every request still waiting on the object this page shows, whoever must
 * decide it (GET /v1/inbox by subject: open and reassigned). Each row opens the request drawer
 * (?request=); a row someone else must decide names who instead. Nothing is drawn while loading,
 * on an error, or when nothing waits.
 */
const RISK = {
  high: { tone: 'error', label: 'Rủi ro cao' },
  medium: { tone: 'warning', label: 'Rủi ro vừa' },
  low: { tone: 'neutral', label: 'Rủi ro thấp' },
} as const;

export function SubjectRequests({
  subjectKind,
  subjectId,
  className,
}: {
  subjectKind: SubjectKind;
  subjectId: string | undefined;
  /** Placement; by default it sits above the page with the page header's side padding. */
  className?: string;
}) {
  const { openRequest } = useAppState();
  const inbox = useV1(
    ['listInbox', 'subject', subjectKind, subjectId],
    subjectId ? () => listInbox({ subject_kind: subjectKind, subject_id: subjectId }) : null,
    { keepPrevious: false },
  );
  const items = (subjectId && inbox.data?.items) || [];
  const others = items.flatMap((r) => (!r.can_decide && r.assignee_id ? [r.assignee_id] : []));
  const names = useV1(['personNames', ...others], others.length ? () => personNames(others) : null);
  if (items.length === 0) return null;

  return (
    <section
      aria-labelledby="subject-requests"
      className={cn(
        'mx-8 mt-4 flex flex-col gap-da-sm rounded-lg border border-warning/30 bg-warning-subtle px-da-lg py-da-md max-[767px]:mx-3',
        className,
      )}
    >
      <h2 id="subject-requests" className="text-foreground da-heading-3">
        Việc chờ bạn ở đây
      </h2>
      <ul className="flex flex-col">
        {items.map((request) => {
          const due = dueOf(request);
          const risk = RISK[request.risk] ?? RISK.medium;
          return (
            <li
              key={request.id}
              className="flex flex-wrap items-center gap-da-md border-t border-warning/20 py-da-sm first:border-t-0"
            >
              <span className="min-w-0 flex-1 text-foreground da-body-strong">{request.title}</span>
              <StatusChip tone={risk.tone}>{risk.label}</StatusChip>
              {due && (
                <span
                  className={cn(
                    'da-caption',
                    due.urgent ? 'text-warning' : 'text-muted-foreground',
                  )}
                >
                  {due.text}
                </span>
              )}
              {!request.can_decide && (
                <span className="text-muted-foreground da-caption">
                  {assignedTo(request, names.data)}
                </span>
              )}
              <Button
                size="sm"
                kind={request.can_decide ? 'primary' : 'secondary'}
                onClick={() => openRequest(request.id)}
              >
                {request.can_decide ? 'Xem và quyết định' : 'Xem'}
              </Button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

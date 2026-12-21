import { Icon } from '../../design-system/Icon';
import { cn } from '../../lib/utils';
import type { ConnectionCheck } from '../../lib/v1/sources';

// A check that failed without blocking (TLS the owner turned off) is a warning, not an error.
const toneOf = (c: ConnectionCheck) => (c.ok ? 'ok' : c.blocking === false ? 'warning' : 'error');

const CHECK_TONE = {
  ok: { row: '', icon: 'check', mark: 'text-success', label: 'Đạt', text: 'text-muted-foreground' },
  error: {
    row: 'bg-error-subtle',
    icon: 'x',
    mark: 'text-error',
    label: 'Không đạt',
    text: 'text-error',
  },
  warning: {
    row: 'bg-warning-subtle',
    icon: 'alert',
    mark: 'text-warning',
    label: 'Cần chú ý',
    text: 'text-warning',
  },
} as const;

/** A connection test check by check, of a source or of a connection. */
export function CheckList({ checks }: { checks: ConnectionCheck[] }) {
  return (
    <ul className="overflow-hidden rounded-md border border-border">
      {checks.map((check) => {
        const tone = CHECK_TONE[toneOf(check)];
        return (
          <li
            key={check.key}
            className={cn(
              'flex items-center gap-da-lg border-b border-border px-da-xl py-da-lg last:border-b-0',
              tone.row,
            )}
          >
            <Icon name={tone.icon} size={14} className={tone.mark} label={tone.label} />
            <div className="flex min-w-0 flex-1 flex-col gap-0.5">
              <span className="text-foreground da-body-strong">{check.title}</span>
              <span className={cn('break-words da-body-small', tone.text)}>{check.detail}</span>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

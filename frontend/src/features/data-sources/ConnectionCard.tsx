import { Badge } from '../../design-system/Badge';
import { StatusChip } from '../../design-system/StatusChip';
import { formatNumber } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import type { ConnectionRow } from '../../lib/v1/connections';
import { ConnectorIcon } from './ConnectorIcon';
import { connectionStatus } from './sourceFormat';

/** One connection offered at step 1 of "Thêm nguồn": what it reaches and how many sources use it. */
export function ConnectionCard({
  connection: c,
  blocked,
  onPick,
}: {
  connection: ConnectionRow;
  blocked: boolean;
  onPick: () => void;
}) {
  const status = connectionStatus(c);
  return (
    <button
      type="button"
      onClick={onPick}
      aria-disabled={blocked || undefined}
      className={cn(
        'flex h-full min-h-[136px] w-full min-w-0 flex-col gap-da-sm rounded-lg border border-border p-da-md text-left',
        blocked ? 'cursor-not-allowed bg-subtle' : 'bg-card hover:border-border-strong',
      )}
    >
      <span className={cn('flex min-w-0 items-start gap-da-md', blocked && 'opacity-60')}>
        <ConnectorIcon code={c.kind} size={32} />
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="text-foreground da-body-strong">{c.name}</span>
          <span className="text-muted-foreground da-caption">{c.kind_label}</span>
        </span>
        {c.shared && <Badge>Dùng chung</Badge>}
      </span>
      <span className="break-all font-mono text-[12px] text-muted-foreground">{c.endpoint}</span>
      <span className="mt-auto flex min-w-0 items-center gap-da-sm">
        <StatusChip tone={status.tone}>{status.label}</StatusChip>
        <span className="truncate text-muted-foreground da-caption">
          {c.source_count ? `${formatNumber(c.source_count)} nguồn đang dùng` : 'Chưa có nguồn'}
        </span>
      </span>
    </button>
  );
}

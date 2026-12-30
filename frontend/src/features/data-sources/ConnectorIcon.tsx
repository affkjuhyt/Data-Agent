import { Icon, type IconName } from '../../design-system/Icon';
import { cn } from '../../lib/utils';

type Mark = {
  text?: string;
  icon?: IconName;
  tone: 'info' | 'subtle' | 'success';
};

/* The vendor's initials until official logos are in the repo. */
const MARK: Record<string, Mark> = {
  postgresql: { text: 'PG', tone: 'info' },
  sqlserver: { text: 'SQL', tone: 'info' },
  mysql: { text: 'MY', tone: 'info' },
  clickhouse: { text: 'CH', tone: 'info' },
  snowflake: { text: 'SF', tone: 'info' },
  rest: { icon: 'api', tone: 'subtle' },
  rest_api: { icon: 'api', tone: 'subtle' },
  csv: { icon: 'sheet', tone: 'success' },
  file: { icon: 'sheet', tone: 'success' },
};

const MARK_TONE: Record<Mark['tone'], string> = {
  info: 'bg-info-subtle text-info',
  subtle: 'bg-subtle text-foreground',
  success: 'bg-success-subtle text-success',
};

export function ConnectorIcon({ code, size = 40 }: { code: string; size?: 24 | 32 | 40 }) {
  const mark = MARK[code] ?? { icon: 'database' as const, tone: 'subtle' as const };
  return (
    <span
      aria-hidden
      className={cn(
        'inline-flex shrink-0 items-center justify-center rounded-md font-bold da-label',
        size === 40 ? 'size-10' : size === 32 ? 'size-8' : 'size-6 text-[10px]',
        MARK_TONE[mark.tone],
      )}
    >
      {mark.icon ? <Icon name={mark.icon} /> : mark.text}
    </span>
  );
}

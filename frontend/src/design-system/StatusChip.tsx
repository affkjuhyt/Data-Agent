import type { ReactNode } from 'react';
import { cn } from '../lib/utils';

/** A status in words on a pale chip of its tone; colour is never the only signal. */
type StatusTone = 'success' | 'warning' | 'error' | 'info' | 'primary' | 'neutral' | 'idle';

const TONE: Record<StatusTone, string> = {
  success: 'bg-success-subtle text-success',
  warning: 'bg-warning-subtle text-warning',
  error: 'bg-error-subtle text-destructive',
  info: 'bg-info-subtle text-info',
  primary: 'bg-muted text-foreground',
  neutral: 'bg-muted text-muted-foreground',
  // "Chờ lịch": waiting for its schedule, nothing wrong.
  idle: 'bg-muted text-muted-foreground',
};

export function StatusChip({
  tone,
  children,
  className,
}: {
  tone: StatusTone;
  children: ReactNode;
  /** Kept for callers of the old dot; the chip always colours its words. */
  colorText?: boolean;
  className?: string;
}) {
  return (
    <span
      className={cn(
        'inline-flex h-5 items-center whitespace-nowrap rounded-sm px-1.5 text-[12px] font-medium leading-4',
        TONE[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

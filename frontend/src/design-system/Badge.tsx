import type { ReactNode } from 'react';
import { StatusChip } from './StatusChip';

type BadgeTone = 'neutral' | 'accent' | 'success' | 'warning' | 'error' | 'info';

/** A label chip; the same chip as a status, with `accent` for the neutral-strong one. */
export function Badge({
  tone = 'neutral',
  className,
  children,
}: {
  tone?: BadgeTone;
  className?: string;
  children: ReactNode;
}) {
  return (
    <StatusChip tone={tone === 'accent' ? 'primary' : tone} className={className}>
      {children}
    </StatusChip>
  );
}

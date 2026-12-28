import type { TableHTMLAttributes } from 'react';
import { cn } from '../lib/utils';

/**
 * shadcn's Table: the <table> in a frame that scrolls sideways, so a table wider than its column
 * scrolls instead of running under the panel beside it. With `fill` the frame takes the height
 * left in its flex column and scrolls the body under a sticky header, so the toolbar above and
 * the pager below stay in view (docs/design/ui.md §4.2).
 */
export function Table({
  className,
  fill = false,
  ...props
}: TableHTMLAttributes<HTMLTableElement> & { fill?: boolean }) {
  return (
    <div className={cn('relative w-full min-w-0 overflow-x-auto', fill && FILL_FRAME)}>
      <table className={cn('w-full', className)} {...props} />
    </div>
  );
}

/** The frame of a table that fills its column: height left over, body scrolls, header sticks. */
export const FILL_FRAME =
  'min-h-[240px] flex-1 overflow-auto [&_thead]:sticky [&_thead]:top-0 [&_thead]:z-10 [&_thead]:bg-card';

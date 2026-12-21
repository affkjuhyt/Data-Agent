import type { TableHTMLAttributes } from 'react';
import { cn } from '../lib/utils';

/**
 * shadcn's Table: the <table> in a frame that scrolls sideways, so a table wider than its column
 * scrolls instead of running under the panel beside it.
 */
export function Table({ className, ...props }: TableHTMLAttributes<HTMLTableElement>) {
  return (
    <div className="relative w-full min-w-0 overflow-x-auto">
      <table className={cn('w-full', className)} {...props} />
    </div>
  );
}

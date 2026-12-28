import type { ReactNode } from 'react';
import { cn } from '../lib/utils';

/*
 * The column right of a page's main content (what a role may do, a policy's backtest, open
 * alerts). Below 1280px it is not hidden: it goes under the content, or above it with
 * `firstWhenNarrow`, so nothing it says is lost on a laptop. Its row must turn into a column there
 * too: SIDE_PANEL_ROW.
 */
export function SidePanel({
  label,
  firstWhenNarrow = false,
  className,
  children,
}: {
  /** The landmark's name, for a panel without a heading of its own. */
  label?: string;
  firstWhenNarrow?: boolean;
  /** Width and background over the default 340px on the page background. */
  className?: string;
  children: ReactNode;
}) {
  return (
    <aside
      aria-label={label}
      className={cn(
        'flex w-[340px] shrink-0 flex-col gap-[10px] overflow-y-auto border-l border-border bg-background px-da-2xl py-[20px]',
        'max-[1279px]:w-full max-[1279px]:overflow-visible max-[1279px]:border-l-0 max-[1279px]:border-t',
        firstWhenNarrow && 'max-[1279px]:order-first max-[1279px]:border-t-0 max-[1279px]:border-b',
        className,
      )}
    >
      {children}
    </aside>
  );
}

/** The row holding the content and its SidePanel; below 1280px a column as tall as both, so a
 *  filling table shows whole and the page scrolls instead of the table running under the panel. */
export const SIDE_PANEL_ROW = 'flex min-h-0 flex-1 max-[1279px]:min-h-fit max-[1279px]:flex-col';

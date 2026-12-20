import { X } from 'lucide-react';
import { useEffect, useRef, type ReactNode } from 'react';
import { cn } from '../lib/utils';

const TEXT_ENTRY =
  'textarea, [contenteditable="true"], input:not([type]), input:is([type="text"], [type="search"], [type="email"], [type="number"], [type="tel"], [type="url"], [type="password"])';

/** The open row's panel beside a manage table (pattern A); under 1280px it floats over the table. */
export function DetailPanel({
  label,
  title,
  actions,
  toolbar,
  onClose,
  width = 'md',
  children,
}: {
  label: string;
  title: ReactNode;
  actions?: ReactNode;
  /** Kept above the scrolling body: a status line, tabs. */
  toolbar?: ReactNode;
  onClose: () => void;
  width?: 'md' | 'lg';
  children: ReactNode;
}) {
  const ref = useRef<HTMLElement>(null);
  // Focus follows a row someone opened (focus was in the page), never a page that opens one on
  // load nor a panel that opens while someone types; closing gives it back to where it came from.
  useEffect(() => {
    const from = document.activeElement;
    if (!(from instanceof HTMLElement) || from === document.body) return;
    if (from.matches(TEXT_ENTRY)) return;
    ref.current?.focus();
    return () => {
      if (from.isConnected) from.focus();
    };
  }, [title]);
  return (
    <aside
      ref={ref}
      aria-label={label}
      tabIndex={-1}
      onKeyDown={(event) => {
        if (event.key === 'Escape') onClose();
      }}
      className={cn(
        'flex shrink-0 flex-col overflow-hidden border-l border-border bg-card outline-none max-[1279px]:fixed max-[1279px]:inset-y-12 max-[1279px]:right-0 max-[1279px]:z-[var(--z-drawer)] max-[1279px]:shadow-lg max-[767px]:w-full',
        width === 'lg' ? 'w-[600px]' : 'w-[420px]',
      )}
    >
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border px-4">
        <h2 className="min-w-0 flex-1 truncate text-[14px] font-semibold">{title}</h2>
        {actions}
        <button
          type="button"
          onClick={onClose}
          aria-label="Đóng chi tiết"
          className="inline-flex size-8 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
        >
          <X className="size-4" strokeWidth={1.5} aria-hidden />
        </button>
      </header>
      {toolbar}
      <div className="min-h-0 flex-1 overflow-y-auto p-4">{children}</div>
    </aside>
  );
}

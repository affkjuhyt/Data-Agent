import { useEffect, type CSSProperties, type ReactNode } from 'react';
import { toast as sonner, Toaster } from 'sonner';
import { Button } from './Button';
import { Icon, type IconName } from './Icon';

/*
 * shadcn's sonner toast: a light card bottom-right, 2.5 s, 5 s with an action (Hoàn tác), hover
 * pauses, three at most. Sonner keeps the stack and the clock; the body is ours for its roles.
 */
type ToastTone = 'success' | 'error' | 'info';

interface ToastOptions {
  tone: ToastTone;
  message: string;
  action?: { label: string; onClick: () => void };
  duration?: number;
}

const ICON: Record<ToastTone, { name: IconName; className: string }> = {
  success: { name: 'check', className: 'text-success' },
  error: { name: 'alert', className: 'text-error' },
  info: { name: 'info', className: 'text-info' },
};

const MAX_STACK = 3;

function show(options: ToastOptions) {
  sonner.custom((id) => <ToastBody id={id} {...options} />, {
    duration: options.duration ?? (options.action ? 5000 : 2500),
  });
}

/** Stable: the same function on every render, so it is safe in an effect's dependencies. */
export function useToast() {
  return show;
}

export function ToastProvider({ children }: { children: ReactNode }) {
  // Sonner's store outlives the provider; a remount (a test, a sign-out) starts with no toasts.
  useEffect(() => () => void sonner.dismiss(), []);
  return (
    <>
      {children}
      <Toaster
        position="bottom-right"
        offset={24}
        gap={12}
        visibleToasts={MAX_STACK}
        expand
        // Sonner lays its stack out at --width (356 by default); the spec's toast is 420 wide.
        style={{ zIndex: 'var(--z-toast)', '--width': '420px' } as CSSProperties}
      />
    </>
  );
}

function ToastBody({ id, tone, message, action }: ToastOptions & { id: number | string }) {
  const icon = ICON[tone];
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className="flex w-[420px] [--icon-fill:transparent] max-w-[calc(100vw-48px)] items-center gap-2 rounded-lg border border-border bg-card px-3 py-2.5 shadow-lg"
    >
      <Icon name={icon.name} className={icon.className} />
      <p className="min-w-0 flex-1 text-[13px] leading-5 text-foreground">{message}</p>
      {action && (
        <Button
          kind="ghost"
          size="sm"
          onClick={() => {
            action.onClick();
            sonner.dismiss(id);
          }}
          className="shrink-0 font-medium"
        >
          {action.label}
        </Button>
      )}
      <Button
        kind="ghost"
        size="sm"
        aria-label="Đóng thông báo"
        onClick={() => sonner.dismiss(id)}
        className="size-7 shrink-0 p-0 text-muted-foreground"
      >
        <Icon name="x" />
      </Button>
    </div>
  );
}

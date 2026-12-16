import { useId, useRef, type FormEvent, type ReactNode } from 'react';
import { Dialog as AriaDialog, Heading, Modal, ModalOverlay } from 'react-aria-components';
import { X } from 'lucide-react';
import { cn } from '../lib/utils';
import { Button } from './Button';
import { useInitialFocus } from './useInitialFocus';

/*
 * The shadcn dialog look on React Aria's Modal, the behaviour layer the Select, Menu and Popover
 * inside it use (a Radix dialog traps focus away from their portalled lists). Props: open /
 * onClose / title / footer or onSubmit+submitLabel; widths sm 440 / md 560 / lg 760.
 */
const WIDTH = { sm: 'w-[440px]', md: 'w-[560px]', lg: 'w-[760px]' } as const;

export function Dialog({
  open,
  title,
  description,
  size = 'md',
  onClose,
  children,
  footer,
  onSubmit,
  submitLabel,
  submitting = false,
  canSubmit = true,
  error,
}: {
  open: boolean;
  title: string;
  description?: ReactNode;
  size?: keyof typeof WIDTH;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  onSubmit?: () => void;
  submitLabel?: string;
  submitting?: boolean;
  canSubmit?: boolean;
  error?: string;
}) {
  return (
    <ModalOverlay
      isOpen={open}
      onOpenChange={(next) => !next && onClose()}
      isDismissable
      className="fixed inset-0 z-[var(--z-dialog)] flex items-center justify-center bg-scrim p-4"
    >
      <Modal
        className={cn(
          'flex max-h-[calc(100vh-64px)] max-w-full flex-col rounded-lg border border-border bg-card shadow-lg outline-none',
          WIDTH[size],
        )}
      >
        <AriaDialog className="flex min-h-0 flex-col outline-none">
          <DialogPanel
            title={title}
            description={description}
            onClose={onClose}
            footer={footer}
            onSubmit={onSubmit}
            submitLabel={submitLabel}
            submitting={submitting}
            canSubmit={canSubmit}
            error={error}
          >
            {children}
          </DialogPanel>
        </AriaDialog>
      </Modal>
    </ModalOverlay>
  );
}

function DialogPanel({
  title,
  description,
  onClose,
  children,
  footer,
  onSubmit,
  submitLabel,
  submitting,
  canSubmit,
  error,
}: {
  title: string;
  description?: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  onSubmit?: () => void;
  submitLabel?: string;
  submitting: boolean;
  canSubmit: boolean;
  error?: string;
}) {
  const ref = useRef<HTMLFormElement>(null);
  const descriptionId = useId();
  useInitialFocus(ref);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (onSubmit && canSubmit && !submitting) onSubmit();
  };

  const actions =
    footer ??
    (onSubmit ? (
      <>
        <Button kind="ghost" onClick={onClose}>
          Huỷ
        </Button>
        <Button kind="primary" type="submit" loading={submitting} disabled={!canSubmit}>
          {submitLabel ?? 'Lưu'}
        </Button>
      </>
    ) : null);

  return (
    <form
      ref={ref}
      noValidate
      onSubmit={submit}
      className="flex min-h-0 w-full flex-col gap-5 overflow-y-auto p-5"
      aria-describedby={description ? descriptionId : undefined}
    >
      <header className="flex items-start gap-3">
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <Heading slot="title" className="text-[16px] font-semibold leading-6 text-foreground">
            {title}
          </Heading>
          {description && (
            <p id={descriptionId} className="text-[13px] leading-5 text-muted-foreground">
              {description}
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="Đóng"
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
        >
          <X className="size-4" strokeWidth={1.5} aria-hidden />
        </button>
      </header>
      <div className="flex flex-col gap-4">{children}</div>
      {error && (
        <p role="alert" className="text-[13px] text-destructive">
          {error}
        </p>
      )}
      {actions && (
        <footer className="flex justify-end gap-2 border-t border-border pt-4">{actions}</footer>
      )}
    </form>
  );
}

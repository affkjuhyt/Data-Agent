import { useId, useRef, type FormEvent, type ReactNode } from 'react';
import { Modal } from '@heroui/react';
import { cn } from '../lib/utils';
import { Button } from './Button';
import { useInitialFocus } from './useInitialFocus';

/*
 * Product Dialog on HeroUI Modal 3.2.9. Same props as before: open / onClose / title /
 * footer or onSubmit+submitLabel, sizes sm 440 / md 560 / lg 760.
 */
const SIZE = { sm: 'sm', md: 'md', lg: 'lg' } as const;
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
  if (!open) return null;
  return (
    <Modal>
      <Modal.Backdrop
        isOpen={open}
        onOpenChange={(next) => !next && onClose()}
        isDismissable
        className="z-[var(--z-dialog)] bg-scrim"
      >
        <Modal.Container
          size={SIZE[size]}
          placement="center"
          scroll="inside"
          className={cn('max-w-full', WIDTH[size])}
        >
          <Modal.Dialog className="rounded-xl bg-card shadow-lg outline-none">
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
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </Modal>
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
      className="flex min-h-0 w-full flex-col gap-da-xl overflow-y-auto p-da-xl"
      aria-describedby={description ? descriptionId : undefined}
    >
      <Modal.Header className="flex items-start gap-da-md p-0">
        <div className="flex min-w-0 flex-1 flex-col gap-da-xs">
          <Modal.Heading className="text-foreground da-heading-2">{title}</Modal.Heading>
          {description && (
            <p id={descriptionId} className="text-muted-foreground da-caption">
              {description}
            </p>
          )}
        </div>
        <Modal.CloseTrigger aria-label="Đóng" className="inline-flex size-7 shrink-0">
          <span aria-hidden>×</span>
        </Modal.CloseTrigger>
      </Modal.Header>
      <Modal.Body className="gap-da-xl p-0">{children}</Modal.Body>
      {error && (
        <p role="alert" className="text-error da-caption">
          {error}
        </p>
      )}
      {actions && (
        <Modal.Footer className="justify-end gap-da-md p-0">{actions}</Modal.Footer>
      )}
    </form>
  );
}

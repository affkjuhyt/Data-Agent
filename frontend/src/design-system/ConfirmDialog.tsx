import { useEffect, useRef, type ReactNode } from 'react';
import { Dialog, Heading, Modal, ModalOverlay } from 'react-aria-components';
import { cn } from '../lib/utils';
import { Button } from './Button';

/*
 * Irreversible confirm: an alertdialog on React Aria's Modal, shadcn's look. Focus starts on Huỷ;
 * Esc cancels.
 */
export function ConfirmDialog({
  open,
  title,
  children,
  confirmLabel,
  cancelLabel = 'Huỷ',
  tone = 'danger',
  loading = false,
  error,
  onConfirm,
  onCancel,
  size = 'sm',
}: {
  open: boolean;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  tone?: 'danger' | 'primary';
  loading?: boolean;
  error?: string;
  onConfirm: () => void;
  onCancel: () => void;
  size?: 'sm' | 'md';
}) {
  return (
    <ModalOverlay
      isOpen={open}
      onOpenChange={(next) => !next && onCancel()}
      isDismissable
      className="fixed inset-0 z-[var(--z-dialog)] flex items-center justify-center bg-scrim p-4"
    >
      <Modal
        className={cn(
          'max-w-[calc(100vw-32px)] rounded-lg border border-border bg-card shadow-lg outline-none',
          size === 'md' ? 'w-[560px]' : 'w-[440px]',
        )}
      >
        <Dialog role="alertdialog" className="flex flex-col gap-3 p-5 outline-none">
          <ConfirmBody
            title={title}
            confirmLabel={confirmLabel}
            cancelLabel={cancelLabel}
            tone={tone}
            loading={loading}
            error={error}
            onConfirm={onConfirm}
            onCancel={onCancel}
          >
            {children}
          </ConfirmBody>
        </Dialog>
      </Modal>
    </ModalOverlay>
  );
}

function ConfirmBody({
  title,
  children,
  confirmLabel,
  cancelLabel,
  tone,
  loading,
  error,
  onConfirm,
  onCancel,
}: {
  title: string;
  children: ReactNode;
  confirmLabel: string;
  cancelLabel: string;
  tone: 'danger' | 'primary';
  loading: boolean;
  error?: string;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  useEffect(() => cancelRef.current?.focus(), []);

  return (
    <>
      <Heading slot="title" className="text-[16px] font-semibold leading-6 text-foreground">
        {title}
      </Heading>
      <div className="text-[13px] leading-5 text-muted-foreground">{children}</div>
      {error && <p className="text-[13px] text-destructive">{error}</p>}
      <div className="flex justify-end gap-2 pt-2">
        <Button ref={cancelRef} kind="ghost" onClick={onCancel}>
          {cancelLabel}
        </Button>
        <Button kind={tone} loading={loading} onClick={onConfirm}>
          {confirmLabel}
        </Button>
      </div>
    </>
  );
}

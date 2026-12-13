import { useEffect, useRef, type ReactNode } from 'react';
import { Modal } from '@heroui/react';
import { cn } from '../lib/utils';
import { Button } from './Button';

/*
 * Irreversible confirm on HeroUI Modal (alertdialog). Focus starts on Huỷ; Esc cancels.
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
  if (!open) return null;
  return (
    <Modal>
      <Modal.Backdrop
        isOpen={open}
        onOpenChange={(next) => !next && onCancel()}
        isDismissable
        className="z-[var(--z-dialog)] bg-scrim"
      >
        <Modal.Container
          placement="center"
          className={cn('max-w-[calc(100vw-32px)]', size === 'md' ? 'w-[560px]' : 'w-[440px]')}
        >
          <Modal.Dialog
            role="alertdialog"
            className="flex flex-col gap-da-md rounded-xl bg-card p-da-xl shadow-lg outline-none"
          >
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
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </Modal>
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
      <Modal.Header className="p-0">
        <Modal.Heading className="text-foreground da-heading-2">{title}</Modal.Heading>
      </Modal.Header>
      <Modal.Body className="p-0 text-muted-foreground da-body-small">{children}</Modal.Body>
      {error && <p className="text-error da-caption">{error}</p>}
      <Modal.Footer className="justify-end gap-da-sm p-0">
        <Button ref={cancelRef} kind="ghost" onClick={onCancel}>
          {cancelLabel}
        </Button>
        <Button kind={tone} loading={loading} onClick={onConfirm}>
          {confirmLabel}
        </Button>
      </Modal.Footer>
    </>
  );
}

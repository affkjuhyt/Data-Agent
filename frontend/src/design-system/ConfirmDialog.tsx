import { useEffect, useRef, type ReactNode } from 'react';
import { Dialog, Heading } from 'react-aria-components';
import { cn } from '../lib/utils';
import { Button } from './Button';
import { DIALOG_TITLE, DIALOG_WIDTH, ModalFrame } from './Dialog';

/** Irreversible confirm: an alertdialog whose focus starts on Huỷ; Esc cancels. */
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
    <ModalFrame
      open={open}
      onClose={onCancel}
      locked={loading}
      className={cn('max-w-[calc(100vw-32px)]', DIALOG_WIDTH[size])}
    >
      <Dialog role="alertdialog" className="flex flex-col gap-3 p-5 outline-none">
        <Heading slot="title" className={DIALOG_TITLE}>
          {title}
        </Heading>
        <div className="text-[13px] leading-5 text-muted-foreground">{children}</div>
        {error && <p className="text-[13px] text-destructive">{error}</p>}
        <ConfirmActions
          confirmLabel={confirmLabel}
          cancelLabel={cancelLabel}
          tone={tone}
          loading={loading}
          onConfirm={onConfirm}
          onCancel={onCancel}
        />
      </Dialog>
    </ModalFrame>
  );
}

// Its own component so Huỷ takes focus each time the modal mounts it.
function ConfirmActions({
  confirmLabel,
  cancelLabel,
  tone,
  loading,
  onConfirm,
  onCancel,
}: {
  confirmLabel: string;
  cancelLabel: string;
  tone: 'danger' | 'primary';
  loading: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  useEffect(() => cancelRef.current?.focus(), []);
  return (
    <div className="flex justify-end gap-2 pt-2">
      <Button ref={cancelRef} kind="ghost" onClick={onCancel}>
        {cancelLabel}
      </Button>
      <Button kind={tone} loading={loading} onClick={onConfirm}>
        {confirmLabel}
      </Button>
    </div>
  );
}

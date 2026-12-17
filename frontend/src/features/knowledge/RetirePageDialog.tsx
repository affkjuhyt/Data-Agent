import { useState } from 'react';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { Textarea } from '../../design-system/Textarea';
import { retireKnowledgePage } from '../../lib/v1/knowledge';
import { useV1Mutation } from '../../lib/v1/useV1';

/** Retiring asks why (the audit keeps it); a page is never deleted, so old citations still open. */
export function RetirePageDialog({
  page,
  onClose,
  onRetired,
}: {
  page: { id: string; title: string } | null;
  onClose: () => void;
  onRetired: (title: string) => void;
}) {
  const [reason, setReason] = useState('');
  const retire = useV1Mutation((id: string) => retireKnowledgePage(id, reason.trim()), {
    invalidates: [['listKnowledgePages'], ['getKnowledgePage']],
    onSuccess: () => {
      if (page) onRetired(page.title);
      setReason('');
      onClose();
    },
  });
  return (
    <ConfirmDialog
      open={page !== null}
      title={`Ngừng trang ${page?.title ?? ''}?`}
      confirmLabel="Ngừng trang"
      loading={retire.pending}
      error={retire.error?.message}
      onConfirm={() => {
        if (page && reason.trim()) retire.run(page.id);
      }}
      onCancel={() => {
        setReason('');
        retire.reset();
        onClose();
      }}
    >
      <p>
        Trang rời mục lục và agent không dùng nó để trả lời. Các phiên bản cũ vẫn mở được từ trích
        dẫn.
      </p>
      <Textarea
        aria-label="Lý do ngừng"
        placeholder="Lý do ngừng (bắt buộc)"
        rows={2}
        value={reason}
        onChange={(e) => setReason(e.target.value)}
      />
    </ConfirmDialog>
  );
}

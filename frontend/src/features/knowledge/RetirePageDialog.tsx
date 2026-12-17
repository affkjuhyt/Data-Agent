import { useState } from 'react';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { Textarea } from '../../design-system/Textarea';
import { useToast } from '../../design-system/Toast';
import { retireKnowledgePage } from '../../lib/v1/knowledge';
import { useV1Mutation } from '../../lib/v1/useV1';

/** Retiring asks why (the audit keeps it); a page is never deleted, so old citations still open. */
export function RetirePageDialog({
  page,
  onClose,
}: {
  page: { id: string; title: string } | null;
  onClose: () => void;
}) {
  const toast = useToast();
  const [reason, setReason] = useState('');
  const [missing, setMissing] = useState(false);
  const retire = useV1Mutation((id: string) => retireKnowledgePage(id, reason.trim()), {
    invalidates: [['listKnowledgePages'], ['getKnowledgePage']],
    onSuccess: () => {
      if (page) toast({ tone: 'success', message: `Đã ngừng trang ${page.title}.` });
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
      error={missing ? 'Ghi lý do ngừng trang.' : retire.error?.message}
      onConfirm={() => {
        if (!reason.trim()) setMissing(true);
        else if (page) retire.run(page.id);
      }}
      onCancel={() => {
        setReason('');
        setMissing(false);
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
        onChange={(e) => {
          setReason(e.target.value);
          setMissing(false);
        }}
      />
    </ConfirmDialog>
  );
}

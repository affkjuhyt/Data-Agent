import { useState } from 'react';
import { Dialog } from '../../design-system/Dialog';
import { FileDropZone, FilePicker } from '../../design-system/FileDropZone';
import { FormRow } from '../../design-system/Form';
import { Select } from '../../design-system/Select';
import { formatNumber } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import { uploadDocuments } from '../../lib/v1/documents';
import type { CollectionView } from '../../lib/v1/library';
import { useV1Mutation } from '../../lib/v1/useV1';

export const sizeText = (bytes: number) =>
  bytes >= 1024 * 1024
    ? `${formatNumber(bytes / 1024 / 1024, { maxFractionDigits: 1 })} MB`
    : `${formatNumber(Math.max(1, Math.round(bytes / 1024)))} KB`;

/*
 * Files into a collection (UC-05-01). The extraction schema and the personal-data policy are the
 * collection's, so they are not asked here. A file the collection already holds (same hash) is
 * answered with that document and counted as skipped.
 */
export function UploadDocumentsDialog({
  collections,
  collectionId,
  onClose,
  onUploaded,
}: {
  collections: CollectionView[];
  collectionId?: string;
  onClose: () => void;
  onUploaded: (result: { accepted: number; skipped: number }) => void;
}) {
  const open = collections.filter((c) => c.status !== 'archived');
  const [files, setFiles] = useState<File[]>([]);
  const [collection, setCollection] = useState<string | null>(
    collectionId ?? (open.length === 1 ? open[0].id : null),
  );
  const [tried, setTried] = useState(false);
  const upload = useV1Mutation(
    (collection_id: string) => uploadDocuments({ collection_id, files }),
    { invalidates: [['listLibraryDocuments']], onSuccess: onUploaded },
  );
  const missingFiles = files.length === 0 ? 'Chọn ít nhất một tệp.' : undefined;
  const missingCollection = collection ? undefined : 'Chọn bộ sưu tập.';
  const total = files.reduce((sum, file) => sum + file.size, 0);

  return (
    <Dialog
      open
      title="Nạp tài liệu"
      description="Agent Tài liệu đọc trang, che dữ liệu cá nhân, cắt đoạn và lập chỉ mục."
      submitLabel={files.length > 1 ? `Nạp ${formatNumber(files.length)} tệp` : 'Nạp'}
      submitting={upload.pending}
      error={upload.error?.message}
      onClose={onClose}
      onSubmit={() => {
        setTried(true);
        if (!missingFiles && collection) upload.run(collection);
      }}
    >
      <FormRow label="Tệp" error={tried ? missingFiles : undefined}>
        {() => (
          <FileDropZone
            label="Thả tệp để nạp"
            onFiles={setFiles}
            className={({ isDropTarget }) =>
              cn(
                'flex rounded-md border border-dashed',
                isDropTarget ? 'border-primary bg-accent' : 'border-border-strong bg-subtle',
              )
            }
          >
            <FilePicker
              allowsMultiple
              onFiles={setFiles}
              className={cn(
                'flex min-h-16 flex-1 items-center rounded-md px-3 py-2 text-left text-[13px] outline-none focus-visible:shadow-[var(--focus-ring)]',
                files.length ? 'text-foreground' : 'text-muted-foreground',
              )}
            >
              {files.length
                ? `${formatNumber(files.length)} tệp, ${sizeText(total)}. Chọn lại để đổi.`
                : 'Kéo thả tệp vào đây hoặc bấm để chọn'}
            </FilePicker>
          </FileDropZone>
        )}
      </FormRow>
      <FormRow label="Bộ sưu tập" error={tried ? missingCollection : undefined}>
        {() => (
          <Select
            label="Bộ sưu tập"
            placeholder="Chọn bộ sưu tập"
            options={open.map((c) => ({ value: c.id, label: c.name }))}
            value={collection}
            onChange={setCollection}
          />
        )}
      </FormRow>
    </Dialog>
  );
}

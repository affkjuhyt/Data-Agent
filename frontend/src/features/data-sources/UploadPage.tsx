import { useEffect, useRef, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button, buttonClass } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { FileDropZone, FilePicker } from '../../design-system/FileDropZone';
import { Icon } from '../../design-system/Icon';
import { ManagePage } from '../../design-system/ManagePage';
import type { MenuEntry } from '../../design-system/Menu';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { formatDate, formatNumber } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import {
  createUpload,
  deleteUpload,
  listUploads,
  openUpload,
  type RecentUpload,
  type UploadAnalysis,
} from '../../lib/v1/sources';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { sizeText } from '../documents/UploadDocumentsDialog';
import { UploadReview } from './UploadReview';

const ACCEPTED = ['.csv', '.xlsx', '.xls', '.json', '.xml'];

const STATUS: Record<string, { text: string; tone?: 'error' | 'warning' }> = {
  uploaded: { text: 'Đã tải lên' },
  analyzed: { text: 'Chờ kiểm tra cột' },
  mapped: { text: 'Đã ánh xạ' },
  committed: { text: 'Đã tạo bảng' },
  rejected: { text: 'Bị từ chối', tone: 'error' },
  expired: { text: 'Hết hạn', tone: 'warning' },
};
const statusOf = (status: string) => STATUS[status] ?? { text: status };
type UploadRef = { id: string; file_name: string };
const kindOf = (name: string) => name.split('.').pop()?.toUpperCase() ?? '';

/*
 * Tải tệp, pattern A: every file uploaded to the Data Space, with search, facets, paging, open
 * and delete; a new file, or a row opened, goes to its column review (UploadReview). The route's
 * id (UPLOAD/:id) opens that upload's review directly.
 */
export default function UploadPage() {
  const { navigate, routeId } = useAppState();
  const toast = useToast();
  const uploads = useV1(['listUploads'], listUploads);
  const [review, setReview] = useState<(UploadAnalysis & { status?: string | null }) | null>(null);
  const [removing, setRemoving] = useState<UploadRef[]>([]);
  const clearSelection = useRef<(() => void) | null>(null);
  const view = useTableView(uploads.data?.items ?? [], {
    search: (u) => u.file_name,
    filters: [
      { id: 'status', label: 'Trạng thái', value: (u) => statusOf(u.status).text },
      { id: 'kind', label: 'Loại tệp', value: (u) => kindOf(u.file_name) },
    ],
    sorts: [
      { id: 'name', value: (u) => u.file_name },
      { id: 'status', value: (u) => statusOf(u.status).text },
      { id: 'created', value: (u) => u.created_at },
      { id: 'expires', value: (u) => u.expires_at },
    ],
    url: true,
  });

  const upload = useV1Mutation(createUpload, {
    invalidates: [['listUploads']],
    onSuccess: setReview,
  });
  const reopen = useV1Mutation(openUpload, { onSuccess: setReview });
  useEffect(() => {
    if (routeId) reopen.run(routeId);
  }, [routeId]);
  const remove = useV1Mutation(
    (files: UploadRef[]) => Promise.allSettled(files.map((f) => deleteUpload(f.id))),
    {
      invalidates: [['listUploads']],
      onSuccess: (results, files) => {
        const failed = files.filter((_, index) => results[index].status === 'rejected');
        clearSelection.current?.();
        setRemoving(failed);
        if (
          review &&
          files.some((f) => f.id === review.id) &&
          !failed.some((f) => f.id === review.id)
        )
          back();
        const done = files.length - failed.length;
        if (failed.length === 0) {
          toast({ tone: 'success', message: `Đã xoá ${formatNumber(done)} tệp.` });
          return;
        }
        const reason = (results.find((r) => r.status === 'rejected') as PromiseRejectedResult)
          .reason as Error;
        toast({
          tone: 'error',
          message: `Đã xoá ${done}/${files.length} tệp. Chưa được: ${failed
            .map((f) => f.file_name)
            .join(', ')}. ${reason.message}`,
        });
      },
    },
  );

  const back = () => {
    setReview(null);
    if (routeId) navigate('data', 'UPLOAD');
  };
  const read = (files: File[]) => {
    if (files[0]) upload.run(files[0]);
  };
  const busy = upload.pending || reopen.pending;
  const failure = (upload.error ?? reopen.error)?.message;
  const picker = (
    <FilePicker
      acceptedFileTypes={ACCEPTED}
      onFiles={read}
      loading={busy}
      className={buttonClass({ kind: 'primary', loading: busy })}
    >
      Tải tệp
    </FilePicker>
  );
  const confirm = (
    <ConfirmDialog
      open={removing.length > 0}
      title={
        removing.length === 1 ? `Xoá ${removing[0]?.file_name}?` : `Xoá ${removing.length} tệp?`
      }
      confirmLabel="Xoá"
      loading={remove.pending}
      onConfirm={() => remove.run(removing)}
      onCancel={() => setRemoving([])}
    >
      Tệp rời danh sách và bảng đã tạo từ tệp bị tắt. Tệp gốc vẫn được giữ đến hết hạn lưu.
    </ConfirmDialog>
  );

  if (review)
    return (
      <>
        <UploadReview
          key={review.id}
          upload={review}
          onBack={back}
          onDelete={() => setRemoving([review])}
        />
        {confirm}
      </>
    );

  const rowActions = (u: RecentUpload): MenuEntry[] => [
    { label: 'Kiểm tra cột', onSelect: () => reopen.run(u.id) },
    { kind: 'separator' },
    { label: 'Xoá', danger: true, onSelect: () => setRemoving([u]) },
  ];

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Tải tệp']}
        title="Tải tệp"
        description="Một tệp CSV, XLSX, XLS, JSON hoặc XML thành một bảng. Agent đọc dòng tiêu đề và kiểu từng cột trước khi tạo bảng. Văn bản vào Thư viện tài liệu."
        actions={picker}
      />
      {failure && (
        <div className="px-da-3xl pt-da-lg">
          <Notice tone="error">{failure}</Notice>
        </div>
      )}
      <ManagePage
        view={view}
        noun="tệp"
        searchPlaceholder="Tìm tên tệp"
        rowKey={(u) => u.id}
        rowLabel={(u) => u.file_name}
        loading={uploads.loading && !uploads.data}
        error={
          uploads.error && !uploads.data ? (
            <Notice
              tone="error"
              action={
                <Button kind="secondary" size="sm" onClick={uploads.reload}>
                  Thử lại
                </Button>
              }
            >
              Không tải được danh sách tệp. {uploads.error.message}
            </Notice>
          ) : undefined
        }
        empty={
          <div className="px-da-3xl pt-da-xl">
            <FileDropZone
              label="Thả tệp CSV hoặc Excel"
              onFiles={read}
              className={({ isDropTarget }) =>
                cn(
                  'flex flex-col items-center gap-da-lg rounded-lg border border-dashed px-da-2xl py-da-3xl text-center',
                  isDropTarget ? 'border-primary bg-accent' : 'border-border-strong bg-card',
                )
              }
            >
              <Icon name="upload" className="text-primary" />
              <p className="text-foreground da-body">Kéo tệp vào đây, hoặc chọn từ máy.</p>
              <p className="text-muted-foreground da-caption">CSV, XLSX, XLS, JSON, XML</p>
            </FileDropZone>
          </div>
        }
        onOpen={(u) => reopen.run(u.id)}
        rowActions={rowActions}
        bulkActions={(selected, clear) => (
          <Button
            size="sm"
            kind="ghost"
            onClick={() => {
              clearSelection.current = clear;
              setRemoving(selected);
            }}
          >
            Xoá
          </Button>
        )}
        columns={[
          {
            id: 'name',
            header: 'Tệp',
            cell: (u) => (
              <div className="flex min-w-0 flex-col">
                <span className="truncate font-medium">{u.file_name}</span>
                <span className="text-[12px] text-muted-foreground">
                  {`${kindOf(u.file_name)}, ${sizeText(u.size_bytes)}`}
                </span>
              </div>
            ),
          },
          {
            id: 'status',
            header: 'Trạng thái',
            // Only a file that can no longer make its table is marked; the rest is plain text.
            cell: (u) => {
              const status = statusOf(u.status);
              return status.tone ? (
                <StatusChip tone={status.tone}>{status.text}</StatusChip>
              ) : (
                <span className="whitespace-nowrap">{status.text}</span>
              );
            },
          },
          {
            id: 'created',
            header: 'Tải lên',
            cell: (u) => <span className="tabular-nums">{formatDate(u.created_at)}</span>,
          },
          {
            id: 'expires',
            header: 'Hết hạn',
            cell: (u) => <span className="tabular-nums">{formatDate(u.expires_at)}</span>,
          },
        ]}
      />
      {confirm}
    </div>
  );
}

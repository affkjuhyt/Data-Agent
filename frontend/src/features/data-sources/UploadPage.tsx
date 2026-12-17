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
import { formatDate } from '../../lib/formatVN';
import { settleEach, settledToast } from '../../lib/settleEach';
import { cn } from '../../lib/utils';
import {
  createUpload,
  deleteUpload,
  listUploads,
  openUpload,
  type RecentUpload,
  type ReviewedUpload,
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

/** Every file uploaded to the Data Space; a new or opened one, or UPLOAD/:id, shows its review. */
export default function UploadPage() {
  const { navigate, routeId } = useAppState();
  const toast = useToast();
  const uploads = useV1(['listUploads'], listUploads);
  const [review, setReview] = useState<ReviewedUpload | null>(null);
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

  // The address names the open review (UPLOAD/:id), so Back, refresh and the nav all agree.
  // `shown` is the id already read, so moving to it does not read it twice.
  const shown = useRef<string | null>(null);
  const show = (result: ReviewedUpload) => {
    shown.current = result.id;
    setReview(result);
    if (routeId !== result.id) navigate('data', 'UPLOAD', result.id);
  };
  const upload = useV1Mutation(createUpload, { invalidates: [['listUploads']], onSuccess: show });
  const reopen = useV1Mutation(openUpload, { onSuccess: show });
  const open = (id: string) => {
    upload.reset();
    reopen.run(id);
  };
  useEffect(() => {
    if (!routeId) {
      shown.current = null;
      setReview(null);
      reopen.reset();
    } else if (routeId !== shown.current) {
      shown.current = routeId;
      open(routeId);
    }
  }, [routeId]);
  const remove = useV1Mutation(
    (files: UploadRef[]) => settleEach(files, (f) => deleteUpload(f.id)),
    {
      invalidates: [['listUploads']],
      onSuccess: (outcome) => {
        clearSelection.current?.();
        setRemoving(outcome.failed);
        if (outcome.done.some((f) => f.id === review?.id)) back();
        toast(settledToast(outcome, 'xoá', 'tệp', (f) => f.file_name));
      },
    },
  );

  const back = () => {
    shown.current = null;
    setReview(null);
    reopen.reset();
    navigate('data', 'UPLOAD');
  };
  const uploadFirst = (files: File[]) => {
    if (files[0]) upload.run(files[0]);
  };
  const busy = upload.pending || reopen.pending;
  const failure = (upload.error ?? reopen.error)?.message;
  const picker = (
    <FilePicker
      acceptedFileTypes={ACCEPTED}
      onFiles={uploadFirst}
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
    { label: 'Kiểm tra cột', onSelect: () => open(u.id) },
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
              onFiles={uploadFirst}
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
        onOpen={(u) => open(u.id)}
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

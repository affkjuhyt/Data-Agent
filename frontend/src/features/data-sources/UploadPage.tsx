import { useState, type ReactNode } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button, buttonClass } from '../../design-system/Button';
import { FileDropZone, FilePicker } from '../../design-system/FileDropZone';
import { Icon } from '../../design-system/Icon';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { formatNumber } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import {
  commitUpload,
  createUpload,
  listUploads,
  openUpload,
  type UploadAnalysis,
  type UploadColumn,
  type UploadColumnType,
} from '../../lib/v1/sources';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';

/*
 * "P04 · Tải tệp · Kiểm tra cột" (2282:17099, UC-04-08): after a CSV/Excel file is chosen, the
 * agent's reading of it — which row holds the headers, each column's name, type, unit, an
 * example and whether it is personal data — editable before the table is created; on the right
 * where it goes. The choosing step has no frame: it is a plain drop zone.
 */
const TYPES: { value: UploadColumnType; label: string }[] = [
  { value: 'string', label: 'Chuỗi' },
  { value: 'number', label: 'Số' },
  { value: 'percent', label: 'Phần trăm' },
  { value: 'date', label: 'Ngày' },
  { value: 'boolean', label: 'Đúng/sai' },
];

function columnTypeLabel(type: UploadColumnType): string {
  return TYPES.find((item) => item.value === type)?.label ?? type;
}

export default function UploadPage() {
  const { navigate } = useAppState();
  const toast = useToast();
  const [analysis, setAnalysis] = useState<UploadAnalysis | null>(null);
  const [columns, setColumns] = useState<UploadColumn[]>([]);
  const uploads = useV1(['listUploads'], listUploads);
  const recentView = useTableView(uploads.data?.items ?? [], {
    search: (upload) =>
      `${upload.file_name} ${uploadStatusLabel(upload.status)} ${new Date(upload.created_at).toLocaleString('vi-VN')}`,
    filters: [
      { id: 'status', label: 'Trạng thái', value: (upload) => uploadStatusLabel(upload.status) },
    ],
    sorts: [
      { id: 'name', value: (upload) => upload.file_name },
      { id: 'status', value: (upload) => uploadStatusLabel(upload.status) },
      { id: 'created', value: (upload) => upload.created_at },
    ],
    pageSize: 50,
  });
  const columnsView = useTableView(columns, {
    search: (column) =>
      `${column.header} ${column.name} ${columnTypeLabel(column.type)} ${column.unit ?? ''} ${column.example} ${column.issue ?? ''} ${column.personal ? 'Có' : 'Không'}`,
    filters: [{ id: 'type', label: 'Kiểu', value: (column) => columnTypeLabel(column.type) }],
    sorts: [
      { id: 'header', value: (column) => column.header },
      { id: 'name', value: (column) => column.name },
      { id: 'type', value: (column) => columnTypeLabel(column.type) },
      { id: 'unit', value: (column) => column.unit },
      {
        id: 'example',
        value: (column) => `${column.example}${column.issue ? ` · ${column.issue}` : ''}`,
      },
      { id: 'personal', value: (column) => (column.personal ? 'Có' : 'Không') },
    ],
    pageSize: 50,
  });

  const upload = useV1Mutation(createUpload, {
    invalidates: [['listUploads']],
    onSuccess: (result) => {
      setAnalysis(result);
      setColumns(result.columns);
    },
  });
  const commit = useV1Mutation((analysisId: string) => commitUpload(analysisId, columns), {
    onSuccess: ({ table }) => {
      toast({ tone: 'success', message: `Đã tạo bảng ${table}. Job nạp đang chạy.` });
      navigate('data', 'JOBS');
    },
  });

  const read = (file: File | undefined) => {
    if (!file) return;
    commit.reset();
    upload.run(file);
  };
  const reopen = useV1Mutation(openUpload, {
    onSuccess: (result) => {
      setAnalysis(result);
      setColumns(result.columns);
    },
  });
  const create = () => {
    if (analysis) commit.run(analysis.id);
  };
  const busy = upload.pending || commit.pending || reopen.pending;
  const error = (upload.error ?? commit.error ?? reopen.error)?.message ?? null;
  const sealed = analysis !== null && ['committed', 'rejected', 'expired'].includes(
    'status' in analysis && typeof analysis.status === 'string' ? analysis.status : '',
  );

  // Another file replaces the one under review once it is chosen; cancelling the chooser keeps it.
  const readAnother = (file: File | undefined) => {
    setAnalysis(null);
    setColumns([]);
    upload.reset();
    read(file);
  };
  const accepted = ['.csv', '.xlsx', '.xls'];

  if (!analysis)
    return (
      <div className="flex flex-col">
        <PageHeader
          bordered
          breadcrumb={['Dữ liệu', 'Tải tệp']}
          title="Tải tệp"
          description="Một tệp CSV, XLSX hoặc XLS thành một bảng. Agent đọc dòng tiêu đề và kiểu từng cột trước khi tạo bảng. Văn bản còn hiệu lực vào Bộ sưu tập, kho vào Nguồn."
        />
        <div className="flex flex-col gap-da-lg px-da-3xl pt-da-xl">
          {error && <Notice tone="error">{error}</Notice>}
          <FileDropZone
            label="Thả tệp CSV hoặc Excel"
            onFiles={(files) => read(files[0])}
            className={({ isDropTarget }) =>
              cn(
                'flex flex-col items-center gap-da-lg rounded-lg border border-dashed px-da-2xl py-da-3xl text-center',
                isDropTarget ? 'border-primary bg-accent' : 'border-border-strong bg-card',
              )
            }
          >
            <Icon name="upload" className="text-primary" />
            <p className="text-foreground da-body">Kéo tệp vào đây, hoặc chọn từ máy.</p>
            <p className="text-muted-foreground da-caption">CSV, XLSX, XLS</p>
            <FilePicker
              acceptedFileTypes={accepted}
              onFiles={(files) => read(files[0])}
              loading={busy}
              className={buttonClass({ kind: 'primary', loading: busy })}
            >
              Chọn tệp
            </FilePicker>
          </FileDropZone>
          {uploads.data && uploads.data.items.length > 0 && (
            <section className="flex flex-col gap-da-md">
              <h2 className="text-foreground da-heading-3">Tệp vừa tải</h2>
              <TableToolbar view={recentView} placeholder="Tìm tệp…" searchLabel="Tìm tệp" />
              <div className="overflow-x-auto rounded-lg border border-border">
                <table className="w-full border-collapse">
                  <thead>
                    <tr className="border-b border-border text-left text-muted-foreground da-caption">
                      <SortableTh view={recentView} column="name" className="px-da-lg py-da-md font-normal">
                        Tên tệp
                      </SortableTh>
                      <SortableTh view={recentView} column="status" className="px-da-md py-da-md font-normal">
                        Trạng thái
                      </SortableTh>
                      <SortableTh view={recentView} column="created" className="px-da-md py-da-md font-normal">
                        Thời gian
                      </SortableTh>
                    </tr>
                  </thead>
                  <tbody>
                    {recentView.rows.map((item) => (
                      <tr key={item.id} className="border-b border-border last:border-0">
                        <td className="px-da-lg py-da-md text-foreground da-body-small">
                          <button
                            type="button"
                            className="text-left text-foreground underline-offset-2 hover:underline"
                            onClick={() => reopen.run(item.id)}
                          >
                            {item.file_name}
                          </button>
                        </td>
                        <td className="px-da-md py-da-md text-muted-foreground da-body-small">
                          {uploadStatusLabel(item.status)}
                        </td>
                        <td className="px-da-md py-da-md text-muted-foreground da-body-small">
                          {new Date(item.created_at).toLocaleString('vi-VN')}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <TablePager view={recentView} />
            </section>
          )}
        </div>
      </div>
    );

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Tải tệp']}
        title={analysis.file_name}
        description={[
          analysis.sheet ? `Trang tính “${analysis.sheet}”` : null,
          analysis.row_count === null ? null : `${formatNumber(analysis.row_count)} dòng`,
          analysis.header_row === null
            ? null
            : `Agent nhận ra dòng tiêu đề ở dòng ${analysis.header_row}${
                analysis.header_row > 1
                  ? ` (dòng 1–${analysis.header_row - 1} là tiêu đề báo cáo)`
                  : ''
              }`,
        ]
          .filter(Boolean)
          .join(' · ')}
        actions={
          <>
            <Button kind="ghost" onClick={() => setAnalysis(null)}>
              Danh sách tệp
            </Button>
            <FilePicker
              acceptedFileTypes={accepted}
              onFiles={(files) => readAnother(files[0])}
              className={buttonClass({ kind: 'ghost' })}
            >
              Chọn tệp khác
            </FilePicker>
            {sealed ? (
              <Button kind="primary" disabled>
                Đã tạo bảng
              </Button>
            ) : (
              <Button
                kind="primary"
                loading={busy}
                disabled={columns.some((c) => !c.name.trim())}
                onClick={create}
              >
                Tạo bảng
              </Button>
            )}
          </>
        }
      />
      <div className="flex flex-1 max-[1023px]:flex-col">
        <div className="flex min-w-0 flex-1 flex-col gap-da-lg pl-da-3xl pr-da-2xl pt-da-xl">
          {error && <Notice tone="error">{error}</Notice>}
          <h2 className="text-foreground da-heading-3">Cột trong tệp</h2>
          <TableToolbar view={columnsView} placeholder="Tìm cột…" searchLabel="Tìm cột" />
          <table className="w-full table-fixed border-collapse">
            <thead>
              <tr className="border-b border-border text-left text-muted-foreground da-caption">
                <SortableTh view={columnsView} column="header" className="w-[170px] px-da-lg py-da-md font-normal">
                  Cột trong tệp
                </SortableTh>
                <SortableTh view={columnsView} column="name" className="w-[180px] px-da-md py-da-md font-normal">
                  Tên cột
                </SortableTh>
                <SortableTh view={columnsView} column="type" className="w-[140px] px-da-md py-da-md font-normal">
                  Kiểu
                </SortableTh>
                <SortableTh
                  view={columnsView}
                  column="unit"
                  className="w-[100px] px-da-md py-da-md font-normal max-[1279px]:hidden"
                >
                  Đơn vị
                </SortableTh>
                <SortableTh view={columnsView} column="example" className="px-da-md py-da-md font-normal">
                  Ví dụ
                </SortableTh>
                <SortableTh view={columnsView} column="personal" className="w-[80px] px-da-md py-da-md font-normal">
                  Cá nhân
                </SortableTh>
              </tr>
            </thead>
            <tbody>
              {columnsView.rows.map((column) => {
                const update = (patch: Partial<UploadColumn>) =>
                  setColumns((list) =>
                    list.map((item) => (item.header === column.header ? { ...item, ...patch } : item)),
                  );
                return (
                  <tr
                    key={column.header}
                    className={cn('border-b border-border', column.issue && 'bg-warning-subtle')}
                  >
                    <td className="px-da-lg py-da-md text-foreground da-body-small">
                      {column.header}
                    </td>
                    <td className="px-da-md py-da-md">
                      <Input
                        aria-label={`Tên cột cho “${column.header}”`}
                        value={column.name}
                        onChange={(e) =>
                          update({
                            name: e.target.value.replace(/[^a-z0-9_]/gi, '_').toLowerCase(),
                          })
                        }
                      />
                    </td>
                    <td className="px-da-md py-da-md">
                      <Select<UploadColumnType>
                        label={`Kiểu của “${column.header}”`}
                        value={column.type}
                        onChange={(type) => update({ type })}
                        options={TYPES}
                      />
                    </td>
                    <td className="px-da-md py-da-md text-muted-foreground da-body-small max-[1279px]:hidden">
                      {column.unit ?? '—'}
                    </td>
                    <td
                      className={cn(
                        'px-da-md py-da-md da-body-small',
                        column.issue ? 'text-warning' : 'text-muted-foreground',
                      )}
                    >
                      {column.example}
                      {column.issue && ` · ${column.issue}`}
                    </td>
                    <td
                      className={cn(
                        'px-da-md py-da-md da-body-small',
                        column.personal ? 'text-foreground' : 'text-muted-foreground',
                      )}
                    >
                      {column.personal ? 'Có' : 'Không'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <TablePager view={columnsView} />
          {analysis.issue_note && <p className="text-warning da-caption">{analysis.issue_note}</p>}
        </div>
        <aside className="flex w-[360px] shrink-0 flex-col gap-da-lg border-l border-border bg-background px-da-2xl pt-[20px] max-[1023px]:w-full max-[1023px]:border-l-0 max-[1023px]:border-t max-[1023px]:pb-da-xl">
          <h2 className="text-foreground da-heading-3">Đưa vào đâu</h2>
          <Fact label="Bảng đích">
            {analysis.target.table}
            {analysis.target.is_new ? ' (mới)' : ''}
          </Fact>
          {analysis.target.data_space_name && (
            <Fact label="Data Space">{analysis.target.data_space_name}</Fact>
          )}
          {analysis.target.on_reupload && (
            <Fact label="Khi tải lại tệp cùng tên">{analysis.target.on_reupload}</Fact>
          )}
          <Fact label="Hết hạn">{analysis.target.expires ?? 'Không'}</Fact>
          <h2 className="text-foreground da-heading-3">Lưu ý</h2>
          <p className="text-foreground da-body-small">
            Dữ liệu tải tay có mức thẩm quyền thấp nhất: dùng để phân tích và đặt chỉ tiêu, không
            dùng cho báo cáo nộp cơ quan quản lý. Khi trùng với số từ hệ thống nguồn, số từ nguồn
            được ưu tiên.
          </p>
          <p className="text-muted-foreground da-caption">UC-04-08</p>
        </aside>
      </div>
    </div>
  );
}

function uploadStatusLabel(status: string): string {
  return {
    uploaded: 'Đã tải lên',
    analyzed: 'Đã phân tích',
    mapped: 'Đã ánh xạ',
    committed: 'Đã tạo bảng',
    rejected: 'Bị từ chối',
    expired: 'Hết hạn',
  }[status] ?? status;
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-[2px]">
      <span className="text-muted-foreground da-caption">{label}</span>
      <span className="text-foreground da-body-small">{children}</span>
    </div>
  );
}

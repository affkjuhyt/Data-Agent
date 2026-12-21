import { useState, type ReactNode } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button } from '../../design-system/Button';
import { Input } from '../../design-system/Input';
import { Menu } from '../../design-system/Menu';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { Toggle } from '../../design-system/Toggle';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { formatNumber } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import {
  commitUpload,
  previewUpload,
  type ReviewedUpload,
  setUploadLayout,
  type UploadAnalysis,
  type UploadColumn,
  type UploadColumnType,
  type UploadLayout,
  type UploadLayoutChoice,
} from '../../lib/v1/sources';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { Table } from '../../design-system/Table';

const TYPES: { value: UploadColumnType; label: string }[] = [
  { value: 'string', label: 'Chuỗi' },
  { value: 'number', label: 'Số' },
  { value: 'percent', label: 'Phần trăm' },
  { value: 'date', label: 'Ngày' },
  { value: 'boolean', label: 'Đúng/sai' },
];

const typeLabel = (type: UploadColumnType) =>
  TYPES.find((item) => item.value === type)?.label ?? type;

/** The api creates the table only from these states (409 otherwise). */
const COMMITTABLE = ['analyzed', 'mapped'];
const NOT_YET: Record<string, string> = {
  uploaded: 'Agent đang đọc tệp. Tạo bảng được khi đọc xong; mở lại tệp sau ít phút.',
  rejected: 'Tệp bị từ chối nên không tạo bảng được. Sửa tệp rồi tải lên lại.',
  expired: 'Tệp đã hết hạn. Tải lên lại để tạo bảng.',
};

/** One upload's columns as the agent read them, editable before the table is created. */
export function UploadReview({
  upload,
  onBack,
  onDelete,
}: {
  upload: ReviewedUpload;
  onBack: () => void;
  onDelete: () => void;
}) {
  const { navigate } = useAppState();
  const toast = useToast();
  const [analysis, setAnalysis] = useState<UploadAnalysis>(upload);
  const [columns, setColumns] = useState<UploadColumn[]>(upload.columns);
  const columnsView = useTableView(columns, {
    search: (column) =>
      `${column.header} ${column.name} ${typeLabel(column.type)} ${column.unit ?? ''} ${column.example} ${column.issue ?? ''}`,
    filters: [{ id: 'type', label: 'Kiểu', value: (column) => typeLabel(column.type) }],
    sorts: [
      { id: 'header', value: (column) => column.header },
      { id: 'name', value: (column) => column.name },
      { id: 'type', value: (column) => typeLabel(column.type) },
      { id: 'unit', value: (column) => column.unit },
      { id: 'example', value: (column) => column.example },
      { id: 'personal', value: (column) => (column.personal ? 'Có' : 'Không') },
    ],
    pageSize: 50,
  });
  const commit = useV1Mutation(() => commitUpload(analysis.id, columns), {
    invalidates: [['listUploads']],
    onSuccess: ({ table }) => {
      toast({ tone: 'success', message: `Đã tạo bảng ${table}. Job nạp đang chạy.` });
      navigate('data', 'JOBS');
    },
  });
  // A layout operation turned on or off reads the file again; the columns follow the new read.
  const relayout = useV1Mutation(
    (choice: Partial<UploadLayoutChoice>) => setUploadLayout(analysis.id, choice),
    {
      onSuccess: (result) => {
        setAnalysis(result);
        setColumns(result.columns);
        toast({ tone: 'success', message: 'Đã đọc lại bảng theo bố cục đã chọn.' });
      },
    },
  );
  const busy = commit.pending || relayout.pending;
  const error = (commit.error ?? relayout.error)?.message ?? null;
  const sealed = !COMMITTABLE.includes(upload.status ?? '');
  const notYet = NOT_YET[upload.status ?? ''];

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Tải tệp', analysis.file_name]}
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
          .join('. ')}
        actions={
          <>
            <Button kind="ghost" onClick={onBack}>
              Danh sách tệp
            </Button>
            <Menu
              label={`Thao tác khác với ${analysis.file_name}`}
              items={[{ label: 'Xoá tệp', danger: true, onSelect: onDelete }]}
            />
            <Button
              kind="primary"
              loading={busy}
              disabled={sealed || columns.some((c) => !c.name.trim())}
              onClick={() => commit.run()}
            >
              {upload.status === 'committed' ? 'Đã tạo bảng' : 'Tạo bảng'}
            </Button>
          </>
        }
      />
      <div className="flex flex-1 max-[1023px]:flex-col">
        <div className="flex min-w-0 flex-1 flex-col gap-da-lg pl-da-3xl pr-da-2xl pt-da-xl">
          {notYet && <Notice tone="warning">{notYet}</Notice>}
          {error && <Notice tone="error">{error}</Notice>}
          {analysis.layout && (
            <LayoutReview
              uploadId={analysis.id}
              layout={analysis.layout}
              disabled={busy || sealed}
              onChange={(choice) => relayout.run(choice)}
            />
          )}
          <h2 className="text-foreground da-heading-3">Cột trong tệp</h2>
          <TableToolbar view={columnsView} placeholder="Tìm cột…" searchLabel="Tìm cột" />
          <Table className="w-full border-collapse">
            <thead>
              <tr className="border-b border-border text-left text-muted-foreground da-caption">
                <SortableTh
                  view={columnsView}
                  column="header"
                  className="w-[170px] px-da-lg py-da-md font-normal"
                >
                  Cột trong tệp
                </SortableTh>
                <SortableTh
                  view={columnsView}
                  column="name"
                  className="w-[180px] px-da-md py-da-md font-normal"
                >
                  Tên cột
                </SortableTh>
                <SortableTh
                  view={columnsView}
                  column="type"
                  className="w-[140px] px-da-md py-da-md font-normal"
                >
                  Kiểu
                </SortableTh>
                <SortableTh
                  view={columnsView}
                  column="unit"
                  className="w-[100px] px-da-md py-da-md font-normal max-[1279px]:hidden"
                >
                  Đơn vị
                </SortableTh>
                <SortableTh
                  view={columnsView}
                  column="example"
                  className="px-da-md py-da-md font-normal"
                >
                  Ví dụ
                </SortableTh>
                <SortableTh
                  view={columnsView}
                  column="personal"
                  className="w-[80px] px-da-md py-da-md font-normal"
                >
                  Cá nhân
                </SortableTh>
              </tr>
            </thead>
            <tbody>
              {columnsView.rows.map((column) => {
                const update = (patch: Partial<UploadColumn>) =>
                  setColumns((list) =>
                    list.map((item) =>
                      item.header === column.header ? { ...item, ...patch } : item,
                    ),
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
                        disabled={sealed}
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
                        disabled={sealed}
                        onChange={(type) => update({ type })}
                        options={TYPES}
                      />
                    </td>
                    <td className="px-da-md py-da-md text-muted-foreground da-body-small max-[1279px]:hidden">
                      {column.unit ?? '—'}
                    </td>
                    <td className="px-da-md py-da-md da-body-small">
                      <span className="block text-muted-foreground">{column.example}</span>
                      {column.issue && <span className="block text-warning">{column.issue}</span>}
                    </td>
                    <td className="px-da-md py-da-md text-muted-foreground da-body-small">
                      {column.personal ? 'Có' : 'Không'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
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
        </aside>
      </div>
    </div>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-[2px]">
      <span className="text-muted-foreground da-caption">{label}</span>
      <span className="text-foreground da-body-small">{children}</span>
    </div>
  );
}

/**
 * What the first read found of a sheet laid out for reading (a title above, a header on
 * merged rows, totals, periods across), each operation that changes the rows with its switch, and
 * the first rows as the load will write them. Found by the cells, never by a model: a total is a
 * row that is the sum of the rows above it.
 */
function LayoutReview({
  uploadId,
  layout,
  disabled,
  onChange,
}: {
  uploadId: string;
  layout: UploadLayout;
  disabled: boolean;
  onChange: (choice: Partial<UploadLayoutChoice>) => void;
}) {
  const chosen = layout.apply;
  const preview = useV1(
    ['previewUpload', uploadId, chosen.drop_totals, chosen.fill_down, chosen.unpivot, layout.table],
    () => previewUpload(uploadId, 8),
  );
  const groups = Object.entries(layout.periods);
  const labels = groups[0]?.[1] ?? [];
  const parents = groups.map(([parent]) => parent || 'Giá trị');
  return (
    <section
      aria-label="Bố cục bảng"
      className="flex flex-col gap-da-md rounded-lg border border-border bg-card px-da-xl py-da-lg"
    >
      <h2 className="text-foreground da-heading-3">Bố cục bảng</h2>
      <ul className="m-0 flex list-none flex-col gap-da-sm p-0">
        {layout.tables.length > 1 && (
          <li className="flex flex-col gap-da-xs">
            <span className="text-foreground da-body-small">
              {layout.markup
                ? `Tệp có ${layout.tables.length} bảng (bản ghi và danh sách lồng bên trong, nối qua cột “dong_cha”); chọn bảng để tạo:`
                : `Sheet có ${layout.tables.length} bảng; chọn bảng để tạo:`}
            </span>
            <Select<string>
              label={layout.markup ? 'Bảng trong tệp' : 'Bảng trong sheet'}
              value={String(layout.table ?? 0)}
              disabled={disabled}
              onChange={(value) => onChange({ table: Number(value) })}
              options={layout.tables.map((t) => ({
                value: String(t.index),
                label: `${t.title || `Bảng ${t.index + 1}`} (dòng ${t.first_row}–${t.last_row})`,
              }))}
            />
          </li>
        )}
        {layout.title_rows > 0 && (
          <li className="text-foreground da-body-small">
            {layout.title_rows === 1
              ? `Dòng ${layout.first_row} là tiêu đề báo cáo, không phải dữ liệu.`
              : `Dòng ${layout.first_row}–${layout.first_row + layout.title_rows - 1} là tiêu đề báo cáo, không phải dữ liệu.`}
          </li>
        )}
        {layout.joined_header && (
          <li className="text-foreground da-body-small">
            Tiêu đề cột nằm trên nhiều dòng (ô gộp): tên cột được ghép từ các dòng, ví dụ “Doanh thu
            - T1”.
          </li>
        )}
        {layout.totals.length > 0 && (
          <LayoutSwitch
            label={`Bỏ ${layout.totals.length} dòng tổng (dòng ${layout.totals.join(', ')})`}
            note="Đã kiểm bằng phép cộng: mỗi dòng bằng tổng các dòng phía trên nó."
            checked={chosen.drop_totals}
            disabled={disabled}
            onChange={(on) => onChange({ drop_totals: on })}
          />
        )}
        {layout.fill_down.length > 0 && (
          <LayoutSwitch
            label={`Điền xuống ô trống của cột ${layout.fill_down.map((c) => `“${c}”`).join(', ')}`}
            note="Giá trị chỉ ghi ở dòng đầu mỗi nhóm (ô gộp)."
            checked={chosen.fill_down}
            disabled={disabled}
            onChange={(on) => onChange({ fill_down: on })}
          />
        )}
        {groups.length > 0 && (
          <LayoutSwitch
            label={`Chuyển ${labels.length} cột kỳ (${labels[0]}…${labels[labels.length - 1]}) thành dòng: cột “Kỳ” và ${parents.map((p) => `“${p}”`).join(', ')}`}
            note={
              layout.sum_columns.length > 0
                ? `Cột ${layout.sum_columns.map((c) => `“${c}”`).join(', ')} là tổng các kỳ, bỏ khi chuyển để không cộng hai lần.`
                : 'Mỗi kỳ thành một dòng, để lọc và so theo kỳ.'
            }
            checked={chosen.unpivot}
            disabled={disabled}
            onChange={(on) => onChange({ unpivot: on })}
          />
        )}
      </ul>
      {preview.data && preview.data.columns.length > 0 && (
        <div className="flex flex-col gap-da-xs">
          <span className="text-muted-foreground da-caption">
            Xem trước các dòng đầu, như sẽ nạp
          </span>
          <div className="overflow-x-auto rounded-md border border-border">
            <Table className="w-full border-collapse">
              <thead>
                <tr className="border-b border-border text-left text-muted-foreground da-caption">
                  {preview.data.columns.map((column) => (
                    <th key={column} className="px-da-md py-da-sm font-normal">
                      {column}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview.data.rows.map((row, i) => (
                  <tr key={i} className="border-b border-border last:border-0">
                    {row.map((cell, j) => (
                      <td key={j} className="px-da-md py-da-sm text-foreground da-body-small">
                        {cell === null || cell === undefined ? '' : String(cell)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
        </div>
      )}
    </section>
  );
}

function LayoutSwitch({
  label,
  note,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  note: string;
  checked: boolean;
  disabled: boolean;
  onChange: (on: boolean) => void;
}) {
  return (
    <li className="flex items-start gap-da-sm">
      <Toggle label={label} checked={checked} disabled={disabled} onChange={onChange} />
      <span className="flex flex-col">
        <span className="text-foreground da-body-small">{label}</span>
        <span className="text-muted-foreground da-caption">{note}</span>
      </span>
    </li>
  );
}

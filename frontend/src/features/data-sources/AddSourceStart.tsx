import { useEffect } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Icon } from '../../design-system/Icon';
import { ManagePage } from '../../design-system/ManagePage';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { formatNumber } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import { listConnections, type ConnectionRow } from '../../lib/v1/connections';
import { CONNECTOR_LABEL } from '../../lib/v1/sources';
import { useV1 } from '../../lib/v1/useV1';
import { STEPS, StepBar } from './StepBar';
import { ConnectorIcon } from './ConnectorIcon';
import { doorOf } from './sourceDoors';
import { connectionStatus } from './sourceFormat';

const DOORS = [
  { code: 'database', title: 'Cơ sở dữ liệu', hint: 'Đọc qua một kết nối', page: null },
  { code: 'file', title: 'Tệp CSV, Excel', hint: 'Tải lên, thành một bảng', page: 'UPLOAD' },
  {
    code: 'rest_api',
    title: 'REST API',
    hint: 'Gọi địa chỉ, nạp về theo lịch',
    page: 'CONNECT_API',
  },
] as const;

/** Step 1 of "Thêm nguồn": where the data is, then the connection a database is read through. */
export function AddSourceStart({ kind }: { kind?: string }) {
  const { navigate, dataSpace } = useAppState();
  const toast = useToast();
  const connections = useV1(['listConnections'], listConnections);
  const items = (connections.data?.items ?? []).filter((c) => doorOf(c.kind) === 'warehouse');
  // Another Data Space's connection is tested only there: one that has not passed is not offered.
  const blocked = (c: ConnectionRow) =>
    Boolean(dataSpace) && c.data_space_id !== dataSpace?.id && c.status !== 'ok';
  const view = useTableView(items, {
    search: (c) => `${c.name} ${c.endpoint}`,
    filters: [{ id: 'kind', label: 'Loại', value: (c) => c.kind_label }],
    sorts: [
      { id: 'name', value: (c) => c.name },
      { id: 'kind', value: (c) => c.kind_label },
      { id: 'sources', value: (c) => c.source_count },
    ],
  });
  // Once the list is read, a kind named by the address is the filter it starts with.
  const kindLabel = kind && CONNECTOR_LABEL[kind];
  const listed = Boolean(connections.data);
  useEffect(() => {
    if (listed && kindLabel) view.toggleFacet('kind', kindLabel);
    // Only on the first read: a later reload keeps what the person chose since.
  }, [listed]);
  const create = () =>
    navigate('data', 'CONNECTION_SETUP', undefined, { query: { from: 'connect' } });
  const pick = (c: ConnectionRow) =>
    blocked(c)
      ? toast({ tone: 'info', message: `Data Space sở hữu chưa kiểm tra đạt ${c.name}.` })
      : navigate('data', 'CONNECT', c.id);

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Nguồn dữ liệu', 'Thêm nguồn']}
        title="Thêm nguồn"
        actions={
          <Button kind="ghost" onClick={() => navigate('data', 'SOURCES')}>
            Huỷ
          </Button>
        }
      />
      <StepBar current={1} />
      <section className="flex flex-col gap-da-sm px-da-3xl pt-[20px]">
        <h2 className="text-foreground da-heading-3">Dữ liệu nằm ở đâu?</h2>
        <p className="text-muted-foreground da-caption">
          Data Agent chỉ đọc, không ghi vào hệ thống của bạn.
        </p>
        <ul className="grid grid-cols-3 gap-da-lg max-[1023px]:grid-cols-1">
          {DOORS.map((door) => (
            <li key={door.code}>
              <Button
                wrap
                kind="secondary"
                aria-pressed={door.page === null}
                onClick={() => door.page && navigate('data', door.page)}
                className={cn(
                  'h-auto w-full gap-da-lg rounded-lg border bg-card p-da-md text-left',
                  door.page === null
                    ? 'border-2 border-foreground'
                    : 'border-border hover:border-border-strong hover:bg-subtle',
                )}
              >
                <ConnectorIcon code={door.code} size={32} />
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="text-foreground da-body-strong">{door.title}</span>
                  <span className="text-muted-foreground da-caption">{door.hint}</span>
                </span>
                {door.page && <Icon name="chevron-right" />}
              </Button>
            </li>
          ))}
        </ul>
      </section>
      <section className="flex flex-col gap-1 px-da-3xl pt-da-xl">
        <h2 className="text-foreground da-heading-3">{STEPS[0]}</h2>
        <p className="text-muted-foreground da-caption">
          Địa chỉ và tài khoản đã lưu. Bấm vào một dòng để dùng.
        </p>
      </section>
      <ManagePage
        view={view}
        noun="kết nối"
        searchPlaceholder="Tìm tên, máy chủ, database"
        rowKey={(c) => c.id}
        rowLabel={(c) => c.name}
        loading={connections.loading && !connections.data}
        error={
          connections.error && !connections.data ? (
            <Notice
              tone="error"
              action={
                <Button kind="secondary" size="sm" onClick={connections.reload}>
                  Thử lại
                </Button>
              }
            >
              Không tải được danh sách kết nối. {connections.error.message}
            </Notice>
          ) : undefined
        }
        empty={
          <div className="px-6 py-6">
            <EmptyState
              icon="plug"
              title="Chưa có kết nối nào"
              description="Kết nối giữ địa chỉ và tài khoản chỉ đọc của một cơ sở dữ liệu. Tạo một kết nối rồi quay lại đây."
              action={
                <Button kind="primary" onClick={create}>
                  Tạo kết nối
                </Button>
              }
            />
          </div>
        }
        onCreate={create}
        createLabel="Tạo kết nối mới"
        onOpen={pick}
        columns={[
          {
            id: 'name',
            header: 'Kết nối',
            cell: (c) => (
              <div
                className={cn('flex min-w-0 items-center gap-da-md', blocked(c) && 'opacity-60')}
              >
                <ConnectorIcon code={c.kind} size={32} />
                <div className="flex min-w-0 flex-col" title={c.endpoint}>
                  <span className="flex items-center gap-2 font-medium">
                    {c.name}
                    {c.shared && <Badge>Dùng chung</Badge>}
                  </span>
                  <span className="break-all font-mono text-[12px] text-muted-foreground">
                    {c.endpoint}
                  </span>
                </div>
              </div>
            ),
          },
          { id: 'kind', header: 'Loại', cell: (c) => c.kind_label },
          {
            header: 'Trạng thái',
            cell: (c) => (
              <StatusChip tone={connectionStatus(c).tone}>{connectionStatus(c).label}</StatusChip>
            ),
          },
          {
            id: 'sources',
            header: 'Số nguồn',
            className: 'tabular-nums',
            cell: (c) => formatNumber(c.source_count),
          },
          {
            header: <span className="sr-only">Chọn</span>,
            className: 'w-10 text-muted-foreground',
            cell: (c) => !blocked(c) && <Icon name="chevron-right" />,
          },
        ]}
      />
    </div>
  );
}

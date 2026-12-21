import { useEffect, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { AppLink } from '../../components/shell/AppLink';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { DetailPanel } from '../../design-system/DetailPanel';
import { EmptyState } from '../../design-system/EmptyState';
import { ManagePage } from '../../design-system/ManagePage';
import type { MenuEntry } from '../../design-system/Menu';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { useBulkAction } from '../../design-system/useBulkAction';
import { formatDateTime, formatNumber } from '../../lib/formatVN';
import {
  connectionTested,
  deleteConnection,
  getConnection,
  listConnections,
  testConnection,
  type ConnectionDetail,
  type ConnectionRow,
} from '../../lib/v1/connections';
import { listConnectors } from '../../lib/v1/sources';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { CheckList } from './CheckList';
import { ConnectionEditForm, ConnectionForm } from './ConnectionForm';
import { ConnectorIcon } from './ConnectorPicker';
import { doorOf } from './sourceDoors';

const STATUS = {
  ok: { tone: 'success', label: 'Kết nối được' },
  failed: { tone: 'error', label: 'Không kết nối được' },
  testing: { tone: 'info', label: 'Đang kiểm tra' },
  untested: { tone: 'idle', label: 'Chưa kiểm tra' },
} as const;
const statusOf = (connection: Pick<ConnectionRow, 'status'>) =>
  STATUS[connection.status as keyof typeof STATUS] ?? STATUS.untested;

const checkedText = (c: ConnectionRow) =>
  c.last_checked_at ? formatDateTime(c.last_checked_at) : '—';

const KIND_COLUMN = {
  id: 'kind',
  header: 'Loại',
  cell: (c: ConnectionRow) => (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <ConnectorIcon code={c.kind} size={24} />
      {c.kind_label}
    </span>
  ),
};

const REFRESHED = [['listConnections'], ['getConnection'], ['listSourceRows'], ['getSource']];

/** Dữ liệu › Kết nối, pattern A: the addresses and accounts the database sources read through. */
export default function ConnectionsPage() {
  const { dataSpace, routeId } = useAppState();
  const toast = useToast();
  const connections = useV1(['listConnections'], listConnections, {
    refetchInterval: (page) => (page?.items.some((c) => c.status === 'testing') ? 3000 : false),
  });
  const connectors = useV1(['listConnectors'], listConnectors);
  const kinds = (connectors.data?.items ?? []).filter((c) => c.form && doorOf(c.code));
  const [openId, setOpenId] = useState<string | null>(routeId ?? null);
  useEffect(() => setOpenId(routeId ?? null), [routeId]);
  const [editing, setEditing] = useState<ConnectionRow | 'new' | null>(null);

  const items = connections.data?.items ?? [];
  // Another Data Space's shared connection is used here, and changed only there.
  const isOwn = (c: ConnectionRow) => !dataSpace || c.data_space_id === dataSpace.id;
  const view = useTableView(items, {
    search: (c) => `${c.name} ${c.endpoint} ${c.kind_label}`,
    filters: [
      { id: 'kind', label: 'Loại', value: (c) => c.kind_label },
      { id: 'status', label: 'Trạng thái', value: (c) => statusOf(c).label },
    ],
    sorts: [
      { id: 'name', value: (c) => c.name },
      { id: 'kind', value: (c) => c.kind_label },
      { id: 'status', value: (c) => statusOf(c).label },
      { id: 'checked', value: (c) => c.last_checked_at },
      { id: 'sources', value: (c) => c.source_count },
    ],
    url: true,
  });

  const tested = (connection: ConnectionDetail) =>
    toast(
      connection.status === 'ok'
        ? { tone: 'success', message: `${connection.name}: kết nối được.` }
        : {
            tone: 'error',
            message: `${connection.name}: không kết nối được. ${connection.status_reason ?? ''}`,
          },
    );
  const check = useV1Mutation((c: { id: string; name: string }) => testConnection(c.id), {
    invalidates: REFRESHED,
    onSuccess: tested,
    onError: (e, c) =>
      toast({ tone: 'error', message: `Không kiểm tra được ${c.name}. ${e.message}` }),
  });
  // The api already asked for the test of a changed address; only its result is awaited.
  const awaitTest = useV1Mutation((c: { id: string; name: string }) => connectionTested(c.id), {
    invalidates: REFRESHED,
    onSuccess: tested,
    onError: (e, c) => toast({ tone: 'error', message: `${c.name}: ${e.message}` }),
  });
  const remove = useBulkAction({
    act: (c: ConnectionRow) => deleteConnection(c.id),
    invalidates: [['listConnections'], ['railCounts']],
    verb: 'xoá',
    noun: 'kết nối',
    name: (c) => c.name,
    confirm:
      'Địa chỉ và mật khẩu đã lưu bị xoá hẳn, không khôi phục được. Kết nối còn nguồn dùng thì không xoá được.',
    onDone: (done) => {
      if (done.some((c) => c.id === openId)) setOpenId(null);
    },
  });
  const onSaved = (saved: { id: string; name: string; status: string }) => {
    const created = editing === 'new';
    setEditing(null);
    setOpenId(saved.id);
    if (saved.status === 'testing') awaitTest.run(saved);
    else if (created) check.run(saved);
    else toast({ tone: 'success', message: `Đã lưu ${saved.name}.` });
  };

  const rowActions = (c: ConnectionRow): MenuEntry[] =>
    isOwn(c)
      ? [
          { label: 'Sửa', onSelect: () => setEditing(c) },
          { label: 'Kiểm tra', icon: 'refresh', onSelect: () => check.run(c) },
          { kind: 'separator' },
          { label: 'Xoá', danger: true, onSelect: () => remove.run([c]) },
        ]
      : [{ label: 'Xem chi tiết', onSelect: () => setOpenId(c.id) }];
  const open = items.find((c) => c.id === openId) ?? null;
  const create = () => {
    if (kinds.length > 0) return setEditing('new');
    connectors.reload();
    toast({ tone: 'error', message: 'Chưa đọc được các loại kết nối. Hãy thử lại sau giây lát.' });
  };

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        kind="source"
        breadcrumb={['Dữ liệu', 'Kết nối']}
        title="Kết nối"
        description="Địa chỉ và tài khoản chỉ đọc mà các nguồn dùng để đọc cơ sở dữ liệu."
      />
      <ManagePage
        view={view}
        noun="kết nối"
        searchPlaceholder="Tìm tên, máy chủ hoặc cơ sở dữ liệu"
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
              description="Kết nối giữ địa chỉ và tài khoản của một cơ sở dữ liệu; kết nối một nguồn cũng tạo ra nó."
              action={
                <Button kind="primary" onClick={create}>
                  Tạo kết nối
                </Button>
              }
            />
          </div>
        }
        onCreate={create}
        createLabel="Tạo kết nối"
        onOpen={(c) => setOpenId(c.id)}
        openKey={openId}
        rowActions={rowActions}
        bulkActions={(rows, clear) => {
          const own = rows.filter(isOwn);
          return (
            <>
              <Button
                size="sm"
                kind="ghost"
                disabled={own.length === 0}
                onClick={() => {
                  own.forEach((c) => check.run(c));
                  clear();
                }}
              >
                Kiểm tra
              </Button>
              <Button
                size="sm"
                kind="ghost"
                disabled={own.length === 0}
                onClick={() => remove.run(own, clear)}
              >
                Xoá
              </Button>
            </>
          );
        }}
        columns={[
          {
            id: 'name',
            header: 'Kết nối',
            className: open ? 'max-w-[180px]' : 'max-w-[240px]',
            cell: (c) => (
              <div className="flex min-w-0 flex-col" title={c.endpoint}>
                <span className="flex items-center gap-2 font-medium">
                  {c.name}
                  {c.shared && <Badge>Dùng chung</Badge>}
                </span>
                <span className="truncate font-mono text-[12px] text-muted-foreground">
                  {c.endpoint}
                </span>
              </div>
            ),
          },
          ...(open ? [] : [KIND_COLUMN]),
          {
            id: 'status',
            header: 'Trạng thái',
            cell: (c) => <StatusChip tone={statusOf(c).tone}>{statusOf(c).label}</StatusChip>,
          },
          // The open panel says the rest, and leaves no room for it here.
          ...(open
            ? []
            : [
                {
                  id: 'checked',
                  header: 'Kiểm tra cuối',
                  className: 'whitespace-nowrap',
                  cell: checkedText,
                },
                {
                  id: 'sources',
                  header: 'Nguồn',
                  className: 'tabular-nums',
                  cell: (c: ConnectionRow) => formatNumber(c.source_count),
                },
                { header: 'Người tạo', cell: (c: ConnectionRow) => c.created_by_name || '—' },
              ]),
        ]}
        detail={
          open && (
            <ConnectionInspector
              connection={open}
              editable={isOwn(open)}
              checking={
                open.status === 'testing' || (check.pending && check.variables?.id === open.id)
              }
              onCheck={() => check.run(open)}
              onEdit={() => setEditing(open)}
              onClose={() => setOpenId(null)}
            />
          )
        }
      />
      {editing === 'new' ? (
        <ConnectionForm
          connection={null}
          connectors={kinds}
          onSaved={onSaved}
          onClose={() => setEditing(null)}
        />
      ) : (
        editing && (
          <ConnectionEditForm
            row={editing}
            connectors={kinds}
            onSaved={onSaved}
            onClose={() => setEditing(null)}
          />
        )
      )}
      {remove.dialog}
    </div>
  );
}

function ConnectionInspector({
  connection,
  editable,
  checking,
  onCheck,
  onEdit,
  onClose,
}: {
  connection: ConnectionRow;
  editable: boolean;
  checking: boolean;
  onCheck: () => void;
  onEdit: () => void;
  onClose: () => void;
}) {
  const detail = useV1(['getConnection', connection.id], () => getConnection(connection.id), {
    keepPrevious: false,
  });
  const status = statusOf(connection);
  return (
    <DetailPanel
      label="Chi tiết kết nối"
      title={connection.name}
      actions={<StatusChip tone={status.tone}>{status.label}</StatusChip>}
      onClose={onClose}
    >
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-1">
          <dl className="grid grid-cols-[112px_1fr] gap-x-3 gap-y-1 text-[13px]">
            <dt className="text-muted-foreground">Loại</dt>
            <dd>{connection.kind_label}</dd>
            <dt className="text-muted-foreground">Kiểm tra cuối</dt>
            <dd>{checkedText(connection)}</dd>
            <dt className="text-muted-foreground">Người tạo</dt>
            <dd>{connection.created_by_name || '—'}</dd>
          </dl>
          <p className="truncate text-muted-foreground da-mono">{connection.endpoint}</p>
        </div>
        {connection.status === 'failed' && connection.status_reason && (
          <Notice tone="error">{connection.status_reason}</Notice>
        )}
        {editable ? (
          <div className="flex flex-wrap gap-da-sm">
            <Button kind="secondary" onClick={onCheck} loading={checking}>
              Kiểm tra
            </Button>
            <Button kind="ghost" onClick={onEdit}>
              Sửa
            </Button>
          </div>
        ) : (
          <Notice tone="info">
            Data Space khác sở hữu kết nối này và cho dùng chung; chỉ nơi sở hữu sửa được.
          </Notice>
        )}
        <AsyncRegion state={detail} what="chi tiết kết nối" skeletonRows={4}>
          {({ last_test, source_count, sources }) => (
            <>
              <section className="flex flex-col gap-2">
                <h3 className="text-[13px] font-medium">Lần kiểm tra cuối</h3>
                {last_test ? (
                  <CheckList checks={last_test.checks} />
                ) : (
                  <p className="text-[13px] text-muted-foreground">Chưa có kết quả kiểm tra.</p>
                )}
              </section>
              <section className="flex flex-col gap-2">
                <h3 className="text-[13px] font-medium">Nguồn đang dùng ({source_count})</h3>
                <ul className="flex flex-col gap-1 text-[13px]">
                  {sources.map((source) => (
                    <li key={source.id}>
                      <AppLink
                        area="data"
                        page="SOURCE"
                        id={source.id}
                        className="underline-offset-2 hover:underline"
                      >
                        {source.name}
                      </AppLink>
                    </li>
                  ))}
                </ul>
                {source_count > sources.length && (
                  <p className="text-[12px] text-muted-foreground">
                    {source_count - sources.length} nguồn thuộc Data Space khác.
                  </p>
                )}
              </section>
            </>
          )}
        </AsyncRegion>
      </div>
    </DetailPanel>
  );
}

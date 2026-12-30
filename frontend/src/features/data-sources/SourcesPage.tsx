import { useCallback, useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { AppLink } from '../../components/shell/AppLink';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { ManagePage } from '../../design-system/ManagePage';
import type { MenuEntry } from '../../design-system/Menu';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { Tabs } from '../../design-system/Tabs';
import { useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { useBulkAction } from '../../design-system/useBulkAction';
import {
  checkFailed,
  deleteSource,
  listSourceRows,
  patchSource,
  testSource,
  type SourceRow,
} from '../../lib/v1/sources';
import { listConnections } from '../../lib/v1/connections';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { ConnectorIcon } from './ConnectorIcon';
import { SourceEditDialog } from './SourceEditDialog';
import { SourceInspector } from './SourceInspector';
import { doorOf } from './sourceDoors';
import {
  dataSpacesText,
  freshnessText,
  modeLabel,
  readMode,
  sourceTone,
  sourcesSummary,
  splitStatus,
} from './sourceFormat';

const STATE_OF_TONE: Record<ReturnType<typeof sourceTone>, string> = {
  success: 'Hoạt động',
  info: 'Đang kiểm tra',
  warning: 'Chờ duyệt cấu trúc',
  error: 'Cần sửa',
  idle: 'Tạm dừng hoặc nháp',
};

const NEEDS_FIX = STATE_OF_TONE.error;

/** How a source is read: through a connection, a file or a REST API; the tabs over the table. */
const WAYS = [
  { value: 'all', label: 'Tất cả' },
  { value: 'warehouse', label: 'Cơ sở dữ liệu' },
  { value: 'file', label: 'Tệp' },
  { value: 'api', label: 'REST API' },
] as const;
type Way = (typeof WAYS)[number]['value'];
const wayOf = (search: string): Way =>
  WAYS.find((way) => way.value === new URLSearchParams(search).get('loai'))?.value ?? 'all';
const readsBy = (source: SourceRow, way: Way) => way === 'all' || doorOf(source.connector) === way;

const KEPT =
  'Agent không dùng bảng của nguồn này để trả lời nữa. Dữ liệu đã nạp, câu trả lời cũ và lịch sử giữ nguyên.';

/** Nguồn dữ liệu, pattern A: facets, the table, and the selected source's panel beside it. */
export default function SourcesPage() {
  const { navigate, searchStr } = useAppState();
  const toast = useToast();
  const sources = useV1(['listSourceRows'], listSourceRows);
  const connections = useV1(['listConnections'], listConnections);
  const connectionName = useMemo(
    () => new Map((connections.data?.items ?? []).map((c) => [c.id, c.name])),
    [connections.data],
  );
  const [openId, setOpenId] = useState<string | null>(null);
  const [editing, setEditing] = useState<SourceRow | null>(null);
  // The archive is its own list: an archived source reads nothing and is only restored.
  const [archiveShown, setArchiveShown] = useState(false);
  // The archive has no tabs, so it lists every way of reading.
  const way = archiveShown ? 'all' : wayOf(searchStr);
  const inWay = useCallback((s: SourceRow) => readsBy(s, way), [way]);

  const all = sources.data?.items ?? [];
  const archivedCount = all.filter((s) => s.status === 'archived').length;
  const items = useMemo(
    () => (sources.data?.items ?? []).filter((s) => (s.status === 'archived') === archiveShown),
    [sources.data, archiveShown],
  );
  const add = () => navigate('data', 'CONNECT');
  const via = (s: SourceRow) => (s.connection_id && connectionName.get(s.connection_id)) || '';
  const view = useTableView(items, {
    search: (s) => `${s.name} ${s.endpoint} ${s.connector_label} ${s.connector} ${via(s)}`,
    predicate: inWay,
    filters: [
      ...(way === 'warehouse' ? [{ id: 'connection', label: 'Kết nối', value: via }] : []),
      { id: 'mode', label: 'Cách đọc', value: readMode },
      { id: 'status', label: 'Trạng thái', value: (s) => STATE_OF_TONE[sourceTone(s)] },
    ],
    sorts: [
      { id: 'name', value: (s) => s.name },
      { id: 'status', value: (s) => s.status_label },
    ],
    url: true,
  });
  const setWay = (next: Way) => {
    // The Kết nối facet exists on the database tab only: elsewhere it would filter unseen.
    for (const name of view.facet.connection ?? []) view.toggleFacet('connection', name);
    navigate('data', 'SOURCES', undefined, {
      query: { loai: next === 'all' ? '' : next, 'f.connection': '' },
      replace: true,
    });
  };
  const waysCount = (value: Way) => items.filter((s) => readsBy(s, value)).length;
  const broken = archiveShown
    ? 0
    : items.filter((s) => inWay(s) && sourceTone(s) === 'error').length;
  const brokenShown = view.facet.status?.has(NEEDS_FIX) ?? false;

  const check = useV1Mutation((source: SourceRow) => testSource(source.id), {
    invalidates: [['listSourceRows'], ['getSource']],
    onSuccess: (result, source) => {
      const failed = result.checks.filter(checkFailed);
      toast(
        failed.length === 0
          ? {
              tone: 'success',
              message: `${source.name}: ${result.checks.length}/${result.checks.length} kiểm tra đạt.`,
            }
          : { tone: 'error', message: `${source.name}: ${failed[0].title} không đạt.` },
      );
    },
    onError: (e, source) =>
      toast({ tone: 'error', message: `Không kiểm tra được ${source.name}. ${e.message}` }),
  });
  const setStatus = useV1Mutation(
    ({ source, status }: { source: SourceRow; status: 'active' | 'paused' }) =>
      patchSource(source.id, { status }),
    {
      invalidates: [['listSourceRows'], ['getSource']],
      onSuccess: (_, { source, status }) =>
        toast({
          tone: 'success',
          message: `${source.name}: ${status === 'paused' ? 'đã tạm dừng' : 'chạy lại'}.`,
        }),
      onError: (e) => toast({ tone: 'error', message: e.message }),
    },
  );
  const closeDone = (done: SourceRow[]) => {
    if (done.some((row) => row.id === openId)) setOpenId(null);
  };
  const archive = useBulkAction({
    act: (source: SourceRow) => patchSource(source.id, { status: 'archived' }),
    invalidates: [['listSourceRows'], ['railCounts']],
    verb: 'lưu trữ',
    noun: 'nguồn',
    name: (source) => source.name,
    confirm: (rows) => {
      const jobs = rows.reduce((total, source) => total + (source.running_jobs ?? 0), 0);
      return `Nguồn ngừng đọc và rời danh sách; khôi phục được ở mục “Đã lưu trữ”.${
        jobs > 0 ? ` ${jobs} job nạp của nguồn ngừng chạy.` : ''
      } ${KEPT}`;
    },
    onDone: closeDone,
  });
  const remove = useBulkAction({
    act: (source: SourceRow) => deleteSource(source.id),
    invalidates: [['listSourceRows'], ['railCounts']],
    verb: 'xoá',
    noun: 'nguồn',
    name: (source) => source.name,
    confirm: `Nguồn bị xoá hẳn, không khôi phục được. Job nạp của nguồn vẫn ngừng và xoá được ở màn Lượt nạp. ${KEPT}`,
    onDone: closeDone,
  });
  const restore = useBulkAction({
    act: (source: SourceRow) => patchSource(source.id, { status: 'draft' }),
    invalidates: [['listSourceRows'], ['getSource'], ['railCounts']],
    verb: 'khôi phục',
    noun: 'nguồn',
    name: (source) => source.name,
    doneHint: 'Nguồn về nháp; kiểm tra kết nối để dùng lại.',
  });

  const archivedActions = (source: SourceRow): MenuEntry[] => [
    { label: 'Mở trang nguồn', onSelect: () => navigate('data', 'SOURCE', source.id) },
    { label: 'Khôi phục', icon: 'refresh', onSelect: () => restore.run([source]) },
    { kind: 'separator' },
    { label: 'Xoá', danger: true, onSelect: () => remove.run([source]) },
  ];
  const rowActions = (source: SourceRow): MenuEntry[] => [
    { label: 'Mở trang nguồn', onSelect: () => navigate('data', 'SOURCE', source.id) },
    { label: 'Sửa thiết lập', onSelect: () => setEditing(source) },
    // The api takes a new choice only from a source that passed its test and is not paused.
    ...(source.connection_id && ['active', 'needs_fix'].includes(source.status)
      ? [
          {
            label: 'Chọn lại bảng và Data Space',
            icon: 'database' as const,
            onSelect: () =>
              navigate('data', 'CONNECT', source.connection_id!, { query: { nguon: source.id } }),
          },
        ]
      : []),
    { label: 'Kiểm tra kết nối', icon: 'refresh', onSelect: () => check.run(source) },
    ...(source.drift_id
      ? [
          {
            label: 'Duyệt thay đổi cấu trúc',
            icon: 'layers' as const,
            onSelect: () => navigate('data', 'DRIFT', source.drift_id!),
          },
        ]
      : []),
    // Only a running or paused source changes between the two; the api refuses the others.
    ...(source.status === 'paused'
      ? [{ label: 'Chạy lại', onSelect: () => setStatus.run({ source, status: 'active' }) }]
      : source.status === 'active'
        ? [{ label: 'Tạm dừng', onSelect: () => setStatus.run({ source, status: 'paused' }) }]
        : []),
    { kind: 'separator' },
    { label: 'Lưu trữ', danger: true, onSelect: () => archive.run([source]) },
  ];
  const open = items.find((source) => source.id === openId) ?? null;

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        kind="source"
        breadcrumb={['Dữ liệu', 'Nguồn dữ liệu']}
        title="Nguồn dữ liệu"
        description={
          !sources.data
            ? undefined
            : archiveShown
              ? items.length === 0
                ? 'Không có nguồn nào đã lưu trữ.'
                : `${items.length} nguồn đã lưu trữ: không đọc gì, khôi phục về nháp rồi kiểm tra lại.`
              : `${sourcesSummary(items)}, tài khoản chỉ đọc.`
        }
        actions={
          (archiveShown || archivedCount > 0) && (
            <Button kind="ghost" onClick={() => setArchiveShown((shown) => !shown)}>
              {archiveShown ? 'Nguồn đang dùng' : `Đã lưu trữ (${archivedCount})`}
            </Button>
          )
        }
      />
      {broken > 0 && (
        <div className="px-da-3xl pt-da-lg">
          <Notice
            tone="error"
            action={
              <Button
                kind="secondary"
                size="sm"
                onClick={() => view.toggleFacet('status', NEEDS_FIX)}
              >
                {brokenShown ? 'Xem mọi nguồn' : 'Chỉ xem nguồn cần sửa'}
              </Button>
            }
          >
            {broken} nguồn cần sửa: câu trả lời dùng bảng của các nguồn này có thể dùng dữ liệu cũ.
          </Notice>
        </div>
      )}
      {!archiveShown && (
        <Tabs
          label="Xem nguồn theo cách đọc"
          className="px-da-3xl"
          value={way}
          onChange={setWay}
          items={WAYS.map((w) => ({ ...w, count: waysCount(w.value) }))}
        />
      )}
      <ManagePage
        view={view}
        noun="nguồn"
        searchPlaceholder="Tìm nguồn, kết nối, máy chủ"
        toolbar={
          way === 'warehouse' && (
            <AppLink
              area="data"
              page="CONNECTIONS"
              className="text-[13px] underline underline-offset-2"
            >
              Quản lý {connectionName.size} kết nối
            </AppLink>
          )
        }
        rowKey={(s) => s.id}
        rowLabel={(s) => s.name}
        loading={sources.loading && !sources.data}
        error={
          sources.error && !sources.data ? (
            <Notice
              tone="error"
              action={
                <Button kind="secondary" size="sm" onClick={sources.reload}>
                  Thử lại
                </Button>
              }
            >
              Không tải được danh sách nguồn. {sources.error.message}
            </Notice>
          ) : undefined
        }
        empty={
          archiveShown ? (
            <div className="px-6 py-6">
              <EmptyState
                icon="trash"
                title="Không có nguồn nào trong lưu trữ"
                description="Nguồn đã lưu trữ hiện ở đây, để khôi phục hoặc xoá hẳn."
                action={
                  <Button kind="secondary" onClick={() => setArchiveShown(false)}>
                    Về nguồn đang dùng
                  </Button>
                }
              />
            </div>
          ) : (
            <div className="px-6 py-6">
              <EmptyState
                icon="database"
                title="Chưa có dữ liệu để hỏi"
                description="Thêm một nguồn: cơ sở dữ liệu qua kết nối, tệp CSV/Excel hoặc REST API."
                action={
                  <Button kind="primary" onClick={add}>
                    Thêm nguồn
                  </Button>
                }
              />
            </div>
          )
        }
        onCreate={add}
        createLabel="Thêm nguồn"
        onOpen={(source) => setOpenId(source.id)}
        openKey={openId}
        rowActions={archiveShown ? archivedActions : rowActions}
        bulkActions={(rows, clear) =>
          archiveShown ? (
            <>
              <Button size="sm" kind="ghost" onClick={() => restore.run(rows, clear)}>
                Khôi phục
              </Button>
              <Button size="sm" kind="ghost" onClick={() => remove.run(rows, clear)}>
                Xoá
              </Button>
            </>
          ) : (
            <>
              <Button
                size="sm"
                kind="ghost"
                onClick={() => {
                  rows.forEach((row) => check.run(row));
                  clear();
                }}
              >
                Kiểm tra kết nối
              </Button>
              <Button size="sm" kind="ghost" onClick={() => archive.run(rows, clear)}>
                Lưu trữ
              </Button>
            </>
          )
        }
        columns={[
          {
            id: 'name',
            header: 'Nguồn',
            className: 'max-w-[360px]',
            cell: (s) => (
              <div className="flex min-w-0 flex-col gap-1" title={s.endpoint}>
                <span className="font-medium">{s.name}</span>
                <span className="flex min-w-0 items-center gap-1.5 text-[12px] text-muted-foreground">
                  <ConnectorIcon code={s.connector} size={24} />
                  <span className="whitespace-nowrap">{s.connector_label} ·</span>
                  {via(s) ? (
                    <AppLink
                      area="data"
                      page="CONNECTIONS"
                      id={s.connection_id!}
                      className="truncate underline-offset-2 hover:underline"
                    >
                      qua kết nối {via(s)}
                    </AppLink>
                  ) : (
                    <span className="truncate font-mono">{s.endpoint}</span>
                  )}
                </span>
              </div>
            ),
          },
          {
            header: 'Cách đọc',
            className: 'whitespace-nowrap',
            cell: (s) => (
              <div className="flex flex-col">
                <span>{modeLabel(s)}</span>
                <span className="text-[12px] text-muted-foreground">{freshnessText(s)}</span>
              </div>
            ),
          },
          { header: 'Data Space', cell: (s) => dataSpacesText(s) },
          {
            id: 'status',
            header: 'Trạng thái',
            className: 'max-w-[280px]',
            cell: (s) => {
              const { state, reason } = splitStatus(s.status_label);
              return (
                <div className="flex min-w-0 flex-col items-start gap-1" title={reason}>
                  <StatusChip tone={sourceTone(s)}>{state}</StatusChip>
                  {reason && (
                    <span className="line-clamp-2 text-[12px] text-muted-foreground">{reason}</span>
                  )}
                </div>
              );
            },
          },
        ]}
        detail={
          open && (
            <SourceInspector
              source={open}
              onCheck={() => check.run(open)}
              checking={check.pending}
              onClose={() => setOpenId(null)}
            />
          )
        }
      />
      {editing && <SourceEditDialog source={editing} onClose={() => setEditing(null)} />}
      {archive.dialog}
      {remove.dialog}
    </div>
  );
}

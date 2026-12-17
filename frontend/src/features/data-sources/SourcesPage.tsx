import { useMemo, useRef, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { LinkButton } from '../../components/shell/AppLink';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { Dialog } from '../../design-system/Dialog';
import { EmptyState } from '../../design-system/EmptyState';
import { ManagePage } from '../../design-system/ManagePage';
import type { MenuEntry } from '../../design-system/Menu';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import {
  checkFailed,
  deleteSource,
  listConnectors,
  listSourceRows,
  patchSource,
  testSource,
  type SourceRow,
} from '../../lib/v1/sources';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { ConnectorIcon } from './ConnectorPicker';
import { DataDoors } from './DataDoors';
import { SourceEditDialog } from './SourceEditDialog';
import { SourceInspector } from './SourceInspector';
import { offerable } from './sourceDoors';
import {
  dataSpacesText,
  freshnessText,
  readMode,
  sourceTone,
  sourcesSummary,
} from './sourceFormat';

const STATE_OF_TONE: Record<ReturnType<typeof sourceTone>, string> = {
  success: 'Hoạt động',
  info: 'Đang kiểm tra',
  warning: 'Chờ duyệt cấu trúc',
  error: 'Cần sửa',
  idle: 'Tạm dừng hoặc nháp',
};

/** Nguồn dữ liệu, pattern A: facets, the table, and the selected source's panel beside it. */
export default function SourcesPage() {
  const { navigate } = useAppState();
  const toast = useToast();
  const sources = useV1(['listSourceRows'], listSourceRows);
  const connectors = useV1(['listConnectors'], listConnectors);
  const [openId, setOpenId] = useState<string | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [editing, setEditing] = useState<SourceRow | null>(null);
  const [archiving, setArchiving] = useState<SourceRow[]>([]);
  const [deleting, setDeleting] = useState<SourceRow[]>([]);
  // The archive is its own list: an archived source reads nothing and is only restored.
  const [archiveShown, setArchiveShown] = useState(false);

  const all = sources.data?.items ?? [];
  const archivedCount = all.filter((s) => s.status === 'archived').length;
  const items = useMemo(
    () => (sources.data?.items ?? []).filter((s) => (s.status === 'archived') === archiveShown),
    [sources.data, archiveShown],
  );
  const doors = (connectors.data?.items ?? []).filter(offerable);
  const openDoor = (target: { page: string; id?: string }) => {
    setAddOpen(false);
    navigate('data', target.page, target.id);
  };
  const view = useTableView(items, {
    search: (s) => `${s.name} ${s.endpoint} ${s.connector_label} ${s.connector}`,
    filters: [
      { id: 'connector', label: 'Loại kết nối', value: (s) => s.connector_label },
      { id: 'mode', label: 'Cách đọc', value: readMode },
      { id: 'status', label: 'Trạng thái', value: (s) => STATE_OF_TONE[sourceTone(s)] },
    ],
    sorts: [
      { id: 'name', value: (s) => s.name },
      { id: 'connector', value: (s) => s.connector_label },
      { id: 'status', value: (s) => s.status_label },
    ],
    url: true,
  });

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
  // Each source on its own: one refusal does not hide which ones were archived.
  const archive = useV1Mutation(
    (rows: SourceRow[]) =>
      Promise.allSettled(rows.map((source) => patchSource(source.id, { status: 'archived' }))),
    {
      invalidates: [['listSourceRows']],
      onSuccess: (results, rows) => {
        const failed = rows.filter((_, index) => results[index].status === 'rejected');
        const done = rows.length - failed.length;
        if (rows.some((row) => row.id === openId && !failed.includes(row))) setOpenId(null);
        clearSelection.current?.();
        if (failed.length === 0) {
          setArchiving([]);
          toast({ tone: 'success', message: `Đã lưu trữ ${done} nguồn.` });
          return;
        }
        // What is left to archive stays in the dialog with its reason, to retry or cancel.
        setArchiving(failed);
        const reason = (results.find((r) => r.status === 'rejected') as PromiseRejectedResult)
          .reason as Error;
        toast({
          tone: 'error',
          message: `Đã lưu trữ ${done}/${rows.length} nguồn. Chưa được: ${failed
            .map((row) => row.name)
            .join(', ')}. ${reason.message}`,
        });
      },
    },
  );
  const clearSelection = useRef<(() => void) | null>(null);
  const restore = useV1Mutation(
    (rows: SourceRow[]) =>
      Promise.all(rows.map((source) => patchSource(source.id, { status: 'draft' }))),
    {
      invalidates: [['listSourceRows'], ['getSource']],
      onSuccess: (_, rows) => {
        clearSelection.current?.();
        toast({
          tone: 'success',
          message: `Đã khôi phục ${rows.length === 1 ? rows[0].name : `${rows.length} nguồn`} về nháp. Kiểm tra kết nối để dùng lại.`,
        });
      },
      onError: (e) => toast({ tone: 'error', message: e.message }),
    },
  );

  const remove = useV1Mutation(
    (rows: SourceRow[]) => Promise.all(rows.map((source) => deleteSource(source.id))),
    {
      invalidates: [['listSourceRows']],
      onSuccess: (_, rows) => {
        clearSelection.current?.();
        setDeleting([]);
        toast({
          tone: 'success',
          message: `Đã xoá ${rows.length === 1 ? rows[0].name : `${rows.length} nguồn`}.`,
        });
      },
    },
  );
  const archivedActions = (source: SourceRow): MenuEntry[] => [
    { label: 'Mở trang nguồn', onSelect: () => navigate('data', 'SOURCE', source.id) },
    { label: 'Khôi phục', icon: 'refresh', onSelect: () => restore.run([source]) },
    { kind: 'separator' },
    { label: 'Xoá', danger: true, onSelect: () => setDeleting([source]) },
  ];
  const rowActions = (source: SourceRow): MenuEntry[] => [
    { label: 'Mở trang nguồn', onSelect: () => navigate('data', 'SOURCE', source.id) },
    { label: 'Sửa thiết lập', onSelect: () => setEditing(source) },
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
    { label: 'Lưu trữ', danger: true, onSelect: () => setArchiving([source]) },
  ];
  const open = items.find((source) => source.id === openId) ?? null;

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        kind="source"
        breadcrumb={['Dữ liệu', 'Nguồn']}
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
          <>
            {(archiveShown || archivedCount > 0) && (
              <Button kind="ghost" onClick={() => setArchiveShown((shown) => !shown)}>
                {archiveShown ? 'Nguồn đang dùng' : `Đã lưu trữ (${archivedCount})`}
              </Button>
            )}
            <LinkButton area="data" page="UPLOAD" kind="ghost">
              Tải tệp
            </LinkButton>
          </>
        }
      />
      <ManagePage
        view={view}
        noun="nguồn"
        searchPlaceholder="Tìm tên nguồn, máy chủ hoặc loại kết nối"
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
            <div className="flex flex-col gap-4 px-6 py-6">
              <EmptyState
                icon="database"
                title="Chưa có dữ liệu để hỏi"
                description="Gắn kho đang trả lời thương phẩm, hoặc đăng ký gói Excel tháng."
              />
              <DataDoors connectors={doors} onOpen={openDoor} />
            </div>
          )
        }
        onCreate={() => setAddOpen(true)}
        createLabel="Kết nối nguồn"
        onOpen={(source) => setOpenId(source.id)}
        openKey={openId}
        rowActions={archiveShown ? archivedActions : rowActions}
        bulkActions={(rows, clear) =>
          archiveShown ? (
            <>
              <Button
                size="sm"
                kind="ghost"
                onClick={() => {
                  clearSelection.current = clear;
                  restore.run(rows);
                }}
              >
                Khôi phục
              </Button>
              <Button
                size="sm"
                kind="ghost"
                onClick={() => {
                  clearSelection.current = clear;
                  setDeleting(rows);
                }}
              >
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
              <Button
                size="sm"
                kind="ghost"
                onClick={() => {
                  clearSelection.current = clear;
                  setArchiving(rows);
                }}
              >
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
              <div className="flex min-w-0 flex-col" title={s.endpoint}>
                <span className="font-medium">{s.name}</span>
                <span className="truncate font-mono text-[12px] text-muted-foreground">
                  {s.endpoint}
                </span>
              </div>
            ),
          },
          {
            id: 'connector',
            header: 'Loại kết nối',
            cell: (s) => (
              <span className="inline-flex items-center gap-2">
                <ConnectorIcon code={s.connector} size={24} />
                {s.connector_label}
              </span>
            ),
          },
          {
            header: 'Cách đọc',
            className: 'whitespace-nowrap',
            cell: (s) => (
              <div className="flex flex-col">
                <span>
                  {readMode(s)}
                  {s.mode !== 'federated' && s.refresh_text ? `, ${s.refresh_text}` : ''}
                </span>
                <span className="text-[12px] text-muted-foreground">{freshnessText(s)}</span>
              </div>
            ),
          },
          { header: 'Data Space', cell: (s) => dataSpacesText(s) },
          {
            id: 'status',
            header: 'Trạng thái',
            cell: (s) => <StatusChip tone={sourceTone(s)}>{s.status_label}</StatusChip>,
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
      <Dialog
        open={addOpen}
        title="Kết nối nguồn"
        description="Chọn cách đọc. Chỉ những cách sản phẩm đọc được."
        size="md"
        onClose={() => setAddOpen(false)}
      >
        <DataDoors connectors={doors} onOpen={openDoor} />
      </Dialog>
      {editing && <SourceEditDialog source={editing} onClose={() => setEditing(null)} />}
      <ConfirmDialog
        open={archiving.length > 0}
        title={
          archiving.length === 1
            ? `Lưu trữ ${archiving[0]?.name}?`
            : `Lưu trữ ${archiving.length} nguồn?`
        }
        confirmLabel="Lưu trữ"
        loading={archive.pending}
        error={archive.error?.message}
        onConfirm={() => archive.run(archiving)}
        onCancel={() => setArchiving([])}
      >
        Nguồn ngừng đọc và rời danh sách; khôi phục được ở mục “Đã lưu trữ”. Dữ liệu đã nạp vẫn
        thuộc Data Space và vẫn dùng để trả lời.
      </ConfirmDialog>
      <ConfirmDialog
        open={deleting.length > 0}
        title={
          deleting.length === 1 ? `Xoá ${deleting[0]?.name}?` : `Xoá ${deleting.length} nguồn?`
        }
        confirmLabel="Xoá"
        loading={remove.pending}
        error={remove.error?.message}
        onConfirm={() => remove.run(deleting)}
        onCancel={() => setDeleting([])}
      >
        Kết nối tới nguồn bị xoá hẳn, không khôi phục được. Dữ liệu đã nạp vẫn thuộc Data Space và
        vẫn dùng để trả lời; câu trả lời cũ và lịch sử giữ nguyên.
      </ConfirmDialog>
    </div>
  );
}

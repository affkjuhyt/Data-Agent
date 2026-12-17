import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { ManagePage } from '../../design-system/ManagePage';
import type { MenuEntry } from '../../design-system/Menu';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { formatDate } from '../../lib/formatVN';
import { listKnowledgePages, type KnowledgePageSummary } from '../../lib/v1/knowledge';
import { useV1 } from '../../lib/v1/useV1';
import { KnowledgeEditorDialog } from './KnowledgeEditorDialog';
import { KIND_LABEL, PAGE_STATUS } from './knowledgeLabels';
import { RetirePageDialog } from './RetirePageDialog';

/** Every knowledge page of the Data Space (pattern A); a row opens its reader, KNOWLEDGE/:id. */
export function KnowledgeLibraryPage() {
  const { navigate } = useAppState();
  const toast = useToast();
  const canWrite = useCapabilities().has('steward');
  const pages = useV1(['listKnowledgePages'], listKnowledgePages);
  const [dialog, setDialog] = useState<
    { kind: 'create' } | { kind: 'edit' | 'retire'; page: KnowledgePageSummary } | null
  >(null);
  const view = useTableView(pages.data?.items ?? [], {
    search: (p) => `${p.title} ${p.index_summary}`,
    filters: [
      { id: 'kind', label: 'Loại trang', value: (p) => KIND_LABEL[p.kind] },
      { id: 'status', label: 'Trạng thái', value: (p) => PAGE_STATUS[p.status].label },
    ],
    sorts: [
      { id: 'title', value: (p) => p.title },
      { id: 'status', value: (p) => PAGE_STATUS[p.status].label },
      { id: 'version', value: (p) => p.latest_version },
      { id: 'updated', value: (p) => p.updated_at },
    ],
    url: true,
  });

  const rowActions = (p: KnowledgePageSummary): MenuEntry[] => [
    { label: 'Mở trang', onSelect: () => navigate('data', 'KNOWLEDGE', p.id) },
    ...(canWrite && p.status !== 'retired'
      ? ([
          { label: 'Sửa trang', onSelect: () => setDialog({ kind: 'edit', page: p }) },
          { kind: 'separator' },
          {
            label: 'Ngừng trang',
            danger: true,
            onSelect: () => setDialog({ kind: 'retire', page: p }),
          },
        ] satisfies MenuEntry[])
      : []),
  ];

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Trang tri thức']}
        title="Trang tri thức"
        description="Hiểu biết đã kiểm về chỉ số, thực thể, nguồn và chủ đề. Agent đọc trang đã chứng nhận trước khi truy vấn."
      />
      <ManagePage
        view={view}
        noun="trang"
        searchPlaceholder="Tìm tên trang hoặc dòng mục lục"
        rowKey={(p) => p.id}
        rowLabel={(p) => p.title}
        loading={pages.loading && !pages.data}
        error={
          pages.error && !pages.data ? (
            <Notice
              tone="error"
              action={
                <Button kind="secondary" size="sm" onClick={pages.reload}>
                  Thử lại
                </Button>
              }
            >
              Không tải được trang tri thức. {pages.error.message}
            </Notice>
          ) : undefined
        }
        empty={
          <EmptyState
            icon="file"
            title="Chưa có trang tri thức"
            description="Một trang gom hiểu biết về một chỉ số, thực thể, nguồn hoặc chủ đề, kèm nguồn của từng khẳng định."
            action={
              canWrite ? (
                <Button kind="primary" onClick={() => setDialog({ kind: 'create' })}>
                  Tạo trang
                </Button>
              ) : undefined
            }
          />
        }
        onCreate={canWrite ? () => setDialog({ kind: 'create' }) : undefined}
        createLabel="Tạo trang"
        onOpen={(p) => navigate('data', 'KNOWLEDGE', p.id)}
        rowActions={rowActions}
        columns={[
          {
            id: 'title',
            header: 'Trang',
            cell: (p) => (
              <div className="flex min-w-0 flex-col">
                <span className="truncate font-medium">{p.title}</span>
                {p.index_summary && (
                  <span className="truncate text-[12px] text-muted-foreground">
                    {p.index_summary}
                  </span>
                )}
              </div>
            ),
          },
          { header: 'Loại', cell: (p) => KIND_LABEL[p.kind] },
          {
            id: 'status',
            header: 'Trạng thái',
            cell: (p) => {
              const status = PAGE_STATUS[p.status];
              return status.tone ? (
                <StatusChip tone={status.tone}>{status.label}</StatusChip>
              ) : (
                <span className="whitespace-nowrap">{status.label}</span>
              );
            },
          },
          {
            id: 'version',
            header: 'Phiên bản',
            cell: (p) => (
              <span className="tabular-nums">
                {p.latest_version ? `v${p.latest_version}` : '—'}
              </span>
            ),
          },
          {
            id: 'updated',
            header: 'Cập nhật',
            cell: (p) => <span className="tabular-nums">{formatDate(p.updated_at)}</span>,
          },
        ]}
      />
      {(dialog?.kind === 'create' || dialog?.kind === 'edit') && (
        <KnowledgeEditorDialog
          page={dialog.kind === 'edit' ? dialog.page : undefined}
          onClose={() => setDialog(null)}
          onSaved={({ pageId, submitted }) => {
            toast({
              tone: 'success',
              message: submitted
                ? 'Đã lưu và gửi duyệt. Người sở hữu trang duyệt ở Cần bạn.'
                : 'Đã lưu bản nháp.',
            });
            if (dialog.kind === 'create') navigate('data', 'KNOWLEDGE', pageId);
          }}
        />
      )}
      <RetirePageDialog
        page={dialog?.kind === 'retire' ? dialog.page : null}
        onClose={() => setDialog(null)}
        onRetired={(title) => toast({ tone: 'success', message: `Đã ngừng trang ${title}.` })}
      />
    </div>
  );
}

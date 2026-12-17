import { useMemo, useRef, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { LinkButton } from '../../components/shell/AppLink';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { DetailPanel } from '../../design-system/DetailPanel';
import { EmptyState } from '../../design-system/EmptyState';
import { ManagePage } from '../../design-system/ManagePage';
import { Menu, type MenuEntry } from '../../design-system/Menu';
import { Notice } from '../../design-system/Notice';
import { RunStep } from '../../design-system/RunStep';
import { StatusChip } from '../../design-system/StatusChip';
import { useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { formatDate, formatNumber, formatPercent } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import { getDocumentView } from '../../lib/v1/documents';
import {
  getCollectionView,
  listLibraryCollections,
  listLibraryDocuments,
  MEDIA_LABEL,
  PII_LABEL,
  removeDocument,
  updateCollection,
  type CollectionView,
  type LibraryDocument,
  type MediaKind,
  type PiiPolicy,
} from '../../lib/v1/library';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { CollectionDialog } from './CollectionDialog';
import { DocumentEditDialog } from './DocumentEditDialog';
import { KeyValue } from './parts';
import { sizeText, UploadDocumentsDialog } from './UploadDocumentsDialog';

const VALIDITY_FACET = {
  current: 'Còn hiệu lực',
  future: 'Chưa có hiệu lực',
  ended: 'Hết hiệu lực',
};

/*
 * Thư viện tài liệu, pattern A with the collections as the first column: every document of the
 * Data Space, or of the collection in the route (COLLECTION/:id). A row opens its panel; "Mở"
 * goes to the viewer (pattern G), where pages are read and edited.
 */
export default function DocumentsPage() {
  const { navigate, routeId } = useAppState();
  const toast = useToast();
  // Collections need admin_data (the api's 403 otherwise); documents are anyone's who reads them.
  const canAdmin = useCapabilities().has('admin_data');
  const documents = useV1(['listLibraryDocuments'], listLibraryDocuments);
  const collections = useV1(['listLibraryCollections'], listLibraryCollections);
  const [openId, setOpenId] = useState<string | null>(null);
  const [dialog, setDialog] = useState<
    | { kind: 'upload' | 'create-collection' }
    | { kind: 'edit-collection' | 'archive-collection'; collection: CollectionView }
    | { kind: 'edit-document'; document: LibraryDocument }
    | null
  >(null);
  const [removing, setRemoving] = useState<LibraryDocument[]>([]);
  const clearSelection = useRef<(() => void) | null>(null);

  const allCollections = collections.data ?? [];
  const collection = allCollections.find((c) => c.id === routeId) ?? null;
  const collectionName = useMemo(
    () => new Map(allCollections.map((c) => [c.id, c.name])),
    [allCollections],
  );
  const all = documents.data?.items ?? [];
  const rows = useMemo(
    () => (collection ? all.filter((d) => d.collection_id === collection.id) : all),
    [all, collection],
  );
  const view = useTableView(rows, {
    search: (d) => `${d.title} ${d.file_name} ${d.doc_no ?? ''}`,
    filters: [
      { id: 'status', label: 'Trạng thái', value: (d) => d.status.text },
      { id: 'media', label: 'Loại tệp', value: (d) => d.media_label },
      {
        id: 'validity',
        label: 'Hiệu lực',
        value: (d) => (d.validity ? VALIDITY_FACET[d.validity.value] : 'Không ghi'),
      },
    ],
    sorts: [
      { id: 'title', value: (d) => d.title },
      { id: 'status', value: (d) => d.status.text },
      { id: 'validity', value: (d) => d.effective_from },
      { id: 'updated', value: (d) => d.updated_at },
    ],
    url: true,
  });

  const remove = useV1Mutation(
    (docs: LibraryDocument[]) => Promise.allSettled(docs.map((d) => removeDocument(d.id))),
    {
      invalidates: [['listLibraryDocuments']],
      onSuccess: (results, docs) => {
        const failed = docs.filter((_, index) => results[index].status === 'rejected');
        if (docs.some((d) => d.id === openId && !failed.includes(d))) setOpenId(null);
        clearSelection.current?.();
        setRemoving(failed);
        const done = docs.length - failed.length;
        if (failed.length === 0) {
          toast({ tone: 'success', message: `Đã xoá ${formatNumber(done)} tài liệu.` });
          return;
        }
        const reason = (results.find((r) => r.status === 'rejected') as PromiseRejectedResult)
          .reason as Error;
        toast({
          tone: 'error',
          message: `Đã xoá ${done}/${docs.length} tài liệu. Chưa được: ${failed
            .map((d) => d.title)
            .join(', ')}. ${reason.message}`,
        });
      },
    },
  );
  const setStatus = useV1Mutation(
    // Read first: the PATCH then carries this read's ETag, not one taken at write time.
    async ({ target, status }: { target: CollectionView; status: 'active' | 'archived' }) => {
      await getCollectionView(target.id);
      return updateCollection(target.id, { status });
    },
    {
      invalidates: [['listLibraryCollections'], ['getCollectionView']],
      onSuccess: (saved) => {
        setDialog(null);
        toast({
          tone: 'success',
          message: `${saved.name}: ${saved.status === 'archived' ? 'đã lưu trữ' : 'mở lại'}.`,
        });
      },
      onError: (e, { target }) =>
        toast({ tone: 'error', message: `Không đổi được ${target.name}. ${e.message}` }),
    },
  );

  const rowActions = (d: LibraryDocument): MenuEntry[] => [
    { label: 'Mở tài liệu', onSelect: () => navigate('data', 'DOCUMENT', d.id) },
    { label: 'Sửa thông tin', onSelect: () => setDialog({ kind: 'edit-document', document: d }) },
    { kind: 'separator' },
    { label: 'Xoá', danger: true, onSelect: () => setRemoving([d]) },
  ];
  const open = rows.find((d) => d.id === openId) ?? null;
  const loading =
    (documents.loading && !documents.data) || (collections.loading && !collections.data);
  const failure = documents.error ?? collections.error;

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        kind="document"
        breadcrumb={collection ? ['Dữ liệu', 'Tài liệu', collection.name] : ['Dữ liệu', 'Tài liệu']}
        title={collection?.name ?? 'Thư viện tài liệu'}
        description={
          collection
            ? collectionText(collection)
            : 'Văn bản agent đọc, trích và trả lời từ đó. Bảng số liệu vào Tải tệp.'
        }
        actions={
          <>
            {collection && canAdmin && (
              <Menu
                label={`Thao tác với ${collection.name}`}
                items={[
                  {
                    label: 'Sửa bộ sưu tập',
                    onSelect: () => setDialog({ kind: 'edit-collection', collection }),
                  },
                  collection.status === 'archived'
                    ? {
                        label: 'Mở lại',
                        onSelect: () => setStatus.run({ target: collection, status: 'active' }),
                      }
                    : {
                        label: 'Lưu trữ',
                        danger: true,
                        onSelect: () => setDialog({ kind: 'archive-collection', collection }),
                      },
                ]}
              />
            )}
            {!collection && canAdmin && (
              <Button kind="ghost" onClick={() => setDialog({ kind: 'create-collection' })}>
                Tạo bộ sưu tập
              </Button>
            )}
          </>
        }
      />
      <ManagePage
        view={view}
        noun="tài liệu"
        searchPlaceholder="Tìm tiêu đề, tên tệp hoặc số hiệu"
        rowKey={(d) => d.id}
        rowLabel={(d) => d.title}
        loading={loading}
        error={
          failure && !(documents.data && collections.data) ? (
            <Notice
              tone="error"
              action={
                <Button
                  kind="secondary"
                  size="sm"
                  onClick={() => {
                    documents.reload();
                    collections.reload();
                  }}
                >
                  Thử lại
                </Button>
              }
            >
              Không tải được thư viện. {failure.message}
            </Notice>
          ) : undefined
        }
        empty={
          allCollections.length === 0 ? (
            <EmptyState
              icon="folder"
              title="Chưa có bộ sưu tập"
              description="Tài liệu nằm trong một bộ sưu tập theo mục đích. Tạo bộ đầu tiên rồi nạp tệp."
              action={
                canAdmin ? (
                  <Button kind="primary" onClick={() => setDialog({ kind: 'create-collection' })}>
                    Tạo bộ sưu tập
                  </Button>
                ) : undefined
              }
            />
          ) : undefined
        }
        facetsTop={
          <CollectionNav
            collections={allCollections}
            documents={all}
            selected={collection?.id ?? null}
            onSelect={(id) => {
              // Another collection starts unfiltered: its facets differ from this one's.
              view.clearFacets();
              view.setQuery('');
              setOpenId(null);
              if (id) navigate('data', 'COLLECTION', id);
              else navigate('data', 'COLLECTIONS');
            }}
          />
        }
        onCreate={
          collection?.status === 'archived' ? undefined : () => setDialog({ kind: 'upload' })
        }
        createLabel="Nạp tài liệu"
        onOpen={(d) => setOpenId(d.id)}
        openKey={openId}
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
            id: 'title',
            header: 'Tài liệu',
            cell: (d) => (
              <div className="flex min-w-0 flex-col">
                <span className="truncate font-medium">{d.title}</span>
                <span className="truncate text-[12px] text-muted-foreground">
                  {[d.doc_no, d.file_name !== d.title ? d.file_name : null, d.media_label]
                    .filter(Boolean)
                    .join(', ')}
                </span>
              </div>
            ),
          },
          ...(collection
            ? []
            : [
                {
                  header: 'Bộ sưu tập',
                  cell: (d: LibraryDocument) => (
                    <span className="block max-w-[180px] truncate whitespace-nowrap">
                      {collectionName.get(d.collection_id) ?? '—'}
                    </span>
                  ),
                },
              ]),
          {
            id: 'status',
            header: 'Trạng thái',
            cell: (d) => (
              <span className="inline-flex items-center gap-2 whitespace-nowrap">
                <StatusChip tone={d.status.tone}>{d.status.text}</StatusChip>
                {d.running && (
                  <span
                    role="progressbar"
                    aria-label={`Tiến độ ${d.title}`}
                    aria-valuetext={`${d.running.step}, ${formatPercent(d.running.share, 0)}`}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={Math.round(d.running.share * 100)}
                    title={d.running.step}
                    className="text-[12px] text-muted-foreground tabular-nums"
                  >
                    {formatPercent(d.running.share, 0)}
                  </span>
                )}
              </span>
            ),
          },
          {
            id: 'validity',
            header: 'Hiệu lực',
            // Only what is not in force now is marked; the rest is plain text.
            cell: (d) =>
              !d.validity ? (
                <span className="text-muted-foreground">—</span>
              ) : d.validity.value === 'current' ? (
                <span className="whitespace-nowrap">{d.validity.text}</span>
              ) : (
                <StatusChip tone={d.validity.tone}>{d.validity.text}</StatusChip>
              ),
          },
          {
            id: 'updated',
            header: 'Cập nhật',
            cell: (d) => <span className="tabular-nums">{formatDate(d.updated_at)}</span>,
          },
        ]}
        detail={
          open && (
            <DocumentInspector
              document={open}
              collectionName={collectionName.get(open.collection_id) ?? null}
              onEdit={() => setDialog({ kind: 'edit-document', document: open })}
              onClose={() => setOpenId(null)}
            />
          )
        }
      />
      {dialog?.kind === 'upload' && (
        <UploadDocumentsDialog
          collections={allCollections}
          collectionId={collection?.id}
          onClose={() => setDialog(null)}
          onUploaded={({ accepted, skipped }) => {
            setDialog(null);
            toast({
              tone: 'success',
              message: `Đã nhận ${formatNumber(accepted)} tệp${skipped ? `, bỏ qua ${formatNumber(skipped)} tệp đã có` : ''}. Agent Tài liệu đang xử lý.`,
            });
          }}
        />
      )}
      {(dialog?.kind === 'create-collection' || dialog?.kind === 'edit-collection') && (
        <CollectionDialog
          collection={dialog.kind === 'edit-collection' ? dialog.collection : undefined}
          holdsDocuments={
            dialog.kind === 'edit-collection' &&
            all.some((d) => d.collection_id === dialog.collection.id)
          }
          onClose={() => setDialog(null)}
          onSaved={(saved) => {
            toast({ tone: 'success', message: `Đã lưu bộ sưu tập ${saved.name}.` });
            if (dialog.kind === 'create-collection') navigate('data', 'COLLECTION', saved.id);
          }}
        />
      )}
      {dialog?.kind === 'edit-document' && (
        <DocumentEditDialog document={dialog.document} onClose={() => setDialog(null)} />
      )}
      <ConfirmDialog
        open={dialog?.kind === 'archive-collection'}
        title={`Lưu trữ ${dialog?.kind === 'archive-collection' ? dialog.collection.name : ''}?`}
        confirmLabel="Lưu trữ"
        loading={setStatus.pending}
        onConfirm={() =>
          dialog?.kind === 'archive-collection' &&
          setStatus.run({ target: dialog.collection, status: 'archived' })
        }
        onCancel={() => setDialog(null)}
      >
        Bộ sưu tập ngừng nhận tệp mới. Tài liệu đã có vẫn đọc và tìm được; mở lại bất cứ lúc nào.
      </ConfirmDialog>
      <ConfirmDialog
        open={removing.length > 0}
        title={
          removing.length === 1 ? `Xoá ${removing[0]?.title}?` : `Xoá ${removing.length} tài liệu?`
        }
        confirmLabel="Xoá"
        loading={remove.pending}
        onConfirm={() => remove.run(removing)}
        onCancel={() => setRemoving([])}
      >
        Tài liệu rời thư viện và không còn được tìm hay trích dẫn. Tệp gốc vẫn được giữ theo thời
        hạn lưu của bộ sưu tập.
      </ConfirmDialog>
    </div>
  );
}

function collectionText(c: CollectionView): string {
  const kinds = c.media_kinds.length
    ? c.media_kinds.map((k) => MEDIA_LABEL[k as MediaKind] ?? k).join(', ')
    : 'mọi loại tệp';
  const kept = c.retention_days
    ? `giữ ${formatNumber(c.retention_days)} ngày`
    : 'giữ không thời hạn';
  const archived = c.status === 'archived' ? 'Đã lưu trữ. ' : '';
  return `${archived}${c.purpose}. ${kinds}; ${PII_LABEL[c.pii_policy as PiiPolicy]?.toLowerCase() ?? c.pii_policy}; ${kept}.`;
}

function CollectionNav({
  collections,
  documents,
  selected,
  onSelect,
}: {
  collections: CollectionView[];
  documents: LibraryDocument[];
  selected: string | null;
  onSelect: (id: string | null) => void;
}) {
  const counts = new Map<string, number>();
  for (const d of documents) counts.set(d.collection_id, (counts.get(d.collection_id) ?? 0) + 1);
  const ordered = [...collections].sort(
    (a, b) =>
      Number(a.status === 'archived') - Number(b.status === 'archived') ||
      a.name.localeCompare(b.name, 'vi'),
  );
  const item = (id: string | null, name: string, count: number, archived = false) => (
    <li key={id ?? 'all'}>
      <button
        type="button"
        aria-current={selected === id ? 'page' : undefined}
        onClick={() => onSelect(id)}
        className={cn(
          'flex h-8 w-full items-center gap-2 rounded-md px-2 text-left text-[13px] hover:bg-accent',
          selected === id ? 'bg-accent font-medium text-foreground' : 'text-foreground',
          archived && 'text-muted-foreground',
        )}
      >
        <span className="min-w-0 flex-1 truncate">{name}</span>
        {archived && <span className="text-[12px]">lưu trữ</span>}
        <span className="text-[12px] text-muted-foreground tabular-nums">
          {formatNumber(count)}
        </span>
      </button>
    </li>
  );
  return (
    <nav aria-label="Bộ sưu tập" className="flex flex-col gap-1 border-b border-border pb-4">
      <h2 className="px-2 pb-1 text-[14px] font-semibold">Bộ sưu tập</h2>
      <ul className="flex flex-col">
        {item(null, 'Tất cả tài liệu', documents.length)}
        {ordered.map((c) => item(c.id, c.name, counts.get(c.id) ?? 0, c.status === 'archived'))}
      </ul>
    </nav>
  );
}

function DocumentInspector({
  document,
  collectionName,
  onEdit,
  onClose,
}: {
  document: LibraryDocument;
  collectionName: string | null;
  onEdit: () => void;
  onClose: () => void;
}) {
  const view = useV1(['getDocumentView', document.id], () => getDocumentView(document.id));
  return (
    <DetailPanel
      label="Chi tiết tài liệu"
      title={document.title}
      onClose={onClose}
      actions={
        <Button size="sm" kind="ghost" onClick={onEdit}>
          Sửa
        </Button>
      }
    >
      <div className="flex flex-col gap-5 overflow-y-auto p-4">
        <LinkButton area="data" page="DOCUMENT" id={document.id} kind="secondary">
          Mở tài liệu
        </LinkButton>
        <section className="flex flex-col gap-1.5">
          <KeyValue label="Bộ sưu tập">{collectionName ?? '—'}</KeyValue>
          <KeyValue label="Số hiệu">{document.doc_no ?? '—'}</KeyValue>
          <KeyValue label="Ban hành">
            {document.issued_on ? formatDate(document.issued_on) : '—'}
          </KeyValue>
          <KeyValue label="Hiệu lực">{document.validity?.text ?? 'Không ghi'}</KeyValue>
          <KeyValue label="Tệp">
            {`${document.media_label}, ${sizeText(document.size_bytes)}${
              document.page_count ? `, ${formatNumber(document.page_count)} trang` : ''
            }`}
          </KeyValue>
        </section>
        {document.error && <Notice tone="error">{document.error}</Notice>}
        <AsyncRegion state={view} what="tiến trình xử lý" skeletonRows={4}>
          {(doc) => (
            <>
              <section className="flex flex-col gap-1">
                <h3 className="text-[13px] font-semibold">Agent Tài liệu đã xử lý</h3>
                {doc.processing.map((step) => (
                  <RunStep
                    key={step.title}
                    state={step.state}
                    title={step.title}
                    detail={step.detail}
                    duration={step.duration ?? undefined}
                  />
                ))}
              </section>
              {doc.excerpt && (
                <blockquote className="flex flex-col gap-1 border-l-2 border-border-strong pl-3">
                  <span className="text-[12px] text-muted-foreground">{doc.excerpt.label}</span>
                  <span className="text-[13px]">{doc.excerpt.text}</span>
                </blockquote>
              )}
            </>
          )}
        </AsyncRegion>
      </div>
    </DetailPanel>
  );
}

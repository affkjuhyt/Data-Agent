import { useEffect, useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Icon } from '../../design-system/Icon';
import { Input } from '../../design-system/Input';
import { RunStep } from '../../design-system/RunStep';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { formatNumber, formatPercent } from '../../lib/formatVN';
import { folds } from '../../lib/fold';
import { cn } from '../../lib/utils';
import {
  addDocument,
  getCollection,
  getDocument,
  getCollectionsSummary,
  listCollections,
  listDocuments,
  type Collection,
  type CollectionDocument,
  type CollectionsSummary,
} from '../../lib/v1/sources';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { CreateCollectionDialog } from '../documents/CollectionDialogs';

/*
 * Tài liệu, in the same workspace as Nguồn: the collections on the left, the one selected on
 * the right. A collection holds documents still in force. CSV and Excel stay on Tải tệp, and
 * a warehouse stays on Nguồn — this page does not offer a connector it cannot read.
 */
export default function CollectionsPage() {
  const { navigate } = useAppState();
  const collections = useV1(['listCollections'], listCollections);
  const summary = useV1(['getCollectionsSummary'], getCollectionsSummary);
  const [dialog, setDialog] = useState(false);
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const items = collections.data?.items ?? [];
  const term = query.trim();
  const shown = useMemo(
    () =>
      items.filter(
        (collection) =>
          !term ||
          folds(
            `${collection.name} ${collection.content_text} ${collection.extraction_text}`,
            term,
          ),
      ),
    [items, term],
  );

  useEffect(() => {
    if (shown.length === 0) return;
    if (!selectedId || !shown.some((collection) => collection.id === selectedId)) {
      setSelectedId(shown[0].id);
    }
  }, [shown, selectedId]);

  const selected = shown.find((collection) => collection.id === selectedId) ?? null;

  return (
    <div className="flex flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Tài liệu']}
        title="Bộ sưu tập"
        description="Văn bản còn hiệu lực: PDF và văn bản được đọc, trích và lập chỉ mục. Tệp CSV hoặc Excel vào Tải tệp. Kho vào Nguồn."
        actions={
          <Button kind="primary" onClick={() => setDialog(true)}>
            Tạo bộ sưu tập
          </Button>
        }
      />
      <div className="flex flex-col gap-da-lg px-da-3xl pt-da-xl">
        {summary.data && <PipelineStrip summary={summary.data} />}
        <Input
          className="w-[320px] max-[639px]:w-full"
          icon="search"
          placeholder="Tìm bộ sưu tập hoặc loại văn bản"
          aria-label="Tìm bộ sưu tập"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <AsyncRegion
          state={collections}
          what="bộ sưu tập"
          skeletonRows={6}
          isEmpty={(page) => page.items.length === 0}
          empty={
            <EmptyState
              icon="folder"
              title="Chưa có bộ sưu tập"
              description="Tạo một bộ cho văn bản còn hiệu lực. Tệp số vào Tải tệp, kho vào Nguồn."
              action={
                <Button kind="primary" onClick={() => setDialog(true)}>
                  Tạo bộ sưu tập
                </Button>
              }
            />
          }
        >
          {() => (
            <div className="flex items-start gap-da-xl max-[1023px]:flex-col">
              <ul className="flex w-[380px] shrink-0 flex-col overflow-hidden rounded-lg border border-border bg-card max-[1023px]:w-full">
                {shown.length === 0 && (
                  <li className="px-da-lg py-da-md text-muted-foreground da-body-small">
                    Không có bộ sưu tập nào khớp.
                  </li>
                )}
                {shown.map((collection) => (
                  <li key={collection.id} className="border-b border-border last:border-b-0">
                    <Button
                      kind="ghost"
                      aria-pressed={selected?.id === collection.id}
                      aria-label={`Chọn ${collection.name}`}
                      onClick={() => setSelectedId(collection.id)}
                      className={cn(
                        'h-auto w-full flex-col items-start gap-[2px] px-da-lg py-da-md text-left',
                        selected?.id === collection.id && 'bg-subtle',
                      )}
                    >
                      <span className="flex w-full items-center gap-da-sm">
                        <Icon name={collection.icon} />
                        <span className="min-w-0 flex-1 truncate text-foreground da-body-strong">
                          {collection.name}
                        </span>
                        {collection.status ? (
                          <StatusChip tone={collection.status.tone}>
                            {collection.status.text}
                          </StatusChip>
                        ) : (
                          <Badge>Lưu trữ</Badge>
                        )}
                      </span>
                      <span className="text-muted-foreground da-caption">
                        {collection.content_text}
                      </span>
                    </Button>
                  </li>
                ))}
              </ul>
              {selected && (
                <CollectionInspector
                  collection={selected}
                  onOpen={() => navigate('data', 'COLLECTION', selected.id)}
                />
              )}
            </div>
          )}
        </AsyncRegion>
      </div>
      <CreateCollectionDialog
        open={dialog}
        onClose={() => setDialog(false)}
        onCreated={(created) => {
          setDialog(false);
          navigate('data', 'COLLECTION', created.id);
        }}
      />
    </div>
  );
}

function CollectionInspector({
  collection,
  onOpen,
}: {
  collection: Collection;
  onOpen: () => void;
}) {
  const toast = useToast();
  const detail = useV1(['getCollection', collection.id], () => getCollection(collection.id));
  const documents = useV1(['listDocuments', collection.id], () => listDocuments(collection.id));
  const [picked, setPicked] = useState<string | null>(null);
  const items = documents.data?.items ?? [];
  const current = items.find((doc) => doc.id === picked) ?? items[0] ?? null;
  const upload = useV1Mutation((file: File) => addDocument(collection.id, file), {
    invalidates: [['listDocuments', collection.id], ['getCollection', collection.id]],
    onSuccess: (_, file) =>
      toast({ tone: 'success', message: `Đã nhận ${file.name}. Agent đang đọc văn bản.` }),
    onError: (error, file) =>
      toast({ tone: 'error', message: `Không tải được ${file.name}. ${error.message}` }),
  });
  return (
    <aside
      aria-label="Chi tiết bộ sưu tập"
      className="flex min-w-0 flex-1 flex-col gap-da-lg rounded-lg border border-border bg-card p-da-lg"
    >
      <div className="flex flex-wrap items-center gap-da-md">
        <h2 className="text-foreground da-heading-2">{collection.name}</h2>
        {collection.status ? (
          <StatusChip tone={collection.status.tone}>{collection.status.text}</StatusChip>
        ) : (
          <Badge>Lưu trữ</Badge>
        )}
      </div>
      <p className="text-foreground da-body-small">{collection.content_text}</p>
      <p className="text-muted-foreground da-body-small">{collection.extraction_text}</p>
      {detail.data && (
        <p className="text-muted-foreground da-caption">
          {[
            `${formatNumber(detail.data.document_count)} tài liệu`,
            detail.data.data_space_name,
            detail.data.pages_pending_review > 0
              ? `${formatNumber(detail.data.pages_pending_review)} trang chờ duyệt`
              : null,
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
      )}
      <div className="flex flex-wrap gap-da-sm">
        <Button kind="primary" onClick={onOpen}>
          Mở bộ sưu tập
        </Button>
        <label className={cn(upload.pending && 'pointer-events-none opacity-60')}>
          <input
            type="file"
            className="sr-only"
            aria-label="Tải văn bản vào bộ sưu tập"
            disabled={upload.pending}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) upload.run(file);
              event.target.value = '';
            }}
          />
          <span className="inline-flex h-8 cursor-pointer items-center rounded-md border border-border px-da-md text-foreground da-body-small">
            {upload.pending ? 'Đang tải…' : 'Tải văn bản'}
          </span>
        </label>
      </div>
      <AsyncRegion state={documents} what="tài liệu" skeletonRows={4}>
        {() =>
          items.length === 0 ? (
            <p className="text-muted-foreground da-body-small">
              Bộ này chưa có văn bản. Tải một PDF hoặc Word. Tệp CSV hoặc Excel vào Tải tệp.
            </p>
          ) : (
            <div className="flex flex-col gap-da-lg">
              <ul aria-label="Tài liệu trong bộ" className="flex max-h-[240px] flex-col overflow-auto divide-y divide-border">
                {items.map((doc) => (
                  <li key={doc.id}>
                    <DocumentRow
                      doc={doc}
                      pressed={doc.id === current?.id}
                      onSelect={() => setPicked(doc.id)}
                    />
                  </li>
                ))}
              </ul>
              {current && <DocumentReading id={current.id} />}
            </div>
          )
        }
      </AsyncRegion>
    </aside>
  );
}

function DocumentRow({
  doc,
  pressed,
  onSelect,
}: {
  doc: CollectionDocument;
  pressed: boolean;
  onSelect: () => void;
}) {
  return (
    <Button
      kind="ghost"
      aria-pressed={pressed}
      onClick={onSelect}
      className={cn(
        'h-auto w-full flex-col items-start gap-[2px] py-da-sm text-left',
        pressed && 'bg-subtle',
      )}
    >
      <span className="text-foreground da-body-small">{doc.title}</span>
      <span className={cn('da-caption', doc.validity?.warn ? 'text-warning' : 'text-muted-foreground')}>
        {[doc.type_text, doc.validity?.text ?? 'Chưa ghi hiệu lực', doc.status.text]
          .filter(Boolean)
          .join(' · ')}
      </span>
    </Button>
  );
}

function DocumentReading({ id }: { id: string }) {
  const doc = useV1(['getDocument', id], () => getDocument(id));
  return (
    <AsyncRegion state={doc} what="nội dung tài liệu" skeletonRows={3}>
      {(data) => (
        <section aria-label="Agent đã đọc" className="flex flex-col gap-da-md">
          {data.processing.length === 0 ? (
            <p className="text-muted-foreground da-body-small">Agent chưa đọc văn bản này.</p>
          ) : (
            data.processing.map((step) => (
              <RunStep
                key={step.title}
                state={step.state}
                title={step.title}
                detail={step.detail}
                duration={step.duration ?? undefined}
              />
            ))
          )}
          {data.excerpt && (
            <blockquote className="flex flex-col gap-da-xs border-l-2 border-border-strong px-da-lg py-da-md">
              <span className="text-muted-foreground da-label">{data.excerpt.label}</span>
              <span className="text-foreground da-body-small">{data.excerpt.text}</span>
            </blockquote>
          )}
          {data.effective_text && (
            <p className="text-foreground da-body-small">Hiệu lực: {data.effective_text}</p>
          )}
          {data.impact_text && (
            <p className="text-muted-foreground da-caption">Ảnh hưởng: {data.impact_text}</p>
          )}
        </section>
      )}
    </AsyncRegion>
  );
}

function PipelineStrip({ summary }: { summary: CollectionsSummary }) {
  const cells = [
    {
      tone: 'info' as const,
      label: 'Đang nạp',
      value: `${formatNumber(summary.ingesting_files)} tệp`,
    },
    {
      tone: 'error' as const,
      label: 'Lỗi nhận dạng',
      value: `${formatNumber(summary.recognition_errors)} tệp`,
    },
    {
      tone: 'warning' as const,
      label: 'Chờ duyệt dữ liệu cá nhân',
      value: `${formatNumber(summary.pii_issues_pending)} mục`,
    },
    {
      tone: 'success' as const,
      label: 'Độ phủ chỉ mục',
      value: summary.index_coverage === null ? '—' : formatPercent(summary.index_coverage),
    },
  ];
  return (
    <ul
      aria-label="Pipeline tài liệu"
      className="grid grid-cols-4 gap-da-md max-[1023px]:grid-cols-2"
    >
      {cells.map((cell) => (
        <li
          key={cell.label}
          className="flex items-center gap-da-sm rounded-lg border border-border bg-card px-da-lg py-da-md"
        >
          <StatusChip tone={cell.tone} className="min-w-0 flex-1 text-muted-foreground">
            <span className="text-muted-foreground">{cell.label}</span>
          </StatusChip>
          <span className="text-foreground da-body-strong">{cell.value}</span>
        </li>
      ))}
    </ul>
  );
}

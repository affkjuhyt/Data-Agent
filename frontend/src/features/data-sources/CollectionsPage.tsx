import { useEffect, useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Icon } from '../../design-system/Icon';
import { Input } from '../../design-system/Input';
import { StatusDot } from '../../design-system/StatusDot';
import { formatNumber, formatPercent } from '../../lib/formatVN';
import { folds } from '../../lib/fold';
import { cn } from '../../lib/utils';
import {
  getCollection,
  getCollectionsSummary,
  listCollections,
  type Collection,
  type CollectionsSummary,
} from '../../lib/v1/sources';
import { useV1 } from '../../lib/v1/useV1';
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
                    <button
                      type="button"
                      aria-pressed={selected?.id === collection.id}
                      aria-label={`Chọn ${collection.name}`}
                      onClick={() => setSelectedId(collection.id)}
                      className={cn(
                        'flex w-full flex-col items-start gap-[2px] px-da-lg py-da-md text-left',
                        selected?.id === collection.id && 'bg-subtle',
                      )}
                    >
                      <span className="flex w-full items-center gap-da-sm">
                        <Icon name={collection.icon} />
                        <span className="min-w-0 flex-1 truncate text-foreground da-body-strong">
                          {collection.name}
                        </span>
                        {collection.status ? (
                          <StatusDot tone={collection.status.tone}>
                            {collection.status.text}
                          </StatusDot>
                        ) : (
                          <Badge>Lưu trữ</Badge>
                        )}
                      </span>
                      <span className="text-muted-foreground da-caption">
                        {collection.content_text}
                      </span>
                    </button>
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
  const detail = useV1(['getCollection', collection.id], () => getCollection(collection.id));
  return (
    <aside
      aria-label="Chi tiết bộ sưu tập"
      className="flex min-w-0 flex-1 flex-col gap-da-lg rounded-lg border border-border bg-card p-da-lg"
    >
      <div className="flex flex-wrap items-center gap-da-md">
        <h2 className="text-foreground da-heading-2">{collection.name}</h2>
        {collection.status ? (
          <StatusDot tone={collection.status.tone}>{collection.status.text}</StatusDot>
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
      <div>
        <Button kind="primary" onClick={onOpen}>
          Mở bộ sưu tập
        </Button>
      </div>
    </aside>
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
          <StatusDot tone={cell.tone} className="min-w-0 flex-1 text-muted-foreground">
            <span className="text-muted-foreground">{cell.label}</span>
          </StatusDot>
          <span className="text-foreground da-body-strong">{cell.value}</span>
        </li>
      ))}
    </ul>
  );
}

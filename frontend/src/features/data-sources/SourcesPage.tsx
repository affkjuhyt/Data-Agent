import { useEffect, useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { LinkButton } from '../../components/shell/AppLink';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Dialog } from '../../design-system/Dialog';
import { EmptyState } from '../../design-system/EmptyState';
import { FilterChips } from '../../design-system/FilterChips';
import { Input } from '../../design-system/Input';
import { Menu } from '../../design-system/Menu';
import { StatusDot } from '../../design-system/StatusDot';
import { useToast } from '../../design-system/Toast';
import { folds } from '../../lib/fold';
import {
  listConnectors,
  listSourceRows,
  testSource,
  type Connector,
  type SourceRow,
} from '../../lib/v1/sources';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { cn } from '../../lib/utils';
import { ConnectorIcon } from './ConnectorPicker';
import { DataDoors } from './DataDoors';
import { SourceInspector } from './SourceInspector';
import { offerable, targetOf } from './sourceDoors';
import {
  dataSpacesText,
  freshnessText,
  modeLabel,
  sourceTone,
  sourcesSummary,
} from './sourceFormat';

/*
 * Nguồn dữ liệu as a workspace: the list stays grouped by connector (that is what can be read),
 * and the selected source opens beside it — tables, status, and a question — instead of a grid
 * of database logos. Filters keep their meaning: Cần sửa, Truy vấn tại chỗ, Nạp về.
 */
type Scope = 'all' | 'fix' | 'federated' | 'ingest';

const inScope = (source: SourceRow, scope: Scope) => {
  if (scope === 'fix') return source.status === 'needs_fix';
  if (scope === 'federated') return source.mode === 'federated';
  if (scope === 'ingest') return source.mode !== 'federated';
  return true;
};

const matchesQuery = (source: SourceRow, query: string) =>
  !query ||
  folds(`${source.name} ${source.endpoint} ${source.connector_label} ${source.connector}`, query);

export default function SourcesPage() {
  const { navigate } = useAppState();
  const toast = useToast();
  const sources = useV1(['listSourceRows'], listSourceRows);
  const connectors = useV1(['listConnectors'], listConnectors);
  const [query, setQuery] = useState('');
  const [scope, setScope] = useState<Scope>('all');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [addOpen, setAddOpen] = useState(false);

  const items = useMemo(
    () => (sources.data?.items ?? []).filter((s) => s.status !== 'archived'),
    [sources.data],
  );
  const term = query.trim();
  const shown = useMemo(
    () => items.filter((source) => inScope(source, scope) && matchesQuery(source, term)),
    [items, scope, term],
  );
  const broken = items.filter((source) => source.status === 'needs_fix').length;
  const catalogue = connectors.data?.items ?? [];
  const doors = catalogue.filter(offerable);

  useEffect(() => {
    if (shown.length === 0) return;
    if (!selectedId || !shown.some((source) => source.id === selectedId)) {
      setSelectedId(shown[0].id);
    }
  }, [shown, selectedId]);

  const check = useV1Mutation((source: SourceRow) => testSource(source.id), {
    invalidates: [['listSourceRows'], ['getSource']],
    onSuccess: (result, source) => {
      const failed = result.checks.filter((c) => !c.ok);
      toast(
        failed.length === 0
          ? {
              tone: 'success',
              message: `${source.name}: ${result.checks.length}/${result.checks.length} kiểm tra đạt.`,
            }
          : { tone: 'error', message: `${source.name}: ${failed[0].title} — không đạt.` },
      );
    },
    onError: (e, source) =>
      toast({
        tone: 'error',
        message: `Không kiểm tra được ${source.name}. ${e.message}`,
      }),
  });

  const openDoor = (target: { page: string; id?: string }) => {
    setAddOpen(false);
    navigate('data', target.page, target.id);
  };

  const selected = shown.find((source) => source.id === selectedId) ?? null;

  return (
    <div className="flex flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Nguồn']}
        title="Nguồn dữ liệu"
        description={
          sources.data
            ? `${sourcesSummary(items)} · tài khoản chỉ đọc. Văn bản còn hiệu lực ở Tài liệu.`
            : undefined
        }
        actions={
          <>
            <LinkButton area="data" page="UPLOAD" kind="ghost">
              Tải tệp
            </LinkButton>
            <Button kind="primary" onClick={() => setAddOpen(true)}>
              Đưa dữ liệu vào
            </Button>
          </>
        }
      />
      <div className="flex flex-col gap-da-xl px-da-3xl py-da-xl max-[767px]:px-da-lg">
        <div className="flex flex-wrap items-center gap-da-lg">
          <Input
            className="w-[320px] max-[639px]:w-full"
            icon="search"
            placeholder="Tìm kho, tệp hoặc tên nguồn"
            aria-label="Tìm nguồn"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
          <FilterChips<Scope>
            label="Lọc nguồn"
            value={scope}
            onChange={setScope}
            items={[
              { value: 'all', label: `Tất cả · ${items.length}` },
              { value: 'fix', label: `Cần sửa · ${broken}` },
              { value: 'federated', label: 'Truy vấn tại chỗ' },
              { value: 'ingest', label: 'Nạp về' },
            ]}
          />
        </div>
        <AsyncRegion state={sources} what="danh sách nguồn" skeletonRows={6}>
          {() =>
            items.length === 0 ? (
              <div className="flex flex-col gap-da-xl">
                <EmptyState
                  icon="database"
                  title="Chưa có dữ liệu để hỏi"
                  description="Gắn kho đang trả lời thương phẩm, hoặc đăng ký gói Excel tháng. Văn bản còn hiệu lực ở Tài liệu."
                />
                <DataDoors connectors={doors} onOpen={openDoor} />
              </div>
            ) : (
              <Workspace
                shown={shown}
                catalogue={catalogue}
                selected={selected}
                onSelect={setSelectedId}
                onCheck={(source) => check.run(source)}
                checking={check.pending}
                navigate={navigate}
              />
            )
          }
        </AsyncRegion>
      </div>
      <Dialog
        open={addOpen}
        title="Đưa dữ liệu vào"
        description="Chọn cách đọc. Chỉ những cách sản phẩm đọc được."
        size="md"
        onClose={() => setAddOpen(false)}
        footer={
          <Button kind="secondary" onClick={() => setAddOpen(false)}>
            Đóng
          </Button>
        }
      >
        <DataDoors connectors={doors} onOpen={openDoor} />
      </Dialog>
    </div>
  );
}

function Workspace({
  shown,
  catalogue,
  selected,
  onSelect,
  onCheck,
  checking,
  navigate,
}: {
  shown: SourceRow[];
  catalogue: Connector[];
  selected: SourceRow | null;
  onSelect: (id: string) => void;
  onCheck: (source: SourceRow) => void;
  checking: boolean;
  navigate: (moduleId: string, subId?: string, id?: string) => void;
}) {
  const byCode = new Map<string, SourceRow[]>();
  for (const source of shown) {
    const list = byCode.get(source.connector) ?? [];
    list.push(source);
    byCode.set(source.connector, list);
  }
  const groups = [
    ...catalogue
      .filter((connector) => byCode.has(connector.code))
      .map((connector) => ({
        code: connector.code,
        label: connector.name,
        connector,
        sources: byCode.get(connector.code) ?? [],
      })),
    ...[...byCode.entries()]
      .filter(([code]) => !catalogue.some((connector) => connector.code === code))
      .map(([code, rows]) => ({
        code,
        label: rows[0]?.connector_label ?? code,
        connector: null as Connector | null,
        sources: rows,
      })),
  ];

  return (
    <div className="flex items-start gap-da-xl max-[1023px]:flex-col">
      <div className="flex w-[380px] shrink-0 flex-col gap-da-2xl max-[1023px]:w-full">
        {groups.length === 0 && (
          <p className="text-muted-foreground da-body-small">Không có nguồn nào khớp.</p>
        )}
        {groups.map((group) => {
          const target =
            group.connector && offerable(group.connector) ? targetOf(group.connector) : null;
          return (
            <section key={group.code} aria-label={group.label} className="flex flex-col gap-da-md">
              <div className="flex flex-wrap items-center gap-da-md">
                <ConnectorIcon code={group.code} size={32} />
                <h2 className="text-foreground da-heading-3">{group.label}</h2>
                <span className="text-muted-foreground da-caption">
                  {group.sources.length} kết nối
                </span>
                <span className="flex-1" />
                {target && (
                  <Button kind="ghost" onClick={() => navigate('data', target.page, target.id)}>
                    Thêm {group.label}
                  </Button>
                )}
              </div>
              <ul className="overflow-hidden rounded-lg border border-border bg-card">
                {group.sources.map((source) => (
                  <li
                    key={source.id}
                    className={cn(
                      'flex flex-col gap-da-sm border-b border-border px-da-lg py-da-md last:border-b-0',
                      selected?.id === source.id && 'bg-subtle',
                    )}
                  >
                    <div className="flex items-start gap-da-sm">
                      <button
                        type="button"
                        aria-pressed={selected?.id === source.id}
                        aria-label={`Chọn ${source.name}`}
                        onClick={() => onSelect(source.id)}
                        className="flex min-w-0 flex-1 flex-col items-start gap-[2px] rounded-sm text-left focus-visible:shadow-[var(--focus-ring)] focus-visible:outline-none"
                      >
                        <span className="text-foreground da-body-strong">{source.name}</span>
                        <span className="max-w-full truncate text-muted-foreground da-mono">
                          {source.endpoint}
                        </span>
                        <span className="text-muted-foreground da-caption">
                          {modeLabel(source)} · {freshnessText(source)} · {dataSpacesText(source)}
                        </span>
                      </button>
                      <StatusDot tone={sourceTone(source)}>{source.status_label}</StatusDot>
                      <Menu
                        label={`Thao tác với ${source.name}`}
                        items={[
                          {
                            label: 'Mở trang nguồn',
                            onSelect: () => navigate('data', 'SOURCE', source.id),
                          },
                          {
                            label: 'Kiểm tra kết nối',
                            icon: 'refresh',
                            onSelect: () => onCheck(source),
                          },
                          ...(source.drift_id
                            ? [
                                {
                                  label: 'Duyệt thay đổi cấu trúc',
                                  icon: 'layers' as const,
                                  onSelect: () => navigate('data', 'DRIFT', source.drift_id!),
                                },
                              ]
                            : []),
                        ]}
                      />
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
      </div>
      {selected && (
        <SourceInspector source={selected} onCheck={() => onCheck(selected)} checking={checking} />
      )}
    </div>
  );
}

import { useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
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
import { ConnectorCard, ConnectorIcon, ConnectorPicker, targetOf } from './ConnectorPicker';
import {
  dataSpacesText,
  freshnessText,
  modeLabel,
  sourceTone,
  sourcesSummary,
} from './sourceFormat';
import { LinkButton } from '../../components/shell/AppLink';

/*
 * "P04 · Nguồn · Danh sách" (UC-04-01). A connector is a kind of system; a source is one
 * connection of that kind. The page groups the connections under their connector and offers
 * another of the same kind, then the connectors that are not in use yet. With no source, the
 * page is the catalogue ("Kết nối dữ liệu · Chưa có nguồn").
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

  const check = useV1Mutation((source: SourceRow) => testSource(source.id), {
    invalidates: [['listSourceRows']],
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

  if (sources.data && items.length === 0) return <ConnectorPicker />;

  const catalogue = connectors.data?.items ?? [];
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
  const used = new Set(items.map((source) => source.connector));
  const unused = catalogue.filter(
    (connector) =>
      !used.has(connector.code) &&
      scope === 'all' &&
      (!term || folds(connector.name, term) || folds(connector.code, term)),
  );

  return (
    <div className="flex flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Nguồn']}
        title="Nguồn dữ liệu"
        description={
          sources.data ? `${sourcesSummary(items)} · mọi kết nối dùng tài khoản chỉ đọc` : undefined
        }
        actions={
          <LinkButton area="data" page="UPLOAD">
            Tải tệp
          </LinkButton>
        }
      />
      <div className="flex flex-col gap-da-xl px-da-3xl py-da-xl max-[767px]:px-da-lg">
        <div className="flex flex-wrap items-center gap-da-lg">
          <Input
            className="w-[320px] max-[639px]:w-full"
            icon="search"
            placeholder="Tìm nguồn hoặc connector"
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
          {() => (
            <div className="flex flex-col gap-da-2xl">
              {groups.length === 0 && (
                <p className="text-muted-foreground da-body-small">Không có nguồn nào khớp.</p>
              )}
              {groups.map((group) => {
                const target = group.connector ? targetOf(group.connector) : null;
                return (
                  <section
                    key={group.code}
                    aria-label={group.label}
                    className="flex flex-col gap-da-md"
                  >
                    <div className="flex flex-wrap items-center gap-da-md">
                      <ConnectorIcon code={group.code} size={32} />
                      <h2 className="text-foreground da-heading-3">{group.label}</h2>
                      <span className="text-muted-foreground da-caption">
                        {group.sources.length} kết nối
                      </span>
                      <span className="flex-1" />
                      {target && (
                        <Button
                          kind="ghost"
                          onClick={() => navigate('data', target.page, target.id)}
                        >
                          Thêm {group.label}
                        </Button>
                      )}
                    </div>
                    <ul className="overflow-hidden rounded-lg border border-border bg-card">
                      {group.sources.map((source) => (
                        <li
                          key={source.id}
                          className="flex flex-col gap-da-sm border-b border-border px-da-lg py-da-md last:border-b-0 min-[768px]:flex-row min-[768px]:items-center"
                        >
                          <button
                            type="button"
                            aria-label={`Mở ${source.name}`}
                            onClick={() => navigate('data', 'SOURCE', source.id)}
                            className="flex min-w-0 flex-1 flex-col items-start gap-[2px] rounded-sm text-left focus-visible:shadow-[var(--focus-ring)] focus-visible:outline-none"
                          >
                            <span className="text-foreground da-body-strong">{source.name}</span>
                            <span className="max-w-full truncate text-muted-foreground da-mono">
                              {source.endpoint}
                            </span>
                            <span className="text-muted-foreground da-caption">
                              {modeLabel(source)} · {freshnessText(source)} ·{' '}
                              {dataSpacesText(source)}
                            </span>
                          </button>
                          <StatusDot tone={sourceTone(source)}>{source.status_label}</StatusDot>
                          <Menu
                            label={`Thao tác với ${source.name}`}
                            items={[
                              {
                                label: 'Mở nguồn',
                                onSelect: () => navigate('data', 'SOURCE', source.id),
                              },
                              {
                                label: 'Kiểm tra kết nối',
                                icon: 'refresh',
                                onSelect: () => check.run(source),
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
                        </li>
                      ))}
                    </ul>
                  </section>
                );
              })}
              {unused.length > 0 && (
                <section aria-label="Kết nối thêm" className="flex flex-col gap-da-md">
                  <div className="flex flex-col gap-[2px]">
                    <h2 className="text-foreground da-heading-3">Kết nối thêm</h2>
                    <p className="text-muted-foreground da-caption">
                      Chọn hệ thống. Một connector là một cách đọc; một nguồn là một kết nối của
                      connector đó.
                    </p>
                  </div>
                  <ul className="grid grid-cols-[repeat(auto-fill,minmax(235px,1fr))] gap-da-lg">
                    {unused.map((connector) => (
                      <li key={connector.code}>
                        <ConnectorCard
                          connector={connector}
                          onOpen={(target) => navigate('data', target.page, target.id)}
                        />
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </div>
          )}
        </AsyncRegion>
      </div>
    </div>
  );
}

import { useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { FilterChips } from '../../design-system/FilterChips';
import { Icon, type IconName } from '../../design-system/Icon';
import { Input } from '../../design-system/Input';
import { StatusChip } from '../../design-system/StatusChip';
import { Tooltip } from '../../design-system/Tooltip';
import { folds } from '../../lib/fold';
import { cn } from '../../lib/utils';
import {
  listConnectors,
  listSourceRows,
  type Connector,
  type ConnectorCategory,
  type SourceRow,
} from '../../lib/v1/sources';
import { useV1 } from '../../lib/v1/useV1';
import { offerable, TABLE_INGEST_UNSUPPORTED, targetOf } from './sourceDoors';
import { freshnessText, sourceTone } from './sourceFormat';

/*
 * "v3.1 · Kết nối dữ liệu · Chưa có nguồn" (2165:17285, UC-04-01): step 1 of connecting, and
 * what the source list shows while there is no source. The connector catalogue on the left
 * (search, category chips, 235px cards), the connected sources on the right (400px).
 * A database connector opens the connect flow, REST API opens Kết nối API, CSV / Excel opens
 * Tải tệp; connectors without a set-up screen yet are shown but not clickable.
 */
const CATEGORY: Record<ConnectorCategory, string> = {
  database: 'Cơ sở dữ liệu',
  warehouse: 'Kho dữ liệu',
  app: 'Ứng dụng & API',
  file: 'Tệp',
  document: 'Tài liệu & phi cấu trúc',
};

type Filter = 'all' | ConnectorCategory;

type Mark = {
  text?: string;
  icon?: IconName;
  tone: 'info' | 'subtle' | 'accent' | 'success' | 'warning';
};

/* "ConnectorIcon" (2243:871): the vendor's initials until official logos are in the repo. */
const MARK: Record<string, Mark> = {
  oracle: { text: 'ORA', tone: 'info' },
  postgresql: { text: 'PG', tone: 'info' },
  sqlserver: { text: 'SQL', tone: 'info' },
  mysql: { text: 'MY', tone: 'info' },
  snowflake: { text: 'SF', tone: 'info' },
  bigquery: { text: 'BQ', tone: 'info' },
  databricks: { text: 'DBX', tone: 'info' },
  clickhouse: { text: 'CH', tone: 'info' },
  rest: { icon: 'api', tone: 'subtle' },
  rest_api: { icon: 'api', tone: 'subtle' },
  kafka: { icon: 'stream', tone: 'accent' },
  csv: { icon: 'sheet', tone: 'success' },
  file: { icon: 'sheet', tone: 'success' },
  sharepoint: { text: 'SP', tone: 'success' },
  folder: { icon: 'folder', tone: 'success' },
  email: { icon: 'mail', tone: 'warning' },
  recording: { icon: 'phone', tone: 'warning' },
  custom: { icon: 'plus', tone: 'subtle' },
};

const MARK_TONE: Record<Mark['tone'], string> = {
  info: 'bg-info-subtle text-info',
  subtle: 'bg-subtle text-foreground',
  accent: 'bg-accent text-primary',
  success: 'bg-success-subtle text-success',
  warning: 'bg-warning-subtle text-warning',
};

export function ConnectorIcon({ code, size = 40 }: { code: string; size?: 24 | 32 | 40 }) {
  const mark = MARK[code] ?? { icon: 'database' as const, tone: 'subtle' as const };
  return (
    <span
      aria-hidden
      className={cn(
        'inline-flex shrink-0 items-center justify-center rounded-md font-bold da-label',
        size === 40 ? 'size-10' : size === 32 ? 'size-8' : 'size-6 text-[10px]',
        MARK_TONE[mark.tone],
      )}
    >
      {mark.icon ? <Icon name={mark.icon} /> : mark.text}
    </span>
  );
}

export function ConnectorPicker() {
  const { navigate } = useAppState();
  const connectors = useV1(['listConnectors'], listConnectors);
  const sources = useV1(['listSourceRows'], listSourceRows);
  const [filter, setFilter] = useState<Filter>('all');
  const [query, setQuery] = useState('');

  const all = (connectors.data?.items ?? []).filter(offerable);
  const categories = (Object.keys(CATEGORY) as ConnectorCategory[]).filter((category) =>
    all.some((connector) => connector.category === category),
  );
  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return all
      .filter((c) => filter === 'all' || c.category === filter)
      .filter((c) => !q || folds(c.name, q) || folds(CATEGORY[c.category], q));
  }, [all, filter, query]);

  return (
    <div className="flex min-h-full max-[1023px]:flex-col">
      <div className="flex min-w-0 flex-1 flex-col gap-da-xl px-da-3xl py-da-xl">
        <PageHeader
          title="Kết nối dữ liệu"
          description="Chọn nơi dữ liệu của bạn đang nằm. Data Agent chỉ đọc, kiểm tra kết nối trước khi dùng và che dữ liệu cá nhân tự động."
        />
        <div className="flex flex-wrap items-center gap-da-lg">
          <Input
            className="w-[360px]"
            icon="search"
            placeholder="Tìm kho hoặc tệp: PostgreSQL, CSV, API"
            aria-label="Tìm connector"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <FilterChips<Filter>
            label="Loại connector"
            value={filter}
            onChange={setFilter}
            items={[
              { value: 'all', label: `Tất cả · ${all.length}` },
              ...categories.map((c) => ({
                value: c,
                label: CATEGORY[c],
              })),
            ]}
          />
        </div>
        <AsyncRegion state={connectors} what="danh sách connector" skeletonRows={4}>
          {() => (
            <ul className="grid grid-cols-[repeat(auto-fill,minmax(235px,1fr))] gap-da-lg">
              {visible.map((connector) => (
                <li key={connector.code}>
                  <ConnectorCard
                    connector={connector}
                    onOpen={(target) => navigate('data', target.page, target.id)}
                  />
                </li>
              ))}
              {visible.length === 0 && (
                <li className="text-muted-foreground da-body-small">
                  Không có connector nào khớp.
                </li>
              )}
            </ul>
          )}
        </AsyncRegion>
      </div>
      <aside
        aria-label="Nguồn đã kết nối"
        className="flex w-[400px] shrink-0 flex-col gap-da-lg border-l border-border bg-card p-da-xl max-[1023px]:w-full max-[1023px]:border-l-0 max-[1023px]:border-t"
      >
        <ConnectedList sources={sources.data?.items} />
      </aside>
    </div>
  );
}

function ConnectorCard({
  connector,
  onOpen,
}: {
  connector: Connector;
  onOpen: (target: { page: string; id?: string }) => void;
}) {
  const target = targetOf(connector);
  const body = (
    <>
      <ConnectorIcon code={connector.code} />
      <span className="flex min-w-0 flex-1 flex-col items-start gap-[2px]">
        <span className="text-foreground da-body-strong">{connector.name}</span>
        <span className="text-muted-foreground da-caption">
          {connector.subtitle ?? CATEGORY[connector.category]}
        </span>
        {connector.connected_count > 0 && (
          <StatusChip tone="success">Đã kết nối · {connector.connected_count}</StatusChip>
        )}
        {connector.badge === 'new' && <StatusChip tone="info">Mới</StatusChip>}
        {connector.badge === 'upload' && <Badge>Tải lên</Badge>}
        {connector.badge === 'engineering' && <Badge>Cho đội kỹ thuật</Badge>}
      </span>
    </>
  );
  const card =
    'flex h-full w-full items-center gap-da-lg rounded-lg border border-border bg-card p-da-md text-left';
  if (!target)
    return (
      <Tooltip
        content={
          TABLE_INGEST_UNSUPPORTED.has(connector.code)
            ? 'Chưa hỗ trợ nạp bảng từ connector này.'
            : 'Connector này chưa có màn thiết lập.'
        }
        className="flex h-full"
      >
        <div className={cn(card, 'opacity-60')}>{body}</div>
      </Tooltip>
    );
  return (
    <Button
      kind="secondary"
      onClick={() => onOpen(target)}
      className={cn(card, 'h-auto hover:border-border-strong hover:bg-subtle')}
    >
      {body}
    </Button>
  );
}

function ConnectedList({ sources }: { sources: SourceRow[] | undefined }) {
  const { navigate } = useAppState();
  const live = (sources ?? []).filter((s) => s.status !== 'draft' && s.status !== 'archived');
  const broken = live.filter((s) => s.status === 'needs_fix').length;
  return (
    <>
      <div className="flex items-start gap-da-md">
        <h2 className="flex-1 text-foreground da-heading-2">Đã kết nối · {live.length}</h2>
        {live.length > 0 && (
          <span className="text-muted-foreground da-caption">
            {live.length - broken} ổn · {broken} cần sửa
          </span>
        )}
      </div>
      {sources && live.length === 0 && (
        <p className="text-muted-foreground da-body">
          Chưa có nguồn. Gắn kho đang có, hoặc tải một tệp CSV hoặc Excel.
        </p>
      )}
      <ul className="flex flex-col gap-da-md">
        {live.map((source) => (
          <li key={source.id}>
            <Button
              wrap
              kind="secondary"
              onClick={() => navigate('data', 'SOURCE', source.id)}
              className="h-auto w-full flex-col gap-da-md rounded-lg border border-border p-da-md text-left hover:bg-subtle"
            >
              <span className="flex w-full items-center gap-[10px]">
                <ConnectorIcon code={source.connector} size={32} />
                <span className="min-w-0 flex-1 truncate text-foreground da-body-strong">
                  {source.name}
                </span>
                <StatusChip tone={sourceTone(source)}>{source.status_label}</StatusChip>
              </span>
              <span className="w-full text-foreground da-body-small">
                {source.status_reason ?? `Mới nhất ${freshnessText(source)}`}
              </span>
            </Button>
          </li>
        ))}
      </ul>
    </>
  );
}

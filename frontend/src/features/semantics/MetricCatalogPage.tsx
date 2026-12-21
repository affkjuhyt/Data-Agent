import { useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { DetailPanel } from '../../design-system/DetailPanel';
import { ManagePage } from '../../design-system/ManagePage';
import { Segmented } from '../../design-system/Segmented';
import { useToast } from '../../design-system/Toast';
import { PageHeader } from '../../components/shell/PageHeader';
import { Icon } from '../../design-system/Icon';
import { Notice } from '../../design-system/Notice';
import { RecordTable, TableToolbar, useTableView } from '../../design-system/tableView';
import { StatusChip } from '../../design-system/StatusChip';
import { Tabs } from '../../design-system/Tabs';
import { cn } from '../../lib/utils';
import {
  getMetricProfile,
  listCatalogMetrics,
  retireMetric,
  type CatalogMetric,
  type MetricProfile,
} from '../../lib/v1/metricCatalog';
import { getMetricTree } from '../../lib/v1/metrics';
import { V1Error } from '../../lib/v1/client';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { CreateMetricDialog } from './CreateMetricDialog';
import { MetricTreeList } from './MetricTreeList';
import { LinkButton } from '../../components/shell/AppLink';
import { askInAnalyst } from '../ask/askInAnalyst';

/*
 * The metric catalogue (UC-07-01), pattern A: every metric with its code, version, certification
 * and who uses it; the one opened shows its definition and lineage, versions, usage and quality
 * beside the table. Editing a definition is its own page (Chỉ số · Định nghĩa).
 */
type Tab = 'definition' | 'versions' | 'usage' | 'quality';

const STATUS = {
  certified: { label: 'Chứng nhận', tone: 'success' },
  draft: { label: 'Nháp', tone: 'warning' },
  archived: { label: 'Lưu trữ', tone: 'neutral' },
} as const;

function StatusOf({ status }: { status: keyof typeof STATUS }) {
  return <StatusChip tone={STATUS[status].tone}>{STATUS[status].label}</StatusChip>;
}

export default function MetricCatalogPage() {
  const { navigate, routeId } = useAppState();
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const [retiring, setRetiring] = useState<CatalogMetric | null>(null);
  const metrics = useV1(['listCatalogMetrics'], listCatalogMetrics);
  const [openId, setOpenId] = useState<string | null | undefined>(routeId || undefined);
  // "Theo cây" (AN-07): outcome metrics above the metrics they are made of.
  const [byTree, setByTree] = useState(false);
  const tree = useV1(['getMetricTree'], byTree ? getMetricTree : null);
  const items = useMemo(() => metrics.data?.items ?? [], [metrics.data]);
  // The first metric is open until someone closes the panel or opens another.
  const id = openId === undefined ? items[0]?.id : openId;
  const view = useTableView(items, {
    search: (m) => `${m.code} ${m.name} ${m.owner_name}`,
    filters: [{ id: 'status', label: 'Trạng thái', value: (m) => STATUS[m.status].label }],
    sorts: [
      { id: 'code', value: (m) => m.code },
      { id: 'name', value: (m) => m.name },
    ],
    url: true,
  });
  const retire = useV1Mutation((metric: CatalogMetric) => retireMetric(metric.id), {
    invalidates: [['listCatalogMetrics'], ['getMetricTree']],
    onSuccess: (_, metric) => {
      setRetiring(null);
      if (metric.id === id) setOpenId(null);
      toast({ tone: 'success', message: `${metric.code} đã ngừng dùng.` });
    },
  });

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        kind="model"
        breadcrumb={['Dữ liệu', 'Chỉ số']}
        title="Chỉ số"
        description="Định nghĩa dùng chung trên bảng của kho đã nối: hỏi bằng lời, kéo thả hay agent đều tính theo cùng công thức. Văn bản không thành chỉ số ở màn này."
      />
      <ManagePage
        view={view}
        noun="chỉ số"
        searchPlaceholder="Tìm mã, tên hoặc chủ sở hữu"
        rowKey={(m) => m.id}
        rowLabel={(m) => `${m.code} ${m.name}`}
        loading={metrics.loading && !metrics.data}
        error={
          metrics.error && !metrics.data ? (
            <Notice
              tone="error"
              action={
                <Button kind="secondary" size="sm" onClick={metrics.reload}>
                  Thử lại
                </Button>
              }
            >
              Không tải được chỉ số. {metrics.error.message}
            </Notice>
          ) : undefined
        }
        onCreate={() => setCreating(true)}
        createLabel="Tạo chỉ số"
        onOpen={(m) => setOpenId(m.id)}
        openKey={id}
        rowActions={(m) => [
          { label: 'Mở định nghĩa', onSelect: () => navigate('data', 'METRIC', m.id) },
          // A metric in a filed report stays (409 in_use); a retired one is already out of use.
          ...(m.in_filed_report || m.status === 'archived'
            ? []
            : [
                { kind: 'separator' as const },
                { label: 'Ngừng dùng', danger: true, onSelect: () => setRetiring(m) },
              ]),
        ]}
        toolbar={
          <Segmented<'list' | 'tree'>
            variant="outline"
            label="Cách xếp"
            value={byTree ? 'tree' : 'list'}
            onChange={(next) => setByTree(next === 'tree')}
            items={[
              { value: 'list', label: 'Bảng' },
              { value: 'tree', label: 'Theo cây' },
            ]}
          />
        }
        body={
          !byTree ? undefined : tree.error ? (
            <Notice tone="error">Không tải được cây chỉ số. {tree.error.message}</Notice>
          ) : !tree.data ? (
            <p className="text-[13px] text-muted-foreground">Đang dựng cây chỉ số…</p>
          ) : (
            <MetricTreeList
              metrics={view.matchedRows}
              identities={tree.data}
              render={(m) => (
                <li key={m.id} className="list-none">
                  <button
                    type="button"
                    aria-current={m.id === id ? 'true' : undefined}
                    onClick={() => setOpenId(m.id)}
                    className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-muted aria-[current=true]:bg-muted"
                  >
                    <span className="font-mono text-[12px]">
                      {m.code} v{m.version}
                    </span>
                    <span className="min-w-0 flex-1 truncate">{m.name}</span>
                    <StatusOf status={m.status} />
                  </button>
                </li>
              )}
            />
          )
        }
        columns={[
          {
            id: 'code',
            header: 'Mã',
            cell: (m) => (
              <span className="font-mono text-[12px]">
                {m.code} v{m.version}
              </span>
            ),
          },
          { id: 'name', header: 'Tên', cell: (m) => <span className="font-medium">{m.name}</span> },
          { header: 'Chủ sở hữu', cell: (m) => m.owner_name || '—' },
          {
            header: 'Dùng bởi',
            cell: (m) => <span className="text-muted-foreground">{m.usage_text || '—'}</span>,
          },
          {
            header: 'Trạng thái',
            cell: (m) => <StatusOf status={m.status} />,
          },
        ]}
        detail={
          id && (
            <DetailPanel
              label="Chi tiết chỉ số"
              title={items.find((m) => m.id === id)?.code ?? 'Chỉ số'}
              width="lg"
              onClose={() => setOpenId(null)}
            >
              <ProfileView key={id} id={id} />
            </DetailPanel>
          )
        }
      />
      <CreateMetricDialog
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={(created) => {
          setCreating(false);
          navigate('data', 'METRIC', created);
        }}
      />
      <ConfirmDialog
        open={retiring !== null}
        title={`Ngừng dùng ${retiring?.code ?? ''}?`}
        confirmLabel="Ngừng dùng"
        loading={retire.pending}
        error={retire.error && retireError(retire.error)}
        onConfirm={() => retiring && retire.run(retiring)}
        onCancel={() => setRetiring(null)}
      >
        {retiring?.usage_text && <p>Đang dùng: {retiring.usage_text}.</p>}
        Câu hỏi mới không tính theo chỉ số này nữa. Các phiên bản, câu trả lời cũ và lịch sử vẫn
        giữ.
      </ConfirmDialog>
    </div>
  );
}

function ProfileView({ id }: { id: string }) {
  const { navigate } = useAppState();
  const profile = useV1(['getMetricProfile', id], () => getMetricProfile(id));
  const [tab, setTab] = useState<Tab>('definition');

  const ask = (p: MetricProfile) => askInAnalyst(navigate, `Giải thích chỉ số ${p.code}`);

  return (
    <AsyncRegion state={profile} what="chỉ số">
      {(p) => (
        <div className="flex flex-col gap-da-md">
          <div className="flex items-start gap-da-md">
            <div className="flex min-w-0 flex-1 flex-col gap-da-xs">
              <h2 className="flex items-center gap-[10px] text-[18px] font-semibold leading-7">
                {p.name}
                <StatusOf status={p.status} />
              </h2>
              <p className="text-muted-foreground da-mono">{p.meta_line}</p>
            </div>
            <Button icon="agent" onClick={() => ask(p)}>
              Hỏi agent về chỉ số này
            </Button>
          </div>
          <Notice tone="info">
            Chỉ số là định nghĩa dùng chung: hỏi bằng lời, kéo thả hay agent báo cáo đều tính theo
            cùng công thức này.
          </Notice>
          <Tabs<Tab>
            label="Thông tin chỉ số"
            value={tab}
            onChange={setTab}
            items={[
              { value: 'definition', label: 'Định nghĩa & lineage' },
              { value: 'versions', label: 'Phiên bản', count: p.versions.length },
              { value: 'usage', label: 'Sử dụng' },
              { value: 'quality', label: 'Chất lượng' },
            ]}
          />
          {tab === 'definition' && (
            <DefinitionTab profile={p} onOpen={() => navigate('data', 'METRIC', p.id)} />
          )}
          {tab === 'versions' && (
            <>
              <VersionTable versions={p.versions} />
              {p.versions.length > 1 && (
                <div>
                  <LinkButton area="data" page="METRIC" id={p.id}>
                    So sánh v{p.versions[1].version} ↔ v{p.versions[0].version}
                  </LinkButton>
                </div>
              )}
            </>
          )}
          {tab === 'usage' &&
            (p.usage.length ? (
              <>
                <UsageTable rows={p.usage} />
                <p className="text-muted-foreground da-caption">{p.usage_note}</p>
              </>
            ) : (
              <p className="text-muted-foreground da-body-small">{p.usage_note}</p>
            ))}
          {tab === 'quality' &&
            (p.quality.length ? (
              <ul className="flex flex-col gap-da-sm da-body-small">
                {p.quality.map((q) => (
                  <li key={q.text} className="flex items-center gap-da-md text-foreground">
                    <StatusChip tone={q.ok ? 'success' : 'warning'}>{q.label}</StatusChip>
                    {q.text}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-muted-foreground da-body-small">Chưa có kiểm tra chất lượng.</p>
            ))}
        </div>
      )}
    </AsyncRegion>
  );
}

function DefinitionTab({ profile, onOpen }: { profile: MetricProfile; onOpen: () => void }) {
  const { navigate } = useAppState();
  return (
    <>
      <Card title="Định nghĩa">
        <pre className="m-0 whitespace-pre-wrap border-b border-border pb-da-md text-foreground da-mono">
          {profile.definition.expression}
        </pre>
        <p className="text-muted-foreground da-body-small">{profile.definition.note}</p>
      </Card>
      <Card title="Sở hữu và cấu thành">
        <dl className="grid grid-cols-[120px_1fr] gap-x-da-md gap-y-da-sm da-body-small">
          <dt className="text-muted-foreground">Chủ sở hữu</dt>
          <dd className="text-foreground">{profile.owner_name || '—'}</dd>
          <dt className="text-muted-foreground">Cấu thành từ</dt>
          <dd className="text-foreground">{profile.made_of.join('; ') || '—'}</dd>
          <dt className="text-muted-foreground">Là thành phần của</dt>
          <dd className="text-foreground">{profile.part_of.join('; ') || '—'}</dd>
          <dt className="text-muted-foreground">Nơi dùng</dt>
          <dd className="text-foreground">{profile.usage_note}</dd>
        </dl>
      </Card>
      {profile.lineage.length > 0 && (
        <Card title="Lineage">
          <ol aria-label="Lineage" className="flex items-stretch gap-da-xs max-[1279px]:flex-wrap">
            {profile.lineage.map((l, i) => (
              <li key={`${i}-${l.title}`} className="flex items-center gap-da-xs">
                {i > 0 && <Icon name="chevron-right" className="text-muted-foreground" />}
                {l.open ? (
                  <Button
                    wrap
                    kind="ghost"
                    onClick={() => navigate('data', l.open!.page, l.open!.id)}
                    className={cn('h-auto text-left', lineageBox(l.current))}
                  >
                    <LineageBody node={l} />
                  </Button>
                ) : (
                  <span className={cn('flex', lineageBox(l.current))}>
                    <LineageBody node={l} />
                  </span>
                )}
              </li>
            ))}
          </ol>
        </Card>
      )}
      {profile.agents.length > 0 && (
        <Card title="Agent đang dùng">
          <ul className="flex flex-wrap gap-da-xl">
            {profile.agents.map((a) => (
              <li key={a.name} className="flex items-center gap-da-sm">
                <Icon name="agent" className="text-muted-foreground" />
                <span className="flex flex-col">
                  <span className="text-foreground da-body-small">{a.name}</span>
                  <StatusChip tone={a.tone}>{a.state}</StatusChip>
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      {profile.change_notice && (
        <section className="flex items-center gap-da-md rounded-md border border-border bg-card p-da-md">
          <Icon name="agent" className="text-info" />
          <div className="flex min-w-0 flex-1 flex-col gap-[2px]">
            <span className="text-info da-body-small">{profile.change_notice.title}</span>
            <span className="text-foreground da-caption">{profile.change_notice.text}</span>
          </div>
          <Button kind="ghost" onClick={onOpen}>
            Xem so sánh
          </Button>
          <Button kind="primary" onClick={onOpen}>
            Mở bản v{profile.change_notice.draft_version} nháp
          </Button>
        </section>
      )}
    </>
  );
}

const lineageBox = (current: boolean | undefined) =>
  cn(
    'w-[136px] flex-col gap-[2px] rounded-md border px-da-sm py-da-sm',
    current ? 'border-primary bg-card' : 'border-border bg-subtle',
  );

function LineageBody({ node }: { node: MetricProfile['lineage'][number] }) {
  return (
    <>
      <span className="text-muted-foreground da-overline">{node.kind}</span>
      <span
        className={cn(
          'break-words da-body-small',
          node.current ? 'text-primary' : 'text-foreground',
        )}
      >
        {node.title}
      </span>
      {node.detail && (
        <span className="break-all text-muted-foreground da-mono">{node.detail}</span>
      )}
    </>
  );
}

const retireError = (error: Error) =>
  error instanceof V1Error && error.code === 'in_use'
    ? 'Chỉ số nằm trong một báo cáo đã nộp nên không ngừng dùng được.'
    : error instanceof V1Error && error.code === 'invalid_state'
      ? 'Chỉ số này đã ngừng dùng.'
      : error.message;

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-da-md rounded-md border border-border bg-card p-da-md">
      <h3 className="text-[14px] font-semibold">{title}</h3>
      {children}
    </section>
  );
}

// The profile's tables keep the panel's denser cells.
const HEAD = 'bg-subtle px-da-sm py-da-sm';
const CELL = 'px-da-sm py-[7px] text-foreground';
const TABLE =
  'w-full border-collapse overflow-hidden rounded-md border border-border da-body-small';
const ROW = 'border-b border-border last:border-b-0';

type VersionRow = MetricProfile['versions'][number];
type UsageRow = MetricProfile['usage'][number];

function VersionTable({ versions }: { versions: MetricProfile['versions'] }) {
  const view = useTableView(versions, {
    search: (v) => `v${v.version} ${v.change} ${v.effective} ${STATUS[v.status].label}`,
    filters: [{ id: 'status', label: 'Trạng thái', value: (v) => STATUS[v.status].label }],
    sorts: [
      { id: 'version', value: (v) => v.version },
      { id: 'change', value: (v) => v.change },
      { id: 'effective', value: (v) => v.effective },
      { id: 'status', value: (v) => STATUS[v.status].label },
    ],
    pageSize: 50,
  });
  return (
    <>
      <TableToolbar view={view} placeholder="Tìm phiên bản…" searchLabel="Tìm phiên bản chỉ số" />
      <RecordTable
        view={view}
        className={TABLE}
        rowClassName={ROW}
        rowKey={(v) => String(v.version)}
        columns={[
          { id: 'version', header: 'Phiên bản', cell: (v: VersionRow) => `v${v.version}` },
          { id: 'change', header: 'Thay đổi', cell: (v: VersionRow) => v.change },
          { id: 'effective', header: 'Hiệu lực', cell: (v: VersionRow) => v.effective },
          {
            id: 'status',
            header: 'Trạng thái',
            cell: (v: VersionRow) => <StatusOf status={v.status} />,
          },
        ].map((column) => ({ ...column, headerClassName: HEAD, className: CELL }))}
      />
    </>
  );
}

function UsageTable({ rows }: { rows: MetricProfile['usage'] }) {
  const view = useTableView(rows, {
    search: (u) => `${u.place} ${u.kind} ${u.version} ${u.last}`,
    filters: [{ id: 'kind', label: 'Loại', value: (u) => u.kind }],
    sorts: [
      { id: 'place', value: (u) => u.place },
      { id: 'kind', value: (u) => u.kind },
      { id: 'version', value: (u) => u.version },
      { id: 'last', value: (u) => u.last },
    ],
    pageSize: 50,
  });
  return (
    <>
      <TableToolbar view={view} placeholder="Tìm nơi dùng…" searchLabel="Tìm nơi dùng" />
      <RecordTable
        view={view}
        className={TABLE}
        rowClassName={ROW}
        rowKey={(u) => `${u.place}-${u.kind}`}
        columns={[
          { id: 'place', header: 'Nơi dùng', cell: (u: UsageRow) => u.place },
          { id: 'kind', header: 'Loại', cell: (u: UsageRow) => u.kind },
          { id: 'version', header: 'Phiên bản', cell: (u: UsageRow) => u.version },
          { id: 'last', header: 'Lần cuối', cell: (u: UsageRow) => u.last },
        ].map((column) => ({ ...column, headerClassName: HEAD, className: CELL }))}
      />
    </>
  );
}

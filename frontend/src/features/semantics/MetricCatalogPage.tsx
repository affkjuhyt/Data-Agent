import { useMemo, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { DetailPanel } from '../../design-system/DetailPanel';
import { ManagePage } from '../../design-system/ManagePage';
import { Segmented } from '../../design-system/Segmented';
import { useToast } from '../../design-system/Toast';
import { PageHeader } from '../../components/shell/PageHeader';
import { Icon } from '../../design-system/Icon';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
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
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { CreateMetricDialog } from './CreateMetricDialog';
import { MetricTreeList } from './MetricTreeList';
import { LinkButton } from '../../components/shell/AppLink';

/*
 * The metric catalogue (UC-07-01), pattern A: every metric with its code, version, certification
 * and who uses it; the one opened shows its definition and lineage, versions, usage and quality
 * beside the table. Editing a definition is its own page (Chỉ số · Định nghĩa).
 */
type Tab = 'definition' | 'versions' | 'usage' | 'quality';

const STATUS = {
  certified: { label: 'Chứng nhận', tone: 'success' },
  draft: { label: 'Nháp', tone: 'warning' },
} as const;
const VERSION = {
  certified: <StatusChip tone="success">Chứng nhận</StatusChip>,
  draft: <StatusChip tone="warning">Nháp</StatusChip>,
  archived: <Badge tone="neutral">Lưu trữ</Badge>,
};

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
    search: (m) => `${m.code} ${m.name} ${m.domain}`,
    filters: [
      { id: 'status', label: 'Trạng thái', value: (m) => STATUS[m.status].label },
      // MetricView has no domain (PROPOSAL): a metric without one adds no empty value.
      { id: 'domain', label: 'Domain', value: (m) => m.domain },
    ],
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
        description="Định nghĩa dùng chung trên bảng của kho đã nối: hỏi bằng lời, kéo thả hay agent đều tính theo cùng công thức."
      />
      <ManagePage
        view={view}
        noun="chỉ số"
        searchPlaceholder="Tìm mã, tên hoặc domain"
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
          { kind: 'separator' },
          { label: 'Ngừng dùng', danger: true, onSelect: () => setRetiring(m) },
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
          byTree && tree.data ? (
            <MetricTreeList
              metrics={view.rows}
              identities={tree.data}
              render={(m) => (
                <button
                  key={m.id}
                  type="button"
                  aria-current={m.id === id ? 'true' : undefined}
                  onClick={() => setOpenId(m.id)}
                  className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-muted aria-[current=true]:bg-muted"
                >
                  <span className="font-mono text-[12px]">
                    {m.code} v{m.version}
                  </span>
                  <span className="min-w-0 flex-1 truncate">{m.name}</span>
                  <StatusChip tone={STATUS[m.status].tone}>{STATUS[m.status].label}</StatusChip>
                </button>
              )}
            />
          ) : undefined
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
          { header: 'Domain', cell: (m) => m.domain || '—' },
          {
            header: 'Dùng bởi',
            cell: (m) => <span className="text-muted-foreground">{m.usage_text || '—'}</span>,
          },
          {
            header: 'Trạng thái',
            cell: (m) => (
              <StatusChip tone={STATUS[m.status].tone}>{STATUS[m.status].label}</StatusChip>
            ),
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
        error={retire.error?.message}
        onConfirm={() => retiring && retire.run(retiring)}
        onCancel={() => setRetiring(null)}
      >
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

  const ask = (p: MetricProfile) => {
    // The ask page reads ?q= once and asks it, as from Trang chủ.
    window.history.replaceState(
      null,
      '',
      `/analysis/ask?q=${encodeURIComponent(`Giải thích chỉ số ${p.code}`)}`,
    );
    navigate('analysis', 'ASK');
  };

  return (
    <AsyncRegion state={profile} what="chỉ số">
      {(p) => (
        <div className="flex flex-col gap-da-md">
          <div className="flex items-start gap-da-md">
            <div className="flex min-w-0 flex-1 flex-col gap-da-xs">
              <h2 className="flex items-center gap-[10px] text-[18px] font-semibold leading-7">
                {p.name}
                <StatusChip tone={STATUS[p.status].tone}>{STATUS[p.status].label}</StatusChip>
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
      {profile.lineage.length > 0 && (
        <Card title="Lineage">
          <ol aria-label="Lineage" className="flex items-stretch gap-da-xs max-[1279px]:flex-wrap">
            {profile.lineage.map((l, i) => (
              <li key={`${i}-${l.title}`} className="flex items-center gap-da-xs">
                {i > 0 && <Icon name="chevron-right" className="text-muted-foreground" />}
                {l.open ? (
                  <Button
                    kind="ghost"
                    onClick={() => navigate('data', l.open!.page, l.open!.id)}
                    className={cn(
                      'h-auto w-[136px] flex-col gap-[2px] rounded-md border px-da-sm py-da-sm text-left',
                      l.current ? 'border-primary bg-card' : 'border-border bg-subtle',
                    )}
                  >
                    <LineageBody node={l} />
                  </Button>
                ) : (
                  <span
                    className={cn(
                      'flex w-[136px] flex-col gap-[2px] rounded-md border px-da-sm py-da-sm',
                      l.current ? 'border-primary bg-card' : 'border-border bg-subtle',
                    )}
                  >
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

function LineageBody({ node }: { node: MetricProfile['lineage'][number] }) {
  return (
    <>
      <span className="text-muted-foreground da-overline">{node.kind}</span>
      <span className={cn('da-body-small', node.current ? 'text-primary' : 'text-foreground')}>
        {node.title}
      </span>
      {node.detail && (
        <span className="break-all text-muted-foreground da-mono">{node.detail}</span>
      )}
    </>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-da-md rounded-md border border-border bg-card p-da-md">
      <h2 className="text-foreground da-heading-3">{title}</h2>
      {children}
    </section>
  );
}

const VERSION_LABEL = { certified: 'Chứng nhận', draft: 'Nháp', archived: 'Lưu trữ' } as const;

function VersionTable({ versions }: { versions: MetricProfile['versions'] }) {
  const view = useTableView(versions, {
    search: (v) => `v${v.version} ${v.change} ${v.effective} ${VERSION_LABEL[v.status]}`,
    filters: [{ id: 'status', label: 'Trạng thái', value: (v) => VERSION_LABEL[v.status] }],
    sorts: [
      { id: 'version', value: (v) => v.version },
      { id: 'change', value: (v) => v.change },
      { id: 'effective', value: (v) => v.effective },
      { id: 'status', value: (v) => VERSION_LABEL[v.status] },
    ],
    pageSize: 50,
  });
  return (
    <>
      <TableToolbar view={view} placeholder="Tìm phiên bản…" searchLabel="Tìm phiên bản chỉ số" />
      <table className="w-full border-collapse overflow-hidden rounded-md border border-border da-body-small">
        <thead>
          <tr className="border-b border-border bg-subtle text-left text-muted-foreground da-caption">
            <SortableTh view={view} column="version" className="px-da-sm py-da-sm font-normal">
              Phiên bản
            </SortableTh>
            <SortableTh view={view} column="change" className="px-da-sm py-da-sm font-normal">
              Thay đổi
            </SortableTh>
            <SortableTh view={view} column="effective" className="px-da-sm py-da-sm font-normal">
              Hiệu lực
            </SortableTh>
            <SortableTh view={view} column="status" className="px-da-sm py-da-sm font-normal">
              Trạng thái
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((v) => (
            <tr key={v.version} className="border-b border-border text-foreground last:border-b-0">
              <td className="px-da-sm py-[7px]">{`v${v.version}`}</td>
              <td className="px-da-sm py-[7px]">{v.change}</td>
              <td className="px-da-sm py-[7px]">{v.effective}</td>
              <td className="px-da-sm py-[7px]">{VERSION[v.status]}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <TablePager view={view} />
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
      <table className="w-full border-collapse overflow-hidden rounded-md border border-border da-body-small">
        <thead>
          <tr className="border-b border-border bg-subtle text-left text-muted-foreground da-caption">
            <SortableTh view={view} column="place" className="px-da-sm py-da-sm font-normal">
              Nơi dùng
            </SortableTh>
            <SortableTh view={view} column="kind" className="px-da-sm py-da-sm font-normal">
              Loại
            </SortableTh>
            <SortableTh view={view} column="version" className="px-da-sm py-da-sm font-normal">
              Phiên bản
            </SortableTh>
            <SortableTh view={view} column="last" className="px-da-sm py-da-sm font-normal">
              Lần cuối
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((u) => (
            <tr
              key={`${u.place}-${u.kind}`}
              className="border-b border-border text-foreground last:border-b-0"
            >
              <td className="px-da-sm py-[7px]">{u.place}</td>
              <td className="px-da-sm py-[7px]">{u.kind}</td>
              <td className="px-da-sm py-[7px]">{u.version}</td>
              <td className="px-da-sm py-[7px]">{u.last}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <TablePager view={view} />
    </>
  );
}

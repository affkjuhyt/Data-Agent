import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { Menu } from '../../design-system/Menu';
import { Notice } from '../../design-system/Notice';
import { StatusChip } from '../../design-system/StatusChip';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { Tabs } from '../../design-system/Tabs';
import { useToast } from '../../design-system/Toast';
import { Tooltip } from '../../design-system/Tooltip';
import { formatDate } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import {
  certifyKnowledgeVersion,
  getKnowledgePage,
  listKnowledgePageVersions,
  submitKnowledgeVersion,
  type KnowledgeClaim,
  type KnowledgePage,
  type KnowledgePageVersion,
} from '../../lib/v1/knowledge';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { MarkdownContent } from '../ask/components/MarkdownContent';
import { KnowledgeEditorDialog } from './KnowledgeEditorDialog';
import { KnowledgeLibraryPage } from './KnowledgeLibraryPage';
import { KIND_LABEL, pageState } from './knowledgeLabels';
import { RetirePageDialog } from './RetirePageDialog';
import { SubjectRequests } from '../inbox/SubjectRequests';
import { Table } from '../../design-system/Table';

/*
 * Trang tri thức: KNOWLEDGE lists the pages, KNOWLEDGE/:id reads one (pattern G). The reader shows
 * the served (certified) version; figures in its summary are filled by the system from a query
 * under the reader's permissions, never written by the model. A newer version on its way (draft,
 * waiting for review, reviewed) is announced above, with the step it needs next.
 */
type Tab = 'content' | 'versions' | 'links' | 'policy';
type Step = Pick<KnowledgePageVersion, 'id' | 'version'>;
const OPEN_OR_RETURNED: KnowledgePageVersion['status'][] = ['draft', 'pending_review', 'rejected'];

const VERSION_STATUS: Record<KnowledgePageVersion['status'], string> = {
  draft: 'Nháp',
  pending_review: 'Chờ duyệt',
  reviewed: 'Đã duyệt, chờ chứng nhận',
  certified: 'Đang phục vụ',
  superseded: 'Đã thay',
  rejected: 'Bị trả lại',
};

export default function KnowledgePageView() {
  const { routeId } = useAppState();
  return routeId ? (
    <>
      <SubjectRequests subjectKind="knowledge_page" subjectId={routeId} />
      <Reader key={routeId} id={routeId} />
    </>
  ) : (
    <KnowledgeLibraryPage />
  );
}

function Reader({ id }: { id: string }) {
  const { navigate } = useAppState();
  const toast = useToast();
  const canWrite = useCapabilities().has('steward');
  const page = useV1(['getKnowledgePage', id], () => getKnowledgePage(id));
  const versions = useV1(['listKnowledgePageVersions', id], () => listKnowledgePageVersions(id));
  const [dialog, setDialog] = useState<'edit' | 'retire' | null>(null);
  const step = useV1Mutation(
    ({ version, action }: { version: Step; action: 'submit' | 'certify' }) =>
      action === 'submit'
        ? submitKnowledgeVersion(version.id)
        : certifyKnowledgeVersion(version.id),
    {
      invalidates: [['getKnowledgePage'], ['listKnowledgePageVersions'], ['listKnowledgePages']],
      onSuccess: (_, { version, action }) =>
        toast({
          tone: 'success',
          message:
            action === 'submit'
              ? `Đã gửi duyệt v${version.version}. Người sở hữu trang duyệt ở mục Chờ bạn.`
              : `Đã chứng nhận v${version.version}. Trang phục vụ phiên bản này.`,
        }),
      onError: (e) => toast({ tone: 'error', message: e.message }),
    },
  );

  const p = page.data;
  const retired = p?.status === 'retired';
  const latest = [...(versions.data?.items ?? [])].sort((a, b) => b.version - a.version)[0];
  // A reviewed version is already the served one (the review publishes it); what comes after it
  // is a draft, one waiting for review, or one sent back.
  const coming =
    latest && OPEN_OR_RETURNED.includes(latest.status) && latest.id !== p?.version_id
      ? latest
      : null;
  // One draft or waiting version per page (a unique index): the next edit waits for it.
  const blocked = coming !== null && coming.status !== 'rejected';
  const state = p ? pageState(p) : null;

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Trang tri thức', p?.title ?? '']}
        title={
          p ? (
            <span className="flex items-center gap-[10px]">
              {p.title}
              {state?.tone && <StatusChip tone={state.tone}>{state.label}</StatusChip>}
              {p.external_source && <Badge tone="warning">Nguồn ngoài</Badge>}
            </span>
          ) : (
            'Trang tri thức'
          )
        }
        description={p ? headline(p) : undefined}
        actions={
          <>
            <Button kind="ghost" onClick={() => navigate('data', 'KNOWLEDGE')}>
              Danh sách trang
            </Button>
            {p && canWrite && !retired && (
              <>
                <Menu
                  label={`Thao tác khác với ${p.title}`}
                  items={[
                    { label: 'Ngừng trang', danger: true, onSelect: () => setDialog('retire') },
                  ]}
                />
                <Button kind="primary" disabled={blocked} onClick={() => setDialog('edit')}>
                  Sửa trang
                </Button>
              </>
            )}
          </>
        }
      />
      <div className="flex min-h-0 flex-1 flex-col gap-da-lg px-da-3xl pb-da-2xl pt-da-xl">
        {p && !retired && p.version_status === 'reviewed' && p.version_id && (
          <Notice
            tone="info"
            action={
              canWrite && (
                <Button
                  kind="secondary"
                  size="sm"
                  loading={step.pending}
                  onClick={() =>
                    step.run({
                      version: { id: p.version_id!, version: p.version },
                      action: 'certify',
                    })
                  }
                >
                  Chứng nhận
                </Button>
              )
            }
          >
            v{p.version} đang phục vụ, chưa chứng nhận. Người chứng nhận phải khác người viết và
            người duyệt.
          </Notice>
        )}
        {coming && !retired && (
          <ComingVersion
            version={coming}
            canWrite={canWrite}
            busy={step.pending}
            onSubmit={() => step.run({ version: coming, action: 'submit' })}
          />
        )}
        <AsyncRegion state={page} what="trang tri thức">
          {(loaded) => <Body page={loaded} />}
        </AsyncRegion>
      </div>
      {dialog === 'edit' && p && <KnowledgeEditorDialog page={p} onClose={() => setDialog(null)} />}
      <RetirePageDialog
        page={dialog === 'retire' && p ? p : null}
        onClose={() => setDialog(null)}
      />
    </div>
  );
}

function headline(page: KnowledgePage): string {
  const valid = page.claims.filter((c) => c.status === 'valid').length;
  const expired = page.claims.length - valid;
  const served = page.certified_at
    ? `v${page.version} chứng nhận ${formatDate(page.certified_at)}${page.certified_by_name ? ` bởi ${page.certified_by_name}` : ''}`
    : page.version_id
      ? `v${page.version} đang phục vụ`
      : 'Chưa có phiên bản đang phục vụ';
  const claims = `${valid} khẳng định còn hiệu lực${expired > 0 ? `, ${expired} hết hiệu lực` : ''}`;
  return `${KIND_LABEL[page.kind]}. ${served}. ${claims}.`;
}

/** A version after the served one: its state, and the step the writer takes next. */
function ComingVersion({
  version,
  canWrite,
  busy,
  onSubmit,
}: {
  version: KnowledgePageVersion;
  canWrite: boolean;
  busy: boolean;
  onSubmit: () => void;
}) {
  const byStatus: Partial<Record<KnowledgePageVersion['status'], string>> = {
    draft: `Bản nháp v${version.version} chưa gửi duyệt. Gửi duyệt hoặc chờ xong mới viết được bản tiếp.`,
    pending_review: `v${version.version} đang chờ người sở hữu trang duyệt ở mục Chờ bạn.`,
    rejected: `v${version.version} bị trả lại. Sửa trang để viết phiên bản mới.`,
  };
  const text = byStatus[version.status];
  return (
    <Notice
      tone={version.status === 'rejected' ? 'warning' : 'info'}
      action={
        canWrite &&
        version.status === 'draft' && (
          <Button kind="secondary" size="sm" loading={busy} onClick={onSubmit}>
            Gửi duyệt
          </Button>
        )
      }
    >
      {text}
      {version.change_note ? ` Ghi chú: ${version.change_note}` : ''}
    </Notice>
  );
}

function Body({ page }: { page: KnowledgePage }) {
  const [tab, setTab] = useState<Tab>('content');
  return (
    <div className="flex min-h-0 flex-1 gap-da-xl">
      <div className="flex min-w-0 flex-1 flex-col gap-da-lg">
        <Tabs<Tab>
          label="Nội dung trang"
          value={tab}
          onChange={setTab}
          items={[
            { value: 'content', label: 'Nội dung' },
            { value: 'versions', label: 'Phiên bản', count: page.latest_version },
            { value: 'links', label: 'Liên kết', count: page.links.length },
            { value: 'policy', label: 'Chính sách' },
          ]}
        />
        {tab === 'content' && <Content page={page} />}
        {tab === 'versions' && <Versions pageId={page.id} />}
        {tab === 'links' && <LinksCard page={page} />}
        {tab === 'policy' && <PolicyCard page={page} />}
      </div>
      <aside className="flex w-[272px] shrink-0 flex-col gap-da-lg max-[1279px]:hidden">
        <PolicyCard page={page} />
        <LinksCard page={page} />
      </aside>
    </div>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-da-lg rounded-md border border-border bg-card p-da-xl">
      <h2 className="text-foreground da-heading-3">{title}</h2>
      {children}
    </section>
  );
}

function Content({ page }: { page: KnowledgePage }) {
  const valid = page.claims.filter((c) => c.status === 'valid').length;
  const figures = page.summary.some((segment) => 'figure' in segment);
  return (
    <>
      <Card title="Tóm tắt">
        <p className="max-w-[640px] text-foreground da-body-small">
          {page.summary.map((segment, i) =>
            'figure' in segment ? (
              <Tooltip
                key={i}
                content={`Điền từ lượt truy vấn ${segment.query_run_id}, nguồn ${segment.source_title}`}
              >
                <Button
                  kind="ghost"
                  size="sm"
                  className="h-auto px-0 py-0 text-info da-body-strong underline-offset-2 hover:underline"
                >
                  {segment.figure}
                </Button>
              </Tooltip>
            ) : (
              <span key={i}>{segment.text}</span>
            ),
          )}
        </p>
        {figures && (
          <p className="max-w-[640px] text-muted-foreground da-caption">
            Số màu xanh do hệ thống điền từ truy vấn lúc mở trang, không do mô hình viết; trỏ vào số
            để xem lượt truy vấn và nguồn.
          </p>
        )}
      </Card>
      {page.body && (
        <Card title="Nội dung">
          <div className="max-w-[720px]">
            <MarkdownContent text={page.body} />
          </div>
        </Card>
      )}
      {page.claims.length > 0 && (
        <Card title={`Khẳng định (${valid} còn hiệu lực)`}>
          <ClaimsTable claims={page.claims} />
        </Card>
      )}
    </>
  );
}

function ClaimsTable({ claims }: { claims: KnowledgeClaim[] }) {
  const view = useTableView(claims, {
    search: (row) => `${row.text} ${row.source_title} ${row.source_detail}`,
    filters: [
      {
        id: 'status',
        label: 'Trạng thái',
        value: (row) => row.status,
        text: (status) => (status === 'expired' ? 'Hết hạn' : 'Hiệu lực'),
      },
    ],
    sorts: [
      { id: 'text', value: (row) => row.text },
      { id: 'source', value: (row) => row.source_title },
      { id: 'valid', value: (row) => row.valid_text },
    ],
    pageSize: 50,
  });
  return (
    <div className="flex flex-col gap-da-md">
      <TableToolbar view={view} placeholder="Tìm khẳng định…" searchLabel="Tìm khẳng định" />
      <Table className="w-full border-collapse overflow-hidden rounded-md border border-border">
        <thead>
          <tr className="border-b border-border bg-subtle text-left text-muted-foreground da-caption">
            <SortableTh view={view} column="text" className="px-da-lg py-da-md font-normal">
              Khẳng định
            </SortableTh>
            <SortableTh view={view} column="source" className="px-da-lg py-da-md font-normal">
              Nguồn
            </SortableTh>
            <SortableTh
              view={view}
              column="valid"
              className="w-[160px] px-da-lg py-da-md font-normal"
            >
              Hiệu lực
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((c) => {
            const expired = c.status === 'expired';
            return (
              <tr key={c.text} className="border-b border-border last:border-b-0 da-body-small">
                <td
                  className={cn(
                    'px-da-lg py-[10px]',
                    expired ? 'text-muted-foreground' : 'text-foreground',
                  )}
                >
                  {c.text}
                </td>
                <td className="px-da-lg py-[10px]">
                  <p className="text-foreground da-body-strong">{c.source_title}</p>
                  <p className="text-muted-foreground da-caption">{c.source_detail}</p>
                </td>
                <td className="px-da-lg py-[10px]">
                  {/* Only an expired claim is marked: the rest are in force. */}
                  <span className={expired ? 'text-muted-foreground' : 'text-foreground'}>
                    {c.valid_text}
                  </span>
                  {expired && (
                    <span className="mt-1 block">
                      <StatusChip tone="neutral">Hết hạn</StatusChip>
                    </span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </Table>
      <TablePager view={view} />
    </div>
  );
}

function Versions({ pageId }: { pageId: string }) {
  const versions = useV1(['listKnowledgePageVersions', pageId], () =>
    listKnowledgePageVersions(pageId),
  );
  return (
    <Card title="Phiên bản">
      <AsyncRegion state={versions} what="phiên bản">
        {(page) => (
          <ul className="flex flex-col">
            {[...page.items]
              .sort((a, b) => b.version - a.version)
              .map((v) => (
                <li
                  key={v.id}
                  className="flex items-start gap-[10px] border-b border-border py-2 last:border-b-0"
                >
                  <span className="w-[30px] text-foreground da-mono">v{v.version}</span>
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="text-foreground da-body-small">
                      {v.change_note ??
                        (v.change_size === 'major' ? 'Thay đổi lớn' : 'Thay đổi nhỏ')}
                    </span>
                    <span className="text-muted-foreground da-caption">
                      {formatDate(v.created_at)}
                    </span>
                  </span>
                  <span
                    className={cn(
                      'whitespace-nowrap da-caption',
                      v.status === 'certified' ? 'text-foreground' : 'text-muted-foreground',
                    )}
                  >
                    {VERSION_STATUS[v.status] ?? v.status}
                  </span>
                </li>
              ))}
          </ul>
        )}
      </AsyncRegion>
    </Card>
  );
}

function PolicyCard({ page }: { page: KnowledgePage }) {
  return (
    <Card title="Chính sách trang">
      <dl className="flex flex-col gap-da-lg">
        {[
          ['Data Space nguồn', page.policy.data_spaces_text],
          ['Mức phân loại', page.policy.classification],
          ['Người xem', page.policy.viewer_rule],
        ].map(([label, value]) => (
          <div key={label} className="flex flex-col gap-[2px]">
            <dt className="text-muted-foreground da-caption">{label}</dt>
            <dd className="text-foreground da-body-small">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="text-muted-foreground da-caption">
        Chính sách tính lại khi một nguồn đổi quyền; thiếu quyền thì trang bị ẩn cả ở mục lục.
      </p>
    </Card>
  );
}

function LinksCard({ page }: { page: KnowledgePage }) {
  const { navigate } = useAppState();
  return (
    <Card title="Liên kết">
      {page.links.length === 0 ? (
        <p className="text-muted-foreground da-body-small">Chưa có liên kết.</p>
      ) : (
        <ul className="flex flex-col gap-da-lg">
          {page.links.map((l) => (
            <li key={`${l.direction}-${l.title}`} className="flex items-start gap-da-md da-caption">
              <span className="w-7 shrink-0 text-muted-foreground">
                {l.direction === 'out' ? 'Đi' : 'Đến'}
              </span>
              {l.page_id ? (
                <Button
                  wrap
                  kind="ghost"
                  size="sm"
                  onClick={() => navigate('data', 'KNOWLEDGE', l.page_id ?? undefined)}
                  className="h-auto px-0 py-0 text-left text-foreground underline-offset-2 hover:underline"
                >
                  {l.title}
                </Button>
              ) : (
                <span className="text-foreground">{l.title}</span>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

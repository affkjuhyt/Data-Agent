import { useState } from 'react';
import { LinkButton } from '../../components/shell/AppLink';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { AccessDenied, forbiddenOf } from '../access/AccessDenied';
import { Button } from '../../design-system/Button';
import { Notice } from '../../design-system/Notice';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { formatDate } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import { EditMetricDraftDialog } from './EditMetricDraftDialog';
import { MetricTree } from './MetricTree';
import {
  createMetricDraft,
  getMetric,
  previewMetricVersion,
  type MetricDetail,
  type MetricVersion,
} from '../../lib/v1/metrics';
import { listMetrics } from '../../lib/v1/api';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { SubjectRequests } from '../inbox/SubjectRequests';
import { Table } from '../../design-system/Table';

/*
 * "P07 · Chỉ số · Định nghĩa" (2301:19011, UC-07-01): one metric of the context layer. The
 * definition of the version shown (by default the one in use), who owns and uses it, and its
 * versions on the right. A certified version is never edited in place: "Sửa" opens the draft
 * (or creates one from the version in use). A draft already on screen is edited on that row,
 * then backtested on six periods before its owner can certify it.
 */
type Tone = 'success' | 'warning' | 'info' | 'idle' | 'error';

const VERSION_STATUS: Record<MetricVersion['status'], { label: string; tone: Tone }> = {
  certified: { label: 'Đang dùng', tone: 'success' },
  superseded: { label: 'Đã thay', tone: 'idle' },
  draft: { label: 'Nháp', tone: 'warning' },
  testing: { label: 'Đang chạy thử', tone: 'info' },
  pending_review: { label: 'Chờ chứng nhận', tone: 'info' },
  broken: { label: 'Hỏng', tone: 'error' },
};

const DIRECTION: Record<MetricVersion['direction'], string> = {
  higher_better: 'Cao hơn là tốt',
  lower_better: 'Thấp hơn là tốt',
  neutral: 'Không có chiều tốt',
};

const PERIOD: Record<MetricVersion['period_semantics'], string> = {
  end_of_period: 'Số cuối kỳ',
  sum_over_period: 'Tổng trong kỳ',
  average_over_period: 'Trung bình trong kỳ',
};

const GRAIN: Record<MetricVersion['time_grain'], string> = {
  day: 'theo ngày nghiệp vụ',
  month: 'theo tháng',
  quarter: 'theo quý',
  year: 'theo năm',
};

const monthYear = (iso: string) => formatDate(iso).slice(3);

export default function MetricPage() {
  const { routeId } = useAppState();
  // Opened from the rail without an id, the page shows the first metric of the list.
  const list = useV1(['listMetrics', routeId], routeId ? null : listMetrics);
  const id = routeId || list.data?.items[0]?.id;
  const metric = useV1(['getMetric', id], id ? () => getMetric(id) : null);
  const forbidden = forbiddenOf(metric.error);
  if (forbidden) return <AccessDenied access={forbidden} />;
  return (
    <>
      <SubjectRequests subjectKind="metric" subjectId={id} />
      <AsyncRegion state={metric} what="chỉ số">
        {(m) => <MetricBody key={m.id} metric={m} />}
      </AsyncRegion>
    </>
  );
}

function MetricBody({ metric }: { metric: MetricDetail }) {
  const toast = useToast();
  const { navigate } = useAppState();
  const inUse = metric.versions.find((v) => v.status === 'certified');
  const draft = metric.versions.find((v) => v.status === 'draft' || v.status === 'testing');
  const [shownId, setShownId] = useState(inUse?.id ?? metric.versions[0]?.id);
  const [editing, setEditing] = useState(false);
  const shown = metric.versions.find((v) => v.id === shownId) ?? inUse ?? metric.versions[0];
  // Only a version still in draft is written in place. testing has already left the editor.
  const editingDraft = shown?.status === 'draft';
  const stewards = useTableView(metric.stewardship, {
    search: (row) => `${row.role} ${row.who} ${row.note}`,
    filters: [{ id: 'role', label: 'Vai trò', value: (row) => row.role }],
    sorts: [
      { id: 'role', value: (row) => row.role },
      { id: 'who', value: (row) => row.who },
      { id: 'note', value: (row) => row.note },
    ],
    pageSize: 50,
  });

  const createDraft = useV1Mutation(
    (from: MetricVersion) => createMetricDraft(metric.id, from, 'Bản nháp mới'),
    {
      invalidates: [['getMetric']],
      onSuccess: (created) => {
        toast({ tone: 'success', message: `Đã tạo bản nháp v${created.version}` });
        setShownId(created.id);
      },
    },
  );
  const runPreview = useV1Mutation((version: MetricVersion) => previewMetricVersion(version.id), {
    invalidates: [['getMetric']],
    onSuccess: (_, version) =>
      toast({ tone: 'info', message: `Đang chạy thử v${version.version} trên 6 kỳ` }),
  });
  const busy = createDraft.pending ? 'draft' : runPreview.pending ? 'preview' : null;
  // One notice for both actions; starting either clears the other's failure.
  const error = (createDraft.error ?? runPreview.error)?.message;

  const edit = () => {
    if (editingDraft) {
      setEditing(true);
      return;
    }
    if (draft) {
      setShownId(draft.id);
      return;
    }
    if (!inUse) return;
    runPreview.reset();
    createDraft.run(inUse);
  };

  const preview = (version: MetricVersion) => {
    createDraft.reset();
    runPreview.run(version);
  };

  const titleStatus = inUse
    ? { label: 'Đã chứng nhận', tone: 'success' as const }
    : { label: 'Chưa chứng nhận', tone: 'warning' as const };

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Chỉ số', metric.code]}
        title={
          <span className="flex items-center gap-[10px]">
            {shown ? `${shown.display_name} · ${metric.code}` : metric.code}
            <StatusChip tone={titleStatus.tone}>{titleStatus.label}</StatusChip>
          </span>
        }
        description={[
          inUse
            ? `v${inUse.version} đang dùng · chứng nhận${inUse.certified_by_name ? ` bởi ${inUse.certified_by_name}` : ''}${inUse.certified_at ? ` ${formatDate(inUse.certified_at).slice(0, 5)}` : ''}`
            : 'Chưa có phiên bản được chứng nhận',
          metric.usage_text,
        ].join(' · ')}
        actions={
          <>
            {/* Following a metric is watching it (UC-08-01); Trang chủ shows what one follows. */}
            {inUse && (
              <LinkButton area="analyst" page="WATCH_NEW" id={metric.id} kind="ghost" icon="bell">
                Theo dõi
              </LinkButton>
            )}
            <Button loading={busy === 'draft'} disabled={busy !== null} onClick={edit}>
              {editingDraft && shown
                ? `Sửa bản nháp v${shown.version}`
                : draft
                  ? `Sửa → bản nháp v${draft.version}`
                  : 'Sửa → tạo bản nháp'}
            </Button>
          </>
        }
      />
      {error && (
        <div className="px-da-3xl pt-da-lg">
          <Notice tone="error">Không thực hiện được: {error}</Notice>
        </div>
      )}
      <div className="flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col pl-da-3xl pr-da-2xl">
          {shown && (
            <Definition
              version={shown}
              onPreview={shown.status === 'draft' ? () => preview(shown) : undefined}
              busy={busy === 'preview'}
            />
          )}
          <MetricTree
            madeOf={metric.made_of}
            partOf={metric.part_of}
            onOpen={(id) => navigate('data', 'METRIC', id)}
          />
          {/* PROPOSAL: the api does not send who looks after the metric; the block waits for it. */}
          {metric.stewardship.length > 0 && (
            <section className="flex flex-col gap-[10px] border-b border-border py-da-xl">
              <h2 className="text-foreground da-heading-3">Người phụ trách và chứng nhận</h2>
              <TableToolbar view={stewards} placeholder="Tìm vai trò…" searchLabel="Tìm vai trò" />
              <Table className="w-full border-collapse">
                <thead>
                  <tr className="border-b border-border text-left text-muted-foreground da-caption">
                    <SortableTh
                      view={stewards}
                      column="role"
                      className="w-[160px] px-da-lg py-da-md font-normal"
                    >
                      Vai trò
                    </SortableTh>
                    <SortableTh
                      view={stewards}
                      column="who"
                      className="px-da-lg py-da-md font-normal"
                    >
                      Người
                    </SortableTh>
                    <SortableTh
                      view={stewards}
                      column="note"
                      className="w-[300px] px-da-lg py-da-md font-normal"
                    >
                      Ghi chú
                    </SortableTh>
                  </tr>
                </thead>
                <tbody>
                  {stewards.rows.map((row) => (
                    <tr key={row.role} className="border-b border-border da-body-small">
                      <td className="px-da-lg py-da-md text-muted-foreground">{row.role}</td>
                      <td className="px-da-lg py-da-md text-foreground da-body-strong">
                        {row.who}
                      </td>
                      <td className="px-da-lg py-da-md text-foreground">{row.note}</td>
                    </tr>
                  ))}
                </tbody>
              </Table>
              <TablePager view={stewards} />
            </section>
          )}
        </div>
        <aside className="flex w-[340px] shrink-0 flex-col gap-[10px] border-l border-border bg-background px-da-2xl pt-[20px] max-[1279px]:hidden">
          <h2 className="text-foreground da-heading-3">Phiên bản</h2>
          <ul className="flex flex-col">
            {metric.versions.map((v) => {
              const look = VERSION_STATUS[v.status];
              return (
                <li key={v.id}>
                  <Button
                    wrap
                    kind="ghost"
                    size="sm"
                    type="button"
                    aria-current={v.id === shown?.id ? 'true' : undefined}
                    onClick={() => setShownId(v.id)}
                    className={cn(
                      'flex w-full items-center gap-[10px] border-b border-border py-[6px] text-left hover:bg-subtle',
                      v.id === shown?.id && 'bg-subtle',
                    )}
                  >
                    <span className="w-[30px] shrink-0 text-foreground da-mono">v{v.version}</span>
                    <span className="min-w-0 flex-1 text-foreground da-body-small">
                      {[v.change_note, v.status === 'draft' ? 'nháp' : monthYear(v.created_at)]
                        .filter(Boolean)
                        .join(' · ')}
                    </span>
                    <StatusChip tone={look.tone}>{look.label}</StatusChip>
                  </Button>
                </li>
              );
            })}
          </ul>
          <p className="text-foreground da-body-small">
            Sửa chỉ số đã chứng nhận luôn tạo bản nháp mới. Bản nháp sửa tại chỗ, chạy thử trên 6 kỳ
            và cần chủ sở hữu chứng nhận trước khi thay bản đang dùng.
          </p>
        </aside>
      </div>
      <EditMetricDraftDialog
        version={editing && editingDraft && shown ? shown : null}
        onClose={() => setEditing(false)}
        onSaved={(saved) => {
          toast({ tone: 'success', message: `Đã lưu bản nháp v${saved.version}` });
          setShownId(saved.id);
          setEditing(false);
        }}
      />
    </div>
  );
}

function Definition({
  version,
  onPreview,
  busy,
}: {
  version: MetricVersion;
  onPreview?: () => void;
  busy: boolean;
}) {
  const fields: [string, string][] = [
    ['Tên hiển thị', version.display_name],
    ['Đơn vị', `${version.unit ?? '—'}, ${version.decimals} chữ số thập phân`],
    ['Chiều tốt', DIRECTION[version.direction]],
  ];
  return (
    <section className="flex flex-col gap-[10px] border-b border-border py-da-xl">
      <div className="flex items-center gap-da-md">
        <h2 className="min-w-0 flex-1 text-foreground da-heading-3">
          Định nghĩa{version.status !== 'certified' ? ` · v${version.version}` : ''}
        </h2>
        {onPreview && (
          <Button size="sm" loading={busy} onClick={onPreview}>
            Chạy thử trên 6 kỳ
          </Button>
        )}
      </div>
      {/* What the figure includes and leaves out is what ends "whose revenue is right" (Elton,
          AN-07); a definition without it is said to be missing it, not left blank. */}
      {version.description ? (
        <p className="m-0 text-foreground da-body-small">{version.description}</p>
      ) : (
        <p className="m-0 text-muted-foreground da-caption">
          Chưa có mô tả: nên nói chỉ số gồm gì và không gồm gì (thuế, phí, hàng trả lại, nội bộ) để
          mọi người đọc cùng một con số.
        </p>
      )}
      <dl className="flex gap-da-lg">
        {fields.map(([label, value]) => (
          <Field key={label} label={label} value={value} />
        ))}
      </dl>
      <div className="flex flex-col gap-da-xs">
        <p className="text-muted-foreground da-caption">Công thức</p>
        <pre className="whitespace-pre-wrap rounded-sm border border-border bg-background px-da-lg py-[10px] text-foreground da-mono">
          {version.expression}
        </pre>
      </div>
      <dl className="flex gap-da-lg">
        <Field
          label="Kỳ"
          value={`${PERIOD[version.period_semantics]}, ${GRAIN[version.time_grain]}`}
        />
        <Field label="Chiều hợp lệ" value={version.dimension_labels.join(', ') || '—'} />
      </dl>
      {(version.filters_text.length > 0 || version.legal_basis) && (
        <dl className="flex gap-da-lg">
          {version.filters_text.length > 0 && (
            <Field label="Bộ lọc mặc định" value={version.filters_text.join('; ')} />
          )}
          {version.legal_basis && <Field label="Căn cứ" value={version.legal_basis} />}
        </dl>
      )}
    </section>
  );
}

/** A read-only value in the field frame of the design (label above, bordered box). */
function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-da-xs">
      <dt className="text-muted-foreground da-caption">{label}</dt>
      <dd className="truncate rounded-sm border border-border-strong px-[10px] py-[7px] text-foreground da-body-small">
        {value}
      </dd>
    </div>
  );
}

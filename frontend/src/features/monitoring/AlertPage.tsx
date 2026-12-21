import { useState } from 'react';
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  XAxis,
  YAxis,
} from 'recharts';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { EmptyState } from '../../design-system/EmptyState';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { StatusChip } from '../../design-system/StatusChip';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import {
  assignAlert,
  closeAlert,
  getAlert,
  investigateAlert,
  listAlerts,
  reopenAlert,
  type Alert,
} from '../../lib/v1/alerts';
import { listUsers } from '../../lib/v1/api';
import { listMonitors, muteMonitor } from '../../lib/v1/monitors';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { whenText } from './whenText';
import { Table } from '../../design-system/Table';

/*
 * "P08 · Cảnh báo · Chi tiết" (2271:16093, UC-08-02): one alert — the 30 days around it with the
 * days past the threshold shaded, the cause the Agent Phân tích attached and what each factor
 * contributed, and on the right its details, what happened since and how it ends. The person
 * pauses the monitor, hands the alert to someone else, or opens an investigation. An alert that
 * fired more than twice needs a note when it is closed (BR-124). Closing it as a false alarm needs
 * a note the agent learns from ("Đã đóng do báo nhầm", 2272:16850; AlertClose.kind). Opened from
 * the rail without an id, the page shows the newest open alert.
 */
type Dialog = 'assign' | 'resolve' | 'false_positive' | 'reopen' | null;

const STATUS = {
  open: { label: 'Đang cảnh báo', tone: 'error' },
  ack: { label: 'Đã xác nhận', tone: 'warning' },
  assigned: { label: 'Đã giao', tone: 'info' },
  closed: { label: 'Đã đóng', tone: 'idle' },
} as const;
const fmt = (n: number, digits = 1) => n.toFixed(digits).replace('.', ',');
const signed = (n: number) => `+${fmt(n, 2)}`;

export default function AlertPage() {
  const { routeId } = useAppState();
  const open = useV1(
    ['listAlerts', 'unresolved', routeId],
    routeId ? null : () => listAlerts('unresolved'),
  );
  // Opened with no id, the page shows the newest unresolved alert and then keeps it: an action
  // refreshes the unresolved list, whose first item is then another alert, and the page would
  // swap under the toast of what was just done to the first.
  const [pinned, setPinned] = useState<string>();
  const first = open.data?.items[0]?.id;
  if (!routeId && !pinned && first) setPinned(first);
  const id = routeId || pinned || first;
  const alert = useV1(['getAlert', id], id ? () => getAlert(id) : null);
  // Without the list there is no alert to wait for: say the list failed rather than draw nothing.
  if (!routeId && open.error)
    return (
      <AsyncRegion state={open} what="cảnh báo">
        {() => null}
      </AsyncRegion>
    );
  if (!routeId && !pinned && open.data && open.data.items.length === 0)
    return (
      <div className="px-da-3xl pt-da-2xl">
        <EmptyState
          title="Không có cảnh báo chưa đóng"
          description="Mọi theo dõi đang bình thường."
        />
      </div>
    );
  return (
    <AsyncRegion state={alert} what="cảnh báo">
      {(a) => <AlertBody key={a.id} alert={a} />}
    </AsyncRegion>
  );
}

function AlertBody({ alert }: { alert: Alert }) {
  const { navigate } = useAppState();
  const toast = useToast();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [note, setNote] = useState('');
  const [assignee, setAssignee] = useState<string | null>(null);
  const [showSql, setShowSql] = useState(false);
  // What is missing before a write (a note, a person) is caught here; a failed write is the
  // mutation's error.
  const [invalid, setInvalid] = useState<string>();
  const users = useV1(['listUsers', dialog === 'assign'], dialog === 'assign' ? listUsers : null);
  // AlertView names its monitor by id only; the monitor list names it by its metric. Always
  // loaded: a disabled observer of ['listMonitors'] lent its skipToken to the shared query, so
  // invalidating it after a pause left another screen's monitor list stale.
  const monitors = useV1(['listMonitors'], listMonitors);
  const monitorName =
    alert.monitor_name || monitors.data?.items.find((m) => m.id === alert.monitor_id)?.name || '';
  const closed = alert.status === 'closed';
  const status =
    closed && alert.close_kind === 'false_positive'
      ? { label: 'Đã đóng · báo nhầm', tone: 'idle' as const }
      : STATUS[alert.status];

  const action = useV1Mutation(
    ({ call }: { key: string; call: () => Promise<unknown>; message: string }) => call(),
    {
      // The watch list's state and the unresolved list change with the alert and its monitor.
      invalidates: [['getAlert'], ['listAlerts'], ['listMonitors']],
      onSuccess: (_, { message }) => {
        toast({ tone: 'success', message });
        setDialog(null);
        setNote('');
      },
    },
  );
  const investigation = useV1Mutation(() => investigateAlert(alert), {
    onSuccess: ({ workspace_id }) => navigate('analyst', 'SESSIONS', workspace_id),
  });
  const busy = action.pending
    ? (action.variables?.key ?? null)
    : investigation.pending
      ? 'investigate'
      : null;
  const error = invalid ?? action.error?.message ?? investigation.error?.message;
  // One message at a time, as when the page kept a single error.
  const clearErrors = () => {
    setInvalid(undefined);
    action.reset();
    investigation.reset();
  };

  const act = (key: string, call: () => Promise<unknown>, message: string) => {
    clearErrors();
    action.run({ key, call, message });
  };

  const close = (kind: 'resolved' | 'false_positive') => {
    if ((kind === 'false_positive' || alert.occurrences > 2) && !note.trim()) {
      setInvalid(
        kind === 'false_positive'
          ? 'Ghi vì sao đây là báo nhầm; agent học từ ghi chú này.'
          : 'Cảnh báo lặp hơn 2 lần cần ghi chú khi đóng (BR-124).',
      );
      return;
    }
    act(
      kind === 'resolved' ? 'resolve' : kind,
      () => closeAlert(alert.id, note.trim(), kind),
      kind === 'false_positive' ? `Đã đóng ${alert.code} do báo nhầm` : `Đã đóng ${alert.code}`,
    );
  };

  const investigate = () => {
    clearErrors();
    investigation.run();
  };

  // A2 pauses a monitor until it is resumed from the list; there is no end date.
  const mute = () => {
    act(
      'mute',
      () => muteMonitor(alert.monitor_id, true),
      `Đã tạm dừng ${monitorName || 'theo dõi'}`,
    );
  };

  const dialogOpen = (d: Dialog) => {
    clearErrors();
    setNote('');
    setDialog(d);
  };

  const total = alert.analysis?.factors.reduce((s, f) => s + f.contribution, 0) ?? 0;

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Phân tích', 'Cảnh báo', alert.code]}
        title={
          <span className="flex items-center gap-[10px]">
            {alert.title}
            <StatusChip tone={status.tone}>{status.label}</StatusChip>
          </span>
        }
        description={[
          `Bắt đầu ${whenText(alert.fired_at)}`,
          monitorName && `theo dõi “${monitorName}”`,
          alert.delivered_text && `đã gửi ${alert.delivered_text}`,
        ]
          .filter(Boolean)
          .join(' · ')}
        actions={
          closed ? (
            <Button
              loading={busy === 'reopen'}
              disabled={busy !== null}
              onClick={() => dialogOpen('reopen')}
            >
              Mở lại
            </Button>
          ) : (
            <>
              <Button
                kind="ghost"
                loading={busy === 'mute'}
                disabled={busy !== null}
                onClick={mute}
              >
                Tạm dừng theo dõi
              </Button>
              <Button disabled={busy !== null} onClick={() => dialogOpen('assign')}>
                Giao cho người khác
              </Button>
              <Button
                kind="primary"
                loading={busy === 'investigate'}
                disabled={busy !== null}
                onClick={investigate}
              >
                Mở điều tra
              </Button>
            </>
          )
        }
      />
      <div className="flex min-h-0 flex-1 max-[1023px]:flex-col">
        <div className="flex min-w-0 flex-1 flex-col px-da-3xl pb-da-2xl">
          {error && !dialog && (
            <div className="pt-da-lg">
              <Notice tone="error">Không thực hiện được: {error}</Notice>
            </div>
          )}
          {alert.closed && (
            <section className="flex flex-col gap-da-xs border-b border-border py-da-lg">
              <p className="text-foreground da-body">
                {alert.closed.by ? `${alert.closed.by} đóng` : 'Đã đóng'} lúc{' '}
                {whenText(alert.closed.at).replace(' hôm nay', '')}
                {alert.closed.note ? `: “${alert.closed.note}”` : '.'}
              </p>
              {alert.closed.agent_note && (
                <p className="text-muted-foreground da-body-small">{alert.closed.agent_note}</p>
              )}
            </section>
          )}
          {/* PROPOSAL: the series behind the alert; without it the api's summary says what changed. */}
          {alert.chart ? (
            <section className="flex flex-col gap-da-md border-b border-border py-da-xl">
              <div className="flex items-baseline gap-da-md">
                <h2 className="text-foreground da-heading-3">Giá trị 30 ngày</h2>
                <span className="ml-auto text-muted-foreground da-caption">
                  {alert.chart.metric_label} · {alert.chart.cutoff_text}
                </span>
              </div>
              <AlertChart chart={alert.chart} />
            </section>
          ) : (
            !alert.analysis &&
            alert.summary && (
              <section className="flex flex-col gap-da-md border-b border-border py-da-xl">
                <h2 className="text-foreground da-heading-3">Tóm tắt</h2>
                <p className="whitespace-pre-line text-foreground da-body">{alert.summary}</p>
              </section>
            )
          )}
          {/* F-20: the rules raised the alert; the model only says it in words, with its figures. */}
          {alert.explanation && (
            <section className="flex flex-col gap-da-md border-b border-border py-da-xl">
              <div className="flex items-baseline gap-da-md">
                <h2 className="text-foreground da-heading-3">Giải thích</h2>
                <span className="ml-auto text-muted-foreground da-caption">
                  Mô hình viết từ số của cảnh báo · nguyên nhân cần mở điều tra
                </span>
              </div>
              <p className="whitespace-pre-line text-foreground da-body">{alert.explanation}</p>
            </section>
          )}
          {alert.analysis && (
            <section className="flex flex-col gap-da-md border-b border-border py-da-xl">
              <div className="flex items-baseline gap-da-md">
                <h2 className="text-foreground da-heading-3">Nguyên nhân · Agent Phân tích</h2>
                <span className="ml-auto text-muted-foreground da-caption">
                  {alert.analysis.finished_text}
                </span>
              </div>
              <p className="text-foreground da-body">{alert.analysis.summary}</p>
              <FactorTable factors={alert.analysis.factors} total={total} />
              <div className="flex flex-wrap gap-da-lg da-body-small">
                <Button
                  kind="ghost"
                  size="sm"
                  aria-expanded={showSql}
                  onClick={() => setShowSql((v) => !v)}
                  className="h-auto px-0 py-0 text-primary underline-offset-2 hover:underline"
                >
                  {showSql ? 'Ẩn truy vấn' : 'Xem truy vấn'}
                </Button>
              </div>
              {showSql && (
                <pre className="overflow-x-auto rounded-md bg-subtle p-da-md text-foreground da-mono">
                  {alert.analysis.sql}
                </pre>
              )}
            </section>
          )}
        </div>
        <aside className="flex w-[340px] shrink-0 flex-col border-l border-border bg-background px-da-xl max-[1023px]:w-full max-[1023px]:border-l-0">
          <Side title="Chi tiết">
            <dl className="flex flex-col gap-da-sm da-body-small">
              {alert.details.map((d) => (
                <div key={d.label} className="flex gap-da-md">
                  <dt className="w-[110px] shrink-0 text-muted-foreground">{d.label}</dt>
                  <dd className={d.mono ? 'text-foreground da-mono' : 'text-foreground'}>
                    {d.value}
                  </dd>
                </div>
              ))}
            </dl>
          </Side>
          {/* PROPOSAL: AlertView has no history of the alert; the block waits for one. */}
          {alert.activity.length > 0 && (
            <Side title="Hoạt động">
              <ol className="flex flex-col gap-da-sm da-body-small">
                {alert.activity.map((a, i) => (
                  <li key={`${a.at}-${i}`} className="flex gap-da-lg">
                    <span className="w-10 shrink-0 text-muted-foreground da-mono">{a.at}</span>
                    <span className="text-foreground">{a.text}</span>
                  </li>
                ))}
              </ol>
            </Side>
          )}
          <Side title="Kết thúc cảnh báo">
            {alert.end_rule_text && (
              <p className="text-muted-foreground da-caption">{alert.end_rule_text}</p>
            )}
            {!closed && (
              <div className="flex flex-wrap gap-da-sm">
                <Button size="sm" disabled={busy !== null} onClick={() => dialogOpen('resolve')}>
                  Đánh dấu đã xử lý
                </Button>
                <Button
                  size="sm"
                  kind="ghost"
                  disabled={busy !== null}
                  onClick={() => dialogOpen('false_positive')}
                >
                  Đóng do báo nhầm
                </Button>
              </div>
            )}
          </Side>
        </aside>
      </div>
      <ConfirmDialog
        open={dialog === 'assign'}
        title={`Giao ${alert.code} cho người khác`}
        confirmLabel="Giao"
        tone="primary"
        cancelLabel="Quay lại"
        loading={busy === 'assign'}
        error={dialog === 'assign' ? error : undefined}
        onCancel={() => setDialog(null)}
        onConfirm={() => {
          const user = users.data?.items.find((u) => u.id === assignee);
          if (!user) {
            setInvalid('Chọn người nhận.');
            return;
          }
          act(
            'assign',
            () => assignAlert(alert.id, user.id),
            `Đã giao ${alert.code} cho ${user.display_name}`,
          );
        }}
      >
        <Select
          label="Người nhận"
          value={assignee}
          placeholder="Chọn người"
          onChange={setAssignee}
          options={(users.data?.items ?? [])
            .filter((u) => u.kind === 'person')
            .map((u) => ({ value: u.id, label: u.display_name }))}
        />
      </ConfirmDialog>
      <ConfirmDialog
        open={dialog === 'resolve' || dialog === 'false_positive' || dialog === 'reopen'}
        title={
          dialog === 'reopen'
            ? `Mở lại ${alert.code}?`
            : dialog === 'false_positive'
              ? `Đóng ${alert.code} do báo nhầm?`
              : `Đánh dấu ${alert.code} đã xử lý?`
        }
        confirmLabel={dialog === 'reopen' ? 'Mở lại' : 'Đóng cảnh báo'}
        tone="primary"
        cancelLabel="Quay lại"
        loading={busy === dialog}
        error={dialog ? error : undefined}
        onCancel={() => setDialog(null)}
        onConfirm={() => {
          if (dialog === 'reopen') {
            // A2 :reopen requires the reason; it is kept with the alert's history.
            if (!note.trim()) {
              setInvalid('Ghi vì sao mở lại.');
              return;
            }
            act('reopen', () => reopenAlert(alert.id, note.trim()), `Đã mở lại ${alert.code}`);
          } else if (dialog === 'resolve') close('resolved');
          else if (dialog === 'false_positive') close('false_positive');
        }}
      >
        <div className="flex flex-col gap-da-sm">
          <p>
            {dialog === 'reopen'
              ? 'Cảnh báo mở lại và vào lại hàng việc của người được giao.'
              : dialog === 'false_positive'
                ? 'Agent ghi nhớ điều bạn viết để lần sau giải thích đúng hơn; ngưỡng theo dõi giữ nguyên.'
                : 'Cảnh báo đóng lại; theo dõi vẫn chạy.'}
          </p>
          <label className="flex flex-col gap-da-xs">
            <span className="text-foreground da-label">
              {dialog === 'reopen' || dialog === 'false_positive'
                ? 'Lý do (bắt buộc)'
                : alert.occurrences <= 2
                  ? 'Ghi chú'
                  : 'Ghi chú (bắt buộc)'}
            </span>
            <textarea
              value={note}
              onChange={(e) => setNote(e.target.value)}
              rows={3}
              className="rounded-md border border-border-strong bg-card px-da-md py-da-sm text-foreground da-body-small"
            />
          </label>
        </div>
      </ConfirmDialog>
    </div>
  );
}

function AlertChart({ chart }: { chart: NonNullable<Alert['chart']> }) {
  const { series, threshold, breach_from, unit } = chart;
  const last = series[series.length - 1]?.date;
  return (
    <div
      className="h-[160px] w-full"
      role="img"
      aria-label={`Giá trị 30 ngày; vượt ${fmt(threshold)}${unit} từ ${breach_from.slice(8, 10)}/${breach_from.slice(5, 7)}`}
    >
      <ResponsiveContainer
        width="100%"
        height="100%"
        initialDimension={{ width: 800, height: 160 }}
      >
        <LineChart data={series} margin={{ top: 8, right: 140, bottom: 8, left: 0 }}>
          <CartesianGrid stroke="var(--border)" vertical={false} />
          <XAxis dataKey="date" hide />
          <YAxis
            stroke="var(--muted-foreground)"
            fontSize={11}
            axisLine={false}
            tickLine={false}
            width={40}
            domain={['auto', 'auto']}
            tickFormatter={(v: number) => `${fmt(v)}${unit}`}
          />
          <ReferenceArea x1={breach_from} x2={last} fill="var(--error-subtle)" fillOpacity={1} />
          <ReferenceLine y={threshold} stroke="var(--error)" strokeDasharray="6 4" />
          <Line
            dataKey="value"
            stroke="var(--primary)"
            strokeWidth={1.5}
            dot={false}
            isAnimationActive={false}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

function FactorTable({
  factors,
  total,
}: {
  factors: NonNullable<Alert['analysis']>['factors'];
  total: number;
}) {
  const view = useTableView(factors, {
    search: (f) => `${f.label} ${signed(f.contribution)}`,
    filters: [{ id: 'dir', label: 'Chiều', value: (f) => (f.contribution >= 0 ? 'Tăng' : 'Giảm') }],
    sorts: [
      { id: 'label', value: (f) => f.label },
      { id: 'contribution', value: (f) => f.contribution },
    ],
    pageSize: 50,
  });
  return (
    <>
      <TableToolbar view={view} placeholder="Tìm yếu tố…" searchLabel="Tìm yếu tố" />
      <Table className="w-full border-collapse da-body-small">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground da-caption">
            <SortableTh view={view} column="label" className="py-da-sm font-normal">
              Yếu tố
            </SortableTh>
            <SortableTh
              view={view}
              column="contribution"
              className="w-[106px] py-da-sm font-normal"
            >
              Đóng góp
            </SortableTh>
            <SortableTh view={view} className="w-[260px] py-da-sm font-normal">
              <span className="sr-only">Tỷ phần</span>
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((f) => (
            <tr key={f.label} className="border-b border-border text-foreground">
              <td className="py-[9px]">{f.label}</td>
              <td className="py-[9px] da-mono">{signed(f.contribution)}</td>
              <td className="py-[9px]">
                <span className="block h-2 w-full rounded-full bg-subtle">
                  <span
                    className="block h-full rounded-full bg-warning"
                    style={{ width: `${total ? (f.contribution / total) * 100 : 0}%` }}
                  />
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </Table>
      <TablePager view={view} />
    </>
  );
}

function Side({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-da-md border-b border-border py-da-xl">
      <h2 className="text-foreground da-heading-3">{title}</h2>
      {children}
    </section>
  );
}

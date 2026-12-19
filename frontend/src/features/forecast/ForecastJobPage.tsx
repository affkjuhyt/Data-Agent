import { useEffect, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { LinkButton } from '../../components/shell/AppLink';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { Card } from '../../design-system/Card';
import { Notice } from '../../design-system/Notice';
import { Radio } from '../../design-system/Radio';
import { RunStep } from '../../design-system/RunStep';
import { resolveHitl } from '../../lib/v1/api';
import {
  forecastEvents,
  getForecastJob,
  type ForecastAssumptionRequest,
  type ForecastJob,
  type ForecastJobStep,
} from '../../lib/v1/forecast';
import { useV1 } from '../../lib/v1/useV1';
import { NoForecastModel } from './NoForecastModel';
import { DataTable } from './parts';

/*
 * "P15 · Hỏi đáp · Dự báo đang tổng hợp" (2391:14495, UC-15-01): a forecast question with no
 * valid forecast is answered asynchronously. The answer card shows the understood intent, the
 * job's steps and an older, labelled forecast for the trend; on the right the forecasting agent
 * asks for the future value of an exogenous variable. While the job runs the page polls, and
 * once it is done it links to the result. Nothing unbacktested is shown (BR-159).
 */
const POLL_MS = 4000;

const STEP_STATE: Record<
  ForecastJobStep['state'],
  'done' | 'running' | 'pendingApproval' | 'waiting'
> = {
  done: 'done',
  running: 'running',
  needs_you: 'pendingApproval',
  pending: 'waiting',
};

/** The event stream's terminal status, when it has one. */
function followedStatus(events: { event: string; data: string }[]): 'done' | 'failed' | null {
  let outcome: 'done' | 'failed' | null = null;
  for (const event of events) {
    let status = '';
    try {
      status = String((JSON.parse(event.data || '{}') as { status?: string }).status ?? '');
    } catch {
      status = '';
    }
    if (event.event === 'error' || status === 'failed' || status === 'cancelled')
      outcome = 'failed';
    else if (event.event === 'done' || event.event === 'result' || status === 'ready')
      outcome = 'done';
  }
  return outcome;
}

export default function ForecastJobPage() {
  const { routeId } = useAppState();
  const [followed, setFollowed] = useState<'done' | 'failed' | null>(null);
  // While the job runs, it is read again every POLL_MS (TanStack Query pauses it while the tab is
  // hidden and stops it with the screen, which the setInterval here did not).
  const job = useV1(['getForecastJob', routeId], routeId ? () => getForecastJob(routeId) : null, {
    refetchInterval: (data) => (data?.status === 'running' && followed === null ? POLL_MS : false),
  });
  const running = job.data?.status === 'running' && followed === null;

  useEffect(() => {
    setFollowed(null);
  }, [routeId]);

  // The job resource is the snapshot; /events is how the page hears that training finished. A
  // failed read is left to the next one; the job above is still read.
  const events = useV1(
    ['forecastEvents', routeId],
    routeId && running ? () => forecastEvents(routeId) : null,
    { refetchInterval: POLL_MS, cache: false, keepPrevious: false },
  );
  useEffect(() => {
    const outcome = events.data ? followedStatus(events.data) : null;
    if (outcome) setFollowed(outcome);
  }, [events.data]);

  if (!routeId) return <NoForecastModel />;
  const shown = job.data
    ? followed
      ? {
          ...job.data,
          status: followed,
          forecast_id:
            followed === 'done' ? (job.data.forecast_id ?? job.data.id) : job.data.forecast_id,
          steps:
            followed === 'done'
              ? job.data.steps.map((step) => ({ ...step, state: 'done' as const }))
              : job.data.steps,
        }
      : job.data
    : undefined;
  return (
    <AsyncRegion state={{ ...job, data: shown }} what="việc dự báo">
      {(j) => <JobBody job={j} onChanged={job.reload} />}
    </AsyncRegion>
  );
}

function JobBody({ job, onChanged }: { job: ForecastJob; onChanged: () => void }) {
  const { navigate, openInbox } = useAppState();
  const done = job.status === 'done';
  const title = job.session?.title ?? `Việc dự báo · ${job.metric_name}`;
  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Phân tích', job.session ? 'Phiên' : 'Dự báo', title]}
        title={title}
        description={
          job.session
            ? `Phiên của ${job.session.owner_name} · ${job.session.question_count} câu hỏi · câu hỏi về tương lai được trả lời bất đồng bộ khi chưa có dự báo còn hiệu lực`
            : 'Câu hỏi về tương lai được trả lời bất đồng bộ khi chưa có dự báo còn hiệu lực'
        }
      />
      <div className="flex flex-wrap items-start gap-da-xl px-da-3xl pb-da-2xl pt-da-xl">
        <div className="flex min-w-[480px] flex-1 flex-col gap-da-xl">
          {job.question && (
            <div className="flex justify-end">
              <p className="max-w-[448px] rounded-md bg-accent px-[14px] py-[10px] text-foreground da-body-small">
                {job.question}
              </p>
            </div>
          )}
          <Card
            size="sm"
            title={
              done
                ? 'Agent Phân tích · dự báo đã tổng hợp xong'
                : 'Agent Phân tích · đang tổng hợp dự báo'
            }
          >
            <ul className="flex flex-wrap gap-da-sm" aria-label="Ý định đã hiểu">
              {job.intent_chips.map((chip) => (
                <li key={chip}>
                  <Badge>{chip}</Badge>
                </li>
              ))}
            </ul>
            <p className="max-w-[640px] text-foreground da-body-small">{job.message}</p>
            <ol aria-label="Các bước của việc dự báo" className="flex flex-col">
              {job.steps.map((step) => (
                <li key={step.title}>
                  <RunStep
                    state={STEP_STATE[step.state]}
                    title={step.title}
                    detail={step.detail || undefined}
                    duration={step.at_text ?? undefined}
                  />
                </li>
              ))}
            </ol>
            {done && job.forecast_id && (
              <Notice
                tone="success"
                action={
                  <LinkButton
                    area="analyst"
                    page="FORECAST"
                    id={job.forecast_id ?? undefined}
                    kind="primary"
                  >
                    Xem kết quả dự báo
                  </LinkButton>
                }
              >
                Dự báo đã có khoảng 80% và 95%, kèm mô hình và thời điểm cắt dữ liệu.
              </Notice>
            )}
            {job.stale_forecast && (
              <div className="flex items-center gap-da-lg rounded-sm bg-subtle px-da-lg py-[10px]">
                <p className="min-w-0 flex-1 text-foreground da-caption">
                  Cần xu hướng ngay? Dự báo cũ từ {job.stale_forecast.version_label} có sẵn, gắn
                  nhãn “{job.stale_forecast.note}”.
                </p>
                <LinkButton area="analyst" page="FORECAST" id={job.stale_forecast?.id}>
                  Xem dự báo cũ
                </LinkButton>
              </div>
            )}
          </Card>
        </div>
        <aside className="flex w-[400px] shrink-0 flex-col gap-da-xl" aria-label="Chờ bạn">
          {job.assumption_request && (
            <AssumptionCard
              request={job.assumption_request}
              onEditVariables={() => navigate('analyst', 'FORECAST_STUDIO', job.id)}
              onAnswered={onChanged}
            />
          )}
          {job.status === 'waiting_human' && !job.assumption_request && (
            <Notice
              tone="warning"
              action={
                <Button kind="secondary" onClick={() => openInbox(true)}>
                  Mở Chờ bạn
                </Button>
              }
            >
              Agent Dự báo đang chờ bạn xác nhận giả định.
            </Notice>
          )}
          <p className="text-muted-foreground da-caption">
            Câu hỏi dự báo chưa có dự báo còn hiệu lực được trả lời bất đồng bộ; không trả con số
            chưa qua backtest (BR-159). Chỉ dùng dữ liệu đã công bố trước thời điểm cắt (BR-157).
          </p>
        </aside>
      </div>
    </div>
  );
}

function AssumptionCard({
  request,
  onEditVariables,
  onAnswered,
}: {
  request: ForecastAssumptionRequest;
  onEditVariables: () => void;
  onAnswered: () => void;
}) {
  const [option, setOption] = useState(
    () => request.options.find((o) => o.is_default)?.id ?? request.options[0]?.id ?? '',
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  const confirm = async () => {
    setBusy(true);
    setError(undefined);
    try {
      await resolveHitl(request.hitl_id, { decision: 'answer', option });
      onAnswered();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  return (
    <Card size="sm" title="Cần bạn xác nhận giả định" className="border-warning">
      <fieldset className="flex flex-col gap-da-lg">
        <legend className="mb-da-lg text-foreground da-body-small">{request.question}</legend>
        {request.options.map((o) => (
          <Radio
            key={o.id}
            name={`assumption-${request.hitl_id}`}
            value={o.id}
            checked={option === o.id}
            onChange={setOption}
          >
            {o.label}
          </Radio>
        ))}
      </fieldset>
      <DataTable
        label="Giả định của các biến khác"
        rows={request.other_assumptions}
        rowKey={(r) => r.variable}
        columns={[
          { head: 'Biến khác', width: 'w-1/2', cell: (r) => r.variable },
          { head: 'Giả định', cell: (r) => r.assumption },
        ]}
      />
      {error && <Notice tone="error">{error}</Notice>}
      <div className="flex justify-end gap-da-md">
        <Button onClick={onEditVariables}>Sửa bộ biến</Button>
        <Button kind="primary" loading={busy} disabled={!option} onClick={confirm}>
          Xác nhận và chạy
        </Button>
      </div>
    </Card>
  );
}

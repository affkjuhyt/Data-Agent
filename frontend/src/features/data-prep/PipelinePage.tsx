import { Fragment, useEffect, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Composer } from '../../design-system/Composer';
import { EmptyState } from '../../design-system/EmptyState';
import { Notice } from '../../design-system/Notice';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { formatNumber } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import {
  getPipeline,
  getStepPreview,
  sendPrepMessage,
  testRunPipeline,
  type PipelineDetail,
  type PipelineStep,
  type StepPreview,
} from '../../lib/v1/dataPrep';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { AccessDenied, forbiddenOf } from '../access/AccessDenied';
import { LinkButton } from '../../components/shell/AppLink';
import { SubjectRequests } from '../inbox/SubjectRequests';
import { Table } from '../../design-system/Table';

/*
 * "P06 · Làm sạch bằng hội thoại" (2288:17795, UC-06-01): the user describes the cleaning in
 * words, the Agent Chuẩn bị dữ liệu adds or edits steps and points out what looks wrong; every
 * step shows rows in and out, and one step at a time is previewed before and after. Each step is
 * readable SQL ("Xem SQL"), the agent never writes to the source, and rows it drops go to an
 * exceptions table. "Chạy thử toàn bộ" runs every step on the full input without writing;
 * "Lưu thành bảng" goes on to the output table and schedule.
 */
function changeText(step: PipelineStep): { text: string; tone: 'new' | 'muted' } | null {
  if (step.is_new) return { text: 'mới', tone: 'new' };
  if (step.kind_label) return { text: step.kind_label, tone: 'muted' };
  const delta = step.rows_out - step.rows_in;
  return delta === 0
    ? null
    : { text: `${delta < 0 ? '−' : '+'}${formatNumber(Math.abs(delta))}`, tone: 'muted' };
}

const ANSWER_WAIT_MS = 60_000;

export default function PipelinePage() {
  const { navigate, routeId } = useAppState();
  const loaded = useV1(['getPipeline', routeId], routeId ? () => getPipeline(routeId) : null);
  const toast = useToast();
  const [pipeline, setPipeline] = useState<PipelineDetail>();
  const [selected, setSelected] = useState<number>();
  const [showSql, setShowSql] = useState(false);

  useEffect(() => {
    setPipeline(loaded.data);
  }, [loaded.data]);

  // The agent answers asynchronously (worker-agent): while the user spoke last, read the
  // pipeline again every 2 s, for a minute at most, until the answer and the steps it set are
  // there. The key carries the message count, so each wait is read afresh, never from the last
  // one's answer; TanStack Query pauses it while the tab is hidden and stops it with the screen.
  const waiting = pipeline?.messages.at(-1)?.author === 'user';
  const [waitStarted, setWaitStarted] = useState(0);
  useEffect(() => {
    if (waiting) setWaitStarted(Date.now());
  }, [waiting, pipeline?.messages.length]);
  const answered = useV1(
    ['getPipeline', pipeline?.id, 'answerAfter', pipeline?.messages.length],
    waiting && pipeline ? () => getPipeline(pipeline.id) : null,
    {
      refetchInterval: (next) =>
        next?.messages.at(-1)?.author === 'user' && Date.now() - waitStarted < ANSWER_WAIT_MS
          ? 2000
          : false,
      cache: false,
      keepPrevious: false,
    },
  );
  useEffect(() => {
    const next = answered.data;
    if (next && next.messages.at(-1)?.author !== 'user') setPipeline(next);
  }, [answered.data]);

  const steps = pipeline?.steps ?? [];
  // Preview the first step the agent just added, so the change is the first thing checked.
  const previewSeq = selected ?? steps.find((s) => s.is_new)?.seq ?? steps.at(-1)?.seq;
  const preview = useV1(
    ['getStepPreview', pipeline?.id, previewSeq],
    pipeline && previewSeq !== undefined ? () => getStepPreview(pipeline.id, previewSeq) : null,
  );

  const send = useV1Mutation(
    ({ id, text }: { id: string; text: string }) => sendPrepMessage(id, text),
    {
      onSuccess: (next) => {
        setPipeline(next);
        setSelected(undefined);
      },
    },
  );
  const sending = send.pending;
  const error = send.error?.message;

  const testRun = useV1Mutation((id: string) => testRunPipeline(id), {
    onSuccess: (r) =>
      toast({
        tone: 'success',
        message: `Chạy thử xong · ${formatNumber(r.rows_out)} dòng ra · ${formatNumber(r.excluded_rows)} dòng vào bảng ngoại lệ`,
      }),
    onError: (e) => toast({ tone: 'error', message: `Chạy thử lỗi: ${e.message}` }),
  });
  const testing = testRun.pending;

  // A loaded in a Data Space the viewer may not read: the designed "Thiếu quyền" state.
  const forbidden = forbiddenOf(loaded.error);
  if (forbidden) return <AccessDenied access={forbidden} />;
  if (!routeId)
    return (
      <EmptyState
        className="m-da-3xl"
        icon="layers"
        title="Chưa chọn pipeline"
        description="Mở một pipeline từ danh sách để làm sạch dữ liệu bằng hội thoại."
        action={
          <LinkButton area="data" page="PIPELINES">
            Về danh sách pipeline
          </LinkButton>
        }
      />
    );

  return (
    <div className="flex h-full min-h-0 flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Pipeline', pipeline?.name ?? '…']}
        title={pipeline?.name ?? 'Pipeline'}
        description={
          pipeline
            ? `Đầu vào ${pipeline.input_table}${pipeline.input_rows !== null ? ` · ${formatNumber(pipeline.input_rows)} dòng` : ''} · xem trước trên ${formatNumber(pipeline.preview_sample)} dòng`
            : undefined
        }
        actions={
          <>
            <Button kind="ghost" aria-pressed={showSql} onClick={() => setShowSql(!showSql)}>
              {showSql ? 'Ẩn SQL' : 'Xem SQL'}
            </Button>
            <Button
              loading={testing}
              disabled={!pipeline || steps.length === 0}
              onClick={() => pipeline && testRun.run(pipeline.id)}
            >
              Chạy thử toàn bộ
            </Button>
            <Button
              kind="primary"
              disabled={!pipeline || steps.length === 0}
              onClick={() => pipeline && navigate('data', 'PIPELINE_SAVE', pipeline.id)}
            >
              Lưu thành bảng
            </Button>
          </>
        }
      />
      <SubjectRequests subjectKind="pipeline" subjectId={routeId} />
      <AsyncRegion state={loaded} what="pipeline" skeletonRows={6}>
        {() =>
          pipeline ? (
            <div className="flex min-h-0 flex-1 max-[1023px]:flex-col">
              <section
                aria-label="Hội thoại với Agent Chuẩn bị dữ liệu"
                className="flex w-[360px] shrink-0 flex-col gap-da-lg border-r border-border bg-background px-[20px] pb-da-xl pt-da-xl max-[1023px]:w-full"
              >
                <ol className="flex flex-col gap-da-lg">
                  {pipeline.messages.map((m) => (
                    <li key={m.id} className="flex flex-col gap-da-xs">
                      <p className="text-muted-foreground da-caption">
                        {m.author === 'user' ? 'Bạn' : 'Agent Chuẩn bị dữ liệu'}
                      </p>
                      <p
                        className={cn(
                          'rounded-md px-da-lg py-[10px] text-foreground da-body-small',
                          m.author === 'user'
                            ? 'border border-border bg-card'
                            : 'border-l-2 border-border bg-background',
                        )}
                      >
                        {m.text}
                      </p>
                    </li>
                  ))}
                </ol>
                {error && <Notice tone="error">{error}</Notice>}
                <span className="flex-1" />
                <Composer
                  placeholder="Mô tả bước tiếp theo…"
                  sending={sending || waiting}
                  onSubmit={(text) => pipeline && send.run({ id: pipeline.id, text })}
                />
              </section>
              <section className="flex min-w-0 flex-1 flex-col gap-da-lg px-da-2xl pb-da-2xl pt-da-xl">
                <h2 className="text-foreground da-heading-3">Các bước</h2>
                {steps.length === 0 ? (
                  <p className="text-muted-foreground da-body-small">
                    Chưa có bước nào. Mô tả việc cần làm ở khung hội thoại bên trái.
                  </p>
                ) : (
                  <StepTable
                    steps={steps}
                    previewSeq={previewSeq}
                    showSql={showSql}
                    onSelect={setSelected}
                  />
                )}
                {previewSeq !== undefined && (
                  <>
                    <h2 className="text-foreground da-heading-3">
                      Xem trước bước {previewSeq} trên nguồn
                    </h2>
                    <AsyncRegion state={preview} what="bản xem trước" skeletonRows={3}>
                      {(p) => <PreviewTable preview={p} />}
                    </AsyncRegion>
                  </>
                )}
                <p className="text-muted-foreground da-caption">
                  Mỗi bước là SQL đọc được; agent không ghi vào nguồn.
                </p>
              </section>
            </div>
          ) : null
        }
      </AsyncRegion>
    </div>
  );
}

function StepTable({
  steps,
  previewSeq,
  showSql,
  onSelect,
}: {
  steps: PipelineStep[];
  previewSeq: number | undefined;
  showSql: boolean;
  onSelect: (seq: number) => void;
}) {
  const view = useTableView(steps, {
    search: (s) => `${s.seq} ${s.title} ${changeText(s)?.text ?? ''} ${s.sql}`,
    filters: [
      {
        id: 'change',
        label: 'Thay đổi',
        value: (s) => (changeText(s) ? 'Có thay đổi' : 'Giữ nguyên'),
      },
    ],
    sorts: [
      { id: 'seq', value: (s) => s.seq },
      { id: 'title', value: (s) => s.title },
      { id: 'in', value: (s) => s.rows_in },
      { id: 'out', value: (s) => s.rows_out },
      { id: 'change', value: (s) => changeText(s)?.text },
    ],
    pageSize: 50,
  });
  return (
    <>
      <TableToolbar view={view} placeholder="Tìm bước…" searchLabel="Tìm bước" />
      <Table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground da-caption">
            <SortableTh view={view} column="seq" className="w-[48px] px-da-lg py-da-md font-normal">
              #
            </SortableTh>
            <SortableTh view={view} column="title" className="px-da-lg py-da-md font-normal">
              Bước
            </SortableTh>
            <SortableTh view={view} column="in" className="w-[124px] px-da-lg py-da-md font-normal">
              Dòng vào
            </SortableTh>
            <SortableTh
              view={view}
              column="out"
              className="w-[124px] px-da-lg py-da-md font-normal"
            >
              Dòng ra
            </SortableTh>
            <SortableTh
              view={view}
              column="change"
              className="w-[84px] px-da-lg py-da-md font-normal"
            >
              <span className="sr-only">Thay đổi</span>
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((s) => {
            const change = changeText(s);
            return (
              <Fragment key={s.seq}>
                <tr
                  aria-selected={s.seq === previewSeq}
                  tabIndex={0}
                  onClick={() => onSelect(s.seq)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      onSelect(s.seq);
                    }
                  }}
                  className={cn(
                    'cursor-pointer border-b border-border',
                    s.seq === previewSeq ? 'bg-accent' : 'hover:bg-subtle',
                  )}
                >
                  <td className="px-da-lg py-[9px] text-muted-foreground da-mono">{s.seq}</td>
                  <td className="px-da-lg py-[9px] text-foreground da-body-small">{s.title}</td>
                  <td className="px-da-lg py-[9px] text-muted-foreground da-mono">
                    {formatNumber(s.rows_in)}
                  </td>
                  <td className="px-da-lg py-[9px] text-foreground da-mono">
                    {formatNumber(s.rows_out)}
                  </td>
                  <td
                    className={cn(
                      'px-da-lg py-[9px] da-caption',
                      change?.tone === 'new' ? 'text-primary' : 'text-muted-foreground',
                    )}
                  >
                    {change?.text}
                  </td>
                </tr>
                {showSql && (
                  <tr className="border-b border-border bg-subtle">
                    <td />
                    <td colSpan={4} className="px-da-lg py-da-md">
                      <pre className="whitespace-pre-wrap text-foreground da-mono">{s.sql}</pre>
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </Table>
      <TablePager view={view} />
    </>
  );
}

function PreviewTable({ preview }: { preview: StepPreview }) {
  const cell = (v: unknown) => (v === null || v === undefined ? '—' : String(v));
  const view = useTableView(preview.rows, {
    search: (r) => r.map(cell).join(' '),
    sorts: preview.columns.map((name, i) => ({ id: name, value: (r: unknown[]) => cell(r[i]) })),
    pageSize: 50,
  });
  return (
    <>
      <p className="text-muted-foreground da-caption">
        {preview.shows === 'dropped'
          ? `${formatNumber(preview.rows.length)}${preview.truncated ? '+' : ''} dòng bước này bỏ đi`
          : `${formatNumber(preview.rows.length)}${preview.truncated ? '+' : ''} dòng đầu sau bước này`}
      </p>
      {preview.rows.length === 0 ? (
        <EmptyState
          title={
            preview.shows === 'dropped'
              ? 'Bước này không bỏ dòng nào'
              : 'Bước này không ra dòng nào'
          }
          description="Bản xem trước chạy trên nguồn, với quyền và che dữ liệu của bạn."
        />
      ) : (
        <>
          <TableToolbar
            view={view}
            placeholder="Tìm dòng xem trước…"
            searchLabel="Tìm dòng xem trước"
          />
          <div className="overflow-x-auto">
            <Table className="w-full border-collapse">
              <thead>
                <tr className="border-b border-border text-left text-muted-foreground da-caption">
                  {preview.columns.map((name) => (
                    <SortableTh
                      key={name}
                      view={view}
                      column={name}
                      className="px-da-lg py-da-md font-normal"
                    >
                      {name}
                    </SortableTh>
                  ))}
                </tr>
              </thead>
              <tbody>
                {view.rows.map((r, n) => (
                  <tr key={n} className="border-b border-border">
                    {r.map((v, i) => (
                      <td
                        key={preview.columns[i]}
                        className="px-da-lg py-[9px] text-foreground da-mono"
                      >
                        {cell(v)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </Table>
          </div>
          <TablePager view={view} />
        </>
      )}
    </>
  );
}

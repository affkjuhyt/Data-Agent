import type { ReactNode } from 'react';
import { useAppState } from '../../../AppStateContext';
import { hrefOf } from '../../../appHosts';
import { LinkButton } from '../../../components/shell/AppLink';
import { Button, buttonClass } from '../../../design-system/Button';
import { StatusChip } from '../../../design-system/StatusChip';
import { formatDateTime } from '../../../lib/formatVN';
import {
  exportAnswer,
  exportDownloadUrl,
  listAnswerExports,
  type ExportJob,
} from '../../../lib/v1/exports';
import { invalidateV1, useV1, useV1Mutation } from '../../../lib/v1/useV1';
import { hasReport } from '../answerMessage';
import { csvFileName, downloadCsv, toCsv } from '../exportCsv';
import { commandSubject } from '../chatCommands';
import type { AskMessage } from '../types';
import { blockData, isComposed } from './blocks/ComposedBlocks';

/*
 * "Tệp": what a turn can be taken away as (docs/design/ui.md §5.7) — its report, the Excel the
 * server builds and the caller's earlier exports of it, the CSV of each data block. The exports
 * are read from the api, so one waiting for approval is still here after a reload.
 */

const BUILDING = new Set(['queued', 'running']);

const exportsKey = (answerId: string | undefined) => ['listAnswerExports', answerId];

/** How soon the list is read again: every 2 s while a file is built; every 15 s while one waits
 *  for a steward, since approval in the inbox is not pushed here and may take hours. */
export function exportsPollMs(jobs: ExportJob[] | undefined): number | false {
  if (jobs?.some((job) => BUILDING.has(job.status))) return 2_000;
  if (jobs?.some((job) => job.status === 'waiting_approval')) return 15_000;
  return false;
}

/** The caller's exports of an answer, read again while one is built or waits for approval. */
function useAnswerExports(answerId: string | undefined) {
  return useV1(exportsKey(answerId), answerId ? () => listAnswerExports(answerId) : null, {
    refetchInterval: (data) => exportsPollMs(data?.items),
  });
}

/** Ask the server for the answer's Excel; the list of exports then follows the job. */
export async function requestXlsx(answerId: string) {
  const job = await exportAnswer(answerId, 'xlsx');
  invalidateV1([exportsKey(answerId)]);
  return job.id;
}

/** The rows each data block carries, as its "Tải CSV" downloads them. */
function csvFiles(message: AskMessage) {
  const blocks = message.blocks ?? [];
  if (isComposed(blocks))
    return blocks.flatMap((block) => {
      const data = blockData(block);
      return data?.rows.length ? [data] : [];
    });
  const run = message.evidence?.runs[0];
  return run?.rows.length
    ? [{ title: message.questionText || 'Kết quả', columns: run.columns, rows: run.rows }]
    : [];
}

/** What the tab lists for a turn; its count is the tab's. */
export function useTurnFiles(message: AskMessage) {
  const report = hasReport(message);
  const excel = Boolean(message.answerId && message.evidence?.runs[0]);
  const exports = useAnswerExports(excel ? message.answerId : undefined);
  const jobs = exports.data?.items ?? [];
  const csv = csvFiles(message);
  return {
    report,
    excel,
    jobs,
    csv,
    count: Number(report) + Number(excel) + jobs.length + csv.length,
  };
}

function Row({
  title,
  detail,
  children,
}: {
  title: string;
  detail?: ReactNode;
  children: ReactNode;
}) {
  return (
    <li className="flex items-center gap-da-md border-b border-border py-da-sm last:border-b-0">
      <div className="flex min-w-0 flex-1 flex-col">
        <span className="truncate text-foreground da-body-small" title={title}>
          {title}
        </span>
        {detail && <span className="text-muted-foreground da-caption">{detail}</span>}
      </div>
      <div className="flex shrink-0 items-center gap-da-xs">{children}</div>
    </li>
  );
}

/** A job's state as words, and Tải while its link is still to be had. */
function ExportState({ job }: { job: ExportJob }) {
  const download = useV1Mutation(exportDownloadUrl, {
    onSuccess: (url) => window.location.assign(url),
    // A 410 means it expired meanwhile: the list says so once read again.
    onError: () => invalidateV1([exportsKey(job.answer_id ?? undefined)]),
  });
  if (BUILDING.has(job.status)) return <StatusChip tone="info">Đang tạo</StatusChip>;
  if (job.status === 'waiting_approval') return <StatusChip tone="warning">Chờ duyệt</StatusChip>;
  if (job.status === 'expired') return <StatusChip tone="neutral">Hết hạn</StatusChip>;
  if (job.status !== 'ready') return <StatusChip tone="error">Lỗi: không tạo được tệp</StatusChip>;
  return (
    <>
      <StatusChip tone="success">
        Sẵn sàng{job.expires_at ? ` · hết hạn ${formatDateTime(job.expires_at)}` : ''}
      </StatusChip>
      <Button
        kind="ghost"
        size="sm"
        icon="download"
        loading={download.pending}
        onClick={() => download.run(job.id)}
      >
        Tải
      </Button>
      {download.error && <span className="text-error da-caption">{download.error.message}</span>}
    </>
  );
}

/** Asks the server for the answer's Excel; with `followJob`, the job it started shows beside it. */
export function ExcelExport({
  answerId,
  label,
  followJob = false,
}: {
  answerId: string;
  label: string;
  followJob?: boolean;
}) {
  const create = useV1Mutation(() => requestXlsx(answerId));
  const exports = useAnswerExports(followJob && create.data ? answerId : undefined);
  const job = exports.data?.items.find((item) => item.id === create.data);
  return (
    <>
      <Button
        kind="ghost"
        size="sm"
        icon="sheet"
        loading={create.pending}
        onClick={() => create.run()}
      >
        {label}
      </Button>
      {job && <ExportState job={job} />}
      {create.error && <span className="text-error da-caption">{create.error.message}</span>}
    </>
  );
}

export function TurnFiles({
  message,
  files,
}: {
  message: AskMessage;
  files: ReturnType<typeof useTurnFiles>;
}) {
  const { spaceScope } = useAppState();
  const answerId = message.answerId ?? '';
  const question =
    commandSubject(message.questionText ?? '') || message.content.slice(0, 80) || 'Câu trả lời';
  return (
    <ul aria-label="Tệp của lượt" className="m-0 flex list-none flex-col p-0">
      {files.report && (
        <Row title={`Báo cáo · ${question}`} detail="Câu trả lời đọc như một tài liệu">
          <LinkButton area="analyst" page="ARTIFACT" id={answerId} kind="ghost">
            Mở
          </LinkButton>
          <a
            href={
              hrefOf('analyst', 'ARTIFACT', answerId, {
                space: spaceScope,
                query: { print: '1' },
              }).href
            }
            target="_blank"
            rel="noopener"
            className={buttonClass({ kind: 'ghost', size: 'sm' })}
          >
            Tải PDF
          </a>
        </Row>
      )}
      {files.excel && (
        <Row
          title="Excel của câu trả lời"
          detail="Kèm trang Nguồn ghi cách tính và thời điểm dữ liệu"
        >
          <ExcelExport answerId={answerId} label="Tạo tệp" />
        </Row>
      )}
      {files.jobs.map((job) => (
        <Row
          key={job.id}
          title={`${job.format.toUpperCase()} · ${formatDateTime(job.created_at)}`}
          detail={job.row_count != null ? `${job.row_count} dòng` : undefined}
        >
          <ExportState job={job} />
        </Row>
      ))}
      {files.csv.map((file, i) => (
        <Row
          key={`${file.title}-${i}`}
          title={`CSV · ${file.title}`}
          detail={`${file.rows.length} dòng của khối`}
        >
          <Button
            kind="ghost"
            size="sm"
            icon="download"
            onClick={() => downloadCsv(csvFileName(file.title), toCsv(file.columns, file.rows))}
          >
            Tải
          </Button>
        </Row>
      ))}
    </ul>
  );
}

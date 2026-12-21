import { useEffect, useRef, useState } from 'react';
import { useAppState } from '../../../AppStateContext';
import { AppLink } from '../../../components/shell/AppLink';
import { AsyncRegion } from '../../../design-system/AsyncRegion';
import { Badge } from '../../../design-system/Badge';
import { Button } from '../../../design-system/Button';
import { EmptyState } from '../../../design-system/EmptyState';
import { Notice } from '../../../design-system/Notice';
import { formatDateTime } from '../../../lib/formatVN';
import { getAnswerReceipt } from '../../../lib/v1/answerReceipts';
import { V1Error } from '../../../lib/v1/client';
import { getQuestion, type AskOptions } from '../../../lib/v1/questions';
import { useV1, useV1Mutation } from '../../../lib/v1/useV1';
import { hasReport, loadAnswerMessage } from '../answerMessage';
import { TrustLabel } from '../chat/AssistantTurn';
import { AnswerBlocks } from '../chat/blocks/AnswerBlocks';
import { askedLabels } from '../chat/composerState';
import { HowCalculated } from '../chat/HowCalculated';
import { AnsweredBy } from '../chat/TurnFooter';
import { ExportState, requestXlsx, useAnswerExports } from '../chat/TurnFiles';
import { AnswerTheme } from '../components/AnswerTheme';
import { CitationPanel } from '../components/CitationPanel';
import { MarkdownContent } from '../components/MarkdownContent';
import { answerTrust } from '../trust';
import type { AskMessage } from '../types';
import { reportOutline } from './reportOutline';
import './report.css';

/*
 * "Báo cáo của một lượt" (docs/design/ui.md §5.9): the answer of GET /v1/answers/{id} drawn as a
 * document — the chat's blocks in their 'document' presentation (Presenter), so every number,
 * masked figure and trust label is the chat's. "Tải PDF" is the browser's print of this page.
 */

const STILL_RUNNING = new Set(['received', 'planning', 'running']);
const POLL_MS = 3_000;

type Question = Awaited<ReturnType<typeof getQuestion>>;

export default function AnswerReportPage() {
  const { routeId } = useAppState();
  const message = useV1(
    ['answerReport', routeId],
    routeId ? () => loadAnswerMessage(routeId) : null,
  );
  const questionId = message.data?.questionId;
  const question = useV1(
    ['getQuestion', questionId],
    questionId ? () => getQuestion(questionId) : null,
    { refetchInterval: (q) => (q && STILL_RUNNING.has(q.status) ? POLL_MS : false) },
  );
  // A turn asked again (a chip edited) is read again once it ends, not followed live here.
  const status = question.data?.status;
  const { reload } = message;
  const wasRunning = useRef(false);
  useEffect(() => {
    if (!status) return;
    if (STILL_RUNNING.has(status)) wasRunning.current = true;
    else if (wasRunning.current) {
      wasRunning.current = false;
      reload();
    }
  }, [status, reload]);

  return (
    <AsyncRegion state={message} what="câu trả lời" skeletonRows={6}>
      {(m) => (
        <AsyncRegion state={question} what="câu hỏi" skeletonRows={2}>
          {(q) => <Report message={m} question={q} />}
        </AsyncRegion>
      )}
    </AsyncRegion>
  );
}

function Report({ message, question }: { message: AskMessage; question: Question }) {
  const { navigate } = useAppState();
  const backToChat = () => navigate('analyst', 'ASK', question.conversation_id);

  if (STILL_RUNNING.has(question.status))
    return (
      <EmptyState
        icon="clock"
        title="Câu trả lời chưa xong"
        description="Trang này đọc lại câu trả lời khi lượt hỏi xong."
        action={<Button onClick={backToChat}>Về cuộc trò chuyện</Button>}
      />
    );
  if (!hasReport(message))
    return (
      <EmptyState
        icon="info"
        title="Lượt này không có câu trả lời để làm báo cáo"
        description="Lượt bị từ chối hoặc agent đang hỏi lại người hỏi."
        action={<Button onClick={backToChat}>Về cuộc trò chuyện</Button>}
      />
    );
  return <ReportDocument message={message} question={question} onBack={backToChat} />;
}

function ReportDocument({
  message,
  question,
  onBack,
}: {
  message: AskMessage;
  question: Question;
  onBack: () => void;
}) {
  const { navigate, user, dataSpace, searchStr } = useAppState();
  const answerId = message.answerId!;
  const autoPrint = new URLSearchParams(searchStr).get('print') === '1';
  // An answer without figures has no receipt (404): then there is nothing to check again.
  const receipt = useV1(['getAnswerReceipt', answerId], () =>
    getAnswerReceipt(answerId).catch((e: unknown) => {
      if (e instanceof V1Error && e.status === 404) return null;
      throw e;
    }),
  );
  const receiptCode = receipt.data?.code;
  const excel = Boolean(message.evidence?.runs[0]);
  const exports = useAnswerExports(excel ? answerId : undefined);
  const xlsx = useV1Mutation(() => requestXlsx(answerId));
  const [startedExport, setStartedExport] = useState(false);
  const latestJob = startedExport ? exports.data?.items[0] : undefined;

  const outline = reportOutline(message.blocks);
  const body = useRef<HTMLDivElement>(null);
  const goTo = (index: number) =>
    body.current
      ?.querySelectorAll('[data-outline]')
      [index]?.scrollIntoView?.({ behavior: 'smooth', block: 'start' });

  const trust = message.trust ?? answerTrust(message.evidence?.runs ?? [], message.citations ?? []);
  const asked = {
    answer_depth: question.answer_depth,
    knowledge_mode: question.knowledge_mode as AskOptions['knowledge_mode'],
    knowledge_at: question.knowledge_at,
  };
  const dataAsOf =
    question.knowledge_mode === 'at' && question.knowledge_at
      ? question.knowledge_at
      : (question.answered_at ?? message.timestamp);

  const [printedAt, setPrintedAt] = useState(() => new Date());
  useEffect(() => {
    const stamp = () => setPrintedAt(new Date());
    window.addEventListener('beforeprint', stamp);
    return () => window.removeEventListener('beforeprint', stamp);
  }, []);
  // ?print=1 (the Tệp tab's "Tải PDF"): the print dialog once the page and its receipt are drawn.
  const printed = useRef(false);
  const receiptSettled = receipt.data !== undefined || receipt.error !== undefined;
  useEffect(() => {
    if (!autoPrint || printed.current || !receiptSettled) return;
    printed.current = true;
    void (document.fonts?.ready ?? Promise.resolve()).then(() => window.print());
  }, [autoPrint, receiptSettled]);

  return (
    <AnswerTheme
      mode="light"
      className="answer-report mx-auto w-full max-w-[1120px] px-da-2xl py-da-xl print:max-w-none print:p-0"
    >
      <nav
        aria-label="Thao tác với báo cáo"
        className="mb-da-lg flex flex-wrap items-center gap-da-sm print:hidden"
      >
        <Button kind="ghost" size="sm" onClick={onBack} className="mr-auto">
          Về cuộc trò chuyện
        </Button>
        <Button
          kind="ghost"
          size="sm"
          icon="refresh"
          onClick={() =>
            navigate('analyst', 'ASK', question.conversation_id, {
              query: { rerun: question.id },
            })
          }
        >
          Hỏi lại
        </Button>
        {receiptCode && (
          <Button
            kind="ghost"
            size="sm"
            icon="shield"
            onClick={() => navigate('analyst', 'RECEIPT', answerId, { query: { part: 'rerun' } })}
          >
            Kiểm lại số
          </Button>
        )}
        {excel && (
          <Button
            kind="ghost"
            size="sm"
            icon="sheet"
            loading={xlsx.pending}
            onClick={() => xlsx.run(undefined, { onSuccess: () => setStartedExport(true) })}
          >
            Xuất Excel
          </Button>
        )}
        {latestJob && <ExportState job={latestJob} />}
        <Button kind="primary" size="sm" icon="download" onClick={() => window.print()}>
          Tải PDF
        </Button>
      </nav>
      {xlsx.error && (
        <Notice tone="error" className="mb-da-md print:hidden">
          Không xuất được: {xlsx.error.message}
        </Notice>
      )}

      <header className="mb-da-xl flex flex-col gap-da-xs border-b border-border pb-da-lg">
        <h1 className="m-0 text-foreground da-heading-1">{question.text}</h1>
        <p className="m-0 text-muted-foreground da-caption">
          {[
            dataSpace?.name,
            `Hỏi lúc ${formatDateTime(question.received_at)}`,
            ...askedLabels(asked),
          ]
            .filter(Boolean)
            .join(' · ')}
        </p>
        <div className="flex flex-wrap items-center gap-da-sm">
          {question.agent && (
            <AnsweredBy
              agent={{
                id: question.agent.id,
                name: question.agent.name ?? '',
                configVersion: question.agent.config_version,
              }}
              onOpen={(id) => navigate('agents', 'AGENT', id)}
            />
          )}
          <span className="mr-auto" />
          <TrustLabel trust={trust} />
          {message.underReview && <Badge tone="warning">Đang kiểm tra</Badge>}
        </div>
      </header>

      <div className="flex gap-da-2xl max-[1279px]:flex-col">
        {outline.length >= 2 && (
          <nav
            aria-label="Mục lục"
            className="flex shrink-0 flex-col gap-da-xs min-[1280px]:sticky min-[1280px]:top-da-xl min-[1280px]:w-[200px] min-[1280px]:self-start print:hidden"
          >
            <span className="text-muted-foreground da-caption">Mục lục</span>
            {outline.map((title, i) => (
              <Button
                key={`${title}-${i}`}
                kind="ghost"
                size="sm"
                onClick={() => goTo(i)}
                className="h-auto justify-start px-0 py-0 text-left text-foreground da-body-small"
              >
                {title}
              </Button>
            ))}
          </nav>
        )}
        <article ref={body} className="flex min-w-0 max-w-[760px] flex-1 flex-col gap-da-xl">
          {message.blocks?.length ? (
            <AnswerBlocks message={message} variant="document" />
          ) : (
            <MarkdownContent text={message.content} citations={message.citations} />
          )}

          <section
            aria-label="Phụ lục"
            className="flex flex-col gap-da-md border-t border-border pt-da-lg [&:has(>div:empty)]:hidden"
          >
            <h2 className="m-0 text-foreground da-heading-3">Phụ lục</h2>
            <div className="flex flex-col gap-da-md">
              <HowCalculated message={message} defaultOpen />
              {message.citations?.length ? <CitationPanel citations={message.citations} /> : null}
              {receiptCode && (
                <p className="m-0 text-muted-foreground da-body-small">
                  Biên nhận{' '}
                  <AppLink area="analyst" page="RECEIPT" id={answerId} className="text-primary">
                    {receiptCode}
                  </AppLink>
                </p>
              )}
            </div>
          </section>
        </article>
      </div>

      <footer className="mt-da-xl hidden border-t border-border pt-da-sm text-muted-foreground da-caption print:block">
        In bởi {user.name} lúc {formatDateTime(printedAt)} · dữ liệu tới {formatDateTime(dataAsOf)}
        {receiptCode && ` · Biên nhận ${receiptCode}`}
      </footer>
    </AnswerTheme>
  );
}

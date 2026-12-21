import { useEffect, useRef, useState, type ReactNode } from 'react';
import { flushSync } from 'react-dom';
import { useAppState } from '../../../AppStateContext';
import { AppLink, LinkButton } from '../../../components/shell/AppLink';
import { AsyncRegion } from '../../../design-system/AsyncRegion';
import { Badge } from '../../../design-system/Badge';
import { Button } from '../../../design-system/Button';
import { EmptyState } from '../../../design-system/EmptyState';
import { Notice } from '../../../design-system/Notice';
import { formatDate, formatDateTime } from '../../../lib/formatVN';
import { getAnswerReceipt, type AnswerReceipt } from '../../../lib/v1/answerReceipts';
import { V1Error } from '../../../lib/v1/client';
import { getQuestion, type AskOptions } from '../../../lib/v1/questions';
import { useV1 } from '../../../lib/v1/useV1';
import { hasReport, loadAnswerMessage } from '../answerMessage';
import { TrustLabel } from '../chat/AssistantTurn';
import { AnswerBlocks } from '../chat/blocks/AnswerBlocks';
import { isComposed } from '../chat/blocks/ComposedBlocks';
import { askedLabels } from '../chat/composerState';
import { HowCalculated } from '../chat/HowCalculated';
import { AnsweredBy } from '../chat/TurnFooter';
import { ExcelExport } from '../chat/TurnFiles';
import { commandSubject } from '../chatCommands';
import { AnswerTheme } from '../components/AnswerTheme';
import { CitationPanel } from '../components/CitationPanel';
import { MarkdownContent } from '../components/MarkdownContent';
import { answeredByOf } from '../hooks/useQuestionStream';
import { turnTrust } from '../trust';
import type { AskMessage } from '../types';
import { reportOutline } from './reportOutline';
import './report.css';

/*
 * "Báo cáo của một lượt" (docs/design/ui.md §5.9): the answer of GET /v1/answers/{id} drawn as a
 * document — the chat's blocks in their 'document' presentation (Presenter), so every number,
 * masked figure and trust label is the chat's. "Tải PDF" is the browser's print of this page.
 * An answer is never rewritten: a turn asked again has a newer answer, which this page links to.
 */

type Question = Awaited<ReturnType<typeof getQuestion>>;

/** What the printed figures stand for in time. Filed figures are named by the period closes their
 *  receipt read (period, close, business date); without a receipt, by the filed period's business
 *  date the worker writes into the question's as_of (AC-10-01-01). */
function dataAsOfText(
  question: {
    knowledge_mode: string;
    knowledge_at: string | null;
    as_of: string | null;
    answered_at: string | null;
  },
  answeredAt: string,
  filed: AnswerReceipt['filed_periods'] = [],
): string {
  if (question.knowledge_mode === 'period_close') {
    if (filed.length)
      return `số đã chốt ${filed
        .map(
          (p) =>
            `kỳ ${p.label} (lần chốt ${p.version}, ngày nghiệp vụ ${formatDate(p.business_date)})`,
        )
        .join('; ')}`;
    return question.as_of
      ? `số đã chốt của kỳ kết thúc ${formatDate(question.as_of)}`
      : 'số đã chốt (không đọc được kỳ đã chốt nào)';
  }
  if (question.knowledge_mode === 'at' && question.knowledge_at)
    return `dữ liệu như đã biết tại ${formatDateTime(question.knowledge_at)}`;
  return `dữ liệu tới ${formatDateTime(question.answered_at ?? answeredAt)}`;
}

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
  );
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
  const onBack = () => navigate('analyst', 'ASK', question.conversation_id);
  const newer = question.answer_id !== message.answerId ? question.answer_id : null;
  const askedAgain = newer && (
    <Notice
      tone="info"
      className="mb-da-lg"
      action={
        <LinkButton area="analyst" page="ARTIFACT" id={newer} kind="ghost" size="sm">
          Mở báo cáo mới
        </LinkButton>
      }
    >
      Câu hỏi này đã được hỏi lại.
    </Notice>
  );
  if (hasReport(message))
    return (
      <ReportDocument message={message} question={question} onBack={onBack} notice={askedAgain} />
    );
  return (
    <div className="mx-auto w-full max-w-[1120px] px-da-2xl py-da-xl">
      {askedAgain}
      <EmptyState
        icon="info"
        title="Lượt này không có câu trả lời để làm báo cáo"
        description="Lượt bị từ chối hoặc agent đang hỏi lại người hỏi."
        action={<Button onClick={onBack}>Về cuộc trò chuyện</Button>}
      />
    </div>
  );
}

function ReportDocument({
  message,
  question,
  onBack,
  notice,
}: {
  message: AskMessage;
  question: Question;
  onBack: () => void;
  notice: ReactNode;
}) {
  const { navigate, user, dataSpace, searchStr } = useAppState();
  const answerId = message.answerId!;
  // An answer without figures has no receipt (404): then there is nothing to check again.
  const receipt = useV1(['getAnswerReceipt', answerId], () =>
    getAnswerReceipt(answerId).catch((e: unknown) => {
      if (e instanceof V1Error && e.status === 404) return null;
      throw e;
    }),
  );
  const receiptCode = receipt.data?.code;
  const blocks = message.blocks ?? [];
  const outline = reportOutline(blocks);
  const citationsDrawn = !isComposed(blocks) && blocks.some((b) => b.type === 'citations');
  const asked = {
    answer_depth: question.answer_depth,
    knowledge_mode: question.knowledge_mode as AskOptions['knowledge_mode'],
    knowledge_at: question.knowledge_at,
  };
  const dataAsOf = dataAsOfText(question, message.timestamp, receipt.data?.filed_periods);
  const { answeredBy } = answeredByOf(question);

  // Drawn at once: "Tải PDF" prints inside its click, where a plain update would wait until after.
  const [printedAt, setPrintedAt] = useState(() => new Date());
  useEffect(() => {
    const stamp = () => flushSync(() => setPrintedAt(new Date()));
    window.addEventListener('beforeprint', stamp);
    return () => window.removeEventListener('beforeprint', stamp);
  }, []);
  // ?print=1 (the Tệp tab's "Tải PDF"): the print dialog once the page and its receipt are drawn,
  // and the parameter dropped so a reload or Back does not open it again.
  const printed = useRef(false);
  const autoPrint = new URLSearchParams(searchStr).get('print') === '1';
  const receiptSettled = receipt.data !== undefined || receipt.error !== undefined;
  useEffect(() => {
    if (!autoPrint || printed.current || !receiptSettled) return;
    printed.current = true;
    const url = new URL(window.location.href);
    url.searchParams.delete('print');
    window.history.replaceState(window.history.state, '', url);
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
        {message.evidence?.runs[0] && (
          <ExcelExport answerId={answerId} label="Xuất Excel" followJob />
        )}
        <Button kind="primary" size="sm" icon="download" onClick={() => window.print()}>
          Tải PDF
        </Button>
      </nav>
      {notice}

      <header className="mb-da-xl flex flex-col gap-da-xs border-b border-border pb-da-lg">
        <h1 className="m-0 text-foreground da-heading-1">{commandSubject(question.text)}</h1>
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
          {answeredBy && (
            <AnsweredBy agent={answeredBy} onOpen={(id) => navigate('agents', 'AGENT', id)} />
          )}
          <span className="mr-auto" />
          <TrustLabel trust={turnTrust(message)} />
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
            {outline.map(({ id, title }, i) => (
              <a key={`${id}-${i}`} href={`#${id}`} className="text-foreground da-body-small">
                {title}
              </a>
            ))}
          </nav>
        )}
        <article className="flex min-w-0 max-w-[760px] flex-1 flex-col gap-da-xl">
          {blocks.length ? (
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
              {!citationsDrawn && message.citations?.length ? (
                <CitationPanel citations={message.citations} />
              ) : null}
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
        In bởi {user.name} lúc {formatDateTime(printedAt)} · {dataAsOf}
        {receiptCode && ` · Biên nhận ${receiptCode}`}
      </footer>
    </AnswerTheme>
  );
}

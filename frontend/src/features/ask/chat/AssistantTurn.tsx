import { useMemo, useState } from 'react';
import { Badge } from '../../../design-system/Badge';
import { Button } from '../../../design-system/Button';
import { SuggestionPills } from '../../../design-system/Chat';
import { Notice } from '../../../design-system/Notice';
import { StatusChip } from '../../../design-system/StatusChip';
import type { ExploreHandoff } from '../../explore/handoff';
import { hasReceipt, hasReport } from '../answerMessage';
import { ClarificationCard } from '../components/ClarificationCard';
import { ConfidenceMeter } from '../components/ConfidenceMeter';
import { DecompositionCard } from '../components/DecompositionCard';
import { DrillPicker } from '../components/DrillPicker';
import { ExportDialog } from '../components/ExportDialog';
import { MarkdownContent } from '../components/MarkdownContent';
import { RefusalCard } from '../components/RefusalCard';
import { VerifierBadge } from '../components/VerifierBadge';
import { useOpenTurnPanel } from '../hooks/useTurnPanel';
import { reportOutline } from '../report/reportOutline';
import { turnTrust, type AnswerTrust } from '../trust';
import type { ReadingChip } from '../interpretation';
import type { AskMessage, Citation, ClarificationReply } from '../types';
import { isComposed } from './blocks/ComposedBlocks';
import { AnswerBlocks } from './blocks/AnswerBlocks';
import { HowCalculated } from './HowCalculated';
import { stepsSummary, useElapsedSeconds } from './StepTimeline';
import { TurnFooter } from './TurnFooter';
import { requestXlsx } from './TurnFiles';

/*
 * One turn, top to bottom (docs/design/ui.md §5.4): the number and chart as soon as a
 * block arrives, a single "Đang tính" line while nothing has arrived, why and citations inside
 * the blocks, "Cách tính" closed, one "Cách làm" line, the next questions, the footer.
 * The trust label sits on the first metric figure. A turn with no metric card keeps it here.
 * The steps, SQL and document passages open in the turn panel (Thread binds it to this turn).
 */

/** The answer's trust label in words, with how its results split when they differ (§5.6). */
export function TrustLabel({ trust }: { trust: AnswerTrust }) {
  return (
    <span
      data-testid="trust-label"
      title={trust.meaning}
      className="inline-flex items-center gap-da-sm"
    >
      <StatusChip tone={trust.tone}>{trust.label}</StatusChip>
      {trust.breakdown && (
        <span className="text-muted-foreground da-caption">({trust.breakdown})</span>
      )}
    </span>
  );
}

export function AssistantTurn({
  message,
  busy,
  onRetry,
  onEditReading,
  onReceipt,
  onSaveKnowledge,
  onSaveSession,
  onAsk,
  onAnswerClarification,
  onRetryRefusal,
  onRephrase,
  onExportCsv,
  onOpenExplore,
  onOpenAgent,
  onOpenReport,
  answeredWith,
  last = true,
}: {
  /** The question that answered this turn's question back: the card is then read only. */
  answeredWith?: string;
  /** The newest turn keeps its actions in view; earlier ones show them on hover or focus. */
  last?: boolean;
  message: AskMessage;
  busy: boolean;
  onRetry: (id: string) => void;
  onEditReading?: (id: string, chip: ReadingChip, value: string) => Promise<void>;
  onReceipt: (answerId: string) => void;
  onSaveKnowledge?: (answerId: string) => void;
  onSaveSession?: (message: AskMessage) => void;
  onAsk: (text: string) => void;
  onAnswerClarification: (id: string, reply: ClarificationReply) => void;
  onRetryRefusal?: () => void;
  onRephrase?: () => void;
  onExportCsv?: (message: AskMessage) => void;
  /** "Mở trong Khám phá" on a chart or table of the answer (E3). */
  onOpenExplore?: (handoff: ExploreHandoff) => void;
  /** The badge "Trả lời bởi …" opens the agent's page. */
  onOpenAgent?: (id: string) => void;
  /** The answer as a document, at /analyst/artifact/<answer id> (§5.9). */
  onOpenReport?: (answerId: string) => void;
}) {
  const running = message.status === 'streaming';
  const failed = message.status === 'error';
  const finished = !running && !failed;
  const hasBlocks = (message.blocks?.length ?? 0) > 0;
  const [picked, setPicked] = useState<string | null>(null);
  const [exportOpen, setExportOpen] = useState(false);
  const [reportedNow, setReportedNow] = useState(false);
  // Under review by the server's word (it ends with the decision), or just reported here.
  const reported = reportedNow || Boolean(message.underReview);
  const run = message.evidence?.runs[0] ?? null;
  // Every finished answer carries a trust label (invariant 14).
  const trust = useMemo(
    () => turnTrust(message),
    [message.trust, message.evidence, message.citations],
  );
  const metricCount = (message.blocks ?? []).filter((b) => b.type === 'metric').length;
  const trustOnFigure =
    !message.refusal &&
    !message.clarification &&
    !isComposed(message.blocks ?? []) &&
    metricCount > 0 &&
    metricCount <= 4;
  const elapsed = useElapsedSeconds(running, message.steps?.[0]?.startedAt);
  const waiting =
    running && !hasBlocks && !message.content && !message.refusal && !message.clarification;
  const openReport =
    onOpenReport && hasReport(message) ? () => onOpenReport(message.answerId!) : undefined;

  const openPanel = useOpenTurnPanel();
  // A document's passage is read in the panel's Nguồn tab.
  const openCitation = openPanel
    ? (c: Citation) => c.type === 'document' && openPanel('sources', String(c.index))
    : undefined;
  const steps = message.steps ?? [];
  // While the turn runs its live steps stay one click away, before and after the first block.
  const runningLine = (label: string) => (
    <p className="m-0 text-muted-foreground da-body" data-testid="running-status">
      {label}
      {elapsed !== null ? ` · ${elapsed} giây` : ''}
      {openPanel && (
        <>
          {' · '}
          <Button
            kind="ghost"
            size="sm"
            onClick={() => openPanel('steps')}
            className="h-auto px-0 py-0 align-baseline text-primary da-body"
          >
            Xem các bước
          </Button>
        </>
      )}
    </p>
  );

  return (
    <article className="group/turn flex flex-col gap-da-md" aria-label="Câu trả lời của agent">
      {waiting && runningLine('Đang tính')}

      {message.refusal ? (
        <RefusalCard
          refusal={message.refusal}
          onRetry={onRetryRefusal}
          onRephrase={onRephrase}
          disabled={busy}
        />
      ) : message.clarification ? (
        <>
          {message.content && <MarkdownContent text={message.content} />}
          <ClarificationCard
            clarification={message.clarification}
            answered={answeredWith}
            disabled={busy}
            onAnswer={(reply) => onAnswerClarification(message.id, reply)}
          />
        </>
      ) : hasBlocks ? (
        <>
          {/* The blocks streamed before the turn failed: a partial answer, said so above it. */}
          {failed && (
            <Notice tone="error">
              {message.content || 'Agent không trả lời được câu hỏi này.'}
            </Notice>
          )}
          <AnswerBlocks
            message={message}
            onOpenCitation={openCitation}
            onExportCsv={onExportCsv ? () => onExportCsv(message) : undefined}
            onSaveToSession={onSaveSession ? () => onSaveSession(message) : undefined}
            onPick={message.drill && finished && !busy ? setPicked : undefined}
            onAsk={finished && !busy ? onAsk : undefined}
            onOpenExplore={onOpenExplore}
            trust={trustOnFigure ? trust : undefined}
          />
          {/* A report in sections, as /report asks for, is read best as one. */}
          {openReport && reportOutline(message.blocks).length >= 2 && (
            <Button kind="secondary" size="sm" icon="file" onClick={openReport} className="w-fit">
              Mở báo cáo
            </Button>
          )}
        </>
      ) : (
        message.content && (
          <p
            className={
              message.status === 'error' ? 'm-0 text-error da-body' : 'm-0 text-foreground da-body'
            }
          >
            {message.content}
          </p>
        )
      )}

      {running &&
        !waiting &&
        !message.refusal &&
        !message.clarification &&
        runningLine('Vẫn đang làm')}

      {message.drill && finished && (
        <DrillPicker
          drill={message.drill}
          members={(message.chartSpecs?.[0]?.data ?? []).map((d) =>
            String(d[message.chartSpecs![0].x_key] ?? ''),
          )}
          picked={picked}
          onPick={setPicked}
          onAsk={onAsk}
          disabled={busy}
        />
      )}

      {message.proposal && finished && <DecompositionCard proposal={message.proposal} />}

      {finished && !message.refusal && !message.clarification && (
        <HowCalculated
          message={message}
          onEditReading={onEditReading && ((chip, value) => onEditReading(message.id, chip, value))}
        />
      )}

      {!running && openPanel && (steps.length > 0 || message.stepsRecorded === false) && (
        <Button
          kind="ghost"
          size="sm"
          icon="sparkles"
          onClick={() => openPanel('steps')}
          className="-ml-da-sm w-fit max-w-full px-da-sm text-muted-foreground"
        >
          <span className="truncate">
            {steps.length ? `Cách làm · ${stepsSummary(steps, message.durationMs)}` : 'Cách làm'}
          </span>
        </Button>
      )}

      {finished &&
        !message.refusal &&
        !message.clarification &&
        (message.content || hasBlocks) &&
        (!trustOnFigure || trust.breakdown || message.verification || reported) && (
          <div className="flex flex-wrap items-center gap-da-md">
            {!trustOnFigure && <TrustLabel trust={trust} />}
            {trustOnFigure && trust.breakdown && (
              <span className="text-muted-foreground da-caption">({trust.breakdown})</span>
            )}
            {message.verification && <ConfidenceMeter verification={message.verification} />}
            {reported && <Badge tone="warning">Đang kiểm tra</Badge>}
            {message.verification && <VerifierBadge verification={message.verification} />}
          </div>
        )}

      {finished && !message.refusal && !!message.suggestions?.length && (
        // E5: each once, at most three, whichever path wrote them.
        <SuggestionPills
          label="Hỏi tiếp"
          items={[...new Set(message.suggestions)].slice(0, 3)}
          onPick={onAsk}
          disabled={busy}
        />
      )}

      {!running && message.answerId && (
        <div
          className={
            last
              ? undefined
              : 'opacity-0 transition-opacity duration-150 group-focus-within/turn:opacity-100 group-hover/turn:opacity-100'
          }
        >
          <TurnFooter
            timestamp={message.timestamp}
            text={message.content}
            receipt={hasReceipt(message)}
            answerId={message.answerId}
            myFeedback={message.myFeedback ?? null}
            reportPending={reportedNow || Boolean(message.myReportPending)}
            onRetry={() => onRetry(message.id)}
            onReported={() => setReportedNow(true)}
            onReceipt={() => onReceipt(message.answerId!)}
            onSaveKnowledge={onSaveKnowledge ? () => onSaveKnowledge(message.answerId!) : undefined}
            onSaveSession={onSaveSession ? () => onSaveSession(message) : undefined}
            answeredBy={message.answeredBy}
            onOpenAgent={onOpenAgent}
            onOpenReport={openReport}
            onExport={
              run && (run.rows.length > 0 || message.answerId)
                ? () => setExportOpen(true)
                : undefined
            }
          />
        </div>
      )}

      {/* A failed turn has no answer to report or copy, but its question can be asked again. */}
      {failed && !message.answerId && message.questionText && (
        <div>
          <Button kind="ghost" size="sm" icon="refresh" onClick={() => onRetry(message.id)}>
            Hỏi lại
          </Button>
        </div>
      )}

      {run && (
        <ExportDialog
          open={exportOpen}
          run={run}
          onClose={() => setExportOpen(false)}
          onExportCsv={run.rows.length && onExportCsv ? () => onExportCsv(message) : undefined}
          onExportXlsx={
            message.answerId
              ? async () => {
                  await requestXlsx(message.answerId!);
                  openPanel?.('files');
                }
              : undefined
          }
        />
      )}
    </article>
  );
}

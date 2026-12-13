import { useMemo, useState } from 'react';
import { Badge } from '../../../design-system/Badge';
import { Button } from '../../../design-system/Button';
import { Notice } from '../../../design-system/Notice';
import { StatusDot } from '../../../design-system/StatusDot';
import { exportAnswer } from '../../../lib/v1/exports';
import type { ExploreHandoff } from '../../explore/handoff';
import { hasReceipt } from '../answerMessage';
import { ClarificationCard } from '../components/ClarificationCard';
import { ConfidenceMeter } from '../components/ConfidenceMeter';
import { DecompositionCard } from '../components/DecompositionCard';
import { DrillPicker } from '../components/DrillPicker';
import { ExportDialog } from '../components/ExportDialog';
import { MarkdownContent } from '../components/MarkdownContent';
import { RefusalCard } from '../components/RefusalCard';
import { VerifierBadge } from '../components/VerifierBadge';
import { answerTrust } from '../trust';
import type { AskMessage, Citation, ClarificationReply } from '../types';
import type { TurnStep } from '../steps';
import { AnswerBlocks } from './blocks/AnswerBlocks';
import { StepTimeline } from './StepTimeline';
import { TurnFooter } from './TurnFooter';

/*
 * One turn of the agent, top to bottom: its answer — a refusal card, a question back, or the
 * answer's blocks — the "why" decomposition it proposes, one line on what it did (StepTimeline,
 * the only line while it runs), the trust label every finished answer carries (invariant 14),
 * the next questions it offers, and the footer.
 */

/** UC-01-06 Xuất: the server builds the file (POST /v1/answers/{id}/exports) and hands back a
 *  signed link; the browser follows it. */
async function downloadAnswerXlsx(answerId: string) {
  const job = await exportAnswer(answerId, 'xlsx');
  if (job.download_url) window.location.assign(job.download_url);
}

function forecastIdOf(steps: TurnStep[] | undefined): string | null {
  for (const step of steps ?? []) {
    const id = step.detail?.forecast_id;
    if (typeof id === 'string' && id) return id;
    for (const child of step.children) {
      const nested = child.detail?.forecast_id;
      if (typeof nested === 'string' && nested) return nested;
    }
  }
  return null;
}

const TRUST_DOT = { success: 'success', primary: 'primary', warning: 'warning', info: 'info', neutral: 'neutral' } as const;

export function AssistantTurn({
  message,
  busy,
  onRetry,
  onReport,
  onReceipt,
  onSaveKnowledge,
  onSaveSession,
  onAsk,
  onAnswerClarification,
  onRetryRefusal,
  onRephrase,
  onOpenCitation,
  onOpenForecast,
  onExportCsv,
  onOpenExplore,
  answeredWith,
  reported = false,
}: {
  /** The question that answered this turn's question back: the card is then read only. */
  answeredWith?: string;
  message: AskMessage;
  busy: boolean;
  /** The reader reported this answer: it shows "Đang kiểm tra" until it is reviewed. */
  reported?: boolean;
  onRetry: (id: string) => void;
  onReport: (message: AskMessage) => void;
  onReceipt: (answerId: string) => void;
  onSaveKnowledge?: (answerId: string) => void;
  onSaveSession?: (message: AskMessage) => void;
  onAsk: (text: string) => void;
  onAnswerClarification: (id: string, reply: ClarificationReply) => void;
  onRetryRefusal?: () => void;
  onRephrase?: () => void;
  onOpenCitation?: (citation: Citation) => void;
  /** Opens Forecast Studio / the job for what-if — not embedded in chat. */
  onOpenForecast?: (forecastId: string) => void;
  onExportCsv?: (message: AskMessage) => void;
  /** "Mở trong Khám phá" on a chart or table of the answer (E3). */
  onOpenExplore?: (handoff: ExploreHandoff) => void;
}) {
  const running = message.status === 'streaming';
  const failed = message.status === 'error';
  const finished = !running && !failed;
  const hasBlocks = (message.blocks?.length ?? 0) > 0;
  const [picked, setPicked] = useState<string | null>(null);
  const [exportOpen, setExportOpen] = useState(false);
  const run = message.evidence?.runs[0] ?? null;
  const forecastId = useMemo(() => forecastIdOf(message.steps), [message.steps]);
  // Every finished answer carries a trust label (invariant 14): the one the server gave, else the
  // one its runs and citations imply, down to "no evidence".
  const trust = useMemo(
    () => message.trust ?? answerTrust(message.evidence?.runs ?? [], message.citations ?? []),
    [message.trust, message.evidence, message.citations],
  );

  // E1: one line on what the agent did. While it runs it is all there is; once the turn ends the
  // answer leads and the line sits under it.
  const timeline = (
    <StepTimeline
      steps={message.steps ?? []}
      running={running}
      durationMs={message.durationMs}
      recorded={message.stepsRecorded !== false}
      // "Đang chờ làm rõ từ người hỏi" is no longer so once the question back is answered.
      operatorWhy={message.clarification && answeredWith !== undefined ? undefined : message.operatorWhy}
    />
  );

  return (
    <article className="flex flex-col gap-da-md" aria-label="Câu trả lời của agent">
      {running && timeline}

      {message.refusal ? (
        <RefusalCard refusal={message.refusal} onRetry={onRetryRefusal} onRephrase={onRephrase} disabled={busy} />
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
          {failed && <Notice tone="error">{message.content || 'Agent không trả lời được câu hỏi này.'}</Notice>}
          <AnswerBlocks
          message={message}
          onOpenCitation={onOpenCitation}
          onExportCsv={onExportCsv ? () => onExportCsv(message) : undefined}
          onSaveToSession={onSaveSession ? () => onSaveSession(message) : undefined}
          onPick={message.drill && finished && !busy ? setPicked : undefined}
          onAsk={finished && !busy ? onAsk : undefined}
          onOpenExplore={onOpenExplore}
          />
        </>
      ) : (
        message.content && (
          <p className={message.status === 'error' ? 'm-0 text-error da-body' : 'm-0 text-foreground da-body'}>
            {message.content}
          </p>
        )
      )}

      {message.drill && finished && (
        <DrillPicker
          drill={message.drill}
          members={(message.chartSpecs?.[0]?.data ?? []).map((d) => String(d[message.chartSpecs![0].x_key] ?? ''))}
          picked={picked}
          onPick={setPicked}
          onAsk={onAsk}
          disabled={busy}
        />
      )}

      {message.proposal && finished && <DecompositionCard proposal={message.proposal} />}

      {!running && timeline}

      {finished && !message.refusal && !message.clarification && (message.content || hasBlocks) && (
        <div className="flex flex-wrap items-center gap-da-md">
          <span data-testid="trust-label" title={trust.meaning} className="inline-flex items-center gap-da-sm">
            <StatusDot tone={TRUST_DOT[trust.tone]}>{trust.label}</StatusDot>
            {trust.breakdown && <span className="text-muted-foreground da-caption">({trust.breakdown})</span>}
          </span>
          {message.verification && <ConfidenceMeter verification={message.verification} />}
          {reported && <Badge tone="warning">Đang kiểm tra</Badge>}
          {message.verification && <VerifierBadge verification={message.verification} />}
          {forecastId && onOpenForecast && (
            <button
              type="button"
              onClick={() => onOpenForecast(forecastId)}
              className="text-primary da-body-strong hover:underline"
            >
              Mở studio / kịch bản
            </button>
          )}
        </div>
      )}

      {finished && !message.refusal && !!message.suggestions?.length && (
        <div className="flex flex-wrap gap-da-sm" aria-label="Hỏi tiếp">
          {/* E5: each once, at most three, whichever path wrote them (the governed path's own
              suggestions were four). */}
          {[...new Set(message.suggestions)].slice(0, 3).map((q) => (
            <button
              key={q}
              type="button"
              disabled={busy}
              onClick={() => onAsk(q)}
              className="inline-flex items-center gap-da-xs rounded-md border border-border px-da-md py-[5px] text-foreground da-body-small hover:bg-subtle disabled:opacity-50"
            >
              {q}
            </button>
          ))}
        </div>
      )}

      {!running && message.answerId && (
        <TurnFooter
          timestamp={message.timestamp}
          text={message.content}
          receipt={hasReceipt(message)}
          onRetry={() => onRetry(message.id)}
          onReport={() => onReport(message)}
          onReceipt={() => onReceipt(message.answerId!)}
          onSaveKnowledge={onSaveKnowledge ? () => onSaveKnowledge(message.answerId!) : undefined}
          onSaveSession={onSaveSession ? () => onSaveSession(message) : undefined}
          onExport={run && (run.rows.length > 0 || message.answerId) ? () => setExportOpen(true) : undefined}
          reported={reported}
        />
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
          onExportXlsx={message.answerId ? () => downloadAnswerXlsx(message.answerId!) : undefined}
        />
      )}
    </article>
  );
}

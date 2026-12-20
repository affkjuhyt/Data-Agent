/** Test-only: the old AnswerBlock props mapped onto AssistantTurn, so the scenarios its tests
 *  pinned (trust label, citations, refusal card, actions) keep running against the new turn. */
import { vi } from 'vitest';
import type { AskMessage, Citation } from '../types';
import { TurnPanelOpener } from '../hooks/useTurnPanel';
import { AssistantTurn } from './AssistantTurn';

export function TurnForTest({
  msg,
  onOpenCitation,
  onSuggestion,
  onRetry,
  onSaveKnowledge,
  onOpenReceipt,
}: {
  msg: AskMessage;
  question?: string;
  onOpenCitation?: (c: Citation) => void;
  onSuggestion?: (q: string) => void;
  onRetry?: () => void;
  onSaveKnowledge?: () => void;
  onOpenReceipt?: () => void;
}) {
  const blocks = msg.blocks ?? [
    ...(msg.content ? [{ type: 'markdown', id: `${msg.id}-m`, content: msg.content }] : []),
    ...(msg.citations?.length
      ? [{ type: 'citations', id: `${msg.id}-c`, items: msg.citations }]
      : []),
  ];
  // A citation opened from the turn goes to the turn panel's Nguồn tab, as `[n]`.
  const openPanel = (tab: string, focus?: string) =>
    tab === 'sources' && onOpenCitation?.(msg.citations!.find((c) => String(c.index) === focus)!);
  return (
    <TurnPanelOpener.Provider value={onOpenCitation ? openPanel : null}>
      <AssistantTurn
        message={{
          ...msg,
          blocks,
          answerId: msg.answerId ?? (onOpenReceipt || onSaveKnowledge ? 'answer-1' : undefined),
        }}
        busy={false}
        onRetry={vi.fn()}
        onReceipt={() => onOpenReceipt?.()}
        onSaveKnowledge={onSaveKnowledge ? () => onSaveKnowledge() : undefined}
        onAsk={(q) => onSuggestion?.(q)}
        onAnswerClarification={vi.fn()}
        onRetryRefusal={onRetry}
        onExportCsv={vi.fn()}
      />
    </TurnPanelOpener.Provider>
  );
}

import { useEffect, useMemo, useRef } from 'react';
import { DetailPanel } from '../../../design-system/DetailPanel';
import { Tabs } from '../../../design-system/Tabs';
import type { ExploreHandoff } from '../../explore/handoff';
import { CitationPanel } from '../components/CitationPanel';
import type { PanelTab } from '../hooks/useTurnPanel';
import type { AskMessage, Citation } from '../types';
import { StepTimeline, stepsSummary, useElapsedSeconds } from './StepTimeline';
import { TurnFiles, useTurnFiles } from './TurnFiles';
import { TurnQueries, turnQueries } from './TurnQueries';

/*
 * "Cách làm": one turn's steps, queries, sources and files beside the chat (docs/design/ui.md §5.7), the
 * detail of a master–detail screen. The answer in the thread stays whole without it; this only
 * adds what the agent did, read through the routes that check the reader's rights.
 */

// Within this many pixels of the bottom the steps tab follows the newest step.
const FOLLOW_SLACK = 40;

export function TurnPanel({
  message,
  question,
  operatorWhy,
  tab,
  focus,
  onShow,
  onClose,
  onOpenDocument,
  onOpenExplore,
}: {
  message: AskMessage;
  question: string;
  operatorWhy?: string;
  tab: PanelTab;
  focus?: string;
  onShow: (tab: PanelTab, focus?: string) => void;
  onClose: () => void;
  onOpenDocument: (citation: Citation) => void;
  onOpenExplore?: (handoff: ExploreHandoff) => void;
}) {
  const running = message.status === 'streaming';
  const steps = message.steps ?? [];
  const queries = useMemo(() => turnQueries(message), [message]);
  const citations = message.citations ?? [];
  const files = useTurnFiles(message);
  const elapsed = useElapsedSeconds(running, steps[0]?.startedAt);
  const counts: Record<PanelTab, number> = {
    steps: steps.length,
    data: queries.length,
    sources: citations.length,
    files: files.count,
  };
  // A tab with nothing in it is off; the steps tab always says how the turn went.
  const shown = tab !== 'steps' && counts[tab] === 0 ? 'steps' : tab;

  const following = useRef(true);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    following.current = true;
  }, [message.id, shown]);
  useEffect(() => {
    if (running && shown === 'steps' && following.current)
      end.current?.scrollIntoView?.({ block: 'end' });
  }, [steps, running, shown]);

  return (
    <div
      className="contents"
      onScrollCapture={(event) => {
        const el = event.target as HTMLElement;
        // Only the panel's body: a wide rows table or an SQL box scrolls on its own.
        if (el.parentElement?.tagName !== 'ASIDE') return;
        following.current = el.scrollHeight - el.scrollTop - el.clientHeight < FOLLOW_SLACK;
      }}
    >
      <DetailPanel
        label="Cách làm"
        // A stable title: a new turn must not move focus as a row opened by a click does.
        title="Cách làm"
        onClose={onClose}
        toolbar={
          <div className="shrink-0 border-b border-border px-4 pt-da-sm">
            <p className="m-0 truncate text-foreground da-body-strong" title={question}>
              {question}
            </p>
            <p className="m-0 text-muted-foreground da-caption" data-testid="turn-panel-status">
              {running
                ? `Đang chạy${elapsed !== null ? ` · ${elapsed} giây` : ''}`
                : stepsSummary(steps, message.durationMs)}
            </p>
            <Tabs<PanelTab>
              label="Cách làm"
              value={shown}
              onChange={(next) => onShow(next)}
              className="border-b-0"
              items={[
                { value: 'steps', label: 'Các bước', count: counts.steps },
                { value: 'data', label: 'Dữ liệu', count: counts.data, disabled: !counts.data },
                {
                  value: 'sources',
                  label: 'Nguồn',
                  count: counts.sources,
                  disabled: !counts.sources,
                },
                { value: 'files', label: 'Tệp', count: counts.files, disabled: !counts.files },
              ]}
            />
          </div>
        }
      >
        {shown === 'steps' ? (
          <>
            <StepTimeline
              steps={steps}
              running={running}
              recorded={message.stepsRecorded !== false}
              operatorWhy={operatorWhy}
              onShowData={(id) => onShow('data', id)}
            />
            <div ref={end} />
          </>
        ) : shown === 'data' ? (
          <TurnQueries queries={queries} focus={focus} onOpenExplore={onOpenExplore} />
        ) : shown === 'files' ? (
          <TurnFiles message={message} files={files} />
        ) : (
          <CitationPanel citations={citations} focus={Number(focus)} onOpen={onOpenDocument} />
        )}
      </DetailPanel>
    </div>
  );
}

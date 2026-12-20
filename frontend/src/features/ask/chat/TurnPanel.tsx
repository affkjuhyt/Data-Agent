import { useEffect, useMemo, useRef, useState } from 'react';
import { Button } from '../../../design-system/Button';
import { DetailPanel } from '../../../design-system/DetailPanel';
import { Tabs } from '../../../design-system/Tabs';
import { cn } from '../../../lib/utils';
import type { ExploreHandoff } from '../../explore/handoff';
import { downloadAnswerXlsx, ExportDialog } from '../components/ExportDialog';
import { csvFileName, downloadCsv, toCsv } from '../exportCsv';
import type { PanelTab } from '../hooks/useTurnPanel';
import { CITATION_TAGS } from '../labels';
import type { AskMessage, Citation } from '../types';
import { StepTimeline, stepsSummary, useElapsedSeconds } from './StepTimeline';
import { TurnQueries, turnQueries } from './TurnQueries';

/*
 * "Cách làm": one turn's steps, queries and sources beside the chat (docs/design/ui.md §5.7), the
 * detail of a master–detail screen. The answer in the thread stays whole without it; this only
 * adds what the agent did, read through the routes that check the reader's rights.
 */

// Within this many pixels of the bottom the steps tab follows the newest step.
const FOLLOW_SLACK = 40;

function Sources({
  citations,
  focus,
  onOpenDocument,
}: {
  citations: Citation[];
  focus?: string;
  onOpenDocument: (citation: Citation) => void;
}) {
  const focused = useRef<HTMLLIElement>(null);
  useEffect(() => focused.current?.scrollIntoView?.({ block: 'nearest' }), [focus]);
  return (
    <ol className="m-0 flex list-none flex-col gap-da-md p-0">
      {citations.map((c) => (
        <li
          key={c.index}
          ref={String(c.index) === focus ? focused : undefined}
          aria-current={String(c.index) === focus || undefined}
          className={cn(
            'flex flex-col gap-da-xs rounded-md border p-da-sm',
            String(c.index) === focus ? 'border-primary' : 'border-border',
          )}
        >
          <p className="m-0 flex flex-wrap items-baseline gap-da-sm">
            <span className="text-primary da-label">[{c.index}]</span>
            <span className="text-foreground da-body-strong">{c.source}</span>
            <span className="text-muted-foreground da-caption">
              {CITATION_TAGS[c.type] ?? c.type}
            </span>
          </p>
          <blockquote className="m-0 border-l-2 border-border px-da-sm text-foreground da-body-small">
            {c.snippet}
          </blockquote>
          {c.type === 'document' && c.doc_id && (
            <Button
              kind="ghost"
              size="sm"
              onClick={() => onOpenDocument(c)}
              className="h-auto self-start px-0 py-0 text-primary da-body-small"
            >
              Mở đoạn gốc
            </Button>
          )}
        </li>
      ))}
    </ol>
  );
}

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
  const elapsed = useElapsedSeconds(running, steps[0]?.startedAt);
  const [exportOpen, setExportOpen] = useState(false);
  const run = message.evidence?.runs[0];
  const counts: Record<PanelTab, number> = {
    steps: steps.length,
    data: queries.length,
    sources: citations.length,
  };
  // A tab with nothing in it is off; the steps tab always says how the turn went.
  const shown = tab !== 'steps' && counts[tab] === 0 ? 'steps' : tab;

  const following = useRef(true);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (running && shown === 'steps' && following.current)
      end.current?.scrollIntoView?.({ block: 'end' });
  }, [steps, running, shown]);

  return (
    <div
      className="contents"
      onScrollCapture={(event) => {
        const el = event.target as HTMLElement;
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
          <TurnQueries
            key={focus}
            queries={queries}
            focus={focus}
            onOpenExplore={onOpenExplore}
            onExport={run && message.answerId ? () => setExportOpen(true) : undefined}
          />
        ) : (
          <Sources citations={citations} focus={focus} onOpenDocument={onOpenDocument} />
        )}
      </DetailPanel>
      {run && message.answerId && (
        <ExportDialog
          open={exportOpen}
          run={run}
          onClose={() => setExportOpen(false)}
          onExportCsv={
            run.rows.length
              ? () =>
                  downloadCsv(csvFileName(question || 'cau-tra-loi'), toCsv(run.columns, run.rows))
              : undefined
          }
          onExportXlsx={() => downloadAnswerXlsx(message.answerId!)}
        />
      )}
    </div>
  );
}

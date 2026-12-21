import { useState } from 'react';
import { Button } from '../../../design-system/Button';
import { Icon } from '../../../design-system/Icon';
import { Select } from '../../../design-system/Select';
import { chipDraft, chipEditor, chipValue } from '../chipEdit';
import { useOpenTurnPanel } from '../hooks/useTurnPanel';
import type { ReadingChip } from '../interpretation';
import type { AskMessage } from '../types';
import type { MetricBlock } from './blocks/MetricCards';

const str = (v: unknown) => (typeof v === 'string' ? v : '');

function sqlRunId(message: AskMessage): string | null {
  for (const block of message.blocks ?? []) {
    if (block.type !== 'sql') continue;
    const id = (block as { query_run_id?: unknown }).query_run_id;
    if (typeof id === 'string' && id) return id;
  }
  return message.evidence?.runs[0]?.id || null;
}

/** "Cách tính": the metric and the cut, then "Xem SQL" to its query in the turn panel. Closed
 *  until asked, except in a report. */
export function HowCalculated({
  message,
  onEditReading,
  defaultOpen = false,
}: {
  message: AskMessage;
  defaultOpen?: boolean;
  /** Saves the edited chip as a new plan version and runs the question again; rejects with the api's reason. */
  onEditReading?: (chip: ReadingChip, value: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [error, setError] = useState<string>();
  const openPanel = useOpenTurnPanel();
  const submit = async (chip: ReadingChip) => {
    setError(undefined);
    try {
      await onEditReading?.(chip, chipValue(chip.raw ?? {}, draft));
      setEditing(null);
    } catch (e) {
      setError((e as Error).message);
    }
  };
  const metrics = (message.blocks ?? []).filter(
    (b) => b.type === 'metric',
  ) as unknown as MetricBlock[];
  const scope = (message.reading ?? []).filter((chip) => chip.label !== 'Chỉ số');
  const proven = message.evidence?.runs[0]?.metric;
  const queryRunId = sqlRunId(message);
  if (metrics.length === 0 && scope.length === 0 && !proven && !queryRunId) return null;

  return (
    <div className="flex flex-col gap-da-xs">
      <Button
        kind="ghost"
        size="sm"
        icon="database"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="w-fit px-0 text-muted-foreground"
      >
        Cách tính
        <Icon name={open ? 'chevron-down' : 'chevron-right'} size={14} />
      </Button>
      {open && (
        <div className="flex flex-col gap-da-sm">
          {metrics.map((metric) => {
            const cut = Object.entries(metric.dimensions ?? {})
              .map(([key, value]) => `${key}: ${String(value)}`)
              .join(' · ');
            return (
              <p key={metric.id} className="m-0 text-foreground da-body-small">
                {metric.label}
                {cut && <span className="text-muted-foreground"> · {cut}</span>}
              </p>
            );
          })}
          {proven?.definition && (
            <p className="m-0 text-muted-foreground da-body-small">{proven.definition}</p>
          )}
          {scope.map((chip) => {
            const editor = onEditReading && message.plan ? chipEditor(chip.raw) : null;
            return editing === chip.key ? (
              <form
                key={chip.key}
                className="flex items-center gap-da-sm"
                onSubmit={(event) => {
                  event.preventDefault();
                  void submit(chip);
                }}
              >
                {editor?.type === 'choice' ? (
                  <Select
                    label={chip.label}
                    options={editor.options}
                    value={draft}
                    onChange={setDraft}
                    size="sm"
                  />
                ) : (
                  <input
                    autoFocus
                    aria-label={chip.label}
                    placeholder={editor?.type === 'text' ? editor.hint : undefined}
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    className="min-w-0 flex-1 rounded-sm border border-ring bg-card px-da-sm py-[3px] text-foreground outline-none da-body-small"
                  />
                )}
                <Button kind="primary" size="sm" type="submit" disabled={!draft.trim()}>
                  Chạy lại
                </Button>
                <Button kind="ghost" size="sm" type="button" onClick={() => setEditing(null)}>
                  Huỷ
                </Button>
              </form>
            ) : (
              <p key={chip.key} className="m-0 text-muted-foreground da-body-small">
                {chip.label}: {chip.value}
                {editor && (
                  <Button
                    kind="ghost"
                    size="sm"
                    aria-label={`Sửa ${chip.label}: ${chip.value}`}
                    onClick={() => {
                      setDraft(chipDraft(chip.raw ?? {}));
                      setError(undefined);
                      setEditing(chip.key);
                    }}
                    className="ml-da-sm h-auto px-0 py-0 text-primary da-caption"
                  >
                    Sửa
                  </Button>
                )}
              </p>
            );
          })}
          {error && <p className="m-0 text-error da-caption">Không chạy lại được: {error}</p>}
          {queryRunId && openPanel && (
            <Button
              kind="ghost"
              size="sm"
              onClick={() => openPanel('data', queryRunId)}
              className="h-auto w-fit px-0 py-0 text-primary da-body-small"
            >
              Xem SQL
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

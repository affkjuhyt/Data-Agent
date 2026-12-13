import { useState } from 'react';
import { Icon } from '../../../design-system/Icon';
import type { AskMessage } from '../types';
import type { MetricBlock } from './blocks/MetricCards';
import { RunSql } from './RunSql';

const str = (v: unknown) => (typeof v === 'string' ? v : '');

function sqlRunId(message: AskMessage): string | null {
  for (const block of message.blocks ?? []) {
    if (block.type !== 'sql') continue;
    const id = (block as { query_run_id?: unknown }).query_run_id;
    if (typeof id === 'string' && id) return id;
  }
  return message.evidence?.runs[0]?.id || null;
}

/** "Cách tính": the metric, the cut, then the SQL that ran. Closed until asked. */
export function HowCalculated({ message }: { message: AskMessage }) {
  const [open, setOpen] = useState(false);
  const metrics = (message.blocks ?? []).filter(
    (b) => b.type === 'metric',
  ) as unknown as MetricBlock[];
  const scope = (message.reading ?? []).filter((chip) => chip.label !== 'Chỉ số');
  const proven = message.evidence?.runs[0]?.metric;
  const queryRunId = sqlRunId(message);
  if (metrics.length === 0 && scope.length === 0 && !proven && !queryRunId) return null;

  return (
    <div className="flex flex-col gap-da-xs">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex w-fit items-center gap-da-xs text-muted-foreground da-label hover:text-foreground"
      >
        <Icon name="database" size={14} />
        Cách tính
        <Icon name={open ? 'chevron-down' : 'chevron-right'} size={14} />
      </button>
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
          {scope.map((chip) => (
            <p key={chip.key} className="m-0 text-muted-foreground da-body-small">
              {chip.label}: {chip.value}
            </p>
          ))}
          {queryRunId && <RunSql queryRunId={queryRunId} />}
        </div>
      )}
    </div>
  );
}

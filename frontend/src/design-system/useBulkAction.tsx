import type { QueryKey } from '@tanstack/react-query';
import { useRef, useState, type ReactNode } from 'react';
import { formatNumber } from '../lib/formatVN';
import { useV1Mutation } from '../lib/v1/useV1';
import { ConfirmDialog } from './ConfirmDialog';
import { useToast } from './Toast';

interface Settled<T> {
  done: T[];
  failed: T[];
  /** Each distinct refusal message, empty when none failed. */
  reason: string;
}

/** One call per row, each on its own: one refusal does not hide which rows went through. */
async function settleEach<T>(
  rows: T[],
  call: (row: T) => Promise<unknown>,
  name: (row: T) => string,
): Promise<Settled<T>> {
  const results = await Promise.allSettled(rows.map(call));
  const reasons = results.flatMap((r, index) =>
    r.status === 'rejected' ? [`${name(rows[index])}: ${(r.reason as Error).message}`] : [],
  );
  return {
    done: rows.filter((_, index) => results[index].status === 'fulfilled'),
    failed: rows.filter((_, index) => results[index].status === 'rejected'),
    reason: [...new Set(reasons)].join(' '),
  };
}

/**
 * An action on chosen rows (delete, archive, restore): one api call per row, a toast that says
 * which went through. With `confirm` it asks first, and the refused rows stay in the dialog with
 * the reason.
 */
export function useBulkAction<T>({
  act,
  invalidates,
  verb,
  noun,
  name,
  confirm,
  doneHint = '',
  onDone,
}: {
  act: (row: T) => Promise<unknown>;
  invalidates: QueryKey[];
  /** Lower case: the toast puts it mid-sentence. */
  verb: string;
  noun: string;
  name: (row: T) => string;
  /** The confirm dialog's text; without it the action runs at once. */
  confirm?: ReactNode | ((rows: T[]) => ReactNode);
  /** Added to the success toast: what to do next. */
  doneHint?: string;
  onDone?: (done: T[]) => void;
}) {
  const toast = useToast();
  const [asked, setAsked] = useState<T[]>([]);
  const [refusal, setRefusal] = useState('');
  const clearSelection = useRef<(() => void) | undefined>(undefined);
  const command = useV1Mutation((rows: T[]) => settleEach(rows, act, name), {
    invalidates,
    onSuccess: ({ done, failed, reason }) => {
      clearSelection.current?.();
      setAsked(failed);
      setRefusal(reason);
      onDone?.(done);
      toast(
        failed.length === 0
          ? {
              tone: 'success',
              message: `Đã ${verb} ${formatNumber(done.length)} ${noun}.${doneHint && ` ${doneHint}`}`,
            }
          : {
              tone: 'error',
              message: `Đã ${verb} ${done.length}/${done.length + failed.length} ${noun}. Chưa được: ${failed.map(name).join(', ')}. ${reason}`,
            },
      );
    },
  });
  const run = (rows: T[], clear?: () => void) => {
    clearSelection.current = clear;
    setRefusal('');
    if (confirm) setAsked(rows);
    else command.run(rows);
  };
  const label = verb.charAt(0).toUpperCase() + verb.slice(1);
  const dialog = confirm && (
    <ConfirmDialog
      open={asked.length > 0}
      title={
        asked.length === 1 ? `${label} ${name(asked[0])}?` : `${label} ${asked.length} ${noun}?`
      }
      confirmLabel={label}
      loading={command.pending}
      error={refusal || undefined}
      onConfirm={() => command.run(asked)}
      onCancel={() => setAsked([])}
    >
      {typeof confirm === 'function' ? confirm(asked) : confirm}
    </ConfirmDialog>
  );
  return { run, dialog };
}

import type { QueryKey } from '@tanstack/react-query';
import { useRef, useState, type ReactNode } from 'react';
import { settleEach, settledToast } from '../lib/settleEach';
import { useV1Mutation } from '../lib/v1/useV1';
import { ConfirmDialog } from './ConfirmDialog';
import { useToast } from './Toast';

/**
 * A command on chosen rows behind a confirm (delete, archive): one api call per row, the toast
 * says which went through, and the refused rows stay in the dialog with the reason.
 */
export function useConfirmedBulk<T>({
  act,
  invalidates,
  verb,
  noun,
  name,
  body,
  onDone,
}: {
  act: (row: T) => Promise<unknown>;
  invalidates: QueryKey[];
  /** Lower case, as in the toast: "xoá", "lưu trữ". */
  verb: string;
  noun: string;
  name: (row: T) => string;
  body: ReactNode;
  onDone?: (done: T[]) => void;
}) {
  const toast = useToast();
  const [asked, setAsked] = useState<T[]>([]);
  const [refusal, setRefusal] = useState('');
  const clearSelection = useRef<(() => void) | undefined>(undefined);
  const command = useV1Mutation((rows: T[]) => settleEach(rows, act), {
    invalidates,
    onSuccess: (outcome) => {
      clearSelection.current?.();
      setAsked(outcome.failed);
      setRefusal(outcome.reason);
      onDone?.(outcome.done);
      toast(settledToast(outcome, verb, noun, name));
    },
  });
  const ask = (rows: T[], clear?: () => void) => {
    clearSelection.current = clear;
    setRefusal('');
    setAsked(rows);
  };
  const label = verb.charAt(0).toUpperCase() + verb.slice(1);
  const dialog = (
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
      {body}
    </ConfirmDialog>
  );
  return { ask, dialog };
}

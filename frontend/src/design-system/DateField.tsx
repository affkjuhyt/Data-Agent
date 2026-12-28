import {
  parseDate,
  parseDateTime,
  type CalendarDate,
  type CalendarDateTime,
} from '@internationalized/date';
import { useContext, useEffect } from 'react';
import {
  DateField as AriaDateField,
  DateFieldStateContext,
  DateInput,
  DateSegment,
  I18nProvider,
} from 'react-aria-components';
import { cn } from '../lib/utils';
import { Icon } from './Icon';

/*
 * A date (or date and time) typed day / month / year in that order, whatever the browser's
 * language: the native <input type="date"> drew the browser's order (mm/dd/yyyy in an English
 * browser) on a Vietnamese screen. React Aria's DateField: segments typed or stepped with the arrow
 * keys, min and max held, read by screen readers part by part. The value stays the ISO string the
 * native input gave ("2026-10-20", "2026-10-20T08:30"), '' when empty, so callers did not change.
 * Drawn as the design system's Input: 32px, radius-md, the ring on focus. DatePicker adds a calendar.
 */

export type Granular = CalendarDate | CalendarDateTime;

export const readDate = (value: string | undefined, withTime: boolean): Granular | null => {
  if (!value) return null;
  try {
    return withTime ? parseDateTime(value) : parseDate(value.slice(0, 10));
  } catch {
    return null;
  }
};

export const writeDate = (value: Granular | null, withTime: boolean) =>
  value ? value.toString().slice(0, withTime ? 16 : 10) : '';

/** The frame every date control draws: an Input's height, border and focus ring. */
export const dateFrame = (error?: string) =>
  cn(
    'flex h-8 items-center gap-da-xs rounded-md border bg-card px-da-lg text-foreground da-body-small',
    'focus-within:border-ring focus-within:shadow-[inset_0_0_0_1px_var(--ring)]',
    error ? 'border-error' : 'border-border',
  );

/** How much of a date is typed: a partial one has no value yet, and is not "no date". */
export type DateEntry = 'empty' | 'partial' | 'complete';

function EntryProbe({ onEntry }: { onEntry: (entry: DateEntry) => void }) {
  const state = useContext(DateFieldStateContext);
  const parts = state?.segments.filter((s) => s.isEditable) ?? [];
  const typed = parts.filter((s) => !s.isPlaceholder).length;
  const entry: DateEntry = typed === 0 ? 'empty' : typed < parts.length ? 'partial' : 'complete';
  useEffect(() => onEntry(entry), [entry, onEntry]);
  return null;
}

/** The typed day / month / year (and time) parts of a React Aria date input. */
export function DateSegments({
  slot,
  onEntry,
}: {
  slot?: 'start' | 'end';
  onEntry?: (entry: DateEntry) => void;
}) {
  return (
    <DateInput slot={slot} className="flex items-center">
      {(segment) => (
        <>
          <DateSegment
            segment={segment}
            className={({ isPlaceholder, isFocused }) =>
              cn(
                'rounded-[2px] px-[1px] tabular-nums outline-none',
                isPlaceholder && 'text-muted-foreground',
                isFocused && 'bg-accent text-primary',
              )
            }
          />
          {/* Once per field: the state is only readable inside the input. */}
          {onEntry && segment.type === 'year' && <EntryProbe onEntry={onEntry} />}
        </>
      )}
    </DateInput>
  );
}

export function ClearDate({ label, onClear }: { label: string; onClear: () => void }) {
  return (
    <button
      type="button"
      aria-label={`Xoá ${label.toLowerCase()}`}
      onClick={onClear}
      className="ml-da-sm text-muted-foreground hover:text-foreground"
    >
      <Icon name="x" size={14} />
    </button>
  );
}

export function DateField({
  value,
  onChange,
  label,
  min,
  max,
  withTime = false,
  clearable = false,
  error,
  className,
}: {
  /** ISO day ("2026-10-20"), or day and minute with `withTime` ("2026-10-20T08:30"); '' = none. */
  value: string;
  onChange: (value: string) => void;
  /** Its accessible name; the visible label is the surrounding Field's. */
  label: string;
  min?: string;
  max?: string;
  withTime?: boolean;
  /** An optional date (a filter): a button empties it, rather than erasing each part. */
  clearable?: boolean;
  error?: string;
  className?: string;
}) {
  return (
    <span className={cn('inline-flex flex-col gap-da-xs', className)}>
      <I18nProvider locale="vi-VN">
        <AriaDateField<Granular>
          aria-label={label}
          value={readDate(value, withTime)}
          minValue={readDate(min, withTime) ?? undefined}
          maxValue={readDate(max, withTime) ?? undefined}
          granularity={withTime ? 'minute' : 'day'}
          hourCycle={24}
          shouldForceLeadingZeros
          isInvalid={Boolean(error)}
          onChange={(next) => onChange(writeDate(next, withTime))}
        >
          <span className={dateFrame(error)}>
            <span className="flex flex-1 items-center">
              <DateSegments />
            </span>
            {clearable && value && <ClearDate label={label} onClear={() => onChange('')} />}
          </span>
        </AriaDateField>
      </I18nProvider>
      {error && <span className="text-error da-caption">{error}</span>}
    </span>
  );
}

import { getLocalTimeZone, startOfMonth, today, type CalendarDate } from '@internationalized/date';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useMemo, useState } from 'react';
import {
  Button,
  Calendar,
  CalendarCell,
  CalendarGrid,
  DatePicker as AriaDatePicker,
  DateRangePicker as AriaDateRangePicker,
  Dialog,
  Group,
  Heading,
  I18nProvider,
  Popover,
  RangeCalendar,
} from 'react-aria-components';
import { cn } from '../lib/utils';
import {
  ClearDate,
  dateFrame,
  DateSegments,
  readDate,
  writeDate,
  type DateEntry,
  type Granular,
} from './DateField';
import { Icon } from './Icon';

/*
 * DateField with a calendar: the day is typed part by part or picked in a month grid that opens
 * from the button (React Aria DatePicker / DateRangePicker: arrow keys move the day, Enter picks
 * it, Esc closes and focus returns). Same ISO-string contract as DateField, dd/MM/yyyy in vi-VN.
 */

const POPOVER =
  'z-[var(--z-popover)] rounded-md border border-border bg-card p-da-md shadow-md outline-none';
const NAV = 'inline-flex size-7 items-center justify-center rounded-md hover:bg-subtle';

function CalendarBody() {
  return (
    <>
      <header className="mb-da-sm flex items-center justify-between gap-da-sm">
        <Button slot="previous" aria-label="Tháng trước" className={NAV}>
          <ChevronLeft className="size-4" strokeWidth={1.5} aria-hidden />
        </Button>
        <Heading className="da-body-small font-medium text-foreground" />
        <Button slot="next" aria-label="Tháng sau" className={NAV}>
          <ChevronRight className="size-4" strokeWidth={1.5} aria-hidden />
        </Button>
      </header>
      <CalendarGrid className="border-collapse da-body-small" weekdayStyle="short">
        {(date) => (
          <CalendarCell
            date={date}
            className={({
              isSelected,
              isSelectionStart,
              isSelectionEnd,
              isOutsideMonth,
              isDisabled,
              isFocusVisible,
            }) =>
              cn(
                'flex size-8 cursor-pointer items-center justify-center rounded-md tabular-nums outline-none',
                isOutsideMonth && 'invisible',
                isDisabled && 'cursor-default text-muted-foreground opacity-50',
                isSelected && 'bg-accent text-primary',
                (isSelectionStart || isSelectionEnd) && 'bg-primary text-primary-foreground',
                !isSelected && !isDisabled && 'hover:bg-subtle',
                isFocusVisible && 'shadow-[var(--focus-ring)]',
              )
            }
          />
        )}
      </CalendarGrid>
    </>
  );
}

function CalendarButton() {
  return (
    <Button aria-label="Mở lịch" className="ml-auto text-muted-foreground hover:text-foreground">
      <Icon name="calendar" size={14} />
    </Button>
  );
}

export function DatePicker({
  value,
  onChange,
  label,
  min,
  max,
  withTime = false,
  clearable = false,
  error,
  className,
  onEntryChange,
}: {
  /** ISO day ("2026-10-20"), or day and minute with `withTime`; '' = none. */
  value: string;
  onChange: (value: string) => void;
  /** Told whether the parts are untouched, half typed or whole: '' alone cannot tell. */
  onEntryChange?: (entry: DateEntry) => void;
  /** Its accessible name; the visible label is the surrounding Field's. */
  label: string;
  min?: string;
  max?: string;
  withTime?: boolean;
  clearable?: boolean;
  error?: string;
  className?: string;
}) {
  // One object per value: a new one each render made React Aria put back a half erased date.
  const date = useMemo(() => readDate(value, withTime), [value, withTime]);
  return (
    <span className={cn('inline-flex flex-col gap-da-xs', className)}>
      <I18nProvider locale="vi-VN">
        <AriaDatePicker<Granular>
          aria-label={label}
          value={date}
          minValue={readDate(min, withTime) ?? undefined}
          maxValue={readDate(max, withTime) ?? undefined}
          granularity={withTime ? 'minute' : 'day'}
          hourCycle={24}
          shouldForceLeadingZeros
          isInvalid={Boolean(error)}
          onChange={(next) => onChange(writeDate(next, withTime))}
        >
          <Group className={dateFrame(error)}>
            <DateSegments onEntry={onEntryChange} />
            {clearable && value && <ClearDate label={label} onClear={() => onChange('')} />}
            <CalendarButton />
          </Group>
          <Popover placement="bottom start" offset={4} className={POPOVER}>
            <Dialog aria-label={label} className="outline-none">
              <Calendar>
                <CalendarBody />
              </Calendar>
            </Dialog>
          </Popover>
        </AriaDatePicker>
      </I18nProvider>
      {error && <span className="text-error da-caption">{error}</span>}
    </span>
  );
}

/** Two ISO days, both included; '' on both sides = no range. */
export interface DateRange {
  from: string;
  to: string;
}

const PRESETS: { label: string; range: (now: CalendarDate) => [CalendarDate, CalendarDate] }[] = [
  { label: 'Hôm nay', range: (now) => [now, now] },
  { label: '7 ngày', range: (now) => [now.subtract({ days: 6 }), now] },
  { label: '30 ngày', range: (now) => [now.subtract({ days: 29 }), now] },
  { label: 'Tháng này', range: (now) => [startOfMonth(now), now] },
];

export function DateRangePicker({
  value,
  onChange,
  label,
  max,
  clearable = false,
  className,
}: {
  value: DateRange;
  onChange: (value: DateRange) => void;
  label: string;
  /** The last day that can be picked (today for a log). */
  max?: string;
  clearable?: boolean;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const start = readDate(value.from, false) as CalendarDate | null;
  const end = readDate(value.to, false) as CalendarDate | null;
  const pick = (from: CalendarDate, to: CalendarDate) =>
    onChange({ from: from.toString(), to: to.toString() });
  return (
    <span className={cn('inline-flex', className)}>
      <I18nProvider locale="vi-VN">
        <AriaDateRangePicker<CalendarDate>
          aria-label={label}
          value={start && end ? { start, end } : null}
          maxValue={(readDate(max, false) as CalendarDate | null) ?? undefined}
          shouldForceLeadingZeros
          isOpen={open}
          onOpenChange={setOpen}
          onChange={(next) => (next ? pick(next.start, next.end) : onChange({ from: '', to: '' }))}
          className="w-full"
        >
          <Group className={dateFrame()}>
            <DateSegments slot="start" />
            <span aria-hidden className="text-muted-foreground">
              –
            </span>
            <DateSegments slot="end" />
            {clearable && value.from && (
              <ClearDate label={label} onClear={() => onChange({ from: '', to: '' })} />
            )}
            <CalendarButton />
          </Group>
          <Popover placement="bottom start" offset={4} className={POPOVER}>
            <Dialog aria-label={label} className="flex gap-da-md outline-none max-[639px]:flex-col">
              <div className="flex flex-col gap-da-xs" role="group" aria-label="Chọn nhanh">
                {PRESETS.map((preset) => (
                  <button
                    key={preset.label}
                    type="button"
                    onClick={() => {
                      pick(...preset.range(today(getLocalTimeZone())));
                      setOpen(false);
                    }}
                    className="rounded-md px-da-md py-da-xs text-left da-body-small text-foreground hover:bg-subtle"
                  >
                    {preset.label}
                  </button>
                ))}
              </div>
              <RangeCalendar>
                <CalendarBody />
              </RangeCalendar>
            </Dialog>
          </Popover>
        </AriaDateRangePicker>
      </I18nProvider>
    </span>
  );
}

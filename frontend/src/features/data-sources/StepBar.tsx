import { Fragment } from 'react';
import { Icon } from '../../design-system/Icon';
import { cn } from '../../lib/utils';

export const STEPS = ['Chọn kết nối', 'Thiết lập', 'Kiểm tra', 'Chọn dữ liệu', 'Gán Data Space'];

/** "Bước": done steps show a check in an outlined circle, the current one is filled. */
export function StepBar({ current }: { current: number }) {
  return (
    <ol
      aria-label="Các bước kết nối"
      className="flex flex-wrap items-center border-b border-border px-da-3xl py-da-lg"
    >
      {STEPS.map((label, i) => {
        const n = i + 1;
        const state = n < current ? 'done' : n === current ? 'current' : 'todo';
        return (
          <Fragment key={label}>
            {i > 0 && <li aria-hidden className="mx-da-lg h-px w-10 bg-border" />}
            <li
              aria-current={state === 'current' ? 'step' : undefined}
              className="flex items-center gap-da-md"
            >
              <span
                className={cn(
                  'inline-flex size-5 items-center justify-center rounded-full da-caption',
                  state === 'done' && 'border border-foreground text-foreground',
                  state === 'current' && 'bg-foreground text-card',
                  state === 'todo' && 'border border-border-strong text-muted-foreground',
                )}
              >
                {state === 'done' ? <Icon name="check" size={12} label="Xong" /> : n}
              </span>
              <span
                className={cn(
                  state === 'current' ? 'text-foreground da-body-strong' : 'da-body-small',
                  state === 'done' && 'text-foreground',
                  state === 'todo' && 'text-muted-foreground',
                )}
              >
                {label}
              </span>
            </li>
          </Fragment>
        );
      })}
    </ol>
  );
}

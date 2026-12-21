import type { AskOptions } from '../../../lib/v1/questions';
import { askedLabels } from './composerState';

/** The person's question, right-aligned on subtle, with how it was asked when not the default. */
export function UserMessage({ text, asked }: { text: string; asked?: AskOptions }) {
  const labels = askedLabels(asked);
  return (
    <div className="flex flex-col items-end gap-da-xs">
      <p className="m-0 max-w-[80%] whitespace-pre-wrap rounded-lg bg-subtle px-da-lg py-da-sm text-foreground da-body">
        {text}
      </p>
      {labels.length > 0 && (
        <p className="m-0 flex gap-da-xs text-muted-foreground da-caption">
          {labels.map((label) => (
            <span key={label} className="rounded-sm bg-subtle px-[6px] py-[1px]">
              {label}
            </span>
          ))}
        </p>
      )}
    </div>
  );
}

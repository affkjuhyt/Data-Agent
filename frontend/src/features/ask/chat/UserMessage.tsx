import { UserBubble } from '../../../design-system/Chat';
import type { AskOptions } from '../../../lib/v1/questions';
import { askedLabels } from './composerState';

/** The person's question as a bubble on the right, with how it was asked when not the default. */
export function UserMessage({ text, asked }: { text: string; asked?: AskOptions }) {
  const labels = askedLabels(asked);
  return (
    <div className="flex flex-col items-end gap-da-xs">
      <UserBubble>{text}</UserBubble>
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

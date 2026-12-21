import type { ReactNode } from 'react';
import { Button } from '../../../design-system/Button';
import { SuggestionPills } from '../../../design-system/Chat';
import { titleOf } from './ConversationRow';
import { useConversations } from './useConversations';

/** Empty Hỏi, as ChatGPT opens: a greeting over the prompt box in the middle, starters under it as
 *  pills, then the recent threads. */
export function EmptyChat({
  name,
  starters,
  startersLabel,
  composer,
  onAsk,
  onOpen,
}: {
  name: string;
  starters: string[];
  /** Where the starters come from, drawn over them when it is not the Data Space. */
  startersLabel?: string | null;
  composer: ReactNode;
  onAsk: (text: string) => void;
  onOpen: (id: string) => void;
}) {
  const recent = useConversations({ pinned: false }, { pageSize: 5 }).rows;
  return (
    <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col justify-center gap-da-xl px-da-xl py-[6vh]">
      <div className="flex flex-col items-center gap-da-sm text-center">
        <h2 className="m-0 text-foreground da-display">Xin chào {name}</h2>
        <p className="m-0 max-w-[36rem] text-muted-foreground da-body">
          Hỏi số liệu, tài liệu hay dự báo. Con số đứng trước; cách tính và cách làm nằm trong mục
          đóng.
        </p>
      </div>
      {composer}
      {starters.length > 0 && (
        <div className="flex flex-col items-center gap-da-sm">
          {startersLabel && (
            <span className="text-muted-foreground da-caption">{startersLabel}</span>
          )}
          <SuggestionPills
            label="Câu hỏi gợi ý"
            items={starters}
            onPick={onAsk}
            className="justify-center"
          />
        </div>
      )}
      {recent.length > 0 && (
        <section aria-label="Cuộc trò chuyện gần đây" className="flex flex-col gap-da-xs">
          <span className="text-foreground da-body-strong">Cuộc trò chuyện gần đây</span>
          {recent.map((c) => (
            <Button
              key={c.id}
              kind="ghost"
              icon="chat"
              onClick={() => onOpen(c.id)}
              className="h-auto justify-start truncate px-da-md py-da-sm da-body-small"
            >
              <span className="truncate">{titleOf(c)}</span>
            </Button>
          ))}
        </section>
      )}
    </div>
  );
}

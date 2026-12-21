import type { ReactNode } from 'react';
import { Button } from '../../../design-system/Button';
import { titleOf } from './ConversationRow';
import { useConversations } from './useConversations';

/** Empty Hỏi: greeting, composer, starters, then recent threads (Holistics Home-style). */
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
    <div className="mx-auto flex w-full max-w-[720px] flex-col gap-da-2xl px-da-xl py-[8vh]">
      <div className="flex flex-col gap-da-sm">
        <h2 className="m-0 text-foreground da-display">Xin chào {name}</h2>
        <p className="m-0 max-w-[36rem] text-muted-foreground da-body">
          Hỏi số liệu, tài liệu hay dự báo. Con số đứng trước; cách tính và cách làm nằm trong mục
          đóng.
        </p>
      </div>
      {composer}
      {starters.length > 0 && startersLabel && (
        <span className="-mb-da-lg text-muted-foreground da-caption">{startersLabel}</span>
      )}
      {starters.length > 0 && (
        <ul className="m-0 flex list-none flex-col gap-[2px] p-0" aria-label="Câu hỏi gợi ý">
          {starters.map((q) => (
            <li key={q}>
              <Button
                wrap
                kind="ghost"
                icon="arrow-up"
                onClick={() => onAsk(q)}
                className="h-auto w-full justify-start px-da-md py-da-sm text-left da-body [&>svg]:rotate-90"
              >
                {q}
              </Button>
            </li>
          ))}
        </ul>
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

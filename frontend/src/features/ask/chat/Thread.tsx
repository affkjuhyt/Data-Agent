import { useEffect, useRef, type ComponentProps } from 'react';
import { TurnPanelOpener, type PanelTab } from '../hooks/useTurnPanel';
import type { AskMessage } from '../types';
import { AssistantTurn } from './AssistantTurn';
import { UserMessage } from './UserMessage';

type TurnHandlers = Omit<ComponentProps<typeof AssistantTurn>, 'message' | 'busy' | 'answeredWith'>;

/** A question back is answered by the next question of the conversation (E4). */
export const answeredWith = (messages: AskMessage[], at: number) =>
  messages[at].clarification
    ? messages.slice(at + 1).find((n) => n.role === 'user')?.content
    : undefined;

/** The conversation, question then turn, kept scrolled to its newest part. Each turn's ways into
 *  the turn panel reach `onShowPanel` through TurnPanelOpener, bound to that turn. */
export function Thread({
  messages,
  busy,
  handlers,
  onShowPanel,
}: {
  messages: AskMessage[];
  busy: boolean;
  handlers: TurnHandlers;
  onShowPanel: (turnId: string, tab: PanelTab, focus?: string) => void;
}) {
  const bottom = useRef<HTMLDivElement>(null);
  useEffect(() => {
    bottom.current?.scrollIntoView?.({ behavior: 'smooth' });
  }, [messages]);
  return (
    <div className="mx-auto flex w-full max-w-[880px] flex-col gap-da-2xl px-da-xl py-da-2xl">
      {messages.map((m, i) =>
        m.role === 'user' ? (
          <UserMessage key={m.id} text={m.content} asked={m.asked} />
        ) : (
          <TurnPanelOpener.Provider
            key={m.id}
            value={(tab, focus) => onShowPanel(m.id, tab, focus)}
          >
            <AssistantTurn
              message={m}
              busy={busy}
              answeredWith={answeredWith(messages, i)}
              {...handlers}
            />
          </TurnPanelOpener.Provider>
        ),
      )}
      <div ref={bottom} />
    </div>
  );
}

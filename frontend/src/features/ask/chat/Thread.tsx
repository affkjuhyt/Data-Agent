import type { ComponentProps } from 'react';
import { CHAT_COLUMN } from '../../../design-system/Chat';
import { cn } from '../../../lib/utils';
import { TurnPanelOpener, type PanelTab } from '../hooks/useTurnPanel';
import type { AskMessage } from '../types';
import { AssistantTurn } from './AssistantTurn';
import { UserMessage } from './UserMessage';

type TurnHandlers = Omit<
  ComponentProps<typeof AssistantTurn>,
  'message' | 'busy' | 'answeredWith' | 'last'
>;

/** A question back is answered by the next question of the conversation (E4). */
export const answeredWith = (messages: AskMessage[], at: number) =>
  messages[at].clarification
    ? messages.slice(at + 1).find((n) => n.role === 'user')?.content
    : undefined;

/** The conversation, question then turn, in the chat column (the page's scroller follows its end).
 *  Each turn's ways into the turn panel reach `onShowPanel` through TurnPanelOpener, bound to it. */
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
  return (
    <div className={cn(CHAT_COLUMN, 'flex flex-col gap-da-2xl py-da-2xl')}>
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
              last={i === messages.length - 1}
              {...handlers}
            />
          </TurnPanelOpener.Provider>
        ),
      )}
    </div>
  );
}

import { useRef, useState, type Dispatch } from 'react';
import { AutocompleteTextArea, type Suggestion } from '../../../design-system/AutocompleteTextArea';
import { Button } from '../../../design-system/Button';
import { Icon } from '../../../design-system/Icon';
import { Tooltip } from '../../../design-system/Tooltip';
import type { ExploreModel } from '../../../lib/v1/explore';
import { CHAT_COMMANDS } from '../chatCommands';
import { AgentPicker } from './AgentPicker';
import { ComposerMenu } from './ComposerMenu';
import {
  composerChips,
  composeText,
  pinOptions,
  type ComposerAction,
  type ComposerState,
} from './composerState';

/*
 * The question box (design C3): "+" opens its options, "@" pins a metric or dimension and "/"
 * lists the chat commands; the options show as chips above the field (composerState). Enter
 * sends, Shift+Enter breaks the line; "Dừng" stops the answer coming in. The state lives with the
 * page, so the chips outlive the box moving from the empty chat to the thread.
 */

const MAX_HEIGHT = 200;

export function ChatComposer({
  state,
  dispatch,
  sending,
  onSend,
  onStop,
  model,
  agents = [],
  onAgentChange,
  autoFocus,
}: {
  state: ComposerState;
  dispatch: Dispatch<ComposerAction>;
  sending: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
  model: ExploreModel | null | undefined;
  /** The agents that can be asked of; the picker shows when there are any. */
  agents?: { id: string; name: string }[];
  onAgentChange?: (id: string | null) => void;
  autoFocus?: boolean;
}) {
  const [text, setText] = useState('');
  const ref = useRef<HTMLTextAreaElement>(null);

  const trimmed = text.trimStart();
  const mention = /(?:^|\s)@([^\s@]*)$/.exec(text);
  const candidates = mention ? pinOptions(model, mention[1], state.pins) : [];
  const commands =
    trimmed.startsWith('/') && !trimmed.includes(' ')
      ? CHAT_COMMANDS.filter((c) => c.label.startsWith(trimmed.toLowerCase()))
      : [];
  const suggestions: Suggestion[] =
    commands.length > 0
      ? commands.map((c) => ({
          id: `command:${c.name}`,
          textValue: `${c.label} ${c.description}`,
          content: (
            <>
              <span className="text-foreground da-body-strong">{c.label}</span>
              <span className="text-muted-foreground da-caption">{c.description}</span>
            </>
          ),
        }))
      : candidates.map((c) => ({
          id: c.id,
          textValue: c.label,
          content: (
            <span className="flex items-center gap-da-sm">
              <Icon name={c.icon} size={14} className="text-muted-foreground" />
              <span className="text-foreground da-body-small">{c.label}</span>
              <span className="text-muted-foreground da-caption">
                {c.id.startsWith('metric:') ? 'chỉ số' : 'chiều'}
              </span>
            </span>
          ),
        }));

  const focus = () => ref.current?.focus();

  const pick = (id: string) => {
    const command = commands.find((c) => `command:${c.name}` === id);
    if (command) setText(`${command.label} `);
    const candidate = candidates.find((c) => c.id === id);
    if (candidate) {
      dispatch(candidate.action);
      setText((prev) => prev.replace(/@[^\s@]*$/, '').trimEnd());
    }
    focus();
  };

  const resize = () => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, MAX_HEIGHT)}px`;
  };

  const canSend = Boolean(text.trim()) || state.pins.length > 0;
  const submit = () => {
    if (!canSend) return;
    onSend(composeText(state, text));
    dispatch({ type: 'sent' });
    setText('');
    if (ref.current) ref.current.style.height = 'auto';
  };
  const chips = composerChips(state);

  return (
    <div className="relative flex flex-col gap-da-xs rounded-xl border border-border-strong bg-card px-da-md py-da-sm shadow-sm focus-within:border-ring">
      {chips.length > 0 && (
        <div className="flex flex-wrap gap-da-xs">
          {chips.map((chip) => {
            const body = (
              <span className="inline-flex items-center gap-[4px] rounded-sm bg-accent px-[6px] py-[2px] text-primary da-caption">
                <Icon name={chip.icon} size={12} />
                {chip.label}
                <Button
                  kind="ghost"
                  icon="x"
                  size="sm"
                  aria-label={`Bỏ ${chip.label}`}
                  onClick={() => {
                    dispatch(chip.remove);
                    focus();
                  }}
                  className="size-5 min-h-0 px-0"
                />
              </span>
            );
            return chip.hint ? (
              <Tooltip key={chip.id} content={chip.hint}>
                {body}
              </Tooltip>
            ) : (
              <span key={chip.id}>{body}</span>
            );
          })}
        </div>
      )}
      <div className="flex items-end gap-da-sm">
        <ComposerMenu
          state={state}
          dispatch={dispatch}
          model={model}
          // Later than the menu's own focus restore, so the caret ends in the field.
          onClose={() => setTimeout(focus, 0)}
        />
        {agents.length > 0 && onAgentChange && (
          <AgentPicker agents={agents} value={state.agentId} onChange={onAgentChange} />
        )}
        <AutocompleteTextArea
          textAreaRef={ref}
          value={text}
          autoFocus={autoFocus}
          label="Câu hỏi"
          placeholder={sending ? 'Đang trả lời… gõ tiếp để xếp câu hỏi' : 'Hỏi về dữ liệu'}
          onChange={(next) => {
            setText(next);
            resize();
          }}
          suggestions={suggestions}
          suggestionsLabel={commands.length > 0 ? 'Lệnh chat' : 'Ngữ cảnh'}
          onPick={pick}
          listClassName="absolute bottom-full left-0 z-[var(--z-popover)] mb-da-xs w-full max-w-[480px]"
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
          className="max-h-[200px] min-h-8 flex-1 resize-none bg-transparent py-1.5 text-foreground outline-none da-body placeholder:text-muted-foreground"
        />
        {sending ? (
          <Button
            kind="secondary"
            icon="x"
            size="sm"
            aria-label="Dừng"
            onClick={onStop}
            className="size-8 px-0"
          />
        ) : null}
        <Button
          kind="primary"
          icon="arrow-up"
          size="sm"
          aria-label="Gửi câu hỏi"
          disabled={!canSend}
          onClick={submit}
          className="size-8 px-0"
        />
      </div>
    </div>
  );
}

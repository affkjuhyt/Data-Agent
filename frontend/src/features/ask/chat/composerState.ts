import type { IconName } from '../../../design-system/Icon';
import { formatDateTime } from '../../../lib/formatVN';
import type { ExploreModel } from '../../../lib/v1/explore';
import type { AskOptions } from '../../../lib/v1/questions';
import { CHAT_COMMANDS, parseChatInput, type ChatCommandName } from '../chatCommands';

/*
 * The question box's options as one reducer (Command pattern): the "+" menu, "@" and a chip's x
 * dispatch the same actions, the chips are drawn from the state, and the request is read from it
 * once per question, so what a chip says is what is sent. A chip stays for the questions after
 * until it is removed; the answer form is for one question, like a typed "/".
 */

interface Pin {
  kind: 'metric' | 'dimension';
  label: string;
}

type Reading = { mode: 'latest' } | { mode: 'period_close' } | { mode: 'at'; at: string };

export interface ComposerState {
  depth: 'fast' | 'careful';
  layout: ChatCommandName | null;
  pins: Pin[];
  reading: Reading;
  /** The agent the question is put to; null = the system chooses. */
  agentId: string | null;
}

export const EMPTY_COMPOSER: ComposerState = {
  depth: 'fast',
  layout: null,
  pins: [],
  reading: { mode: 'latest' },
  agentId: null,
};

export type ComposerAction =
  | { type: 'depth'; depth: ComposerState['depth'] }
  | { type: 'layout'; layout: ChatCommandName | null }
  | { type: 'pin'; pin: Pin }
  | { type: 'unpin'; label: string }
  | { type: 'reading'; reading: Reading }
  | { type: 'agent'; agentId: string | null }
  | { type: 'sent' };

export function composerReducer(state: ComposerState, action: ComposerAction): ComposerState {
  switch (action.type) {
    case 'depth':
      return { ...state, depth: action.depth };
    case 'layout':
      return { ...state, layout: action.layout };
    case 'pin':
      return state.pins.some((p) => p.label === action.pin.label)
        ? state
        : { ...state, pins: [...state.pins, action.pin] };
    case 'unpin':
      return { ...state, pins: state.pins.filter((p) => p.label !== action.label) };
    case 'reading':
      return { ...state, reading: action.reading };
    case 'agent':
      return { ...state, agentId: action.agentId };
    case 'sent':
      return { ...state, layout: null };
  }
}

/** One choice of the question box, shared by the "+" menu and the "@" list. */
export interface ComposerOption {
  id: string;
  label: string;
  icon: IconName;
  /** What kind of thing it is, in the "@" list. */
  caption?: string;
  action: ComposerAction;
}

export const LAYOUT_OPTIONS: ComposerOption[] = CHAT_COMMANDS.flatMap((c) =>
  c.form
    ? [{ id: `layout:${c.name}`, ...c.form, action: { type: 'layout', layout: c.name } as const }]
    : [],
);

const pinIcon = (kind: Pin['kind']): IconName => (kind === 'metric' ? 'chart' : 'layers');

/** The Data Space's metrics and dimensions matching `query`, not pinned yet. */
export function pinOptions(
  model: ExploreModel | null | undefined,
  query: string,
  pins: Pin[],
): ComposerOption[] {
  const q = query.toLowerCase();
  const all: Pin[] = [
    ...(model?.metrics ?? []).map((m) => ({ kind: 'metric' as const, label: m.label })),
    ...(model?.dimensions ?? []).map((d) => ({ kind: 'dimension' as const, label: d.label })),
  ];
  return all
    .filter((p) => p.label.toLowerCase().includes(q) && !pins.some((x) => x.label === p.label))
    .slice(0, 8)
    .map((pin) => ({
      id: `${pin.kind}:${pin.label}`,
      label: pin.label,
      icon: pinIcon(pin.kind),
      caption: pin.kind === 'metric' ? 'chỉ số' : 'chiều',
      action: { type: 'pin', pin },
    }));
}

const CAREFUL_LABEL = 'Kỹ';

/** The label of a way of reading the data; the default has none. */
function readingLabel(asked: Pick<AskOptions, 'knowledge_mode' | 'knowledge_at'>) {
  if (asked.knowledge_mode === 'period_close') return 'Số đã chốt';
  if (asked.knowledge_mode === 'at' && asked.knowledge_at)
    return `Như tại ${formatDateTime(asked.knowledge_at)}`;
  return null;
}

const READING_HINT: Partial<Record<Reading['mode'], string>> = {
  period_close: 'đọc số đã nộp của kỳ chốt; kỳ chưa chốt thì agent nói vậy',
  at: 'chỉ đọc dữ liệu đã ghi nhận trước mốc này',
};

/** What a question was asked with, as the labels under it say. */
export const askedLabels = (asked: AskOptions | undefined): string[] =>
  asked
    ? [asked.answer_depth === 'careful' ? CAREFUL_LABEL : null, readingLabel(asked)].filter(
        (label): label is string => label !== null,
      )
    : [];

interface ComposerChip {
  id: string;
  label: string;
  icon: IconName;
  hint?: string;
  remove: ComposerAction;
}

/** The chips above the field, drawn from the state alone. */
export function composerChips(state: ComposerState): ComposerChip[] {
  const chips: ComposerChip[] = [];
  if (state.depth === 'careful')
    chips.push({
      id: 'depth',
      label: CAREFUL_LABEL,
      icon: 'sparkles',
      remove: { type: 'depth', depth: 'fast' },
    });
  const layout = LAYOUT_OPTIONS.find((o) => o.id === `layout:${state.layout}`);
  if (layout) chips.push({ ...layout, id: 'layout', remove: { type: 'layout', layout: null } });
  for (const pin of state.pins)
    chips.push({
      id: `pin:${pin.label}`,
      label: pin.label,
      icon: pinIcon(pin.kind),
      remove: { type: 'unpin', label: pin.label },
    });
  const reading = readingLabel(askOptions(state, ''));
  if (reading)
    chips.push({
      id: 'reading',
      label: reading,
      icon: 'clock',
      hint: READING_HINT[state.reading.mode],
      remove: { type: 'reading', reading: { mode: 'latest' } },
    });
  return chips;
}

/** The words sent: the answer form's command first, then the pinned names, then what was typed
 *  (ui.md §5.2: neither has a request field of its own). */
export function composeText(state: ComposerState, typed: string): string {
  const body = typed.trim();
  const typedCommand = state.layout ? undefined : /^\/\S+/.exec(body)?.[0];
  const rest = typedCommand ? body.slice(typedCommand.length).trim() : body;
  const command = state.layout ? `/${state.layout}` : typedCommand;
  // A pin the question already names (an agent-written "Hỏi tiếp") is not said twice.
  const said = rest.toLowerCase();
  const pins = state.pins
    .map((p) => p.label)
    .filter((label) => !said.includes(label.toLowerCase()));
  return [command, ...pins, rest].filter(Boolean).join(' ');
}

/** How `text` is asked under the state; a report (/report) is always careful. */
export function askOptions(state: ComposerState, text: string): AskOptions {
  const careful = state.depth === 'careful' || parseChatInput(text).command?.name === 'report';
  return {
    answer_depth: careful ? 'careful' : 'fast',
    knowledge_mode: state.reading.mode,
    ...(state.reading.mode === 'at' ? { knowledge_at: state.reading.at } : {}),
    ...(state.agentId ? { agent_id: state.agentId } : {}),
  };
}

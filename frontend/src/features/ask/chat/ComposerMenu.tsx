import { useState, type Dispatch } from 'react';
import { Button } from '../../../design-system/Button';
import { DateField } from '../../../design-system/DateField';
import { Icon } from '../../../design-system/Icon';
import { Menu, type MenuEntry } from '../../../design-system/Menu';
import type { ExploreModel } from '../../../lib/v1/explore';
import {
  LAYOUT_OPTIONS,
  pinOptions,
  type ComposerAction,
  type ComposerOption,
  type ComposerState,
} from './composerState';

/** The minute now, as DateField writes it ("2026-12-20T17:05"), in local time. */
const localMinute = (date = new Date()) =>
  new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);

/** "Như đã biết tại…": a day and minute, none after now. */
function AsOfPanel({ initial, onPick }: { initial: string; onPick: (at: string) => void }) {
  const [value, setValue] = useState(initial);
  const now = localMinute();
  const late = value > now;
  return (
    <div className="flex flex-col gap-da-sm p-da-sm">
      <DateField
        withTime
        label="Mốc thời gian"
        value={value}
        max={now}
        onChange={setValue}
        error={late ? 'Chọn một mốc trước bây giờ' : undefined}
      />
      <Button
        kind="primary"
        size="sm"
        disabled={!value || late}
        onClick={() => onPick(new Date(value).toISOString())}
      >
        Dùng mốc này
      </Button>
    </div>
  );
}

const READINGS = [
  ['latest', 'Dữ liệu hiện tại'],
  ['period_close', 'Số đã chốt của kỳ'],
] as const;

/** The "+" left of the question box: every option of the box in one menu (ui.md §5.2). */
export function ComposerMenu({
  state,
  dispatch,
  model,
  onClose,
}: {
  state: ComposerState;
  dispatch: Dispatch<ComposerAction>;
  model: ExploreModel | null | undefined;
  onClose: () => void;
}) {
  const [query, setQuery] = useState('');
  const entry = (option: ComposerOption, selected?: boolean): MenuEntry => ({
    label: option.label,
    icon: option.icon,
    selected,
    onSelect: () => dispatch(option.action),
  });
  const items: MenuEntry[] = [
    {
      label: 'Trả lời kỹ',
      icon: 'sparkles',
      selected: state.depth === 'careful',
      onSelect: () =>
        dispatch({ type: 'depth', depth: state.depth === 'careful' ? 'fast' : 'careful' }),
    },
    {
      kind: 'submenu',
      label: 'Dạng câu trả lời',
      icon: 'chart',
      items: LAYOUT_OPTIONS.map((o) => entry(o, o.id === `layout:${state.layout}`)),
    },
    {
      kind: 'submenu',
      label: 'Thêm chỉ số hoặc chiều',
      icon: 'layers',
      search: { label: 'Tìm chỉ số hoặc chiều', value: query, onChange: setQuery },
      items: pinOptions(model, query, state.pins).map((o) => entry(o)),
    },
    {
      kind: 'submenu',
      label: 'Cách đọc dữ liệu',
      icon: 'clock',
      items: [
        ...READINGS.map(([mode, label]) => ({
          label,
          selected: state.reading.mode === mode,
          onSelect: () => dispatch({ type: 'reading', reading: { mode } }),
        })),
        {
          kind: 'panel',
          label: 'Như đã biết tại…',
          content: (close) => (
            <AsOfPanel
              initial={state.reading.mode === 'at' ? localMinute(new Date(state.reading.at)) : ''}
              onPick={(at) => {
                dispatch({ type: 'reading', reading: { mode: 'at', at } });
                close();
              }}
            />
          ),
        },
      ],
    },
  ];
  return (
    <Menu
      label="Thêm vào câu hỏi"
      trigger={<Icon name="plus" />}
      placement="top start"
      multiple
      items={items}
      onClose={() => {
        setQuery('');
        onClose();
      }}
      className="max-[639px]:w-[calc(100vw-32px)]"
    />
  );
}

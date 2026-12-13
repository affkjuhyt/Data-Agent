import { type ReactNode } from 'react';
import {
  Button,
  Menu as AriaMenu,
  MenuItem,
  MenuTrigger,
  Popover,
  Separator,
} from 'react-aria-components';
import { cn } from '../lib/utils';
import { Icon, type IconName } from './Icon';

/*
 * Product Menu on React Aria Components 1.23 (HeroUI peer). Dropdown Menu in HeroUI 3.2.9
 * does not expose a separator that keeps role=separator for our tests; RAC Separator does.
 * Esc or a click outside closes. When entries say which one is `selected`, items are radios.
 */
type MenuEntry =
  | {
      kind?: 'item';
      label: string;
      icon?: IconName;
      shortcut?: string;
      danger?: boolean;
      selected?: boolean;
      onSelect: () => void;
    }
  | { kind: 'separator' };

export function Menu({
  trigger,
  triggerKind = 'icon',
  triggerClassName,
  placement = 'bottom end',
  disabled,
  items,
  label,
}: {
  trigger?: ReactNode;
  triggerKind?: 'icon' | 'button' | 'custom';
  triggerClassName?: string;
  placement?: 'bottom start' | 'bottom end';
  disabled?: boolean;
  items: MenuEntry[];
  label: string;
}) {
  const selected = items.flatMap((entry, index) =>
    entry.kind !== 'separator' && entry.selected ? [index] : [],
  );
  const choice = items.some((entry) => entry.kind !== 'separator' && entry.selected !== undefined);
  return (
    <MenuTrigger>
      <Button
        aria-label={label}
        isDisabled={disabled}
        className={
          triggerKind === 'custom'
            ? triggerClassName
            : triggerKind === 'button'
              ? 'inline-flex h-9 items-center gap-da-sm rounded-md px-da-lg text-foreground da-body-strong hover:bg-subtle'
              : 'inline-flex size-7 items-center justify-center rounded-md text-foreground hover:bg-subtle'
        }
      >
        {triggerKind === 'button' ? (
          <>
            {trigger ?? label}
            <Icon name="chevron-down" />
          </>
        ) : (
          (trigger ?? <Icon name="more" />)
        )}
      </Button>
      <Popover
        placement={placement}
        offset={4}
        className="z-[var(--z-popover)] w-60 rounded-md border border-border bg-card p-da-xs shadow-md outline-none"
      >
        <AriaMenu
          aria-label={label}
          selectionMode={choice ? 'single' : undefined}
          selectedKeys={choice ? selected : undefined}
          onAction={(key) => {
            const entry = items[Number(key)];
            if (entry && entry.kind !== 'separator') entry.onSelect();
          }}
          className="flex max-h-72 flex-col overflow-y-auto outline-none"
        >
          {items.map((entry, index) =>
            entry.kind === 'separator' ? (
              <Separator key={`separator-${index}`} className="my-da-xs h-px bg-border" />
            ) : (
              <MenuItem
                key={index}
                id={index}
                textValue={entry.label}
                className={({ isFocused, isSelected }) =>
                  cn(
                    'flex cursor-pointer items-center gap-da-sm rounded-sm px-da-md py-da-sm text-left da-body-small outline-none',
                    isSelected ? 'bg-accent' : isFocused && 'bg-subtle',
                    entry.danger ? 'text-error' : isSelected ? 'text-primary' : 'text-foreground',
                  )
                }
              >
                {({ isSelected }) => (
                  <>
                    {entry.icon && <Icon name={entry.icon} />}
                    <span className="min-w-0 flex-1">{entry.label}</span>
                    {entry.shortcut && (
                      <span className="text-muted-foreground da-mono">{entry.shortcut}</span>
                    )}
                    {isSelected && <Icon name="check" />}
                  </>
                )}
              </MenuItem>
            ),
          )}
        </AriaMenu>
      </Popover>
    </MenuTrigger>
  );
}

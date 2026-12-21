import { useState, type ReactNode } from 'react';
import {
  Autocomplete,
  Button,
  Dialog,
  Input,
  Menu as AriaMenu,
  MenuItem,
  MenuTrigger,
  Popover,
  SearchField,
  Separator,
  SubmenuTrigger,
} from 'react-aria-components';
import { cn } from '../lib/utils';
import { Icon, type IconName } from './Icon';

/*
 * Product Menu on React Aria Components. Esc or a click outside closes. When entries say which
 * one is `selected`, items are radios (checkboxes with `multiple`). A `submenu` opens its items
 * beside its row (under it on a phone), filtered by a search field when it has one; a `panel` opens any content there
 * (a date to pick), given `close` to shut the whole menu.
 */
export type MenuEntry =
  | {
      kind?: 'item';
      label: string;
      icon?: IconName;
      shortcut?: string;
      danger?: boolean;
      selected?: boolean;
      onSelect: () => void;
    }
  | { kind: 'separator' }
  | {
      kind: 'submenu';
      label: string;
      icon?: IconName;
      items: MenuEntry[];
      search?: { label: string; value: string; onChange: (value: string) => void };
    }
  | { kind: 'panel'; label: string; icon?: IconName; content: (close: () => void) => ReactNode };

const POPOVER =
  'z-[var(--z-popover)] w-60 rounded-md border border-border bg-card p-da-xs shadow-md outline-none';

/** Under 640px there is no room beside a full-width menu: a submenu opens under its row. Read as
 *  the submenu opens, so rotating the phone with it open keeps the old placement. */
const narrow = () => window.matchMedia?.('(max-width: 639px)').matches ?? false;

const rowClass = (focused: boolean, selected = false, danger = false) =>
  cn(
    'flex cursor-pointer items-center gap-da-sm rounded-sm px-da-md py-da-sm text-left da-body-small outline-none',
    selected ? 'bg-accent' : focused && 'bg-subtle',
    danger ? 'text-error' : selected ? 'text-primary' : 'text-foreground',
  );

function MenuList({
  label,
  items,
  multiple,
  close,
}: {
  label: string;
  items: MenuEntry[];
  multiple?: boolean;
  close: () => void;
}) {
  const selected = items.flatMap((entry, index) =>
    'selected' in entry && entry.selected ? [index] : [],
  );
  const choice = items.some((entry) => 'selected' in entry && entry.selected !== undefined);
  return (
    <AriaMenu
      aria-label={label}
      selectionMode={choice ? (multiple ? 'multiple' : 'single') : undefined}
      selectedKeys={choice ? selected : undefined}
      onAction={(key) => {
        const entry = items[Number(key)];
        if (entry && 'onSelect' in entry) {
          entry.onSelect();
          close();
        }
      }}
      renderEmptyState={() => (
        <p className="m-0 px-da-md py-da-sm text-muted-foreground da-caption">Không có mục nào</p>
      )}
      className="flex max-h-72 flex-col overflow-y-auto outline-none"
    >
      {items.map((entry, index) => {
        if (entry.kind === 'separator')
          return <Separator key={`separator-${index}`} className="my-da-xs h-px bg-border" />;
        if (entry.kind === 'submenu' || entry.kind === 'panel')
          return (
            <SubmenuTrigger key={index}>
              <MenuItem
                id={index}
                textValue={entry.label}
                className={({ isFocused, isOpen }) => rowClass(isFocused || isOpen)}
              >
                {entry.icon && <Icon name={entry.icon} />}
                <span className="min-w-0 flex-1">{entry.label}</span>
                <Icon name="chevron-right" className="text-muted-foreground" />
              </MenuItem>
              <Popover
                placement={narrow() ? 'bottom start' : 'end top'}
                offset={narrow() ? 0 : -4}
                className={POPOVER}
              >
                {entry.kind === 'panel' ? (
                  <Dialog aria-label={entry.label} className="outline-none">
                    {entry.content(close)}
                  </Dialog>
                ) : entry.search ? (
                  <Dialog aria-label={entry.label} className="flex flex-col gap-da-xs outline-none">
                    <Autocomplete
                      inputValue={entry.search.value}
                      onInputChange={entry.search.onChange}
                    >
                      <SearchField aria-label={entry.search.label} autoFocus>
                        <Input
                          placeholder={entry.search.label}
                          className="h-8 w-full rounded-sm border border-border bg-card px-da-sm text-foreground outline-none da-body-small focus:border-ring"
                        />
                      </SearchField>
                      <MenuList label={entry.label} items={entry.items} close={close} />
                    </Autocomplete>
                  </Dialog>
                ) : (
                  <MenuList label={entry.label} items={entry.items} close={close} />
                )}
              </Popover>
            </SubmenuTrigger>
          );
        return (
          <MenuItem
            key={index}
            id={index}
            textValue={entry.label}
            className={({ isFocused, isSelected }) => rowClass(isFocused, isSelected, entry.danger)}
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
        );
      })}
    </AriaMenu>
  );
}

export function Menu({
  trigger,
  triggerKind = 'icon',
  triggerClassName,
  placement = 'bottom end',
  disabled,
  items,
  label,
  multiple,
  className,
  onClose,
}: {
  trigger?: ReactNode;
  triggerKind?: 'icon' | 'button' | 'custom';
  triggerClassName?: string;
  placement?: 'bottom start' | 'bottom end' | 'right bottom' | 'top start';
  disabled?: boolean;
  items: MenuEntry[];
  label: string;
  multiple?: boolean;
  /** Layout of the panel, e.g. its width on a narrow screen. */
  className?: string;
  onClose?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const openChange = (next: boolean) => {
    setOpen(next);
    if (!next) onClose?.();
  };
  return (
    <MenuTrigger isOpen={open} onOpenChange={openChange}>
      <Button
        aria-label={label}
        isDisabled={disabled}
        className={
          triggerKind === 'custom'
            ? triggerClassName
            : triggerKind === 'button'
              ? 'inline-flex h-9 items-center gap-da-sm rounded-md px-da-lg text-foreground da-body-strong hover:bg-subtle'
              : 'inline-flex size-8 items-center justify-center rounded-md text-foreground hover:bg-subtle'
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
      <Popover placement={placement} offset={4} className={cn(POPOVER, className)}>
        <MenuList label={label} items={items} multiple={multiple} close={() => openChange(false)} />
      </Popover>
    </MenuTrigger>
  );
}

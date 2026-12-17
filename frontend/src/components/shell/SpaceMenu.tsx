import { ChevronDown, Database } from 'lucide-react';
import { Menu } from '../../design-system/Menu';

export interface SpaceOption {
  id: string;
  name: string;
}

/**
 * The Data Space every page reads: a menu when there is a choice, its name when there is not.
 * `iconOnDesktop` (the icon column) draws only an icon from 768px up, the name below.
 */
export function SpaceMenu({
  name,
  options,
  onSelect,
  className,
  iconOnDesktop = false,
}: {
  name: string;
  options: SpaceOption[];
  onSelect: (id: string) => void;
  className: string;
  iconOnDesktop?: boolean;
}) {
  const shown = (
    <>
      {iconOnDesktop && (
        <Database className="size-5 shrink-0 max-[767px]:hidden" strokeWidth={1.5} aria-hidden />
      )}
      <span
        className={
          iconOnDesktop
            ? 'min-w-0 flex-1 truncate text-left min-[768px]:hidden'
            : 'min-w-0 flex-1 truncate text-left'
        }
      >
        {name}
      </span>
    </>
  );
  if (options.length <= 1)
    return (
      <span title={name} className={className}>
        {shown}
      </span>
    );
  return (
    <Menu
      label={`Data Space: ${name}`}
      triggerKind="custom"
      trigger={
        <>
          {shown}
          <ChevronDown
            className={iconOnDesktop ? 'size-4 shrink-0 min-[768px]:hidden' : 'size-4 shrink-0'}
            strokeWidth={1.5}
            aria-hidden
          />
        </>
      }
      triggerClassName={className}
      placement="bottom start"
      items={options.map((option) => ({
        label: option.name,
        selected: option.name === name,
        onSelect: () => onSelect(option.id),
      }))}
    />
  );
}

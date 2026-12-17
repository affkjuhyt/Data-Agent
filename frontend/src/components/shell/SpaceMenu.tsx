import { ChevronDown } from 'lucide-react';
import { Menu } from '../../design-system/Menu';

export interface SpaceOption {
  id: string;
  name: string;
}

/** The Data Space every page reads: a menu when there is a choice, its name when there is not. */
export function SpaceMenu({
  name,
  options,
  onSelect,
  className,
}: {
  name: string;
  options: SpaceOption[];
  onSelect: (id: string) => void;
  className: string;
}) {
  if (options.length <= 1) return <span className={className}>{name}</span>;
  return (
    <Menu
      label={`Data Space: ${name}`}
      triggerKind="custom"
      trigger={
        <>
          <span className="min-w-0 flex-1 truncate text-left">{name}</span>
          <ChevronDown className="size-4 shrink-0" strokeWidth={1.5} aria-hidden />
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

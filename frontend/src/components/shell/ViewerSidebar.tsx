import { Button } from '../../design-system/Button';
import { Icon } from '../../design-system/Icon';
import { cn } from '../../lib/utils';
import { routePath } from '../../routePath';
import type { Surface } from '../../constants';
import type { ShellDoor } from './viewerNav';

/*
 * One sidebar, two modes, after Holistics 4.0 (docs, 16/09/2026): Reporting and Development
 * swap the list, they do not add a second app. Báo cáo is Hỏi, Ghim, Của tôi, Bản tin.
 * Dữ liệu is the data rail: nguồn, tệp, tài liệu, chỉ số, SQL, kỳ chốt, khám phá.
 * Search opens the same palette as ⌘K.
 */
export function ViewerSidebar({
  doors,
  activeId,
  surface,
  canPrepare,
  onOpen,
  onSearch,
  onSurface,
}: {
  doors: ShellDoor[];
  activeId: string | undefined;
  surface: Surface;
  canPrepare: boolean;
  onOpen: (door: ShellDoor) => void;
  onSearch: () => void;
  onSurface: (surface: Surface) => void;
}) {
  return (
    <nav
      aria-label="Việc của bạn"
      className="da-rail flex w-[220px] shrink-0 flex-col border-r border-border px-da-md py-da-lg max-[767px]:hidden"
    >
      {canPrepare && (
        <div
          role="group"
          aria-label="Chế độ"
          className="mb-da-md grid grid-cols-2 gap-px rounded-md bg-subtle p-px"
        >
          <Button
            kind="ghost"
            size="sm"
            aria-pressed={surface === 'ask'}
            onClick={() => onSurface('ask')}
            className={cn(
              'h-auto rounded-md px-da-sm py-da-xs da-caption',
              surface === 'ask' ? 'bg-card text-foreground' : 'text-muted-foreground',
            )}
          >
            Báo cáo
          </Button>
          <Button
            kind="ghost"
            size="sm"
            aria-pressed={surface === 'prepare'}
            onClick={() => onSurface('prepare')}
            className={cn(
              'h-auto rounded-md px-da-sm py-da-xs da-caption',
              surface === 'prepare' ? 'bg-card text-foreground' : 'text-muted-foreground',
            )}
          >
            Dữ liệu
          </Button>
        </div>
      )}
      <Button
        kind="ghost"
        size="sm"
        icon="search"
        onClick={onSearch}
        className="mb-da-md h-8 justify-start gap-da-sm rounded-md bg-subtle px-da-md text-left text-muted-foreground da-body-small"
      >
        Tìm
      </Button>
      <div className="flex min-h-0 flex-1 flex-col gap-px overflow-y-auto">
        {doors.map((door, index) => {
          const current = door.id === activeId;
          const showGroup = Boolean(door.group && door.group !== doors[index - 1]?.group);
          return (
            <div key={door.id} className="flex flex-col">
              {showGroup && (
                <span className="px-da-md pb-da-xs pt-da-md text-muted-foreground da-caption first:pt-0">
                  {door.group}
                </span>
              )}
              <a
                href={routePath(door.area, door.page)}
                aria-current={current ? 'page' : undefined}
                onClick={(event) => {
                  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                  if (event.button !== 0) return;
                  event.preventDefault();
                  onOpen(door);
                }}
                className={cn(
                  'flex items-center gap-da-sm rounded-md px-da-md py-da-sm da-body-small',
                  current
                    ? 'bg-card text-foreground'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                <Icon name={door.icon} />
                {door.label}
              </a>
            </div>
          );
        })}
      </div>
    </nav>
  );
}

/** Doors opened this visit. The strip appears once there are two. */
export function OpenTabs({
  doors,
  activeId,
  onOpen,
}: {
  doors: ShellDoor[];
  activeId: string | undefined;
  onOpen: (door: ShellDoor) => void;
}) {
  if (doors.length < 2) return null;
  return (
    <div
      role="tablist"
      aria-label="Đang mở"
      className="flex gap-da-xs overflow-x-auto border-b border-border px-da-lg py-da-sm"
    >
      {doors.map((door) => {
        const current = door.id === activeId;
        return (
          <button
            key={door.id}
            type="button"
            role="tab"
            aria-selected={current}
            onClick={() => onOpen(door)}
            className={cn(
              'shrink-0 rounded-md px-da-md py-da-xs da-caption',
              current ? 'bg-subtle text-foreground' : 'text-muted-foreground',
            )}
          >
            {door.label}
          </button>
        );
      })}
    </div>
  );
}

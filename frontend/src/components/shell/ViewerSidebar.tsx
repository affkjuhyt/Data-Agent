import { cn } from '../../lib/utils';
import { Icon } from '../../design-system/Icon';
import { routePath } from '../../routePath';
import type { Surface } from '../../constants';
import type { ShellDoor } from './viewerNav';

/*
 * The end-user frame, after Holistics' viewer sidebar (one list, the mode stays at the
 * bottom). Ask shows Hỏi, Ghim, Của tôi and Bản tin. Chuẩn bị swaps that list for the
 * steward doors. Search opens the same palette as ⌘K.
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
      <button
        type="button"
        onClick={onSearch}
        className="mb-da-md flex h-8 items-center gap-da-sm rounded-md bg-subtle px-da-md text-left text-muted-foreground da-body-small"
      >
        <Icon name="search" />
        Tìm
      </button>
      <div className="flex flex-col gap-px">
        {doors.map((door) => {
          const current = door.id === activeId;
          return (
            <a
              key={door.id}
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
                current ? 'bg-card text-foreground' : 'text-muted-foreground hover:text-foreground',
              )}
            >
              <Icon name={door.icon} />
              {door.label}
            </a>
          );
        })}
      </div>
      {canPrepare && (
        <button
          type="button"
          onClick={() => onSurface(surface === 'ask' ? 'prepare' : 'ask')}
          className="mt-auto rounded-md px-da-md py-da-sm text-left text-muted-foreground da-body-small hover:text-foreground"
        >
          {surface === 'ask' ? 'Chuẩn bị' : 'Về phần hỏi'}
        </button>
      )}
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

import { useEffect, useState } from 'react';
import { Button } from '../../../design-system/Button';
import { Input } from '../../../design-system/Input';
import { listConversations } from '../../../lib/v1/questions';
import { cn } from '../../../lib/utils';

/*
 * Holistics Reporting keeps favorites and search beside content. This panel is the chat
 * list: new conversation, search (GET /v1/conversations?q=), then recent threads.
 */

const SEARCH_DELAY_MS = 250;

const titled = (items: { id: string; title?: string | null }[]): RecentChat[] =>
  items.map((c) => ({ id: c.id, title: c.title?.trim() || 'Hội thoại không tiêu đề' }));

export interface RecentChat {
  id: string;
  title: string;
}

export function useRecentChats(refreshKey: unknown, pageSize = 30): RecentChat[] {
  const [recent, setRecent] = useState<RecentChat[]>([]);
  useEffect(() => {
    let live = true;
    listConversations({ pageSize })
      .then((page) => {
        if (live) setRecent(titled(page.items));
      })
      .catch(() => {
        if (live) setRecent([]);
      });
    return () => {
      live = false;
    };
  }, [refreshKey, pageSize]);
  return recent;
}

export function ConversationPanel({
  recent,
  activeId,
  onNew,
  onOpen,
}: {
  recent: RecentChat[];
  activeId: string | null;
  onNew: () => void;
  onOpen: (id: string) => void;
}) {
  const [query, setQuery] = useState('');
  const [found, setFound] = useState<RecentChat[] | null>(null);
  const term = query.trim();
  useEffect(() => {
    if (!term) {
      setFound(null);
      return;
    }
    let live = true;
    const timer = window.setTimeout(() => {
      listConversations({ pageSize: 30, q: term })
        .then((page) => {
          if (live) setFound(titled(page.items));
        })
        .catch(() => {
          if (live)
            setFound(recent.filter((c) => c.title.toLowerCase().includes(term.toLowerCase())));
        });
    }, SEARCH_DELAY_MS);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [term, recent]);
  const shown = term ? (found ?? []) : recent;
  return (
    <nav
      aria-label="Cuộc trò chuyện"
      className="flex w-[260px] shrink-0 flex-col gap-da-md border-r border-border bg-subtle/40 px-da-md py-da-lg max-[1023px]:hidden"
    >
      <Button kind="ghost" icon="plus" onClick={onNew} className="justify-start px-da-md">
        Cuộc trò chuyện mới
      </Button>
      <Input
        type="search"
        icon="search"
        aria-label="Tìm cuộc trò chuyện"
        placeholder="Tìm cuộc trò chuyện"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        className="w-full"
      />
      <div className="flex min-h-0 flex-col gap-[2px] overflow-y-auto">
        <span className="px-da-md text-muted-foreground da-overline">Gần đây</span>
        {shown.length === 0 ? (
          <p className="m-0 px-da-md text-muted-foreground da-caption">
            {term
              ? found === null
                ? 'Đang tìm…'
                : 'Không có cuộc trò chuyện khớp.'
              : 'Chưa có cuộc trò chuyện nào.'}
          </p>
        ) : (
          shown.map((c) => (
            <Button
              key={c.id}
              kind="ghost"
              icon="chat"
              aria-current={c.id === activeId ? 'page' : undefined}
              onClick={() => onOpen(c.id)}
              className={cn(
                'h-auto w-full justify-start truncate px-da-md py-da-sm da-body-small',
                c.id === activeId ? 'bg-accent text-primary' : undefined,
              )}
            >
              <span className="truncate">{c.title}</span>
            </Button>
          ))
        )}
      </div>
    </nav>
  );
}

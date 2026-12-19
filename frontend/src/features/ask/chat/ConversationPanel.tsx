import { useEffect, useRef, useState } from 'react';
import { LinkButton } from '../../../components/shell/AppLink';
import { Button } from '../../../design-system/Button';
import { Input } from '../../../design-system/Input';
import { SkeletonRows } from '../../../design-system/SkeletonRow';
import { cn } from '../../../lib/utils';
import type { Conversation } from '../../../lib/v1/questions';
import { ConversationRow } from './ConversationRow';
import { groupByRecency, RECENCY_LABEL } from './recency';
import { useConversations } from './useConversations';

const SEARCH_DELAY_MS = 250;

type ListProps = { activeId: string | null; onOpen: (id: string) => void };

function LoadMoreSentinel({ onVisible }: { onVisible: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) onVisible();
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [onVisible]);
  return <div ref={ref} aria-hidden className="h-px" />;
}

function Section({
  title,
  rows,
  activeId,
  onOpen,
}: ListProps & { title: string; rows: Conversation[] }) {
  return (
    <section className="flex flex-col gap-[2px]">
      <h3 className="m-0 px-da-md text-muted-foreground da-overline">{title}</h3>
      <ul className="m-0 flex list-none flex-col gap-[2px] p-0">
        {rows.map((row) => (
          <ConversationRow key={row.id} row={row} active={row.id === activeId} onOpen={onOpen} />
        ))}
      </ul>
    </section>
  );
}

const Message = ({ children }: { children: string }) => (
  <p className="m-0 px-da-md text-muted-foreground da-caption">{children}</p>
);

const Loading = () => <SkeletonRows count={4} label="Đang tải" />;

function SearchResults({ term, activeId, onOpen }: ListProps & { term: string }) {
  const found = useConversations({ q: term });
  if (found.error && found.rows.length === 0)
    return <Message>Không tìm được cuộc trò chuyện.</Message>;
  if (found.loading && found.rows.length === 0) return <Loading />;
  if (found.rows.length === 0) return <Message>Không có cuộc trò chuyện khớp.</Message>;
  return (
    <>
      <Section title="Kết quả" rows={found.rows} activeId={activeId} onOpen={onOpen} />
      {found.hasMore && <LoadMoreSentinel onVisible={found.loadMore} />}
    </>
  );
}

function Browse({ activeId, onOpen }: ListProps) {
  const pinned = useConversations({ pinned: true });
  const recent = useConversations({ pinned: false });
  if (recent.error && recent.rows.length === 0 && pinned.rows.length === 0)
    return (
      <div className="flex flex-col items-start gap-da-sm px-da-md">
        <Message>Không tải được danh sách.</Message>
        <Button kind="ghost" size="sm" onClick={recent.reload}>
          Thử lại
        </Button>
      </div>
    );
  if ((recent.loading || pinned.loading) && recent.rows.length === 0 && pinned.rows.length === 0)
    return <Loading />;
  if (recent.rows.length === 0 && pinned.rows.length === 0)
    return <Message>Chưa có cuộc trò chuyện nào.</Message>;
  return (
    <>
      {pinned.rows.length > 0 && (
        <Section title="Đã ghim" rows={pinned.rows} activeId={activeId} onOpen={onOpen} />
      )}
      {groupByRecency(recent.rows, new Date()).map(({ group, rows }) => (
        <Section
          key={group}
          title={RECENCY_LABEL[group]}
          rows={rows}
          activeId={activeId}
          onOpen={onOpen}
        />
      ))}
      {recent.hasMore && <LoadMoreSentinel onVisible={recent.loadMore} />}
    </>
  );
}

export function ConversationPanel({
  activeId,
  onNew,
  onOpen,
  variant = 'column',
}: {
  activeId: string | null;
  onNew: () => void;
  onOpen: (id: string) => void;
  variant?: 'column' | 'drawer';
}) {
  const [query, setQuery] = useState('');
  const [term, setTerm] = useState('');
  useEffect(() => {
    const timer = window.setTimeout(() => setTerm(query.trim()), SEARCH_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [query]);
  return (
    <nav
      aria-label="Cuộc trò chuyện"
      className={cn(
        'flex flex-col gap-da-md bg-subtle/40 px-da-md py-da-lg',
        variant === 'column'
          ? 'w-[260px] shrink-0 border-r border-border max-[1023px]:hidden'
          : 'h-full min-h-0 w-full',
      )}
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
      <div className="flex min-h-0 flex-1 flex-col gap-da-md overflow-y-auto">
        {term ? (
          <SearchResults term={term} activeId={activeId} onOpen={onOpen} />
        ) : (
          <Browse activeId={activeId} onOpen={onOpen} />
        )}
      </div>
      <LinkButton
        area="analyst"
        page="CONVERSATIONS"
        kind="ghost"
        size="sm"
        className="justify-start"
      >
        Tất cả
      </LinkButton>
    </nav>
  );
}

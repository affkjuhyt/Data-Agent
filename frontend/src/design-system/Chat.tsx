import { ArrowDown } from 'lucide-react';
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { cn } from '../lib/utils';

/*
 * The chat layout every assistant in the product shares, after ChatGPT and Claude: one centred
 * reading column, the person's turns as bubbles on the right and the assistant's as plain text,
 * a rounded prompt box with its tools under the text, and a thread that follows new text only
 * while the reader is at its end.
 */

/** The reading column of a conversation and of its prompt box (about 70 characters a line). */
export const CHAT_COLUMN = 'mx-auto w-full max-w-3xl px-da-xl';

// Within this many pixels of the end the reader counts as following the conversation.
const FOLLOWING_PX = 80;

/**
 * Keeps a scrolling conversation at its end while the reader is there: new turns and text
 * streaming in scroll it, scrolling up to read stops that until they come back down.
 */
export function useStickToBottom<T extends HTMLElement>(content: unknown) {
  const ref = useRef<T>(null);
  const following = useRef(true);
  const [atBottom, setAtBottom] = useState(true);
  const toEnd = () => {
    const el = ref.current;
    if (el && following.current) el.scrollTop = el.scrollHeight;
  };
  const onScroll = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const near = el.scrollHeight - el.scrollTop - el.clientHeight < FOLLOWING_PX;
    following.current = near;
    setAtBottom(near);
  }, []);
  useLayoutEffect(toEnd, [content]);
  // Charts and tables grow after the render that added them; the scroller's child is swapped (the
  // empty chat for the thread), so whatever child it holds now is the one watched.
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const resize = new ResizeObserver(toEnd);
    const watch = () => {
      resize.disconnect();
      for (const child of el.children) resize.observe(child);
    };
    const swaps = new MutationObserver(watch);
    swaps.observe(el, { childList: true });
    watch();
    return () => {
      swaps.disconnect();
      resize.disconnect();
    };
  }, []);
  // Instant, not smooth: a smooth scroll fires scroll events above the end, which would read as
  // the reader leaving it.
  const scrollToBottom = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    following.current = true;
    setAtBottom(true);
    el.scrollTop = el.scrollHeight;
  }, []);
  return { ref, atBottom, onScroll, scrollToBottom };
}

/** The round "to the newest" button over a thread the reader has scrolled up in. */
export function ScrollToBottom({ onClick }: { onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label="Xuống tin mới nhất"
      className="absolute bottom-da-md left-1/2 z-10 inline-flex size-8 -translate-x-1/2 items-center justify-center rounded-full border border-border bg-card text-foreground shadow-md hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring"
    >
      <ArrowDown className="size-4" strokeWidth={1.5} aria-hidden />
    </button>
  );
}

/** The prompt box: a rounded card holding the text field above a row of its tools. */
export function PromptBox({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <div
      className={cn(
        'relative flex flex-col gap-da-xs rounded-[20px] border border-border bg-card px-da-md pb-da-sm pt-da-md shadow-sm transition-[border-color,box-shadow] duration-150 focus-within:border-border-strong focus-within:shadow-md',
        className,
      )}
    >
      {children}
    </div>
  );
}

/** The person's turn: a bubble on the right, at most four fifths of the column wide. */
export function UserBubble({ children }: { children: ReactNode }) {
  return (
    <p className="m-0 max-w-[80%] whitespace-pre-wrap break-words rounded-[18px] bg-muted px-da-lg py-da-sm text-foreground da-body">
      {children}
    </p>
  );
}

/** Questions offered to ask next, as pills that wrap. */
export function SuggestionPills({
  label,
  items,
  onPick,
  disabled,
  className,
}: {
  label: string;
  items: string[];
  onPick: (item: string) => void;
  disabled?: boolean;
  className?: string;
}) {
  return (
    <ul aria-label={label} className={cn('m-0 flex list-none flex-wrap gap-da-sm p-0', className)}>
      {items.map((item) => (
        <li key={item} className="min-w-0 max-w-full">
          <button
            type="button"
            disabled={disabled}
            onClick={() => onPick(item)}
            className="max-w-full rounded-full border border-border bg-card px-da-md py-[6px] text-left text-foreground transition-colors duration-150 da-body-small hover:bg-accent focus-visible:outline-2 focus-visible:outline-ring disabled:cursor-not-allowed disabled:opacity-55"
          >
            {item}
          </button>
        </li>
      ))}
    </ul>
  );
}

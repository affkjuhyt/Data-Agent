import { ArrowRight, ArrowUp, Square, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import {
  PromptBox,
  ScrollToBottom,
  SuggestionPills,
  UserBubble,
  useStickToBottom,
} from '../../design-system/Chat';
import { MarkdownContent } from '../../features/ask/components/MarkdownContent';
import { useQuestionStream } from '../../features/ask/hooks/useQuestionStream';
import { cn } from '../../lib/utils';
import { AppLink } from './AppLink';
import type { AreaId } from './areas';

const ICON = { className: 'size-4', strokeWidth: 1.5, 'aria-hidden': true } as const;

const SUGGESTIONS: Partial<Record<AreaId, string[]>> = {
  home: ['Hôm nay có gì cần tôi xử lý?', 'Chỉ số nào thay đổi nhiều nhất tuần này?'],
  data: [
    'Nguồn nào đang lỗi hoặc chậm đồng bộ?',
    'Bảng nào bị lệch cấu trúc gần đây?',
    'Dataset nào có kiểm tra chất lượng thất bại?',
  ],
  analyst: [
    'Tóm tắt doanh thu quý gần nhất',
    'So sánh doanh thu theo khu vực năm nay và năm trước',
  ],
  agents: ['Agent nào chạy lỗi trong 24 giờ qua?', 'Lượt chạy nào tốn nhiều thời gian nhất?'],
  admin: ['Ai có quyền truy cập Data Space này?', 'Có yêu cầu quyền nào đang chờ?'],
};

/**
 * The agent beside every screen. Questions go through the same POST /v1/questions as Hỏi đáp; the
 * conversation can be opened there in full. The page the viewer is on is named, not yet sent.
 */
export function AgentPanel({
  area,
  pageLabel,
  onClose,
}: {
  area: AreaId;
  pageLabel: string;
  onClose: () => void;
}) {
  const { messages, sending, conversationId, send, stop } = useQuestionStream();
  const [draft, setDraft] = useState('');
  const thread = useStickToBottom<HTMLDivElement>(messages);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => inputRef.current?.focus(), []);

  const ask = (text: string) => {
    const question = text.trim();
    if (!question) return;
    setDraft('');
    void send(question);
  };

  return (
    <aside
      aria-label="Agent"
      onKeyDown={(event) => {
        if (event.key === 'Escape') onClose();
      }}
      className="flex w-[360px] shrink-0 flex-col border-l border-border bg-card max-[1023px]:fixed max-[1023px]:inset-y-12 max-[1023px]:right-0 max-[1023px]:z-[var(--z-drawer)] max-[1023px]:shadow-lg max-[767px]:bottom-[calc(57px+env(safe-area-inset-bottom))] max-[767px]:w-full max-[767px]:border-l-0"
    >
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border px-4">
        <div className="min-w-0 flex-1">
          <h2 className="text-[14px] font-semibold leading-5">Agent</h2>
          <p className="truncate text-[12px] leading-4 text-muted-foreground">{pageLabel}</p>
        </div>
        {conversationId && (
          <AppLink
            area="analyst"
            page="ASK"
            id={conversationId}
            className="inline-flex h-8 items-center gap-1 rounded-md px-2 text-[13px] text-muted-foreground hover:bg-accent hover:text-foreground"
          >
            Mở đầy đủ <ArrowRight {...ICON} />
          </AppLink>
        )}
        <button
          type="button"
          onClick={onClose}
          aria-label="Đóng Agent"
          className="inline-flex size-8 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
        >
          <X {...ICON} />
        </button>
      </header>

      <div className="relative flex min-h-0 flex-1 flex-col">
        <div
          ref={thread.ref}
          onScroll={thread.onScroll}
          className="min-h-0 flex-1 overflow-y-auto px-4 py-4"
        >
          {messages.length === 0 ? (
            <div className="flex h-full flex-col justify-end gap-3">
              <p className="text-[14px] leading-6">
                Hỏi về dữ liệu của Data Space này. Agent đọc nguồn, chỉ số và tài liệu bạn được phép
                xem, và luôn cho biết câu trả lời dựa trên đâu.
              </p>
              <SuggestionPills
                label="Thử hỏi"
                items={SUGGESTIONS[area] ?? SUGGESTIONS.home ?? []}
                onPick={ask}
              />
            </div>
          ) : (
            <ol className="flex flex-col gap-4">
              {messages.map((message) => (
                <li
                  key={message.id}
                  className={cn(
                    'min-w-0 text-[14px] leading-6',
                    message.role === 'user' && 'flex justify-end',
                    message.status === 'error' && 'text-destructive',
                  )}
                >
                  {message.role === 'user' ? (
                    <UserBubble>{message.content}</UserBubble>
                  ) : message.content ? (
                    <MarkdownContent text={message.content} />
                  ) : message.status === 'streaming' ? (
                    <span className="text-muted-foreground">Đang tìm câu trả lời…</span>
                  ) : null}
                </li>
              ))}
            </ol>
          )}
        </div>
        {!thread.atBottom && <ScrollToBottom onClick={thread.scrollToBottom} />}
      </div>

      <form
        onSubmit={(event) => {
          event.preventDefault();
          ask(draft);
        }}
        className="shrink-0 border-t border-border p-3"
      >
        <PromptBox>
          <textarea
            ref={inputRef}
            name="question"
            aria-label="Câu hỏi cho agent"
            rows={2}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                ask(draft);
              }
            }}
            placeholder="Bạn muốn tìm hiểu điều gì?"
            className="min-h-10 w-full resize-none bg-transparent px-1 text-[14px] leading-5 outline-none placeholder:text-muted-foreground focus-visible:shadow-none"
          />
          <div className="flex justify-end">
            {sending ? (
              <button
                type="button"
                onClick={stop}
                aria-label="Dừng"
                className="inline-flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground"
              >
                <Square {...ICON} />
              </button>
            ) : (
              <button
                type="submit"
                aria-label="Gửi"
                disabled={!draft.trim()}
                className="inline-flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground disabled:cursor-not-allowed disabled:opacity-55"
              >
                <ArrowUp {...ICON} />
              </button>
            )}
          </div>
        </PromptBox>
        <p className="pt-2 text-[12px] leading-4 text-muted-foreground">
          Câu trả lời có thể sai. Xem nguồn trước khi dùng.
        </p>
      </form>
    </aside>
  );
}

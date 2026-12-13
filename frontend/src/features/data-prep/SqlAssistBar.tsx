import { useRef, useState } from 'react';
import { Button } from '../../design-system/Button';
import { Icon } from '../../design-system/Icon';
import { SqlDraftFailed, draftSql } from '../../lib/v1/sqlAssist';

/*
 * "Viết SQL bằng lời" above the SQL editor (AN-07, SQL Assist): the request goes to the agent as a
 * question; the SQL its answer ran lands in the editor, headed by the request as a comment, for the
 * analyst to read, edit and run. The agent's answer stays readable in Hỏi đáp.
 */
export function SqlAssistBar({
  onDraft,
  onOpenAnswer,
}: {
  onDraft: (sql: string, request: string) => void;
  onOpenAnswer: (conversationId: string) => void;
}) {
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<{ message: string; conversationId: string | null }>();
  const abort = useRef<AbortController | null>(null);

  const submit = async () => {
    const request = text.trim();
    if (!request || busy) return;
    setBusy(true);
    setFailure(undefined);
    abort.current = new AbortController();
    try {
      const draft = await draftSql(request, { signal: abort.current.signal });
      onDraft(draft.sql, request);
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') return;
      setFailure({
        message: error instanceof Error ? error.message : 'Không viết được SQL.',
        conversationId: error instanceof SqlDraftFailed ? error.conversationId : null,
      });
    } finally {
      setBusy(false);
      abort.current = null;
    }
  };

  return (
    <section aria-label="Viết SQL bằng lời" className="flex flex-col gap-da-xs">
      <form
        className="flex items-center gap-da-sm rounded-md border border-border bg-card px-da-md py-da-xs"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <Icon name="sparkles" className="text-muted-foreground" />
        <input
          aria-label="Mô tả truy vấn bằng lời"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Mô tả truy vấn bằng lời, ví dụ: doanh thu theo vùng năm 2013, xếp giảm dần"
          className="min-w-0 flex-1 bg-transparent text-foreground outline-none da-body placeholder:text-muted-foreground"
        />
        {busy ? (
          <Button size="sm" kind="ghost" onClick={() => abort.current?.abort()}>
            Huỷ
          </Button>
        ) : null}
        <Button size="sm" type="submit" loading={busy} disabled={!text.trim()}>
          Viết SQL
        </Button>
      </form>
      {busy && (
        <p className="m-0 text-muted-foreground da-caption">
          Agent đang lập kế hoạch, viết và chạy thử câu SQL theo quyền của bạn…
        </p>
      )}
      {failure && (
        <p role="alert" className="m-0 text-error da-caption">
          {failure.message}{' '}
          {failure.conversationId && (
            <Button
              kind="ghost"
              size="sm"
              className="h-auto px-0 py-0 underline"
              onClick={() => onOpenAnswer(failure.conversationId!)}
            >
              Mở trong Hỏi đáp
            </Button>
          )}
        </p>
      )}
    </section>
  );
}

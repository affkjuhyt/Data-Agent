import { useState } from 'react';
import { Button } from '../../design-system/Button';
import { Icon } from '../../design-system/Icon';

/*
 * The question bar of "v3.1 · Trang chủ" (2132:15338) — "Spec · v3.1 · Thanh hỏi":
 * a card with a strong border and radius 10, padding 12×16; a search mark, the field in
 * DA/Reading, the Primary "Hỏi"; below it, suggestion chips (border, radius 10, 4×8, 13/18).
 * Enter asks. A chip is a whole question: clicking it asks that text. @, braces and a
 * leading slash are chip marks, not words of the question, so they are not sent.
 * The desktop home page focuses the field; the phone layout does not, or the keyboard opens.
 */
const EXAMPLE_QUESTION = 'Doanh thu kỳ gần nhất là bao nhiêu?';

/** The words to send. Empty when the text is a cut-off title or a slash command. */
function asQuestion(raw: string): string {
  const folded = raw.trim();
  if (!folded || folded.startsWith('/') || folded.endsWith('…') || folded.endsWith('...')) return '';
  return folded.replace(/@/g, '').replace(/[{}]/g, '').replace(/\s+/g, ' ').trim();
}

export function AskBar({
  suggestions,
  onAsk,
  placeholder = EXAMPLE_QUESTION,
  autoFocus = false,
}: {
  suggestions: string[];
  onAsk: (question: string) => void;
  placeholder?: string;
  /** Focus the field on mount. Home sets this only for the desktop column. */
  autoFocus?: boolean;
}) {
  const [text, setText] = useState('');
  const submit = () => {
    const q = text.trim();
    if (q) onAsk(q);
  };
  const questions = suggestions
    .map(asQuestion)
    .filter((q, index, all) => q !== '' && all.indexOf(q) === index);
  return (
    <section
      aria-label="Hỏi"
      className="flex w-full flex-col gap-da-lg rounded-lg border border-border-strong bg-card px-da-xl py-da-lg"
    >
      <form
        className="flex items-center gap-da-lg"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <Icon name="search" className="text-muted-foreground" />
        <input
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder={placeholder}
          aria-label="Câu hỏi"
          autoFocus={autoFocus}
          className="min-w-0 flex-1 bg-transparent text-foreground outline-none da-reading placeholder:text-muted-foreground focus-visible:shadow-none"
        />
        <Button kind="primary" type="submit">
          Hỏi
        </Button>
      </form>
      {questions.length > 0 && (
        <div className="flex flex-wrap gap-da-md">
          {questions.map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => onAsk(q)}
              className="rounded-lg border border-border px-da-md py-da-xs text-foreground da-body-small transition-colors duration-[120ms] ease-out hover:border-border-strong hover:bg-subtle"
            >
              {q}
            </button>
          ))}
        </div>
      )}
    </section>
  );
}

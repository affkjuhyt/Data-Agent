import { useEffect, useRef } from 'react';
import { Button } from '../../../design-system/Button';
import { cn } from '../../../lib/utils';
import type { Citation } from '../types';
import { CITATION_TAGS } from '../labels';

/** "Nguồn": the documents and tools an answer cites, numbered like the [n] markers in the text.
 *  `focus`, in the turn panel: the [n] someone clicked, marked, scrolled to and read in full. */
export function CitationPanel({
  citations,
  onOpen,
  focus,
}: {
  citations: Citation[];
  onOpen?: (citation: Citation) => void;
  focus?: number;
}) {
  const focused = useRef<HTMLLIElement>(null);
  useEffect(() => focused.current?.scrollIntoView?.({ block: 'nearest' }), [focus]);
  if (!citations.length) return null;
  return (
    <section aria-label="Nguồn" className="flex flex-col gap-da-xs">
      <span className="text-muted-foreground da-caption">Nguồn</span>
      <ol className="m-0 flex list-none flex-col gap-da-sm p-0">
        {citations.map((c, i) => {
          const href = c.url;
          return (
            <li
              key={i}
              ref={c.index === focus ? focused : undefined}
              aria-current={c.index === focus || undefined}
              className={cn(
                'flex items-start gap-da-md',
                c.index === focus && 'rounded-md bg-accent p-da-sm',
              )}
            >
              <span className="mt-px inline-flex h-4 min-w-4 shrink-0 items-center justify-center rounded-sm bg-accent px-da-xs text-primary da-label">
                {c.index}
              </span>
              <div className="flex min-w-0 flex-1 flex-col">
                <div className="flex flex-wrap items-baseline gap-da-sm">
                  {onOpen && c.type === 'document' && c.doc_id ? (
                    <Button
                      wrap
                      kind="ghost"
                      size="sm"
                      title="Mở đoạn gốc"
                      onClick={() => onOpen(c)}
                      className="h-auto cursor-pointer px-0 py-0 text-left text-primary da-body-strong underline-offset-2 hover:underline"
                    >
                      {c.source}
                    </Button>
                  ) : href ? (
                    <a
                      href={href}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-primary hover:underline da-body-strong"
                    >
                      {c.source}
                    </a>
                  ) : (
                    <span className="text-foreground da-body-strong">{c.source}</span>
                  )}
                  <span className="text-muted-foreground da-caption">
                    {CITATION_TAGS[c.type] ?? c.type}
                  </span>
                  {typeof c.score === 'number' && (
                    <span className="ml-auto text-muted-foreground da-mono">
                      {c.score.toFixed(2)}
                    </span>
                  )}
                </div>
                <p
                  className={cn(
                    'm-0 text-muted-foreground da-caption',
                    c.index !== focus && 'line-clamp-2',
                  )}
                >
                  {c.snippet}
                </p>
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

import { X } from 'lucide-react';
import { useId, useState } from 'react';
import { Button } from '../../design-system/Button';
import { DateField } from '../../design-system/DateField';
import { Select } from '../../design-system/Select';
import { Textarea } from '../../design-system/Textarea';
import { formatDate } from '../../lib/formatVN';
import {
  claimToken,
  hasHandwrittenNumber,
  type ClaimDraft,
  type KnowledgeSource,
} from '../../lib/v1/knowledge';

// BR-162 holds for a claim too: its number would come from a bound figure, which is not written here.
const NO_NUMBER = 'Câu khẳng định không có số hay dấu { }: số đến từ chỉ số, không gõ tay.';
// The local day: toISOString is UTC, a day behind in Vietnam before seven.
const today = () => {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
};

/** The next free anchor in the api's pattern: c1, c2, … */
const nextAnchor = (claims: ClaimDraft[]) => {
  const taken = new Set(claims.map((c) => c.anchor));
  let n = 1;
  while (taken.has(`c${n}`)) n += 1;
  return `c${n}`;
};

/**
 * The version's claims: each states one fact, cites one of the version's sources and holds from
 * its date. Adding one hands back its anchor so the editor cites it in the text.
 */
export function ClaimsField({
  claims,
  sources,
  onAdd,
  onRemove,
}: {
  claims: ClaimDraft[];
  sources: KnowledgeSource[];
  onAdd: (claim: ClaimDraft) => void;
  onRemove: (anchor: string) => void;
}) {
  const [statement, setStatement] = useState('');
  const [sourceKey, setSourceKey] = useState<string | null>(null);
  const [validFrom, setValidFrom] = useState(today);
  const [error, setError] = useState<string>();
  const errorId = useId();
  const label = new Map(sources.map((s) => [s.source_key, s.source_label]));
  const source = sourceKey && label.has(sourceKey) ? sourceKey : null;

  const add = () => {
    const text = statement.trim();
    if (!text) return setError('Viết câu khẳng định.');
    if (text.length > 1_000) return setError('Tối đa 1.000 ký tự.');
    if (/[{}]/.test(text) || hasHandwrittenNumber(text)) return setError(NO_NUMBER);
    if (!source) return setError('Chọn nguồn của khẳng định.');
    if (!validFrom) return setError('Chọn ngày bắt đầu hiệu lực.');
    onAdd({
      anchor: nextAnchor(claims),
      statement: text,
      source_key: source,
      valid_from: validFrom,
    });
    setStatement('');
    setError(undefined);
  };

  return (
    <div role="group" aria-label="Khẳng định" className="flex flex-col gap-2">
      {claims.length > 0 && (
        <ul
          aria-label="Khẳng định của trang"
          className="flex flex-col rounded-md border border-border"
        >
          {claims.map((c) => (
            <li
              key={c.anchor}
              className="flex items-start gap-2 border-b border-border px-3 py-2 text-[13px] last:border-b-0"
            >
              <div className="min-w-0 flex-1">
                <p>{c.statement}</p>
                <p className="mt-0.5 flex flex-wrap gap-x-3 text-[12px] text-muted-foreground">
                  <code>{claimToken(c.anchor)}</code>
                  <span>{label.get(c.source_key) ?? 'Nguồn đã bỏ'}</span>
                  <span>từ {formatDate(c.valid_from)}</span>
                </p>
              </div>
              <button
                type="button"
                aria-label={`Bỏ khẳng định ${c.anchor}`}
                onClick={() => onRemove(c.anchor)}
                className="inline-flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-accent hover:text-foreground"
              >
                <X className="size-4" strokeWidth={1.5} aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-col gap-2 rounded-md border border-dashed border-border p-3">
        <Textarea
          aria-label="Câu khẳng định"
          placeholder="Một sự kiện, nói như nguồn nói…"
          rows={2}
          value={statement}
          aria-invalid={Boolean(error)}
          aria-describedby={error ? errorId : undefined}
          onChange={(e) => setStatement(e.target.value)}
        />
        <div className="grid grid-cols-[1fr_auto] gap-2">
          <Select<string>
            label="Nguồn của khẳng định"
            placeholder={sources.length ? 'Chọn nguồn…' : 'Thêm nguồn cho trang trước'}
            value={source}
            onChange={setSourceKey}
            options={sources.map((s) => ({ value: s.source_key, label: s.source_label }))}
          />
          <DateField label="Hiệu lực từ" value={validFrom} onChange={setValidFrom} />
        </div>
        {error && (
          <p id={errorId} role="alert" className="text-[12px] text-destructive">
            {error}
          </p>
        )}
        <Button kind="secondary" className="self-start" onClick={add}>
          Thêm khẳng định
        </Button>
      </div>
    </div>
  );
}

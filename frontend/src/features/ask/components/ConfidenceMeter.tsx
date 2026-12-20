import type { VerificationFrame } from '../types';

/*
 * Beside the trust label of an answer whose query the model wrote: the share of its ways of
 * writing it that agreed, the sqlgen vote (docs/design/ui.md §5.6). A governed or verified answer
 * has no vote, so it shows none.
 */
const SEGMENTS = 6;
// The vote's own bands (sqlgen/vote.py ANSWER_AT, REVIEW_AT): only 6/6 answers unchecked.
const ANSWER_AT = 6;
const REVIEW_AT = 3;

export function ConfidenceMeter({ verification }: { verification: VerificationFrame }) {
  const { confidence, consensus } = verification;
  if (confidence === null) return null;
  const shown = Math.round(confidence * 100);
  const filled = Math.round(confidence * SEGMENTS);
  const tone = filled >= ANSWER_AT ? 'bg-success' : filled >= REVIEW_AT ? 'bg-warning' : 'bg-error';
  const said = consensus
    ? `${consensus.agreeing}/${consensus.written} cách viết truy vấn cho cùng kết quả`
    : `Độ tin cậy ${shown}%`;
  return (
    <span
      data-testid="confidence-meter"
      role="meter"
      aria-label="Độ tin cậy"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={shown}
      aria-valuetext={said}
      title={said}
      className="inline-flex items-center gap-da-sm text-muted-foreground da-caption"
    >
      <span className="inline-flex gap-[2px]" aria-hidden>
        {Array.from({ length: SEGMENTS }, (_, i) => (
          <span
            key={i}
            className={`h-[8px] w-[6px] rounded-[1px] ${i < filled ? tone : 'bg-border'}`}
          />
        ))}
      </span>
      Độ tin cậy {shown}%
    </span>
  );
}

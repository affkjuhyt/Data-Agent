import { Button } from '../../design-system/Button';
import { cn } from '../../lib/utils';
import { type Readiness, scoreReadiness } from '../../lib/v1/readiness';

/*
 * "Độ sẵn sàng cho AI" (AN-07): how much of the ground the agent stands on exists in this Data
 * Space — tables described, metrics certified, the business written down, questions verified —
 * and, for each part short of its bar, the one thing to do next. The heading names the score.
 * The caption under it says the score is about how well the agent can answer, so someone who
 * opened the page only to ask a number can skip the card.
 */
export function ReadinessCard({
  readiness,
  onOpen,
}: {
  readiness: Readiness | undefined;
  onOpen: (key: 'tables' | 'metrics' | 'notes' | 'examples') => void;
}) {
  if (!readiness) return null;
  const { items, overall } = scoreReadiness(readiness);
  const percent = Math.round(overall * 100);
  return (
    <section
      aria-label="Độ sẵn sàng của dữ liệu"
      className="flex flex-col gap-da-md rounded-lg border border-border bg-card p-da-lg"
    >
      <header className="flex items-baseline justify-between gap-da-sm">
        <h2 className="m-0 text-foreground da-heading-3">Độ sẵn sàng của dữ liệu</h2>
        <span className="text-foreground da-metric">{percent}%</span>
      </header>
      <p className="m-0 text-muted-foreground da-caption">
        Agent trả lời đúng tới đâu tùy nền dữ liệu: bảng có mô tả, chỉ số chuẩn, ghi chú nghiệp vụ,
        câu hỏi mẫu đã duyệt.
      </p>
      <ul className="m-0 flex list-none flex-col gap-da-sm p-0">
        {items.map((item) => (
          <li key={item.key} className="flex flex-col gap-[2px]">
            <div className="flex items-center gap-da-sm">
              <span className="min-w-0 flex-1 text-foreground da-body-small">{item.label}</span>
              <span className="text-muted-foreground da-caption">{item.text}</span>
            </div>
            <div
              role="meter"
              aria-label={item.label}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(item.score * 100)}
              className="h-1 w-full overflow-hidden rounded-full bg-subtle"
            >
              <div
                className={cn('h-full rounded-full', item.score >= 1 ? 'bg-success' : 'bg-primary')}
                style={{ width: `${Math.round(item.score * 100)}%` }}
              />
            </div>
            {item.next && (
              <Button
                kind="ghost"
                size="sm"
                onClick={() => onOpen(item.key)}
                className="h-auto self-start px-0 py-0 text-left text-primary da-caption underline-offset-2 hover:underline"
              >
                {item.next}
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

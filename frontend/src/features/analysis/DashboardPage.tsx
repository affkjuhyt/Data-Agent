import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Input } from '../../design-system/Input';
import { StatusDot } from '../../design-system/StatusDot';
import { folds } from '../../lib/fold';
import { listCatalogMetrics, type CatalogMetric } from '../../lib/v1/metricCatalog';
import { useV1 } from '../../lib/v1/useV1';

/*
 * The analysis board: the Data Space's certified metrics, each asked as a question.
 * A value, a pin and a refresh schedule need the dashboard API (R2 / AN-11); until
 * that exists, the number is read in the answer, not drawn here.
 */
const SEARCH_AFTER = 6;

function askQuestion(name: string): string {
  return `Cho tôi ${name}`;
}

function matchesQuery(metric: CatalogMetric, query: string): boolean {
  return folds(`${metric.name} ${metric.code}`, query);
}

function CertifiedMetricCard({
  metric,
  onAsk,
  onDefine,
}: {
  metric: CatalogMetric;
  onAsk: () => void;
  onDefine: () => void;
}) {
  return (
    <article className="flex h-full flex-col items-start gap-da-sm rounded-lg border border-border bg-card p-da-xl">
      <span className="text-muted-foreground da-caption">{metric.code}</span>
      <span className="text-foreground da-heading-3">{metric.name}</span>
      <StatusDot tone="success">Chứng nhận</StatusDot>
      {metric.usage_text && (
        <span className="text-muted-foreground da-caption">{metric.usage_text}</span>
      )}
      <div className="mt-auto flex flex-wrap items-center gap-da-sm pt-da-sm">
        <Button kind="primary" size="sm" onClick={onAsk}>
          Hỏi chỉ số này
        </Button>
        <Button kind="ghost" size="sm" onClick={onDefine}>
          Xem định nghĩa
        </Button>
      </div>
    </article>
  );
}

export default function DashboardPage() {
  const { navigate } = useAppState();
  const metrics = useV1(['listCatalogMetrics'], listCatalogMetrics);
  const [query, setQuery] = useState('');

  const ask = (name: string) => {
    const question = askQuestion(name);
    window.history.replaceState(null, '', `/analysis/ask?q=${encodeURIComponent(question)}`);
    navigate('analysis', 'ASK');
  };

  return (
    <div className="flex flex-col gap-[20px] px-da-3xl py-da-xl max-[767px]:px-da-lg">
      <PageHeader
        title="Dashboard"
        description="Hỏi các chỉ số đã chứng nhận của Data Space này. Giá trị xuất hiện trong câu trả lời."
      />
      <AsyncRegion state={metrics} what="chỉ số">
        {(page) => {
          const certified = page.items.filter((metric) => metric.status === 'certified');
          if (certified.length === 0) {
            return (
              <EmptyState
                icon="chart"
                title="Chưa có chỉ số để hỏi"
                description="Khi một chỉ số được chứng nhận, bạn hỏi giá trị của nó ở đây."
                action={
                  <Button kind="secondary" onClick={() => navigate('data', 'METRIC_CATALOG')}>
                    Mở danh mục chỉ số
                  </Button>
                }
              />
            );
          }
          const searchable = certified.length > SEARCH_AFTER;
          const shown =
            searchable && query.trim()
              ? certified.filter((metric) => matchesQuery(metric, query))
              : certified;
          return (
            <div className="flex flex-col gap-da-lg">
              {searchable && (
                <Input
                  className="w-[300px] max-[639px]:w-full"
                  icon="search"
                  type="search"
                  placeholder="Tìm theo tên hoặc mã…"
                  aria-label="Tìm chỉ số"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                />
              )}
              {shown.length === 0 ? (
                <p className="text-muted-foreground da-body">Không có chỉ số khớp.</p>
              ) : (
                <ul
                  aria-label="Chỉ số đã chứng nhận"
                  className="grid grid-cols-3 gap-da-lg max-[1023px]:grid-cols-2 max-[767px]:grid-cols-1"
                >
                  {shown.map((metric) => (
                    <li key={metric.id} className="h-full">
                      <CertifiedMetricCard
                        metric={metric}
                        onAsk={() => ask(metric.name)}
                        onDefine={() => navigate('data', 'METRIC', metric.id)}
                      />
                    </li>
                  ))}
                </ul>
              )}
            </div>
          );
        }}
      </AsyncRegion>
    </div>
  );
}

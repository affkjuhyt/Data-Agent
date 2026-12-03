import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { EmptyState } from '../../design-system/EmptyState';
import { StatusDot } from '../../design-system/StatusDot';
import { listCatalogMetrics } from '../../lib/v1/metricCatalog';
import { useV1 } from '../../lib/v1/useV1';

/*
 * The analysis board: the Data Space's certified metrics, each opening its definition.
 * A value, a pin and a refresh schedule need the dashboard API (R2 / AN-11); this page
 * lists what is already certified.
 */
export default function DashboardPage() {
  const { navigate } = useAppState();
  const metrics = useV1(['listCatalogMetrics'], listCatalogMetrics);
  return (
    <div className="flex flex-col gap-[20px] px-da-3xl py-da-xl max-[767px]:px-da-lg">
      <PageHeader
        title="Dashboard"
        description="Các chỉ số đã chứng nhận của Data Space này. Bấm một thẻ để mở định nghĩa."
      />
      <AsyncRegion state={metrics} what="chỉ số">
        {(page) => {
          const certified = page.items.filter((metric) => metric.status === 'certified');
          if (certified.length === 0) {
            return (
              <EmptyState
                icon="chart"
                title="Chưa có chỉ số đã chứng nhận"
                description="Khi một chỉ số được chứng nhận, nó hiện ở đây."
              />
            );
          }
          return (
            <ul className="grid grid-cols-3 gap-da-lg max-[1023px]:grid-cols-2 max-[767px]:grid-cols-1">
              {certified.map((metric) => (
                <li key={metric.id}>
                  <button
                    type="button"
                    onClick={() => navigate('data', 'METRIC', metric.id)}
                    className="flex h-full w-full flex-col items-start gap-da-sm rounded-lg border border-border bg-card p-da-xl text-left hover:border-border-strong"
                  >
                    <span className="text-muted-foreground da-caption">{metric.code}</span>
                    <span className="text-foreground da-heading-3">{metric.name}</span>
                    <StatusDot tone="success">Chứng nhận</StatusDot>
                    {metric.usage_text && (
                      <span className="text-muted-foreground da-caption">{metric.usage_text}</span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          );
        }}
      </AsyncRegion>
    </div>
  );
}

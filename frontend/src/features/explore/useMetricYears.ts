import { runExploreQuery, type ExploreModel } from '../../lib/v1/explore';
import { useV1 } from '../../lib/v1/useV1';

/** The years a metric has data in, for the period picker: one small reading by year. */
export function useMetricYears(metricId: string | undefined, model: ExploreModel): string[] {
  const read = useV1(
    ['exploreYears', metricId],
    metricId
      ? () =>
          runExploreQuery(
            { metric_ids: [metricId], dimension_ids: [], filters: [], grain: 'year' },
            model,
          ).then((r) =>
            [
              ...new Set(r.rows.map((row) => row.key.slice(0, 4)).filter((y) => /^\d{4}$/.test(y))),
            ].sort(),
          )
      : null,
  );
  return Array.isArray(read.data) ? read.data : [];
}

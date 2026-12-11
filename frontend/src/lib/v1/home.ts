import { formatCompact, formatPercent } from '../formatVN';
import { type Page, api, ok } from './client';
import { getKpiBoard, whyQuestion } from './kpiBoard';
import { getMe } from './me';
import type { components } from './schema';

/*
 * What Trang chủ shows about the viewer beyond their inbox and runs ("v3.1 · Trang chủ"
 * 2132:15338, "Mobile · Trang chủ" 2231:15114, UC-01-01, UC-08-05): the metrics they follow with
 * this period's value, how it moved and why in one line, a short series; and the morning summary
 * the agents wrote. There is no single Home read in A2: the summary is the newest digest
 * notification (GET /v1/me/notifications?kind=digest). A2 has no list of followed metrics
 * (PUT /v1/me/digest is not read back), so the metrics the viewer follows are those their own
 * active monitors watch ("Theo dõi chỉ số", UC-08-01), with the figures the Dashboard reads
 * (lib/v1/kpiBoard): the latest complete month, its change, the last months (AN-11).
 */
export interface MyMetric {
  metric_id: string;
  label: string;
  /** Short label for the mobile 2×2 grid ("NPL bán lẻ"). */
  short_label: string;
  value: string;
  certified: boolean;
  delta: { text: string; direction: 'up' | 'down' | 'flat'; good: boolean; warning?: boolean };
  /** "DH Bắc Bộ đóng góp 74%" */
  note: string;
  /** The last periods, oldest first, for the small bars. */
  series: number[];
  /** What "Vì sao thay đổi?" asks Hỏi đáp; null when the metric did not move. */
  why?: string | null;
}

export interface MyHome {
  metrics: MyMetric[];
  briefing: { lines: string[]; title: string } | null;
  /** "Bản tin lúc 06:00"; empty when there is no digest. */
  data_note: string;
}

type NotificationView = components['schemas']['NotificationView'];

const hhmm = (iso: string) => {
  const d = new Date(iso);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
};

/** The newest digest: its title, and its body one line per point. */
export const getMyHome = async (): Promise<MyHome> => {
  const page = await ok<Page<NotificationView>>(
    api.GET('/v1/me/notifications', {
      params: {
        query: {
          kind: 'digest',
          page_size: 1,
        },
      },
    }),
  );
  const digest = page.items[0];
  const lines = (digest?.body ?? '')
    .split('\n')
    .map((l) => l.replace(/^[-·*]\s*/, '').trim())
    .filter(Boolean);
  return {
    metrics: await getFollowedMetrics().catch((): MyMetric[] => []),
    briefing: digest ? { title: digest.title, lines } : null,
    data_note: digest ? `Bản tin lúc ${hhmm(digest.created_at)}` : '',
  };
};

type MonitorWire = components['schemas']['MonitorView'];
type MetricWire = components['schemas']['MetricDetail'];

/** The metrics of the viewer's own active monitors, at most three, with their figures. */
export const getFollowedMetrics = async (): Promise<MyMetric[]> => {
  const [me, monitors] = await Promise.all([
    getMe(),
    ok<Page<MonitorWire>>(api.GET('/v1/monitors', { params: { query: { page_size: 200 } } })),
  ]);
  const ids = [
    ...new Set(
      monitors.items
        .filter((m) => m.owner_id === me.id && m.status === 'active')
        .map((m) => m.metric_id),
    ),
  ].slice(0, 3);
  if (ids.length === 0) return [];
  const metrics = await Promise.all(
    ids.map((id) => ok<MetricWire>(api.GET('/v1/metrics/{id}', { params: { path: { id } } }))),
  );
  const tiles = await getKpiBoard(metrics.map((m) => ({ id: m.id, code: m.code })));
  return metrics.flatMap((metric): MyMetric[] => {
    const tile = tiles.get(metric.code);
    if (!tile || tile.value === null) return [];
    const current = (metric.versions ?? []).find((v) => v.version === metric.current_version);
    const name = metric.display_name ?? current?.display_name ?? metric.code;
    const direction =
      tile.change === null || tile.change === 0 ? 'flat' : tile.change > 0 ? 'up' : 'down';
    const better = current?.direction;
    return [
      {
        metric_id: metric.id,
        label: name,
        short_label: name,
        value: `${formatCompact(tile.value)}${current?.unit ? ` ${current.unit}` : ''}`,
        certified: Boolean(metric.certified),
        delta: {
          text:
            tile.change === null
              ? `tháng ${tile.period}`
              : `${formatPercent(Math.abs(tile.change))} so với tháng ${tile.previous_period}`,
          direction,
          // A move is good or bad only when the metric's owner said which way is better.
          good:
            direction === 'flat' ||
            (better === 'higher_better' && direction === 'up') ||
            (better === 'lower_better' && direction === 'down') ||
            (better !== 'higher_better' && better !== 'lower_better'),
        },
        note: tile.partial_note ?? `Tháng ${tile.period}`,
        series: tile.series,
        why: whyQuestion(name, tile),
      },
    ];
  });
};

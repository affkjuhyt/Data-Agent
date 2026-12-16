import { railItemOf, type Surface } from '../../constants';
import type { AreaId } from './areas';

const ASK_BY_PAGE: Record<string, string> = {
  ASK: 'ask',
  RECEIPT: 'ask',
  DOC_ASK: 'ask',
  DASHBOARD: 'pinned',
  SESSIONS: 'mine',
  REPORT: 'mine',
  ARTIFACT: 'mine',
  WATCH: 'pinned',
  WATCH_NEW: 'pinned',
  ALERTS: 'pinned',
  DIGEST: 'digest',
};

/**
 * Which mode a route belongs to for a steward. Routes outside both modes (admin, agents)
 * return undefined so the chosen mode stays put.
 */
export function surfaceOfRoute(area: AreaId, page: string | undefined): Surface | undefined {
  if (area === 'needs-you' || area === 'data') return 'prepare';
  if (area !== 'analysis') return undefined;
  const parent = railItemOf(area, page) ?? page;
  if (parent === 'EXPLORE') return 'prepare';
  if (!page || (parent && ASK_BY_PAGE[parent])) return 'ask';
  return undefined;
}

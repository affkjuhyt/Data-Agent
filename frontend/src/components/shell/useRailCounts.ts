import type { AreaId, RailGroup } from './areas';
import { useV1 } from '../../lib/v1/useV1';
import { listWorkspaces } from '../../lib/v1/api';
import { listSkills, listSkillSuggestions, listTools } from '../../lib/v1/skills';
import { listConnections } from '../../lib/v1/connections';
import {
  listCollections,
  listErrorGroups,
  listSourceDrifts,
  listSourceRows,
} from '../../lib/v1/sources';
import { listQualityIssues } from '../../lib/v1/documents';
import { listOpenWritebacks, listPipelines } from '../../lib/v1/dataPrep';
import { listDataProducts, listMarts, listQualityRules } from '../../lib/v1/dataProducts';
import {
  listAccessPolicies,
  listAccessRequests,
  listAdminUsers,
  listDataSpaceSummaries,
  listDsr,
} from '../../lib/v1/adminAccess';
import { listIntegrations } from '../../lib/v1/adminPlatform';
import { listAlerts } from '../../lib/v1/alerts';
import { listCrawlSources } from '../../lib/v1/crawl';
import { listCatalogMetrics } from '../../lib/v1/metricCatalog';
import { listMonitors } from '../../lib/v1/monitors';
import { listOpenRetroChanges, listPeriods } from '../../lib/v1/periods';
import { listReports } from '../../lib/v1/reports';
import { listGlossary } from '../../lib/v1/semanticLayer';

/*
 * The counts the Figma rails draw beside their items (Thư viện 38, Nguồn 12, Người dùng 412…).
 * Loaded for the open area only, once per visit, from the list each page itself reads; the spec
 * has no totals (A1.4), so a count is the length of the first page of 500, like the overview
 * screens. A list that fails leaves its item without a number rather than a made-up 0.
 * Only the items the viewer's rail shows are counted: a hidden one (a capability they lack) would
 * only be refused, one 403 per visit.
 */
type Counter = () => Promise<number>;
// One read per list of the area: going back and forth between areas must not read them all again.
const RAIL_COUNTS_FRESH_MS = 5 * 60_000;
const count =
  <T>(load: () => Promise<{ items: T[] }>, keep: (item: T) => boolean = () => true): Counter =>
  async () =>
    (await load()).items.filter(keep).length;

const COUNTERS: Partial<Record<AreaId, Record<string, Counter>>> = {
  agents: {
    SKILLS: count(() => listSkills()),
    SKILL_SUGGESTIONS: count(listSkillSuggestions),
    SKILL_VERSIONS: count(
      () => listSkills(),
      (s) => Boolean(s.pending_version_id),
    ),
    TOOLS: count(listTools),
  },
  analyst: {
    SESSIONS: count(listWorkspaces),
    WATCH: count(listMonitors),
    ALERTS: count(() => listAlerts('unresolved')),
    REPORTS: count(listReports),
  },
  data: {
    SOURCES: count(listSourceRows, (s) => s.status !== 'archived'),
    CONNECTIONS: count(listConnections),
    DRIFT: count(listSourceDrifts),
    ERRORS: count(listErrorGroups),
    COLLECTIONS: count(listCollections),
    DOC_QUALITY: count(listQualityIssues),
    PIPELINES: count(listPipelines),
    DATA_MARTS: count(listMarts),
    DATA_PRODUCTS: count(listDataProducts),
    QUALITY: count(listQualityRules),
    WRITEBACK: count(listOpenWritebacks),
    CRAWL: count(listCrawlSources),
    PERIOD: count(listPeriods),
    RETRO: count(listOpenRetroChanges),
    METRIC_CATALOG: count(listCatalogMetrics, (m) => m.status !== 'archived'),
    GLOSSARY: count(listGlossary),
  },
  admin: {
    USERS: count(listAdminUsers, (u) => u.kind === 'person'),
    DATA_SPACES: count(listDataSpaceSummaries),
    POLICIES: count(listAccessPolicies),
    ACCESS_REQUESTS: count(() => listAccessRequests({ status: 'pending' })),
    INTEGRATIONS: count(listIntegrations),
    PRIVACY: count(listDsr, (d) => d.status !== 'done' && d.status !== 'rejected'),
  },
};

export function useRailCounts(
  area: AreaId | undefined,
  rail: RailGroup[] | undefined,
  enabled = true,
  /** the open Data Space: its counts, read again when it changes */
  scope = '',
): Record<string, number> {
  // A string, so a rail rebuilt with the same items does not reload the counts.
  const shown = (rail ?? []).flatMap((group) => group.items.map((item) => item.id)).join(' ');
  const counters = area ? COUNTERS[area] : undefined;
  // One read for the rail's counters, keyed by what decides them; a counter that fails is left
  // out, and a new area or Data Space starts without the last one's counts.
  const read = useV1(
    ['railCounts', area, shown, scope],
    counters && enabled
      ? async () => {
          const visible = new Set(shown.split(' '));
          const entries = Object.entries(counters).filter(([id]) => visible.has(id));
          const results = await Promise.allSettled(entries.map(([, load]) => load()));
          const next: Record<string, number> = {};
          results.forEach((r, i) => {
            if (r.status === 'fulfilled') next[entries[i][0]] = r.value;
          });
          return next;
        }
      : null,
    { keepPrevious: false, freshFor: RAIL_COUNTS_FRESH_MS },
  );
  const counts = counters && enabled ? (read.data ?? {}) : {};
  return counts;
}

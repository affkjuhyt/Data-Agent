import { type Page, api, ok } from './client';
import { personNames } from './me';
import type { components } from './schema';

type Schemas = components['schemas'];

/*
 * "v3.1 · Dữ liệu & tri thức" (2056:1150 and its tabs, UC-07-01): metrics as a catalog — browse
 * and filter them, and read one: its definition and lineage, the agents using it, a change an
 * agent drafted, its versions, where it is used and its quality checks. The list is GET
 * /v1/metrics with PROPOSAL display fields (docs/design/ui.md §6.2); one metric is read from A2
 * (below). Editing stays on the definition page (GET/POST /v1/metrics/{id}…).
 */

/** A retired metric is `archived`: the catalog keeps it so the status the api sends is not lost. */
export type MetricStatus = 'certified' | 'draft' | 'archived';

/** PROPOSAL: GET /v1/metrics?view=catalog */
export interface CatalogMetric {
  id: string;
  code: string;
  version: number;
  name: string;
  status: MetricStatus;
  owner_name: string;
  /** "5 agent · 23 artifact", "do Agent Phân tích đề xuất" */
  usage_text: string;
  /** In a filed report: the api refuses to retire it. */
  in_filed_report?: boolean;
}

/** GET /v1/metrics as the api sends it (MetricView), with the PROPOSAL catalog fields. */
export type CatalogMetricWire = Schemas['MetricView'] &
  Partial<Pick<CatalogMetric, 'version' | 'name' | 'usage_text'>>;

const readCatalogMetric = (
  raw: CatalogMetricWire,
  owners: ReadonlyMap<string, string>,
): CatalogMetric => ({
  id: raw.id,
  code: raw.code,
  version: raw.version ?? raw.current_version ?? 0,
  name: raw.name ?? raw.display_name ?? raw.code,
  status: raw.status === 'retired' ? 'archived' : raw.certified ? 'certified' : 'draft',
  owner_name: owners.get(raw.owner_id) ?? '',
  // Where it is used is PROPOSAL; the one use MetricView states is a filed report.
  usage_text: raw.usage_text || (raw.in_filed_report ? 'Dùng trong báo cáo đã nộp' : ''),
  in_filed_report: Boolean(raw.in_filed_report),
});

/** DELETE /v1/metrics/{id}: the metric stops being used (its versions and history stay). */
export const retireMetric = async (id: string) =>
  ok<void>(api.DELETE('/v1/metrics/{id}', { params: { path: { id } } }));

/** `view=catalog` (PROPOSAL) asks for the catalog fields; the api ignores it and sends MetricView. */
export const listCatalogMetrics = async () => {
  const page = await ok<Page<CatalogMetricWire>>(
    api.GET('/v1/metrics', {
      params: {
        query: {
          view: 'catalog',
          page_size: 500,
        },
      },
    }),
  );
  const owners = await personNames(page.items.map((m) => m.owner_id));
  return { ...page, items: page.items.map((m) => readCatalogMetric(m, owners)) };
};

/**
 * A metric read whole: A2 has no single "profile", so it is put together from GET /v1/metrics/{id}
 * (the metric with its versions and where it is used), GET /v1/lineage (from source to use) and
 * the last result of each quality rule of its canonical dataset (GET /v1/quality-rules).
 */
export interface MetricProfile {
  id: string;
  code: string;
  name: string;
  status: MetricStatus;
  owner_name: string;
  /** The tree read off the definitions (AN-07): what it is made of and what it is part of. */
  made_of: string[];
  part_of: string[];
  meta_line: string;
  definition: { expression: string; note: string };
  lineage: {
    kind: string;
    title: string;
    detail: string;
    current?: boolean;
    /** A warehouse source or a table the metric is built from, opened on its own screen. */
    open?: { page: 'SOURCE' | 'TABLE'; id: string } | null;
  }[];
  agents: { name: string; state: string; tone: 'success' | 'warning' | 'idle' }[];
  change_notice: { title: string; text: string; draft_version: number } | null;
  versions: {
    version: number;
    change: string;
    effective: string;
    status: 'draft' | 'certified' | 'archived';
  }[];
  usage: { place: string; kind: string; version: string; last: string }[];
  usage_note: string;
  quality: { ok: boolean; label: string; text: string }[];
}

type MetricDetailWire = Schemas['MetricDetail'];
type VersionView = Schemas['MetricVersionView'];
type LineageGraph = Schemas['LineageGraph'];
type LineageNode = Schemas['LineageNode'];

const KIND_LABEL: Record<string, string> = {
  source: 'Nguồn',
  dataset: 'Dataset',
  column: 'Cột',
  metric: 'Chỉ số',
  tile: 'Ô',
  report: 'Báo cáo',
  skill: 'Kỹ năng',
  agent: 'Agent',
  data_product: 'Data product',
};

const day = (iso: string | null | undefined) =>
  iso ? iso.slice(0, 10).split('-').reverse().join('/') : '—';

/** draft, testing and pending_review are not in use yet; superseded and broken are history. */
function versionStatus(status: string): MetricProfile['versions'][number]['status'] {
  if (status === 'certified') return 'certified';
  return status === 'superseded' || status === 'broken' ? 'archived' : 'draft';
}

/**
 * Upstream nodes farthest first, then the metric, and the downstream ones apart: edges run from
 * source to target, so walking them backwards from the root gives what the metric is built from.
 */
function splitLineage(graph: LineageGraph) {
  const byKey = new Map(graph.nodes.map((n) => [n.key, n]));
  const walk = (from: 'source' | 'target', to: 'source' | 'target') => {
    const seen = new Set([graph.root.key]);
    const order: LineageNode[] = [];
    let frontier = [graph.root.key];
    while (frontier.length) {
      const next: string[] = [];
      for (const key of frontier)
        for (const e of graph.edges)
          if (e[to] === key && !seen.has(e[from])) {
            seen.add(e[from]);
            next.push(e[from]);
            const node = byKey.get(e[from]);
            if (node && !node.hidden) order.push(node);
          }
      frontier = next;
    }
    return order;
  };
  return { upstream: walk('source', 'target').reverse(), downstream: walk('target', 'source') };
}

const nodeTitle = (n: LineageNode) => n.name ?? n.key;

/** A source opens its connection; a dataset opens the table profile. Other nodes stay labels. */
function openOf(n: LineageNode): MetricProfile['lineage'][number]['open'] {
  if (!n.id) return null;
  if (n.kind === 'source') return { page: 'SOURCE', id: n.id };
  if (n.kind === 'dataset') return { page: 'TABLE', id: n.id };
  return null;
}

/** Each rule's own last result, however old, newest first; a rule never run has none. */
export function readRuleResults(rules: Schemas['QualityRuleSummary'][]): MetricProfile['quality'] {
  return rules
    .flatMap((rule) => (rule.last_result ? [{ rule, last: rule.last_result }] : []))
    .sort((a, b) => b.last.checked_at.localeCompare(a.last.checked_at))
    .map(({ rule, last }) => ({
      ok: last.passed,
      label: last.passed ? 'Đạt' : 'Cảnh báo',
      text: `${[rule.kind, rule.column_name].filter(Boolean).join(', ')}: ${last.passed ? 'không vi phạm' : `${last.violations} vi phạm`}, ${day(last.checked_at)}`,
    }));
}

async function readQuality(datasetId: string | null): Promise<MetricProfile['quality']> {
  if (!datasetId) return [];
  const rules = await ok<Page<Schemas['QualityRuleSummary']>>(
    api.GET('/v1/quality-rules', { params: { query: { dataset_id: datasetId } } }),
  );
  return readRuleResults(rules.items);
}

/** Lineage and quality are side panels: a failure there leaves the metric readable. */
const orEmpty = <T>(read: Promise<T>, empty: T) => read.catch(() => empty);

export function readMetricProfile(
  raw: MetricDetailWire,
  graph: LineageGraph | null,
  quality: MetricProfile['quality'],
  ownerName = '',
): MetricProfile {
  const versions = [...(raw.versions ?? [])].sort((a, b) => b.version - a.version);
  const current: VersionView | undefined =
    versions.find((v) => v.version === raw.current_version) ?? versions[0];
  const draft = versions.find(
    (v) => versionStatus(v.status) === 'draft' && v.version > (raw.current_version ?? 0),
  );
  const { upstream, downstream } = graph ? splitLineage(graph) : { upstream: [], downstream: [] };
  const versionText = raw.current_version != null ? `v${raw.current_version}` : '—';
  const products = raw.usage?.data_product_ids?.length ?? 0;
  const pages = raw.usage?.knowledge_page_ids?.length ?? 0;
  return {
    id: raw.id,
    code: raw.code,
    name: current?.display_name ?? raw.display_name ?? raw.code,
    status: raw.status === 'retired' ? 'archived' : raw.certified ? 'certified' : 'draft',
    owner_name: ownerName,
    made_of: (raw.made_of ?? []).map((i) => i.text),
    part_of: (raw.part_of ?? []).map((i) => i.text),
    meta_line: [
      raw.code,
      versionText,
      current?.valid_from ? `hiệu lực từ ${day(current.valid_from)}` : null,
      current?.unit ? `đơn vị ${current.unit}` : null,
    ]
      .filter(Boolean)
      .join(', '),
    definition: {
      expression: current?.expression ?? '',
      note: current?.description ?? '',
    },
    lineage: graph
      ? [
          ...upstream.map((n) => ({
            kind: KIND_LABEL[n.kind] ?? n.kind,
            title: nodeTitle(n),
            detail: '',
            open: openOf(n),
          })),
          {
            kind: KIND_LABEL.metric,
            title: `${raw.code} ${versionText}`,
            detail: '',
            current: true,
          },
          ...(downstream.length
            ? [{ kind: 'Sử dụng', title: `${downstream.length} nơi dùng`, detail: '' }]
            : []),
        ]
      : [],
    agents: downstream
      .filter((n) => n.kind === 'agent')
      .map((n) => ({ name: nodeTitle(n), state: 'Dùng chỉ số này', tone: 'idle' as const })),
    change_notice: draft
      ? {
          title: `Đang có bản nháp v${draft.version}`,
          text: draft.change_note ?? '',
          draft_version: draft.version,
        }
      : null,
    versions: versions.map((v) => ({
      version: v.version,
      change: v.change_note ?? '—',
      effective: day(v.valid_from),
      status: versionStatus(v.status),
    })),
    usage: downstream.map((n) => ({
      place: nodeTitle(n),
      kind: KIND_LABEL[n.kind] ?? n.kind,
      version: versionText,
      last: '—',
    })),
    usage_note: `Dùng ở ${products} data product, ${pages} trang tri thức.`,
    quality,
  };
}

export async function getMetricProfile(id: string): Promise<MetricProfile> {
  const raw = await ok<MetricDetailWire>(api.GET('/v1/metrics/{id}', { params: { path: { id } } }));
  const [graph, quality, owners] = await Promise.all([
    orEmpty(
      ok<LineageGraph>(
        api.GET('/v1/lineage', {
          params: {
            query: {
              object_kind: 'metric',
              object_id: raw.id,
              direction: 'both',
              depth: 3,
            },
          },
        }),
      ),
      null,
    ),
    orEmpty(readQuality(raw.canonical_dataset_id), []),
    personNames([raw.owner_id]),
  ]);
  return readMetricProfile(raw, graph, quality, owners.get(raw.owner_id));
}

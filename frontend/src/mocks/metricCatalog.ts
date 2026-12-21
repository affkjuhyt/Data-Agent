import { http, HttpResponse } from 'msw';
import type { CatalogMetric, CatalogMetricWire } from '../lib/v1/metricCatalog';
import type { components } from '../lib/v1/schema';

type Schemas = components['schemas'];

/*
 * "Dữ liệu & tri thức" (2056:1150, tabs 2099:11054, 2099:11344, 2099:11632) for the dev mock: six
 * metrics of the catalog, one metric (GET /v1/metrics/{id}) for those mocks/metrics.ts does not
 * answer, and the lineage of a metric. GET /v1/metrics answers here only with ?view=catalog; the
 * plain list stays with handlers.ts.
 */
type Fixture = Omit<CatalogMetric, 'owner_name'>;

function catalogFixture(): Fixture[] {
  return [
    {
      id: 'metric-npl-ratio',
      code: 'NPL_RATIO',
      version: 4,
      name: 'Tỷ lệ nợ xấu',
      status: 'certified',
      usage_text: '5 agent · 23 artifact',
    },
    {
      id: 'metric-casa',
      code: 'CASA_RATIO',
      version: 3,
      name: 'Tỷ lệ tiền gửi không kỳ hạn',
      status: 'certified',
      usage_text: '3 agent · 11 artifact',
    },
    {
      id: 'metric-ldr',
      code: 'LDR',
      version: 2,
      name: 'Tỷ lệ cho vay trên huy động',
      status: 'certified',
      usage_text: '2 agent · 9 artifact',
    },
    {
      id: 'metric-cost-of-risk',
      code: 'COST_OF_RISK',
      version: 1,
      name: 'Chi phí rủi ro tín dụng',
      status: 'draft',
      usage_text: 'do Agent Phân tích đề xuất',
    },
    {
      id: 'metric-gross-margin',
      code: 'GROSS_MARGIN',
      version: 4,
      name: 'Biên lợi nhuận gộp',
      status: 'certified',
      usage_text: '2 agent',
    },
    {
      id: 'metric-ar-aging',
      code: 'AR_AGING',
      version: 2,
      name: 'Tuổi nợ phải thu',
      status: 'certified',
      usage_text: '1 agent',
    },
  ];
}

/*
 * One metric as A2 sends it. NPL_RATIO (its versions) and COST_OF_RISK (the 403 of "Thiếu
 * quyền") are answered by mocks/metrics.ts; the other catalog metrics get a MetricDetail here.
 */
const ANSWERED_BY_METRICS_MOCK = ['metric-npl-ratio', 'metric-cost-of-risk'];

function detailFixture(m: Fixture): Schemas['MetricDetail'] {
  const at = '2026-01-05T09:00:00+07:00';
  return {
    id: m.id,
    code: m.code,
    display_name: m.name,
    status: 'active',
    certified: m.status === 'certified',
    current_version: m.version,
    data_space_id: 'ds-rui-ro-tin-dung',
    owner_id: 'u-long',
    canonical_dataset_id: null,
    consumer_group: null,
    in_filed_report: false,
    created_at: at,
    updated_at: at,
    usage: { data_product_ids: ['dp-1', 'dp-2'], knowledge_page_ids: ['kp-1'] },
    made_of: [],
    part_of:
      m.id === 'metric-gross-margin'
        ? [
            {
              kind: 'ratio',
              metric: {
                metric_id: 'metric-net-profit',
                code: 'NET_PROFIT',
                name: 'Lợi nhuận ròng',
              },
              parts: [{ metric_id: m.id, code: m.code, name: m.name }],
              text: 'NET_PROFIT = GROSS_MARGIN / REVENUE',
            },
          ]
        : [],
    versions: [
      {
        id: `mv-${m.id}-v${m.version}`,
        metric_id: m.id,
        version: m.version,
        display_name: m.name,
        expression: `${m.code} = …`,
        description: 'Định nghĩa đầy đủ ở trang Chỉ số · Định nghĩa.',
        change_note: 'Phiên bản hiện hành',
        business_condition_codes: [],
        status: m.status === 'certified' ? 'certified' : 'draft',
        additivity: 'none',
        allowed_dimensions: [],
        filters: [],
        decimals: 2,
        direction: 'neutral',
        period_semantics: 'end_of_period',
        time_grain: 'month',
        time_dimension_id: null,
        unit: null,
        legal_basis: null,
        proposal_id: null,
        valid_from: null,
        valid_to: null,
        certified_at: null,
        certified_by: null,
        created_at: at,
      },
    ],
  };
}

type Node = Schemas['LineageNode'];
const node = (key: string, kind: string, name: string): Node => ({
  id: null,
  key,
  kind,
  name,
  hidden: false,
});

/** GET /v1/lineage?object_kind=metric: NPL_RATIO from core banking to the agents using it. */
function lineageFixture(id: string, code: string): Schemas['LineageGraph'] {
  const root = node(id, 'metric', code);
  if (id !== 'metric-npl-ratio')
    return { root, nodes: [root], edges: [], depth: 3, direction: 'both', grouped: false };
  const nodes = [
    node('src-core', 'source', 'Core banking'),
    node('ds-loans', 'dataset', 'fact_loan_balance_daily'),
    root,
    node('report-t9', 'report', 'Báo cáo rủi ro tháng 9'),
    node('agent-risk', 'agent', 'Agent Giám sát rủi ro'),
    node('agent-analysis', 'agent', 'Agent Phân tích'),
    node('skill-decompose', 'skill', 'Kỹ năng Phân rã biến động'),
  ];
  const edge = (source: string, target: string) => ({ source, target, via: null, via_ref: null });
  return {
    root,
    nodes,
    edges: [
      edge('src-core', 'ds-loans'),
      edge('ds-loans', id),
      edge(id, 'report-t9'),
      edge(id, 'agent-risk'),
      edge(id, 'agent-analysis'),
      edge(id, 'skill-decompose'),
    ],
    depth: 3,
    direction: 'both',
    grouped: false,
  };
}

export function createMetricCatalogHandlers() {
  // DELETE /v1/metrics/{id} retires a metric for this server's life (a test's).
  const retired = new Set<string>();
  return [
    http.delete('*/v1/metrics/:id', ({ params }) => {
      if (retired.has(String(params.id)))
        return HttpResponse.json(
          { status: 409, code: 'invalid_state', title: 'Chỉ số đã ngừng dùng.' },
          { status: 409 },
        );
      retired.add(String(params.id));
      return new HttpResponse(null, { status: 204 });
    }),
    // POST /v1/metrics (steward): the metric and its first draft version; the code is unique.
    http.post('*/v1/metrics', async ({ request }) => {
      const body = (await request.json()) as {
        code: string;
        owner_id: string;
        definition?: object;
      };
      if (catalogFixture().some((m) => m.code === body.code))
        return HttpResponse.json(
          { status: 409, code: 'conflict', title: 'Mã chỉ số đã có.', detail: 'Mã chỉ số đã có.' },
          { status: 409 },
        );
      return HttpResponse.json(
        { id: `metric-${body.code.toLowerCase()}`, code: body.code, owner_id: body.owner_id },
        { status: 201 },
      );
    }),
    http.get('*/v1/metrics', ({ request }) => {
      if (new URL(request.url).searchParams.get('view') !== 'catalog') return undefined;
      // MetricView as the api sends it, with the PROPOSAL catalog fields.
      const items: CatalogMetricWire[] = catalogFixture().map((m) => ({
        id: m.id,
        code: m.code,
        display_name: m.name,
        name: m.name,
        version: m.version,
        usage_text: m.usage_text,
        status: retired.has(m.id) ? 'retired' : 'active',
        certified: m.status === 'certified' && !retired.has(m.id),
        current_version: m.version,
        data_space_id: 'ds-rui-ro-tin-dung',
        owner_id: 'u-long',
        canonical_dataset_id: null,
        consumer_group: null,
        in_filed_report: false,
        created_at: '2026-01-05T09:00:00+07:00',
        updated_at: '2026-10-08T09:00:00+07:00',
      }));
      return HttpResponse.json({ items, next_page_token: '' });
    }),
    http.get('*/v1/metrics/:id', ({ params }) => {
      const m = catalogFixture().find((x) => x.id === params.id);
      return m && !ANSWERED_BY_METRICS_MOCK.includes(m.id)
        ? HttpResponse.json(detailFixture(m))
        : undefined;
    }),
    http.get('*/v1/lineage', ({ request }) => {
      const query = new URL(request.url).searchParams;
      const m = catalogFixture().find((x) => x.id === query.get('object_id'));
      return query.get('object_kind') === 'metric' && m
        ? HttpResponse.json(lineageFixture(m.id, m.code))
        : undefined;
    }),
  ];
}

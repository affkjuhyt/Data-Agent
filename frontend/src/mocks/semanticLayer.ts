import { http, HttpResponse } from 'msw';
import type { components } from '../lib/v1/schema';
import type {
  ContextEval,
  EntityDetail,
  EntityDetailWire,
  EntityModel,
  EntityPageWire,
  EntityViewWire,
  EvalSetRowWire,
  EvalSetWire,
  GlossaryEntry,
  GlossaryWire,
  PartOps,
  UnknownPhrase,
  UnknownPhraseWire,
} from '../lib/v1/semanticLayer';
import { datasetsFixture } from './fixtures';

const AT = '2026-10-01T09:00:00+07:00';

/*
 * The glossary and the unknown phrases are kept in the screen's shape and answered in the api's
 * (TermView, UnmappedPhraseView) with the PROPOSAL reading fields alongside.
 */
const termWire = (e: GlossaryEntry): GlossaryWire => ({
  id: e.id,
  term: e.term,
  term_norm: e.term.toLowerCase(),
  definition: e.maps_to,
  meanings: e.meanings.map((m) => ({ label: m.label, expression: m.expression })),
  default_meaning:
    e.meanings.findIndex((m) => m.default) >= 0 ? e.meanings.findIndex((m) => m.default) : null,
  legal_basis: null,
  status: e.status === 'draft' ? 'pending_review' : 'active',
  data_space_id: 'ds-rui-ro-tin-dung',
  created_at: AT,
  updated_at: AT,
  maps_to: e.maps_to,
  synonyms: e.synonyms,
  data_space_text: e.data_space_text,
  ambiguity_rule: e.ambiguity_rule,
  owner_name: e.owner_name,
  usage_text: e.usage_text,
});

const unknownWire = (u: UnknownPhrase): UnknownPhraseWire => ({
  id: u.id,
  phrase_norm: u.phrase,
  ask_count: u.count,
  sample_questions: [],
  suggested_target: null,
  status: 'open',
  data_space_id: 'ds-rui-ro-tin-dung',
  first_seen_at: AT,
  last_seen_at: AT,
  suggestion: u.suggestion,
  draft: u.draft,
});

/*
 * The semantic layer of P07 for the dev mock: the retail-bank entity model of "Semantic · Mô hình
 * thực thể" (2087:8090), the glossary of "Từ điển nghiệp vụ" (2088:7308), and "Đánh giá lớp
 * ngữ cảnh" (2232:15323). The entities and the evaluation are kept in the screens' shape and
 * answered in the api's (EntityView, EntityDetail, EvalSetView, EvalSetDetail) with the screen's
 * fields under `display`. GET /v1/terms answers here only with ?view=glossary; the plain list
 * stays with handlers.ts.
 */
const problem = (status: number, code: string, detail: string) =>
  HttpResponse.json(
    { title: code, status, code, detail },
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  );
const page = <T>(items: T[]) => HttpResponse.json({ items, next_page_token: '' });

type ModelFixture = Omit<EntityModel, 'entities'> & {
  entities: Omit<EntityModel['entities'][number], 'id' | 'dataset_id' | 'draft' | 'pending'>[];
};

function modelFixture(): ModelFixture {
  return {
    title: 'Ngân hàng bán lẻ',
    focus: 'loan',
    entities: [
      {
        key: 'customer',
        name: 'Khách hàng',
        source_text: 'Core · customers',
        columns: ['customer_id', 'segment', 'region'],
        x: 5,
        y: 5,
      },
      {
        key: 'product',
        name: 'Sản phẩm',
        source_text: 'Core · products',
        columns: ['product_id', 'product_line', 'secured'],
        x: 67,
        y: 5,
      },
      {
        key: 'loan',
        name: 'Khoản vay',
        source_text: 'Core · ld_loans + Hồ sơ tín dụng',
        columns: ['loan_id', 'balance', 'debt_group', 'overdue_days'],
        x: 36,
        y: 34,
      },
      {
        key: 'branch',
        name: 'Chi nhánh',
        source_text: 'DWH · dim_branch',
        columns: ['branch_id', 'region'],
        x: 5,
        y: 66,
      },
      {
        key: 'collateral',
        name: 'Tài sản bảo đảm',
        source_text: 'Core + Ảnh TSBĐ',
        columns: ['collateral_id', 'type', 'value'],
        x: 67,
        y: 66,
      },
      {
        key: 'contract',
        name: 'Hợp đồng',
        source_text: 'Phi cấu trúc · Hợp đồng',
        columns: ['contract_no', 'signed_date', 'terms'],
        x: 36,
        y: 80,
      },
    ],
    // relationship.cardinality as A3 names it; the collateral link waits for review (BR-100).
    relationships: [
      { from: 'customer', to: 'loan', cardinality: 'one_to_many', pending: false },
      { from: 'product', to: 'loan', cardinality: 'many_to_one', pending: false },
      { from: 'branch', to: 'loan', cardinality: 'many_to_one', pending: false },
      { from: 'collateral', to: 'loan', cardinality: 'many_to_one', pending: true },
      { from: 'contract', to: 'loan', cardinality: 'one_to_one', pending: false },
    ],
  };
}

const dimension = (
  id: string,
  code: string,
  name: string,
  expression: string,
  isTime: boolean,
) => ({
  id,
  code,
  name,
  expression,
  is_time: isTime,
  in_use: false,
  removable: true,
  parent_dimension_id: null,
});

function entityFixture(key: string): EntityDetail | null {
  const node = modelFixture().entities.find((e) => e.key === key);
  if (!node) return null;
  if (key !== 'loan')
    return {
      key,
      name: node.name,
      description: `${node.name} trong mô hình Ngân hàng bán lẻ.`,
      facts: [
        { label: 'Khoá', value: node.columns[0] },
        { label: 'Thuộc tính', value: String(node.columns.length) },
      ],
      sources: [{ label: node.source_text, role: 'Chính', tone: 'success' }],
      synonyms: [],
      metrics: [],
      more_metrics: 0,
      dimensions: [],
      measures: [],
      relationships: [],
    };
  return {
    key,
    name: 'Khoản vay',
    description: 'Một khoản cấp tín dụng cho một khách hàng theo một hợp đồng; theo dõi theo ngày.',
    facts: [
      { label: 'Khoá', value: 'loan_id (Core) ≡ contract_no (Hợp đồng) qua bảng liên kết' },
      { label: 'Hạt', value: '1 khoản vay × 1 ngày' },
      { label: 'Thuộc tính', value: '24 · 3 che theo chính sách' },
    ],
    sources: [
      { label: 'Core banking · ld_loans', role: 'Chính', tone: 'success' },
      { label: 'DWH · fact_loan_balance_daily', role: 'Báo cáo', tone: 'neutral' },
      { label: 'Hồ sơ tín dụng → credit_file_extracted', role: 'Trích xuất', tone: 'info' },
    ],
    synonyms: ['khoản vay', 'khoản tín dụng', 'món vay', 'hợp đồng tín dụng', 'loan'],
    metrics: ['NPL_RATIO v4', 'LOAN_BALANCE v2', 'COST_OF_RISK v1'],
    more_metrics: 11,
    dimensions: [
      dimension('dim-debt-group', 'debt_group', 'Nhóm nợ', 'ld_loans.debt_group', false),
      dimension('dim-region', 'region', 'Vùng', 'ld_loans.region', false),
      dimension('dim-as-of', 'as_of_date', 'Ngày số liệu', 'ld_loans.as_of_date', true),
    ],
    measures: [
      {
        id: 'ms-balance',
        code: 'balance',
        name: 'Dư nợ',
        expression: 'SUM(ld_loans.balance)',
        aggregation: 'sum',
        additivity: 'semi',
        unit: 'VND',
        in_use: true,
        removable: false,
        used_by: ['metric LOAN_BALANCE v2 (certified)', 'metric NPL_RATIO v4 (certified)'],
      },
      {
        id: 'ms-overdue',
        code: 'overdue_days',
        name: 'Số ngày quá hạn',
        expression: 'MAX(ld_loans.overdue_days)',
        aggregation: 'max',
        additivity: 'none',
        unit: 'ngày',
        in_use: false,
        removable: true,
      },
    ],
    relationships: [],
  };
}

function glossaryFixture(): GlossaryEntry[] {
  const term = (
    t: Partial<GlossaryEntry> &
      Pick<GlossaryEntry, 'id' | 'term' | 'maps_to' | 'synonyms' | 'data_space_text'>,
  ): GlossaryEntry => ({
    status: 'certified',
    meanings: [],
    ambiguity_rule: null,
    owner_name: 'Trần Quốc An',
    usage_text: '',
    ...t,
  });
  return [
    term({
      id: 't-npl',
      term: 'Nợ xấu',
      maps_to: 'NPL_RATIO v4',
      synonyms: 'NPL, nợ nhóm 3–5, tỷ lệ nợ xấu',
      data_space_text: 'Rủi ro tín dụng',
      usage_text: '1.204 câu hỏi · 0 lần người sửa',
    }),
    term({
      id: 't-npl-early',
      term: 'Nợ xấu (cảnh báo sớm)',
      maps_to: 'NPL_INTERNAL',
      synonyms: 'nợ nhóm 2–5, nợ có vấn đề',
      data_space_text: 'Rủi ro · Giám sát',
    }),
    term({
      id: 't-retail',
      term: 'Bán lẻ',
      maps_to: 'segment = retail',
      synonyms: 'khách hàng cá nhân, KHCN',
      data_space_text: 'Mọi Data Space',
    }),
    term({
      id: 't-north',
      term: 'Miền Bắc',
      maps_to: 'region ∈ 4 vùng',
      synonyms: 'phía Bắc, ngoài Bắc',
      data_space_text: 'Mọi Data Space',
      status: 'ambiguous',
      meanings: [
        {
          label: 'Theo địa lý',
          expression: 'region ∈ {ĐB sông Hồng, DH Bắc Bộ, Tây Bắc, Đông Bắc}',
          default: true,
        },
        {
          label: 'Theo tổ chức',
          expression: 'Khối miền Bắc (bao gồm Thanh Hoá, Nghệ An)',
          default: false,
        },
      ],
      ambiguity_rule:
        'Dùng mặc định và ghi rõ trong câu trả lời; nếu Data Space là Mạng lưới → hỏi người',
      usage_text: '212 câu hỏi · 3 lần người sửa',
    }),
    term({
      id: 't-period',
      term: 'Kỳ chốt',
      maps_to: 'dim_date.is_period_close',
      synonyms: 'cuối kỳ, ngày khoá sổ',
      data_space_text: 'Mọi Data Space',
    }),
    term({
      id: 't-balance',
      term: 'Dư nợ',
      maps_to: 'LOAN_BALANCE v2',
      synonyms: 'số dư cho vay, outstanding',
      data_space_text: 'Rủi ro, Tài chính',
    }),
    term({
      id: 't-revenue',
      term: 'Doanh thu',
      maps_to: 'NET_REVENUE v4',
      synonyms: 'doanh số, revenue',
      data_space_text: 'Kinh doanh bán lẻ',
    }),
  ];
}

function unknownFixture(): UnknownPhrase[] {
  return [
    {
      id: 'u-overdue',
      phrase: 'tỷ lệ nợ quá hạn 30+',
      count: 14,
      suggestion: 'Đề xuất: OVERDUE_30_RATIO (chưa có) → tạo chỉ số',
      draft: { term: 'Tỷ lệ nợ quá hạn 30+', definition: 'OVERDUE_30_RATIO' },
    },
    {
      id: 'u-vip',
      phrase: 'khách VIP',
      count: 9,
      suggestion: 'Đề xuất: segment = priority · cần chủ sở hữu xác nhận',
      draft: { term: 'Khách VIP', definition: 'segment = priority' },
    },
    {
      id: 'u-net',
      phrase: 'dư nợ thuần',
      count: 5,
      suggestion: 'Đề xuất: đồng nghĩa với LOAN_BALANCE trừ dự phòng',
      draft: { term: 'Dư nợ thuần', definition: 'LOAN_BALANCE − dự phòng' },
    },
  ];
}

function evalFixture(): ContextEval {
  return {
    id: 'eval-credit-risk',
    data_space_name: 'Rủi ro tín dụng',
    kpis: [
      {
        label: 'Bộ câu hỏi chuẩn',
        value: '120 câu',
        note: '34 câu từ hội thoại thật',
        tone: 'neutral',
      },
      {
        label: 'Trả lời đúng',
        value: '108 / 120',
        note: '▲ 3 câu so với lần trước',
        tone: 'success',
      },
      { label: 'Trả lời sai', value: '9', note: '6 do thuật ngữ mơ hồ', tone: 'error' },
      {
        label: 'Từ chối đúng',
        value: '3',
        note: 'thiếu quyền hoặc thiếu dữ liệu',
        tone: 'neutral',
      },
    ],
    runs: [
      {
        id: 'er-58',
        label: '#58 · hôm nay',
        change: 'NPL_RATIO v5 (bản nháp)',
        correct: 108,
        total: 120,
        rate: '90,0%',
        delta: 3,
        result: 'published',
      },
      {
        id: 'er-57',
        label: '#57 · 05/10',
        change: 'Thuật ngữ “khách hàng mới” = mở tài khoản 90 ngày',
        correct: 105,
        total: 120,
        rate: '87,5%',
        delta: 2,
        result: 'released',
      },
      {
        id: 'er-56',
        label: '#56 · 02/10',
        change: 'Ánh xạ dim_branch → vùng mới',
        correct: 101,
        total: 120,
        rate: '84,2%',
        delta: -2,
        result: 'blocked',
      },
    ],
    latest_run_label: '#58',
    misses: [
      {
        id: 'miss-1',
        question: 'Nợ xấu miền Bắc quý 3?',
        expected: 'Theo khối Miền Bắc',
        understood: 'Theo địa lý 25 tỉnh',
        cause: 'Thuật ngữ mơ hồ',
      },
      {
        id: 'miss-2',
        question: 'Khách hàng mới tháng 9 vay bao nhiêu?',
        expected: 'Mở TK trong 90 ngày',
        understood: 'Mở TK trong tháng 9',
        cause: 'Thiếu ví dụ',
      },
      {
        id: 'miss-3',
        question: 'Dư nợ thẻ tín dụng hôm qua?',
        expected: 'Từ chối: nguồn thiếu 6 ngày',
        understood: 'Trả số của 6 ngày trước',
        cause: 'Thiếu kiểm tra độ mới',
      },
    ],
  };
}

const DS = 'ds-rui-ro-tin-dung';
const datasetId = (key: string) => `dataset-${key}`;
const entityOf = (dataset: string) => dataset.replace('dataset-', '');

type DeclaredRelationship = Pick<
  components['schemas']['EntityRelationship'],
  'id' | 'from_dataset_id' | 'from_columns' | 'to_dataset_id' | 'to_columns' | 'cardinality'
>;

const CARDINALITIES = ['one_to_one', 'many_to_one', 'one_to_many'];

/** Pending entity links of the Data Space; `:decide` settles one once, as the route does. */
const entityLinks = () =>
  ['KH-0042', 'KH-0107'].map((source_key, i) => ({
    id: `link-${i + 1}`,
    canonical_key: `CUST-${source_key.slice(3)}`,
    created_at: AT,
    data_space_id: DS,
    decided_by: null,
    entity_type: 'customer',
    match_score: 0.91 - i * 0.1,
    method: 'fuzzy',
    // The second link has no reference entity yet: only a rejection can be decided.
    reference_entity_id: i === 0 ? 'ref-cust-0042' : null,
    source_id: 'src-core',
    source_key,
    status: 'pending',
    updated_at: AT,
  }));

/* One EntityView per node, each with the relationships its primary table takes part in. */
function entityPageWire(declared: DeclaredRelationship[] = []): EntityPageWire {
  const model = modelFixture();
  return {
    items: model.entities.map(
      (node): EntityViewWire => ({
        id: `entity-${node.key}`,
        key: node.key,
        name: node.name,
        description: null,
        key_columns: node.columns.slice(0, 1),
        status: 'active',
        data_space_id: DS,
        primary_dataset: { id: datasetId(node.key), name: node.source_text },
        relationships: [
          ...model.relationships
            .filter((r) => r.from === node.key || r.to === node.key)
            .map((r) => ({
              id: `rel-${r.from}-${r.to}`,
              from_dataset_id: datasetId(r.from),
              from_columns: [`${r.from}_id`],
              from_entity: r.from,
              to_dataset_id: datasetId(r.to),
              to_columns: [`${r.from}_id`],
              to_entity: r.to,
              cardinality: r.cardinality,
              origin: r.pending ? 'inferred' : 'declared',
              status: r.pending ? 'pending_review' : 'active',
            })),
          ...declared
            .filter(
              (r) =>
                r.from_dataset_id === datasetId(node.key) ||
                r.to_dataset_id === datasetId(node.key),
            )
            .map((r) => ({
              ...r,
              from_entity: entityOf(r.from_dataset_id),
              to_entity: entityOf(r.to_dataset_id),
              origin: 'declared',
              status: 'pending_review',
            })),
        ],
        created_at: AT,
        updated_at: AT,
        display: { x: node.x, y: node.y, columns: node.columns },
      }),
    ),
    next_page_token: '',
    display: { title: model.title, focus: model.focus },
  };
}

const entityDetailWire = (detail: EntityDetail): EntityDetailWire => ({
  id: `entity-${detail.key}`,
  key: detail.key,
  name: detail.name,
  description: detail.description,
  key_columns: modelFixture()
    .entities.filter((e) => e.key === detail.key)
    .map((e) => e.columns[0]),
  status: 'active',
  data_space_id: DS,
  primary_dataset: { id: datasetId(detail.key), name: detail.sources[0]?.label ?? detail.key },
  relationships: [],
  dimensions: detail.dimensions,
  measures: detail.measures,
  metrics: [],
  created_at: AT,
  updated_at: AT,
  display: detail,
});

const evalRowWire = (e: ContextEval): EvalSetRowWire => ({
  id: e.id,
  name: e.data_space_name,
  subject_type: 'context',
  subject_id: null,
  data_space_id: DS,
  item_count: 120,
  min_items: 100,
  pass_threshold: 0.9,
  status: 'active',
  created_at: AT,
  updated_at: AT,
});

const evalDetailWire = (e: ContextEval): EvalSetWire => ({ ...evalRowWire(e), display: e });

/** GET /v1/datasets/{id} of an entity's primary table: its columns, for the relationship pickers. */
export function createEntityDatasetHandlers() {
  return [
    http.get('*/v1/datasets/:id', ({ params }) => {
      const node = modelFixture().entities.find((e) => datasetId(e.key) === params.id);
      if (!node) return undefined;
      return HttpResponse.json({
        id: params.id,
        schema_name: 'core',
        table_name: node.key,
        source_id: null,
        columns: node.columns.map((name, ordinal) => ({
          id: `column-${node.key}-${name}`,
          name,
          data_type: 'text',
          dataset_version: 1,
          description: null,
          description_status: 'none',
          display_name: null,
          is_key: ordinal === 0,
          is_nullable: true,
          normalized_type: 'string',
          ordinal,
          pii_confirmed: true,
          pii_label: null,
          unit: null,
        })),
      });
    }),
  ];
}

type EntityChange = Partial<EntityViewWire>;
const ENTITY_CODE = /^[A-Za-z][A-Za-z0-9_]{1,63}$/;
const pendingOf = (
  action: 'create' | 'update' | 'retire' | 'parts',
  fields: Record<string, unknown> = {},
): EntityViewWire['pending_change'] => ({ action, fields, requested_at: AT });

/*
 * The entity writes as the api answers them: a new entity is a draft waiting for review; a draft
 * is edited in place (200), an active one keeps its row and waits (202); one change at a time;
 * table and key are locked while something uses the entity (the loan, with its dimensions).
 */
function createEntityWriteHandlers(declared: () => DeclaredRelationship[]) {
  const created: EntityViewWire[] = [];
  const changes = new Map<string, EntityChange>();
  const parts = new Map<string, Pick<EntityDetailWire, 'dimensions' | 'measures'>>();
  const rows = () => [...entityPageWire(declared()).items, ...created];
  const current = (key: string) => {
    const row = rows().find((r) => r.key === key);
    return row ? { ...row, ...changes.get(key) } : undefined;
  };
  const change = (key: string, next: EntityChange) =>
    changes.set(key, { ...changes.get(key), ...next, updated_at: new Date().toISOString() });
  const inUse = (key: string) => key === 'loan';
  const view = (key: string, status = 200) =>
    HttpResponse.json(current(key), {
      status,
      headers: { ETag: `W/"${current(key)?.updated_at}"` },
    });
  const entityDetail = (key: string): EntityDetailWire | undefined => {
    const fixture = entityFixture(key);
    const row = current(key);
    if (!row) return undefined;
    const base = fixture
      ? entityDetailWire(fixture)
      : { ...row, dimensions: [], measures: [], metrics: [] };
    return { ...base, ...changes.get(key), ...parts.get(key) };
  };
  return {
    list: () => ({ ...entityPageWire(declared()), items: rows().map((r) => current(r.key)) }),
    detail: entityDetail,
    handlers: [
      http.post('*/v1/entities', async ({ request }) => {
        const body = (await request.json()) as components['schemas']['EntityCreate'];
        if (!ENTITY_CODE.test(body.code ?? '') || !body.name?.trim() || !body.key_columns?.length)
          return problem(422, 'validation_failed', 'code, name and key_columns are required.');
        if (rows().some((r) => r.key === body.code))
          return problem(409, 'conflict', 'The code is taken.');
        const table = datasetsFixture().find((d) => d.id === body.primary_dataset_id);
        created.push({
          id: `entity-${body.code}`,
          key: body.code,
          name: body.name.trim(),
          description: body.description ?? null,
          key_columns: body.key_columns,
          status: 'draft',
          data_space_id: DS,
          primary_dataset: {
            id: body.primary_dataset_id,
            name: table?.display_name ?? body.primary_dataset_id,
          },
          relationships: [],
          pending_change: pendingOf('create'),
          check_result: null,
          created_at: AT,
          updated_at: AT,
        });
        return view(body.code, 201);
      }),
      http.patch('*/v1/entities/:key', async ({ params, request }) => {
        const key = String(params.key);
        const row = current(key);
        if (!row) return problem(404, 'not_found', 'Entity not found.');
        if (!request.headers.get('If-Match'))
          return problem(428, 'precondition_required', 'Cần If-Match.');
        if (row.pending_change)
          return problem(409, 'pending_change', 'A change of this entity waits for review.');
        const patch = (await request.json()) as components['schemas']['EntityPatch'];
        if (row.status === 'draft') {
          change(key, {
            ...(patch.name ? { name: patch.name } : {}),
            ...('description' in patch ? { description: patch.description ?? null } : {}),
            ...(patch.key_columns ? { key_columns: patch.key_columns } : {}),
            pending_change: pendingOf('create'),
          });
          return view(key);
        }
        if (inUse(key) && (patch.primary_dataset_id || patch.key_columns))
          return problem(409, 'in_use', 'The entity is in use; declare a new entity instead.');
        change(key, { pending_change: pendingOf('update', patch) });
        return view(key, 202);
      }),
      http.post('*/v1/entities/:key/parts', async ({ params, request }) => {
        const key = String(params.key);
        const row = current(key);
        const detail = row && entityDetail(key);
        if (!row || !detail) return problem(404, 'not_found', 'Entity not found.');
        if (!request.headers.get('If-Match'))
          return problem(428, 'precondition_required', 'Cần If-Match.');
        if (row.pending_change)
          return problem(409, 'pending_change', 'A change of this entity waits for review.');
        const body = (await request.json()) as Partial<PartOps>;
        const ops = { dimensions: body.dimensions ?? [], measures: body.measures ?? [] };
        const codes = [...ops.dimensions, ...ops.measures].map((op) => op.code);
        if (codes.length === 0 || new Set(codes).size !== codes.length)
          return problem(422, 'validation_failed', 'At least one op, at most one per code.');
        const open = { dimensions: ['name'], measures: ['name', 'unit'] };
        for (const kind of ['dimensions', 'measures'] as const)
          for (const op of ops[kind]) {
            const part = (detail[kind] ?? []).find((p) => p.code === op.code);
            const fields = Object.keys(op).filter((k) => !['op', 'code', 'before'].includes(k));
            if (op.op === 'update' && part?.in_use && fields.some((k) => !open[kind].includes(k)))
              return problem(409, 'in_use', `${op.code} is used by a certified metric.`);
            if (op.op === 'remove' && part && !part.removable)
              return problem(409, 'in_use', `${op.code} is in use.`);
          }
        if (row.status !== 'draft') {
          change(key, { pending_change: pendingOf('parts', ops) });
          return HttpResponse.json(entityDetail(key), { status: 202 });
        }
        const apply = <T extends { code: string }>(rows: T[], kindOps: PartOps[keyof PartOps]) =>
          kindOps.reduce<T[]>((all, { op, code, before: _before, ...values }) => {
            if (op === 'remove') return all.filter((p) => p.code !== code);
            if (op === 'update') return all.map((p) => (p.code === code ? { ...p, ...values } : p));
            const fresh = { id: `part-${code}`, code, in_use: false, removable: true, used_by: [] };
            return [...all, { parent_dimension_id: null, ...fresh, ...values } as unknown as T];
          }, rows);
        parts.set(key, {
          dimensions: apply(detail.dimensions ?? [], ops.dimensions),
          measures: apply(detail.measures ?? [], ops.measures),
        });
        change(key, {});
        return HttpResponse.json(entityDetail(key));
      }),
      http.post('*/v1/entities/:action', async ({ params, request }) => {
        const [key, verb] = String(params.action).split(':');
        const row = current(key);
        if (!row) return problem(404, 'not_found', 'Entity not found.');
        if (verb === 'submit') {
          if (row.status !== 'draft' || row.pending_change)
            return problem(409, 'invalid_state', 'Only a draft that waits for nothing is sent.');
          change(key, { pending_change: pendingOf('create') });
          return view(key, 202);
        }
        if (verb !== 'retire') return problem(404, 'not_found', 'Unknown action.');
        const { reason } = (await request.json()) as { reason?: string };
        if (!reason?.trim()) return problem(422, 'validation_failed', 'reason is required.');
        if (row.status === 'retired') return problem(409, 'invalid_state', 'Already retired.');
        if (row.pending_change)
          return problem(409, 'pending_change', 'A change of this entity waits for review.');
        if (row.status === 'draft') {
          change(key, { status: 'retired' });
          return view(key);
        }
        if (inUse(key)) return problem(409, 'in_use', 'The entity is in use.');
        change(key, { pending_change: pendingOf('retire', { reason: reason.trim() }) });
        return view(key, 202);
      }),
    ],
  };
}

type DataElementWire = components['schemas']['DataElementView'];

function dataElementFixture(): DataElementWire[] {
  const base = {
    data_space_id: DS,
    description: null,
    unit: null,
    decimals: null,
    format: null,
    min_value: null,
    max_value: null,
    min_length: null,
    max_length: null,
    validation_pattern: null,
    allowed_values: [] as string[],
    example_value: null,
    status: 'active',
    created_at: AT,
    updated_at: AT,
  };
  return [
    {
      ...base,
      id: 'de-tien-vnd',
      code: 'TIEN_VND',
      name: 'Số tiền (VND)',
      base_type: 'decimal',
      unit: 'đồng',
      decimals: 0,
      min_value: '0',
      example_value: '1000000',
    },
    {
      ...base,
      id: 'de-ty-le',
      code: 'TY_LE_PHAN_TRAM',
      name: 'Tỷ lệ (%)',
      base_type: 'decimal',
      unit: '%',
      decimals: 2,
      min_value: '0',
      max_value: '100',
    },
  ];
}

export function createSemanticLayerHandlers() {
  let glossary = glossaryFixture();
  let unknown = unknownFixture();
  let dataElements = dataElementFixture();
  let declared: DeclaredRelationship[] = [];
  let links = entityLinks();
  const entities = createEntityWriteHandlers(() => declared);
  return [
    http.get('*/v1/entities', () => HttpResponse.json(entities.list())),
    ...entities.handlers,
    // POST /v1/relationships (steward): both tables in the space, paired columns; pending_review.
    http.post('*/v1/relationships', async ({ request }) => {
      const body = (await request.json()) as Omit<DeclaredRelationship, 'id'>;
      const known = modelFixture().entities.map((e) => datasetId(e.key));
      if (![body.from_dataset_id, body.to_dataset_id].every((id) => known.includes(id)))
        return problem(422, 'validation_failed', 'Both datasets must belong to this Data Space.');
      if (
        !body.from_columns?.length ||
        body.from_columns.length !== body.to_columns?.length ||
        !CARDINALITIES.includes(body.cardinality)
      )
        return problem(422, 'validation_failed', 'from_columns and to_columns pair up one to one');
      const created = { ...body, id: `rel-new-${declared.length + 1}` };
      declared = [...declared, created];
      return HttpResponse.json(
        {
          ...created,
          data_space_id: DS,
          origin: 'declared',
          status: 'pending_review',
          overlap_ratio: null,
          created_at: AT,
          updated_at: AT,
        },
        { status: 201 },
      );
    }),
    http.get('*/v1/entity-links', ({ request }) => {
      const status = new URL(request.url).searchParams.get('status') ?? 'pending';
      return page(links.filter((l) => l.status === status));
    }),
    http.post('*/v1/entity-links/:action', async ({ params, request }) => {
      const [id, verb] = String(params.action).split(':');
      const link = links.find((l) => l.id === id);
      if (!link || verb !== 'decide') return problem(404, 'not_found', 'Entity link not found.');
      if (link.status !== 'pending')
        return problem(409, 'invalid_state', `The link is already ${link.status}.`);
      const { status, reference_entity_id } = (await request.json()) as {
        status: 'confirmed' | 'rejected';
        reference_entity_id?: string | null;
      };
      if (status === 'confirmed' && !reference_entity_id)
        return problem(422, 'validation_failed', 'confirmed needs reference_entity_id (BR-169)');
      links = links.map((l) => (l.id === id ? { ...l, status, method: 'human' } : l));
      return HttpResponse.json(links.find((l) => l.id === id));
    }),
    http.get('*/v1/entities/:key', ({ params }) => {
      const detail = entities.detail(String(params.key));
      return detail
        ? HttpResponse.json(detail, { headers: { ETag: `W/"${detail.updated_at}"` } })
        : problem(404, 'not_found', 'Không có thực thể này.');
    }),
    http.get('*/v1/unmapped-phrases', () => page(unknown.map(unknownWire))),
    http.get('*/v1/terms', ({ request }) =>
      new URL(request.url).searchParams.get('view') === 'glossary'
        ? page(glossary.map(termWire))
        : undefined,
    ),
    http.post('*/v1/terms', async ({ request }) => {
      const body = (await request.json()) as { term: string; definition: string };
      if (!body.term?.trim() || !body.definition?.trim())
        return problem(422, 'validation_failed', 'Nhập thuật ngữ và nghĩa.');
      const created: GlossaryEntry = {
        id: `t-new-${glossary.length}`,
        term: body.term,
        maps_to: body.definition,
        synonyms: '',
        data_space_text: 'Rủi ro tín dụng',
        status: 'draft',
        meanings: [],
        ambiguity_rule: null,
        owner_name: 'Đỗ Hải Yến',
        usage_text: 'Chưa dùng',
      };
      glossary = [...glossary, created];
      unknown = unknown.filter((u) => u.draft.term !== body.term);
      return HttpResponse.json(termWire(created), { status: 201 });
    }),
    http.get('*/v1/data-elements', ({ request }) => {
      const status = new URL(request.url).searchParams.get('status');
      return page(dataElements.filter((d) => !status || d.status === status));
    }),
    http.post('*/v1/data-elements', async ({ request }) => {
      const body = (await request.json()) as Partial<DataElementWire> & { code: string };
      if (dataElements.some((d) => d.code === body.code && d.status !== 'retired'))
        return problem(409, 'conflict', 'Mã đã dùng.');
      const created: DataElementWire = {
        ...dataElementFixture()[0],
        ...body,
        id: `de-new-${dataElements.length}`,
        status: 'active',
      } as DataElementWire;
      dataElements = [...dataElements, created];
      return HttpResponse.json(created, { status: 201 });
    }),
    http.patch('*/v1/data-elements/:id', async ({ params, request }) => {
      const body = (await request.json()) as Partial<DataElementWire>;
      let updated: DataElementWire | undefined;
      dataElements = dataElements.map((d) =>
        d.id === params.id ? (updated = { ...d, ...body }) : d,
      );
      return updated ? HttpResponse.json(updated) : problem(404, 'not_found', 'Không có.');
    }),
    http.post('*/v1/data-elements/:rest', ({ params }) => {
      const id = String(params.rest).replace(/:retire$/, '');
      let retired: DataElementWire | undefined;
      dataElements = dataElements.map((d) =>
        d.id === id ? (retired = { ...d, status: 'retired' }) : d,
      );
      return retired ? HttpResponse.json(retired) : problem(404, 'not_found', 'Không có.');
    }),
    http.get('*/v1/eval-sets', () => page([evalRowWire(evalFixture())])),
    http.get('*/v1/eval-sets/:id', ({ params }) =>
      params.id === 'eval-credit-risk'
        ? HttpResponse.json(evalDetailWire(evalFixture()))
        : problem(404, 'not_found', 'Không có bộ đánh giá này.'),
    ),
    http.post('*/v1/eval-sets/:id/runs', () =>
      HttpResponse.json({ id: 'er-59', status: 'queued', poll_after_ms: 1000 }, { status: 202 }),
    ),
  ];
}

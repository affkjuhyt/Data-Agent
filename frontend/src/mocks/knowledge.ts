import { http, HttpResponse } from 'msw';
import type {
  FindingWire,
  KnowledgeFinding,
  KnowledgeLintRun,
  KnowledgePageSummary,
  LintRunWire,
  RenderedWire,
} from '../lib/v1/knowledge';
import { citedAnchors, hasHandwrittenNumber } from '../lib/v1/knowledge';
import type { components } from '../lib/v1/schema';

/* The knowledge pages of "P07 · Trang tri thức" (2405:14761). */
function pagesFixture(): KnowledgePageSummary[] {
  const page = (
    id: string,
    title: string,
    kind: KnowledgePageSummary['kind'],
    status: KnowledgePageSummary['status'],
    index_summary: string,
    latest_version = 1,
    certification_suspended = false,
  ): KnowledgePageSummary => ({
    id,
    title,
    kind,
    status,
    slug: id,
    certification_suspended,
    index_summary,
    latest_version,
    updated_at: '2026-10-08T10:00:00+07:00',
  });
  return [
    page('kp-bank-b', 'Ngân hàng B', 'entity', 'active', 'Hồ sơ, lãi suất và biểu phí.', 5),
    page(
      'kp-deposit-12m',
      'Lãi suất huy động 12 tháng bình quân',
      'metric',
      'active',
      'Bình quân các ngân hàng, cập nhật hằng tuần.',
    ),
    page('kp-bank-k', 'Ngân hàng K', 'entity', 'active', 'Hồ sơ và lãi suất.', 1, true),
    page('kp-sbv-rate', 'Lãi suất điều hành NHNN', 'source', 'active', 'Các mức lãi suất NHNN.'),
    page('kp-fees', 'Biểu phí dịch vụ ngân hàng', 'topic', 'stale', 'So sánh phí.'),
    page('kp-casa', 'Tỷ lệ CASA', 'metric', 'active', 'Tiền gửi không kỳ hạn trên tổng tiền gửi.'),
  ];
}

const BANK_B_BODY =
  '## Hồ sơ\n\nNgân hàng TMCP quy mô vừa, công bố biểu lãi suất hằng tuần.\n\n## Phí\n\n- {{claim:phi_chuyen_khoan}}.';

/** Ngân hàng B as the screen draws it: figures filled in the summary, which the api does not do yet. */
const BANK_B_DISPLAY: NonNullable<RenderedWire['display']> = {
  certified_by_name: 'Lê Thu Hà',
  summary: [
    {
      text: 'Ngân hàng B là ngân hàng TMCP quy mô vừa, công bố biểu lãi suất huy động trên website và tệp PDF hằng tuần. Lãi suất 12 tháng tại quầy tuần 41 là ',
    },
    { figure: '4,90%/năm', query_run_id: 'qr-8841', source_title: 'Dataset hợp nhất v42' },
    { text: ', cao hơn bình quân 29 ngân hàng ' },
    { figure: '0,05 điểm', query_run_id: 'qr-8842', source_title: 'Dataset hợp nhất v42' },
    { text: '; kỳ hạn 6 tháng là ' },
    { figure: '4,70%/năm', query_run_id: 'qr-8843', source_title: 'Dataset hợp nhất v42' },
    { text: '. Chuyển khoản liên ngân hàng trên kênh online miễn phí từ 01/09/2026.' },
  ],
  claims: [
    {
      text: 'Lãi suất 12 tháng tại quầy {lai_suat_12t}',
      source_title: 'Dataset hợp nhất v42',
      source_detail: 'Lãi suất huy động · tuần 41',
      valid_text: '07/10 – 13/10/2026',
      status: 'valid',
    },
    {
      text: 'Chuyển khoản liên ngân hàng online miễn phí',
      source_title: 'Biểu phí 07/10/2026',
      source_detail: 'PDF · trang 3',
      valid_text: 'Từ 01/09/2026',
      status: 'valid',
    },
    {
      text: 'Mã ngân hàng và tên miền chính thức',
      source_title: 'Danh mục thực thể chuẩn',
      source_detail: 'reference_entity',
      valid_text: 'Không thời hạn',
      status: 'valid',
    },
    {
      text: 'Sáp nhập công ty tài chính con',
      source_title: 'Tin công bố 12/03/2025',
      source_detail: 'nganhangb.vn',
      valid_text: '12/03 – 31/12/2025',
      status: 'expired',
    },
  ],
  policy: {
    data_spaces_text: 'Thị trường (nguồn ngoài), Sản phẩm',
    classification: 'Nội bộ',
    viewer_rule: 'Cần quyền trên mọi nguồn của trang',
  },
  links: [
    { direction: 'out', title: 'Lãi suất huy động 12 tháng bình quân', page_id: 'kp-deposit-12m' },
    { direction: 'out', title: 'Biểu phí dịch vụ ngân hàng', page_id: 'kp-fees' },
    { direction: 'in', title: 'Ngân hàng K (so sánh)', page_id: 'kp-bank-k' },
    { direction: 'in', title: 'Câu trả lời đã lưu: “So sánh lãi suất B với K”', page_id: null },
  ],
};

const LINT_RUN: KnowledgeLintRun = {
  id: 'kr-lint-1010',
  finished_at: '2026-10-10T01:30:00+07:00',
  page_count: 412,
  open_findings: 38,
  stale_pages: 17,
  skipped_source_pct: 61,
  duration_minutes: 11,
  limits_text: 'tối đa 30 phút, 50 yêu cầu chờ duyệt',
  schedule_text: 'lượt dùng mô hình chạy chủ nhật 02:00',
};

function findingsFixture(): KnowledgeFinding[] {
  const f = (
    id: string,
    severity: KnowledgeFinding['severity'],
    kind: KnowledgeFinding['kind'],
    subject_text: string,
    detail: string,
    extra: Partial<KnowledgeFinding> = {},
  ): KnowledgeFinding => ({
    id,
    severity,
    kind,
    subject_text,
    detail,
    status: 'open',
    evidence: [],
    suggestion: null,
    ...extra,
  });
  return [
    f(
      'kf-bank-k',
      'high',
      'decertified_source',
      'Ngân hàng K',
      'Dataset hợp nhất v41 bị thu hồi 09/10; trang tạm mất chứng nhận',
      { suggestion: 'Gợi ý: Biên soạn lại trang trên dataset v42 rồi gửi chứng nhận.' },
    ),
    f(
      'kf-bank-m',
      'high',
      'contradiction',
      'Lãi suất 12 tháng bình quân ↔ Ngân hàng M',
      'Website 5,10% và API 4,90% cùng tuần 41',
      {
        evidence: [
          {
            label: 'Trang “Lãi suất 12 tháng bình quân”',
            value: '5,10%/năm · website · 08:04 10/10',
          },
          { label: 'Trang “Ngân hàng M”', value: '4,90%/năm · API · 08:31 10/10' },
        ],
        suggestion: 'Gợi ý: Đề xuất sửa, sau khi xử lý xung đột nguồn ở mục Chờ bạn.',
      },
    ),
    f(
      'kf-bank-b',
      'medium',
      'expired_claim',
      'Ngân hàng B',
      '“Sáp nhập công ty tài chính con” hết hạn 31/12/2025',
    ),
    f(
      'kf-casa',
      'medium',
      'metric_without_page',
      'Tỷ lệ CASA',
      '34 câu hỏi trong 30 ngày, chưa có trang',
      {
        suggestion: 'Gợi ý: Tạo trang chỉ số từ định nghĩa đã chứng nhận.',
      },
    ),
    f(
      'kf-floating',
      'low',
      'undefined_term',
      '“lãi suất thả nổi”',
      'Xuất hiện ở 4 trang, chưa có trong từ điển',
    ),
    f(
      'kf-fees-2024',
      'low',
      'orphan',
      'Biểu phí 2024',
      'Không có liên kết đến, 90 ngày không ai đọc',
      {
        suggestion: 'Gợi ý: Gỡ trang; vẫn mở lại được từ trích dẫn cũ.',
      },
    ),
  ];
}

const DS = 'ds-thi-truong';
const AT = '2026-10-08T10:00:00+07:00';

type Schemas = components['schemas'];
type SourceView = NonNullable<Schemas['RenderedKnowledgePage']['sources']>[number];
type MockVersion = Schemas['KnowledgeVersionView'] & {
  sources: SourceView[];
  claims: NonNullable<Schemas['RenderedKnowledgePage']['claims']>;
};

const pageView = (
  p: KnowledgePageSummary,
  current: string | null,
): Schemas['KnowledgePageView'] => ({
  id: p.id,
  title: p.title,
  kind: p.kind,
  status: p.status,
  slug: p.slug,
  subject_kind: p.kind === 'source' ? 'dataset' : p.kind === 'entity' ? 'organization' : p.kind,
  subject_ref: null,
  index_summary: p.index_summary,
  tags: [],
  classification: 'internal',
  current_version_id: current,
  has_external_source: p.id === 'kp-bank-b',
  certification_suspended: p.certification_suspended,
  data_space_id: DS,
  owner_id: 'u-ha',
  latest_version_no: p.latest_version,
  last_read_at: null,
  read_count_30d: 0,
  pii_column_refs: [],
  policy_state: 'current',
  policy_computed_at: AT,
  required_data_space_ids: [DS],
  stale_reason: null,
  created_at: AT,
  updated_at: p.updated_at,
});

const runWire = (r: KnowledgeLintRun): LintRunWire => ({
  ...r,
  kind: 'lint',
  status: 'succeeded',
  trigger: 'schedule',
  trigger_event: null,
  data_space_id: DS,
  agent_run_id: null,
  cost: null,
  findings_count: r.open_findings,
  hitl_count: 0,
  page_limit: 50,
  pages_analyzed: r.page_count,
  pages_changed: 0,
  pages_deferred: 0,
  source_kind: null,
  source_ref: null,
  sources_seen: 100,
  sources_skipped_unchanged: r.skipped_source_pct,
  started_at: AT,
  created_at: AT,
});

/** The api's kind names for the two the screen calls differently. */
const API_KIND: Partial<Record<KnowledgeFinding['kind'], string>> = {
  orphan: 'orphan_page',
  decertified_source: 'source_decertified',
};

const findingWire = (f: KnowledgeFinding): FindingWire => ({
  ...f,
  kind: API_KIND[f.kind] ?? f.kind,
  detail: f.detail,
  data_space_id: DS,
  run_id: LINT_RUN.id,
  fingerprint: f.id,
  page_id: null,
  page_version_id: null,
  related_page_id: null,
  proposal_id: null,
  hitl_request_id: null,
  action: null,
  action_reason: null,
  resolved_at: null,
  resolved_by: null,
  suppressed_until: null,
  created_at: AT,
});

/* "Lưu câu trả lời thành tri thức" (2405:15399): the answers the dialog is opened on. */
const SAVED_ANSWERS: Record<string, string> = {
  'answer-npl-t9':
    'Nợ xấu bán lẻ T9 tăng 0,12 điểm so với T8, chủ yếu từ khoản vay tiêu dùng tín chấp ở vùng Đông Nam Bộ.',
  'answer-typed-number': 'Lãi suất huy động 12 tháng của Ngân hàng B là 4,9%.',
};

const answerWire = (id: string, text: string): components['schemas']['AnswerView'] => ({
  id,
  under_review: false,
  my_report_pending: false,
  text,
  kind: 'data',
  question_id: `q-${id}`,
  plan_id: `plan-${id}`,
  figures: [],
  citations: [],
  chart_spec: null,
  filed_vs_current: null,
  reconcile_badge: null,
  agent_name: 'Agent Hỏi đáp',
  latency_ms: 1200,
  lineage_hash: null,
  data_product_id: null,
  product_scope: 'not_applicable',
  forecast_job_id: null,
  number_check: {},
  created_at: '2026-10-09T09:12:00+07:00',
  trust_code: 'INSUFFICIENT',
  trust: {
    version: 1,
    path: null,
    trust_code: 'INSUFFICIENT',
    figures: {},
    blocks: [],
    stopped: null,
  },
});

const NPL_INDEX_ENTRY: components['schemas']['KnowledgeIndexEntry'] = {
  id: 'kp-npl',
  slug: 'no-xau-ban-le',
  title: 'Nợ xấu bán lẻ (chỉ số NPL_RATIO)',
  kind: 'metric',
  status: 'certified',
  subject_kind: 'metric',
  subject_ref: 'NPL_RATIO',
  index_summary: 'Định nghĩa và diễn biến nợ xấu bán lẻ.',
  classification: 'internal',
  has_external_source: false,
  certification_suspended: false,
  current_version_id: null,
  tags: [],
  updated_at: '2026-10-08T10:00:00+07:00',
};

const accepted = (id: string) =>
  HttpResponse.json({ id, status: 'queued', poll_after_ms: 1000 }, { status: 202 });

const problem = (status: number, code: string, detail: string) =>
  HttpResponse.json(
    { title: code, status, code, detail },
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  );

const source = (id: string, label: string, pii_column_refs: string[] = []): SourceView => ({
  id,
  source_kind: 'document_version',
  source_ref: id,
  source_label: label,
  dataset_version_id: null,
  external: false,
  content_sha256: '0'.repeat(64),
  data_space_id: DS,
  classification: 'internal',
  pii_column_refs,
});

const versionView = ({ sources: _s, claims: _c, ...version }: MockVersion) => version;

const version = (
  page_id: string,
  n: number,
  fields: Partial<MockVersion> & Pick<MockVersion, 'status' | 'body' | 'sources'>,
): MockVersion => ({
  id: `kpv-${page_id}-${n}`,
  page_id,
  version: n,
  summary: '',
  body_sha256: '0'.repeat(64),
  change_note: null,
  change_size: 'minor',
  origin: 'ingest',
  certified_at: fields.status === 'certified' ? AT : null,
  certified_by: null,
  reviewed_at: null,
  reviewed_by: null,
  parent_version_id: null,
  proposal_id: null,
  agent_run_id: null,
  knowledge_run_id: null,
  source_answer_id: null,
  created_at: AT,
  claims: [],
  ...fields,
});

const BANK_B_NOTES: Record<number, string> = { 5: 'Biểu phí tháng 10', 4: 'Lãi suất tuần 40' };

/**
 * Every page's versions, oldest first. Ngân hàng B has five, the last served; Tỷ lệ CASA has one
 * the owner accepted, waiting for a third person to certify it; the others one served version.
 */
function versionsFixture(pages: KnowledgePageSummary[]): Record<string, MockVersion[]> {
  const fee = source('src-bieu-phi', 'Biểu phí 07/10/2026', ['ws.khach_hang.so_cccd']);
  const bankB = [1, 2, 3, 4, 5].map((n) =>
    version('kp-bank-b', n, {
      status: n === 5 ? 'certified' : 'superseded',
      change_note: BANK_B_NOTES[n] ?? null,
      created_at: new Date(2026, 9, 8 - (5 - n) * 7).toISOString(),
      body: n === 5 ? BANK_B_BODY : `Bản ${n}.`,
      sources: [fee],
      claims:
        n === 5
          ? [
              {
                id: 'kc-fee',
                anchor: 'phi_chuyen_khoan',
                statement: 'Chuyển khoản liên ngân hàng online miễn phí',
                subject_key: null,
                attribute: null,
                period: null,
                source_link_id: fee.id,
                valid_from: '2026-09-01',
                valid_to: null,
                figure_condition: null,
              },
            ]
          : [],
    }),
  );
  return Object.fromEntries(
    pages.map((p) => [
      p.id,
      p.id === 'kp-bank-b'
        ? bankB
        : [
            version(p.id, 1, {
              status: p.id === 'kp-casa' ? 'reviewed' : 'certified',
              body: `Trang ${p.title} đang được biên soạn.`,
              sources: [source(`src-${p.id}`, `Nguồn của ${p.title}`)],
            }),
          ],
    ]),
  );
}

export function createKnowledgeHandlers() {
  const pages = pagesFixture();
  const versions = versionsFixture(pages);
  const current: Record<string, string | null> = Object.fromEntries(
    pages.map((p) => [
      p.id,
      versions[p.id].find((v) => v.status === 'certified' || v.status === 'reviewed')?.id ?? null,
    ]),
  );
  let findings = findingsFixture();
  const rendered = (page: KnowledgePageSummary, shown: MockVersion | undefined) => ({
    page: pageView(page, current[page.id]),
    version: shown ? versionView(shown) : null,
    sources: shown?.sources ?? [],
    claims: shown?.claims ?? [],
    figures: [],
    links: [],
    labels: [],
    render: 'template',
    as_of: AT,
    diff: null,
    parent_body: null,
  });
  return [
    // AnswerView of the two answers the save dialog is opened on; other ids fall through.
    http.get('*/v1/answers/:id', ({ params }) => {
      const text = SAVED_ANSWERS[String(params.id)];
      return text ? HttpResponse.json(answerWire(String(params.id), text)) : undefined;
    }),
    // The index ranks NPL_RATIO's page first for an answer about bad debt, and finds no other.
    http.get('*/v1/knowledge/index', ({ request }) => {
      const q = (new URL(request.url).searchParams.get('q') ?? '').toLowerCase();
      return HttpResponse.json({
        items: q.includes('nợ xấu') ? [NPL_INDEX_ENTRY] : [],
        next_page_token: '',
      });
    }),
    http.post('*/v1/knowledge-pages\\:from-answer', async ({ request }) => {
      const body = (await request.json()) as { answer_id: string; target_page_id?: string };
      // An answer with a hand-typed figure cannot be saved (BR-167).
      if (body.answer_id === 'answer-typed-number')
        return problem(
          422,
          'business_rule_violated',
          'Câu trả lời có số không gắn với lượt truy vấn nên không lưu được (BR-167).',
        );
      // Ngân hàng B's page is the Thị trường Data Space's: not the caller's to write, so a new
      // page of their own Data Space is proposed instead (UC-07-12 E2).
      const refused = body.target_page_id === 'kp-bank-b';
      return HttpResponse.json(
        {
          id: 'kr-saveback-' + Date.now(),
          status: 'completed',
          poll_after_ms: 1000,
          page_id: refused ? 'kp-saveback-new' : (body.target_page_id ?? 'kp-saveback-new'),
          version_id: 'kpv-saveback-' + Date.now(),
          new_page: refused || !body.target_page_id,
          target_refused: refused,
          readers_losing_access: 0,
        },
        { status: 202 },
      );
    }),
    http.get('*/v1/knowledge-runs', () =>
      HttpResponse.json({ items: [runWire(LINT_RUN)], next_page_token: '' }),
    ),
    http.get('*/v1/knowledge-findings', () =>
      HttpResponse.json({
        items: findings.filter((x) => x.status === 'open').map(findingWire),
        next_page_token: '',
      }),
    ),
    http.post('*/v1/knowledge-findings/:action', async ({ params, request }) => {
      const [id] = String(params.action).split(':');
      const finding = findings.find((x) => x.id === id);
      if (!finding) return problem(404, 'not_found', 'Không tìm thấy phát hiện.');
      if (finding.status !== 'open') return problem(409, 'conflict', 'Phát hiện đã được xử lý.');
      const body = (await request.json()) as {
        action: string;
        reason?: string;
        assignee_id?: string;
      };
      if (body.action === 'dismiss' && !body.reason?.trim())
        return problem(422, 'validation_failed', 'Bỏ qua cần ghi lý do (BR-166).');
      if (body.action === 'reassign' && !body.assignee_id)
        return problem(422, 'validation_failed', 'Chọn người nhận.');
      const done: KnowledgeFinding = {
        ...finding,
        status: body.action === 'dismiss' ? 'dismissed' : 'resolved',
      };
      findings = findings.map((x) => (x.id === id ? done : x));
      return HttpResponse.json(findingWire(done));
    }),
    http.get('*/v1/knowledge-pages', () =>
      HttpResponse.json({
        items: pages.map((p) => pageView(p, current[p.id])),
        next_page_token: '',
      }),
    ),
    // Oldest first and two to a page, as the api's keyset pages them, so readers follow the token.
    http.get('*/v1/knowledge-pages/:id/versions', ({ params, request }) => {
      const from = Number(new URL(request.url).searchParams.get('page_token') ?? 0);
      const all = versions[String(params.id)] ?? [];
      return HttpResponse.json({
        items: all.slice(from, from + 2).map(versionView),
        next_page_token: from + 2 < all.length ? String(from + 2) : '',
      });
    }),
    http.get('*/v1/knowledge-pages/:id', ({ params }) => {
      const page = pages.find((p) => p.id === params.id);
      if (!page) return problem(404, 'not_found', 'Không có trang hoặc bạn thiếu quyền.');
      const served = versions[page.id].find((v) => v.id === current[page.id]);
      return HttpResponse.json({
        ...rendered(page, served),
        ...(page.id === 'kp-bank-b' && { display: BANK_B_DISPLAY }),
      });
    }),
    http.get('*/v1/knowledge-page-versions/:id', ({ params }) => {
      const version = Object.values(versions)
        .flat()
        .find((v) => v.id === params.id);
      if (!version) return problem(404, 'not_found', 'Không có phiên bản này.');
      return HttpResponse.json(rendered(pages.find((p) => p.id === version.page_id)!, version));
    }),
    http.post('*/v1/knowledge-pages', async ({ request }) => {
      const body = (await request.json()) as Schemas['KnowledgePageCreate'];
      if (pages.some((p) => p.slug === body.slug))
        return problem(409, 'conflict', `Đã có trang ${body.slug}.`);
      const page: KnowledgePageSummary = {
        id: body.slug,
        slug: body.slug,
        certification_suspended: false,
        title: body.title,
        kind: body.kind as KnowledgePageSummary['kind'],
        status: 'draft',
        index_summary: body.index_summary ?? '',
        latest_version: 0,
        updated_at: new Date().toISOString(),
      };
      pages.push(page);
      versions[page.id] = [];
      current[page.id] = null;
      return HttpResponse.json(pageView(page, null), { status: 201 });
    }),
    http.post('*/v1/knowledge-pages/:id/versions', async ({ params, request }) => {
      const page = pages.find((p) => p.id === params.id);
      if (!page) return problem(404, 'not_found', 'Không có trang này.');
      if (page.status === 'retired')
        return problem(409, 'invalid_state', 'Trang đã ngừng không nhận phiên bản mới.');
      const body = (await request.json()) as Schemas['KnowledgeVersionCreate'];
      if (body.sources.length === 0)
        return problem(422, 'validation_failed', 'Một phiên bản cần ít nhất một nguồn.');
      if (
        body.sources.some((src) => src.content_sha256 && !/^[0-9a-f]{64}$/.test(src.content_sha256))
      )
        return problem(422, 'validation_failed', 'content_sha256 is not a SHA-256.');
      // The api's rules: one open (draft or waiting) version per page; no hand-written number.
      if (versions[page.id].some((v) => v.status === 'draft' || v.status === 'pending_review'))
        return problem(409, 'conflict', 'Trang đang có một phiên bản nháp hoặc chờ duyệt.');
      if (
        [body.body, body.summary ?? '', ...body.claims.map((c) => c.statement)].some(
          hasHandwrittenNumber,
        )
      )
        return problem(422, 'business_rule_violated', 'Nội dung có số gõ tay (BR-162).');
      const keys = new Set(body.sources.map((src) => src.source_key));
      if (body.claims.some((c) => !keys.has(c.source_key)))
        return problem(422, 'validation_failed', 'source_key names no source.');
      const n = page.latest_version + 1;
      const ids = new Map(
        body.sources.map((src, i) => [src.source_key, `src-${page.id}-${n}-${i}`]),
      );
      const draft = version(page.id, n, {
        status: 'draft',
        body: body.body,
        summary: body.summary ?? '',
        change_note: body.change_note ?? null,
        change_size: body.change_size ?? 'minor',
        origin: 'manual',
        created_at: new Date().toISOString(),
        sources: body.sources.map((src) => ({
          ...source(ids.get(src.source_key)!, src.source_label, src.pii_column_refs),
          source_kind: src.source_kind,
          source_ref: src.source_ref,
          content_sha256: src.content_sha256 ?? '0'.repeat(64),
        })),
        claims: body.claims.map((c, i) => ({
          id: `kc-${page.id}-${n}-${i}`,
          anchor: c.anchor,
          statement: c.statement,
          subject_key: c.subject_key ?? null,
          attribute: c.attribute ?? null,
          period: c.period ?? null,
          source_link_id: ids.get(c.source_key) ?? '',
          valid_from: c.valid_from,
          valid_to: c.valid_to ?? null,
          figure_condition: null,
        })),
      });
      versions[page.id].push(draft);
      page.latest_version = n;
      return HttpResponse.json(versionView(draft), { status: 201 });
    }),
    http.post('*/v1/knowledge-pages/:action', async ({ params, request }) => {
      const [id, verb] = String(params.action).split(':');
      const page = pages.find((p) => p.id === id);
      if (verb !== 'retire' || !page) return problem(404, 'not_found', 'Không có trang này.');
      const { reason } = (await request.json()) as { reason?: string };
      if (!reason?.trim()) return problem(422, 'validation_failed', 'Ghi lý do ngừng trang.');
      if (page.status === 'retired') return problem(409, 'invalid_state', 'Trang đã ngừng.');
      page.status = 'retired';
      return HttpResponse.json(pageView(page, current[page.id]));
    }),
    http.post('*/v1/knowledge-page-versions/:action', ({ params }) => {
      const [id, verb] = String(params.action).split(':');
      const version = Object.values(versions)
        .flat()
        .find((v) => v.id === id);
      if (!version) return problem(404, 'not_found', 'Không có phiên bản này.');
      if (verb === 'submit') {
        if (version.status !== 'draft')
          return problem(409, 'invalid_state', 'Chỉ gửi duyệt được bản nháp.');
        if (version.claims.length === 0)
          return problem(
            422,
            'business_rule_violated',
            'Gửi duyệt cần ít nhất một khẳng định có nguồn (BR-161).',
          );
        const anchors = new Set(version.claims.map((c) => c.anchor));
        if (citedAnchors(version.body).some((anchor) => !anchors.has(anchor)))
          return problem(
            422,
            'business_rule_violated',
            'Thân trang trích khẳng định không có (BR-161).',
          );
        version.status = 'pending_review';
      } else if (verb === 'certify') {
        if (version.status !== 'reviewed')
          return problem(409, 'invalid_state', 'Chỉ chứng nhận được phiên bản đã duyệt.');
        // Reviewing already served it; certifying only signs it.
        version.status = 'certified';
        version.certified_at = new Date().toISOString();
      } else return problem(404, 'not_found', 'Không có thao tác này.');
      return HttpResponse.json(versionView(version));
    }),
    http.post('*/v1/knowledge-runs', async ({ request }) => {
      const body = (await request.json()) as { data_space_id?: string };
      if (!body.data_space_id) return problem(422, 'validation_failed', 'Thiếu data_space_id.');
      return accepted('kr-' + Date.now());
    }),
  ];
}

/**
 * Tài liệu as the api sends it: a document (DocumentDetail) for the collection page and the
 * viewer, its pages, the quality queue named by its documents, the screen's choices as A2's
 * resolutions, collections, and uploads one multipart request per file.
 */
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import {
  createCollection,
  decideValidityProposal,
  getDocumentPage,
  getDocumentCounts,
  getDocumentView,
  getSchema,
  getValidity,
  investigateDocument,
  listActivity,
  listChunks,
  listLibrary,
  listQualityIssues,
  askDocuments,
  resolveQualityIssue,
  setSupersession,
  testSchema,
  uploadDocuments,
  waitForSchemaTest,
} from './documents';
import { getDocument, listCollections } from './sources';

const at = '2026-10-12T08:00:00Z';
const doc = {
  id: 'd-1',
  collection_id: 'c-1',
  file_name: 'HD_0187.pdf',
  title: null,
  media: 'pdf',
  status: 'waiting_review',
  page_count: 12,
  progress: { chunks: 40, chunks_indexed: 0, pages_read: 12, pages_total: 12, pages_usable: 11 },
  blocking_quality_issues: 1,
  open_quality_issues: 2,
  effective_from: '2026-01-01',
  effective_to: null,
  error: null,
  created_at: at,
};
let bodies: unknown[] = [];
let uploads = 0;

const server = setupServer(
  http.get('*/v1/documents/:id', () => HttpResponse.json(doc)),
  http.get('*/v1/documents/:id/pages/:n', ({ params }) =>
    HttpResponse.json({
      document_id: 'd-1',
      page_no: Number(params.n),
      text: 'Điều 1',
      image_url: null,
    }),
  ),
  http.get('*/v1/collections', () =>
    HttpResponse.json({
      items: [
        {
          id: 'c-1',
          name: 'Hợp đồng tín dụng',
          media_kinds: ['pdf', 'image'],
          status: 'active',
          extraction_schema_id: null,
        },
      ],
      next_page_token: '',
    }),
  ),
  http.get('*/v1/quality-issues', () =>
    HttpResponse.json({
      items: [
        {
          id: 'q-1',
          document_id: 'd-1',
          page_no: 3,
          kind: 'low_ocr',
          detail: { text: 'độ tin 0,61' },
          old_value: null,
        },
      ],
      next_page_token: '',
    }),
  ),
  http.post('*/v1/quality-issues/:action', async ({ request }) => {
    bodies.push(await request.json());
    return HttpResponse.json({});
  }),
  http.post('*/v1/collections', async ({ request }) => {
    bodies.push(await request.json());
    return HttpResponse.json({ id: 'c-2', name: 'Biên bản kiểm tra' }, { status: 201 });
  }),
  // The body is not read (see mocks/documents.ts): the second file comes back as one held.
  http.post('*/v1/documents', () => {
    uploads += 1;
    return uploads === 2
      ? HttpResponse.json({ id: 'd-1', status: 'ready' })
      : HttpResponse.json({ id: `d-${uploads + 1}`, status: 'received' }, { status: 202 });
  }),
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  bodies = [];
  uploads = 0;
});
afterAll(() => server.close());

describe('documents from the api', () => {
  it('reads a document for the collection page: steps, validity, status', async () => {
    const d = await getDocument('d-1');
    expect(d).toMatchObject({
      title: 'HD_0187.pdf',
      type_text: 'PDF · 12 trang',
      validity: { text: 'Từ 01/01/2026', warn: false },
      status: { tone: 'warning', text: 'Chờ người xem' },
    });
    // Chunks made: every step up to "chia đoạn" ran; the check waits on a person.
    expect(d.steps).toEqual(['done', 'done', 'done', 'done', 'done', 'done', 'todo', 'warn']);
    expect(d.processing.map((s) => [s.title, s.state, s.detail])).toEqual([
      ['Đọc trang', 'done', '12/12 trang, 11 trang dùng được'],
      ['Chia đoạn và lập chỉ mục', 'waiting', '0/40 đoạn đã lập chỉ mục'],
      ['Chờ người xem', 'pendingApproval', '2 vấn đề chất lượng đang mở'],
    ]);
  });

  it('reads the viewer’s document with its collection and signals', async () => {
    const v = await getDocumentView('d-1');
    expect(v).toMatchObject({
      kind: 'file',
      collection: { id: 'c-1', name: 'Hợp đồng tín dụng' },
      index_text: '0/40 đoạn đã lập chỉ mục',
    });
    expect(v.signals.map((s) => s.text)).toEqual(['Đọc 12/12 trang', '1 vấn đề chặn']);
    expect((await getDocumentPage('d-1', 3)).text).toBe('Điều 1');
  });

  it('names a quality issue by its document and sends A2’s resolution', async () => {
    const [issue] = (await listQualityIssues()).items;
    expect(issue).toMatchObject({
      document: { id: 'd-1', title: 'HD_0187.pdf' },
      page: 3,
      reason_text: 'Nhận dạng chữ độ tin thấp · độ tin 0,61',
    });
    expect(issue.image_url).toBeNull();
    server.use(
      http.get('*/v1/documents/:id/pages/:n', ({ params }) =>
        HttpResponse.json({ page_no: Number(params.n), text: 'Điều 1', image_url: '/p/3.png' }),
      ),
    );
    expect((await listQualityIssues()).items[0].image_url).toBe('/p/3.png');
    await resolveQualityIssue('q-1', { action: 'edit', text: 'Điều 2' });
    await resolveQualityIssue('q-1', { action: 'correct', value: '1.200.000' });
    expect(bodies).toEqual([
      { resolution: 'corrected', corrected_text: 'Điều 2' },
      { resolution: 'value_fixed', corrected_text: '1.200.000' },
    ]);
  });

  it('lists collections and creates one as CollectionCreate', async () => {
    const [c] = (await listCollections()).items;
    expect(c).toMatchObject({
      icon: 'file',
      content_text: 'PDF, ảnh',
      extraction_text: 'Chưa có lược đồ trích',
    });
    await createCollection({
      name: 'Biên bản kiểm tra',
      file_types: 'PDF, Word',
      purpose: 'thẩm định tín dụng',
      pii_policy: 'keep_for_authorized',
      retention_days: 365,
    });
    expect(bodies[0]).toEqual({
      code: 'bien_ban_kiem_tra',
      name: 'Biên bản kiểm tra',
      purpose: 'thẩm định tín dụng',
      media_kinds: ['pdf', 'docx'],
      pii_policy: 'keep_for_authorized',
      retention_days: 365,
    });
  });

  it('uploads one request per file and counts a held one as skipped', async () => {
    const result = await uploadDocuments({
      collection_id: 'c-1',
      schema_id: null,
      pii: 'mask',
      files: [new File(['x'], 'a.pdf'), new File(['y'], 'b.pdf')],
    });
    expect(result).toEqual({ accepted: 1, skipped: 1 });
  });

  it('says whether the document’s collection has an extraction schema', async () => {
    expect((await getDocumentView('d-1')).collection).toEqual({
      id: 'c-1',
      name: 'Hợp đồng tín dụng',
      has_extraction_schema: false,
    });
    server.use(
      http.get('*/v1/collections', () =>
        HttpResponse.json({
          items: [{ id: 'c-1', name: 'Hợp đồng tín dụng', extraction_schema_id: 's-1' }],
          next_page_token: '',
        }),
      ),
    );
    expect((await getDocumentView('d-1')).collection?.has_extraction_schema).toBe(true);
  });

  it('reads the library from DocumentListItem, filtering the PROPOSAL category here', async () => {
    let query = '';
    server.use(
      http.get('*/v1/documents', ({ request }) => {
        query = new URL(request.url).search;
        return HttpResponse.json({
          items: [
            { ...doc, step: 'reading_pages', status: 'processing', effective_from: null },
            {
              ...doc,
              id: 'd-2',
              title: 'TT 31',
              status: 'ready',
              step: 'done',
              effective_to: '2020-01-01',
            },
            // Waiting for its quality review: listed under status=processing, so counted there.
            { ...doc, id: 'd-3', status: 'waiting_review', step: 'quality_review' },
          ],
          next_page_token: '',
        });
      }),
    );
    const { items } = await listLibrary({ state: 'processing', collection_id: 'c-1' });
    expect(query).toContain('status=processing');
    expect(query).toContain('collection_id=c-1');
    expect(items[0]).toMatchObject({
      title: 'HD_0187.pdf',
      category: null,
      category_label: 'PDF',
      processing: { step_text: 'Đọc trang', progress: 0.5, started_at: at },
    });
    expect(items[1].validity).toEqual({
      tone: 'idle',
      text: 'Hết hiệu lực 01/01/2020',
      ended: true,
    });
    expect(items[2].processing?.step_text).toBe('Chờ người xem');
    expect(await getDocumentCounts()).toEqual({
      all: 3,
      regulation: undefined,
      internal: undefined,
      processing: 2,
    });
    expect((await listLibrary({ category: 'regulation' })).items).toEqual([]);
  });

  it('says a row’s links from the supersession and the parent the api sends', async () => {
    server.use(
      http.get('*/v1/documents', () =>
        HttpResponse.json({
          items: [
            { ...doc, id: 'd-1', title: 'TT 31', step: 'done', status: 'ready' },
            {
              ...doc,
              id: 'd-2',
              title: 'TT 32',
              step: 'done',
              status: 'ready',
              supersedes_id: 'd-1',
            },
            {
              ...doc,
              id: 'd-3',
              title: 'PL 1',
              step: 'done',
              status: 'ready',
              parent_document_id: 'd-2',
            },
            {
              ...doc,
              id: 'd-4',
              title: 'PL 2',
              step: 'done',
              status: 'ready',
              supersedes_id: 'd-9',
            },
          ],
          next_page_token: '',
        }),
      ),
    );
    const { items } = await listLibrary();
    expect(items.map((r) => r.links_text)).toEqual([
      null,
      'Thay thế TT 31',
      'Phụ lục của TT 32',
      'Thay thế một văn bản khác',
    ]);
    expect(items.every((r) => r.clause_count === null)).toBe(true);
  });

  it('lists for validity review the documents an open document_validity proposal is about', async () => {
    let inboxQuery = '';
    server.use(
      http.get('*/v1/documents', () =>
        HttpResponse.json({
          items: [
            { ...doc, step: 'done', status: 'ready' },
            { ...doc, id: 'd-2', step: 'done', status: 'ready' },
          ],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/inbox', ({ request }) => {
        inboxQuery = new URL(request.url).search;
        return HttpResponse.json({
          items: [
            {
              id: 'h-1',
              kind: 'approve_proposal',
              source_ref: 'p-1',
              context: { proposal_kind: 'document_validity' },
            },
            {
              id: 'h-2',
              kind: 'approve_proposal',
              source_ref: 'p-2',
              context: { proposal_kind: 'metric_version' },
            },
          ],
          next_page_token: '',
        });
      }),
      http.get('*/v1/proposals/p-1', () =>
        HttpResponse.json({ id: 'p-1', kind: 'document_validity', target_ref: 'd-2' }),
      ),
    );
    const { items } = await listLibrary({ validity_review: true });
    expect(inboxQuery).toContain('kind=approve_proposal');
    expect(items.map((r) => r.id)).toEqual(['d-2']);
    expect(items[0].validity_pending).toBe(true);
  });

  it('lists the chunks of the document in order, numbered', async () => {
    let asked: string | null = null;
    server.use(
      http.get('*/v1/documents/:id/chunks', ({ request }) => {
        asked = new URL(request.url).searchParams.get('page_size');
        return HttpResponse.json({
          items: [
            { id: 'k1', page_from: 1, text: 'a' },
            { id: 'k2', page_from: 1, text: 'b' },
            { id: 'k3', page_from: 2, text: 'c' },
          ],
          next_page_token: '',
        });
      }),
    );
    expect((await listChunks({ id: 'd-1', page_count: 2 })).items).toEqual([
      { id: 'k1', page: 1, ordinal: 1, text: 'a' },
      { id: 'k2', page: 1, ordinal: 2, text: 'b' },
      { id: 'k3', page: 2, ordinal: 3, text: 'c' },
    ]);
    expect(asked).toBe('500');
  });

  it('says the history from the versions, leaving the audit out without audit_read', async () => {
    server.use(
      http.get('*/v1/documents/:id/versions', () =>
        HttpResponse.json({
          items: [
            {
              ...doc,
              title: 'QĐ 1120',
              doc_no: '1120/QĐ',
              effective_from: '2023-04-01',
              effective_to: '2026-09-01',
              created_at: '2023-03-15T02:00:00Z',
            },
          ],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/audit', () =>
        HttpResponse.json({ title: 'forbidden', status: 403, code: 'forbidden' }, { status: 403 }),
      ),
      http.get('*/v1/inbox', () => HttpResponse.json({ items: [], next_page_token: '' })),
    );
    const { items } = await listActivity('d-1');
    expect(items.map((i) => i.text)).toEqual(['Nạp QĐ 1120 · 1120/QĐ · hiệu lực từ 01/04/2023']);
    const v = await getValidity('d-1');
    expect(v).toMatchObject({ title: 'QĐ 1120', owner_text: null, pending: null, impact: [] });
    expect(v.status.text).toBe('Hết hiệu lực');
    expect(v.timeline.map((e) => e.text)).toEqual([
      'QĐ 1120 · 1120/QĐ · có hiệu lực',
      'QĐ 1120 hết hiệu lực',
    ]);
  });

  it('confirms a validity relation by deciding its open document_validity proposal', async () => {
    let decided: [string, unknown] | undefined;
    server.use(
      http.get('*/v1/documents/:id/versions', () =>
        HttpResponse.json({ items: [{ ...doc, title: 'TT 32' }], next_page_token: '' }),
      ),
      http.get('*/v1/inbox', () =>
        HttpResponse.json({
          items: [
            {
              id: 'h-1',
              kind: 'approve_proposal',
              source_ref: 'p-1',
              context: { proposal_kind: 'document_validity' },
            },
          ],
          next_page_token: '',
        }),
      ),
      http.get('*/v1/proposals/p-1', () =>
        HttpResponse.json({
          id: 'p-1',
          kind: 'document_validity',
          target_ref: 'd-1',
          title: 'TT 32 thay thế TT 31',
          diff: { supersedes_id: 'd-0', excerpt: 'Thông tư này thay thế TT 31', detected: true },
        }),
      ),
      http.post('*/v1/proposals/:action', async ({ params, request }) => {
        decided = [String(params.action), await request.json()];
        return HttpResponse.json({ id: 'p-1', status: 'accepted' });
      }),
    );
    const v = await getValidity('d-1');
    expect(v).toMatchObject({
      proposal: { id: 'p-1', text: 'TT 32 thay thế TT 31' },
      can_confirm: true,
      finding: { text: 'Thông tư này thay thế TT 31' },
    });
    await decideValidityProposal('p-1');
    expect(decided).toEqual(['p-1:decide', { decision: 'accept' }]);
  });

  it('records a supersession on both documents', async () => {
    const patches: [string, unknown][] = [];
    server.use(
      http.patch('*/v1/documents/:id', async ({ params, request }) => {
        patches.push([String(params.id), await request.json()]);
        return HttpResponse.json(doc);
      }),
    );
    await setSupersession('d-old', { superseded_by: 'd-new', valid_to: '2026-09-01' });
    expect(patches).toEqual([
      ['d-new', { supersedes_id: 'd-old' }],
      ['d-old', { effective_to: '2026-09-01' }],
    ]);
  });

  it('hands the investigation to an agent as a task', async () => {
    server.use(
      http.post('*/v1/tasks', async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(
          { id: 't-1', status: 'queued', poll_after_ms: 1 },
          { status: 202 },
        );
      }),
    );
    expect((await investigateDocument({ id: 'd-1', title: 'Khiếu nại phí' })).id).toBe('t-1');
    expect(String((bodies[0] as { description: string }).description)).toContain('Khiếu nại phí');
  });

  it('answers from documents: the answer carries its own checked citations', async () => {
    let asked: unknown;
    server.use(
      http.post('*/v1/questions', async ({ request }) => {
        asked = await request.json();
        return HttpResponse.json(
          { id: 'q', question_id: 'q', conversation_id: 'c', status: 'received', poll_after_ms: 0 },
          { status: 202 },
        );
      }),
      http.get('*/v1/questions/:id', () =>
        HttpResponse.json({ id: 'q', status: 'answered', answer_id: 'a' }),
      ),
      http.get('*/v1/answers/:id', () =>
        HttpResponse.json({
          id: 'a',
          kind: 'document',
          text: 'Nhóm 3 [1].',
          agent_name: 'Agent Tài liệu',
          latency_ms: 3400,
          citations: [
            {
              n: 1,
              chunk_id: 'ch-1',
              document_id: 'd-9',
              document_title: null,
              doc_no: 'TT 31/2024',
              section_path: 'Điều 10',
              page_from: 14,
              effective_from: null,
              effective_to: '2020-01-01',
              superseded_by: null,
              quote: 'tối thiểu là nhóm 3',
            },
          ],
        }),
      ),
    );
    const answer = await askDocuments({ question: 'Nhóm nợ?' });
    // No purpose: it would limit the search to collections of that purpose (BR-59).
    expect(asked).toEqual({ text: 'Nhóm nợ?', knowledge_mode: 'latest', stream: false });
    expect(answer).toMatchObject({
      answer: 'Nhóm 3 [1].',
      not_found: false,
      scope_text: 'Tìm trong: mọi bộ sưu tập bạn được đọc',
      meta_text: 'Agent Tài liệu · 1 nguồn · 3,4 giây',
    });
    expect(answer.citations[0]).toEqual({
      n: 1,
      document_id: 'd-9',
      title: 'TT 31/2024',
      locator: 'Điều 10 · trang 14',
      page: 14,
      validity: { tone: 'warning', text: 'Hết hiệu lực 01/01/2020' },
      superseded: true,
      quote: 'tối thiểu là nhóm 3',
    });
  });

  it('answers from documents: a refusal is not found and cites nothing', async () => {
    server.use(
      http.post('*/v1/questions', () =>
        HttpResponse.json(
          { id: 'q', question_id: 'q', conversation_id: 'c', status: 'received', poll_after_ms: 0 },
          { status: 202 },
        ),
      ),
      http.get('*/v1/questions/:id', () =>
        HttpResponse.json({ id: 'q', status: 'refused', answer_id: 'a' }),
      ),
      http.get('*/v1/answers/:id', () =>
        HttpResponse.json({
          id: 'a',
          kind: 'refusal',
          text: 'Không tìm thấy trong tài liệu được phép nội dung trả lời câu hỏi này.',
          agent_name: 'Agent Hỏi đáp',
          latency_ms: 900,
          citations: [],
        }),
      ),
    );
    const answer = await askDocuments({ question: 'Hạn mức thẻ?' });
    expect(answer.not_found).toBe(true);
    expect(answer.citations).toEqual([]);
  });
});

describe('extraction schemas from the api (UC-05-06)', () => {
  const view = (extra: Record<string, unknown> = {}) => ({
    id: 'xs-1',
    collection_id: 'c-1',
    version: 2,
    fields: [
      {
        name: 'contract_no',
        type: 'text',
        required: true,
        pii: false,
        target_column: 'contract_no',
        description: 'Số hợp đồng',
      },
      { name: 'borrower', type: 'text', required: true, pii: true, target_column: null },
      { name: 'loan_amount', type: 'number', required: false, pii: false, target_column: 'amount' },
    ],
    target_dataset_id: 'ds-9',
    join_key: null,
    sample_accuracy: { contract_no: 0.99, borrower: { accuracy: 0.9 } },
    status: 'draft',
    created_at: at,
    updated_at: at,
    ...extra,
  });

  it('reads ExtractionSchemaView: the collection by id, the output from the target dataset', async () => {
    server.use(
      http.get('*/v1/extraction-schemas/:id', () => HttpResponse.json(view())),
      http.get('*/v1/datasets/:id', () =>
        HttpResponse.json({
          id: 'ds-9',
          schema_name: 'extracted',
          table_name: 'credit_file',
          row_estimate: 18400,
        }),
      ),
    );
    const schema = await getSchema('xs-1');
    expect(schema.collection).toEqual({ id: 'c-1', name: 'Hợp đồng tín dụng' });
    expect(schema.status).toBe('draft');
    expect(schema.proposal_text).toBeNull();
    expect(schema.test_size).toBeNull();
    expect(schema.fields).toEqual([
      {
        name: 'contract_no',
        type_label: 'text',
        description: 'Số hợp đồng',
        required: true,
        accuracy: 0.99,
        accuracy_state: 'ok',
        target_column: 'contract_no',
      },
      {
        name: 'borrower',
        type_label: 'text · PII',
        description: '',
        required: true,
        accuracy: 0.9,
        accuracy_state: 'low',
        target_column: 'borrower',
      },
      {
        name: 'loan_amount',
        type_label: 'số',
        description: '',
        required: false,
        accuracy: null,
        accuracy_state: 'ok',
        target_column: 'amount',
      },
    ]);
    expect(schema.output).toMatchObject({
      table: 'extracted.credit_file',
      rows_text: '18.400 dòng',
    });
  });

  it('DA-09: names a list field by the columns of its lines', async () => {
    server.use(
      http.get('*/v1/extraction-schemas/:id', () =>
        HttpResponse.json(
          view({
            target_dataset_id: null,
            fields: [
              {
                name: 'lines',
                type: 'list',
                required: false,
                pii: false,
                items: [
                  { name: 'item', type: 'text', pii: false },
                  { name: 'amount', type: 'number', pii: false },
                ],
              },
            ],
          }),
        ),
      ),
    );
    const schema = await getSchema('xs-1');
    expect(schema.fields[0].type_label).toBe('danh sách: item, amount');
  });

  it('has no output before a target dataset is set', async () => {
    server.use(
      http.get('*/v1/extraction-schemas/:id', () =>
        HttpResponse.json(view({ target_dataset_id: null, collection_id: 'c-unknown' })),
      ),
    );
    const schema = await getSchema('xs-1');
    expect(schema.output).toBeNull();
    expect(schema.collection).toEqual({ id: 'c-unknown', name: 'Bộ sưu tập' });
  });

  it('starts a test as a job and reads the schema again until the sample is measured', async () => {
    let reads = 0;
    server.use(
      http.post('*/v1/extraction-schemas/:action', () =>
        HttpResponse.json({ id: 'xs-1', status: 'testing' }, { status: 202 }),
      ),
      http.get('*/v1/extraction-schemas/:id', () => {
        reads += 1;
        return HttpResponse.json(
          reads < 3
            ? view({ status: 'testing', sample_accuracy: null, target_dataset_id: null })
            : view({ status: 'testing', target_dataset_id: null }),
        );
      }),
    );
    expect(await testSchema('xs-1')).toEqual({ id: 'xs-1', status: 'testing' });
    const done = await waitForSchemaTest('xs-1', { every: 1 });
    expect(reads).toBe(3);
    expect(done.fields[0].accuracy).toBe(0.99);
  });

  it('stops reading when the screen goes away', async () => {
    let reads = 0;
    server.use(
      http.get('*/v1/extraction-schemas/:id', () => {
        reads += 1;
        return HttpResponse.json(
          view({ status: 'testing', sample_accuracy: null, target_dataset_id: null }),
        );
      }),
    );
    const controller = new AbortController();
    const pending = waitForSchemaTest('xs-1', { every: 1, signal: controller.signal });
    await new Promise((resolve) => setTimeout(resolve, 10));
    controller.abort();
    await expect(pending).rejects.toMatchObject({ name: 'AbortError' });
    const after = reads;
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(reads).toBe(after);
  });
});

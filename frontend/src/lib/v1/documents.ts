import { pathId, v1GetBlob, v1Send, v1Upload, type Page, api, ok } from './client';
import { formatNumber, formatPercent } from '../formatVN';
import type { components } from './schema';
import { listCollections, readCollectionDocument, type DocumentDetail, type Tone } from './sources';

type Schemas = components['schemas'];

/*
 * P05 Tài liệu phi cấu trúc beyond the collection list (which lives in sources.ts): the document
 * library, the document / email / call viewers, the quality queue, document validity, answers
 * from documents and extraction schemas. Paths follow "Đặc tả API", Document service:
 * /v1/documents, /v1/documents/{id}/pages/{n}, /v1/documents/{id}/versions, /v1/quality-issues,
 * /v1/extraction-schemas, /v1/collections. Everything the screens need beyond those rows is
 * marked PROPOSAL, as in types.ts, and served by mocks/documents.ts until the backend has it.
 * Where A2 serves the resource its shape is read below; the screen's richer row travels under
 * `display` when the mock sends it, and is said from the api's row otherwise.
 */

type Uuid = string;
type Timestamp = string;

const ALL = { page_size: 500 };

/* ─── Tệp & tài liệu: the document library ────────────────────────────── */

export type DocumentCategory = 'regulation' | 'internal' | 'contract' | 'correspondence';

/** A row of "v3.1 · Phi cấu trúc · Tệp & tài liệu" (GET /v1/documents, A2 since 12/10/2026). */
export interface DocumentRow {
  id: Uuid;
  title: string;
  /** PROPOSAL: the class the agent assigned; null from A2, which has none. */
  category: DocumentCategory | null;
  /** "Quy định", "Nội bộ"; from A2 the media kind ("PDF", "Word"). */
  category_label: string;
  /** "Từ 01/01/2027", "Đang hiệu lực"; `ended` draws "Hết hiệu lực 30/09" as a badge. */
  validity: { tone: Tone; text: string; ended: boolean } | null;
  /** PROPOSAL: clauses the agent extracted. */
  clause_count: number | null;
  /**
   * What the document is linked to: from the api, the document it supersedes or the one it is
   * an annex of ("Thay thế TT 31"); a mock's display may also name metrics ("NPL_RATIO v4").
   */
  links_text: string | null;
  /** Set while the pre-processing runs ("Đang xử lý" tab). */
  processing: { step_text: string; progress: number; started_at: Timestamp } | null;
  /** PROPOSAL: for mail, the sender line and the severity the agent assigned. */
  thread: {
    from_text: string;
    severity: { level: 'high' | 'medium' | 'low'; text: string };
  } | null;
  /** The validity relation the agent proposed waits for a decision; set by the validity review. */
  validity_pending?: boolean;
}

/** The counts on the library tabs; a category count is absent when no row carries a category. */
interface DocumentCounts {
  all: number;
  regulation?: number;
  internal?: number;
  processing: number;
}

export interface LibraryQuery {
  /** PROPOSAL: filtered here, on the rows that carry a category. */
  category?: DocumentCategory;
  /** `processing` = pre-processing not finished (A2 ?status=processing). */
  state?: 'processing';
  collection_id?: string;
  /** PROPOSAL: documents whose validity relation waits for the person in charge (UC-05-05). */
  validity_review?: boolean;
}

/** GET /v1/documents as A2 sends it; the screen's richer row travels under `display`. */
type LibraryWire = Schemas['DocumentListItem'] & { display?: DocumentRow };

const MEDIA_LABEL: Record<string, string> = {
  pdf: 'PDF',
  image: 'Ảnh',
  docx: 'Word',
  xlsx: 'Excel',
  text: 'Văn bản',
  email: 'Thư điện tử',
  audio: 'Ghi âm',
  html: 'Trang web',
};

/** DocumentListItem.step in words (UC-05-02). */
const STEP_LABEL: Record<string, string> = {
  queued: 'Chờ xử lý',
  reading_pages: 'Đọc trang',
  chunking: 'Cắt đoạn',
  indexing: 'Lập chỉ mục',
  quality_review: 'Chờ người xem',
  done: 'Xong',
  failed: 'Lỗi',
  removed: 'Đã gỡ',
};

const FINISHED = new Set(['ready', 'failed', 'removed']);

const ddmmyyyy = (iso: string) => iso.slice(0, 10).split('-').reverse().join('/');

/** How far the pre-processing got: pages read, then chunks indexed, as one share. */
function progressOf(p: Schemas['Progress']): number {
  const pages = p.pages_total ? p.pages_read / p.pages_total : 0;
  const chunks = p.chunks ? p.chunks_indexed / p.chunks : 0;
  return Math.min(1, pages / 2 + chunks / 2);
}

/** The other document a row names, by its title when it is on the same page. */
function linksOf(raw: LibraryWire, titles: Map<string, string>): string | null {
  const name = (id: string) => titles.get(id) ?? 'một văn bản khác';
  const links = [
    raw.supersedes_id ? `Thay thế ${name(raw.supersedes_id)}` : null,
    raw.parent_document_id ? `Phụ lục của ${name(raw.parent_document_id)}` : null,
  ].filter(Boolean);
  return links.length ? links.join(' · ') : null;
}

function readLibraryRow(raw: LibraryWire, titles: Map<string, string>): DocumentRow {
  if (raw.display) return raw.display;
  const today = new Date().toISOString().slice(0, 10);
  const ended = raw.effective_to !== null && raw.effective_to < today;
  // As GET /v1/documents?status=processing (document/routes.py): anything not yet ready, failed
  // or removed, waiting_review included; counting received and processing only gave the tab
  // "Đang xử lý 0" over a list of documents waiting for review.
  const running = !FINISHED.has(raw.status);
  return {
    id: raw.id,
    title: raw.title ?? raw.file_name,
    category: null,
    category_label: MEDIA_LABEL[raw.media] ?? raw.media,
    validity: raw.effective_to
      ? {
          tone: ended ? 'idle' : 'success',
          text: `${ended ? 'Hết hiệu lực' : 'Hiệu lực tới'} ${ddmmyyyy(raw.effective_to)}`,
          ended,
        }
      : raw.effective_from
        ? { tone: 'success', text: `Từ ${ddmmyyyy(raw.effective_from)}`, ended: false }
        : null,
    clause_count: null,
    links_text: linksOf(raw, titles),
    processing: running
      ? {
          step_text: STEP_LABEL[raw.step] ?? raw.step,
          progress: progressOf(raw.progress),
          started_at: raw.created_at,
        }
      : null,
    thread: null,
  };
}

/*
 * The documents whose validity relation waits for a decision (UC-05-05). worker-agent opens each
 * one as a document_validity proposal, which reaches its reviewers' Cần bạn through an
 * approve_proposal request (source_ref = the proposal, worker_agent/proposals.py); the proposal's
 * target_ref is the document. The inbox lists only what the caller may decide.
 */
async function openValidityProposals(): Promise<Schemas['ProposalDetail'][]> {
  const requests = await ok(
    api.GET('/v1/inbox', { params: { query: { ...ALL, kind: 'approve_proposal' } } }),
  );
  const proposalIds = requests.items
    .filter(
      (r) => (r.context as { proposal_kind?: string } | null)?.proposal_kind === 'document_validity',
    )
    .flatMap((r) => (r.source_ref ? [r.source_ref] : []));
  return Promise.all(
    proposalIds.map((id) => ok(api.GET('/v1/proposals/{id}', { params: { path: { id } } }))),
  );
}

async function pendingValidityDocuments(): Promise<Set<string>> {
  const proposals = await openValidityProposals();
  return new Set(proposals.flatMap((p) => (p.target_ref ? [p.target_ref] : [])));
}

/*
 * GET /v1/documents takes the collection and the status; the category is PROPOSAL and is
 * filtered here on the rows that carry it, the validity review from the open proposals.
 */
export const listLibrary = async (query: LibraryQuery = {}): Promise<Page<DocumentRow>> => {
  const page = await ok<Page<LibraryWire>>(
    api.GET('/v1/documents', {
      params: {
        query: {
          ...ALL,
          ...(query.collection_id ? { collection_id: query.collection_id } : {}),
          ...(query.state === 'processing' ? { status: 'processing' } : {}),
        },
      },
    }),
  );
  const titles = new Map(page.items.map((raw) => [raw.id, raw.title ?? raw.file_name]));
  let items = page.items.map((raw) => readLibraryRow(raw, titles));
  if (query.category) items = items.filter((r) => r.category === query.category);
  if (query.validity_review) {
    const pending = await pendingValidityDocuments();
    items = items
      .filter((r) => pending.has(r.id))
      .map((r) => ({ ...r, validity_pending: true }));
  }
  return { ...page, items };
};

/** The tab counts, from one read of the library (A1.4 pages carry no total). */
export const getDocumentCounts = async (): Promise<DocumentCounts> => {
  const { items } = await listLibrary();
  const categorised = items.some((r) => r.category !== null);
  const count = (c: DocumentCategory) =>
    categorised ? items.filter((r) => r.category === c).length : undefined;
  return {
    all: items.length,
    regulation: count('regulation'),
    internal: count('internal'),
    processing: items.filter((r) => r.processing).length,
  };
};

/* ─── Trình xem: one document ─────────────────────────────────────────── */

export type DocumentKind = 'file' | 'email' | 'call';
export type SignalTone = 'success' | 'warning' | 'error' | 'info' | 'neutral';

/** One field of the extracted record (extracted_record) with where it was read. */
export interface ExtractedField {
  name: string;
  value: string;
  page: number;
  confidence: number;
  /** below the schema's threshold: drawn outlined, waits for a person. */
  review: boolean;
}

/** PROPOSAL: the open quality issue of the document, drawn under the fields ("Sửa"). */
export interface FieldIssue {
  quality_issue_id: Uuid;
  field: string;
  title: string;
  detail: string;
  /** the value of the system of record; "Sửa thành …" writes it. */
  suggested_value: string;
  current_value: string;
}

export interface EmailMessage {
  id: Uuid;
  from: string;
  sent_at_text: string;
  body: string;
  attachments: string[];
}

/** PROPOSAL: a review the agent asked for inside the thread (a HitlRequest of kind review). */
export interface ThreadReview {
  hitl_id: Uuid;
  kind_label: string;
  from_text: string;
  title: string;
  detail: string;
}

export interface Fact {
  label: string;
  value: string;
  /** a fact drawn as a status dot or a badge rather than plain text. */
  tone?: SignalTone;
  badge?: boolean;
}

/** PROPOSAL: email_message rows of the document plus what the agent extracted. */
export interface EmailThread {
  subject: string;
  messages: EmailMessage[];
  facts: Fact[];
  similar: { title: string; detail: string } | null;
  review: ThreadReview | null;
}

export interface TranscriptLine {
  at_s: number;
  speaker: string;
  role: 'agent' | 'customer';
  text: string;
}

/** PROPOSAL: transcript_segment rows of a call recording plus what the agent extracted. */
export interface CallRecording {
  title: string;
  policy: { tone: SignalTone; text: string };
  duration_s: number;
  /** presigned audio; null while the recording is only available as text. */
  audio_url: string | null;
  /** bar heights 0..1 of the waveform, left to right. */
  waveform: number[];
  /** the stretch the agent took the commitment from, drawn in warning on the waveform. */
  highlight: { from_s: number; to_s: number } | null;
  transcript: TranscriptLine[];
  facts: Fact[];
  agent_note: string | null;
}

/**
 * GET /v1/documents/{id} as the viewers read it: the spec's state and pre-processing progress
 * (DocumentDetail) plus PROPOSAL fields for the viewer.
 */
export interface DocumentView extends DocumentDetail {
  kind: DocumentKind;
  /** pdf, image, docx, xlsx, text, email, audio, html: only a PDF is shown as the original file. */
  media: string;
  file_name: string;
  /**
   * null for a document outside any collection (an upload not yet assigned).
   * has_extraction_schema: the collection has one (CollectionView.extraction_schema_id); null
   * when the collection could not be read.
   */
  collection: { id: Uuid; name: string; has_extraction_schema?: boolean | null } | null;
  page_count: number;
  /** the page the viewer opens on (the one with an open issue, else 1). */
  focus_page: number;
  /** "Agent đã đọc hợp đồng này và trích 14 trường…" */
  summary_text: string | null;
  /** "Hợp đồng tín dụng" — the class the agent assigned. */
  type_label: string;
  /** "Phân loại 0,99", "2 trường cần xem", "Đã che CCCD" */
  signals: { tone: SignalTone; text: string }[];
  fields: ExtractedField[];
  issue: FieldIssue | null;
  /** "412 đoạn trong bộ sưu tập dùng tài liệu này · chỉ mục 06:00" */
  index_text: string | null;
  /** Số hiệu and ngày ban hành, when the document row has them. */
  doc_no?: string | null;
  issued_on?: string | null;
  original_url: string | null;
  email: EmailThread | null;
  call: CallRecording | null;
}

/** GET /v1/documents/{id} as the api sends it, with the viewer's row under `display`. */
type DocumentWire = Schemas['DocumentDetail'] & { original_url?: string | null; display?: DocumentView };

const KIND: Record<string, DocumentKind> = { email: 'email', audio: 'call' };

/** What the pre-processing says so far, as the viewer's signals. */
function signalsOf(raw: Schemas['DocumentDetail']): DocumentView['signals'] {
  const p = raw.progress;
  const signals: DocumentView['signals'] = [];
  if (raw.status === 'failed') signals.push({ tone: 'error', text: raw.error ?? 'Xử lý lỗi' });
  if (p.pages_total)
    signals.push({ tone: 'info', text: `Đọc ${p.pages_read}/${p.pages_total} trang` });
  if (raw.blocking_quality_issues > 0)
    signals.push({ tone: 'warning', text: `${raw.blocking_quality_issues} vấn đề chặn` });
  return signals;
}

/*
 * The viewer's PROPOSAL parts (the agent's summary, fields, thread, call) are absent without
 * `display`: the page shows the document's state, its pages and its index coverage.
 */
function readDocumentView(
  raw: DocumentWire,
  collections: Map<string, { name: string; schema: boolean }>,
): DocumentView {
  if (raw.display)
    return {
      ...raw.display,
      media: raw.display.media ?? raw.media,
      doc_no: raw.display.doc_no ?? raw.doc_no,
      issued_on: raw.display.issued_on ?? raw.issued_on,
    };
  const p = raw.progress;
  return {
    ...readCollectionDocument(raw),
    kind: KIND[raw.media] ?? 'file',
    media: raw.media,
    file_name: raw.file_name,
    collection: {
      id: raw.collection_id,
      name: collections.get(raw.collection_id)?.name ?? '',
      has_extraction_schema: collections.get(raw.collection_id)?.schema ?? null,
    },
    page_count: raw.page_count ?? 0,
    focus_page: 1,
    summary_text: null,
    type_label: raw.media.toUpperCase(),
    signals: signalsOf(raw),
    fields: [],
    issue: null,
    index_text: p.chunks ? `${p.chunks_indexed}/${p.chunks} đoạn đã lập chỉ mục` : null,
    doc_no: raw.doc_no,
    issued_on: raw.issued_on,
    original_url: raw.original_url ?? null,
    email: null,
    call: null,
  };
}

export const getDocumentView = async (id: string) => {
  const [raw, collections] = await Promise.all([
    ok<DocumentWire>(api.GET('/v1/documents/{id}', { params: { path: { id } } })),
    // The raw CollectionView: the viewer needs extraction_schema_id, which the card drops.
    ok<Page<Schemas['CollectionView']>>(
      api.GET('/v1/collections', { params: { query: ALL } }),
    ).catch(() => null),
  ]);
  const view = readDocumentView(
    raw,
    new Map(
      collections?.items.map((c) => [c.id, { name: c.name, schema: !!c.extraction_schema_id }]) ??
        [],
    ),
  );
  // DA-15: a recording read by worker-document is its timed transcript, shown in the recording
  // viewer; one not transcribed yet (or a display the api already sent) stays as it is.
  if (raw.media !== 'audio' || view.call || raw.status !== 'ready') return view;
  const transcript = await getTranscript(id).catch(() => []);
  if (!transcript.length) return view;
  const call = recordingOf(view, transcript, await getDocumentOriginal(id).catch(() => null));
  return { ...view, kind: 'call', call } satisfies DocumentView;
};

type Element = Schemas['ElementView'];

/** A transcript's segments in order: GET /v1/documents/{id}/elements, every page of it. */
async function getTranscript(id: string): Promise<Element[]> {
  const out: Element[] = [];
  let token = '';
  // An hour of speech is some 600 segments; twenty pages of 500 is past the four-hour cap.
  for (let n = 0; n < 20; n += 1) {
    const page = await ok<Page<Element>>(
      api.GET('/v1/documents/{id}/elements', {
        params: { path: { id }, query: { page_size: 500, page_token: token } },
      }),
    );
    out.push(...page.items.filter((e) => e.time_from_ms != null));
    if (!page.next_page_token) break;
    token = page.next_page_token;
  }
  return out;
}

// The bars of the player: where speech is, from the transcript's own times (no audio is decoded
// in the browser).
const BARS = 80;

export function recordingOf(
  doc: Pick<DocumentView, 'title' | 'file_name'>,
  segments: Pick<Element, 'time_from_ms' | 'time_to_ms' | 'text'>[],
  audioUrl: string | null,
): CallRecording {
  const end = Math.max(0, ...segments.map((s) => s.time_to_ms ?? s.time_from_ms ?? 0)) / 1000;
  const duration = Math.max(1, Math.ceil(end));
  const waveform = Array.from({ length: BARS }, (_, i) => {
    const from = (i / BARS) * duration;
    const to = ((i + 1) / BARS) * duration;
    const spoken = segments.some(
      (s) => (s.time_from_ms ?? 0) / 1000 < to && (s.time_to_ms ?? s.time_from_ms ?? 0) / 1000 > from,
    );
    return spoken ? 1 : 0.15;
  });
  return {
    title: doc.title || doc.file_name,
    policy: { tone: 'info', text: 'Chuyển từ âm thanh' },
    duration_s: duration,
    audio_url: audioUrl,
    waveform,
    highlight: null,
    transcript: segments.map((s) => ({
      at_s: (s.time_from_ms ?? 0) / 1000,
      speaker: '',
      role: 'agent',
      text: s.text ?? '',
    })),
    facts: [],
    agent_note:
      'Lời thoại do máy chuyển từ âm thanh (Whisper large-v3-turbo): tên riêng và con số có thể nghe sai, đối chiếu bản ghi khi cần.',
  };
}

export const getDocumentOriginal = (id: string) =>
  v1GetBlob(`/documents/${pathId(id)}/file`);

/** PATCH /v1/documents/{id}: title and number now, validity as a proposal, a page as stored text. */
export const updateDocument = (id: string, body: Schemas['DocumentPatch']) =>
  ok<Schemas['DocumentUpdated']>(
    api.PATCH('/v1/documents/{id}', { params: { path: { id } }, body }),
  );

/**
 * POST /v1/tasks (A2, UC-08-05): Agent Phân tích is given the document to look for a systemic
 * cause, as a background task; 202 names the task.
 */
export const investigateDocument = async (doc: { id: Uuid; title: string }) =>
  ok<Schemas['TaskAccepted']>(
    api.POST('/v1/tasks', {
      body: {
        description: `Tìm nguyên nhân hệ thống của “${doc.title}” và các thư tương tự (tài liệu ${doc.id}).`,
      } satisfies Schemas['TaskCreate'],
    }),
  );

/** A box on the page, in the page's own units (width × height of DocumentPage). */
export interface PageBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** GET /v1/documents/{id}/pages/{n}: "Trang: ảnh, văn bản, đoạn". PROPOSAL: the layout shape. */
export interface DocumentPage {
  number: number;
  width: number;
  height: number;
  /** presigned page image; null when only the layout is kept (then the layout is drawn). */
  image_url: string | null;
  /** title / heading / line boxes of the layout. */
  blocks: {
    kind: 'title' | 'heading' | 'paragraph' | 'picture' | 'line';
    text: string;
    box: PageBox;
    level?: number | null;
    image_url?: string | null;
  }[];
  highlights: { field: string; label: string; review: boolean; box: PageBox }[];
  /** the OCR text of the page (personal data already masked). */
  text: string;
}

type PageWire = Schemas['DocumentPageView'] & {
  width?: number | null;
  height?: number | null;
  blocks?: { kind: DocumentPage['blocks'][number]['kind']; text: string; box: number[]; level?: number | null; image_url?: string | null }[];
  display?: DocumentPage;
};

/** Without the PROPOSAL layout the page is its image and text on an A4 sheet (595 × 842 pt). */
export const getDocumentPage = async (id: string, n: number): Promise<DocumentPage> => {
  const raw = await ok<PageWire>(
    api.GET('/v1/documents/{id}/pages/{n}', { params: { path: { id, n } } }),
  );
  return (
    raw.display ?? {
      number: raw.page_no,
      width: raw.width ?? 595,
      height: raw.height ?? 842,
      image_url: raw.image_url ?? null,
      blocks: (raw.blocks ?? []).map((block) => ({
        kind: block.kind,
        text: block.text,
        box: { x: block.box[0], y: block.box[1], w: block.box[2], h: block.box[3] },
        level: block.level,
        image_url: block.image_url,
      })),
      highlights: [],
      text: raw.text ?? '',
    }
  );
};

export interface DocumentChunk {
  id: Uuid;
  page: number;
  /** The chunk's place in the document, from 1. */
  ordinal: number;
  text: string;
}

/** Pages read for the Đoạn văn tab; a longer document shows the chunks of its first pages. */
/*
 * The chunks of the document (tab Đoạn văn): A2 serves them with each page
 * (GET /v1/documents/{id}/pages/{n}), so the pages are read in order and their chunks listed
 * once each (a chunk may span two pages).
 */
export const listChunks = async (doc: {
  id: Uuid;
  page_count: number;
}): Promise<Page<DocumentChunk>> => {
  const page = await ok<Page<Schemas['ChunkView']>>(
    api.GET('/v1/documents/{id}/chunks', {
      params: { path: { id: doc.id }, query: { page_size: 500 } },
    }),
  );
  return {
    next_page_token: '',
    items: page.items.map((c, i) => ({ id: c.id, page: c.page_from, ordinal: i + 1, text: c.text })),
  };
};

interface DocumentActivity {
  id: Uuid;
  /** "08/10 10:42" */
  when_text: string;
  text: string;
}

/** Sections of two versions, grouped the same way the agent's document_changes tool groups them. */
async function sectionsOf(id: string): Promise<Map<string, string>> {
  const page = await ok<Page<Schemas['ChunkView']>>(
    api.GET('/v1/documents/{id}/chunks', {
      params: { path: { id }, query: { page_size: 500 } },
    }),
  );
  const grouped = new Map<string, string>();
  for (const chunk of page.items) {
    const key = (chunk.section_path ?? '').trim() || '(không mục)';
    const piece = chunk.text.replace(/\s+/g, ' ').trim();
    if (!piece) continue;
    const earlier = grouped.get(key);
    grouped.set(key, earlier ? `${earlier}\n${piece}` : piece);
  }
  return grouped;
}

const CHANGE_KIND: Record<string, string> = { added: 'thêm', removed: 'bỏ', changed: 'đổi' };

async function versionChange(
  versions: Schemas['DocumentView'][],
): Promise<{ id: string; at: string; text: string } | null> {
  const ordered = [...versions].sort((a, b) => a.created_at.localeCompare(b.created_at));
  const earlier = ordered[ordered.length - 2];
  const later = ordered[ordered.length - 1];
  if (!earlier || !later) return null;
  let before: Map<string, string>;
  let after: Map<string, string>;
  try {
    [before, after] = await Promise.all([sectionsOf(earlier.id), sectionsOf(later.id)]);
  } catch {
    return null;
  }
  const keys = new Set([...before.keys(), ...after.keys()]);
  const parts: string[] = [];
  for (const key of [...keys].sort()) {
    const oldText = before.get(key);
    const newText = after.get(key);
    if (oldText === newText) continue;
    const kind = oldText === undefined ? 'added' : newText === undefined ? 'removed' : 'changed';
    parts.push(`${CHANGE_KIND[kind]} ${key}`);
    if (parts.length >= 3) break;
  }
  if (parts.length === 0) return null;
  return {
    id: `diff-${later.id}`,
    at: later.created_at,
    text: `Thay đổi so với bản trước: ${parts.join(', ')}`,
  };
}

const ddmmhhmm = (iso: string) => {
  const d = new Date(iso);
  const two = (n: number) => String(n).padStart(2, '0');
  return `${two(d.getDate())}/${two(d.getMonth() + 1)} ${two(d.getHours())}:${two(d.getMinutes())}`;
};

/** audit_log.action of a document in words; another action is shown as recorded. */
const AUDIT_ACTION: Record<string, string> = {
  'document.read': 'xem tài liệu',
  'document.page.read': 'xem một trang',
  'document.update': 'sửa thông tin tài liệu',
  'document.upload': 'nạp tài liệu',
};

/*
 * Tab Lịch sử (SCR-34): the document's versions (GET /v1/documents/{id}/versions) as the
 * validity timeline, then who read or changed it from the audit log, which only a caller with
 * audit_read gets (403 otherwise, and the reads are left out). Newest first.
 */
export const listActivity = async (id: string): Promise<Page<DocumentActivity>> => {
  const [versions, audit] = await Promise.all([
    ok<Page<Schemas['DocumentView']>>(
      api.GET('/v1/documents/{id}/versions', { params: { path: { id } } }),
    ),
    ok<Page<Schemas['AuditLogView']>>(
      api.GET('/v1/audit', {
        params: {
          query: {
            ...ALL,
            object_kind: 'document',
            object_id: id,
          },
        },
      }),
    ).catch(() => null),
  ]);
  const changed = versions.items.length >= 2 ? await versionChange(versions.items) : null;
  const rows = [
    ...versions.items.map((v) => ({
      id: v.id,
      at: v.created_at,
      text: [
        `Nạp ${v.title ?? v.file_name}`,
        v.doc_no,
        v.effective_from && `hiệu lực từ ${ddmmyyyy(v.effective_from)}`,
      ]
        .filter(Boolean)
        .join(' · '),
    })),
    ...(changed ? [changed] : []),
    ...(audit?.items ?? []).map((a) => ({
      id: a.id,
      at: a.occurred_at,
      text: `${a.actor_kind === 'agent' ? 'Agent' : 'Người dùng'} ${AUDIT_ACTION[a.action] ?? a.action}`,
    })),
  ].sort((a, b) => b.at.localeCompare(a.at));
  return {
    next_page_token: '',
    items: rows.map((r) => ({ id: r.id, when_text: ddmmhhmm(r.at), text: r.text })),
  };
};

/* ─── Hàng chờ chất lượng (UC-05-03) ──────────────────────────────────── */

/** GET /v1/quality-issues. PROPOSAL: the fields of the side-by-side review. */
export interface QualityIssue {
  id: Uuid;
  document: { id: Uuid; title: string };
  page: number;
  /** "Agent Tài liệu không chắc kết quả OCR (độ tin 0,61) · có 1 đoạn nghi là dữ liệu cá nhân" */
  reason_text: string;
  /** presigned page image; null → the original lines are drawn. */
  image_url: string | null;
  original_lines: string[];
  /** what the agent read, personal data masked. */
  read: { heading: string | null; paragraphs: string[] };
  unreadable: string[];
  agent_actions: string[];
}

export type ResolveIssue =
  | { action: 'confirm' }
  | { action: 'edit'; text: string }
  | { action: 'drop'; reason: string }
  /**
   * viewer: write the system-of-record value. Keeping the read one and opening a conflict has no
   * resolution in ResolveIssue, so the screen does not offer it.
   */
  | { action: 'correct'; value: string };

type IssueWire = Schemas['QualityIssueView'] & { display?: QualityIssue };

/** quality_issue.kind in words. */
export const ISSUE_KIND: Record<string, string> = {
  low_ocr: 'Nhận dạng chữ độ tin thấp',
  pii_unmasked: 'Có dữ liệu cá nhân chưa che',
  garbled_text: 'Chữ bị lỗi mã',
  empty_chunk: 'Đoạn rỗng',
  low_confidence_field: 'Trường trích độ tin thấp',
  field_mismatch: 'Trường lệch với hệ thống gốc',
};

/** `detail` is jsonb: a sentence, or an object whose text or message says it. */
const detailText = (detail: unknown): string => {
  if (typeof detail === 'string') return detail;
  if (typeof detail === 'object' && detail !== null) {
    const { text, message } = detail as { text?: unknown; message?: unknown };
    if (typeof text === 'string') return text;
    if (typeof message === 'string') return message;
  }
  return '';
};

function readIssue(
  raw: IssueWire,
  titles: Map<string, string>,
  images: Map<string, string | null>,
): QualityIssue {
  if (raw.display) return raw.display;
  const detail = detailText(raw.detail);
  return {
    id: raw.id,
    document: { id: raw.document_id, title: titles.get(raw.document_id) ?? '' },
    page: raw.page_no ?? 1,
    reason_text: [ISSUE_KIND[raw.kind] ?? raw.kind, detail].filter(Boolean).join(' · '),
    image_url: images.get(raw.id) ?? null,
    original_lines: raw.old_value ? raw.old_value.split('\n') : [],
    read: { heading: null, paragraphs: detail ? [detail] : [] },
    unreadable: [],
    agent_actions: [],
  };
}

/** The open issues, each named by its document (A2 has no list of documents to join with). */
export const listQualityIssues = async (): Promise<Page<QualityIssue>> => {
  const page = await ok<Page<IssueWire>>(
    api.GET('/v1/quality-issues', { params: { query: { ...ALL, status: 'open' } } }),
  );
  const ids = [...new Set(page.items.filter((i) => !i.display).map((i) => i.document_id))];
  const docs = await Promise.all(
    ids.map((id) =>
      ok<DocumentWire>(api.GET('/v1/documents/{id}', { params: { path: { id } } })).catch(
        () => null,
      ),
    ),
  );
  const titles = new Map<string, string>(
    docs.flatMap((d) => (d ? [[d.id, d.title ?? d.file_name] as [string, string]] : [])),
  );
  // The page image comes from GET /v1/documents/{id}/pages/{n} (DocumentPageView.image_url).
  const images = new Map(
    await Promise.all(
      page.items
        .filter((i) => !i.display && i.page_no != null)
        .map(async (i) => {
          const view = await ok<Schemas['DocumentPageView']>(
            api.GET('/v1/documents/{id}/pages/{n}', {
              params: { path: { id: i.document_id, n: i.page_no! } },
            }),
          ).catch(() => null);
          return [i.id, view?.image_url ?? null] as const;
        }),
    ),
  );
  return { ...page, items: page.items.map((i) => readIssue(i, titles, images)) };
};

/*
 * The screen's five choices as A2's resolutions: confirm (the masking or the reading is right),
 * edit and correct (write the text or value), drop the page. Keeping the read value and opening
 * a conflict has no resolution in A2 (PROPOSAL).
 */
function resolutionOf(body: ResolveIssue): Schemas['ResolveIssue'] {
  switch (body.action) {
    case 'confirm':
      return { resolution: 'confirmed_mask' };
    case 'edit':
      return { resolution: 'corrected', corrected_text: body.text };
    case 'drop':
      return { resolution: 'page_dropped' };
    case 'correct':
      return { resolution: 'value_fixed', corrected_text: body.value };
  }
}

/** POST /v1/quality-issues/{id}:resolve. */
export const resolveQualityIssue = async (id: string, body: ResolveIssue) => {
  await ok(
    api.POST('/v1/quality-issues/{id}:resolve', {
      params: { path: { id } },
      body: resolutionOf(body),
    }),
  );
  return { status: 'resolved' as const };
};

/* ─── Sức khoẻ kho tài liệu (RG-09, DI-21) ────────────────────────────── */

export type DocumentHealth = Schemas['DocumentHealth'];

/** GET /v1/document-health: the Data Space's corpus in counts, or one collection's. */
export const getDocumentHealth = (collectionId?: string): Promise<DocumentHealth> =>
  ok(
    api.GET('/v1/document-health', {
      params: { query: collectionId ? { collection_id: collectionId } : {} },
    }),
  );

/* ─── Hiệu lực văn bản (UC-05-05) ─────────────────────────────────────── */

/**
 * "Dòng thời gian hiệu lực" as the validity screen draws it. A2's versions give the timeline and
 * the status; the owner, the impact on answers, the agent's finding and its proposed relation are
 * PROPOSAL (empty without them), and only the person in charge confirms (UC-05-05).
 */
export interface DocumentValidity {
  document_id: Uuid;
  title: string;
  status: { tone: SignalTone; text: string };
  /** "Người phụ trách: Ngô Thanh Bình (Pháp chế) · agent phát hiện văn bản thay thế ngày 02/09" */
  owner_text: string | null;
  timeline: { date_text: string; text: string; change: boolean }[];
  impact: { subject: string; effect: string }[];
  finding: { text: string; footnote: string } | null;
  /** the relation the agent proposed; null once confirmed. */
  pending: { superseded_by: Uuid; superseded_by_title: string; valid_to: string } | null;
  /**
   * The open document_validity proposal about this document, as the caller's Cần bạn lists it:
   * confirming is accepting it (POST /v1/proposals/{id}:decide). null when none waits.
   */
  proposal?: { id: Uuid; text: string } | null;
  /** whether the caller is the person in charge, who alone can confirm (UC-05-05). */
  can_confirm: boolean;
}

type VersionsWire = Page<Schemas['DocumentView']> & { display?: DocumentValidity };

/** The document's versions in time order, each one a step of the timeline. */
function readValidity(id: string, versions: Schemas['DocumentView'][]): DocumentValidity {
  const today = new Date().toISOString().slice(0, 10);
  const current = versions.find((v) => v.id === id) ?? versions[0];
  const name = (v: Schemas['DocumentView']) => v.title ?? v.file_name;
  const ended = current?.effective_to != null && current.effective_to < today;
  const steps = [...versions]
    .sort((a, b) =>
      (a.effective_from ?? a.created_at).localeCompare(b.effective_from ?? b.created_at),
    )
    .flatMap((v) => [
      {
        at: v.effective_from ?? v.created_at,
        text: [name(v), v.doc_no, v.effective_from && 'có hiệu lực'].filter(Boolean).join(' · '),
        change: v.id !== id,
      },
      ...(v.effective_to
        ? [{ at: v.effective_to, text: `${name(v)} hết hiệu lực`, change: v.id === id }]
        : []),
    ]);
  return {
    document_id: id,
    title: current ? name(current) : '',
    status: ended
      ? { tone: 'warning', text: 'Hết hiệu lực' }
      : { tone: 'success', text: 'Đang hiệu lực' },
    owner_text: null,
    timeline: steps.map((e) => ({ date_text: ddmmyyyy(e.at), text: e.text, change: e.change })),
    impact: [],
    finding: null,
    pending: null,
    can_confirm: false,
  };
}

export const getValidity = async (id: string): Promise<DocumentValidity> => {
  const raw = await ok<VersionsWire>(
    api.GET('/v1/documents/{id}/versions', { params: { path: { id } } }),
  );
  if (raw.display) return raw.display;
  const validity = readValidity(id, raw.items);
  // The inbox lists only what the caller may decide: a proposal found there is theirs to confirm.
  const proposals = await openValidityProposals().catch(
    (): Schemas['ProposalDetail'][] => [],
  );
  const proposal = proposals.find((p) => p.target_ref === id);
  if (!proposal) return validity;
  const diff = (proposal.diff ?? {}) as { excerpt?: unknown; detected?: unknown };
  return {
    ...validity,
    proposal: { id: proposal.id, text: proposal.title },
    can_confirm: true,
    finding:
      diff.detected === true && typeof diff.excerpt === 'string' && diff.excerpt
        ? { text: diff.excerpt, footnote: 'Trích đoạn agent dựa vào · chờ duyệt' }
        : null,
  };
};

/** Accepting the open document_validity proposal: worker-agent then applies the change. */
export const decideValidityProposal = (proposalId: string) =>
  ok(
    api.POST('/v1/proposals/{id}:decide', {
      params: { path: { id: proposalId } },
      body: { decision: 'accept' } satisfies Schemas['ProposalDecision'],
    }),
  );

/*
 * "Sửa quan hệ" as A2's PATCH /v1/documents/{id}: the replacing document records what it
 * supersedes, and the replaced one ends its validity the day before.
 */
export const setSupersession = async (
  id: string,
  body: { superseded_by: string; valid_to: string },
) => {
  await ok(
    api.PATCH('/v1/documents/{id}', {
      params: { path: { id: body.superseded_by } },
      body: {
        supersedes_id: id,
      } satisfies Schemas['DocumentPatch'],
    }),
  );
  await ok(
    api.PATCH('/v1/documents/{id}', {
      params: { path: { id } },
      body: {
        effective_to: body.valid_to,
      } satisfies Schemas['DocumentPatch'],
    }),
  );
};

/* ─── Trả lời từ tài liệu (UC-05-04) ──────────────────────────────────── */

export interface Citation {
  n: number;
  document_id: Uuid;
  title: string;
  /** "Điều 10, khoản 3 · trang 14" */
  locator: string;
  page: number;
  validity: { tone: SignalTone; text: string };
  /** a superseded source is only cited to say so, never as the basis. */
  superseded: boolean;
  quote: string;
}

/** A question answered from documents (UC-05-04), as the answer page draws it. */
export interface DocumentAnswer {
  id: Uuid;
  question: string;
  /** "Tìm trong: bộ sưu tập đã chọn" */
  scope_text: string;
  /** the answer, with [n] markers when the agent put them, that refer to `citations`. */
  answer: string;
  /** nothing readable answers it: the answer says so and has no citations. */
  not_found: boolean;
  citations: Citation[];
  /** "Agent Tài liệu · 2 nguồn · 3,4 giây" */
  meta_text: string;
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/** Waits for the question's answer: GET /v1/questions/{id} names it once worker-agent is done. */
async function answerOf(questionId: string, pollMs: number): Promise<Schemas['AnswerView']> {
  for (let attempt = 0; attempt < 150; attempt++) {
    const q = await ok<Schemas['QuestionView']>(
      api.GET('/v1/questions/{id}', { params: { path: { id: questionId } } }),
    );
    if (q.answer_id)
      return ok<Schemas['AnswerView']>(
        api.GET('/v1/answers/{id}', { params: { path: { id: q.answer_id } } }),
      );
    if (q.status === 'failed' || q.status === 'cancelled')
      throw new Error('Câu hỏi không được trả lời.');
    await sleep(pollMs);
  }
  throw new Error('Chưa có câu trả lời, hãy thử lại sau.');
}

/** One entry of qa.answer.citations as worker-agent writes it (documents/answer.py). */
interface AnswerCitationWire {
  n: number;
  chunk_id: Uuid;
  document_id: Uuid;
  document_title: string | null;
  doc_no: string | null;
  section_path: string | null;
  page_from: number;
  effective_from: string | null;
  effective_to: string | null;
  superseded_by: string | null;
  quote: string;
}

function citationOf(c: AnswerCitationWire, today: string): Citation {
  const ended = c.effective_to !== null && c.effective_to < today;
  return {
    n: c.n,
    document_id: c.document_id,
    title: c.document_title ?? c.doc_no ?? 'Tài liệu',
    locator: [c.section_path, `trang ${c.page_from}`].filter(Boolean).join(' · '),
    page: c.page_from,
    validity: c.superseded_by
      ? { tone: 'warning', text: `Đã được thay thế bởi ${c.superseded_by}` }
      : ended
        ? { tone: 'warning', text: `Hết hiệu lực ${ddmmyyyy(c.effective_to!)}` }
        : c.effective_from && c.effective_from > today
          ? { tone: 'info', text: `Hiệu lực từ ${ddmmyyyy(c.effective_from)}` }
          : { tone: 'success', text: 'Đang hiệu lực' },
    superseded: Boolean(c.superseded_by) || ended,
    quote: c.quote,
  };
}

/*
 * A2 has no answer-from-documents resource: the question goes to Hỏi đáp (POST /v1/questions,
 * UC-05-04 is one of its use cases). worker-agent retrieves over every collection the reader may
 * read and writes the answer with its citations, each checked against the passage it names, so
 * the page shows exactly what the answer rests on. No purpose is declared: a purpose limits the
 * search to collections of that purpose (BR-59).
 */
export const askDocuments = async (body: { question: string }): Promise<DocumentAnswer> => {
  const started = Date.now();
  const accepted = await ok<Schemas['QuestionAccepted']>(
    api.POST('/v1/questions', {
      body: {
        text: body.question,
        knowledge_mode: 'latest',
        stream: false,
      } satisfies Schemas['QuestionCreate'],
    }),
  );
  const answer = await answerOf(accepted.question_id, accepted.poll_after_ms ?? 1000);
  const today = new Date().toISOString().slice(0, 10);
  const wire = (answer.kind === 'document' ? answer.citations : []) as AnswerCitationWire[] | null;
  const citations = (wire ?? []).map((c) => citationOf(c, today));
  const seconds = ((answer.latency_ms ?? Date.now() - started) / 1000).toFixed(1).replace('.', ',');
  return {
    id: answer.id,
    question: body.question,
    scope_text: 'Tìm trong: mọi bộ sưu tập bạn được đọc',
    answer: answer.text,
    not_found: answer.kind === 'refusal' || citations.length === 0,
    citations,
    meta_text: `${answer.agent_name ?? 'Agent Tài liệu'} · ${citations.length} nguồn · ${seconds} giây`,
  };
};

/* ─── Lược đồ trích xuất (UC-05-06) ───────────────────────────────────── */

export interface SchemaField {
  name: string;
  /** "text", "text · PII", "số", "danh mục", "bảng", "văn bản" */
  type_label: string;
  description: string;
  required: boolean;
  /** share right on the sample, 0..1; null before a test. */
  accuracy: number | null;
  /** ok, below the schema's threshold, or a field new in this version. */
  accuracy_state: 'ok' | 'low' | 'new';
  target_column: string;
}

/**
 * The screen's schema, read from A2 ExtractionSchemaView (GET /v1/extraction-schemas and /{id}):
 * the collection is joined by id, the output is the target dataset when one is set. What A2 does
 * not hold (the agent's proposal text, the sample size) is null.
 */
export interface ExtractionSchema {
  id: Uuid;
  collection: { id: Uuid; name: string };
  version: number;
  status: 'draft' | 'testing' | 'active' | 'superseded';
  /** "Agent Tài liệu đề xuất v2 từ 20 tệp mẫu: …"; PROPOSAL, null from A2. */
  proposal_text: string | null;
  fields: SchemaField[];
  /** null while the schema has no target dataset. */
  output: {
    table: string;
    /** "18.400 dòng · cập nhật mỗi giờ · nguồn có cấu trúc cấp 2" */
    rows_text: string;
    used_by: string;
    sample_text: string | null;
    core_diff_text: string | null;
  } | null;
  /** the sample size of :test; null when the worker picks the sample (A2's default). */
  test_size: number | null;
}

type SchemaWire = Schemas['ExtractionSchemaView'] & { display?: ExtractionSchema };
type ExtractionFieldWire = {
  name?: unknown;
  type?: unknown;
  required?: unknown;
  pii?: unknown;
  target_column?: unknown;
  description?: unknown;
  /** type "list": the columns of its rows, a table of their own (DA-09). */
  items?: unknown;
};

/** BR-110: a required field is activated at 95% sample accuracy or more. */
const ACTIVATION_ACCURACY = 0.95;
const TYPE_LABEL: Record<string, string> = {
  number: 'số',
  numeric: 'số',
  integer: 'số',
  date: 'ngày',
  category: 'danh mục',
  table: 'bảng',
  long_text: 'văn bản',
};

/** sample_accuracy holds a share per field name, as a number or {accuracy}. */
const accuracyOf = (measured: Record<string, unknown>, name: string): number | null => {
  const raw = measured[name];
  const value = raw && typeof raw === 'object' ? (raw as { accuracy?: unknown }).accuracy : raw;
  const n = typeof value === 'string' ? Number(value) : value;
  return typeof n === 'number' && Number.isFinite(n) ? n : null;
};

const datasetOutput = (
  dataset: Schemas['DatasetDetail'],
  fields: SchemaField[],
): NonNullable<ExtractionSchema['output']> => {
  const measured = fields.flatMap((f) => (f.accuracy === null ? [] : [f.accuracy]));
  const mean = measured.length ? measured.reduce((a, b) => a + b, 0) / measured.length : null;
  return {
    table: `${dataset.schema_name}.${dataset.table_name}`,
    rows_text:
      dataset.row_estimate === null || dataset.row_estimate === undefined
        ? 'Chưa có dòng nào'
        : `${formatNumber(dataset.row_estimate)} dòng`,
    used_by: '',
    sample_text:
      mean === null
        ? null
        : `${measured.length} trường đã đo · độ chính xác TB ${formatPercent(mean)}`,
    core_diff_text: null,
  };
};

function readSchema(
  raw: SchemaWire,
  collections: Map<string, string>,
  dataset: Schemas['DatasetDetail'] | null,
): ExtractionSchema {
  if (raw.display) return raw.display;
  const measured = (
    raw.sample_accuracy && typeof raw.sample_accuracy === 'object' ? raw.sample_accuracy : {}
  ) as Record<string, unknown>;
  const fields = (Array.isArray(raw.fields) ? (raw.fields as ExtractionFieldWire[]) : []).map(
    (f) => {
      const name = String(f.name ?? '');
      const type = String(f.type ?? '');
      const accuracy = accuracyOf(measured, name);
      const items = Array.isArray(f.items)
        ? (f.items as { name?: unknown }[]).map((i) => String(i?.name ?? '')).filter(Boolean)
        : [];
      return {
        name,
        type_label: items.length
          ? `danh sách: ${items.join(', ')}`
          : `${TYPE_LABEL[type] ?? type}${f.pii ? ' · PII' : ''}`,
        description: typeof f.description === 'string' ? f.description : '',
        required: f.required === true,
        accuracy,
        accuracy_state: accuracy !== null && accuracy < ACTIVATION_ACCURACY ? 'low' : 'ok',
        target_column: typeof f.target_column === 'string' ? f.target_column : name,
      } satisfies SchemaField;
    },
  );
  return {
    id: raw.id,
    collection: {
      id: raw.collection_id,
      name: collections.get(raw.collection_id) ?? 'Bộ sưu tập',
    },
    version: raw.version,
    status: raw.status as ExtractionSchema['status'],
    proposal_text: null,
    fields,
    output: dataset ? datasetOutput(dataset, fields) : null,
    test_size: null,
  };
}

const collectionNames = async () =>
  new Map<string, string>(
    ((await listCollections().catch(() => null))?.items ?? []).map((c) => [c.id, c.name]),
  );

export const listSchemas = async (): Promise<Page<ExtractionSchema>> => {
  const [page, names] = await Promise.all([
    ok<Page<SchemaWire>>(api.GET('/v1/extraction-schemas', { params: { query: ALL } })),
    collectionNames(),
  ]);
  return { ...page, items: page.items.map((raw) => readSchema(raw, names, null)) };
};

const readSchemaWire = (id: string, signal?: AbortSignal) =>
  ok<SchemaWire>(api.GET('/v1/extraction-schemas/{id}', { params: { path: { id } }, signal }));

/** The schema with its collection's name and, when set, its target dataset. */
const schemaOf = async (raw: SchemaWire, names?: Map<string, string>) => {
  const [collections, dataset] = await Promise.all([
    names ?? collectionNames(),
    raw.display || !raw.target_dataset_id
      ? null
      : ok<Schemas['DatasetDetail']>(
          api.GET('/v1/datasets/{id}', { params: { path: { id: raw.target_dataset_id } } }),
        ).catch(() => null),
  ]);
  return readSchema(raw, collections, dataset);
};

export const getSchema = async (id: string): Promise<ExtractionSchema> => {
  const [raw, names] = await Promise.all([readSchemaWire(id), collectionNames()]);
  return schemaOf(raw, names);
};

/**
 * POST /v1/extraction-schemas/{id}:test — 202: the schema turns `testing` and its
 * sample_accuracy is cleared; the sample run goes on in the background (waitForSchemaTest).
 */
export const testSchema = async (id: string) =>
  ok<Schemas['services__api__modules__document__schemas__Accepted']>(
    api.POST('/v1/extraction-schemas/{id}:test', { params: { path: { id } }, body: {} }),
  );

const SCHEMA_TEST_WAIT_MS = 10 * 60_000;
const schemaTestAborted = () => new DOMException('Đã dừng theo dõi lượt chạy thử.', 'AbortError');

/**
 * :test's Location is the schema itself: it is read again until the run has measured the
 * sample (sample_accuracy set) or the schema left `testing`, for at most ten minutes; the last
 * read is answered either way, so a run still going shows as testing.
 */
export const waitForSchemaTest = async (
  id: string,
  options: { signal?: AbortSignal; every?: number } = {},
): Promise<ExtractionSchema> => {
  const { signal, every = 3000 } = options;
  for (let waited = 0; ; waited += every) {
    if (signal?.aborted) throw schemaTestAborted();
    const raw = await readSchemaWire(id, signal);
    const done = raw.status !== 'testing' || raw.sample_accuracy != null;
    if (done || waited >= SCHEMA_TEST_WAIT_MS) return schemaOf(raw);
    await new Promise<void>((resolve, reject) => {
      const timer = setTimeout(() => {
        signal?.removeEventListener('abort', stop);
        resolve();
      }, every);
      const stop = () => {
        clearTimeout(timer);
        reject(schemaTestAborted());
      };
      signal?.addEventListener('abort', stop, { once: true });
    });
  }
};

/** POST /v1/extraction-schemas/{id}:activate — publish this version. */
export const activateSchema = async (id: string) =>
  ok<Schemas['ExtractionSchemaView']>(
    api.POST('/v1/extraction-schemas/{id}:activate', { params: { path: { id } } }),
  );

/* ─── Hộp thoại: upload, createCollection, suggestCollection ─────────── */

/** POST /v1/collections. Sources and extraction schemas are configured after creation. */
export interface NewCollection {
  name: string;
  file_types: string;
  purpose: string;
  pii_policy?: 'mask' | 'keep_for_authorized' | 'reject';
  retention_days?: number;
}

/** "Hợp đồng tín dụng" → "hop_dong_tin_dung" (document.collection.code). */
const codeOf = (name: string) =>
  name
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[đĐ]/g, 'd')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 60) || 'collection';

type MediaKind = NonNullable<Schemas['CollectionCreate']['media_kinds']>[number];
const MEDIA: MediaKind[] = ['pdf', 'image', 'docx', 'xlsx', 'text', 'email', 'audio', 'html'];

/** The kinds named in "PDF, ảnh, Word" as media kinds; none named takes every kind. */
const mediaOf = (fileTypes: string): MediaKind[] => {
  const text = fileTypes.toLowerCase();
  const words: Record<MediaKind, string[]> = {
    pdf: ['pdf'],
    image: ['ảnh', 'image', 'jpg', 'png', 'scan'],
    docx: ['word', 'docx', 'doc'],
    xlsx: ['excel', 'xlsx', 'bảng tính'],
    text: ['txt', 'markdown', 'văn bản thuần'],
    email: ['email', 'thư', 'mail'],
    audio: ['ghi âm', 'audio', 'cuộc gọi', 'mp3', 'wav'],
    html: ['html', 'web'],
  };
  return MEDIA.filter((m) => words[m].some((w) => text.includes(w)));
};

/**
 * POST /v1/collections (CollectionCreate). A source is bound separately through
 * POST /v1/document-sources, and an extraction schema is created after sample documents exist.
 */
export const createCollection = async (body: NewCollection) => {
  const media = mediaOf(body.file_types);
  const created = await ok<Schemas['CollectionView']>(
    api.POST('/v1/collections', {
      body: {
        code: codeOf(body.name),
        name: body.name,
        purpose: body.purpose,
        ...(media.length ? { media_kinds: media } : {}),
        ...(body.pii_policy ? { pii_policy: body.pii_policy } : {}),
        ...(body.retention_days ? { retention_days: body.retention_days } : {}),
      } satisfies Schemas['CollectionCreate'],
    }),
  );
  return { id: created.id, name: created.name };
};

export type PiiPolicy = 'mask' | 'mask_and_review' | 'none';

/**
 * POST /v1/documents: multipart, one file per request (A2). A file already in the collection
 * answers with that document instead of 202 — its status is not "received" — and counts as
 * skipped. The schema and the PII policy belong to the collection, not to the upload.
 */
export const uploadDocuments = async (body: {
  collection_id: string;
  schema_id: string | null;
  pii: PiiPolicy;
  files: File[];
}) => {
  const results = await Promise.all(
    body.files.map((file) => {
      const form = new FormData();
      form.append('collection_id', body.collection_id);
      form.append('file', file, file.name);
      return v1Upload<Schemas['services__api__modules__document__schemas__Accepted']>(
        '/documents',
        form,
      );
    }),
  );
  const accepted = results.filter((r) => r.status === 'received').length;
  return { accepted, skipped: results.length - accepted };
};

import { api, ok, pathId, v1Send, type Page } from './client';
import type { components } from './schema';
import { DOCUMENT_STATUS, type Tone } from './sources';

type Schemas = components['schemas'];
export type CollectionView = Schemas['CollectionView'];
export type MediaKind = NonNullable<Schemas['CollectionCreate']['media_kinds']>[number];
export type PiiPolicy = NonNullable<Schemas['CollectionCreate']['pii_policy']>;

const ALL = { page_size: 500 };

export const MEDIA_LABEL: Record<MediaKind, string> = {
  pdf: 'PDF',
  image: 'Ảnh',
  docx: 'Word',
  xlsx: 'Excel',
  text: 'Văn bản',
  email: 'Thư điện tử',
  audio: 'Ghi âm',
  html: 'Trang web',
};

export const PII_LABEL: Record<PiiPolicy, string> = {
  mask: 'Che dữ liệu cá nhân',
  keep_for_authorized: 'Giữ cho người có quyền xem',
  reject: 'Từ chối tệp có dữ liệu cá nhân',
};

export const STEP_LABEL: Record<string, string> = {
  queued: 'Chờ xử lý',
  reading_pages: 'Đọc trang',
  chunking: 'Cắt đoạn',
  indexing: 'Lập chỉ mục',
  quality_review: 'Chờ người xem',
  done: 'Xong',
  failed: 'Lỗi',
  removed: 'Đã gỡ',
};

/** One document of the library, as GET /v1/documents lists it, said for the table. */
export interface LibraryDocument {
  id: string;
  collection_id: string;
  title: string;
  file_name: string;
  media: string;
  media_label: string;
  doc_no: string | null;
  status: { value: string; tone: Tone; text: string };
  /** The running step and how far it got, while the document is not ready yet. */
  running: { step: string; share: number } | null;
  validity: { text: string; tone: Tone; value: 'current' | 'ended' | 'future' } | null;
  issued_on: string | null;
  effective_from: string | null;
  effective_to: string | null;
  page_count: number | null;
  size_bytes: number;
  supersedes_id: string | null;
  /** The file's hash: a knowledge page citing it records which content it read. */
  sha256: string;
  error: string | null;
  updated_at: string;
}

const ddmmyyyy = (iso: string) => iso.slice(0, 10).split('-').reverse().join('/');

function validityOf(from: string | null, to: string | null, today: string) {
  if (to && to < today)
    return { text: `Hết hiệu lực ${ddmmyyyy(to)}`, tone: 'idle', value: 'ended' } as const;
  if (from && from > today)
    return { text: `Từ ${ddmmyyyy(from)}`, tone: 'info', value: 'future' } as const;
  if (to) return { text: `Đến ${ddmmyyyy(to)}`, tone: 'success', value: 'current' } as const;
  if (from) return { text: `Từ ${ddmmyyyy(from)}`, tone: 'success', value: 'current' } as const;
  return null;
}

/** How far pre-processing got: pages read, then chunks indexed, as one share. */
export function progressShare(p: Schemas['Progress']): number {
  const pages = p.pages_total ? p.pages_read / p.pages_total : 0;
  const chunks = p.chunks ? p.chunks_indexed / p.chunks : 0;
  return Math.min(1, (pages + chunks) / 2);
}

function readLibraryDocument(raw: Schemas['DocumentListItem']): LibraryDocument {
  const today = new Date().toISOString().slice(0, 10);
  const status = DOCUMENT_STATUS[raw.status] ?? { tone: 'idle' as const, text: raw.status };
  const running = raw.status === 'received' || raw.status === 'processing';
  return {
    id: raw.id,
    collection_id: raw.collection_id,
    title: raw.title ?? raw.file_name,
    file_name: raw.file_name,
    media: raw.media,
    media_label: MEDIA_LABEL[raw.media as MediaKind] ?? raw.media,
    doc_no: raw.doc_no,
    status: { value: raw.status, ...status },
    running: running
      ? { step: STEP_LABEL[raw.step] ?? raw.step, share: progressShare(raw.progress) }
      : null,
    validity: validityOf(raw.effective_from, raw.effective_to, today),
    issued_on: raw.issued_on,
    effective_from: raw.effective_from,
    effective_to: raw.effective_to,
    page_count: raw.page_count,
    size_bytes: raw.size_bytes,
    supersedes_id: raw.supersedes_id,
    sha256: raw.sha256,
    error: raw.error,
    updated_at: raw.updated_at,
  };
}

/** Every document of the Data Space that is not removed; the page filters and pages them. */
/** Every document of the Data Space that is not removed, page after page; the screen pages them. */
export const listLibraryDocuments = async (): Promise<Page<LibraryDocument>> => {
  const items: LibraryDocument[] = [];
  let page_token: string | undefined;
  do {
    const page = await ok(api.GET('/v1/documents', { params: { query: { ...ALL, page_token } } }));
    items.push(...page.items.filter((raw) => raw.status !== 'removed').map(readLibraryDocument));
    page_token = page.next_page_token || undefined;
  } while (page_token);
  return { items, next_page_token: '' };
};

export const listLibraryCollections = async (): Promise<CollectionView[]> =>
  (await ok(api.GET('/v1/collections', { params: { query: ALL } }))).items;

/** Read first: the PATCH sends this read's ETag, so an edit over someone else's is refused (412). */
export const getCollectionView = (id: string) =>
  ok(api.GET('/v1/collections/{id}', { params: { path: { id } } }));

export const updateCollection = (id: string, body: Schemas['CollectionPatch']) =>
  ok(api.PATCH('/v1/collections/{id}', { params: { path: { id } }, body }));

export const createCollection = (body: Schemas['CollectionCreate']) =>
  ok(api.POST('/v1/collections', { body }));

/** Soft delete: the document leaves search and the library; its original file is kept. */
export const removeDocument = (id: string) => v1Send('DELETE', `/documents/${pathId(id)}`);

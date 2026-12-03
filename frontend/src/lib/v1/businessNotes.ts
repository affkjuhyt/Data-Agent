import { type Page, api, ok } from './client';
import type { components } from './schema';

/*
 * The Data Space's business notes (AN-07, GET/POST /v1/business-notes): a target, a season, an
 * internal rule, how the company names a thing. Every question of the space reads the active ones
 * (worker_agent/agentic/notes.py) to judge a number instead of reading it blind. A note for the
 * whole space waits for its steward; a person's own note is theirs. Approval, edits and deletion go
 * through /v1/memories/{id}, the same rows an agent's shared memory uses.
 */

type Schemas = components['schemas'];

export type NoteKind = 'domain_context' | 'decision' | 'data_insight' | 'preference';
export type NoteScope = 'data_space' | 'user';
export type NoteStatus = 'pending_review' | 'active' | 'disabled' | 'conflict';

export interface BusinessNote {
  id: string;
  scope: NoteScope;
  kind: NoteKind;
  content: string;
  status: NoteStatus;
  expires_at: string | null;
  updated_at: string;
}

export const NOTE_KIND_TEXT: Record<NoteKind, string> = {
  domain_context: 'Bối cảnh, mùa vụ',
  decision: 'Mục tiêu, quy định',
  data_insight: 'Lưu ý về dữ liệu',
  preference: 'Cách trình bày',
};

const read = (raw: Schemas['MemoryView']): BusinessNote => ({
  id: raw.id,
  scope: raw.scope === 'user' ? 'user' : 'data_space',
  kind: raw.kind as NoteKind,
  content: raw.content,
  status: raw.status as NoteStatus,
  expires_at: raw.expires_at ?? null,
  updated_at: raw.updated_at,
});

export async function listBusinessNotes(): Promise<BusinessNote[]> {
  const page = await ok<Page<Schemas['MemoryView']>>(
    api.GET('/v1/business-notes', { params: { query: { page_size: 200 } } }),
  );
  return page.items.map(read);
}

export async function addBusinessNote(body: {
  content: string;
  kind: NoteKind;
  scope: NoteScope;
}): Promise<BusinessNote> {
  return read(
    await ok<Schemas['MemoryView']>(
      api.POST('/v1/business-notes', {
        body: body satisfies Schemas['BusinessNoteCreate'],
      }),
    ),
  );
}

export async function setNoteStatus(id: string, status: NoteStatus): Promise<BusinessNote> {
  return read(
    await ok<Schemas['MemoryView']>(
      api.PATCH('/v1/memories/{id}', { params: { path: { id } }, body: { status } }),
    ),
  );
}

export const deleteBusinessNote = (id: string) =>
  ok<void>(api.DELETE('/v1/memories/{id}', { params: { path: { id } } }));

/** The notes every question reads now: the space's approved ones and the person's own. */
export const inUse = (notes: BusinessNote[]) => notes.filter((n) => n.status === 'active');

/** What the agent remembered of the caller in this Data Space (GET /v1/me/memories). */
export interface RememberedFact {
  id: string;
  kind: string;
  content: string;
  times: number;
  last_seen_at: string;
}

export const REMEMBERED_KIND_TEXT: Record<string, string> = {
  preference: 'Cách trình bày',
  definition: 'Định nghĩa của bạn',
  fact: 'Về công việc của bạn',
  feedback: 'Bạn đã sửa agent',
};

export async function listMyMemories(): Promise<RememberedFact[]> {
  const page = await ok<Page<Schemas['MemoryFactView']>>(
    api.GET('/v1/me/memories', { params: { query: { page_size: 200 } } }),
  );
  return page.items;
}

export const forgetMyMemory = (id: string) =>
  ok<void>(api.DELETE('/v1/me/memories/{id}', { params: { path: { id } } }));

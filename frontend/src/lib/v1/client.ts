import { createParser } from 'eventsource-parser';
import createClient, { type Middleware } from 'openapi-fetch';
import keycloak from '../keycloak';
import { setting } from '../runtimeConfig';
import type { paths } from './schema';

/*
 * Client of the v1 API of the system design ("Đặc tả API", A1): https://{host}/v1, JSON in
 * snake_case, bearer token from Keycloak, X-Data-Space for resources that belong to a Data
 * Space, cursor lists {items, next_page_token}, errors as application/problem+json (RFC 9457).
 *
 * Every request goes through one openapi-fetch client typed by schema.ts (`make api-types`):
 * `api.GET('/v1/…/{id}', …)` checks the path, its parameters and the body against the api's
 * OpenAPI, and the middleware below adds the headers and turns a failure into a V1Error, so a
 * call either resolves with the body or rejects. v1Get/v1Send are the same client for the
 * modules not yet written against the typed paths.
 *
 * In development `VITE_MOCK_V1=1` answers these calls from src/mocks (MSW) until the backend
 * serves them; nothing here knows about the mock.
 */
const ORIGIN = setting('VITE_API_URL') ?? 'http://localhost:30100';
/** The path every v1 request starts with, behind a gateway that may mount the api under a prefix. */
const ROOT = `${new URL(ORIGIN).pathname.replace(/\/$/, '')}/v1`;

/** A1.4: one page of a list. An empty next_page_token means the last page. */
export interface Page<T> {
  items: T[];
  next_page_token: string;
}

/** A1.7: the problem+json body, kept whole so a screen can branch on `code`. */
/**
 * PROPOSAL, for "v3.1 · Trạng thái · Thiếu quyền" (2076:5267): a 403 on a read says what was
 * refused, whose it is, and which access levels may be asked for — never the data itself.
 */
export interface ForbiddenAccess {
  title: string;
  detail: string;
  data_space_id: string;
  owner_name: string;
  options: { capability: 'view_aggregate' | 'view_detail' | 'ask' | 'run_agent'; label: string }[];
  /** The context the request came from, to prefill its reason. */
  reason_hint: string;
  /** What the agent can still answer meanwhile, or null. */
  fallback_text: string | null;
}

export class V1Error extends Error {
  readonly status: number;
  readonly code: string;
  readonly traceId?: string;
  readonly access?: ForbiddenAccess;
  /** The field of the first error, which tells two refusals with one code apart. */
  readonly field?: string;

  constructor(
    status: number,
    code: string,
    detail: string,
    traceId?: string,
    access?: ForbiddenAccess,
    field?: string,
  ) {
    super(detail);
    this.name = 'V1Error';
    this.status = status;
    this.code = code;
    this.traceId = traceId;
    this.access = access;
    this.field = field;
  }
}

/*
 * Ids reach the API paths from the URL (/agents/run/<id>, ?request=<id>), so they are untrusted: an id
 * like "../../admin/users" (or "%2e%2e", which URL parsing also treats as "..") would send the
 * bearer token to another endpoint. Ids are UUIDv7 or business codes (A1.1), so anything other
 * than letters, digits, "-" and "_" is refused before a request is made.
 */
const SAFE_ID = /^[A-Za-z0-9_-]{1,128}$/;

export function pathId(id: string): string {
  if (!SAFE_ID.test(id))
    throw new V1Error(400, 'invalid_request', 'Đường dẫn chứa mã không hợp lệ.');
  return id;
}

/*
 * The second line of defence, for a module that forgets pathId(): every path is checked before
 * the request is built. A blacklist of "..", %2e and backslash was not enough — the URL parser
 * strips tabs and newlines (".\t." becomes ".."), and a server that decodes twice turns %252e
 * into a dot — so a path is accepted only when every segment is a plain name, optionally with a
 * ":verb" action (A1), the same alphabet as pathId(). Queries go in `query`.
 */
const SAFE_SEGMENT = /^[A-Za-z0-9_-]{1,128}(:[a-z][a-z-]{0,63})?$/;

function safePath(path: string): string {
  const segments = path.split('/');
  if (
    segments[0] !== '' ||
    segments.length < 2 ||
    !segments.slice(1).every((s) => SAFE_SEGMENT.test(s))
  ) {
    throw new V1Error(400, 'invalid_request', 'Đường dẫn API không hợp lệ.');
  }
  return path;
}

let dataSpace: string | null = null;

/** The Data Space the user works in (the app sidebar's menu); null = the whole organisation. */
export function setDataSpace(id: string | null) {
  dataSpace = id;
}

/** The Data Space set above, for the bodies that carry data_space_id as well as the header. */
export const currentDataSpace = () => dataSpace;

type Query = Record<string, string | number | boolean | undefined | null>;

/**
 * An empty value means "not filtered", so it is left out rather than sent as `key=`. A list is
 * one `key=` per item (`id=a&id=b`), which is how the api reads a list parameter; joined into
 * one string it would arrive as a single, malformed value.
 */
function serializeQuery(query: Record<string, unknown>): string {
  const params = new URLSearchParams();
  const filled = (value: unknown) => value !== undefined && value !== null && value !== '';
  Object.entries(query).forEach(([key, value]) => {
    if (Array.isArray(value)) value.filter(filled).forEach((v) => params.append(key, String(v)));
    else if (filled(value)) params.set(key, String(value));
  });
  return params.toString();
}

async function failure(res: Response): Promise<V1Error> {
  try {
    const body = await res.json();
    return new V1Error(
      res.status,
      body.code ?? 'unknown',
      body.detail ?? body.title ?? res.statusText,
      body.trace_id,
      res.status === 403 ? body.access : undefined,
      body.errors?.[0]?.field,
    );
  } catch {
    return new V1Error(res.status, 'unknown', res.statusText);
  }
}

/*
 * DF-18 (A1.5, AUD-09): the api refuses a PATCH of a context asset without If-Match (428) and one
 * over a version someone else changed (412). The ETag of the last GET of each path is kept, and a
 * PATCH of that path sends it (a POST to an entity's /parts sends the entity's); a write forgets it, so the next edit reads again. A PATCH of a
 * path this tab never read reads it first: the server's check then guards the edit from that read.
 */
const etags = new Map<string, string>();
// Paths below ROOT (which ends in /v1), as kernel/etag.py REQUIRED lists them.
const IF_MATCH_REQUIRED =
  /^\/(pipelines|data-products|datasets|metrics|entities|workspaces|sources|connections|collections|agents|agent-templates|business-conditions)\/[^/:]+$/;

/** The path whose ETag a write is checked against: a PATCH's own, an entity's for its /parts. */
function guardedPath(method: string, path: string): string | null {
  if (method === 'PATCH') return path;
  if (method === 'POST') return /^(\/entities\/[^/:]+)\/parts$/.exec(path)?.[1] ?? null;
  return null;
}

async function readTag(request: Request, path: string): Promise<string | null> {
  const headers = new Headers({ Accept: 'application/json' });
  for (const name of ['Authorization', 'X-Data-Space']) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const url = `${new URL(request.url).origin}${ROOT}${path}`;
  const res = await globalThis.fetch(new Request(url, { headers }));
  return res.ok ? res.headers.get('ETag') : null;
}

// Told of every successful write, so the query cache (queryClient.ts) never outlives one. These
// POSTs only read (a query run, an explore query, a preview), and run on every shelf change.
const READ_POSTS = /^\/(query-runs|explore\/queries)$|:preview$/;
let written: () => void = () => undefined;
export function onWrite(listener: () => void): void {
  written = listener;
}

const v1Middleware: Middleware = {
  async onRequest({ request }) {
    const { pathname } = new URL(request.url);
    if (!pathname.startsWith(`${ROOT}/`))
      throw new V1Error(400, 'invalid_request', 'Đường dẫn API không hợp lệ.');
    safePath(pathname.slice(ROOT.length));
    const headers = request.headers;
    if (!headers.has('Accept')) headers.set('Accept', 'application/json');
    if (keycloak.token) headers.set('Authorization', `Bearer ${keycloak.token}`);
    if (dataSpace && !headers.has('X-Data-Space')) headers.set('X-Data-Space', dataSpace);
    if (request.method === 'POST' && !headers.has('Idempotency-Key'))
      headers.set('Idempotency-Key', crypto.randomUUID());
    const path = guardedPath(request.method, pathname.slice(ROOT.length));
    if (path && !headers.has('If-Match')) {
      const tag =
        etags.get(path) ?? (IF_MATCH_REQUIRED.test(path) ? await readTag(request, path) : null);
      if (tag) headers.set('If-Match', tag);
    }
    return request;
  },
  async onResponse({ request, response }) {
    const requested = new URL(request.url).pathname.slice(ROOT.length);
    const path = guardedPath(request.method, requested) ?? requested;
    if (response.ok) {
      const tag = response.headers.get('ETag');
      if (request.method === 'GET' && tag) etags.set(path, tag);
      else if (request.method !== 'GET') {
        etags.delete(path);
        if (!READ_POSTS.test(path)) written();
      }
      return undefined;
    }
    // A stale tag would refuse every retry: the next write reads the resource again.
    if (response.status === 412) etags.delete(path);
    const error = await failure(response);
    // A refused write is told once, app-wide (useForbiddenToast); a refused read is drawn by its screen.
    if (response.status === 403 && request.method !== 'GET')
      window.dispatchEvent(new CustomEvent('app:forbidden', { detail: error.message }));
    throw error;
  },
};

/*
 * A typed path's {id} is filled here, through pathId(): openapi-fetch would only percent-encode
 * it, which leaves "..", and new Request() resolves dot segments before the middleware sees the
 * URL — so the check has to happen while the value is still a value.
 */
function fillPath(pathname: string, params: Record<string, unknown>): string {
  return pathname.replace(/\{([^}]+)\}/g, (_, name: string) => pathId(String(params[name] ?? '')));
}

/*
 * A request is abandoned after 15 s, or 60 s for an upload, a download or a stream; the caller's
 * own signal (a closed screen) still aborts it sooner. The two are combined by hand because the
 * tests' jsdom AbortSignal has no any().
 */
function clientWithin(ms: number) {
  const client = createClient<paths>({
    baseUrl: ORIGIN,
    querySerializer: serializeQuery,
    pathSerializer: fillPath,
    // Looked up per request, not captured once: MSW replaces globalThis.fetch after this module loads.
    fetch: async (request) => {
      const deadline = new AbortController();
      const timer = setTimeout(
        () => deadline.abort(new DOMException('The request took too long.', 'TimeoutError')),
        ms,
      );
      const cancel = () => deadline.abort(request.signal.reason);
      if (request.signal.aborted) cancel();
      else request.signal.addEventListener('abort', cancel, { once: true });
      try {
        return await globalThis.fetch(request, { signal: deadline.signal });
      } finally {
        clearTimeout(timer);
        request.signal.removeEventListener('abort', cancel);
      }
    },
  });
  client.use(v1Middleware);
  return client;
}

export const api = clientWithin(15_000);
const slowApi = clientWithin(60_000);

/**
 * The body of a typed call. The middleware has already turned every failure into a V1Error, so
 * what is left is the success, which openapi-fetch still types as optional.
 */
export async function ok<T>(request: Promise<{ data?: T }>): Promise<T> {
  return (await request).data as T;
}

/**
 * The body of a typed call whose screen reads more than the api's schema says it answers — fields
 * marked PROPOSAL in types.ts, which only the mocks send so far. The path, parameters and body are
 * still checked; the answer is taken as T unchecked, as v1Get did. Each use is a known gap
 * between a screen and the api: when the api serves the fields, the call becomes ok().
 */
export async function okAs<T>(request: Promise<unknown>): Promise<T> {
  return ((await request) as { data?: unknown }).data as T;
}

type Method = 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';

/*
 * The untyped door into the same client, for paths built as strings. The casts are the price of
 * taking any path: openapi-fetch only accepts the literal paths of schema.ts.
 */
async function untyped<T>(
  method: Method,
  path: string,
  init: {
    query?: Query;
    body?: unknown;
    headers?: Record<string, string>;
    parseAs?: 'json' | 'text' | 'blob';
    signal?: AbortSignal;
    slow?: boolean;
  },
): Promise<T> {
  const { query, slow, ...rest } = init;
  const request = (slow ? slowApi : api).request as unknown as (
    method: Method,
    url: string,
    init: Record<string, unknown>,
  ) => Promise<{ data?: unknown }>;
  const { data } = await request(method, `/v1${safePath(path)}`, {
    ...rest,
    params: { query: query ?? {} },
  });
  return data as T;
}

export async function v1Get<T>(path: string, query?: Query): Promise<T> {
  return untyped<T>('GET', path, { query });
}

/** A file the api streams (an original, an export), on the 60 s deadline of a download. */
export const v1Blob = (path: string) => untyped<Blob>('GET', path, { parseAs: 'blob', slow: true });

export async function v1GetBlob(path: string): Promise<string> {
  return URL.createObjectURL(await v1Blob(path));
}

/** POST/PATCH/PUT/DELETE. `ifMatch` carries the ETag read before (A1.5); POST gets an idempotency key. */
export async function v1Send<T = unknown>(
  method: 'POST' | 'PATCH' | 'PUT' | 'DELETE',
  path: string,
  body?: unknown,
  options: { ifMatch?: string; query?: Query } = {},
): Promise<T> {
  return untyped<T>(method, path, {
    body,
    query: options.query,
    headers: options.ifMatch ? { 'If-Match': options.ifMatch } : undefined,
  });
}

/** POST multipart/form-data (a file upload); the browser sets the boundary, so no Content-Type here. */
export async function v1Upload<T = unknown>(
  path: string,
  form: FormData,
  options: { fileName?: string } = {},
): Promise<T> {
  return untyped<T>('POST', path, {
    body: form,
    headers: options.fileName ? { 'X-Upload-Filename': options.fileName } : undefined,
    slow: true,
  });
}

/** One Server-Sent Event; `id` is what Last-Event-ID resumes after (A1.6). */
interface V1Event {
  id?: string;
  event: string;
  data: string;
}

/**
 * GET a short Server-Sent Events stream and return its events once it ends — for streams that
 * send the state recorded so far and close (A1.6: questions). Polling it again
 * with the last id returns only what is new.
 */
export async function v1Events(
  path: string,
  options: { lastEventId?: string; signal?: AbortSignal } = {},
): Promise<V1Event[]> {
  const headers: Record<string, string> = { Accept: 'text/event-stream' };
  if (options.lastEventId) headers['Last-Event-ID'] = options.lastEventId;
  const text = await untyped<string>('GET', path, {
    headers,
    parseAs: 'text',
    signal: options.signal,
    slow: true,
  });
  // Read by eventsource-parser as the SSE spec says: comments (kernel/sse.py's keep-alive) are no
  // event, one space after the colon is dropped and the rest kept, CR, LF and CRLF all end a line.
  const events: V1Event[] = [];
  const parser = createParser({
    onEvent: (e) => events.push({ id: e.id, event: e.event ?? 'message', data: e.data }),
  });
  // An event the stream ends inside of (no blank line after it) is dropped, as the spec says: the
  // connection was cut, and its data may be half a JSON document. kernel/sse.py ends every event.
  parser.feed(text ?? '');
  return events;
}

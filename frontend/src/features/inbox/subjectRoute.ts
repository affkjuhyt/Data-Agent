import { hrefOf, type Address } from '../../appHosts';
import type { AreaId } from '../../components/shell/areas';
import type { operations } from '../../lib/v1/schema';

/** The object kinds a request can be about, as the api's subject_kind enum names them. */
export type SubjectKind = NonNullable<
  NonNullable<operations['listInbox']['parameters']['query']>['subject_kind']
>;

/** The page that shows each kind of object; it reads the object's id from the URL. */
export const SUBJECT_PAGE: Record<SubjectKind, { area: AreaId; page: string }> = {
  agent_run: { area: 'agents', page: 'RUN' },
  metric: { area: 'data', page: 'METRIC' },
  dataset: { area: 'data', page: 'TABLE' },
  data_product: { area: 'data', page: 'DATA_PRODUCTS' },
  document: { area: 'data', page: 'DOCUMENT' },
  knowledge_page: { area: 'data', page: 'KNOWLEDGE' },
  skill: { area: 'agents', page: 'SKILL_EDITOR' },
  pipeline: { area: 'data', page: 'PIPELINE' },
  forecast_model: { area: 'analyst', page: 'FORECAST_MODEL' },
  period_close: { area: 'data', page: 'PERIOD' },
  source: { area: 'data', page: 'SOURCE' },
  report_schedule: { area: 'analyst', page: 'REPORTS' },
  agent: { area: 'agents', page: 'AGENT' },
  feedback: { area: 'data', page: 'FEEDBACK' },
  entity: { area: 'data', page: 'ENTITIES' },
};

type RequestRef = { id: string; subject_kind?: string | null; subject_id?: string | null };

export interface RequestTarget {
  area: AreaId;
  page?: string;
  id?: string;
  query: { request: string };
}

/** The object's page with the drawer open on the request; Trang chủ when it is about no object. */
export function requestTarget(request: RequestRef): RequestTarget {
  const query = { request: request.id };
  const kind = request.subject_kind;
  const shown =
    kind && Object.hasOwn(SUBJECT_PAGE, kind) ? SUBJECT_PAGE[kind as SubjectKind] : null;
  return shown && request.subject_id
    ? { ...shown, id: request.subject_id, query }
    : { area: 'home', query };
}

export function requestHref(request: RequestRef): Address {
  const { area, page, id, query } = requestTarget(request);
  return hrefOf(area, page, id, { query });
}

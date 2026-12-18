import {
  DEFAULT_LOAD_PLAN,
  defaultTls,
  type LoadPlan,
  type NewSource,
  type SourceRow,
  type SslMode,
} from '../../lib/v1/sources';

/*
 * The connect flow kept across a reload or a detour, in this tab only (sessionStorage): the step,
 * the source it made and the choices so far. Never the password: after a reload it is typed again
 * or, for a source already made, left as stored.
 */
export type DraftStep = 2 | 3 | 4 | 5;

export type DraftForm = {
  name: string;
  host: string;
  port: string;
  database: string;
  username: string;
  sslmode: SslMode;
  mode: NewSource['mode'];
};

/** Where a chosen table goes: one or more Data Spaces, each with its own copy of the table's
 *  settings (the api's tables[] repeats the name once per space), and the person in charge. */
export type TableAssignment = { data_space_ids: string[]; owner_id: string };

export type ConnectDraft = {
  sourceId: string | null;
  step: DraftStep;
  form: DraftForm;
  chosen: string[];
  assign: Record<string, TableAssignment>;
  schedule: { schema_scan: string; profiling: string };
  /** Absent in a draft saved before step 5 had it. */
  load?: LoadPlan;
  maskConfirmed: boolean;
};

export const DEFAULT_SCHEDULE = {
  schema_scan: 'daily_0200',
  profiling: 'weekly_sun_0300',
};

const key = (connector: string) => `connect-draft:${connector}`;

export function readDraft(connector: string): ConnectDraft | null {
  try {
    const saved = window.sessionStorage.getItem(key(connector));
    return saved ? (JSON.parse(saved) as ConnectDraft) : null;
  } catch {
    return null;
  }
}

export function writeDraft(connector: string, draft: ConnectDraft) {
  try {
    window.sessionStorage.setItem(key(connector), JSON.stringify(draft));
  } catch {
    // A full or refused storage only loses the resume, never the flow itself.
  }
}

export function clearDraft(connector: string) {
  window.sessionStorage.removeItem(key(connector));
}

/** Opens the flow again on a source made earlier, at its test: the step after which it stopped. */
export function resumeDraft(source: SourceRow) {
  const sslmode = (source.conn_options as { sslmode?: SslMode } | null)?.sslmode;
  writeDraft(source.connector, {
    sourceId: source.id,
    step: 3,
    form: {
      name: source.name,
      host: source.host ?? '',
      port: source.port ? String(source.port) : '',
      database: source.database_name ?? '',
      username: '',
      sslmode: sslmode ?? defaultTls(source.connector),
      mode: source.mode,
    },
    chosen: [],
    assign: {},
    schedule: DEFAULT_SCHEDULE,
    load: DEFAULT_LOAD_PLAN,
    maskConfirmed: false,
  });
}

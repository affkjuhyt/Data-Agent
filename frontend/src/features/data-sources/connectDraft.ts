import {
  DEFAULT_LOAD_PLAN,
  type LoadPlan,
  type NewSource,
  type SourceRow,
} from '../../lib/v1/sources';

/*
 * "Thêm nguồn" kept across a reload or a detour, in this tab only (sessionStorage), per connection:
 * the step, the source it made and the choices so far.
 */
export type DraftStep = 2 | 3 | 4 | 5;

/** Where a chosen table goes: one or more Data Spaces, each with its own copy of the table's
 *  settings (the api's tables[] repeats the name once per space), and the person in charge. */
export type TableAssignment = { data_space_ids: string[]; owner_id: string };

/** Step 2: the source's name and how it reads. */
export type SourceChoice = { name: string; mode: NewSource['mode'] };

type ConnectDraft = {
  step: DraftStep;
  choice: SourceChoice;
  sourceId: string | null;
  /** Null: the engine's default schema. */
  schemas: string[] | null;
  chosen: string[];
  assign: Record<string, TableAssignment>;
  schedule: { schema_scan: string; profiling: string };
  load: LoadPlan;
  maskConfirmed: boolean;
};

export const DEFAULT_SCHEDULE = {
  schema_scan: 'daily_0200',
  profiling: 'weekly_sun_0300',
};

const key = (connectionId: string) => `connect-draft:${connectionId}`;

export function readDraft(connectionId: string): ConnectDraft | null {
  try {
    const saved = window.sessionStorage.getItem(key(connectionId));
    const draft = saved ? (JSON.parse(saved) as Partial<ConnectDraft>) : null;
    return draft?.choice && draft.step ? (draft as ConnectDraft) : null;
  } catch {
    return null;
  }
}

export function writeDraft(connectionId: string, draft: ConnectDraft) {
  try {
    window.sessionStorage.setItem(key(connectionId), JSON.stringify(draft));
  } catch {
    // A full or refused storage only loses the resume, never the flow itself.
  }
}

export function clearDraft(connectionId: string) {
  window.sessionStorage.removeItem(key(connectionId));
}

/** Opens the flow again on a source made earlier, at its test: the step after which it stopped. */
export function resumeDraft(source: SourceRow & { connection_id: string }) {
  writeDraft(source.connection_id, {
    step: 3,
    choice: { name: source.name, mode: source.mode },
    sourceId: source.id,
    schemas: source.scan_schemas.length > 0 ? source.scan_schemas : null,
    chosen: [],
    assign: {},
    schedule: DEFAULT_SCHEDULE,
    load: DEFAULT_LOAD_PLAN,
    maskConfirmed: false,
  });
}

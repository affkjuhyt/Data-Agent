import { DEFAULT_LOAD_PLAN, type LoadPlan, type SourceRow } from '../../lib/v1/sources';
import type { TypedConnection } from './ConnectionFields';
import type { SourceChoice } from './ConnectionStep';

/*
 * The connect flow kept across a reload or a detour, in this tab only (sessionStorage): the step,
 * the connection and source it made and the choices so far. Never the password: after a reload it is
 * typed again or, for a connection already made, left as stored.
 */
export type DraftStep = 2 | 3 | 4 | 5;

/** Where a chosen table goes: one or more Data Spaces, each with its own copy of the table's
 *  settings (the api's tables[] repeats the name once per space), and the person in charge. */
export type TableAssignment = { data_space_ids: string[]; owner_id: string };

type ConnectDraft = {
  step: DraftStep;
  choice: SourceChoice;
  /** The connection this flow made, and before that what was typed for it. */
  madeId: string | null;
  typed?: TypedConnection;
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

const key = (connector: string) => `connect-draft:${connector}`;

export function readDraft(connector: string): ConnectDraft | null {
  try {
    const saved = window.sessionStorage.getItem(key(connector));
    const draft = saved ? (JSON.parse(saved) as Partial<ConnectDraft>) : null;
    // One kept by an earlier version of the flow has no choice of connection: start over.
    return draft?.choice ? (draft as ConnectDraft) : null;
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
  writeDraft(source.connector, {
    step: 3,
    choice: {
      name: source.name,
      mode: source.mode,
      way: 'existing',
      existingId: source.connection_id,
    },
    madeId: null,
    sourceId: source.id,
    schemas: source.scan_schemas.length > 0 ? source.scan_schemas : null,
    chosen: [],
    assign: {},
    schedule: DEFAULT_SCHEDULE,
    load: DEFAULT_LOAD_PLAN,
    maskConfirmed: false,
  });
}

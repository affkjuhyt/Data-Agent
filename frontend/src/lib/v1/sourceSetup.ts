import { listDataSpaces } from './api';
import { V1Error, api, ok, pathId, type Page } from './client';
import type { components } from './schema';
import { allPages } from './dataPrep';
import {
  DEFAULT_LOAD_PLAN,
  activateSource,
  confirmMasking,
  createLoadJob,
  cronOf,
  durationSeconds,
  isLoadedCopy,
  listScannedTables,
  loadPresetOf,
  type ActivateSource,
  type ConnectionTest,
  type LoadPlan,
} from './sources';

/*
 * "Chọn lại bảng và Data Space" of a source in use (Reconciliation): the setup is read from the
 * server, compared with the wanted one, and only the difference is written. A pair is one table in
 * one Data Space; every write names the pair's own Data Space.
 */
type SourceView = components['schemas']['services__api__modules__catalog__schemas__SourceView'];
type Dataset = components['schemas']['services__api__modules__catalog__schemas__DatasetView'];
type Job = components['schemas']['IngestionJobSummary'];
type JobPatch = components['schemas']['JobPatch'];

export type Pair = { table: string; space: string };

type Listed = Pick<Dataset, 'id' | 'enabled' | 'steward_id'>;

interface PairState extends Pair {
  /** The table as the scan listed it there; null where it was never assigned. */
  scanned: Listed | null;
  jobs: Job[];
  /** What its jobs loaded, the tables an agent reads. */
  copies: Listed[];
}

export interface SourceSetup {
  source: SourceView;
  /** The Data Spaces whose data the caller administers: the others are neither shown nor touched. */
  spaces: { id: string; name: string }[];
  tables: ConnectionTest['tables'];
  pairs: PairState[];
  /** Personal-data columns nobody confirmed as masked yet, per dataset the agent does not read. */
  unconfirmed: Record<string, string[]>;
}

type Schedule = Omit<ActivateSource, 'tables'>;

/** The choices of steps 4 and 5: a table absent from `tables` is not chosen. */
export interface SetupChoice {
  tables: Record<string, { data_space_ids: string[]; owner_id: string }>;
  schedule: Schedule;
  load: LoadPlan;
}

/** The api's own presets (catalog SCHEDULE_PRESETS): a stored cron shows as the option it came from. */
const SCAN_PRESET: Record<string, string> = {
  '0 * * * *': 'hourly',
  '0 2 * * *': 'daily_0200',
  '0 3 * * *': 'daily_0300',
  '0 2 * * 0': 'weekly_sun_0200',
  '0 3 * * 0': 'weekly_sun_0300',
  '0 3 1 * *': 'monthly_1_0300',
};
const scanPresetOf = (cron: string | null | undefined) => SCAN_PRESET[cron ?? ''] ?? cron ?? '';

const inSpace = (space: string) => ({ headers: { 'X-Data-Space': space } });
const nameOf = (d: Dataset) => `${d.schema_name}.${d.table_name}`;

const unconfirmedOf = async (space: string, id: string) =>
  (
    (
      await ok<components['schemas']['DatasetDetail']>(
        api.GET('/v1/datasets/{id}', { ...inSpace(space), params: { path: { id } } }),
      )
    ).columns ?? []
  )
    .filter((c) => c.pii_label && !c.pii_confirmed)
    .map((c) => c.id);

export async function readSourceSetup(sourceId: string): Promise<SourceSetup> {
  const source = await ok<SourceView>(
    api.GET('/v1/sources/{id}', { params: { path: { id: pathId(sourceId) } } }),
  );
  const [scanned, listed] = await Promise.all([listScannedTables(sourceId), listDataSpaces()]);
  const spaces = listed.items
    .filter((d) => d.id === source.data_space_id || d.my_capabilities.includes('admin_data'))
    .map((d) => ({ id: d.id, name: d.name }));
  const query = { source_id: sourceId };
  const perSpace = await Promise.all(
    spaces.map(async ({ id: space }) => {
      const [datasets, jobs] = await Promise.all([
        allPages((page) =>
          ok<Page<Dataset>>(
            api.GET('/v1/datasets', {
              ...inSpace(space),
              params: { query: { ...page, ...query } },
            }),
          ),
        ),
        allPages((page) =>
          ok<Page<Job>>(
            api.GET('/v1/jobs', { ...inSpace(space), params: { query: { ...page, ...query } } }),
          ),
        ),
      ]);
      // A Data Space also sees what others share with it: only its own rows are its setup.
      const own = datasets.items.filter((d) => d.data_space_id === space);
      return scanned.map(({ name }): PairState => {
        const reading = jobs.items.filter((j) => j.source_object === name);
        return {
          table: name,
          space,
          scanned: own.find((d) => !isLoadedCopy(d) && nameOf(d) === name) ?? null,
          jobs: reading,
          copies: own.filter((d) => reading.some((j) => j.target_dataset_id === d.id)),
        };
      });
    }),
  );
  const pairs = perSpace.flat();
  const read = source.scan_schemas ?? [];
  const tables = scanned.filter(
    (t) =>
      read.length === 0 ||
      read.includes(t.name.split('.')[0]) ||
      pairs.some((p) => p.table === t.name && inUse(p)),
  );
  const unconfirmed: SourceSetup['unconfirmed'] = Object.fromEntries(
    scanned.map((t) => [
      t.dataset_id,
      (t.personal_columns ?? []).filter((c) => !c.confirmed).map((c) => c.id),
    ]),
  );
  await Promise.all(
    pairs.flatMap((p) =>
      [p.scanned, ...p.copies].map(async (d) => {
        if (d && !d.enabled && !(d.id in unconfirmed))
          unconfirmed[d.id] = await unconfirmedOf(p.space, d.id);
      }),
    ),
  );
  return { source, spaces, tables, pairs, unconfirmed };
}

/** Its first load makes the copy, switched on, when it ends: until then there is none to switch off. */
const loadingFirst = (job: Job) =>
  !job.target_dataset_id &&
  (job.last_run ? job.last_run.status === 'running' : job.status === 'active');

const inUse = (p: PairState) =>
  Boolean(p.scanned?.enabled) || p.copies.some((c) => c.enabled) || p.jobs.some(loadingFirst);

const cursorOf = (job: Job) => (job.mode === 'full' ? null : (job.cursor_column ?? null));

/** The value every job has, null when they differ. */
function shared<T>(values: (T | null)[]): T | null {
  return new Set(values).size === 1 ? values[0] : null;
}

/** Steps 4 and 5 as the source is set up now. */
export function openedChoice({ source, pairs }: SourceSetup): SetupChoice {
  const used = pairs.filter(inUse);
  const home = [...used].sort(
    (a, b) => Number(b.space === source.data_space_id) - Number(a.space === source.data_space_id),
  );
  const tables: SetupChoice['tables'] = {};
  for (const p of home) {
    const table = (tables[p.table] ??= { data_space_ids: [], owner_id: '' });
    table.data_space_ids.push(p.space);
    table.owner_id ||=
      [p.scanned, ...p.copies].map((d) => d?.steward_id).find((id) => Boolean(id)) ?? '';
  }
  const cursors: LoadPlan['cursors'] = {};
  // A table dropped earlier comes back as its job loaded it.
  for (const p of [...home, ...pairs])
    if (!(p.table in cursors) && (p.jobs.length || p.table in tables))
      cursors[p.table] = p.jobs.length ? cursorOf(p.jobs[0]) : null;
  const jobs = used.flatMap((p) => p.jobs);
  const seconds = shared(jobs.map((j) => durationSeconds(j.freshness_sla)));
  return {
    tables,
    schedule: {
      schema_scan: scanPresetOf(source.scan_cron),
      profiling: scanPresetOf(source.profile_cron),
    },
    load: jobs.length
      ? {
          method: jobs.every((j) => j.mode === 'full') ? 'full' : 'incremental',
          schedule: loadPresetOf(shared(jobs.map((j) => j.schedule_cron ?? null))),
          freshness_sla_hours: seconds === null ? null : seconds / 3600,
          on_schema_change: shared(
            jobs.map((j) => j.on_schema_change as LoadPlan['on_schema_change']),
          ),
          cursors,
        }
      : { ...DEFAULT_LOAD_PLAN, cursors },
  };
}

type Step = { table: string } & (
  | { do: 'confirm'; space: string; dataset: string; columns: string[] }
  | { do: 'activate'; body: ActivateSource }
  | { do: 'pause' | 'resume'; space: string; job: string }
  | {
      do: 'dataset';
      space: string;
      dataset: string;
      body: { enabled?: boolean; steward_id?: string };
    }
  | { do: 'job'; space: string; job: string; body: JobPatch }
  | { do: 'create'; space: string; dataset: string; cursor: string | null }
);

export interface SourceChanges {
  /** In the order they are written. */
  steps: Step[];
  added: Pair[];
  removed: Pair[];
  /** Pairs to remove whose first load is still under way. */
  blocked: Pair[];
}

/**
 * What to write so that `now` becomes `wanted`. `opened` is what the screen started from: what the
 * person left alone stays as each pair has it, and a second save after a failed one does the rest.
 */
export function sourceChanges(
  now: SourceSetup,
  opened: SetupChoice,
  wanted: SetupChoice,
  cursorFor: (table: string) => string | null,
): SourceChanges {
  const ingest = now.source.mode === 'ingest';
  const has = (choice: SetupChoice, p: Pair) =>
    choice.tables[p.table]?.data_space_ids.includes(p.space) ?? false;
  const kept = now.pairs.filter((p) => has(wanted, p));
  const added = kept.filter((p) => !has(opened, p));
  const removed = now.pairs.filter((p) => has(opened, p) && !has(wanted, p));

  const ownerOf = (p: PairState) => {
    const owner = wanted.tables[p.table].owner_id;
    const theirs = p.scanned?.steward_id ?? p.copies[0]?.steward_id;
    return added.includes(p) || owner !== opened.tables[p.table].owner_id || !theirs
      ? owner
      : theirs;
  };
  const activating =
    wanted.schedule.schema_scan !== opened.schedule.schema_scan ||
    wanted.schedule.profiling !== opened.schedule.profiling ||
    kept.some(
      (p) =>
        (added.includes(p) && !p.scanned?.enabled) ||
        ((added.includes(p) || p.scanned?.steward_id) && ownerOf(p) !== p.scanned?.steward_id),
    );

  const confirms = new Map<string, Step>();
  const confirm = (p: Pair, space: string, dataset: string | undefined) => {
    const columns = now.unconfirmed[dataset ?? ''] ?? [];
    if (dataset && columns.length)
      confirms.set(dataset, { do: 'confirm', table: p.table, space, dataset, columns });
  };
  const homeOf = (p: Pair) => now.tables.find((t) => t.name === p.table)?.dataset_id;

  const drops: Step[] = [];
  for (const p of removed) {
    const at = { table: p.table, space: p.space };
    for (const j of p.jobs)
      if (['active', 'failing', 'schema_drift'].includes(j.status))
        drops.push({ do: 'pause', ...at, job: j.id });
    for (const d of [...p.copies, p.scanned])
      if (d?.enabled) drops.push({ do: 'dataset', ...at, dataset: d.id, body: { enabled: false } });
  }

  const loads: Step[] = [];
  for (const p of kept) {
    const at = { table: p.table, space: p.space };
    const isNew = added.includes(p);
    if (activating && !p.scanned?.enabled) {
      // A Data Space the table is new to takes the columns of the source's own Data Space.
      if (p.scanned) confirm(p, p.space, p.scanned.id);
      else confirm(p, now.source.data_space_id, homeOf(p));
    }
    if (!ingest) continue;
    for (const c of p.copies) {
      const enable = isNew && !c.enabled;
      const owner = ownerOf(p);
      const ownerChanges =
        (isNew || wanted.tables[p.table].owner_id !== opened.tables[p.table].owner_id) &&
        owner !== c.steward_id;
      if (enable) confirm(p, p.space, c.id);
      if (enable || ownerChanges)
        loads.push({
          do: 'dataset',
          ...at,
          dataset: c.id,
          body: { ...(enable && { enabled: true }), ...(ownerChanges && { steward_id: owner }) },
        });
    }
    for (const j of p.jobs) {
      const body = jobPatch(j, opened, wanted, cursorFor(p.table), isNew);
      if (Object.keys(body).length) loads.push({ do: 'job', ...at, job: j.id, body });
      if (isNew && j.status === 'paused') loads.push({ do: 'resume', ...at, job: j.id });
    }
    if (isNew && p.jobs.length === 0)
      loads.push({ do: 'create', ...at, dataset: homeOf(p) ?? '', cursor: cursorFor(p.table) });
  }

  const activate: Step[] = activating
    ? [
        {
          do: 'activate',
          table: '',
          body: {
            tables: kept.map((p) => ({
              name: p.table,
              data_space_id: p.space,
              owner_id: ownerOf(p),
            })),
            ...wanted.schedule,
          },
        },
      ]
    : [];
  return {
    steps: [...confirms.values(), ...activate, ...drops, ...loads],
    added,
    removed,
    blocked: removed.filter((p) => p.jobs.some(loadingFirst)),
  };
}

/** The settings a job is to change: those changed on the screen, all of them when its table is back. */
function jobPatch(
  job: Job,
  { load: before }: SetupChoice,
  { load }: SetupChoice,
  cursor: string | null,
  isNew: boolean,
): JobPatch {
  const body: JobPatch = {};
  const changed = (key: 'schedule' | 'freshness_sla_hours' | 'on_schema_change') =>
    load[key] !== null && (isNew || load[key] !== before[key]);
  if (
    (isNew || cursor !== (before.cursors[job.source_object] ?? null)) &&
    cursor !== cursorOf(job)
  ) {
    if (cursor === null) body.mode = 'full';
    else {
      body.cursor_column = cursor;
      if (job.mode === 'full') body.mode = 'incremental';
    }
  }
  if (changed('schedule') && cronOf(load.schedule!) !== job.schedule_cron)
    body.schedule_cron = cronOf(load.schedule!);
  const seconds = load.freshness_sla_hours! * 3600;
  if (changed('freshness_sla_hours') && seconds !== durationSeconds(job.freshness_sla))
    body.freshness_sla = `PT${seconds}S`;
  if (changed('on_schema_change') && load.on_schema_change !== job.on_schema_change)
    body.on_schema_change = load.on_schema_change;
  return body;
}

const write = (step: Step, sourceId: string, load: LoadPlan): Promise<unknown> => {
  if (step.do === 'activate') return activateSource(sourceId, step.body);
  const { headers } = inSpace(step.space);
  switch (step.do) {
    case 'confirm':
      return confirmMasking(step.dataset, step.columns, step.space);
    case 'dataset':
      return ok(
        api.PATCH('/v1/datasets/{id}', {
          headers,
          params: { path: { id: step.dataset } },
          body: step.body,
        }),
      );
    case 'pause':
      return ok(
        api.POST('/v1/jobs/{id}:pause', {
          headers,
          params: { path: { id: step.job } },
          body: { reason: 'Bỏ bảng khỏi nguồn' },
        }),
      );
    case 'resume':
      return ok(api.POST('/v1/jobs/{id}:resume', { headers, params: { path: { id: step.job } } }));
    case 'job':
      return ok(
        api.PATCH('/v1/jobs/{id}', {
          headers,
          params: { path: { id: step.job } },
          body: step.body,
        }),
      ).catch((e) => {
        throw e instanceof V1Error && e.status === 409
          ? new Error('job đang chạy dở, đợi chạy xong rồi đổi cách nạp')
          : e;
      });
    case 'create':
      return createLoadJob(
        sourceId,
        {
          table: step.table,
          dataset_id: step.dataset,
          data_space_id: step.space,
          cursor_column: step.cursor,
        },
        load,
      );
  }
};

/** Writes the steps in order and answers those refused. Nothing goes on past a refused masking or
 *  activation; past any other, the rest is still written. */
export async function writeSourceChanges(sourceId: string, steps: Step[], load: LoadPlan) {
  const failed: { table: string; message: string }[] = [];
  // A job whose settings were refused does not go on with the old ones.
  const held = new Set<string>();
  for (const step of steps) {
    if (step.do === 'resume' && held.has(step.job)) continue;
    try {
      await write(step, sourceId, load);
    } catch (e) {
      failed.push({ table: step.table, message: e instanceof Error ? e.message : String(e) });
      if (step.do === 'confirm' || step.do === 'activate') break;
      if (step.do === 'job') held.add(step.job);
    }
  }
  return failed;
}

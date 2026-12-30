/** What "Chọn lại bảng và Data Space" writes: only the difference between the setup and the choice. */
import { describe, expect, it } from 'vitest';
import { openedChoice, sourceChanges, type SetupChoice, type SourceSetup } from './sourceSetup';

const HOME = 'ds-home';
const OTHER = 'ds-other';
type PairState = SourceSetup['pairs'][number];

const listed = (id: string, enabled = true) => ({ id, enabled, steward_id: 'an' });
const job = (id: string, over: object = {}) =>
  ({
    id,
    mode: 'incremental',
    cursor_column: 'updated_at',
    source_object: 'shop.orders',
    status: 'active',
    schedule_cron: '0 * * * *',
    freshness_sla: 'PT4H',
    on_schema_change: 'pause_and_ask',
    target_dataset_id: `copy-${id}`,
    last_run: { status: 'succeeded' },
    ...over,
  }) as unknown as PairState['jobs'][number];
const pair = (table: string, space: string, over: Partial<PairState> = {}): PairState => ({
  table,
  space,
  scanned: null,
  jobs: [],
  copies: [],
  ...over,
});
/** orders is loaded in HOME; customers was dropped from it earlier. */
const setup = (mode: 'ingest' | 'federated' = 'ingest'): SourceSetup => ({
  source: {
    id: 'src',
    name: 'Shop',
    mode,
    status: 'active',
    data_space_id: HOME,
    scan_cron: '0 2 * * *',
    profile_cron: '15 4 * * *',
  } as SourceSetup['source'],
  spaces: [],
  tables: ['orders', 'customers'].map((name) => ({
    name: `shop.${name}`,
    description: null,
    personal_data: null,
    estimated_rows: 1,
    dataset_id: name,
    personal_columns: [],
  })),
  pairs: [
    pair('shop.orders', HOME, {
      scanned: listed('orders'),
      ...(mode === 'ingest' && { jobs: [job('j1')], copies: [listed('copy-j1')] }),
    }),
    pair('shop.orders', OTHER),
    pair('shop.customers', HOME, {
      scanned: listed('customers', false),
      ...(mode === 'ingest' && {
        jobs: [
          job('j2', {
            source_object: 'shop.customers',
            status: 'paused',
            paused_reason: 'Bỏ bảng khỏi nguồn',
          }),
        ],
        copies: [listed('copy-j2', false)],
      }),
    }),
    pair('shop.customers', OTHER),
  ],
  unconfirmed: {},
});

const drop = (choice: SetupChoice) => {
  delete choice.tables['shop.orders'];
};
/** `tried`: the edits of saves that failed partway before this one. */
const changes = (
  now: SourceSetup,
  edit: (choice: SetupChoice) => void,
  { opened = now, tried = [] as (typeof edit)[] } = {},
) => {
  const choose = (change: typeof edit) => {
    const choice = openedChoice(opened);
    change(choice);
    return choice;
  };
  return sourceChanges(now, [openedChoice(opened), ...tried.map(choose)], choose(edit));
};
const body = (...tables: [string, string, string][]) => ({
  tables: tables.map(([name, data_space_id, owner_id]) => ({ name, data_space_id, owner_id })),
  schema_scan: 'daily_0200',
  profiling: '15 4 * * *',
});
const customersHere = (choice: SetupChoice) => {
  choice.tables['shop.customers'] = { data_space_ids: [HOME], owner_id: 'an' };
};

describe('sourceChanges', () => {
  it('writes nothing when nothing was chosen anew, whatever the jobs have', () => {
    const now = setup();
    now.pairs[0].jobs.push(job('j3', { mode: 'cdc', schedule_cron: '*/1 * * * *' }));
    now.pairs[0].jobs[0].status = 'paused';
    expect(openedChoice(now).load.schedule).toBeNull();
    expect(changes(now, () => {}).steps).toEqual([]);
  });

  it('gives a table a new Data Space: masking first, then the table, then its job', () => {
    const now = setup();
    now.unconfirmed = { orders: ['c-phone'] };
    expect(changes(now, (c) => c.tables['shop.orders'].data_space_ids.push(OTHER)).steps).toEqual([
      expect.objectContaining({ do: 'confirm', space: HOME, dataset: 'orders' }),
      {
        do: 'activate',
        table: '',
        body: body(['shop.orders', HOME, 'an'], ['shop.orders', OTHER, 'an']),
      },
      {
        do: 'create',
        table: 'shop.orders',
        space: OTHER,
        dataset: 'orders',
        cursor: 'updated_at',
      },
    ]);
    // Read in place, there is nothing to load.
    expect(
      changes(setup('federated'), (c) => c.tables['shop.orders'].data_space_ids.push(OTHER)).steps,
    ).toEqual([expect.objectContaining({ do: 'activate' })]);
  });

  it('takes a table back where it stopped, and finishes a save that failed halfway', () => {
    const opened = setup();
    const back = [
      expect.objectContaining({ do: 'dataset', dataset: 'copy-j2', body: { enabled: true } }),
      { do: 'resume', table: 'shop.customers', space: HOME, job: 'j2' },
    ];
    expect(changes(opened, customersHere).steps).toEqual([
      expect.objectContaining({ do: 'activate' }),
      ...back,
    ]);
    const halfway = setup();
    halfway.pairs[2].scanned!.enabled = true;
    expect(changes(halfway, customersHere, { opened }).steps).toEqual(back);
  });

  it('drops a table: its job pauses, its copy and its scanned table are switched off', () => {
    expect(changes(setup(), drop).steps).toEqual([
      { do: 'pause', table: 'shop.orders', space: HOME, job: 'j1' },
      expect.objectContaining({ dataset: 'copy-j1', body: { enabled: false } }),
      expect.objectContaining({ dataset: 'orders', body: { enabled: false } }),
    ]);
    const loading = setup();
    loading.pairs[0].copies = [];
    loading.pairs[0].jobs = [job('j1', { target_dataset_id: null, last_run: null })];
    expect(changes(loading, drop).blocked).toHaveLength(1);
  });

  it('changes the owner of a table and its copy, leaving another owner alone', () => {
    const now = setup();
    now.pairs[1] = pair('shop.orders', OTHER, {
      scanned: { ...listed('orders-2'), steward_id: 'binh' },
    });
    const schedule = changes(now, (c) => {
      c.schedule.schema_scan = 'hourly';
    }).steps;
    expect(schedule).toEqual([
      expect.objectContaining({
        body: {
          ...body(['shop.orders', HOME, 'an'], ['shop.orders', OTHER, 'binh']),
          schema_scan: 'hourly',
        },
      }),
    ]);
    const owner = changes(setup(), (c) => {
      c.tables['shop.orders'].owner_id = 'chi';
    }).steps;
    expect(owner).toEqual([
      expect.objectContaining({ body: body(['shop.orders', HOME, 'chi']) }),
      expect.objectContaining({ dataset: 'copy-j1', body: { steward_id: 'chi' } }),
    ]);
  });

  it('undoes what a failed save had begun when the choice is taken back', () => {
    const opened = setup();
    const added = setup();
    added.pairs[2].scanned!.enabled = true;
    expect(changes(added, () => {}, { opened, tried: [customersHere] }).steps).toEqual([
      expect.objectContaining({ dataset: 'customers', body: { enabled: false } }),
    ]);
    const dropped = setup();
    Object.assign(dropped.pairs[0].jobs[0], {
      status: 'paused',
      paused_reason: 'Bỏ bảng khỏi nguồn',
    });
    expect(changes(dropped, () => {}, { opened, tried: [drop] }).steps).toEqual([
      expect.objectContaining({ do: 'resume', job: 'j1' }),
    ]);
  });

  it('keeps a table someone else enabled since, and stores an owner where there was none', () => {
    const now = setup();
    now.pairs[2].scanned = { id: 'customers', enabled: true, steward_id: 'binh' };
    const steps = changes(
      now,
      (c) => {
        c.schedule.schema_scan = 'hourly';
      },
      { opened: setup() },
    ).steps;
    expect(steps[0]).toHaveProperty(
      'body.tables',
      body(['shop.orders', HOME, 'an'], ['shop.customers', HOME, 'binh']).tables,
    );
    const unowned = setup('federated');
    unowned.pairs[0].scanned!.steward_id = null;
    expect(
      changes(unowned, (c) => {
        c.tables['shop.orders'].owner_id = 'chi';
      }).steps,
    ).toEqual([expect.objectContaining({ body: body(['shop.orders', HOME, 'chi']) })]);
  });

  it("leaves a returning table's own cursor and a pause that is not its own", () => {
    const now = setup();
    now.pairs[1] = pair('shop.orders', OTHER, {
      scanned: listed('orders-2', true),
      jobs: [job('j4', { cursor_column: 'id', status: 'paused', paused_reason: 'bảo trì' })],
      copies: [listed('copy-j4', true)],
    });
    const opened = structuredClone(now);
    opened.pairs[1].scanned!.enabled = false;
    opened.pairs[1].copies[0].enabled = false;
    expect(
      changes(now, (c) => c.tables['shop.orders'].data_space_ids.push(OTHER), { opened }).steps,
    ).toEqual([]);
  });

  it('switches off the copy of a job deleted since, and loads a returning table afresh', () => {
    const orphaned = setup();
    orphaned.pairs[0].jobs = [];
    orphaned.pairs[0].copies[0].leftover = true;
    expect(changes(orphaned, drop).steps).toContainEqual(
      expect.objectContaining({ dataset: 'copy-j1', body: { enabled: false } }),
    );
    const dropped = structuredClone(orphaned);
    dropped.pairs[0].scanned!.enabled = false;
    dropped.pairs[0].copies[0].enabled = false;
    const back = changes(dropped, (c) => {
      c.tables['shop.orders'] = { data_space_ids: [HOME], owner_id: 'an' };
    }).steps;
    expect(back.map((s) => s.do)).toEqual(['activate', 'create']);
  });

  it('sends a job only the settings that changed', () => {
    expect(
      changes(setup(), (c) => {
        c.load = { ...c.load, schedule: 'daily_night', cursors: { 'shop.orders': null } };
      }).steps,
    ).toEqual([
      expect.objectContaining({ do: 'job', body: { mode: 'full', schedule_cron: '0 1 * * *' } }),
    ]);
  });
});

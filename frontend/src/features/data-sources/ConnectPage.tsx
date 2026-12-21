import { Fragment, useEffect, useId, useMemo, useState, type ReactNode } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Checkbox } from '../../design-system/Checkbox';
import { Field } from '../../design-system/Field';
import { Icon } from '../../design-system/Icon';
import { Notice } from '../../design-system/Notice';
import { MultiSelect, Select } from '../../design-system/Select';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { useToast } from '../../design-system/Toast';
import { formatNumber, formatTime } from '../../lib/formatVN';
import { cn } from '../../lib/utils';
import { listDataSpaces, listUsers } from '../../lib/v1/api';
import { V1Error } from '../../lib/v1/client';
import {
  getConnection,
  listConnections,
  testConnection,
  connectionTested,
  type ConnectionDetail,
  type ConnectionRow,
} from '../../lib/v1/connections';
import {
  DEFAULT_LOAD_PLAN,
  activateSource,
  checkFailed,
  confirmMasking,
  createSource,
  listConnectors,
  listCursorColumns,
  listScannedTables,
  listSourceRows,
  patchSource,
  renameSource,
  scanSource,
  startLoadJobs,
  testFromConnection,
  testFromSource,
  testSource,
  type ActivateSource,
  type ConnectionTest,
  type Connector,
  type LoadPlan,
  type NewSource,
} from '../../lib/v1/sources';
import { invalidateV1, useV1 } from '../../lib/v1/useV1';
import { CheckList } from './CheckList';
import { ConnectionStep, type SourceChoice } from './ConnectionStep';
import { ConnectorPicker } from './ConnectorPicker';
import { SchemaChoice, schemasToRead } from './SchemaChoice';
import {
  DEFAULT_SCHEDULE,
  clearDraft,
  readDraft,
  writeDraft,
  type DraftStep,
  type TableAssignment,
} from './connectDraft';

/*
 * "Kết nối nguồn" (UC-04-01, UC-04-04, UC-04-05). /data/connect is step 1, the connector
 * catalogue; /data/connect/<connector> runs steps 2–5:
 *   2 "Kết nối" — the source's name, a connection already there or a new one, federated vs ingest;
 *   3 "Kiểm tra" — the connection's checks; a write grant blocks the flow and shows the REVOKE
 *     that fixes it. Then the schemas to read, where the engine has several. Only now is the
 *     source made, and tested on those schemas;
 *   4 "Chọn dữ liệu" — no frame in Figma: a checklist of the tables the test found;
 *   5 "Gán Data Space" (2280:16726) — each table's Data Space and owner, scan and
 *     profiling schedules, and what happens after saving.
 */
type Step = DraftStep;

const STEPS = ['Chọn nguồn', 'Kết nối', 'Kiểm tra', 'Chọn dữ liệu', 'Gán Data Space'];

export default function ConnectPage() {
  const { routeId } = useAppState();
  const connectors = useV1(['listConnectors', routeId], routeId ? listConnectors : null);
  if (!routeId) return <ConnectorPicker />;
  return (
    <AsyncRegion state={connectors} what="connector">
      {(page) => {
        const connector = page.items.find((c) => c.code === routeId);
        if (!connector?.form)
          return (
            <div className="px-da-3xl py-da-xl">
              <Notice tone="error">Connector “{routeId}” chưa có màn thiết lập.</Notice>
            </div>
          );
        return <ConnectFlowHost connector={connector} />;
      }}
    </AsyncRegion>
  );
}

/** "Bắt đầu lại" drops the draft and mounts the flow afresh. */
function ConnectFlowHost({ connector }: { connector: Connector }) {
  const [round, setRound] = useState(0);
  const connections = useV1(['listConnections'], listConnections);
  return (
    <AsyncRegion state={connections} what="kết nối">
      {(page) => (
        <ConnectFlow
          key={round}
          connector={connector}
          connections={page.items.filter((c) => c.kind === connector.code)}
          restart={() => {
            clearDraft(connector.code);
            setRound((r) => r + 1);
          }}
        />
      )}
    </AsyncRegion>
  );
}

function ConnectFlow({
  connector,
  connections,
  restart,
}: {
  connector: Connector;
  connections: ConnectionRow[];
  restart: () => void;
}) {
  const { navigate, dataSpace } = useAppState();
  const toast = useToast();
  const formId = useId();
  const [resumed] = useState(() => readDraft(connector.code));
  const [step, setStep] = useState<Step>(resumed?.step ?? 2);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [choice, setChoice] = useState<SourceChoice>(
    resumed?.choice ?? {
      name: '',
      mode: 'ingest',
      way: connections.length > 0 ? 'existing' : 'new',
      existingId: null,
    },
  );
  const [typed, setTyped] = useState(resumed?.typed);
  const [madeId, setMadeId] = useState(resumed?.madeId ?? null);
  // As last read; `connection` is the one step 3 shows and the source goes through.
  const [made, setMade] = useState<ConnectionDetail | null>(null);
  const [connection, setConnection] = useState<ConnectionDetail | null>(null);
  const [sourceId, setSourceId] = useState<string | null>(resumed?.sourceId ?? null);
  const [schemas, setSchemas] = useState<string[] | null>(resumed?.schemas ?? null);
  const [test, setTest] = useState<ConnectionTest | null>(null);
  const [skipped, setSkipped] = useState<string[]>([]);
  const [chosen, setChosen] = useState<Set<string>>(new Set(resumed?.chosen));
  const [maskConfirmed, setMaskConfirmed] = useState(resumed?.maskConfirmed ?? false);
  const [assign, setAssign] = useState<Record<string, TableAssignment>>(resumed?.assign ?? {});
  const [schedule, setSchedule] = useState<Schedule>({
    schema_scan: resumed?.schedule.schema_scan ?? DEFAULT_SCHEDULE.schema_scan,
    profiling: resumed?.schedule.profiling ?? DEFAULT_SCHEDULE.profiling,
  });
  const [load, setLoad] = useState<LoadPlan>({ ...DEFAULT_LOAD_PLAN, ...resumed?.load });
  const connectionId = choice.way === 'new' ? madeId : choice.existingId;
  const [restoring, setRestoring] = useState(Boolean(resumed && (connectionId || madeId)));
  const isOwn = (c: ConnectionRow) => !dataSpace || c.data_space_id === dataSpace.id;
  const chosenTables = (test?.tables ?? []).filter((t) => chosen.has(t.name));
  const datasetIds = chosenTables.flatMap((t) => (t.dataset_id ? [t.dataset_id] : []));
  const cursorColumns = useV1(
    ['listCursorColumns', ...datasetIds],
    step === 5 && choice.mode === 'ingest' && datasetIds.length
      ? () => listCursorColumns(datasetIds)
      : null,
  );
  const cursorOf = (t: { name: string; dataset_id?: string }) =>
    t.name in load.cursors
      ? load.cursors[t.name]
      : load.method === 'incremental'
        ? (cursorColumns.data?.[t.dataset_id ?? '']?.[0] ?? null)
        : null;

  useEffect(() => {
    if (!madeId && !sourceId && !choice.name && !choice.existingId && !typed?.host) return;
    writeDraft(connector.code, {
      step,
      choice,
      madeId,
      typed,
      sourceId,
      schemas,
      chosen: [...chosen],
      assign,
      schedule,
      load,
      maskConfirmed,
    });
  }, [
    connector.code,
    step,
    choice,
    madeId,
    typed,
    sourceId,
    schemas,
    chosen,
    assign,
    schedule,
    load,
    maskConfirmed,
  ]);

  // After a reload the connection, the test and the tables are read again; a connection or a
  // source gone or archived meanwhile starts the flow over. Until they are read, no step shows.
  const restore = () => {
    if (!resumed || !restoring) return;
    const startOver = () => {
      toast({ tone: 'info', message: 'Kết nối hay nguồn đang làm dở không còn; bắt đầu lại.' });
      restart();
    };
    void run(async () => {
      const read = async (id: string | null) => {
        try {
          return id ? await getConnection(id) : null;
        } catch (e) {
          if (e instanceof V1Error && e.status === 404) return null;
          throw e;
        }
      };
      const [current, own, rows] = await Promise.all([
        read(connectionId),
        read(madeId),
        resumed.sourceId ? listSourceRows() : null,
      ]);
      const row = rows?.items.find((r) => r.id === resumed.sourceId);
      const gone = (connectionId && !current) || (madeId && !own);
      if (gone || (rows && (!row || row.status === 'archived'))) return startOver();
      setMade(own);
      setRestoring(false);
      if (!current) return;
      setConnection(current);
      setSchemas(schemasToRead(current, resumed.schemas));
      const tables = resumed.step >= 4 && row ? await tablesOf(row.id, resumed.schemas) : [];
      if (resumed.step >= 4 && tables.length === 0) setStep(3);
      setTest({ ...(row ? testFromSource(row) : testFromConnection(current)), tables });
    });
  };
  // Once, on the draft this flow was opened with.
  useEffect(restore, []);

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  /** The tables of the schemas read: one dropped from the choice keeps its scanned tables. */
  const tablesOf = async (id: string, read: string[] | null) =>
    (await listScannedTables(id)).filter((t) => !read || read.includes(schemaOf(t.name)));

  const keep = (read: ConnectionDetail) => {
    setConnection(read);
    if (choice.way === 'new') setMade(read);
  };
  const checkConnection = async (
    current: ConnectionDetail,
    // Another Data Space's connection is tested only there: its last result is read.
    readTested = isOwn(current) ? testConnection : getConnection,
  ) => {
    const checked = await readTested(current.id);
    keep(checked);
    setSchemas((earlier) => schemasToRead(checked, earlier));
    setTest(testFromConnection(checked));
    setStep(3);
  };

  const toTest = (save: (() => Promise<{ id: string; status: string }>) | null) =>
    run(async () => {
      if (sourceId && connection) {
        await renameSource(sourceId, choice.name.trim());
        return checkConnection(connection);
      }
      let id = choice.way === 'new' ? madeId : choice.existingId;
      try {
        const saved = await save?.();
        if (saved) {
          id = saved.id;
          setMadeId(id);
          invalidateV1([['listConnections'], ['railCounts']]);
        }
        if (!id) return;
        // The api asks for the test of a changed address itself: only its result is awaited.
        await checkConnection(
          await getConnection(id),
          saved?.status === 'testing' ? connectionTested : undefined,
        );
      } catch (e) {
        // The next try is made on the connection as it is now, not as it was before this one.
        if (id) await getConnection(id).then(keep, () => undefined);
        throw e;
      }
    });

  const chooseTables = () =>
    run(async () => {
      if (!connection) return;
      const read = schemas ? [...schemas].sort() : undefined;
      let id = sourceId;
      if (id) {
        if (read) await patchSource(id, { scan_schemas: read });
      } else {
        const made = await createSource({
          name: choice.name.trim(),
          connector: connector.code,
          mode: choice.mode,
          connection_id: connection.id,
          scan_schemas: read,
        });
        id = made.id;
        setSourceId(id);
        invalidateV1([['railCounts'], ['listSourceRows'], ['listConnections']]);
      }
      // The source is tested on its own, on the schemas it reads.
      const tested = await testSource(id);
      setTest(tested);
      if (tested.checks.some(checkFailed)) return;
      setSkipped(await scanSource(id));
      const tables = await tablesOf(id, read ?? null);
      setTest({ ...tested, tables });
      setChosen((names) => new Set(tables.map((t) => t.name).filter((name) => names.has(name))));
      setStep(4);
    });

  const save = () =>
    run(async () => {
      if (!sourceId || !test) return;
      // UC-04-04 step 3: the api enables a table only once its personal-data columns are
      // confirmed as masked, which the admin did on this step.
      for (const t of chosenTables) {
        const pending = (t.personal_columns ?? []).filter((c) => !c.confirmed);
        if (t.dataset_id && pending.length)
          await confirmMasking(
            t.dataset_id,
            pending.map((c) => c.id),
          );
      }
      const tables = chosenTables.flatMap(({ name }) => {
        const { data_space_ids = [], owner_id = '' } = assign[name] ?? {};
        return data_space_ids.map((data_space_id) => ({ name, data_space_id, owner_id }));
      });
      await activateSource(sourceId, { tables, ...schedule });
      // Ingest mode: each (table, Data Space) gets its load job, whose first load starts now.
      const loaded =
        choice.mode === 'ingest'
          ? await startLoadJobs(
              sourceId,
              chosenTables.flatMap((t) =>
                (assign[t.name]?.data_space_ids ?? []).map((data_space_id) => ({
                  table: t.name,
                  dataset_id: t.dataset_id ?? '',
                  data_space_id,
                  cursor_column: cursorOf(t),
                })),
              ),
              load,
            )
          : null;
      clearDraft(connector.code);
      if (loaded?.failed.length)
        toast({
          tone: 'error',
          message: `Đã lưu ${choice.name}, nhưng chưa tạo được job nạp cho ${[
            ...new Set(loaded.failed.map((f) => f.table)),
          ].join(', ')} (${loaded.failed[0].message}). Tạo job còn thiếu ở Dữ liệu · Lượt nạp.`,
        });
      else
        toast({
          tone: 'success',
          message: loaded
            ? `Đã lưu ${choice.name}. ${loaded.created} job nạp đang nạp lần đầu.`
            : `Đã lưu ${choice.name}.`,
        });
      navigate('data', 'SOURCE', sourceId);
    });

  const passed =
    connection?.status === 'ok' && (test?.checks.every((c) => !checkFailed(c)) ?? false);
  const needsMask = (test?.tables ?? []).some(
    (t) => chosen.has(t.name) && (t.personal_columns ?? []).some((c) => !c.confirmed),
  );
  const actions: Record<Step, ReactNode> = {
    2: (
      <>
        <Button
          kind="ghost"
          onClick={() => {
            clearDraft(connector.code);
            navigate('data', 'SOURCES');
          }}
        >
          Huỷ
        </Button>
        <Button kind="primary" type="submit" form={formId} loading={busy} disabled={restoring}>
          Kiểm tra
        </Button>
      </>
    ),
    3: (
      <>
        <Button
          kind="ghost"
          disabled={busy || restoring}
          onClick={() =>
            void run(async () => {
              // A test may have ended since: the edit starts from the connection as it is now.
              if (connection) keep(await getConnection(connection.id));
              setStep(2);
            })
          }
        >
          Quay lại
        </Button>
        <Button
          loading={busy}
          onClick={() => connection && void run(() => checkConnection(connection))}
        >
          Kiểm tra lại
        </Button>
        <Button
          kind="primary"
          loading={busy}
          disabled={!passed || schemas?.length === 0}
          onClick={() => void chooseTables()}
        >
          Chọn dữ liệu
        </Button>
      </>
    ),
    4: (
      <>
        <Button kind="ghost" onClick={() => setStep(3)}>
          Quay lại
        </Button>
        <Button kind="primary" disabled={chosen.size === 0} onClick={() => setStep(5)}>
          Gán Data Space
        </Button>
      </>
    ),
    5: (
      <>
        <Button kind="ghost" onClick={() => setStep(4)}>
          Quay lại
        </Button>
        <Button
          kind="primary"
          loading={busy}
          disabled={
            [...chosen].some((t) => !assign[t]?.data_space_ids?.length || !assign[t]?.owner_id) ||
            (needsMask && !maskConfirmed) ||
            cursorColumns.loading
          }
          onClick={() => void save()}
        >
          Lưu và bắt đầu
        </Button>
      </>
    ),
  };

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Nguồn', 'Kết nối mới']}
        title={`Kết nối ${connector.name}`}
        actions={actions[step]}
      />
      <StepBar current={step} />
      {resumed && (
        <div className="px-da-3xl pt-da-lg">
          <Notice
            tone="info"
            action={
              <Button kind="secondary" size="sm" onClick={restart}>
                Bắt đầu lại
              </Button>
            }
          >
            Đang tiếp tục kết nối làm dở.
            {connectionId && ' Tài khoản và mật khẩu đã lưu của kết nối được giữ.'}
          </Notice>
        </div>
      )}
      {error && (
        <div className="px-da-3xl pt-da-lg">
          <Notice
            tone="error"
            action={
              restoring && (
                <Button kind="secondary" size="sm" loading={busy} onClick={restore}>
                  Thử lại
                </Button>
              )
            }
          >
            {error}
          </Notice>
        </div>
      )}
      {/* What a running request started from does not change under it. */}
      {step <= 3 && (
        <div inert={busy} className="flex flex-1 flex-col">
          {step === 2 && !restoring && (
            <ConnectionStep
              formId={formId}
              connector={connector}
              choice={choice}
              onChoice={(changed) => setChoice((c) => ({ ...c, ...changed }))}
              connections={connections}
              made={made}
              typed={typed}
              onTyped={setTyped}
              settled={sourceId ? connection : null}
              onRestart={restart}
              onSubmit={(saveFirst) => void toTest(saveFirst)}
            />
          )}
          {step === 3 && test && (
            <>
              {connection && !isOwn(connection) && (
                <div className="px-da-3xl pt-da-lg">
                  <Notice tone={connection.status === 'ok' ? 'info' : 'warning'}>
                    {connection.status === 'ok'
                      ? 'Kết nối dùng chung của Data Space khác: đây là kết quả kiểm tra gần nhất ở đó. Nguồn sẽ được kiểm tra riêng khi tạo.'
                      : 'Kết nối dùng chung này chưa kiểm tra đạt. Nhờ Data Space sở hữu nó kiểm tra lại ở màn Kết nối.'}
                  </Notice>
                </div>
              )}
              <TestResult test={test} />
              {connector.schemas && connection?.status === 'ok' && (
                <SchemaChoice
                  found={connection.last_test?.schemas}
                  chosen={schemas ?? []}
                  onChange={(next) => {
                    setSchemas(next);
                    // What another choice was refused for says nothing about this one.
                    setTest(testFromConnection(connection));
                  }}
                />
              )}
            </>
          )}
        </div>
      )}
      {step === 4 && test && (
        <ChooseTables
          test={test}
          skipped={skipped}
          chosen={chosen}
          onToggle={(name, on) =>
            setChosen((s) => {
              const next = new Set(s);
              if (on) next.add(name);
              else next.delete(name);
              return next;
            })
          }
        />
      )}
      {step === 5 && test && (
        <Assign
          test={test}
          mode={choice.mode}
          chosen={chosen}
          assign={assign}
          setAssign={setAssign}
          schedule={schedule}
          setSchedule={setSchedule}
          load={load}
          setLoad={setLoad}
          cursorColumns={cursorColumns.data ?? {}}
          cursorOf={cursorOf}
          needsMask={needsMask}
          maskConfirmed={maskConfirmed}
          setMaskConfirmed={setMaskConfirmed}
        />
      )}
    </div>
  );
}

/** "Bước": done steps show a check in an outlined circle, the current one is filled. */
function StepBar({ current }: { current: number }) {
  return (
    <ol
      aria-label="Các bước kết nối"
      className="flex flex-wrap items-center border-b border-border px-da-3xl py-da-lg"
    >
      {STEPS.map((label, i) => {
        const n = i + 1;
        const state = n < current ? 'done' : n === current ? 'current' : 'todo';
        return (
          <Fragment key={label}>
            {i > 0 && <li aria-hidden className="mx-da-lg h-px w-10 bg-border" />}
            <li
              aria-current={state === 'current' ? 'step' : undefined}
              className="flex items-center gap-da-md"
            >
              <span
                className={cn(
                  'inline-flex size-5 items-center justify-center rounded-full da-caption',
                  state === 'done' && 'border border-foreground text-foreground',
                  state === 'current' && 'bg-foreground text-card',
                  state === 'todo' && 'border border-border-strong text-muted-foreground',
                )}
              >
                {state === 'done' ? <Icon name="check" size={12} label="Xong" /> : n}
              </span>
              <span
                className={cn(
                  state === 'current' ? 'text-foreground da-body-strong' : 'da-body-small',
                  state === 'done' && 'text-foreground',
                  state === 'todo' && 'text-muted-foreground',
                )}
              >
                {label}
              </span>
            </li>
          </Fragment>
        );
      })}
    </ol>
  );
}

function TestResult({ test }: { test: ConnectionTest }) {
  const toast = useToast();
  const ok = test.checks.filter((c) => c.ok).length;
  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      toast({ tone: 'success', message: 'Đã sao chép câu lệnh.' });
    } catch {
      toast({
        tone: 'error',
        message: 'Trình duyệt không cho sao chép; hãy chọn và sao chép tay.',
      });
    }
  };
  return (
    <div className="flex flex-col gap-da-xl px-da-3xl pt-[20px]">
      <div className="flex items-center gap-[10px]">
        <h2 className="text-foreground da-heading-3">Kết quả kiểm tra</h2>
        <span className="text-muted-foreground da-caption">
          {ok}/{test.checks.length} đạt · {formatTime(test.checked_at)}
        </span>
      </div>
      <CheckList checks={test.checks} />
      {test.fix && (
        <section className="flex flex-col gap-da-md">
          <h2 className="text-foreground da-heading-3">Vì sao không đi tiếp được</h2>
          <p className="text-foreground da-body-small">{test.fix.reason}</p>
          <pre className="whitespace-pre-wrap rounded-sm border border-border bg-background px-da-lg py-[10px] text-foreground da-mono">
            {test.fix.sql}
          </pre>
          <div>
            <Button
              kind="ghost"
              size="sm"
              onClick={() => void copy(test.fix!.sql)}
              className="h-auto px-0 py-0 text-primary da-body-strong underline-offset-2 hover:underline"
            >
              Sao chép câu lệnh
            </Button>
          </div>
        </section>
      )}
    </div>
  );
}

const schemaOf = (table: string) => table.split('.')[0];

function ChooseTables({
  test,
  skipped,
  chosen,
  onToggle,
}: {
  test: ConnectionTest;
  /** The tables the scan could not read. */
  skipped: string[];
  chosen: Set<string>;
  onToggle: (name: string, on: boolean) => void;
}) {
  const read = [...new Set(test.tables.map((t) => schemaOf(t.name)))];
  const view = useTableView(test.tables, {
    search: (table) => `${table.name} ${table.description ?? ''}`,
    filters: [
      ...(read.length > 1
        ? [
            {
              id: 'schema',
              label: 'Schema',
              value: (t: ConnectionTest['tables'][number]) => schemaOf(t.name),
            },
          ]
        : []),
      {
        id: 'personal',
        label: 'Dữ liệu cá nhân',
        value: (table) => (table.personal_data ? 'Có' : 'Không'),
      },
    ],
    sorts: [
      { id: 'name', value: (table) => table.name },
      { id: 'rows', value: (table) => table.estimated_rows },
    ],
  });
  return (
    <div className="flex flex-col gap-da-lg px-da-3xl pt-[20px]">
      <div className="flex items-center gap-[10px]">
        <h2 className="text-foreground da-heading-3">Chọn bảng sẽ dùng</h2>
        <span className="text-muted-foreground da-caption">
          {test.tables.length} bảng trong {read.join(', ')} · đã chọn {chosen.size}
        </span>
      </div>
      {skipped.length > 0 && (
        <Notice>
          Chưa đọc được {skipped.length} bảng: {skipped.slice(0, 5).join(', ')}
          {skipped.length > 5 && '…'}. Các bảng này không chọn được.
        </Notice>
      )}
      {test.tables.length === 0 && (
        <p className="text-muted-foreground da-body-small">
          Lượt quét không thấy bảng nào trong schema đã chọn.
        </p>
      )}
      {test.tables.length > 0 && (
        <>
          <TableToolbar view={view} placeholder="Tìm bảng…" searchLabel="Tìm bảng" />
          <table className="w-full table-fixed border-collapse">
            <thead>
              <tr className="border-b border-border text-left text-muted-foreground da-caption">
                <SortableTh view={view} column="name" className="px-da-lg py-da-md font-normal">
                  Bảng
                </SortableTh>
                <SortableTh
                  view={view}
                  column="rows"
                  className="w-[160px] px-da-md py-da-md font-normal"
                >
                  Dòng
                </SortableTh>
              </tr>
            </thead>
            <tbody>
              {view.rows.map((table) => (
                <tr key={table.name} className="border-b border-border">
                  <td className="px-da-lg py-[9px]">
                    <Checkbox
                      checked={chosen.has(table.name)}
                      onChange={(on) => onToggle(table.name, on)}
                    >
                      <span className="flex flex-col gap-[2px]">
                        <span className="text-foreground da-mono">{table.name}</span>
                        {table.description && (
                          <span className="text-muted-foreground da-caption">
                            {table.description}
                          </span>
                        )}
                      </span>
                    </Checkbox>
                  </td>
                  <td className="px-da-md py-[9px] text-muted-foreground da-mono">
                    ~{formatNumber(table.estimated_rows)} dòng
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <TablePager view={view} />
        </>
      )}
    </div>
  );
}

const SCAN_OPTIONS = [
  { value: 'daily_0200', label: 'Mỗi ngày 02:00' },
  { value: 'hourly', label: 'Mỗi giờ' },
  { value: 'weekly_sun_0200', label: 'Mỗi tuần, Chủ nhật 02:00' },
];
const PROFILE_OPTIONS = [
  { value: 'weekly_sun_0300', label: 'Mỗi tuần, Chủ nhật 03:00' },
  { value: 'daily_0300', label: 'Mỗi ngày 03:00' },
  { value: 'monthly_1_0300', label: 'Mỗi tháng, ngày 1 03:00' },
];
type Schedule = Omit<ActivateSource, 'tables'>;

const CHANGE_OPTIONS: { value: LoadPlan['on_schema_change']; label: string }[] = [
  { value: 'pause_and_ask', label: 'Tạm dừng job nạp và hỏi người phụ trách' },
  { value: 'continue_and_notify', label: 'Nạp tiếp và báo người phụ trách' },
];
const METHOD_OPTIONS: { value: LoadPlan['method']; label: string }[] = [
  { value: 'incremental', label: 'Tăng dần theo cột gợi ý' },
  { value: 'full', label: 'Toàn bảng mỗi lần' },
];
const LOAD_SCHEDULE_OPTIONS: { value: LoadPlan['schedule']; label: string }[] = [
  { value: 'hourly', label: 'Mỗi giờ' },
  { value: 'every_2h_daytime', label: 'Mỗi 2 giờ, 8:00–18:00' },
  { value: 'daily_night', label: 'Mỗi ngày 01:00' },
];
const SLA_OPTIONS = [2, 4, 8, 24].map((h) => ({ value: String(h), label: `Trễ quá ${h} giờ` }));
// A Select value for "no cursor": the whole table is read on every run.
const WHOLE_TABLE = '__whole__';

function Assign({
  test,
  mode,
  chosen,
  assign,
  setAssign,
  schedule,
  setSchedule,
  load,
  setLoad,
  cursorColumns,
  cursorOf,
  needsMask,
  maskConfirmed,
  setMaskConfirmed,
}: {
  test: ConnectionTest;
  mode: NewSource['mode'];
  chosen: Set<string>;
  assign: Record<string, TableAssignment>;
  setAssign: (fn: (a: Record<string, TableAssignment>) => Record<string, TableAssignment>) => void;
  schedule: Schedule;
  setSchedule: (fn: (s: Schedule) => Schedule) => void;
  load: LoadPlan;
  setLoad: (fn: (l: LoadPlan) => LoadPlan) => void;
  cursorColumns: Record<string, string[]>;
  cursorOf: (t: { name: string; dataset_id?: string }) => string | null;
  needsMask: boolean;
  maskConfirmed: boolean;
  setMaskConfirmed: (on: boolean) => void;
}) {
  const spaces = useV1(['listDataSpaces'], listDataSpaces);
  const users = useV1(['listUsers'], listUsers);
  const people = useMemo(
    () =>
      (users.data?.items ?? [])
        .filter((u) => u.kind === 'person')
        .map((u) => ({ value: u.id, label: u.display_name })),
    [users.data],
  );
  const tables = test.tables.filter((t) => chosen.has(t.name));
  const ingest = mode === 'ingest';
  const spaceName = (id: string) => spaces.data?.items.find((d) => d.id === id)?.name ?? id;
  const jobsPerSpace = Object.entries(
    tables
      .flatMap((t) => assign[t.name]?.data_space_ids ?? [])
      .reduce<Record<string, number>>((n, id) => ({ ...n, [id]: (n[id] ?? 0) + 1 }), {}),
  );
  const jobCount = jobsPerSpace.reduce((sum, [, n]) => sum + n, 0);
  const view = useTableView(tables, {
    search: (t) => `${t.name} ${t.description ?? ''} ${t.personal_data ?? ''}`,
    filters: [
      {
        id: 'personal',
        label: 'Dữ liệu cá nhân',
        value: (t) => (t.personal_data ? 'Có' : 'Không'),
      },
    ],
    sorts: [
      { id: 'name', value: (t) => t.name },
      { id: 'personal', value: (t) => t.personal_data ?? '' },
    ],
  });
  const pick =
    <K extends keyof TableAssignment>(table: string, key: K) =>
    (value: TableAssignment[K]) =>
      setAssign((a) => ({
        ...a,
        [table]: { ...(a[table] ?? { data_space_ids: [], owner_id: '' }), [key]: value },
      }));

  return (
    <div className="flex flex-1 max-[1023px]:flex-col">
      <div className="flex min-w-0 flex-1 flex-col pl-da-3xl pr-da-2xl">
        <section className="flex flex-col gap-[10px] border-b border-border py-da-xl">
          <div className="flex items-center gap-da-md">
            <h2 className="flex-1 text-foreground da-heading-3">Gán bảng vào Data Space</h2>
            <span className="text-muted-foreground da-caption">
              {tables.length} bảng đã chọn ở bước 4
            </span>
          </div>
          <TableToolbar
            view={view}
            placeholder="Tìm bảng đã chọn…"
            searchLabel="Tìm bảng đã chọn"
          />
          <table className="w-full table-fixed border-collapse">
            <thead>
              <tr className="border-b border-border text-left text-muted-foreground da-caption">
                <SortableTh view={view} column="name" className="px-da-lg py-da-md font-normal">
                  Bảng
                </SortableTh>
                <th className="w-[200px] px-da-md py-da-md font-normal">Data Space</th>
                <th className="w-[200px] px-da-md py-da-md font-normal">Người phụ trách</th>
                {ingest && (
                  <th className="w-[180px] px-da-md py-da-md font-normal">Nạp tăng dần theo</th>
                )}
                <SortableTh
                  view={view}
                  column="personal"
                  className="w-[150px] px-da-md py-da-md font-normal max-[1279px]:hidden"
                >
                  Dữ liệu cá nhân
                </SortableTh>
              </tr>
            </thead>
            <tbody>
              {view.rows.map((t) => (
                <tr key={t.name} className="border-b border-border">
                  <td className="px-da-lg py-[9px]">
                    <div className="flex flex-col gap-[2px]">
                      <span className="text-foreground da-mono">{t.name}</span>
                      {t.description && (
                        <span className="text-muted-foreground da-caption">{t.description}</span>
                      )}
                    </div>
                  </td>
                  <td className="px-da-md py-[9px]">
                    <MultiSelect
                      label={`Data Space của ${t.name}`}
                      placeholder="Chọn Data Space"
                      values={assign[t.name]?.data_space_ids ?? []}
                      onChange={pick(t.name, 'data_space_ids')}
                      options={(spaces.data?.items ?? []).map((d) => ({
                        value: d.id,
                        label: d.name,
                      }))}
                    />
                  </td>
                  <td className="px-da-md py-[9px]">
                    <Select
                      label={`Người phụ trách ${t.name}`}
                      placeholder="Chọn người"
                      value={assign[t.name]?.owner_id || null}
                      onChange={pick(t.name, 'owner_id')}
                      options={people}
                    />
                  </td>
                  {ingest && (
                    <td className="px-da-md py-[9px]">
                      <Select
                        label={`Nạp tăng dần theo của ${t.name}`}
                        value={cursorOf(t) ?? WHOLE_TABLE}
                        onChange={(v) =>
                          setLoad((l) => ({
                            ...l,
                            cursors: { ...l.cursors, [t.name]: v === WHOLE_TABLE ? null : v },
                          }))
                        }
                        options={[
                          { value: WHOLE_TABLE, label: 'Toàn bảng' },
                          ...(cursorColumns[t.dataset_id ?? ''] ?? []).map((c) => ({
                            value: c,
                            label: c,
                          })),
                        ]}
                      />
                    </td>
                  )}
                  <td
                    className={cn(
                      'px-da-md py-[9px] da-body-small max-[1279px]:hidden',
                      t.personal_data ? 'text-foreground' : 'text-muted-foreground',
                    )}
                  >
                    {t.personal_data ?? 'Không'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <TablePager view={view} />
          {needsMask && (
            <Checkbox checked={maskConfirmed} onChange={setMaskConfirmed}>
              Tôi xác nhận các cột dữ liệu cá nhân đánh dấu ở trên được che; bảng chỉ vào lớp ngữ
              cảnh sau khi xác nhận.
            </Checkbox>
          )}
          <p className="text-muted-foreground da-caption">
            Người phụ trách duyệt mọi thay đổi cấu trúc và yêu cầu quyền trên bảng của mình. Một
            bảng có thể dùng ở nhiều Data Space; quyền theo dòng, cột đặt ở Quản trị · Chính sách.
          </p>
        </section>
        <section className="flex flex-col gap-[10px] border-b border-border py-da-xl">
          <h2 className="text-foreground da-heading-3">Quét cấu trúc và hồ sơ dữ liệu</h2>
          <div className="flex gap-da-lg max-[767px]:flex-col">
            <div className="min-w-0 flex-1">
              <Field
                labelTone="muted"
                label="Quét cấu trúc"
                hint="Phát hiện cột thêm, đổi kiểu, bị xoá"
              >
                <Select
                  label="Quét cấu trúc"
                  value={schedule.schema_scan}
                  onChange={(v) => setSchedule((s) => ({ ...s, schema_scan: v }))}
                  options={SCAN_OPTIONS}
                />
              </Field>
            </div>
            <div className="min-w-0 flex-1">
              <Field
                labelTone="muted"
                label="Lập hồ sơ dữ liệu"
                hint="Thống kê giá trị trên mẫu 1%, đã che dữ liệu cá nhân"
              >
                <Select
                  label="Lập hồ sơ dữ liệu"
                  value={schedule.profiling}
                  onChange={(v) => setSchedule((s) => ({ ...s, profiling: v }))}
                  options={PROFILE_OPTIONS}
                />
              </Field>
            </div>
          </div>
        </section>
        {ingest && (
          <section className="flex flex-col gap-[10px] border-b border-border py-da-xl">
            <h2 className="text-foreground da-heading-3">Nạp dữ liệu</h2>
            <div className="grid grid-cols-2 gap-da-lg max-[767px]:grid-cols-1">
              <Field labelTone="muted" label="Cách nạp" hint="Cột của từng bảng chọn ở bảng trên">
                <Select
                  label="Cách nạp"
                  value={load.method}
                  // A new method drops the per-table picks: each table takes the method's default.
                  onChange={(method) => setLoad((l) => ({ ...l, method, cursors: {} }))}
                  options={METHOD_OPTIONS}
                />
              </Field>
              <Field labelTone="muted" label="Lịch nạp">
                <Select
                  label="Lịch nạp"
                  value={load.schedule}
                  onChange={(v) => setLoad((l) => ({ ...l, schedule: v }))}
                  options={LOAD_SCHEDULE_OPTIONS}
                />
              </Field>
              <Field labelTone="muted" label="Cảnh báo trễ" hint="Báo người phụ trách">
                <Select
                  label="Cảnh báo trễ"
                  value={String(load.freshness_sla_hours)}
                  onChange={(v) => setLoad((l) => ({ ...l, freshness_sla_hours: Number(v) }))}
                  options={SLA_OPTIONS}
                />
              </Field>
              <Field labelTone="muted" label="Khi cấu trúc thay đổi">
                <Select
                  label="Khi cấu trúc thay đổi"
                  value={load.on_schema_change}
                  onChange={(v) => setLoad((l) => ({ ...l, on_schema_change: v }))}
                  options={CHANGE_OPTIONS}
                />
              </Field>
            </div>
            <p className="text-muted-foreground da-caption">
              Thử lại khi lỗi, giữ bản ghi lỗi 30 ngày. Sửa từng job sau ở Dữ liệu · Lượt nạp.
            </p>
          </section>
        )}
      </div>
      <aside className="flex w-[400px] shrink-0 flex-col gap-[10px] border-l border-border bg-background px-da-2xl pt-[20px] max-[1023px]:w-full max-[1023px]:border-l-0 max-[1023px]:border-t max-[1023px]:pb-da-xl">
        <h2 className="text-foreground da-heading-3">Sau khi lưu</h2>
        <After label="Cấu trúc">
          Đã quét {tables.length} bảng đã chọn; quét lại{' '}
          {SCAN_OPTIONS.find((o) => o.value === schedule.schema_scan)?.label.toLowerCase()}
        </After>
        {ingest ? (
          <After label="Nạp dữ liệu">
            Tạo {jobCount} job nạp
            {jobsPerSpace.length > 1 &&
              ` (${jobsPerSpace.map(([id, n]) => `${n} ở ${spaceName(id)}`).join(', ')})`}{' '}
            · nạp lần đầu ngay · sau đó{' '}
            {LOAD_SCHEDULE_OPTIONS.find((o) => o.value === load.schedule)?.label.toLowerCase()}
          </After>
        ) : (
          <After label="Truy vấn">Agent hỏi thẳng nguồn, không chép dữ liệu về</After>
        )}
        <After label="Thông báo">Người phụ trách nhận tin khi nạp xong hoặc lỗi</After>
      </aside>
    </div>
  );
}

function After({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-[2px] pb-da-md">
      <span className="text-muted-foreground da-caption">{label}</span>
      <span className="text-foreground da-body-small">{children}</span>
    </div>
  );
}

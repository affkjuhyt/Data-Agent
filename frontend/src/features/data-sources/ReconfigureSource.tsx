import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { Notice } from '../../design-system/Notice';
import { useToast } from '../../design-system/Toast';
import { listCursorColumns, scanSource } from '../../lib/v1/sources';
import {
  openedChoice,
  readSourceSetup,
  sourceChanges,
  writeSourceChanges,
  type Pair,
  type SourceChanges,
  type SourceSetup,
} from '../../lib/v1/sourceSetup';
import { invalidateV1, useV1 } from '../../lib/v1/useV1';
import { After, AssignTables } from './AssignTables';
import { ChooseTables } from './ChooseTables';
import { StepBar } from './StepBar';
import type { TableAssignment } from './connectDraft';

/*
 * "Chọn lại bảng và Data Space": steps 4 and 5 of "Thêm nguồn" on a source in use, filled with its
 * setup. No draft is kept: the server holds the setup, and saving writes only what differs from it.
 */
export function ReconfigureSource({ sourceId }: { sourceId: string }) {
  const setup = useV1(['readSourceSetup', sourceId], () => readSourceSetup(sourceId), {
    cache: false,
  });
  return (
    <AsyncRegion state={setup} what="cấu hình nguồn">
      {(read) =>
        ['active', 'needs_fix'].includes(read.source.status) ? (
          <Reconfigure setup={read} />
        ) : (
          <div className="px-da-3xl py-da-xl">
            <Notice tone="warning">
              Nguồn {read.source.name} đang dừng hoặc chưa kiểm tra đạt. Cho nguồn chạy lại rồi chọn
              lại bảng.
            </Notice>
          </div>
        )
      }
    </AsyncRegion>
  );
}

function Reconfigure({ setup: first }: { setup: SourceSetup }) {
  const { navigate } = useAppState();
  const toast = useToast();
  const [setup, setSetup] = useState(first);
  // What the screen started from: only what differs from it is a change the person made.
  const [opened] = useState(() => openedChoice(first));
  const [step, setStep] = useState<4 | 5>(4);
  const [chosen, setChosen] = useState(() => new Set(Object.keys(opened.tables)));
  const [assign, setAssign] = useState<Record<string, TableAssignment>>(opened.tables);
  const [schedule, setSchedule] = useState(opened.schedule);
  const [load, setLoad] = useState(opened.load);
  const [skipped, setSkipped] = useState<string[]>([]);
  const [maskConfirmed, setMaskConfirmed] = useState(false);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const { source } = setup;
  const ingest = source.mode === 'ingest';
  const tables = setup.tables.filter((t) => chosen.has(t.name));
  const datasetIds = tables.flatMap((t) => (t.dataset_id ? [t.dataset_id] : []));
  const cursorColumns = useV1(
    ['listCursorColumns', ...datasetIds],
    step === 5 && ingest && datasetIds.length ? () => listCursorColumns(datasetIds) : null,
  );
  const cursorOf = (t: { name: string; dataset_id?: string }) =>
    t.name in load.cursors
      ? load.cursors[t.name]
      : load.method === 'incremental'
        ? (cursorColumns.data?.[t.dataset_id ?? '']?.[0] ?? null)
        : null;
  const changesFrom = (now: SourceSetup) =>
    sourceChanges(
      now,
      opened,
      {
        tables: Object.fromEntries(
          [...chosen].map((name) => [name, assign[name] ?? { data_space_ids: [], owner_id: '' }]),
        ),
        schedule,
        load,
      },
      (name) => cursorOf(now.tables.find((t) => t.name === name) ?? { name }),
    );
  const changes = changesFrom(setup);
  const needsMask = changes.steps.some((s) => s.do === 'confirm');
  const placed = (p: Pair) =>
    `${p.table} ở ${setup.spaces.find((d) => d.id === p.space)?.name ?? p.space}`;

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

  const rescan = () =>
    run(async () => {
      setSkipped(await scanSource(source.id));
      setSetup(await readSourceSetup(source.id));
    });

  const save = () =>
    run(async () => {
      setAsking(false);
      // The setup as it is now: someone else, or a save that failed halfway, may have changed it.
      const now = await readSourceSetup(source.id);
      setSetup(now);
      const due = changesFrom(now);
      if (due.blocked.length)
        throw new Error(
          `Bảng đang nạp lần đầu, đợi nạp xong rồi bỏ: ${due.blocked.map(placed).join(', ')}.`,
        );
      if (due.steps.some((s) => s.do === 'confirm') && !maskConfirmed)
        throw new Error('Có cột dữ liệu cá nhân mới được phát hiện; xác nhận che rồi lưu lại.');
      const failed = await writeSourceChanges(source.id, due.steps, load);
      invalidateV1([
        ['listSourceRows'],
        ['getSource'],
        ['listJobs'],
        ['railCounts'],
        ['listCursorColumns'],
      ]);
      if (failed.length) {
        setSetup(await readSourceSetup(source.id));
        toast({
          tone: 'error',
          message: `Chưa lưu hết ${source.name}: ${failed
            .map((f) => [f.table, f.message].filter(Boolean).join(': '))
            .join('; ')}. Bấm lưu lại để làm nốt.`,
        });
        return;
      }
      toast({
        tone: 'success',
        message: due.steps.length ? `Đã lưu ${source.name}.` : 'Không có gì thay đổi.',
      });
      navigate('data', 'SOURCE', source.id);
    });

  const actions =
    step === 4 ? (
      <>
        <Button kind="ghost" onClick={() => navigate('data', 'SOURCES')}>
          Huỷ
        </Button>
        <Button loading={busy} onClick={() => void rescan()}>
          Quét lại
        </Button>
        <Button kind="primary" disabled={chosen.size === 0 || busy} onClick={() => setStep(5)}>
          Gán Data Space
        </Button>
      </>
    ) : (
      <>
        <Button kind="ghost" disabled={busy} onClick={() => setStep(4)}>
          Quay lại
        </Button>
        <Button
          kind="primary"
          loading={busy}
          disabled={
            [...chosen].some((t) => !assign[t]?.data_space_ids.length || !assign[t]?.owner_id) ||
            (needsMask && !maskConfirmed) ||
            cursorColumns.loading
          }
          onClick={() => (changes.removed.length ? setAsking(true) : void save())}
        >
          Lưu thay đổi
        </Button>
      </>
    );

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Dữ liệu', 'Nguồn dữ liệu', source.name]}
        title="Chọn lại bảng và Data Space"
        actions={actions}
      />
      <StepBar current={step} />
      {error && (
        <div className="px-da-3xl pt-da-lg">
          <Notice tone="error">{error}</Notice>
        </div>
      )}
      <div inert={busy} className="flex flex-1 flex-col">
        {step === 4 ? (
          <>
            <ChooseTables
              tables={setup.tables}
              skipped={skipped}
              chosen={chosen}
              onToggle={(name, on) =>
                setChosen((names) => {
                  const next = new Set(names);
                  if (on) next.add(name);
                  else next.delete(name);
                  return next;
                })
              }
            />
            {chosen.size === 0 && (
              <p className="px-da-3xl pt-da-lg text-muted-foreground da-body-small">
                Chọn ít nhất một bảng. Muốn ngừng cả nguồn, dùng Tạm dừng hoặc Lưu trữ ở danh sách
                nguồn.
              </p>
            )}
          </>
        ) : (
          <AssignTables
            tables={tables}
            mode={ingest ? 'ingest' : 'federated'}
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
            opened={opened}
            spaceIds={setup.spaces.map((d) => d.id)}
            after={<Changes changes={changes} placed={placed} />}
          />
        )}
      </div>
      <ConfirmDialog
        open={asking}
        title={`Bỏ ${changes.removed.length} bảng khỏi Data Space?`}
        confirmLabel="Bỏ và lưu"
        onCancel={() => setAsking(false)}
        onConfirm={() => void save()}
      >
        <ul className="list-disc pb-da-md pl-da-xl">
          {changes.removed.map((p) => (
            <li key={`${p.space}|${p.table}`}>{placed(p)}</li>
          ))}
        </ul>
        Agent, chỉ số và báo cáo ở đó sẽ không đọc được bảng này nữa.
        {ingest && ' Job nạp tạm dừng.'} Dữ liệu đã nạp vẫn giữ.
      </ConfirmDialog>
    </div>
  );
}

/** "Sau khi lưu": only what changes. */
function Changes({
  changes: { steps, added, removed },
  placed,
}: {
  changes: SourceChanges;
  placed: (p: Pair) => string;
}) {
  if (steps.length === 0)
    return <p className="text-muted-foreground da-body-small">Chưa có gì thay đổi.</p>;
  const count = (does: string) => steps.filter((s) => s.do === does).length;
  const reloaded = [
    ...new Set(
      steps.flatMap((s) =>
        s.do === 'job' && (s.body.mode || s.body.cursor_column) ? s.table : [],
      ),
    ),
  ];
  const jobs = [
    [count('create'), 'Tạo', 'nạp lần đầu ngay'],
    [count('resume'), 'Chạy tiếp', 'từ chỗ đã dừng'],
    [count('pause'), 'Tạm dừng', 'dữ liệu đã nạp vẫn giữ'],
  ] as const;
  return (
    <>
      {added.length > 0 && <After label="Thêm">{added.map(placed).join(', ')}</After>}
      {removed.length > 0 && <After label="Bỏ">{removed.map(placed).join(', ')}</After>}
      {jobs.map(
        ([n, verb, then]) =>
          n > 0 && (
            <After key={verb} label={`${verb} job nạp`}>
              {n} job · {then}
            </After>
          ),
      )}
      {reloaded.length > 0 && (
        <After label="Nạp lại từ đầu">
          {reloaded.join(', ')}: bảng sẽ được nạp lại toàn bộ vì đổi cách nạp
        </After>
      )}
      {added.length + removed.length + reloaded.length === 0 && (
        <After label="Thiết lập">Đổi người phụ trách hoặc lịch của nguồn và job đang có</After>
      )}
    </>
  );
}

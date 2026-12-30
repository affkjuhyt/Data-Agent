import { useMemo, type ReactNode } from 'react';
import { Checkbox } from '../../design-system/Checkbox';
import { Field } from '../../design-system/Field';
import { MultiSelect, Select } from '../../design-system/Select';
import { Table } from '../../design-system/Table';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { cn } from '../../lib/utils';
import { listAccessPolicies } from '../../lib/v1/adminAccess';
import { listDataSpaces, listUsers } from '../../lib/v1/api';
import {
  cursorFor,
  type ConnectionTest,
  type LoadPlan,
  type NewJob,
  type NewSource,
  type ScanSchedule,
} from '../../lib/v1/sources';
import { useV1 } from '../../lib/v1/useV1';
import type { TableAssignment } from './connectDraft';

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

const CHANGE_OPTIONS: { value: NewJob['on_schema_change']; label: string }[] = [
  { value: 'pause_and_ask', label: 'Tạm dừng job nạp và hỏi người phụ trách' },
  { value: 'continue_and_notify', label: 'Nạp tiếp và báo người phụ trách' },
];
const METHOD_OPTIONS: { value: LoadPlan['method']; label: string }[] = [
  { value: 'incremental', label: 'Tăng dần theo cột gợi ý' },
  { value: 'full', label: 'Toàn bảng mỗi lần' },
];
const LOAD_SCHEDULE_OPTIONS = [
  { value: 'hourly', label: 'Mỗi giờ' },
  { value: 'every_2h_daytime', label: 'Mỗi 2 giờ, 8:00–18:00' },
  { value: 'daily_night', label: 'Mỗi ngày 01:00' },
];
const SLA_OPTIONS = [2, 4, 8, 24].map((h) => ({ value: String(h), label: `Trễ quá ${h} giờ` }));
// A Select value for "no cursor": the whole table is read on every run.
const WHOLE_TABLE = '__whole__';
// Its value for a setting the jobs do not share: null in the plan.
const AS_EACH_JOB = '__each__';

type Option = { value: string; label: string };

/** The options, with what the source had when opened: its own value, or "as each job has it". */
function withOpened(
  options: Option[],
  opened: string | null | undefined,
  label: (value: string) => string,
): Option[] {
  if (opened === undefined || options.some((o) => o.value === opened)) return options;
  return opened === null
    ? [{ value: AS_EACH_JOB, label: 'Giữ như từng job' }, ...options]
    : [{ value: opened, label: label(opened) }, ...options];
}
const cronLabel = (cron: string) => (cron ? `Theo lịch riêng (${cron})` : 'Không chạy theo lịch');
const eachOrNull = (value: string) => (value === AS_EACH_JOB ? null : value);

/** Step 5: each chosen table's Data Spaces and owner, the schedules, and what saving will do. */
export function AssignTables({
  tables,
  mode,
  assign,
  setAssign,
  schedule,
  setSchedule,
  load,
  setLoad,
  cursorColumns,
  needsMask,
  maskConfirmed,
  setMaskConfirmed,
  opened,
  spaceIds,
  after,
}: {
  tables: ConnectionTest['tables'];
  mode: NewSource['mode'];
  assign: Record<string, TableAssignment>;
  setAssign: (fn: (a: Record<string, TableAssignment>) => Record<string, TableAssignment>) => void;
  schedule: ScanSchedule;
  setSchedule: (fn: (s: ScanSchedule) => ScanSchedule) => void;
  load: LoadPlan;
  setLoad: (fn: (l: LoadPlan) => LoadPlan) => void;
  cursorColumns: Record<string, string[]>;
  needsMask: boolean;
  maskConfirmed: boolean;
  setMaskConfirmed: (on: boolean) => void;
  /** A source in use: the schedules it had when opened, offered beside the usual ones. */
  opened?: { schedule: ScanSchedule; load: LoadPlan };
  /** The Data Spaces offered; every one by default. */
  spaceIds?: string[];
  /** What saving will do, in place of a new source's summary. */
  after?: ReactNode;
}) {
  const spaces = useV1(['listDataSpaces'], listDataSpaces);
  const users = useV1(['listUsers'], listUsers);
  // Read by stewards and admins only; for others the count is left out.
  const policies = useV1(['listAccessPolicies'], listAccessPolicies);
  const policiesOf = (datasetId: string | undefined) =>
    (policies.data?.items ?? []).filter(
      (p) => p.status === 'active' && datasetId && p.dataset_ids.includes(datasetId),
    ).length;
  const people = useMemo(
    () =>
      (users.data?.items ?? [])
        .filter((u) => u.kind === 'person')
        .map((u) => ({ value: u.id, label: u.display_name })),
    [users.data],
  );
  const offered = (spaces.data?.items ?? []).filter((d) => !spaceIds || spaceIds.includes(d.id));
  const scanOptions = withOpened(SCAN_OPTIONS, opened?.schedule.schema_scan, cronLabel);
  const profileOptions = withOpened(PROFILE_OPTIONS, opened?.schedule.profiling, cronLabel);
  const scheduleOptions = withOpened(LOAD_SCHEDULE_OPTIONS, opened?.load.schedule, cronLabel);
  const slaOptions = withOpened(
    SLA_OPTIONS,
    opened && (opened.load.freshness_sla_hours?.toString() ?? null),
    (hours) => `Trễ quá ${hours} giờ`,
  );
  const changeOptions = withOpened(
    CHANGE_OPTIONS,
    opened?.load.on_schema_change,
    () => 'Nạp tiếp, không báo',
  );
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
          <Table className="w-full border-collapse">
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
                      {policiesOf(t.dataset_id) > 0 && (
                        <span className="text-muted-foreground da-caption">
                          {policiesOf(t.dataset_id)} chính sách đi theo bảng này
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-da-md py-[9px]">
                    <MultiSelect
                      label={`Data Space của ${t.name}`}
                      placeholder="Chọn Data Space"
                      values={assign[t.name]?.data_space_ids ?? []}
                      onChange={pick(t.name, 'data_space_ids')}
                      options={offered.map((d) => ({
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
                        value={cursorFor(load, t, cursorColumns) ?? WHOLE_TABLE}
                        onChange={(v) =>
                          setLoad((l) => ({
                            ...l,
                            cursors: { ...l.cursors, [t.name]: v === WHOLE_TABLE ? null : v },
                          }))
                        }
                        options={[
                          { value: WHOLE_TABLE, label: 'Toàn bảng' },
                          ...[
                            ...new Set([
                              ...(cursorColumns[t.dataset_id ?? ''] ?? []),
                              ...[opened?.load.cursors[t.name] ?? []].flat(),
                            ]),
                          ].map((c) => ({ value: c, label: c })),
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
          </Table>
          <TablePager view={view} />
          {needsMask && (
            <Checkbox checked={maskConfirmed} onChange={setMaskConfirmed}>
              Tôi xác nhận các cột dữ liệu cá nhân đánh dấu ở trên được che; bảng chỉ vào lớp ngữ
              cảnh sau khi xác nhận.
            </Checkbox>
          )}
          <p className="text-muted-foreground da-caption">
            Người phụ trách duyệt mọi thay đổi cấu trúc và yêu cầu quyền trên bảng của mình. Một
            bảng có thể dùng ở nhiều Data Space; chính sách đặt ở Data Space của nguồn (Quản trị ·
            Chính sách) đi theo bảng.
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
                  options={scanOptions}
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
                  options={profileOptions}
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
                  value={load.schedule ?? AS_EACH_JOB}
                  onChange={(v) => setLoad((l) => ({ ...l, schedule: eachOrNull(v) }))}
                  options={scheduleOptions}
                />
              </Field>
              <Field labelTone="muted" label="Cảnh báo trễ" hint="Báo người phụ trách">
                <Select
                  label="Cảnh báo trễ"
                  value={load.freshness_sla_hours?.toString() ?? AS_EACH_JOB}
                  onChange={(v) =>
                    setLoad((l) => ({
                      ...l,
                      freshness_sla_hours: v === AS_EACH_JOB ? null : Number(v),
                    }))
                  }
                  options={slaOptions}
                />
              </Field>
              <Field labelTone="muted" label="Khi cấu trúc thay đổi">
                <Select
                  label="Khi cấu trúc thay đổi"
                  value={load.on_schema_change ?? AS_EACH_JOB}
                  onChange={(v) =>
                    setLoad((l) => ({
                      ...l,
                      on_schema_change: eachOrNull(v) as LoadPlan['on_schema_change'],
                    }))
                  }
                  options={changeOptions}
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
        {after ?? (
          <>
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
          </>
        )}
      </aside>
    </div>
  );
}

export function After({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-[2px] pb-da-md">
      <span className="text-muted-foreground da-caption">{label}</span>
      <span className="text-foreground da-body-small">{children}</span>
    </div>
  );
}

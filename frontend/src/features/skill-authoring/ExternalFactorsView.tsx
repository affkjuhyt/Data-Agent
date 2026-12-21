import { useState, type CSSProperties, type ReactNode } from 'react';
import { Line, LineChart, ResponsiveContainer, Tooltip, YAxis } from 'recharts';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { SkeletonRows } from '../../design-system/SkeletonRow';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { StatusChip } from '../../design-system/StatusChip';
import { cn } from '../../lib/utils';
import type {
  ExternalFactor,
  FactorVerdict,
  SkillRun,
  SkillRunForm,
} from '../../lib/v1/skillAuthoring';
import { Dialog } from '../../design-system/Dialog';
import { Table } from '../../design-system/Table';

/*
 * "P03 · Tìm yếu tố bên ngoài" (2293:18368, UC-03-02): the approved external series compared
 * with a metric — lag, correlation, a Granger test, and a verdict — with the reminder that moving
 * together is not causing. Picking a series shows it over the metric on the right; both are
 * indexed to one 0…1 scale by the server, so there is one axis. When nothing is significant the
 * screen says so instead of forcing a result.
 */
const VERDICT: Record<FactorVerdict, { label: string; tone: 'success' | 'idle' }> = {
  worth: { label: 'Đáng xem', tone: 'success' },
  weak: { label: 'Yếu', tone: 'idle' },
  random: { label: 'Ngẫu nhiên', tone: 'idle' },
};

export function ExternalFactorsView({
  form,
  run,
  loading,
  error,
  metric,
  busy,
  onChangeMetric,
  addButton,
}: {
  form: SkillRunForm;
  run: SkillRun | null;
  loading: boolean;
  error?: string;
  metric: string | undefined;
  busy: boolean;
  onChangeMetric: (metric: string) => void;
  addButton: ReactNode;
}) {
  const [picking, setPicking] = useState(false);
  const [choice, setChoice] = useState<string | null>(metric ?? null);
  const [selected, setSelected] = useState<string>();
  const search = run?.external;
  const metricParam = form.params.find((p) => p.key === 'metric');
  const factor =
    search?.factors.find((f) => f.id === selected) ?? search?.factors.find((f) => f.overlay);

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Agents', 'Kỹ năng', form.name]}
        title={search?.title ?? form.name}
        description={search?.scope_text}
        actions={
          <>
            <Button kind="ghost" loading={busy} disabled={busy} onClick={() => setPicking(true)}>
              Đổi chỉ số
            </Button>
            {addButton}
          </>
        }
      />
      <div className="flex flex-1 max-[1279px]:flex-col">
        <section className="flex min-w-0 flex-1 flex-col gap-da-lg pb-da-2xl pl-da-3xl pr-da-2xl pt-da-xl">
          {error && <Notice tone="error">{error}</Notice>}
          {loading && <SkeletonRows count={4} label="Đang tải kết quả…" />}
          {!loading && !search && !error && (
            <p className="text-muted-foreground da-body-small">Chưa có lần chạy nào.</p>
          )}
          {search && (
            <>
              {search.stale && (
                <Notice tone="warning">
                  Dữ liệu cũ: danh mục chuỗi bên ngoài chưa cập nhật hơn 30 ngày trước ngày xét.
                </Notice>
              )}
              <p className="rounded-md bg-background px-[14px] py-[10px] text-foreground da-body-small">
                Đi cùng nhau không có nghĩa là gây ra nhau. Kết quả dưới đây là giả thuyết để kiểm
                tra thêm, không phải kết luận.
              </p>
              {search.factors.length === 0 ? (
                <EmptyState
                  icon="search"
                  title="Không tìm thấy yếu tố bên ngoài"
                  description={
                    search.summary ??
                    'Không chuỗi nào đã duyệt có liên hệ có ý nghĩa với chỉ số này. Agent không ép ra kết luận.'
                  }
                />
              ) : (
                <FactorTable factors={search.factors} current={factor?.id} onSelect={setSelected} />
              )}
              {search.excluded && search.excluded.length > 0 && (
                <ul className="flex flex-col gap-[2px] text-muted-foreground da-caption">
                  {search.excluded.map((x) => (
                    <li key={x.name}>
                      Bỏ qua {x.name}: {x.reason}
                    </li>
                  ))}
                </ul>
              )}
              <p className="text-muted-foreground da-caption">{search.method_note}</p>
            </>
          )}
        </section>
        <aside className="flex w-[360px] shrink-0 flex-col gap-[10px] border-l border-border bg-background px-da-2xl pb-da-2xl pt-[20px] max-[1279px]:w-full max-[1279px]:border-l-0 max-[1279px]:border-t">
          {factor?.overlay ? (
            <Overlay overlay={factor.overlay} />
          ) : (
            factor && (
              <p className="text-muted-foreground da-body-small">
                “{factor.name}” không có ý nghĩa thống kê nên không vẽ so sánh.
              </p>
            )
          )}
          <p className="text-muted-foreground da-caption">
            Chỉ dùng chuỗi bên ngoài đã được duyệt đưa vào hệ thống
          </p>
        </aside>
      </div>
      {metricParam && (
        <Dialog
          open={picking}
          title="Đổi chỉ số"
          onClose={() => setPicking(false)}
          footer={
            <>
              <Button kind="ghost" onClick={() => setPicking(false)}>
                Huỷ
              </Button>
              <Button
                kind="primary"
                disabled={!choice}
                onClick={() => {
                  setPicking(false);
                  setSelected(undefined);
                  if (choice) onChangeMetric(choice);
                }}
              >
                Tìm lại
              </Button>
            </>
          }
        >
          <Select
            label="Chỉ số"
            options={metricParam.options}
            value={choice}
            onChange={setChoice}
          />
        </Dialog>
      )}
    </div>
  );
}

function FactorTable({
  factors,
  current,
  onSelect,
}: {
  factors: ExternalFactor[];
  current: string | undefined;
  onSelect: (id: string) => void;
}) {
  const view = useTableView(factors, {
    search: (f) => `${f.name} ${f.source_text} ${f.lag_text} ${f.correlation_text} ${f.test_text}`,
    filters: [{ id: 'verdict', label: 'Kết luận', value: (f) => VERDICT[f.verdict].label }],
    sorts: [
      { id: 'name', value: (f) => f.name },
      { id: 'source', value: (f) => f.source_text },
      { id: 'lag', value: (f) => f.lag_text },
      { id: 'corr', value: (f) => f.correlation_text },
      { id: 'test', value: (f) => f.test_text },
      { id: 'verdict', value: (f) => VERDICT[f.verdict].label },
    ],
    pageSize: 50,
  });
  return (
    <>
      <TableToolbar view={view} placeholder="Tìm chuỗi…" searchLabel="Tìm chuỗi" />
      <Table className="w-full border-collapse">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground da-caption">
            <SortableTh view={view} column="name" className="px-da-lg py-da-md font-normal">
              Chuỗi
            </SortableTh>
            <SortableTh
              view={view}
              column="source"
              className="w-[150px] px-da-lg py-da-md font-normal"
            >
              Nguồn
            </SortableTh>
            <SortableTh view={view} column="lag" className="w-[80px] px-da-lg py-da-md font-normal">
              Độ trễ
            </SortableTh>
            <SortableTh
              view={view}
              column="corr"
              className="w-[90px] px-da-lg py-da-md font-normal"
            >
              Tương quan
            </SortableTh>
            <SortableTh
              view={view}
              column="test"
              className="w-[110px] px-da-lg py-da-md font-normal"
            >
              Kiểm định
            </SortableTh>
            <SortableTh
              view={view}
              column="verdict"
              className="w-[130px] px-da-lg py-da-md font-normal"
            >
              Kết luận
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((f) => {
            const v = VERDICT[f.verdict];
            return (
              <tr
                key={f.id}
                className={cn('border-b border-border', f.id === current && 'bg-subtle')}
              >
                <td className="px-da-lg py-[9px] text-foreground da-body-strong">
                  <Button
                    wrap
                    kind="ghost"
                    size="sm"
                    type="button"
                    aria-pressed={f.id === current}
                    onClick={() => onSelect(f.id)}
                    className="text-left hover:underline"
                  >
                    {f.name}
                  </Button>
                </td>
                <td className="px-da-lg py-[9px] text-muted-foreground da-caption">
                  {f.source_text}
                </td>
                <td className="px-da-lg py-[9px] text-foreground da-mono">{f.lag_text}</td>
                <td className="px-da-lg py-[9px] text-foreground da-mono">{f.correlation_text}</td>
                <td
                  className={cn(
                    'px-da-lg py-[9px] da-mono',
                    f.significant ? 'text-foreground' : 'text-muted-foreground',
                  )}
                >
                  {f.test_text}
                </td>
                <td className="px-da-lg py-[9px]">
                  <StatusChip tone={v.tone}>{v.label}</StatusChip>
                </td>
              </tr>
            );
          })}
        </tbody>
      </Table>
      <TablePager view={view} />
    </>
  );
}

const AXIS = 'var(--muted-foreground)';
const tooltipStyle: CSSProperties = {
  background: 'var(--card)',
  border: '1px solid var(--border)',
  borderRadius: 'var(--radius-md)',
  fontSize: 12,
  color: 'var(--foreground)',
  padding: '6px 8px',
};

interface OverlayRow {
  factor: number | null;
  metric: number | null;
}

function OverlayTip({
  active,
  payload,
}: {
  active?: boolean;
  payload?: ReadonlyArray<{ name?: string | number; value?: unknown }>;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div style={tooltipStyle}>
      {payload.map((item) => (
        <div key={String(item.name)}>
          {item.name}: {typeof item.value === 'number' ? item.value.toFixed(2) : '—'}
        </div>
      ))}
    </div>
  );
}

/* Two indexed series on one scale (no second axis), legend below, the agent's reading under it. */
export function Overlay({ overlay }: { overlay: NonNullable<ExternalFactor['overlay']> }) {
  const length = Math.max(overlay.factor.length, overlay.metric.length);
  const rows: OverlayRow[] = Array.from({ length }, (_, index) => ({
    factor: overlay.factor[index] ?? null,
    metric: overlay.metric[index] ?? null,
  }));
  return (
    <>
      <h2 className="text-foreground da-heading-3">{overlay.title}</h2>
      <figure
        className="m-0 h-[160px] w-full"
        aria-label={`${overlay.factor_label} và ${overlay.metric_label}, chỉ số hoá cùng thang`}
      >
        <ResponsiveContainer width={300} height={160}>
          <LineChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
            <YAxis
              domain={[0, 1]}
              ticks={[0, 0.5, 1]}
              stroke={AXIS}
              fontSize={12}
              tickLine={false}
              axisLine={false}
              width={28}
            />
            <Tooltip content={OverlayTip} />
            <Line
              type="monotone"
              dataKey="factor"
              name={overlay.factor_label}
              stroke="var(--chart-2)"
              strokeWidth={2}
              dot={false}
              isAnimationActive={false}
            />
            <Line
              type="monotone"
              dataKey="metric"
              name={overlay.metric_label}
              stroke="var(--chart-3)"
              strokeWidth={2}
              dot={false}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </figure>
      <div className="flex flex-wrap items-center gap-da-lg">
        <span className="inline-flex items-center gap-da-sm text-muted-foreground da-caption">
          <span aria-hidden className="h-[2px] w-3 bg-chart-2" />
          {overlay.factor_label}
        </span>
        <span className="inline-flex items-center gap-da-sm text-muted-foreground da-caption">
          <span aria-hidden className="h-[2px] w-3 bg-chart-3" />
          {overlay.metric_label}
        </span>
      </div>
      <p className="text-foreground da-body-small">{overlay.note}</p>
    </>
  );
}

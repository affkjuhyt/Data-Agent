import { useMemo, useState } from 'react';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button } from '../../design-system/Button';
import { useCapabilities } from '../../components/shell/useCapabilities';
import { ConfirmDialog } from '../../design-system/ConfirmDialog';
import { EmptyState } from '../../design-system/EmptyState';
import { ManagePage } from '../../design-system/ManagePage';
import { Notice } from '../../design-system/Notice';
import { useTableView } from '../../design-system/tableView';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { cn } from '../../lib/utils';
import {
  listQualityRules,
  RULE_SEVERITY,
  updateQualityRule,
  type CheckState,
  type QualityRule,
} from '../../lib/v1/dataProducts';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { AddRuleDialog } from './AddRuleDialog';

/*
 * Pattern E (docs/design/ui.md §4.1): where the rules stand at a glance, then every rule run after
 * each load and pipeline run, with its level, the last seven days and the current result.
 */
const CURRENT: Record<
  CheckState,
  { tone: 'success' | 'warning' | 'error'; label: string; bar: string; day: string }
> = {
  pass: { tone: 'success', label: 'Đạt', bar: 'bg-success', day: 'bg-success/50' },
  warn: { tone: 'warning', label: 'Cảnh báo', bar: 'bg-warning', day: 'bg-warning' },
  fail: { tone: 'error', label: 'Vi phạm', bar: 'bg-destructive', day: 'bg-destructive' },
};
const STATES = ['pass', 'warn', 'fail'] as const;
const NOT_RUN = 'Chưa chạy';

const stateOf = (rule: QualityRule) => (rule.current ? CURRENT[rule.current.state].label : NOT_RUN);

export default function QualityRulesPage() {
  const rules = useV1(['listQualityRules'], listQualityRules);
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [disabling, setDisabling] = useState<QualityRule | null>(null);
  const items = useMemo(() => rules.data?.items ?? [], [rules.data]);
  const view = useTableView(items, {
    search: (r) =>
      `${r.name} ${r.target} ${RULE_SEVERITY[r.severity]} ${r.owner.name} ${stateOf(r)}`,
    filters: [
      { id: 'current', label: 'Hiện tại', value: stateOf },
      { id: 'severity', label: 'Mức', value: (r) => RULE_SEVERITY[r.severity] },
      { id: 'owner', label: 'Người phụ trách', value: (r) => r.owner.name },
    ],
    sorts: [
      { id: 'name', value: (r) => r.name },
      { id: 'target', value: (r) => r.target },
      { id: 'week', value: (r) => r.last_7d.filter((day) => day === 'fail').length },
      { id: 'current', value: stateOf },
    ],
    url: true,
  });
  // Changing a rule needs admin_data (the api's 403 otherwise): readers see the board only.
  const canEdit = useCapabilities().has('admin_data');
  const disable = useV1Mutation(
    (rule: QualityRule) => updateQualityRule(rule.id, { status: 'disabled' }),
    {
      invalidates: [['listQualityRules']],
      onSuccess: (_, rule) => {
        setDisabling(null);
        toast({ tone: 'success', message: `Đã tắt “${rule.name}”.` });
      },
    },
  );
  const update = useV1Mutation(
    ({ rule, change }: { rule: QualityRule; change: Parameters<typeof updateQualityRule>[1] }) =>
      updateQualityRule(rule.id, change),
    {
      invalidates: [['listQualityRules']],
      onSuccess: (_, { rule, change }) => {
        setDisabling(null);
        toast({
          tone: 'success',
          message:
            change.status === 'disabled'
              ? `Đã tắt “${rule.name}”.`
              : `“${rule.name}” giờ ở mức ${RULE_SEVERITY[change.severity ?? rule.severity]}.`,
        });
      },
      onError: (e) => toast({ tone: 'error', message: e.message }),
    },
  );

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        kind="quality"
        breadcrumb={['Dữ liệu', 'Chất lượng']}
        title="Chất lượng dữ liệu"
        description="Quy tắc chạy sau mỗi lần nạp và mỗi lần pipeline chạy."
      />
      {items.length > 0 && <Summary rules={items} />}
      <ManagePage
        view={view}
        noun="quy tắc"
        searchPlaceholder="Tìm quy tắc, bảng hoặc cột"
        rowKey={(r) => r.id}
        rowLabel={(r) => r.name}
        loading={rules.loading && !rules.data}
        error={
          rules.error && !rules.data ? (
            <Notice
              tone="error"
              action={
                <Button kind="secondary" size="sm" onClick={rules.reload}>
                  Thử lại
                </Button>
              }
            >
              Không tải được quy tắc chất lượng. {rules.error.message}
            </Notice>
          ) : undefined
        }
        empty={
          <div className="px-6 py-6">
            <EmptyState
              icon="shield"
              title="Chưa có quy tắc chất lượng"
              description="Thêm quy tắc để kiểm tra dữ liệu sau mỗi lần nạp."
              action={
                <Button kind="primary" onClick={() => setAdding(true)}>
                  Thêm quy tắc
                </Button>
              }
            />
          </div>
        }
        onCreate={canEdit ? () => setAdding(true) : undefined}
        createLabel="Thêm quy tắc"
        rowActions={
          canEdit
            ? (r) => [
                {
                  label: r.severity === 'block' ? 'Đổi thành Cảnh báo' : 'Đổi thành Chặn',
                  onSelect: () =>
                    update.run({
                      rule: r,
                      change: { severity: r.severity === 'block' ? 'warn' : 'block' },
                    }),
                },
                { kind: 'separator' },
                { label: 'Tắt quy tắc', danger: true, onSelect: () => setDisabling(r) },
              ]
            : undefined
        }
        columns={[
          {
            id: 'name',
            header: 'Quy tắc',
            cell: (r) => <span className="font-medium">{r.name}</span>,
          },
          {
            id: 'target',
            header: 'Áp vào',
            cell: (r) => (
              <span className="break-words font-mono text-[12px] text-muted-foreground">
                {r.target}
              </span>
            ),
          },
          {
            header: 'Mức',
            cell: (r) => (
              <span className={r.severity === 'block' ? 'font-medium' : 'text-muted-foreground'}>
                {RULE_SEVERITY[r.severity]}
              </span>
            ),
          },
          { id: 'week', header: '7 ngày', cell: (r) => <WeekStrip days={r.last_7d} /> },
          {
            id: 'current',
            header: 'Hiện tại',
            cell: (r) =>
              r.current ? (
                <StatusChip tone={CURRENT[r.current.state].tone}>
                  {CURRENT[r.current.state].label}
                  {r.current.value_text ? `: ${r.current.value_text}` : ''}
                </StatusChip>
              ) : (
                <StatusChip tone="idle">{NOT_RUN}</StatusChip>
              ),
          },
          {
            header: 'Người phụ trách',
            cell: (r) => <span className="text-muted-foreground">{r.owner.name}</span>,
          },
        ]}
      />
      {adding && (
        <AddRuleDialog
          onClose={() => setAdding(false)}
          onAdded={(name) => {
            setAdding(false);
            toast({ tone: 'success', message: `Đã tạo “${name}”, bạn là chủ sở hữu.` });
          }}
        />
      )}
      <ConfirmDialog
        open={disabling !== null}
        title={`Tắt “${disabling?.name ?? ''}”?`}
        confirmLabel="Tắt quy tắc"
        loading={disable.pending}
        error={disable.error?.message}
        onConfirm={() => disabling && disable.run(disabling)}
        onCancel={() => setDisabling(null)}
      >
        Quy tắc thôi chạy sau mỗi lần nạp. Kết quả cũ vẫn giữ để đối chiếu.
      </ConfirmDialog>
    </div>
  );
}

/** Three figures before the table: where the rules stand now, how they split, at what level. */
function Summary({ rules }: { rules: QualityRule[] }) {
  const count = (state: CheckState | null) =>
    rules.filter((r) => (r.current?.state ?? null) === state).length;
  const split = [
    ...STATES.map((s) => ({ label: CURRENT[s].label, count: count(s), className: CURRENT[s].bar })),
    { label: NOT_RUN, count: count(null), className: 'bg-border-strong' },
  ];
  const broken = count('fail') + count('warn');
  const notRun = count(null);
  const blocking = rules.filter((r) => r.severity === 'block').length;
  return (
    <section
      aria-label="Tóm tắt chất lượng"
      className="grid grid-cols-3 gap-3 border-b border-border px-6 py-4 max-[1023px]:grid-cols-1"
    >
      <div className="flex flex-col gap-1 rounded-lg border border-border bg-card p-4">
        <h2 className="text-[13px] text-muted-foreground">Hiện tại</h2>
        <p className="text-[24px] font-semibold leading-8 tabular-nums">
          {broken > 0
            ? `${broken} không đạt`
            : notRun === rules.length
              ? 'Chưa chạy'
              : notRun > 0
                ? `${notRun} chưa chạy`
                : 'Tất cả đạt'}
        </p>
        <p className="text-[12px] text-muted-foreground">trên {rules.length} quy tắc đang bật</p>
      </div>
      <div className="flex flex-col gap-2 rounded-lg border border-border bg-card p-4">
        <h2 className="text-[13px] text-muted-foreground">Phân bố</h2>
        <div className="flex h-2 overflow-hidden rounded-full bg-muted" aria-hidden>
          {split.map((part) =>
            part.count ? (
              <span
                key={part.label}
                className={part.className}
                style={{ width: `${(part.count / rules.length) * 100}%` }}
              />
            ) : null,
          )}
        </div>
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
          {split.map((part) => (
            <li key={part.label} className="tabular-nums">
              {part.label} <span className="font-medium">{part.count}</span>
            </li>
          ))}
        </ul>
      </div>
      <div className="flex flex-col gap-1 rounded-lg border border-border bg-card p-4">
        <h2 className="text-[13px] text-muted-foreground">Theo mức</h2>
        <p className="text-[24px] font-semibold leading-8 tabular-nums">{blocking} chặn</p>
        <p className="text-[12px] text-muted-foreground">
          {rules.length - blocking} chỉ cảnh báo. Chặn: dữ liệu mới không được dùng, chỉ số giữ số
          lần đạt gần nhất. Cảnh báo: dữ liệu vẫn dùng, người phụ trách được báo.
        </p>
      </div>
    </section>
  );
}

// The strip is colour only, so screen readers get the count in words.
function WeekStrip({ days }: { days: (CheckState | null)[] }) {
  const counts = STATES.map(
    (s) => `${days.filter((d) => d === s).length} ${CURRENT[s].label.toLowerCase()}`,
  );
  return (
    <span className="flex gap-[3px]" aria-label={`7 ngày: ${counts.join(', ')}`} role="img">
      {days.map((state, i) => (
        <span
          key={i}
          title={`${7 - i === 1 ? 'Hôm nay' : `${7 - i - 1} ngày trước`}: ${state ? CURRENT[state].label : NOT_RUN}`}
          className={cn('h-3 w-[14px] rounded-[2px]', state ? CURRENT[state].day : 'bg-muted')}
        />
      ))}
    </span>
  );
}

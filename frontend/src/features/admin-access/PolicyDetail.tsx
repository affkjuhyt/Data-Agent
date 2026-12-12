import { useEffect, useState } from 'react';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Notice } from '../../design-system/Notice';
import { Select } from '../../design-system/Select';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { StatusDot } from '../../design-system/StatusDot';
import { Textarea } from '../../design-system/Textarea';
import { useToast } from '../../design-system/Toast';
import { formatNumber } from '../../lib/formatVN';
import {
  activatePolicy,
  backtestPolicy,
  getAccessPolicy,
  listAdminUsers,
  simulatePolicy,
  type AccessPolicy,
  type Backtest,
} from '../../lib/v1/adminAccess';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { POLICY_KIND, POLICY_STATUS } from './policyLabels';

/*
 * "P11 · Chính sách dữ liệu" (2305:19617, UC-11-02): the rule in mono lines, what one person
 * would see with and without it (POST :simulate, which takes a person, not a question), and on the right the
 * backtest on the last 7 days of queries (POST :backtest).
 *
 * The rule text is read-only: a new version is a new draft (POST /v1/policies). A draft that
 * has been simulated is switched on here (:activate). Until simulated_at is set the api refuses.
 */
export default function PolicyDetail({ id }: { id: string }) {
  const toast = useToast();
  const policy = useV1(['getAccessPolicy', id], () => getAccessPolicy(id));
  const [backtest, setBacktest] = useState<Backtest | null>(null);
  // Simulate writes simulated_at as a side effect. The screen treats a finished simulation
  // as that write, so "Bật chính sách" appears without waiting for a reload.
  const [simulated, setSimulated] = useState(false);

  useEffect(() => {
    if (!policy.data) return;
    setBacktest(policy.data.last_backtest);
    setSimulated(Boolean(policy.data.simulated_at));
  }, [policy.data]);

  const rerun = useV1Mutation((p: AccessPolicy) => backtestPolicy(p.id), {
    onSuccess: (result) => {
      if (result) setBacktest(result);
      else toast({ tone: 'success', message: 'Đang chạy thử lại; kết quả hiện khi xong' });
    },
  });
  const activate = useV1Mutation((p: AccessPolicy) => activatePolicy(p.id), {
    invalidates: [['getAccessPolicy', id], ['listAccessPolicies']],
    onSuccess: () =>
      toast({
        tone: 'success',
        message: 'Đã bật chính sách. Câu hỏi mới chịu điều kiện này.',
      }),
  });

  return (
    <div className="flex min-h-full flex-col">
      <AsyncRegion state={policy} what="chính sách" skeletonRows={5}>
        {(p) => {
          const canActivate = p.status !== 'active' && simulated;
          return (
            <>
              <PageHeader
                bordered
                breadcrumb={['Quản trị', 'Chính sách dữ liệu', p.code || p.name]}
                title={
                  <span className="flex items-center gap-[10px]">
                    {p.name}
                    <StatusDot tone={POLICY_STATUS[p.status].tone}>
                      {POLICY_STATUS[p.status].label}
                    </StatusDot>
                  </span>
                }
                description={[
                  POLICY_KIND[p.kind],
                  p.data_space_name && `Data Space ${p.data_space_name}`,
                  POLICY_STATUS[p.status].label.toLowerCase(),
                  `phiên bản ${p.version}`,
                  p.owner_name && `chủ sở hữu ${p.owner_name}`,
                ]
                  .filter(Boolean)
                  .join(' · ')}
                actions={
                  <>
                    {canActivate && (
                      <Button
                        kind="primary"
                        loading={activate.pending}
                        onClick={() => activate.run(p)}
                      >
                        Bật chính sách
                      </Button>
                    )}
                    <Button
                      kind={canActivate ? 'secondary' : 'primary'}
                      loading={rerun.pending}
                      onClick={() => rerun.run(p)}
                    >
                      Chạy thử lại
                    </Button>
                  </>
                }
              />
              {activate.error && (
                <div className="px-da-3xl pt-da-xl">
                  <Notice tone="error">{activate.error.message}</Notice>
                </div>
              )}
              {p.status !== 'active' && !canActivate && (
                <div className="px-da-3xl pt-da-xl">
                  <Notice tone="info">Mô phỏng chính sách trước khi bật.</Notice>
                </div>
              )}
              {rerun.error && (
                <div className="px-da-3xl pt-da-xl">
                  <Notice tone="error">{rerun.error.message}</Notice>
                </div>
              )}
              <div className="flex min-h-0 flex-1">
                <div className="flex min-w-0 flex-1 flex-col gap-[14px] pl-da-3xl pr-da-2xl pt-da-xl pb-da-xl">
                  <h2 className="text-foreground da-heading-3">Quy tắc</h2>
                  <Textarea
                    aria-label="Quy tắc"
                    value={p.rule_text}
                    readOnly
                    rows={Math.max(4, p.rule_text.split('\n').length)}
                    spellCheck={false}
                    className="w-full"
                    mono
                  />
                  <Notice tone="info">
                    Chưa sửa được quy tắc tại đây: hệ thống chưa hỗ trợ lưu phiên bản mới của một
                    chính sách. Bạn vẫn mô phỏng và chạy thử được quy tắc hiện tại.
                  </Notice>
                  <h2 className="text-foreground da-heading-3">Mô phỏng: một người sẽ thấy gì</h2>
                  <Simulation policy={p} onSimulated={() => setSimulated(true)} />
                </div>
                <aside className="flex w-[340px] shrink-0 flex-col gap-[10px] border-l border-border bg-background px-da-2xl pt-[20px] max-[1279px]:hidden">
                  <h2 className="text-foreground da-heading-3">
                    Chạy thử trên {backtest?.window_days ?? 7} ngày truy vấn
                  </h2>
                  {backtest ? (
                    <dl className="flex flex-col gap-[10px]">
                      {[
                        [
                          'Truy vấn bị ảnh hưởng',
                          `${formatNumber(backtest.affected_queries)} / ${formatNumber(backtest.total_queries)}`,
                        ],
                        ['Người bị ảnh hưởng', backtest.affected_users_text],
                        ['Truy vấn sẽ trả rỗng', backtest.empty_queries_text],
                      ].map(([label, value]) => (
                        <div key={label} className="flex flex-col gap-[2px] pb-da-sm">
                          <dt className="text-muted-foreground da-caption">{label}</dt>
                          <dd className="text-foreground da-body-small">{value}</dd>
                        </div>
                      ))}
                    </dl>
                  ) : (
                    <p className="text-muted-foreground da-body-small">
                      Chưa chạy thử. Bấm “Chạy thử lại” để xem ảnh hưởng trên truy vấn gần đây.
                    </p>
                  )}
                  <p className="text-foreground da-body-small">
                    Chính sách áp ở tầng truy vấn: agent và mọi kênh (MCP, API, Teams) đều chịu cùng
                    chính sách.
                  </p>
                  <p className="text-muted-foreground da-caption">UC-11-02</p>
                </aside>
              </div>
            </>
          );
        }}
      </AsyncRegion>
    </div>
  );
}

function Simulation({ policy, onSimulated }: { policy: AccessPolicy; onSimulated: () => void }) {
  const users = useV1(['listAdminUsers'], listAdminUsers);
  const people = (users.data?.items ?? []).filter((u) => u.kind === 'person');
  // Start with someone the policy narrows, since that is the case worth checking.
  const [userId, setUserId] = useState<string | null>(null);
  const chosen = userId ?? people.find((u) => u.row_scope_limited)?.id ?? people[0]?.id ?? null;
  const result = useV1(
    ['simulatePolicy', policy.id, chosen],
    chosen ? () => simulatePolicy(policy.id, { user_id: chosen }) : null,
  );
  useEffect(() => {
    if (result.data) onSimulated();
  }, [result.data, onSimulated]);

  return (
    <>
      <div className="flex items-center gap-da-md">
        <Select
          label="Người được mô phỏng"
          className="w-[300px]"
          options={people.slice(0, 50).map((u) => ({
            value: u.id,
            label: [u.display_name, u.group_label || u.username].filter(Boolean).join(' · '),
          }))}
          value={chosen}
          onChange={setUserId}
        />
      </div>
      <AsyncRegion state={result} what="kết quả mô phỏng" skeletonRows={4}>
        {(r) => (
          <>
            {!r.applies && (
              <p className="text-muted-foreground da-body-small">
                Chính sách không áp cho người này{r.reason ? `: ${r.reason}` : ''}.
              </p>
            )}
            <SimulationRows rows={r.rows} />
          </>
        )}
      </AsyncRegion>
    </>
  );
}

function SimulationRows({ rows }: { rows: { label: string; without: string; with: string }[] }) {
  const view = useTableView(rows, {
    search: (row) => `${row.label} ${row.without} ${row.with}`,
    filters: [{ id: 'label', label: 'Kết quả', value: (row) => row.label }],
    sorts: [
      { id: 'label', value: (row) => row.label },
      { id: 'without', value: (row) => row.without },
      { id: 'with', value: (row) => row.with },
    ],
    pageSize: 50,
  });
  return (
    <div className="flex flex-col gap-da-md">
      <TableToolbar view={view} placeholder="Tìm kết quả…" searchLabel="Tìm kết quả mô phỏng" />
      <table className="w-full table-fixed border-collapse">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground da-caption">
            <SortableTh view={view} column="label" className="px-da-lg py-da-md font-normal">
              Kết quả
            </SortableTh>
            <SortableTh
              view={view}
              column="without"
              className="w-[160px] px-da-lg py-da-md font-normal"
            >
              Không có chính sách
            </SortableTh>
            <SortableTh
              view={view}
              column="with"
              className="w-[160px] px-da-lg py-da-md font-normal"
            >
              Với chính sách
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {view.rows.map((row) => (
            <tr key={row.label} className="border-b border-border">
              <td className="px-da-lg py-da-md text-foreground da-body-small">{row.label}</td>
              <td className="px-da-lg py-da-md text-muted-foreground da-mono">{row.without}</td>
              <td className="px-da-lg py-da-md text-foreground da-mono">{row.with}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <TablePager view={view} />
    </div>
  );
}

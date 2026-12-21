import { useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AgentChip } from '../../design-system/AgentChip';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { FilterChips } from '../../design-system/FilterChips';
import { StatusChip } from '../../design-system/StatusChip';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { listRuns } from '../../lib/v1/api';
import type { AgentRun } from '../../lib/v1/types';
import { useV1 } from '../../lib/v1/useV1';
import { matchesFilter, runDuration, runStatus, shortCost, type RunFilter } from './runStatus';
import { Table } from '../../design-system/Table';

/*
 * "v3.1 · Lượt chạy · danh sách" (2060:1627, UC-13-06): every run of every agent — who started
 * it, what it did, where it stopped, what it cost. Status chips and a search over goal, agent
 * and run code; a table in a radius-lg card with a subtle header (6×12) and 8×12 rows.
 * A row opens "Lượt chạy · Đang làm gì". Exporting the log belongs to Kiểm toán (not built).
 */
export default function RunsPage() {
  const { navigate } = useAppState();
  const runs = useV1(['listRuns'], () => listRuns());
  const [filter, setFilter] = useState<RunFilter>('all');
  // Older pages, read on demand: the first holds the newest 500 runs, and every Ask question is a
  // run, so the chips and the list said the 500 were all there was.
  const [older, setOlder] = useState<{ items: AgentRun[]; token: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const token = older ? older.token : (runs.data?.next_page_token ?? '');
  const loadOlder = async () => {
    setLoading(true);
    try {
      const page = await listRuns({ page_token: token });
      setOlder((prev) => ({
        items: [...(prev?.items ?? []), ...page.items],
        token: page.next_page_token,
      }));
    } finally {
      setLoading(false);
    }
  };

  const items = [...(runs.data?.items ?? []), ...(older?.items ?? [])];
  const showInitiator = items.some((run) => run.initiated_label);
  const showReviews = items.some((run) => (run.hitl_count ?? 0) > 0);
  const showCost = items.some((run) => {
    const amount = Number(run.cost);
    return Number.isFinite(amount) && amount > 0;
  });
  const columnCount = 5 + Number(showInitiator) + Number(showReviews) + Number(showCost);
  // "+" while older runs are not read: the count is of the runs listed, not of all.
  const count = (f: RunFilter) =>
    `${items.filter((r) => matchesFilter(r, f)).length}${token ? '+' : ''}`;
  const view = useTableView(items, {
    search: (r) => `${r.title} ${r.agent_name} ${r.code} ${r.initiated_label ?? ''}`,
    filters: [{ id: 'agent', label: 'Agent', value: (r) => r.agent_name }],
    predicate: (r) => matchesFilter(r, filter),
    sorts: [
      { id: 'code', value: (r) => r.code },
      { id: 'title', value: (r) => r.title },
      { id: 'agent', value: (r) => r.agent_name },
      { id: 'by', value: (r) => r.initiated_label },
      { id: 'status', value: (r) => runStatus(r).label },
      { id: 'duration', value: (r) => runDuration(r) },
      { id: 'hitl', value: (r) => r.hitl_count },
      {
        id: 'cost',
        value: (r) => {
          const n = Number(r.cost);
          return Number.isFinite(n) ? n : null;
        },
      },
    ],
    pageSize: 50,
  });

  return (
    <div className="flex flex-col gap-da-lg px-da-3xl py-da-xl">
      <PageHeader
        breadcrumb={['Agents', 'Lượt chạy']}
        title="Lượt chạy"
        description="Mọi lượt chạy của mọi agent: ai khởi tạo, đã làm gì, dừng ở đâu, tốn bao nhiêu."
      />
      <TableToolbar
        view={view}
        placeholder="Tìm theo mục tiêu, agent, #lượt"
        searchLabel="Tìm lượt chạy"
      >
        <FilterChips<RunFilter>
          label="Lọc lượt chạy"
          value={filter}
          onChange={setFilter}
          items={[
            { value: 'all', label: 'Tất cả' },
            { value: 'active', label: `Đang chạy · ${count('active')}` },
            { value: 'waiting', label: `Chờ người · ${count('waiting')}` },
            { value: 'failed', label: `Lỗi · ${count('failed')}` },
            { value: 'done', label: 'Hoàn tất' },
          ]}
        />
      </TableToolbar>
      <AsyncRegion
        state={runs}
        what="lượt chạy"
        skeletonRows={6}
        isEmpty={(page) => page.items.length === 0}
        empty={
          <EmptyState
            icon="play"
            title="Chưa có lượt chạy nào"
            description="Khi một agent chạy theo lịch, sự kiện hoặc khi bạn giao việc, lượt chạy sẽ hiện ở đây."
          />
        }
      >
        {() => (
          <div className="overflow-hidden rounded-lg border border-border bg-card">
            <Table className="w-full border-collapse">
              <thead>
                <tr className="bg-subtle text-left text-muted-foreground da-label">
                  <SortableTh
                    view={view}
                    column="code"
                    className="w-[76px] px-da-lg py-da-sm font-medium"
                  >
                    Lượt
                  </SortableTh>
                  <SortableTh view={view} column="title" className="px-da-md py-da-sm font-medium">
                    Mục tiêu
                  </SortableTh>
                  <SortableTh
                    view={view}
                    column="agent"
                    className="w-[230px] px-da-md py-da-sm font-medium"
                  >
                    Agent chính
                  </SortableTh>
                  {showInitiator && (
                    <SortableTh
                      view={view}
                      column="by"
                      className="w-[150px] px-da-md py-da-sm font-medium max-[1279px]:hidden"
                    >
                      Khởi tạo bởi
                    </SortableTh>
                  )}
                  <SortableTh
                    view={view}
                    column="status"
                    className="w-[160px] px-da-md py-da-sm font-medium"
                  >
                    Trạng thái
                  </SortableTh>
                  <SortableTh
                    view={view}
                    column="duration"
                    className="w-[80px] px-da-md py-da-sm font-medium"
                  >
                    Thời gian
                  </SortableTh>
                  {showReviews && (
                    <SortableTh
                      view={view}
                      column="hitl"
                      className="w-[88px] px-da-md py-da-sm font-medium"
                    >
                      Cần người
                    </SortableTh>
                  )}
                  {showCost && (
                    <SortableTh
                      view={view}
                      column="cost"
                      className="w-[76px] px-da-md py-da-sm font-medium"
                    >
                      Chi phí
                    </SortableTh>
                  )}
                </tr>
              </thead>
              <tbody>
                {view.rows.map((run) => {
                  const status = runStatus(run);
                  return (
                    <tr
                      key={run.id}
                      tabIndex={0}
                      onClick={() => navigate('agents', 'RUN', run.id)}
                      onKeyDown={(e) => e.key === 'Enter' && navigate('agents', 'RUN', run.id)}
                      className="cursor-pointer border-t border-border hover:bg-subtle focus-visible:bg-subtle"
                    >
                      <td className="px-da-lg py-da-md text-foreground da-mono">{run.code}</td>
                      <td className="truncate px-da-md py-da-md text-foreground da-body-small">
                        {run.title}
                      </td>
                      <td className="px-da-md py-da-md">
                        <AgentChip name={run.agent_name} status={status.chip} />
                      </td>
                      {showInitiator && (
                        <td className="truncate px-da-md py-da-md text-foreground da-body-small max-[1279px]:hidden">
                          {run.initiated_label}
                        </td>
                      )}
                      <td className="whitespace-normal px-da-md py-da-md">
                        <StatusChip tone={status.tone}>
                          {run.status === 'failed' && run.error ? 'Lỗi' : status.label}
                        </StatusChip>
                        {run.status === 'failed' && run.error && (
                          <span className="mt-da-xs block text-muted-foreground da-caption">
                            {run.error}
                          </span>
                        )}
                      </td>
                      <td className="px-da-md py-da-md text-foreground da-mono">
                        {runDuration(run)}
                      </td>
                      {showReviews && (
                        <td className="px-da-md py-da-md text-foreground da-mono">
                          {run.hitl_count}
                        </td>
                      )}
                      {showCost && (
                        <td className="px-da-md py-da-md text-foreground da-mono">
                          {shortCost(run.cost)}
                        </td>
                      )}
                    </tr>
                  );
                })}
                {view.total === 0 && (
                  <tr>
                    <td
                      colSpan={columnCount}
                      className="px-da-lg py-da-xl text-muted-foreground da-body-small"
                    >
                      Không có lượt chạy nào khớp bộ lọc.
                    </td>
                  </tr>
                )}
              </tbody>
            </Table>
          </div>
        )}
      </AsyncRegion>
      <TablePager view={view} />
      {token && (
        <div className="flex items-center gap-da-md">
          <span className="text-muted-foreground da-caption">
            Đang hiện {items.length} lượt mới nhất; còn lượt cũ hơn.
          </span>
          <Button onClick={() => void loadOlder()} disabled={loading}>
            {loading ? 'Đang tải…' : 'Tải lượt cũ hơn'}
          </Button>
        </div>
      )}
    </div>
  );
}

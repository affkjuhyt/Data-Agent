import { Button } from '../../design-system/Button';
import { SortableTh, TablePager, TableToolbar, useTableView } from '../../design-system/tableView';
import { StatusChip } from '../../design-system/StatusChip';
import type { ContextEval } from '../../lib/v1/semanticLayer';
import { Table } from '../../design-system/Table';

const RESULT = {
  published: { label: 'Được phát hành', tone: 'success' },
  released: { label: 'Đã phát hành', tone: 'idle' },
  blocked: { label: 'Bị chặn', tone: 'error' },
  running: { label: 'Đang chấm', tone: 'info' },
  failed: { label: 'Lỗi', tone: 'error' },
} as const;
const TABLE =
  'w-full border-collapse overflow-hidden rounded-md border border-border da-body-small';
const HEAD = 'border-b border-border bg-subtle text-left text-muted-foreground da-caption';
const CELL = 'px-da-md py-[9px]';

/*
 * The runs of an eval set, each with the change it tried and what became of it, and the questions
 * its latest run got wrong with why. Shared by the context layer's evaluation and an agent's
 * timeline; `onEdit` adds "Sửa" to a miss for a viewer who may change the case.
 */
export function EvalReport({
  evaluation,
  onEdit,
  versioned = false,
  noRuns = 'Bộ này chưa chạy lần nào.',
}: {
  evaluation: ContextEval;
  onEdit?: (itemId: string) => void;
  /** The change a run tried is a config version ("v6"), not a sentence. */
  versioned?: boolean;
  noRuns?: string;
}) {
  const runs = useTableView(evaluation.runs, {
    search: (r) => `${r.label} ${r.change} ${r.correct} ${RESULT[r.result].label}`,
    filters: [{ id: 'result', label: 'Kết quả', value: (r) => RESULT[r.result].label }],
    sorts: [
      { id: 'label', value: (r) => r.label },
      { id: 'change', value: (r) => r.change },
      { id: 'rate', value: (r) => r.rate },
      { id: 'correct', value: (r) => r.correct },
      { id: 'delta', value: (r) => r.delta },
      { id: 'result', value: (r) => RESULT[r.result].label },
    ],
    pageSize: 50,
  });
  const misses = useTableView(evaluation.misses, {
    search: (m) => `${m.question} ${m.expected} ${m.understood} ${m.cause}`,
    filters: [{ id: 'cause', label: 'Nguyên nhân', value: (m) => m.cause }],
    sorts: [
      { id: 'question', value: (m) => m.question },
      { id: 'expected', value: (m) => m.expected },
      { id: 'understood', value: (m) => m.understood },
      { id: 'cause', value: (m) => m.cause },
    ],
    pageSize: 50,
  });
  return (
    <>
      <h2 className="text-foreground da-heading-3">Các lượt đánh giá</h2>
      <TableToolbar view={runs} placeholder="Tìm lượt đánh giá…" searchLabel="Tìm lượt đánh giá" />
      <Table aria-label="Các lượt đánh giá" className={TABLE}>
        <thead>
          <tr className={HEAD}>
            <SortableTh
              view={runs}
              column="label"
              className="w-[104px] px-da-md py-da-sm font-normal"
            >
              Lượt
            </SortableTh>
            <SortableTh view={runs} column="change" className="px-da-md py-da-sm font-normal">
              Thay đổi được thử
            </SortableTh>
            <SortableTh
              view={runs}
              column="rate"
              className="w-[100px] px-da-md py-da-sm font-normal"
            >
              Tỷ lệ đạt
            </SortableTh>
            <SortableTh
              view={runs}
              column="correct"
              className="w-[100px] px-da-md py-da-sm font-normal"
            >
              Đúng
            </SortableTh>
            <SortableTh
              view={runs}
              column="delta"
              className="w-[120px] px-da-md py-da-sm font-normal"
            >
              So với trước
            </SortableTh>
            <SortableTh
              view={runs}
              column="result"
              className="w-[220px] px-da-md py-da-sm font-normal"
            >
              Kết quả
            </SortableTh>
          </tr>
        </thead>
        <tbody>
          {runs.rows.map((r) => (
            <tr key={r.id} className="border-b border-border text-foreground last:border-b-0">
              <td className={CELL}>{r.label}</td>
              <td className={CELL}>{versioned ? `v${r.change}` : r.change}</td>
              <td className={CELL}>{r.rate}</td>
              <td className={CELL}>
                {r.correct} / {r.total}
              </td>
              <td className={CELL}>
                {r.delta > 0 ? `+${r.delta}` : `${r.delta}`.replace('-', '−')}
              </td>
              <td className={CELL}>
                <StatusChip tone={RESULT[r.result].tone}>{RESULT[r.result].label}</StatusChip>
              </td>
            </tr>
          ))}
        </tbody>
      </Table>
      {evaluation.runs.length === 0 && (
        <p className="text-muted-foreground da-body-small">{noRuns}</p>
      )}
      <TablePager view={runs} />
      <h2 className="text-foreground da-heading-3">
        Câu trả lời sai ở lượt {evaluation.latest_run_label}
      </h2>
      <TableToolbar view={misses} placeholder="Tìm câu sai…" searchLabel="Tìm câu sai" />
      <Table aria-label="Câu sai" className={TABLE}>
        <thead>
          <tr className={HEAD}>
            <SortableTh view={misses} column="question" className="px-da-md py-da-sm font-normal">
              Câu hỏi
            </SortableTh>
            <SortableTh view={misses} column="expected" className="px-da-md py-da-sm font-normal">
              Mong đợi
            </SortableTh>
            <SortableTh view={misses} column="understood" className="px-da-md py-da-sm font-normal">
              Agent hiểu là
            </SortableTh>
            <SortableTh
              view={misses}
              column="cause"
              className="w-[200px] px-da-md py-da-sm font-normal"
            >
              Nguyên nhân
            </SortableTh>
            {onEdit && <th className="w-[72px]" />}
          </tr>
        </thead>
        <tbody>
          {misses.rows.map((m) => (
            <tr key={m.id} className="border-b border-border text-foreground last:border-b-0">
              <td className={CELL}>{m.question}</td>
              <td className={CELL}>{m.expected}</td>
              <td className={CELL}>{m.understood}</td>
              <td className={CELL}>{m.cause}</td>
              {onEdit && (
                <td className={CELL}>
                  <Button size="sm" kind="ghost" onClick={() => onEdit(m.id)}>
                    Sửa
                  </Button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </Table>
      <TablePager view={misses} />
    </>
  );
}

import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Notice } from '../../design-system/Notice';
import { useToast } from '../../design-system/Toast';
import { cn } from '../../lib/utils';
import {
  getContextEval,
  listEvalSets,
  runContextEval,
  type ContextEval,
} from '../../lib/v1/semanticLayer';
import { useV1, useV1Mutation } from '../../lib/v1/useV1';
import { LinkButton } from '../../components/shell/AppLink';
import { EvalReport } from './EvalReport';

/*
 * "v3.1 · Semantic · Đánh giá lớp ngữ cảnh" (2232:15323, UC-07-06): the benchmark questions of a
 * Data Space run again whenever a metric, term or mapping changes; a change that lowers the number
 * answered right is not published. The figures of the latest run, each run with the change it
 * tried and what became of it, and the questions the latest run got wrong with why — most lead
 * back to the glossary. Opened without an id, the first evaluation set.
 */
const KPI_TONE = { success: 'text-success', error: 'text-error', neutral: 'text-muted-foreground' };

export default function ContextEvalPage() {
  const { routeId } = useAppState();
  const sets = useV1(['listEvalSets', routeId], routeId ? null : listEvalSets);
  const id = routeId || sets.data?.items[0]?.id;
  const evaluation = useV1(['getContextEval', id], id ? () => getContextEval(id) : null);
  return (
    <AsyncRegion state={evaluation} what="đánh giá lớp ngữ cảnh">
      {(e) => <EvalBody evaluation={e} />}
    </AsyncRegion>
  );
}

function EvalBody({ evaluation }: { evaluation: ContextEval }) {
  const toast = useToast();
  const rerun = useV1Mutation(runContextEval, {
    onSuccess: () => toast({ tone: 'info', message: 'Đang chạy lại toàn bộ bộ câu hỏi chuẩn' }),
  });

  return (
    <div className="flex min-h-full flex-col gap-da-md px-da-xl pb-da-2xl pt-da-lg">
      <PageHeader
        breadcrumb={[
          'Dữ liệu',
          'Ngữ nghĩa',
          `Đánh giá lớp ngữ cảnh · ${evaluation.data_space_name}`,
        ]}
        title="Đánh giá lớp ngữ cảnh"
        description="Bộ câu hỏi chuẩn chạy lại mỗi khi chỉ số, thuật ngữ hay ánh xạ thay đổi. Thay đổi làm giảm số câu đúng không được phát hành."
        actions={
          <Button loading={rerun.pending} onClick={() => rerun.run(evaluation.id)}>
            Chạy lại toàn bộ
          </Button>
        }
      />
      {rerun.error && <Notice tone="error">Không chạy được: {rerun.error.message}</Notice>}
      <dl className="grid grid-cols-4 gap-da-md max-[1023px]:grid-cols-2">
        {evaluation.kpis.map((k) => (
          <div
            key={k.label}
            className="flex flex-col gap-[4px] rounded-md border border-border bg-card px-da-lg py-da-md"
          >
            <dt className="text-muted-foreground da-caption">{k.label}</dt>
            <dd className="text-foreground da-metric-small">{k.value}</dd>
            <dd className={cn('da-caption', KPI_TONE[k.tone])}>{k.note}</dd>
          </div>
        ))}
      </dl>
      <EvalReport evaluation={evaluation} />
      <div className="flex flex-wrap gap-da-md">
        <LinkButton area="data" page="GLOSSARY" kind="primary">
          Sửa từ điển nghiệp vụ
        </LinkButton>
      </div>
    </div>
  );
}

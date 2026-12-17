import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Badge } from '../../design-system/Badge';
import { Button } from '../../design-system/Button';
import { Card } from '../../design-system/Card';
import { EmptyState } from '../../design-system/EmptyState';
import { Icon } from '../../design-system/Icon';
import { StatusChip } from '../../design-system/StatusChip';
import { formatElapsed } from '../../lib/formatVN';
import { listDatasets, listWorkspaces } from '../../lib/v1/api';
import type { Dataset, Workspace } from '../../lib/v1/types';
import { sampleQuestion, starterQuestions } from '../../lib/sampleQuestion';
import { getExploreModel } from '../../lib/v1/explore';
import { useV1 } from '../../lib/v1/useV1';
import { AskBar } from '../home/AskBar';
import { LinkButton } from '../../components/shell/AppLink';

/*
 * "v3.1 · Phân tích" (2155:16027, UC-01-01, UC-02-01): where analysis starts. 16×32 padding,
 * 20px gap: header with actions, the question bar, four ways to start, recent sessions, and the
 * certified datasets. With no session yet the recent list gives way to "v3.1 · Phân tích · Trống"
 * (2165:17070), which points to Khám phá. Primary CTA is Hỏi mới (Ask); notebooks live under
 * Phiên làm việc — Dashboard lists the certified metrics; pinning a result waits on its API.
 */
const FROM_LABEL: Record<Workspace['created_from'], string> = {
  blank: 'Notebook',
  conversation: 'Hội thoại',
  template: 'Từ kỹ năng',
  agent_run: 'Từ lượt chạy',
};

export default function AnalysisPage() {
  const { navigate } = useAppState();
  const workspaces = useV1(['listWorkspaces'], listWorkspaces);
  const datasets = useV1(['listDatasets'], listDatasets);
  const model = useV1(['getExploreModel'], getExploreModel);
  const certified = (datasets.data?.items ?? []).filter((d) => d.certified === true);

  const ask = (question: string) => {
    window.history.replaceState(null, '', `/analysis/ask?q=${encodeURIComponent(question)}`);
    navigate('analysis', 'ASK');
  };

  return (
    <div className="flex flex-col gap-[20px] px-da-3xl py-da-xl">
      <PageHeader
        title="Phân tích"
        description="Hỏi trên các chỉ số đã chứng nhận. Phiên làm việc giữ những câu đã hỏi."
        actions={
          <>
            <LinkButton area="analysis" page="SESSIONS">
              Phiên làm việc
            </LinkButton>
            <LinkButton area="analysis" page="ASK" kind="primary">
              Hỏi mới
            </LinkButton>
          </>
        }
      />

      <AskBar
        suggestions={starterQuestions(model.data)}
        onAsk={ask}
        placeholder={`Hỏi về dữ liệu, ví dụ “${sampleQuestion(model.data)}”`}
      />

      {workspaces.data && workspaces.data.items.length === 0 ? (
        <EmptyState
          icon="chat"
          title="Chưa có phiên nào"
          description="Hỏi một câu ở ô phía trên. Câu trả lời được giữ trong phiên làm việc."
          className="rounded-lg border border-border bg-card"
          action={
            <div className="flex gap-da-sm">
              <LinkButton area="analysis" page="ASK" kind="primary">
                Hỏi
              </LinkButton>
              <LinkButton area="home" page="HOW_IT_WORKS">
                Xem ví dụ
              </LinkButton>
            </div>
          }
        />
      ) : (
        <Card title="Phiên gần đây">
          <AsyncRegion
            state={workspaces}
            what="phiên làm việc"
            isEmpty={(page) => page.items.length === 0}
            empty={
              <p className="text-muted-foreground da-body-small">
                Chưa có phiên nào. Bấm “Hỏi mới” hoặc mở Phiên làm việc để tạo notebook.
              </p>
            }
          >
            {(page) => (
              <ul className="flex flex-col">
                {page.items.slice(0, 5).map((ws) => (
                  <li key={ws.id}>
                    <Button
                      kind="ghost"
                      onClick={() => navigate('analysis', 'SESSIONS', ws.id)}
                      className="h-auto w-full items-center gap-da-md rounded-none border-b border-border py-da-sm text-left hover:bg-subtle"
                    >
                      <span className="flex min-w-0 flex-1 flex-col">
                        <span className="truncate text-foreground da-body-strong">{ws.title}</span>
                        <span className="text-muted-foreground da-caption">
                          {[
                            FROM_LABEL[ws.created_from],
                            (ws.participants?.people ?? 0) > 1
                              ? `${ws.participants?.people} người`
                              : null,
                            (ws.participants?.agents ?? 0) > 0
                              ? `${ws.participants?.agents} agent`
                              : null,
                          ]
                            .filter(Boolean)
                            .join(' · ')}
                        </span>
                      </span>
                      <SessionState ws={ws} />
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </AsyncRegion>
        </Card>
      )}

      <CertifiedDatasets datasets={certified} />
    </div>
  );
}

/*
 * GET /v1/datasets does not say which datasets are certified: certification is on a dataset
 * version, and reading every dataset's versions here would be one request per dataset. The
 * section shows only datasets the list itself says are certified, and is left out otherwise
 * rather than drawn as an empty heading.
 */
function CertifiedDatasets({ datasets }: { datasets: Dataset[] }) {
  if (datasets.length === 0) return null;
  return (
    <section aria-labelledby="certified-title" className="flex flex-col gap-da-md">
      <h2 id="certified-title" className="text-foreground da-heading-3">
        Bộ dữ liệu đã chứng nhận
      </h2>
      <div className="flex flex-wrap gap-da-md">
        {datasets.map((d) => (
          <span
            key={d.id}
            className="inline-flex items-center gap-da-sm rounded-lg border border-border bg-card px-da-md py-da-xs text-foreground da-body-small"
          >
            <Icon name="check" className="text-success" />
            {d.display_name}
          </span>
        ))}
      </div>
    </section>
  );
}

function SessionState({ ws }: { ws: Workspace }) {
  if (ws.agent_state === 'waiting_you') return <StatusChip tone="warning">Agent chờ bạn</StatusChip>;
  if (ws.agent_state === 'running') return <StatusChip tone="info">Agent đang chạy</StatusChip>;
  const ago = ws.last_refreshed_at
    ? (Date.now() - new Date(ws.last_refreshed_at).getTime()) / 1000
    : null;
  return ago !== null ? <Badge>Cập nhật {formatElapsed(ago)} trước</Badge> : null;
}

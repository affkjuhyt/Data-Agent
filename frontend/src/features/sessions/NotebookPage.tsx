import { useEffect, useState, type FormEvent } from 'react';
import { TileResult } from './TileResult';
import { useAppState } from '../../AppStateContext';
import { PageHeader } from '../../components/shell/PageHeader';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { EmptyState } from '../../design-system/EmptyState';
import { Input } from '../../design-system/Input';
import { Notice } from '../../design-system/Notice';
import { StatusDot } from '../../design-system/StatusDot';
import { useToast } from '../../design-system/Toast';
import { cn } from '../../lib/utils';
import {
  addTileComment,
  decideTile,
  getTileThread,
  getWorkspace,
  openOrCreateSessionReport,
  refreshWorkspace,
  type Author,
  type Investigation,
  type WorkspaceDetail,
  type WorkspaceTile,
} from '../../lib/v1/sessions';
import { useV1 } from '../../lib/v1/useV1';
import { loadAnswerMessage } from '../ask/answerMessage';
import { EvidencePanel } from '../ask/components/EvidencePanel';
import { SessionToAgentDialog } from '../skill-authoring/SessionToAgentDialog';
import { ScheduleBoardDialog } from './ScheduleBoardDialog';
import { ShareDialog } from './ShareDialog';
import { AccessDenied, forbiddenOf } from '../access/AccessDenied';
import type { AskMessage } from '../ask/types';
import { LinkButton } from '../../components/shell/AppLink';

/*
 * "P02 · Phiên · Notebook" (2297:18612, UC-02-01, 02, 04, 05, 06): a bordered header with who is
 * working and the session parameters; a band when a source refreshed and tiles must re-run
 * (UC-02-02); the tiles, numbered, an agent's proposal drawn dashed until a person accepts it
 * (UC-02-06); on the right, on --background, the comments and tasks of the chosen tile (UC-02-05).
 * "Dạng hội thoại" opens Ask on the conversation that created the workspace when
 * created_from=conversation; blank notebooks have no thread. UC-02-04 (turn into a scheduled
 * report) lives in P08.
 */
const KIND_LABEL: Record<WorkspaceTile['kind'], string> = {
  text: 'Văn bản',
  sql: 'SQL',
  chart: 'Biểu đồ',
  skill: 'Kỹ năng',
  question: 'Câu hỏi',
};

const hhmm = (iso: string) =>
  new Date(iso).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' });

const WEEKDAY = ['Chủ Nhật', 'thứ Hai', 'thứ Ba', 'thứ Tư', 'thứ Năm', 'thứ Sáu', 'thứ Bảy'];
const dueText = (iso: string) => {
  const d = new Date(iso);
  const day = `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}`;
  return `hạn ${WEEKDAY[d.getDay()]} ${day}`;
};

/** "Đỗ Hải Yến, Phạm Đức Long và Agent Phân tích". */
const joinNames = (authors: Author[]) => {
  const names = authors.map((a) => a.name);
  return names.length <= 1 ? names.join('') : `${names.slice(0, -1).join(', ')} và ${names.at(-1)}`;
};

/** "Ô 2 và 4", "Ô 2, 3 và 4". */
const tileList = (tiles: WorkspaceTile[]) => {
  const seqs = tiles.map((t) => String(t.seq));
  return seqs.length <= 1 ? seqs.join('') : `${seqs.slice(0, -1).join(', ')} và ${seqs.at(-1)}`;
};

export function NotebookPage({ workspaceId }: { workspaceId: string }) {
  const workspace = useV1(['getWorkspace', workspaceId], () => getWorkspace(workspaceId));
  // A workspace in a Data Space the viewer may not read: the designed "Thiếu quyền" state.
  const forbidden = forbiddenOf(workspace.error);
  if (forbidden) return <AccessDenied access={forbidden} />;
  return (
    <AsyncRegion state={workspace} what="phiên làm việc">
      {(ws) => <Notebook ws={ws} onChanged={workspace.reload} />}
    </AsyncRegion>
  );
}

/** How long, and how often, the session is read again after "Chạy lại". */
const FOLLOW_REFRESH_MS = 120_000;
const FOLLOW_EVERY_MS = 2_000;

function Notebook({ ws: loaded, onChanged }: { ws: WorkspaceDetail; onChanged: () => void }) {
  const { navigate } = useAppState();
  const toast = useToast();
  // AN-11: the board refreshed and sent on a schedule (its session's scheduled report).
  const [scheduling, setScheduling] = useState(false);
  // Actions answer with the whole workspace, so it is kept here rather than reloaded.
  const [ws, setWs] = useState(loaded);
  useEffect(() => setWs(loaded), [loaded]);
  const [selected, setSelected] = useState<string | null>(
    () => (loaded.tiles.find((t) => t.comment_count > 0) ?? loaded.tiles[0])?.id ?? null,
  );
  const [sharing, setSharing] = useState(false);
  const [toAgent, setToAgent] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string>();

  // POST :refresh answers 202 and the worker re-runs the tiles later, so reading once right after
  // drew the old numbers. The session is read again until no tile is stale (each new snapshot
  // then reads its own result, TileResult's key) or FOLLOW_REFRESH_MS passes.
  const [followUntil, setFollowUntil] = useState(0);
  const followed = useV1(
    ['getWorkspace', ws.id, 'refresh', followUntil],
    followUntil ? () => getWorkspace(ws.id) : null,
    {
      keepPrevious: false,
      refetchInterval: (d) =>
        d && d.tiles.some((t) => t.state === 'stale') && Date.now() < followUntil
          ? FOLLOW_EVERY_MS
          : false,
    },
  );
  useEffect(() => {
    if (followed.data) setWs(followed.data);
  }, [followed.data]);

  const stale = ws.tiles.filter((t) => t.state === 'stale');
  const selectedTile = ws.tiles.find((t) => t.id === selected) ?? null;

  const run = async (key: string, action: () => Promise<WorkspaceDetail>, done?: string) => {
    setBusy(key);
    setError(undefined);
    try {
      setWs(await action());
      if (done) toast({ tone: 'success', message: done });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  const openReport = async () => {
    setBusy('report');
    setError(undefined);
    try {
      // Draft + :check run in the client: the api only queues the worker, and an empty seed
      // draft must not block a real create (openOrCreateSessionReport).
      const report = await openOrCreateSessionReport(ws.id, ws.title);
      navigate('analysis', 'REPORT', report.id);
    } catch (e) {
      setError(`Không tạo được báo cáo: ${(e as Error).message}`);
      setBusy(null);
    }
  };

  const params = ws.params.map((p) => `${p.name} = ${p.value}`).join(', ');

  return (
    <div className="flex min-h-full flex-col">
      <PageHeader
        bordered
        breadcrumb={['Phân tích', 'Phiên', ws.title]}
        title={ws.title}
        description={[
          ws.working.length > 0 ? `${joinNames(ws.working)} đang làm` : null,
          params ? `tham số phiên: ${params}` : null,
        ]
          .filter(Boolean)
          .join(' · ')}
        actions={
          <>
            {ws.created_from === 'conversation' && ws.created_from_ref && (
              <LinkButton area="analysis" page="ASK" id={ws.created_from_ref} kind="ghost">
                Dạng hội thoại
              </LinkButton>
            )}
            {/* "v3.1 · Chi tiết · Biến phiên thành agent" (2070:3837): a session that repeats becomes an agent. */}
            <Button kind="ghost" icon="agent" onClick={() => setToAgent(true)}>
              Biến thành agent
            </Button>
            <Button kind="ghost" icon="clock" onClick={() => setScheduling(true)}>
              Lên lịch gửi
            </Button>
            <Button onClick={() => setSharing(true)}>Chia sẻ</Button>
            <Button kind="primary" loading={busy === 'report'} onClick={openReport}>
              Tạo báo cáo
            </Button>
          </>
        }
      />

      {scheduling && (
        <ScheduleBoardDialog
          workspaceId={ws.id}
          title={ws.title}
          onClose={() => setScheduling(false)}
          onScheduled={(reportId) => {
            setScheduling(false);
            toast({ tone: 'success', message: `Đã lên lịch gửi ${ws.title}` });
            navigate('analysis', 'REPORTS', reportId);
          }}
        />
      )}
      {stale.length > 0 && (
        <div className="flex items-center gap-[10px] border-b border-border bg-background px-da-3xl py-da-md">
          <StatusDot tone="warning" />
          <p className="min-w-0 flex-1 text-foreground da-body-small">
            {ws.refresh &&
              `Dữ liệu ${ws.refresh.source_name} cập nhật lúc ${hhmm(ws.refresh.refreshed_at)}. `}
            Ô {tileList(stale)} dùng số cũ và cần chạy lại.
          </p>
          <Button
            kind="ghost"
            size="sm"
            disabled={busy === 'refresh'}
            onClick={() =>
              run(
                'refresh',
                async () => {
                  const next = await refreshWorkspace(ws.id);
                  setFollowUntil(Date.now() + FOLLOW_REFRESH_MS);
                  return next;
                },
                `Đang chạy lại ${stale.length} ô`,
              )
            }
            className="h-auto shrink-0 px-0 py-0 text-primary da-body-strong underline-offset-2 hover:underline disabled:text-muted-foreground"
          >
            Chạy lại {stale.length} ô
          </Button>
        </div>
      )}

      {error && (
        <div className="px-da-3xl pt-da-lg">
          <Notice tone="error">{error}</Notice>
        </div>
      )}

      {ws.investigation && (
        <InvestigationPlan
          investigation={ws.investigation}
          onRun={(question) => {
            // As Home and Phân tích hand a question to Ask: Ask asks it on arrival, in a
            // conversation put in this session, so the agent runs the plan shown here.
            window.history.replaceState(
              null,
              '',
              `/analysis/ask?q=${encodeURIComponent(question)}&session=${encodeURIComponent(ws.id)}`,
            );
            navigate('analysis', 'ASK');
          }}
        />
      )}

      <div className="flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col gap-[14px] px-[40px] py-da-xl">
          {ws.tiles.length === 0 ? (
            <EmptyState
              icon="layers"
              title="Phiên chưa có ô nào"
              description="Hỏi một câu ở Hỏi đáp, agent sẽ thêm ô đầu tiên vào phiên này."
              action={
                <LinkButton area="analysis" page="ASK">
                  Hỏi đáp
                </LinkButton>
              }
            />
          ) : (
            ws.tiles.map((tile) => (
              <TileRow
                key={tile.id}
                tile={tile}
                selected={tile.id === selected}
                busy={busy === tile.id}
                onSelect={() => setSelected(tile.id)}
                onAccept={() =>
                  run(tile.id, () => decideTile(ws.id, tile.id, 'accept'), `Đã thêm ô ${tile.seq}`)
                }
                onDismiss={() => run(tile.id, () => decideTile(ws.id, tile.id, 'dismiss'))}
              />
            ))
          )}
        </div>

        {selectedTile && (
          <aside
            aria-label={selectedTile.answerId ? 'Cách tính' : 'Bình luận'}
            className="flex w-[420px] max-w-[45%] shrink-0 flex-col gap-da-lg overflow-y-auto border-l border-border bg-background px-[20px] py-da-xl"
          >
            {selectedTile.answerId && <TileAnswerContext answerId={selectedTile.answerId} />}
            <CommentPanel
              workspaceId={ws.id}
              tile={selectedTile}
              embedded={!!selectedTile.answerId}
              onCommented={() => {
                setWs((prev) => ({
                  ...prev,
                  tiles: prev.tiles.map((t) =>
                    t.id === selectedTile.id ? { ...t, comment_count: t.comment_count + 1 } : t,
                  ),
                }));
              }}
            />
          </aside>
        )}
      </div>

      <SessionToAgentDialog sessionId={ws.id} open={toAgent} onClose={() => setToAgent(false)} />
      <ShareDialog
        open={sharing}
        workspace={ws}
        onClose={() => setSharing(false)}
        onShared={() => {
          setSharing(false);
          onChanged();
        }}
      />
    </div>
  );
}

// The agent's tool names as the steps' timeline says them.
const TOOL_TITLE: Record<string, string> = {
  query_metric: 'Truy vấn chỉ số',
  explain_change: 'Tìm nguyên nhân biến động',
};

/*
 * AL-11: a workspace opened from an alert starts with the investigation the server planned, the
 * metric of the alert's period against the one before, then that change broken down by every
 * dimension the asker may cut by. Nothing runs until the person asks (L4); then Ask's agent runs
 * these steps, not a plan of its own (worker_agent/agentic/investigation.py).
 */
function InvestigationPlan({
  investigation,
  onRun,
}: {
  investigation: Investigation;
  onRun: (question: string) => void;
}) {
  return (
    <section
      aria-label="Kế hoạch điều tra"
      className="mx-[40px] mt-da-xl flex flex-col gap-da-md rounded-lg border border-border bg-card p-da-lg"
    >
      <div className="flex items-start gap-da-md">
        <div className="min-w-0 flex-1">
          <p className="text-foreground da-body-strong">Kế hoạch điều tra</p>
          {investigation.goal && (
            <p className="text-muted-foreground da-body-small">{investigation.goal}</p>
          )}
        </div>
        <Button kind="primary" onClick={() => onRun(investigation.question)}>
          Chạy điều tra
        </Button>
      </div>
      <ol className="flex flex-col gap-da-sm">
        {investigation.steps.map((step, i) => (
          <li key={step.id || i} className="flex gap-da-md da-body-small">
            <span className="shrink-0 text-muted-foreground">{i + 1}.</span>
            <span className="min-w-0 flex-1 text-foreground">
              {step.instruction}
              <span className="text-muted-foreground"> · {TOOL_TITLE[step.tool] ?? step.tool}</span>
            </span>
          </li>
        ))}
      </ol>
      <p className="text-muted-foreground da-body-small">
        Hỏi đáp chạy đúng các bước này cho câu hỏi “{investigation.question}”
      </p>
    </section>
  );
}

function TileRow({
  tile,
  selected,
  busy,
  onSelect,
  onAccept,
  onDismiss,
}: {
  tile: WorkspaceTile;
  selected: boolean;
  busy: boolean;
  onSelect: () => void;
  onAccept: () => void;
  onDismiss: () => void;
}) {
  const proposed = tile.state === 'proposed';
  const activity = [
    tile.comment_count > 0 ? `${tile.comment_count} bình luận` : null,
    tile.task_count > 0 ? `${tile.task_count} việc được giao` : null,
  ].filter(Boolean);

  return (
    <article
      aria-label={`Ô ${tile.seq} · ${tile.title || KIND_LABEL[tile.kind]}`}
      className="flex w-full items-start gap-da-lg"
    >
      <span className="w-[28px] shrink-0 text-muted-foreground da-mono">[{tile.seq}]</span>
      <div
        className={cn(
          'flex min-w-0 flex-1 flex-col gap-da-sm rounded-md border px-[14px] py-[10px]',
          proposed
            ? 'border-dashed border-primary'
            : selected
              ? 'border-border-strong'
              : 'border-border',
        )}
      >
        <div className="flex items-center gap-da-md">
          <span className="shrink-0 text-muted-foreground da-caption">
            {proposed ? 'Đề xuất của agent' : KIND_LABEL[tile.kind]}
          </span>
          <Button
            kind="ghost"
            size="sm"
            onClick={onSelect}
            aria-pressed={selected}
            className="h-auto min-w-0 flex-1 truncate px-0 py-0 text-left text-foreground da-body-strong underline-offset-2 hover:underline"
          >
            {tile.title || KIND_LABEL[tile.kind]}
          </Button>
          {tile.state === 'stale' && <StatusDot tone="warning">Cần chạy lại</StatusDot>}
          {tile.definitionChanged && (
            <StatusDot tone="primary">Đã tính theo định nghĩa mới</StatusDot>
          )}
          {tile.staleData && <StatusDot tone="warning">Dữ liệu cũ</StatusDot>}
          {tile.author.name && (
            <span className="shrink-0 text-muted-foreground da-caption">{tile.author.name}</span>
          )}
        </div>
        <p
          className={cn(
            tile.kind === 'sql' && !proposed
              ? 'text-muted-foreground da-mono'
              : 'text-foreground da-body-small',
          )}
        >
          {tile.body}
        </p>
        {/* AN-11: a board's query tiles drawn, not only named. */}
        {!proposed &&
          !tile.denied &&
          tile.hasResult &&
          (tile.kind === 'chart' || tile.kind === 'sql') && (
            <TileResult tileId={tile.id} snapshotId={tile.snapshotId} title={tile.title} />
          )}
        {tile.denied && <StatusDot tone="error">Không có quyền xem dữ liệu của ô này</StatusDot>}
        {activity.length > 0 && (
          <Button
            kind="ghost"
            size="sm"
            onClick={onSelect}
            className="h-auto self-start px-0 py-0 underline-offset-2 hover:underline"
          >
            <StatusDot tone="primary" colorText className="da-caption">
              {activity.join(' · ')}
            </StatusDot>
          </Button>
        )}
        {proposed && (
          <div className="flex gap-da-md">
            <Button loading={busy} onClick={onAccept}>
              Thêm ô
            </Button>
            <Button kind="ghost" disabled={busy} onClick={onDismiss}>
              Bỏ
            </Button>
          </div>
        )}
      </div>
    </article>
  );
}

/** Holistics-shaped side context: interpretation chips + Cách tính for an Ask answer tile. */
function TileAnswerContext({ answerId }: { answerId: string }) {
  const answer = useV1(['loadAnswerMessage', answerId], () => loadAnswerMessage(answerId));
  return (
    <AsyncRegion state={answer} what="cách tính" skeletonRows={4}>
      {(msg: AskMessage) => (
        <div className="flex flex-col gap-da-lg border-b border-border pb-da-lg">
          {msg.reading && msg.reading.length > 0 && (
            <div className="flex flex-col gap-da-sm">
              <span className="text-muted-foreground da-caption">Hệ thống hiểu là</span>
              <ul
                aria-label="Hệ thống hiểu là"
                className="m-0 flex list-none flex-wrap gap-da-sm p-0"
              >
                {msg.reading.map((chip) => (
                  <li
                    key={chip.key}
                    className="inline-flex items-center gap-da-sm rounded-sm border border-border px-[10px] py-[5px]"
                  >
                    <span className="text-muted-foreground da-caption">{chip.label}</span>
                    <span className="text-foreground da-body-strong">{chip.value}</span>
                    {chip.inherited && (
                      <span className="text-muted-foreground da-caption">từ câu trước</span>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
          <EvidencePanel message={msg} />
        </div>
      )}
    </AsyncRegion>
  );
}

function CommentPanel({
  workspaceId,
  tile,
  onCommented,
  embedded = false,
}: {
  workspaceId: string;
  tile: WorkspaceTile;
  onCommented: () => void;
  /** Nested under Cách tính — no outer aside chrome. */
  embedded?: boolean;
}) {
  const thread = useV1(['getTileThread', workspaceId, tile.id], () =>
    getTileThread(workspaceId, tile.id),
  );
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string>();

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!draft.trim()) return;
    setSending(true);
    setError(undefined);
    try {
      await addTileComment(tile.id, draft);
      setDraft('');
      thread.reload();
      onCommented();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSending(false);
    }
  };

  const body = (
    <>
      <h2 className="text-foreground da-heading-3">
        Ô {tile.seq} · {tile.title || KIND_LABEL[tile.kind]}
      </h2>
      <AsyncRegion
        state={thread}
        what="bình luận"
        isEmpty={(t) => t.items.length === 0 && t.tasks.length === 0}
        empty={
          <p className="text-muted-foreground da-body-small">
            Chưa có bình luận. Gõ @ để nhắc người hoặc agent.
          </p>
        }
      >
        {(t) => (
          <>
            {t.items.map((c) => (
              <div key={c.id} className="flex flex-col gap-da-xs">
                <div className="flex items-center gap-da-sm">
                  <span className="text-foreground da-body-strong">{c.author.name}</span>
                  <span className="text-muted-foreground da-caption">{hhmm(c.created_at)}</span>
                </div>
                <p className="text-foreground da-body-small">{c.body}</p>
                {c.tileChanged && <StatusDot tone="warning">Ô đã thay đổi</StatusDot>}
              </div>
            ))}
            {t.tasks.map((task) => (
              <div
                key={task.id}
                className="flex flex-col gap-da-sm rounded-md border border-border bg-card px-da-lg py-[10px]"
              >
                <span className="text-muted-foreground da-caption">Việc được giao</span>
                <span className="text-foreground da-body-strong">{task.title}</span>
                <span className="text-muted-foreground da-caption">
                  {task.assignee_name} · {dueText(task.due_at)}
                </span>
              </div>
            ))}
          </>
        )}
      </AsyncRegion>
      <form onSubmit={submit} className="mt-da-xl flex flex-col gap-da-xs">
        <Input
          aria-label="Bình luận"
          placeholder="Bình luận, @ để nhắc người hoặc agent…"
          value={draft}
          disabled={sending}
          onChange={(e) => setDraft(e.target.value)}
          error={error}
        />
      </form>
    </>
  );

  if (embedded) return <div className="flex flex-col gap-da-lg">{body}</div>;
  return (
    <div className="flex flex-col gap-da-lg" aria-label="Bình luận">
      {body}
    </div>
  );
}

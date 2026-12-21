import { Button } from '../../../design-system/Button';
import { type IconName } from '../../../design-system/Icon';
import { Menu } from '../../../design-system/Menu';
import type { MyFeedback } from '../../../lib/v1/feedback';
import { TurnFeedback } from './TurnFeedback';

/*
 * Under a finished answer: when it was answered, and what can be done with it (design C6) —
 * "Hỏi lại" asks the same question again, 👍/👎 rate it (a 👎 can carry a report to the steward),
 * "Sao chép" copies its text, "Biên nhận" opens its receipt when it has one.
 */

const when = (iso: string) => {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ''
    : d.toLocaleString('vi-VN', {
        hour: '2-digit',
        minute: '2-digit',
        day: '2-digit',
        month: '2-digit',
      });
};

function Action({ icon, label, onClick }: { icon: IconName; label: string; onClick: () => void }) {
  return (
    <Button
      kind="ghost"
      size="sm"
      icon={icon}
      aria-label={label}
      title={label}
      onClick={onClick}
      className="size-7 min-w-7 px-0 text-muted-foreground"
    />
  );
}

type AnsweredByRef = { id: string; name: string; configVersion: number };

/** "Trả lời bởi <agent> · v<version>", the agent's page one click away. */
export function AnsweredBy({
  agent,
  onOpen,
}: {
  agent: AnsweredByRef;
  onOpen: (id: string) => void;
}) {
  return (
    <Button
      kind="ghost"
      size="sm"
      onClick={() => onOpen(agent.id)}
      className="h-6 px-da-xs text-muted-foreground da-caption"
    >
      Trả lời bởi {agent.name || 'agent'} · v{agent.configVersion}
    </Button>
  );
}

export function TurnFooter({
  timestamp,
  text,
  receipt,
  answerId,
  myFeedback,
  reportPending,
  onRetry,
  onReported,
  onReceipt,
  onSaveKnowledge,
  onSaveSession,
  onExport,
  answeredBy,
  onOpenAgent,
  onOpenReport,
}: {
  timestamp: string;
  text: string;
  receipt: boolean;
  answerId: string;
  myFeedback: MyFeedback | null;
  reportPending: boolean;
  onRetry: () => void;
  onReported: () => void;
  onReceipt: () => void;
  onSaveKnowledge?: () => void;
  onSaveSession?: () => void;
  onExport?: () => void;
  answeredBy?: AnsweredByRef;
  onOpenAgent?: (id: string) => void;
  onOpenReport?: () => void;
}) {
  const more = [
    ...(onOpenReport
      ? [{ label: 'Mở thành báo cáo', icon: 'file' as const, onSelect: onOpenReport }]
      : []),
    ...(onExport ? [{ label: 'Xuất…', icon: 'download' as const, onSelect: onExport }] : []),
    ...(onSaveKnowledge
      ? [{ label: 'Lưu vào tri thức', icon: 'bookmark' as const, onSelect: onSaveKnowledge }]
      : []),
    ...(onSaveSession
      ? [{ label: 'Lưu vào phiên', icon: 'folder' as const, onSelect: onSaveSession }]
      : []),
  ];
  return (
    <div className="flex items-center gap-da-xs">
      <span className="text-muted-foreground da-caption">{when(timestamp)}</span>
      {answeredBy && onOpenAgent && <AnsweredBy agent={answeredBy} onOpen={onOpenAgent} />}
      <span className="mr-auto" />
      <Action icon="refresh" label="Hỏi lại" onClick={onRetry} />
      {/* A vote read from the server starts it again (a reload, another tab). */}
      <TurnFeedback
        key={`${answerId}:${myFeedback?.id ?? ''}`}
        answerId={answerId}
        initial={myFeedback}
        reportPending={reportPending}
        onReported={onReported}
      />
      <Action
        icon="copy"
        label="Sao chép"
        onClick={() => void navigator.clipboard?.writeText(text)}
      />
      {receipt && <Action icon="file" label="Biên nhận" onClick={onReceipt} />}
      {more.length > 0 && <Menu label="Thêm thao tác với câu trả lời" items={more} />}
    </div>
  );
}

import { Button } from '../../design-system/Button';
import { Icon } from '../../design-system/Icon';
import { StatusChip } from '../../design-system/StatusChip';
import { cn } from '../../lib/utils';
import type { MyHome } from '../../lib/v1/home';
import type { AgentRun, HitlRequest } from '../../lib/v1/types';
import { isExpiringSoon } from '../needs-you/decision';
import { AskBar } from './AskBar';

/*
 * "v3.1 · Mobile · Trang chủ" (2231:15114, UC-01-01): under 768px the home page is a short read —
 * the agents' morning summary, the followed metrics two by two, then one card each for what needs
 * the viewer and what agents are running, and where the data stands.
 *
 * A manager asks most from the phone, between meetings (Elton's field notes, AN-07): the question
 * bar opens the page, and a metric card asks what moved it, in one tap.
 */
const ARROW = { up: '▲', down: '▼', flat: '' } as const;

export function MobileHome({
  name,
  home,
  inbox,
  runs,
  onNeedsYou,
  onRuns,
  onAsk,
  suggestions = [],
}: {
  name: string;
  home: MyHome | undefined;
  /** undefined while loading or when it could not be read: no number rather than a made-up 0 */
  inbox: HitlRequest[] | undefined;
  runs: AgentRun[] | undefined;
  onNeedsYou: () => void;
  onRuns: () => void;
  onAsk: (question: string) => void;
  /** The viewer's own recent questions, the first two shown as chips. */
  suggestions?: string[];
}) {
  const live = (runs ?? []).filter((r) => r.status === 'running' || r.status === 'waiting_human');
  const lead = live[0];
  const expiring = (inbox ?? []).filter((r) => isExpiringSoon(r)).length;
  // Agents, not runs: an agent with two runs is one agent, as the top bar counts them.
  const agents = new Set(live.map((r) => r.agent_id)).size;
  return (
    <div className="flex flex-col gap-da-md px-da-md py-da-lg">
      <h1 className="text-foreground da-heading-1">Chào {name}</h1>
      <AskBar suggestions={suggestions.slice(0, 2)} onAsk={onAsk} />
      {home?.briefing && (
        <section className="flex flex-col gap-da-sm rounded-lg border border-border bg-card p-da-md">
          <h2 className="flex items-center gap-da-sm text-foreground da-heading-3">
            {home.briefing.title}
            <StatusChip tone="success">AI</StatusChip>
          </h2>
          <ul className="flex flex-col gap-da-xs text-foreground da-body-small">
            {home.briefing.lines.map((l) => (
              <li key={l}>· {l}</li>
            ))}
          </ul>
        </section>
      )}
      {home && home.metrics.length > 0 && (
        <div aria-label="Chỉ số theo dõi" className="grid grid-cols-2 gap-da-sm">
          {home.metrics.slice(0, 4).map((m) => (
            <Button
              kind="secondary"
              key={m.metric_id}
              // The months the card shows, as the Dashboard and the desktop cards ask (AN-11).
              onClick={() =>
                onAsk(m.why ?? `${m.label || m.short_label} kỳ này thay đổi thế nào, vì sao?`)
              }
              aria-label={`Hỏi vì sao ${m.short_label} thay đổi`}
              className="h-auto flex-col gap-[2px] rounded-lg border border-border bg-card p-da-md text-left"
            >
              <span className="text-muted-foreground da-caption">{m.short_label}</span>
              <span className="text-foreground da-metric">{m.value}</span>
              <span
                className={cn(
                  'da-caption',
                  m.delta.good
                    ? m.delta.direction === 'flat'
                      ? 'text-muted-foreground'
                      : 'text-success'
                    : m.delta.warning
                      ? 'text-warning'
                      : 'text-error',
                )}
              >
                {ARROW[m.delta.direction]} {m.delta.text}
              </span>
            </Button>
          ))}
        </div>
      )}
      <LinkCard title="Cần bạn" onClick={onNeedsYou}>
        {inbox ? `${inbox.length} việc` : '—'}
        {expiring > 0 && ` · ${expiring} sắp hết hạn`}
      </LinkCard>
      <LinkCard title="Agent đang chạy" onClick={onRuns}>
        {runs ? `${agents} agent` : '—'}
        {/* RunSummary has the step under way but no step count: the count only when sent. */}
        {lead?.current_step
          ? ` · ${lead.agent_name} ở bước ${lead.current_step}${lead.total_steps ? `/${lead.total_steps}` : ''}`
          : ''}
      </LinkCard>
      {home?.data_note && <p className="text-muted-foreground da-caption">{home.data_note}</p>}
    </div>
  );
}

function LinkCard({
  title,
  onClick,
  children,
}: {
  title: string;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <Button
      kind="secondary"
      onClick={onClick}
      className="h-auto items-center justify-start gap-da-sm rounded-lg border border-border bg-card p-da-md text-left"
    >
      <span className="flex min-w-0 flex-1 flex-col gap-[2px]">
        <span className="text-foreground da-heading-3">{title}</span>
        <span className="text-muted-foreground da-body-small">{children}</span>
      </span>
      <Icon name="chevron-right" className="text-muted-foreground" />
    </Button>
  );
}

import { useState } from 'react';
import { AgentChip } from '../../design-system/AgentChip';
import { Button } from '../../design-system/Button';
import { Icon } from '../../design-system/Icon';
import { RadioCard, RadioGroup } from '../../design-system/Radio';
import { StatusChip } from '../../design-system/StatusChip';
import { cn } from '../../lib/utils';
import type { HitlRequest } from '../../lib/v1/types';
import { DECISION, decisionKindOf, dueOf } from './decision';

/*
 * One request on "v3.1 · Cần bạn" (2149:15824): card radius 10, 12×16 padding, 16px gap; a 40px
 * slot with the kind's icon; then the kind as a status dot and the deadline, the question in
 * DA/Heading 2, "Vì sao agent hỏi: …", the choices with their consequence (the agent's default
 * preselected), and the asking agent with the actions on the right.
 *
 * Each action is drawn only when its handler is given, so a card someone else must decide, or
 * one already decided, shows the request without a button that would be refused.
 */

export function DecisionCard({
  request,
  onChoose,
  chooseLabel = 'Xác nhận lựa chọn',
  onAskMore,
  onLater,
  onOpenDetail,
  onApprove,
  onReject,
  busy = false,
}: {
  request: HitlRequest;
  onChoose?: (optionId: string) => void;
  chooseLabel?: string;
  onAskMore?: () => void;
  onLater?: () => void;
  /** Opens the request's detail (the request drawer, a report); absent when it has none. */
  onOpenDetail?: () => void;
  onApprove?: () => void;
  onReject?: () => void;
  busy?: boolean;
}) {
  const kind = decisionKindOf(request);
  const look = DECISION[kind];
  const due = dueOf(request);
  const [chosen, setChosen] = useState(
    () => request.options.find((o) => o.is_default)?.id ?? request.options[0]?.id ?? null,
  );

  return (
    <article
      aria-labelledby={`decision-${request.id}`}
      className="flex w-full items-start gap-da-xl rounded-lg border border-border bg-card px-da-xl py-da-lg max-[767px]:px-da-md max-[767px]:py-da-md"
    >
      <span className="inline-flex size-10 shrink-0 items-center justify-center text-muted-foreground max-[767px]:hidden">
        <Icon name={look.icon} />
      </span>
      <div className="flex min-w-0 flex-1 flex-col gap-da-sm">
        <div className="flex items-center gap-da-md">
          <StatusChip tone={look.dot}>{look.label(request)}</StatusChip>
          {due && (
            <span
              className={cn('da-caption', due.urgent ? 'text-warning' : 'text-muted-foreground')}
            >
              {due.text}
            </span>
          )}
        </div>
        <h2 id={`decision-${request.id}`} className="text-foreground da-heading-2">
          {request.title}
        </h2>
        {request.context.why && (
          <p className="text-muted-foreground da-body-small">
            Vì sao agent hỏi: {request.context.why}
          </p>
        )}

        {kind === 'choose' && onChoose && (
          <RadioGroup
            label="Phương án"
            orientation="horizontal"
            value={chosen}
            onChange={setChosen}
            className="w-full gap-da-md max-[767px]:flex-col max-[767px]:gap-da-sm"
          >
            {request.options.map((option) => (
              <RadioCard
                key={option.id}
                value={option.id}
                label={option.label}
                description={option.consequence}
              />
            ))}
          </RadioGroup>
        )}

        <div className="flex w-full items-center gap-da-md max-[767px]:flex-wrap">
          {request.agent && <AgentChip name={request.agent.name} status="waiting" />}
          <span className="flex-1 max-[767px]:basis-full" />
          {/* On a phone the actions share the card width. */}
          <div className="flex items-center gap-da-md max-[767px]:w-full max-[767px]:[&>*]:flex-1">
            {kind === 'choose' && (
              <>
                <Action label="Hỏi thêm" kind="ghost" onClick={onAskMore} />
                {onChoose && (
                  <Button
                    kind="primary"
                    loading={busy}
                    disabled={!chosen}
                    onClick={() => chosen && onChoose(chosen)}
                  >
                    {chooseLabel}
                  </Button>
                )}
              </>
            )}
            {kind === 'approve' && <Action label="Để sau" kind="ghost" onClick={onLater} />}
            <Action label="Từ chối" kind="ghost" onClick={onReject} />
            <Action
              label={
                {
                  choose: '',
                  approve: 'Xem thay đổi',
                  compare: 'So sánh nguồn',
                  review: request.kind === 'report_publish' ? 'Mở báo cáo' : 'Mở',
                }[kind]
              }
              kind="primary"
              onClick={onOpenDetail}
            />
            <Action label="Duyệt" kind="primary" loading={busy} onClick={onApprove} />
          </div>
        </div>
      </div>
    </article>
  );
}

function Action({
  label,
  onClick,
  ...rest
}: {
  label: string;
  kind: 'ghost' | 'primary';
  loading?: boolean;
  onClick?: () => void;
}) {
  if (!onClick || !label) return null;
  return (
    <Button {...rest} onClick={onClick}>
      {label}
    </Button>
  );
}

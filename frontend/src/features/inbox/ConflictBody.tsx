import { useState } from 'react';
import { Button } from '../../design-system/Button';
import { Checkbox } from '../../design-system/Checkbox';
import { Notice } from '../../design-system/Notice';
import { Radio } from '../../design-system/Radio';
import { StatusChip } from '../../design-system/StatusChip';
import { useToast } from '../../design-system/Toast';
import { cn } from '../../lib/utils';
import { resolveHitl } from '../../lib/v1/api';
import type { ConflictContext, HitlRequest } from '../../lib/v1/types';
import { useV1Mutation } from '../../lib/v1/useV1';
import { dueOf, isPending } from './decision';

/*
 * "v3.1 · Cần bạn · So sánh hai nguồn" (2225:14714, UC-07-04): two sources of equal authority
 * disagree and the agent may not choose. The two numbers with how each was read, the gap against
 * the materiality threshold, what the agent already checked, the choices (the agent's suggestion
 * preselected) with "remember as a rule", then what the choice changes and how similar conflicts
 * were decided.
 * `context` is jsonb its producer fills: each block is drawn only when the request carries it,
 * and a request that carries none of the comparison says so instead of showing empty frames.
 * Handing the request to someone else and opening the evidence query have no screen yet, so
 * they are not offered.
 */
const MARK = { ok: '✓', warn: '!', unknown: '?' } as const;

export function ConflictBody({ request, onDone }: { request: HitlRequest; onDone: () => void }) {
  const toast = useToast();
  const ctx: Partial<ConflictContext> = request.context;
  const [option, setOption] = useState(
    () => request.options.find((o) => o.is_default)?.id ?? request.options[0]?.id ?? '',
  );
  const [remember, setRemember] = useState(Boolean(ctx.rule_suggestion));
  const due = dueOf(request);
  const open = isPending(request);
  // can_decide is also true for what a rule answered, which the assignee may correct.
  const decidable = request.can_decide;

  const send = useV1Mutation(
    () => resolveHitl(request.id, { decision: 'answer', option, remember_as_rule: remember }),
    {
      onSuccess: () => {
        const label = request.options.find((o) => o.id === option)?.label ?? 'phương án';
        toast({
          tone: 'success',
          message: `Đã chọn: ${label}${remember ? ' · đã lưu thành quy tắc' : ''}`,
        });
        onDone();
      },
    },
  );
  const error = send.error?.message;
  const compared = Boolean(ctx.sources?.length || ctx.gap || ctx.checks?.length);
  const aside = Boolean(ctx.impact?.length || ctx.authority_note || ctx.similar_note);

  return (
    <div className="flex flex-col gap-da-lg">
      <header className="flex flex-col gap-da-sm">
        <div className="flex flex-wrap gap-da-sm">
          <StatusChip tone="error">Xung đột nguồn</StatusChip>
          {request.risk === 'high' && (
            <StatusChip tone="warning">Rủi ro cao · chỉ xử lý trong ứng dụng</StatusChip>
          )}
        </div>
        <h2 className="text-foreground da-heading-2">{request.title}</h2>
        <p className="text-muted-foreground da-caption">
          {[ctx.subtitle ?? ctx.why, due?.text].filter(Boolean).join(' · ')}
        </p>
      </header>

      {!open && <Notice tone="info">Việc này đã được xử lý.</Notice>}
      {!compared && (
        <Notice tone="info">
          Yêu cầu này không kèm số liệu của từng nguồn; chọn theo các phương án agent đưa ra.
        </Notice>
      )}

      <div className="flex gap-da-lg max-[1023px]:flex-col">
        {ctx.sources?.map((source) => (
          <section
            key={source.name}
            className="flex min-w-0 flex-1 flex-col gap-da-md rounded-md border border-border bg-card p-da-xl"
          >
            <div className="flex items-center gap-da-md">
              <h2 className="text-foreground da-heading-3">{source.name}</h2>
              <StatusChip tone={source.authority_tone}>{source.authority}</StatusChip>
            </div>
            <span className="text-muted-foreground da-caption">{source.detail}</span>
            <span className="text-foreground da-display">{source.value}</span>
            <span className="text-muted-foreground da-caption">{source.value_label}</span>
            <code className="block rounded-sm bg-subtle p-[10px] da-caption text-muted-foreground">
              {source.query}
            </code>
          </section>
        ))}
      </div>

      {ctx.gap && (
        <div className="flex flex-wrap items-baseline gap-da-xl rounded-md border border-border p-[14px]">
          <span className="text-error da-heading-3">{ctx.gap.headline}</span>
          <span className="text-foreground da-caption">{ctx.gap.detail}</span>
        </div>
      )}

      {ctx.checks && ctx.checks.length > 0 && (
        <section className="flex flex-col gap-da-sm rounded-md border border-border bg-card p-da-xl">
          <h2 className="text-foreground da-body-strong">Agent đã kiểm tra</h2>
          {ctx.checks.map((check) => (
            <p key={check.text} className="flex gap-da-md text-foreground da-caption">
              <span
                aria-hidden
                className={cn(
                  'w-3 shrink-0',
                  check.mark === 'ok'
                    ? 'text-success'
                    : check.mark === 'warn'
                      ? 'text-warning'
                      : 'text-muted-foreground',
                )}
              >
                {MARK[check.mark]}
              </span>
              {check.text}
            </p>
          ))}
        </section>
      )}

      {decidable && (
        <fieldset className="flex flex-col gap-da-md rounded-md border border-border bg-card p-da-xl">
          <legend className="sr-only">Chọn số dùng cho câu trả lời và báo cáo</legend>
          <p className="text-foreground da-body-strong" aria-hidden>
            Chọn số dùng cho câu trả lời và báo cáo
          </p>
          {request.options.length === 0 && (
            <p className="text-muted-foreground da-body-small">
              Yêu cầu không kèm phương án nào để chọn.
            </p>
          )}
          {request.options.map((o) => (
            <Radio
              key={o.id}
              name={`conflict-${request.id}`}
              value={o.id}
              checked={o.id === option}
              onChange={setOption}
            >
              {o.consequence ? `${o.label} (${o.consequence})` : o.label}
            </Radio>
          ))}
          {ctx.rule_suggestion && (
            <Checkbox checked={remember} onChange={setRemember}>
              Ghi nhớ thành quy tắc: {ctx.rule_suggestion}
            </Checkbox>
          )}
        </fieldset>
      )}

      {error && <Notice tone="error">Không gửi được lựa chọn: {error}</Notice>}

      {decidable && (
        <div className="flex gap-da-md">
          <Button
            kind="primary"
            loading={send.pending}
            disabled={!option}
            onClick={() => send.run()}
          >
            Chọn phương án
          </Button>
        </div>
      )}
      {aside && (
        <aside className="flex flex-col gap-da-lg border-t border-border pt-da-lg">
          {ctx.impact && ctx.impact.length > 0 && (
            <h2 className="text-muted-foreground da-overline">{ctx.impact_title ?? 'Ảnh hưởng'}</h2>
          )}
          {ctx.impact?.map((item) => (
            <div
              key={item.title}
              className="flex flex-col gap-[2px] rounded-sm border border-border p-[10px]"
            >
              <span className="text-foreground da-body-strong">{item.title}</span>
              <span className="text-muted-foreground da-caption">{item.detail}</span>
            </div>
          ))}
          {ctx.authority_note && (
            <>
              <h2 className="text-muted-foreground da-overline">Thẩm quyền nguồn hiện có</h2>
              <p className="text-foreground da-caption">{ctx.authority_note}</p>
            </>
          )}
          {ctx.similar_note && (
            <>
              <h2 className="text-muted-foreground da-overline">Xung đột tương tự</h2>
              <p className="text-foreground da-caption">{ctx.similar_note}</p>
            </>
          )}
        </aside>
      )}
    </div>
  );
}

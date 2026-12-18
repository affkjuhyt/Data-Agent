import { useEffect, useState } from 'react';
import { useAppState } from '../../AppStateContext';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { Button } from '../../design-system/Button';
import { Drawer } from '../../design-system/Drawer';
import { Notice } from '../../design-system/Notice';
import { useToast } from '../../design-system/Toast';
import { askInAnalyst } from '../ask/askInAnalyst';
import { getHitl, resolveHitl } from '../../lib/v1/api';
import { V1Error } from '../../lib/v1/client';
import { personNames } from '../../lib/v1/me';
import type { HitlRequest, ResolveHitl } from '../../lib/v1/types';
import { invalidateV1, useV1, useV1Mutation } from '../../lib/v1/useV1';
import { ApprovalChainBody } from './ApprovalChainBody';
import { ConflictBody } from './ConflictBody';
import { DecisionCard } from './DecisionCard';
import { DECISION, assignedTo, decisionKindOf, isPending } from './decision';
import { HitlOutcome } from './Outcome';
import { ProposalBody } from './ProposalBody';
import { requestTarget } from './subjectRoute';

/*
 * The request drawer, mounted once by the shell: ?request=<hitl id> on any page opens it, so a
 * link to a request can be shared and an object page decides its requests in place. A proposal
 * is decided on its proposal (POST /v1/proposals/{id}:decide), a conflict by comparing the
 * sources, any other kind on its decision card. A settled request shows its outcome. After a decision the drawer closes and every
 * inbox list reloads: the decide routes' answers do not say whether more is left to decide.
 * A request the caller cannot see, or an id that is not one, never opens an empty drawer.
 */
export const GONE = 'Yêu cầu này đã được xử lý hoặc không còn';

export function RequestDrawer() {
  const { requestId, openRequest } = useAppState();
  const toast = useToast();
  const request = useV1(['getHitl', requestId], requestId ? () => getHitl(requestId) : null, {
    keepPrevious: false,
  });
  // Not found, not the caller's, or refused by the path guard: gone. Anything else may be retried.
  const status = request.error instanceof V1Error ? request.error.status : 0;
  const missing = Boolean(requestId) && [400, 403, 404].includes(status);
  useEffect(() => {
    if (!missing) return;
    toast({ tone: 'info', message: GONE });
    openRequest(null);
  }, [missing, toast, openRequest]);

  const done = () => {
    invalidateV1([['listInbox'], ['getHitl'], ['getProposal'], ['getCollaboration']]);
    openRequest(null);
  };
  const shown = request.data;
  return (
    <Drawer
      open={Boolean(requestId) && !missing}
      title={shown ? DECISION[decisionKindOf(shown)].label(shown) : 'Yêu cầu'}
      onClose={() => openRequest(null)}
    >
      <AsyncRegion state={request} what="yêu cầu">
        {(r) => (
          <RequestBody key={r.id} request={r} onDone={done} onLater={() => openRequest(null)} />
        )}
      </AsyncRegion>
    </Drawer>
  );
}

type BodyProps = { request: HitlRequest; onDone: () => void; onLater: () => void };

function RequestBody({ request, onDone, onLater }: BodyProps) {
  const [chain, setChain] = useState(false);
  const other = isPending(request) && !request.can_decide ? request.assignee_id : null;
  const names = useV1(['personNames', other], other ? () => personNames([other]) : null);
  const proposalId = request.kind === 'approve_proposal' ? request.source_ref : null;
  return (
    <div className="flex flex-col gap-da-lg">
      {isPending(request) && !request.can_decide && (
        <Notice tone="info">{assignedTo(request, names.data)}</Notice>
      )}
      {!isPending(request) && !proposalId && <HitlOutcome request={request} />}
      {proposalId && chain ? (
        <>
          <Button kind="ghost" size="sm" className="self-start" onClick={() => setChain(false)}>
            Quay lại đề xuất
          </Button>
          <ApprovalChainBody proposalId={proposalId} onDone={onDone} />
        </>
      ) : proposalId ? (
        <ProposalBody
          proposalId={proposalId}
          canDecide={request.can_decide}
          onDone={onDone}
          onOpenChain={() => setChain(true)}
        />
      ) : request.kind === 'conflict' ? (
        <ConflictBody request={request} onDone={onDone} />
      ) : (
        <DecisionBody request={request} onDone={onDone} onLater={onLater} />
      )}
    </div>
  );
}

/** Every other kind on its decision card, with the actions the card has always had. */
function DecisionBody({ request, onDone, onLater }: BodyProps) {
  const { navigate, activeModule, routeId } = useAppState();
  const toast = useToast();
  const send = useV1Mutation((body: ResolveHitl) => resolveHitl(request.id, body), {
    onSuccess: () => {
      toast({ tone: 'success', message: 'Đã gửi lựa chọn' });
      onDone();
    },
  });
  const pending = isPending(request);
  const choose = decisionKindOf(request) === 'choose';
  // can_decide on an answered request: a rule answered it, and the assignee may correct it.
  const correcting = choose && !pending && request.can_decide;
  const subject = requestTarget(request);
  const report = request.kind === 'report_publish' ? request.source_ref : null;
  const detail = report
    ? () => navigate('analyst', 'REPORT', report)
    : subject.id && (subject.area !== activeModule || subject.id !== routeId)
      ? () => navigate(subject.area, subject.page, subject.id)
      : undefined;
  return (
    <>
      {correcting && (
        <Notice tone="info">
          Một quy tắc đã trả lời yêu cầu này; bạn có thể sửa bằng một phương án khác.
        </Notice>
      )}
      {send.error && <Notice tone="error">Không gửi được lựa chọn: {send.error.message}</Notice>}
      <DecisionCard
        request={request}
        busy={send.pending}
        chooseLabel={correcting ? 'Sửa câu trả lời' : undefined}
        onChoose={
          request.can_decide && (pending || correcting)
            ? (option) => send.run({ decision: 'answer', option })
            : undefined
        }
        onAskMore={
          pending
            ? () =>
                askInAnalyst(
                  navigate,
                  request.agent
                    ? `Về câu hỏi của ${request.agent.name}: ${request.title}`
                    : `Về yêu cầu: ${request.title}`,
                )
            : undefined
        }
        onLater={pending ? onLater : undefined}
        onOpenDetail={detail}
      />
    </>
  );
}

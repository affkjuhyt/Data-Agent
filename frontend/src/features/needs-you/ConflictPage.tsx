import { useAppState } from '../../AppStateContext';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { getHitl, listInbox } from '../../lib/v1/api';
import { useV1 } from '../../lib/v1/useV1';
import { ConflictBody } from '../inbox/ConflictBody';
import { requestTarget } from '../inbox/subjectRoute';
import { RequestList } from '../inbox/RequestList';

/** /needs-you/conflict/<id> beside the list of requests, until the request drawer replaces it. */
export default function ConflictPage() {
  const { routeId, navigate } = useAppState();
  const request = useV1(['getHitl', routeId], routeId ? () => getHitl(routeId) : null);
  const inbox = useV1(['listInbox', 'pending'], () => listInbox());
  return (
    <div className="flex min-h-full">
      <RequestList
        className="w-[320px] shrink-0 overflow-y-auto border-r border-border bg-card px-da-lg py-da-xl max-[1279px]:hidden"
        requests={inbox.data?.items ?? []}
        activeId={routeId}
        onOpen={(r) => {
          const target = requestTarget(r);
          navigate(target.area, target.page, target.id, { query: target.query });
        }}
      />
      <div className="min-w-0 flex-1 px-da-2xl py-da-xl">
        <AsyncRegion state={request} what="việc cần bạn">
          {(r) => <ConflictBody key={r.id} request={r} onDone={() => navigate('needs-you')} />}
        </AsyncRegion>
      </div>
    </div>
  );
}

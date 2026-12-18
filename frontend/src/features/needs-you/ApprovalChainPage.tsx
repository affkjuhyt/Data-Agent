import { useAppState } from '../../AppStateContext';
import { ApprovalChainBody } from '../inbox/ApprovalChainBody';

/** /needs-you/approval/<proposal id>, until the request drawer replaces it. */
export default function ApprovalChainPage() {
  const { routeId } = useAppState();
  return (
    <div className="px-da-3xl py-da-xl">
      {routeId ? (
        <ApprovalChainBody proposalId={routeId} />
      ) : (
        <p className="text-muted-foreground da-body-small">
          Mở luồng duyệt từ một đề xuất trong Cần bạn.
        </p>
      )}
    </div>
  );
}

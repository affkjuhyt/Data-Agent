import { useAppState } from '../../AppStateContext';
import { ProposalBody } from '../inbox/ProposalBody';

/** /needs-you/proposal/<id>, until the request drawer replaces it. */
export default function ProposalPage() {
  const { routeId, navigate } = useAppState();
  if (!routeId) return null;
  return (
    <div className="px-da-3xl py-da-xl">
      <ProposalBody
        proposalId={routeId}
        onDone={() => navigate('needs-you')}
        onOpenChain={() => navigate('needs-you', 'APPROVAL', routeId)}
      />
    </div>
  );
}

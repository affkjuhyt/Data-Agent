import { useEffect } from 'react';
import { useAppState } from '../../AppStateContext';
import { AsyncRegion } from '../../design-system/AsyncRegion';
import { useToast } from '../../design-system/Toast';
import { listInbox } from '../../lib/v1/api';
import { V1Error } from '../../lib/v1/client';
import { useV1 } from '../../lib/v1/useV1';
import { GONE } from './RequestDrawer';
import { requestTarget } from './subjectRoute';

/**
 * /home/request/<source_ref>, where an old /needs-you/proposal or /approval link lands: the
 * request opened for that proposal, settled ones included, shown on its object's page.
 */
export default function LegacyRequest() {
  const { routeId, navigate } = useAppState();
  const toast = useToast();
  const found = useV1(
    ['listInbox', 'source', routeId],
    routeId ? () => listInbox({ source_ref: routeId, status: 'any' }) : null,
  );
  const first = found.data?.items[0];
  // A refused id is gone too; any other failure stays here with a retry.
  const refused =
    found.error instanceof V1Error && [400, 403, 404, 422].includes(found.error.status);
  const missing = refused || Boolean(found.data && !first) || !routeId;
  useEffect(() => {
    if (first) {
      const target = requestTarget(first);
      navigate(target.area, target.page, target.id, { query: target.query, replace: true });
    } else if (missing) {
      toast({ tone: 'info', message: GONE });
      navigate('home', undefined, undefined, { replace: true });
    }
  }, [first, missing, navigate, toast]);
  return (
    <div className="px-da-3xl py-da-xl">
      <AsyncRegion state={found} what="yêu cầu">
        {() => null}
      </AsyncRegion>
    </div>
  );
}

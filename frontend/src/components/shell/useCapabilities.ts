import { useMemo } from 'react';
import { useAppState } from '../../AppStateContext';
import { useAuth } from '../../lib/AuthProvider';
import { listDataSpaces } from '../../lib/v1/api';
import { useV1 } from '../../lib/v1/useV1';

/*
 * What the viewer may do here: GET /v1/me's organisation-wide capabilities plus what the chosen
 * Data Space adds. The shell and the pages read it from one place; AdminPage used to count only
 * the organisation's, so a card and the rail beside it could disagree. Only for hiding links: the
 * API still refuses on its own.
 */
export function useCapabilities(): ReadonlySet<string> {
  const { me } = useAuth();
  const { dataSpace } = useAppState();
  // The same key as the shell's switcher, so this shares its request and cache entry.
  const spaces = useV1(['listDataSpaces'], listDataSpaces);
  const chosen = spaces.data?.items.find((ds) => ds.id === dataSpace?.id);
  return useMemo(
    () => new Set([...(me?.capabilities ?? []), ...(chosen?.my_capabilities ?? [])]),
    [me, chosen],
  );
}

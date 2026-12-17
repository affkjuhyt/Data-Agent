import { useCallback, useEffect, useState } from 'react';
import { ORGANISATION_SCOPE } from '../../AppStateContext';

interface SpaceRef {
  id: string;
  name: string;
}

/** The Data Space a link from another app carries (?space=<id>): localStorage is per origin. */
export const spaceFromUrl = (search: string): string | null =>
  new URLSearchParams(search).get('space');

/**
 * The Data Space the shell opens on, applied once. The list of spaces is a v1 query whose key
 * carries the selected space, so every switch reloads it; re-applying the opening choice on each
 * reload took the viewer straight back to their default space (switching to NYC Taxi landed on
 * AdventureWorks again). Once a space is applied, or the viewer picks one, the list's reloads
 * change nothing. A space in the URL comes first (ORGANISATION_SCOPE: Toàn tổ chức); one the
 * viewer does not have is ignored.
 * `markChosen` is for the viewer's own pick; `settled` says the opening space is in place.
 */
export function useInitialSpace(
  candidateId: string,
  items: SpaceRef[] | undefined,
  apply: (space: SpaceRef | null) => void,
): { markChosen: () => void; settled: boolean } {
  const [settled, setSettled] = useState(false);
  const markChosen = useCallback(() => setSettled(true), []);
  useEffect(() => {
    if (settled || !items) return;
    const url = new URL(window.location.href);
    const fromUrl = spaceFromUrl(url.search);
    const space =
      items.find((s) => s.id === fromUrl) ??
      (candidateId ? items.find((s) => s.id === candidateId) : undefined);
    if (fromUrl !== ORGANISATION_SCOPE && !space) return;
    setSettled(true);
    if (fromUrl !== null) {
      url.searchParams.delete('space');
      // The router keeps its own keys in history.state, so it stays as it is.
      window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
    }
    apply(fromUrl === ORGANISATION_SCOPE || !space ? null : { id: space.id, name: space.name });
  }, [settled, candidateId, items, apply]);
  return { markChosen, settled };
}

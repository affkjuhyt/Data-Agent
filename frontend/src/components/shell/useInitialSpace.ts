import { useCallback, useEffect, useRef, useState } from 'react';
import { ORGANISATION_SCOPE } from '../../AppStateContext';

interface SpaceRef {
  id: string;
  name: string;
}

/** The Data Space a link from another app carries (?space=<id>): localStorage is per origin. */
export const spaceFromUrl = (search: string): string | null =>
  new URLSearchParams(search).get('space');

function dropSpaceFromUrl(): void {
  const url = new URL(window.location.href);
  if (!url.searchParams.has('space')) return;
  url.searchParams.delete('space');
  // The router keeps its own keys in history.state, so it stays as it is.
  window.history.replaceState(window.history.state, '', url.pathname + url.search + url.hash);
}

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
  const settledRef = useRef(false);
  const [settled, setSettled] = useState(false);
  const settle = useCallback(() => {
    settledRef.current = true;
    setSettled(true);
  }, []);
  useEffect(() => {
    if (settledRef.current || !items) return;
    const fromUrl = spaceFromUrl(window.location.search);
    if (fromUrl === ORGANISATION_SCOPE) {
      settle();
      dropSpaceFromUrl();
      apply(null);
      return;
    }
    const space =
      items.find((s) => s.id === fromUrl) ??
      (candidateId ? items.find((s) => s.id === candidateId) : undefined);
    if (space) {
      settle();
      dropSpaceFromUrl();
      apply({ id: space.id, name: space.name });
    }
  }, [candidateId, items, apply, settle]);
  return { markChosen: settle, settled };
}

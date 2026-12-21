import { QueryClient } from '@tanstack/react-query';
import { onWrite, V1Error } from './client';

/*
 * The one cache of v1 answers. A 4xx is the answer (refused, not found, invalid), so only a
 * network failure or a 5xx is tried once more. An answer stays fresh for FRESH_MS: a screen
 * opened again within it draws the cache without a request. Any write marks every answer stale
 * (the next screen to mount reads again) and refetches at once what it names (useV1Mutation's
 * `invalidates`); a screen's reload always reads. Not on window focus, which would re-run
 * expensive queries (explore, previews) each time the user comes back to the tab.
 */
const FRESH_MS = 30_000;

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: (failures, error) =>
        failures < 1 && !(error instanceof V1Error && error.status >= 400 && error.status < 500),
      refetchOnWindowFocus: false,
      staleTime: FRESH_MS,
    },
  },
});

onWrite(() => {
  void queryClient.invalidateQueries({ refetchType: 'none' });
  // A read in flight began before the write; it is cancelled and read again, or its answer would
  // land after the mark above and count as fresh.
  void queryClient.invalidateQueries({ predicate: (q) => q.state.fetchStatus === 'fetching' });
});
